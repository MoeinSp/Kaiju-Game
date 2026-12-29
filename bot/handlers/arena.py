import logging
import random

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot import brief
from bot.utils import alert_text
from bio_lab.models import AttackLog
from bio_lab.repository import creature_name, get_or_create_user, lab_display, lock_row, mention
from bot.buttons import BATTLE, CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn, details_btn, revenge_btn
from bot.utils import html_table, rich_page, run_db, safe_edit_message_text, send_screen
from game import constants, dividers
import datetime

from django.db import transaction
from django.utils import timezone as tz
from game.arena_chests import (
    ARENA_CHEST_MAX_SLOTS,
    ARENA_CHEST_TIERS,
    get_user_chests,
    start_unlock,
    queue_chest,
    open_chest,
    speedup_with_diamonds,
    speedup_diamond_cost,
    seconds_until_ready,
)
from game.subscription import is_subscription_active
from game.media import get_arena_chest_image_path

from game.arena import (
    OpponentUnavailableError,
    active_power,
    attack,
    attack_power,
    creature_power,
    cup_delta,
    find_opponent,
    mark_revenge_taken,
    revengeable_attacks,
    shield_remaining_seconds,
)
from game.creature import GameError
from game.daily import check_missions, record_play_action
from game.emoji import get_emoji
from game.energy import spend_energy
from game.fairplay import account_power, newcomer_left
from game.season import (
    arena_wins,
    close_due_season,
    cup_rank,
    current_week,
    last_season_results,
    seconds_until_season_end,
    standings,
)

logger = logging.getLogger(__name__)

PENDING_OPPONENT_KEY = "arena_pending_opponent"
# «تعویض» in the arena / group «اتک» offers the attack team's strongest two (the dungeon & co. keep 3);
# game/defense.ensure_attack_fighter stops an active creature outside them from fighting
from game.defense import ATTACK_SLOTS as ARENA_TEAM_SIZE  # noqa: E402


def _fmt_hm(seconds: int) -> str:
    hours, rem = divmod(max(0, int(seconds)), 3600)
    minutes = rem // 60
    if hours and minutes:
        return f"{hours} ساعت و {minutes} دقیقه"
    if hours:
        return f"{hours} ساعت"
    return f"{minutes} دقیقه"
ARENA_DETAIL_KEY = "arena_last_detail"


def _format_remaining(seconds: int) -> str:
    hours, rem = divmod(max(0, seconds), 3600)
    minutes = rem // 60
    if hours >= 24:   # the cup season is two weeks long — «276 ساعت» reads badly
        days, hours = divmod(hours, 24)
        return f"{days} روز و {hours} ساعت"
    if hours:
        return f"{hours} ساعت و {minutes} دقیقه"
    return f"{minutes} دقیقه"


def _attacks_summary(user) -> dict:
    """What happened to this player in the arena over the last 24 hours (for the arena home)."""
    from django.db.models import Count, Q, Sum

    since = tz.now() - datetime.timedelta(hours=24)
    agg = AttackLog.objects.filter(defender=user, created_at__gte=since).aggregate(
        lost=Count("id", filter=Q(attacker_won=True)),
        held=Count("id", filter=Q(attacker_won=False)),
        gold=Sum("loot_gold", filter=Q(attacker_won=True)),
        dna=Sum("loot_dna", filter=Q(attacker_won=True)),
    )
    return {k: v or 0 for k, v in agg.items()}


def _arena_home_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    close_due_season()
    user.refresh_from_db()
    chests = get_user_chests(user)
    user._season_wins = arena_wins(user)   # for _arena_home_text (it runs off the DB thread)
    return (
        user,
        active_power(user),
        shield_remaining_seconds(user),
        _attacks_summary(user),
        current_week(),
        seconds_until_season_end(),
        revengeable_attacks(user),
        chests,
    )


def _arena_home_text(user, power, shield_secs, summary, week, season_secs, revenges, chests=None) -> str:
    """The arena home — a short status, grouped: you (cup, league) → protection (shield,
    chests) → what happened (last 24 h, revenges). Anything the opponent card or a button
    already shows (power, energy cost, loot rule, per-win reward) is left out (owner, 2026-10-17)."""
    trophy = get_emoji("trophy")
    sections = [[
        f"{trophy} <b>آرنا</b>",
        f"<i>ریست کاپ‌ها: {_format_remaining(season_secs)} دیگه</i>",
    ]]
    lg = constants.league_for_cup(user.cup)
    nx = constants.next_league(user.cup)
    you = [
        f"{trophy} کاپ: <code>{user.cup:,}</code>",
        f"{lg['emoji']} لیگ: <b>{lg['name']}</b>",
    ]
    if nx:
        you.append(f"📈 <code>{max(0, nx['min_cup'] - user.cup):,}</code> کاپ تا <b>{nx['name']}</b>")
    wins = season_wins_line(getattr(user, "_season_wins", None))
    if wins:
        you.append(wins)
    sections.append(you)

    guard = []
    newbie = newcomer_left(user)
    if newbie > 0:
        guard.append(f"{get_emoji('def')} سپر تازه‌وارد: <b>{_format_remaining(newbie)}</b> مونده")
        guard.append("<i>توی این مدت کسی توی آرنا بهت حمله نمی‌کنه و حریف‌های خودت رباتن.</i>")
    if shield_secs > newbie:
        guard.append(f"{get_emoji('def')} سپر: <b>{_format_remaining(shield_secs)}</b> مونده")
    chests = chests or []
    ready = sum(1 for c in chests if c.status == "ready")
    if ready:
        guard.append(f"{get_emoji('gift')} <code>{ready}</code> جعبه آماده‌ی باز کردن")
    elif len(chests) >= 4:
        guard.append(f"{get_emoji('chest_arena')} جعبه‌ها پره · <code>{len(chests)}/4</code>")
    if guard:
        sections.append(guard)

    news = []
    if summary.get("lost"):
        news.append(f"📉 24 ساعت اخیر: <b>{summary['lost']}</b> بار غارت شدی")
        news.append(f"💸 از دست رفته: {get_emoji('coin')} {summary['gold']:,} · "
                    f"{get_emoji('dna')} {summary['dna']:,}")
    if summary.get("held"):
        news.append(f"{get_emoji('def')} دفاع موفق: <code>{summary['held']}</code> بار")
    if revenges:
        news.append(f"{get_emoji('battle')} <code>{len(revenges)}</code> انتقام در انتظار (مهلت ۳ روز)")
    if news:
        sections.append(news)
    return f"\n{_ARENA_DIV}\n".join("\n".join(sec) for sec in sections)


def _arena_home_keyboard(has_revenges: bool, chest_count: int = 0, ready_chests: int = 0) -> InlineKeyboardMarkup:
    # the counts are in the caption («جعبه‌ها (2/4): 1 آماده»), so the label stays short
    from bot.buttons import symmetric_markup

    chest_btn_text = "جعبه‌های آماده" if ready_chests > 0 else "جعبه‌ها"
    chest_emoji = "btn_chest_open" if ready_chests > 0 else "btn_chests"
    # every row is one button or a same-style pair (symmetric_markup); «فصل قبل» lives
    # under the weekly table now
    rows = [
        [btn("جستجوی حریف", emoji_key="btn_attack", style=BATTLE, callback_data="arena_find")],
        [
            btn("تیم حمله", emoji_key="btn_attack_team", style=PRIMARY, callback_data="arena_team"),
            btn("تیم دفاع", emoji_key="btn_defense_team", style=PRIMARY, callback_data="dteam:open"),
        ],
        [
            btn(chest_btn_text, emoji_key=chest_emoji, style=SHOP if ready_chests > 0 else NAV, callback_data="arena_chests:ar"),
            btn("جدول فصل", emoji_key="btn_rank", style=SHOP if ready_chests > 0 else NAV, callback_data="arena_top"),
        ],
    ]
    if has_revenges:
        rows.append([btn("انتقام‌ها", emoji_key="btn_revenges", style=DANGER, callback_data="arena_revenges")])
    rows.append([back_btn("menu:hub_battle", "بازگشت به نبرد")])
    return symmetric_markup(rows)


async def arena_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user, power, shield_secs, summary, week, season_secs, revenges, chests = await run_db(
        _arena_home_sync, update.effective_user
    )
    from game.media import get_feature_image_path
    photo = get_feature_image_path("arena")
    ready_count = sum(1 for c in chests if c.status == "ready")
    await send_screen(update,
        _arena_home_text(user, power, shield_secs, summary, week, season_secs, revenges, chests),
        photo=photo,
        parse_mode="HTML",
        reply_markup=_arena_home_keyboard(bool(revenges), chest_count=len(chests), ready_chests=ready_count),
    )


RECENT_OPPONENTS_KEY = "arena_recent_opps"
_RECENT_OPPONENTS_MAX = 5  # remember this many recent picks so users cycle through real players with high variety


def _find_sync(tg_user, exclude_ids=None):
    from bio_lab.models import Creature

    user, _ = get_or_create_user(tg_user)
    opponent = find_opponent(user, exclude_ids=exclude_ids)
    creature = Creature.objects.filter(owner=user, is_active=True).first()
    my_element = creature.element if creature is not None else None

    if opponent.get("is_fake"):
        loot, dna_win = constants.arena_loot_roll(user.cup)
    else:
        target_user = opponent["user"]
        loot, dna_win = constants.arena_real_loot(
            user.cup, target_user.coins, target_user.dna_fragments,
        )

    from game.energy import sync_energy

    cname = creature.name if creature is not None else "—"
    _with_serum(user)
    return (user, opponent, attack_power(user, vs_cup=opponent.get("cup")), loot, my_element,
            dna_win, cname, sync_energy(user))


def _with_serum(user) -> None:
    """Attach the «سرم خشم» toggle state for _render_opponent (it runs off the DB thread)."""
    from game import serums

    user._serum_rage = serums.moment(user, "rage")


async def arena_find_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str = "") -> None:
    query = update.callback_query
    await query.answer()
    recent = context.user_data.get(RECENT_OPPONENTS_KEY, [])
    try:
        user, opponent, my_power, loot, my_element, dna_win, cname, energy = await run_db(
            _find_sync, update.effective_user, recent
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    except Exception:  # noqa: BLE001 — never let a raid-matchmaking bug silently kill the button
        logger.exception("arena_find failed for user %s", update.effective_user.id)
        await query.answer("یه مشکل پیش اومد، دوباره امتحان کن.", show_alert=True)
        return

    context.user_data[PENDING_OPPONENT_KEY] = {
        "is_fake": opponent["is_fake"],
        "user_id": None if opponent["is_fake"] else opponent["user"].id,
        "label": opponent["label"],
        "creature_name": opponent.get("creature_name", "؟"),
        "defender_creature_id": opponent.get("defender_creature_id"),
        "cup": opponent["cup"],
        "power": opponent["power"],
        "element": opponent.get("element"),
        "loot_pool": opponent["loot_pool"],
        "loot_gold": loot,
        "loot_dna": dna_win,
    }
    # remember real picks so the next «حریف بعدی» skips them (fresh faces, and no
    # identical-screen no-op edit that made the button look dead).
    if not opponent["is_fake"]:
        recent = [i for i in recent if i != opponent["user"].id] + [opponent["user"].id]
        context.user_data[RECENT_OPPONENTS_KEY] = recent[-_RECENT_OPPONENTS_MAX:]
        context.user_data["arena_last_real_id"] = opponent["user"].id
    else:
        # When a bot is shown (e.g. breaking the loop after cycling through available players),
        # keep only the very last real player in exclude so the user doesn't immediately see the same player right after the bot,
        # but the rest of the pool is unlocked again.
        last_real = context.user_data.get("arena_last_real_id")
        context.user_data[RECENT_OPPONENTS_KEY] = [last_real] if last_real else []

    text, keyboard = _render_opponent(user, opponent, my_power, loot, my_element, dna_win, cname, energy)
    if note:
        text = f"{note}\n\n{text}"
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _team_choices_sync(tg_user):
    from game.workers import creature_status

    user, _ = get_or_create_user(tg_user)
    out = []
    from game.defense import attack_team

    for c in attack_team(user):   # the team's two strongest — the ones allowed to fight here
        # a creature that's mining/breeding can't be made active — flag it so the
        # player doesn't tap it for nothing (creature_status returns None when free)
        busy = (not c.is_active) and creature_status(user, c) is not None
        out.append((c.id, c.name, c.element, active_power_of(c), c.is_active, busy))
    return out


def active_power_of(creature):
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    return creature_power(creature, get_equipped_items(creature))


async def arena_swap_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the player's team so they can fight THIS opponent with a different creature —
    the opponent stays exactly the same, only your fighter changes."""
    query = update.callback_query
    if context.user_data.get(PENDING_OPPONENT_KEY) is None:
        await query.answer("اول یه حریف پیدا کن.", show_alert=True)
        return
    choices = await run_db(_team_choices_sync, update.effective_user)
    await query.answer()
    rows = []
    for cid, name, element, power, is_active, busy in choices:
        tag = "🟢 " if is_active else ("⛔ " if busy else "🦖 ")
        elem_lbl = constants.ELEMENT_LABELS.get(element, "")
        note = " (مشغول)" if busy else ""
        rows.append([btn(f"{tag}{name} ({elem_lbl}) · {power:,}{note}",
                         style=BATTLE, callback_data=f"arena_swap_pick:{cid}")])
    rows.append([back_btn("arena_swap_back", "بازگشت به حریف")])
    await safe_edit_message_text(
        query,
        "🔄 <b>کدوم موجود با این حریف بجنگه؟</b>\nحریف عوض نمی‌شه؛ فقط موجودِ خودت. "
        "عنصری رو انتخاب کن که برتری بگیره: برتری عنصری یعنی +20% قدرت.",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )


def _swap_rerender_sync(tg_user, creature_id, pending):
    from bio_lab.models import Creature
    from game.creature import set_active_creature
    from game.energy import sync_energy

    user, _ = get_or_create_user(tg_user)
    if creature_id is not None:
        from game.defense import check_attack_pick

        check_attack_pick(user, creature_id)     # only the attack team's strongest two
        set_active_creature(user, creature_id)  # may raise GameError if the creature is busy
    creature = Creature.objects.filter(owner=user, is_active=True).first()
    if creature is None:
        raise GameError("اول یه موجود فعال انتخاب کن.")
    from game import serums

    account_power(user)   # counted again: the card's «کاپ در صورت باخت» depends on it
    vs_cup = pending.get("cup")
    my_power = round(active_power_of(creature) * serums.peek(user, "rage", vs_cup=vs_cup))   # «سرم خشم» armed
    # keep the loot fixed to what was rolled when this opponent was found (swapping your
    # fighter must not re-roll the prize)
    if pending.get("loot_gold") is None:
        loot, dna_from_pending = constants.arena_loot_roll(user.cup)
        pending["loot_gold"], pending["loot_dna"] = loot, dna_from_pending
    dna_win = pending["loot_dna"]

    # a bot opponent is fixed when it is found; a REAL one answers with its «تیم دفاع»: the
    # best defender against the creature you have now (game/defense.py), told when it changes
    defense_note = repick_defender(user, creature, my_power, pending)
    opp_elem = pending.get("element")
    opp_cname = pending.get("creature_name", "؟")

    opponent = {
        "is_fake": pending["is_fake"], "user": None, "user_id": pending.get("user_id"),
        "label": pending["label"],
        "creature_name": opp_cname, "cup": pending["cup"],
        "power": pending["power"], "element": opp_elem,
        "loot_pool": pending["loot_pool"],
        "loot_gold": pending["loot_gold"], "loot_dna": pending["loot_dna"],
        "defense_note": defense_note,
    }
    loot = pending["loot_gold"]
    _with_serum(user)
    return user, opponent, my_power, loot, creature.element, dna_win, creature.name, sync_energy(user)


def repick_defender(user, creature, my_power: int, pending: dict) -> str:
    """Re-pick a real opponent's defender for the creature `user` fights with now and update
    the card (`pending`) in place. Returns the «مدافع عوض شد» note, or "" when it stayed."""
    if pending.get("is_fake") or not pending.get("user_id"):
        return ""
    from bio_lab.models import User as UserModel
    from game.defense import pick_defender, swap_note

    target = UserModel.objects.filter(id=pending["user_id"]).first()
    if target is None:
        return ""
    tc, tc_power = pick_defender(target, creature, my_power)
    if tc is None:
        return ""
    old_id, old_name = pending.get("defender_creature_id"), pending.get("creature_name") or "مدافع قبلی"
    pending.update({"defender_creature_id": tc.id, "creature_name": creature_name(tc),
                    "power": tc_power, "element": tc.element})
    if old_id and old_id != tc.id:
        return swap_note(old_name, pending["creature_name"], tc.element)
    return ""


def _serum_toggle_sync(tg_user, vs_cup=None):
    from game import serums

    user, _ = get_or_create_user(tg_user)
    return serums.toggle(user, "rage", vs_cup=vs_cup)


async def arena_serum_lock_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Locked serum button on a 4000+ cup target — explain, don't arm."""
    from game import serums

    await update.callback_query.answer(serums.TARGET_NO_SERUM_TEXT, show_alert=True)


async def arena_serum_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«استفاده از سرم خشم» on the opponent screen: choose it for this attack, or put it back."""
    from bot.handlers.serums import moment_toast

    query = update.callback_query
    pending = context.user_data.get(PENDING_OPPONENT_KEY)
    if pending is None:
        await query.answer("این حریف دیگه در دسترس نیست.", show_alert=True)
        return
    try:
        m = await run_db(_serum_toggle_sync, update.effective_user, pending.get("cup"))
        args = await run_db(_swap_rerender_sync, update.effective_user, None, pending)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(moment_toast(m, "rage"))
    text, keyboard = _render_opponent(*args)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def arena_swap_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = context.user_data.get(PENDING_OPPONENT_KEY)
    if pending is None:
        await query.answer("این حریف دیگه در دسترس نیست.", show_alert=True)
        return
    creature_id = int(query.data.split(":")[1]) if ":" in query.data else None
    try:
        args = await run_db(_swap_rerender_sync, update.effective_user, creature_id, pending)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("موجودت عوض شد.")
    text, keyboard = _render_opponent(*args)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def arena_swap_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Return to the opponent screen without changing the fighter."""
    query = update.callback_query
    pending = context.user_data.get(PENDING_OPPONENT_KEY)
    if pending is None:
        await query.answer("این حریف دیگه در دسترس نیست.", show_alert=True)
        return
    try:
        args = await run_db(_swap_rerender_sync, update.effective_user, None, pending)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, keyboard = _render_opponent(*args)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _opp_ref(opponent) -> str:
    """A durable button token for an opponent: the real player's user id, or 'f' for a
    procedurally-generated bot. Lets the attack button rebuild the opponent from the DB
    when the in-memory pending is missing. Handles both the raw find_opponent dict
    (has 'user') and the stored pending dict (has 'user_id')."""
    if opponent.get("is_fake"):
        return "f"
    uid = opponent.get("user_id")
    if uid is None and opponent.get("user") is not None:
        uid = opponent["user"].id
    return str(uid) if uid is not None else "f"


def _render_opponent(user, opponent, my_power, loot, my_element, dna_win,
                     cname="—", energy=None) -> tuple[str, InlineKeyboardMarkup]:
    """The 'opponent found' arena screen — shared by matchmaking and the «بازگشت» from
    the opponent-details view so the same screen is rebuilt identically."""
    from bot.handlers.private import element_advantage_line
    from game.energy import get_max_energy, sync_energy

    if energy is None:
        energy = sync_energy(user)
    max_en = get_max_energy(user)
    opp_element = opponent.get("element")
    my_elem_tag = f" · {constants.element_label(my_element)}" if my_element else ""
    opp_elem_tag = f" · {constants.element_label(opp_element)}" if opp_element else ""
    adv = element_advantage_line(my_element, opp_element)
    win_cup = cup_delta(user, opponent["cup"], True, my_power)
    loss_cup = cup_delta(user, opponent["cup"], False, my_power)
    alliance_str = f" <i>(🤝 {opponent['alliance']})</i>" if opponent.get("alliance") else ""
    trophy = get_emoji("trophy")
    cost = constants.ARENA_ATTACK_ENERGY_COST
    # same order as the hunt card: you → opponent → element → reward → cost
    # two «6-2» lines at most (owner's rule): title | the match-up | what's at stake, the
    # groups inside a part split by blank lines
    lines = [
        f"{get_emoji('battle')} <b>آرنا · حریف پیدا شد</b>",
        dividers.line(),
        *([opponent["defense_note"], ""] if opponent.get("defense_note") else []),
        # ONE fact per line (owner's rule for this card): never «power · cup» or the whole loot on one line
        f"🦅 موجود شما: <b>{cname}</b>{my_elem_tag}",
        f"💪 قدرت شما: <code>{my_power:,}</code>",
        f"{trophy} کاپ شما: <code>{user.cup:,}</code>",
        "",
        f"👤 حریف: <b>{opponent['label']}</b>{alliance_str}",
        f"{get_emoji('opponent_creature', '👹')} موجود حریف: <b>{opponent.get('creature_name', '؟')}</b>{opp_elem_tag}",
        f"💀 قدرت حریف: <code>{opponent['power']:,}</code>",
        f"{trophy} کاپ حریف: <code>{opponent['cup']:,}</code>",
    ]
    lines.append("")
    if adv:
        lines.append(adv)
    # the duel is deterministic (constants.duel_attacker_wins), so say who wins up front
    if constants.duel_attacker_wins(my_power, my_element, opponent["power"], opp_element):
        verdict = "✅ <b>با این موجود می‌بری!</b>"
    else:
        verdict = "❌ <b>این حریف از موجودت قوی‌تره</b>\n<i>«تعویض» یا «حریف بعدی» رو بزن.</i>"
    lines.append(verdict)
    from bot.handlers.serums import moment_btn, moment_lines, moment_locked_btn, moment_locked_lines
    from game import serums as _serums

    serum = getattr(user, "_serum_rage", None)
    serum_locked = _serums.arena_target_blocks_rage(opponent.get("cup"))
    if serum_locked and serum:
        lines += [""] + moment_locked_lines("rage")
    elif serum:
        lines += [""] + moment_lines(serum)
    lines += [
        dividers.line(),
        f"{get_emoji('gift')} <b>جایزه برد</b>",
        f"{get_emoji('coin')} طلا: <code>+{loot:,}</code>",
        f"{get_emoji('dna')} دی‌ان‌ای: <code>+{dna_win:,}</code>",
        f"{trophy} کاپ: <code>+{win_cup}</code>",
        "",
        f"{trophy} کاپ در صورت باخت: <code>{loss_cup}</code>",
        *([] if loss_cup else [WEAK_FIGHTER_NOTE]),
        f"{get_emoji('energy')} انرژی شما: <code>{energy}</code>/<code>{max_en}</code>",
    ]
    rows = [[btn(f"حمله · {cost} انرژی", emoji_key="btn_attack", style=BATTLE, callback_data=f"arena_attack:{_opp_ref(opponent)}")]]
    if serum_locked and serum:
        rows.append([moment_locked_btn("rage")])
    else:
        sbtn = moment_btn(serum, "arena_srm")
        if sbtn:
            rows.append([sbtn])
    rows += [
        [
            details_btn("arena_opp_details", "جزئیات"),
            btn("تعویض", emoji_key="btn_swap", style=NAV, callback_data="arena_swap"),
            btn("حریف بعدی", emoji_key="btn_recheck", style=NAV, callback_data="arena_find"),   # rightmost: the one pressed most
        ],
        [back_btn("menu:arena", "بازگشت به آرنا")],
    ]
    keyboard = InlineKeyboardMarkup(rows)
    return "\n".join(lines), keyboard


# under a «0 cups» loss (game/fairplay.py)
WEAK_FIGHTER_NOTE = (f"<i>هیولات زیر {round(constants.ARENA_FAIR_RATIO * 100)}% قدرت قوی‌ترین هیولاته؛ "
                     "اگه ببازی، کاپ هیچ‌کس عوض نمی‌شه.</i>")
WEAK_FIGHTER_LOST = (f"<i>با هیولایی زیر {round(constants.ARENA_FAIR_RATIO * 100)}% قدرت قوی‌ترین هیولات جنگیدی؛ "
                     "کاپ هیچ‌کس عوض نشد.</i>")


def season_wins_line(wins: int | None) -> str | None:
    """Progress to the wins the season rewards need (None = this season doesn't need any)."""
    if wins is None:
        return None
    need = constants.SEASON_REWARD_MIN_WINS
    if wins >= need:
        return f"{get_emoji('confirm')} شرط جایزه‌ی فصل: <code>{need}/{need}</code> برد"
    return f"{get_emoji('battle')} شرط جایزه‌ی فصل: <code>{wins}/{need}</code> برد آرنا"


_ARENA_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _opponent_details_sync(pending: dict) -> dict:
    """Full readout of the matched opponent — level, stars, every equipped item with
    its rarity/enhancement, the gear's power contribution, and body-part upgrades.
    Bots have no creature row, so they only report power/element."""
    from bio_lab.models import Creature, User
    from game.creature import effective_stats
    from game.equipment import get_equipped_items

    def _bot(pending):
        from game.arena import _bot_display_tier

        rarity, star = _bot_display_tier(int(pending.get("cup", 0)))
        return {"is_fake": True, "label": pending["label"], "power": pending["power"],
                "element": pending.get("element"), "alliance": None,
                "rarity": constants.RARITY_LABELS.get(rarity, rarity), "star_level": star}

    if pending.get("is_fake") or not pending.get("user_id"):
        return _bot(pending)

    target = User.objects.filter(id=pending["user_id"]).first()
    # resolve the alliance name in this sync context (a lazy FK load on the event loop
    # would raise SynchronousOnlyOperation)
    alliance_name = target.alliance.name if (target and target.alliance_id) else None
    creature = None
    if target is not None and pending.get("defender_creature_id"):
        creature = Creature.objects.filter(owner=target, id=pending["defender_creature_id"]).first()
    if creature is None and target is not None:
        creature = Creature.objects.filter(owner=target, is_active=True).first()
    if creature is None:
        d = _bot(pending)
        d["alliance"] = alliance_name
        return d

    items = get_equipped_items(creature)
    stats = effective_stats(creature, items)
    bare_power = creature_power(creature, [])
    full_power = creature_power(creature, items)
    gear = [
        {
            "slot": constants.EQUIPMENT_SLOT_LABELS.get(it.slot, it.slot),
            "name": it.name,
            "rarity": constants.RARITY_LABELS.get(it.rarity, it.rarity),
            "level": it.level,
        }
        for it in items
    ]
    parts = [
        (constants.BODY_PARTS["fangs"]["label"], creature.fangs_lvl),
        (constants.BODY_PARTS["armor"]["label"], creature.armor_lvl),
        (constants.BODY_PARTS["wings"]["label"], creature.wings_lvl),
        (constants.BODY_PARTS["poison"]["label"], creature.poison_lvl),
    ]
    return {
        "is_fake": False,
        "label": pending["label"],
        "alliance": alliance_name,
        "name": creature_name(creature),
        "breed": creature.name,
        "element": creature.element,
        "rarity": constants.RARITY_LABELS.get(creature.rarity, creature.rarity),
        "level": creature.level,
        "star_level": creature.star_level,
        "stats": stats,
        "gear": gear,
        "gear_power": full_power - bare_power,
        "full_power": full_power,
        "parts": parts,
    }


async def arena_opp_details_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = context.user_data.get(PENDING_OPPONENT_KEY)
    if pending is None:
        await query.answer("اول «پیدا کردن حریف» رو بزن.", show_alert=True)
        return
    await query.answer()
    d = await run_db(_opponent_details_sync, pending)
    keyboard = InlineKeyboardMarkup([[back_btn("arena_opp_back", "بازگشت به حریف")]])
    await safe_edit_message_text(query, opponent_details_text(d), parse_mode="HTML", reply_markup=keyboard)


def opponent_details_text(d: dict, *, show_header: bool = True) -> str:
    """Render a full opponent readout from _opponent_details_sync's dict. Shared with
    the group «اتک» flow so both show the same detailed card. `show_header` controls the
    lab-name + alliance lines — the defense report already shows them in its summary, so
    it passes False to avoid printing them twice."""
    alliance_line = (
        f"{get_emoji('alliance')} اتحاد: <b>{d['alliance']}</b>\n" if d.get("alliance") else "🚫 بدون اتحاد\n"
    )
    header = (f"🏭 <b>{d['label']}</b>\n{alliance_line}") if show_header else ""
    if d["is_fake"]:
        tier = f"🏷 نایابی: <b>{d['rarity']}</b>\n⭐ ستاره: <b>{'⭐' * d['star_level']}</b>\n" if d.get("rarity") else ""
        elem = f"🔮 عنصر: <b>{constants.element_label(d['element'])}</b>\n" if d.get("element") else ""
        return (
            f"🔍 <b>جزئیات حریف</b>\n\n{header}"
            f"{tier}"
            f"💪 قدرت کل: <code>{d['power']:,}</code>\n"
            f"{elem}\n"
            "<i>این یک آزمایشگاه هوش‌مصنوعی هم‌رده‌ی کاپ شماست — هرچه کاپ شما بالاتر باشد، قوی‌تر و مجهزتر است "
            "(نزدیک کاپ ۴۰۰۰ به بالاترین سطح رسیده و شکست‌ناپذیر می‌شود).</i>"
        )
    s = d["stats"]
    lines = ["🔍 <b>جزئیات حریف</b>", _ARENA_DIV]
    if show_header:
        lines.append(f"🏭 <b>{d['label']}</b>")
        lines.append(f"{get_emoji('alliance')} اتحاد: <b>{d['alliance']}</b>" if d.get("alliance") else "🚫 بدون اتحاد")
        lines.append("")
    lines.append(f"{get_emoji('creature')} <b>{d['name']}</b> · {constants.element_label(d['element'])}")
    if d.get("breed") and d["breed"] != d["name"]:
        lines.append(f"🧬 نژاد: <b>{d['breed']}</b>")
    lines += [
        f"⭐ ستاره: <b>{'⭐' * d['star_level']}</b>",
        f"🏷 نایابی: <b>{d['rarity']}</b>",
        f"🎖 سطح: <code>{d['level']}</code>",
        f"💪 قدرت کل: <code>{d['full_power']:,}</code>",
        f"⚙️ قدرت تجهیزات: <code>+{d['gear_power']:,}</code>",
        "",
        "📊 <b>مشخصات پایه:</b>",
        f"❤️ سلامت: <code>{s['hp']:,}</code>",
        f"⚔️ قدرت حمله: <code>{s['atk']:,}</code>",
        f"🛡 دفاع: <code>{s['def']:,}</code>",
        f"💨 سرعت: <code>{s['spd']:,}</code>",
    ]
    if s.get("poison"):
        lines.append(f"☠️ زهر: <code>{round(s['poison']):,}</code>")
    lines += [
        "",
        "<b>🦴 ارتقای اعضا:</b>",
    ]
    lines += [f"▫️ {label}: سطح <code>{lvl}</code>" for label, lvl in d["parts"]]
    lines.append("")
    if d["gear"]:
        lines.append("<b>🎒 تجهیزات:</b>")
        lines += [f"▫️ {g['slot']}: <b>{g['name']}</b> <code>+{g['level']}</code> (<i>{g['rarity']}</i>)" for g in d["gear"]]
    else:
        lines.append("<i>🎒 هیچ تجهیزاتی ندارد.</i>")
    return "\n".join(lines)


def _opponent_reshow_sync(tg_user, pending):
    from bio_lab.models import Creature

    user, _ = get_or_create_user(tg_user)
    creature = Creature.objects.filter(owner=user, is_active=True).first()
    my_element = creature.element if creature is not None else None
    if pending.get("loot_gold") is None:
        loot, dna_from_pending = constants.arena_loot_roll(user.cup)
        pending["loot_gold"], pending["loot_dna"] = loot, dna_from_pending
    from game.energy import sync_energy

    cname = creature.name if creature is not None else "—"
    _with_serum(user)
    return (user, attack_power(user, vs_cup=pending.get("cup")), pending["loot_gold"], my_element, pending["loot_dna"],
            cname, sync_energy(user))


async def arena_opp_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = context.user_data.get(PENDING_OPPONENT_KEY)
    if pending is None:
        await query.answer("اول «پیدا کردن حریف» رو بزن.", show_alert=True)
        return
    await query.answer()
    user, my_power, loot, my_element, dna_win, cname, energy = await run_db(_opponent_reshow_sync, update.effective_user, pending)
    text, keyboard = _render_opponent(user, pending, my_power, loot, my_element, dna_win, cname, energy)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


@transaction.atomic
def _attack_sync(tg_user, pending):
    # atomic so a refused attack (e.g. the opponent got shielded in the meantime, or a
    # rapid double-tap) rolls the energy spend back instead of burning it for nothing
    user, _ = get_or_create_user(tg_user)
    lock_row(user)  # two taps at once used to fight twice for one energy
    spend_energy(user, constants.ARENA_ATTACK_ENERGY_COST, "حمله")
    user.save(update_fields=["energy", "energy_updated_at"])

    opponent = dict(pending)
    if opponent["is_fake"]:
        opponent["user"] = None
    else:
        from bio_lab.models import User as UserModel

        target = UserModel.objects.filter(id=pending["user_id"]).first()
        if target is None:
            raise GameError("این حریف دیگه در دسترس نیست، یکی دیگه پیدا کن.")
        opponent["user"] = target

    result = attack(user, opponent)
    user.refresh_from_db()
    _, early = record_play_action(user, "arena_attack")
    result["early_play_diamonds"] = early
    completed_missions = check_missions(user, "arena_attack")
    return result, completed_missions


def _attacker_shield_secs_sync(tg_user) -> int:
    user, _ = get_or_create_user(tg_user)
    return shield_remaining_seconds(user)


def _reconstruct_pending_sync(tg_user, ref):
    """Rebuild a pending-opponent dict from a durable button ref when the in-memory one
    is gone (the bot restarted, or the player tapped an old card). `ref` is a real
    opponent's user id, or 'f' for a bot (then we just match a fresh opponent).
    Returns None when no opponent can be produced."""
    from bio_lab.models import Creature
    from bio_lab.models import User as UserModel

    user, _ = get_or_create_user(tg_user)
    if ref and ref != "f" and ref.lstrip("-").isdigit():
        target = UserModel.objects.filter(id=int(ref)).first()
        if target is None:
            raise OpponentUnavailableError("این حریف دیگه در دسترس نیست، یکی دیگه پیدا کن.")
        if user.alliance_id and target.alliance_id and user.alliance_id == target.alliance_id:
            raise OpponentUnavailableError("🤝 این بازیکن هم‌اتحادی شماست و امکان حمله به او وجود ندارد.")
        # an old card must obey the same matchmaking rules as a fresh search — otherwise a
        # saved card of a rich/weak player is a permanent attack bookmark (out of the cup
        # band, past rookie protection, or onto a banned account)
        rookie_gap = (user.cup >= 2000 and target.cup < 1000) or (user.cup < 1000 and target.cup >= 2000)
        if (
            target.id == user.id or target.is_banned or rookie_gap
            or abs(target.cup - user.cup) > constants.ARENA_MATCH_CUP_BAND
        ):
            raise OpponentUnavailableError("این حریف دیگه در محدوده‌ی کاپ تو نیست، یکی دیگه پیدا کن.")
        from game.defense import pick_defender

        mine = Creature.objects.filter(owner=user, is_active=True).first()
        tc, tc_power = pick_defender(target, mine, active_power(user))
        if tc is None:
            raise OpponentUnavailableError("این حریف دیگه موجود فعالی نداره، یکی دیگه پیدا کن.")
        loot_gold, loot_dna = constants.arena_real_loot(user.cup, target.coins, target.dna_fragments)
        return {
            "is_fake": False, "user_id": target.id, "label": lab_display(target),
            "creature_name": creature_name(tc), "defender_creature_id": tc.id,
            "cup": target.cup, "power": tc_power,
            "element": tc.element, "loot_pool": target.coins,
            "loot_gold": loot_gold, "loot_dna": loot_dna,
        }
    # a bot (or an unparseable ref) → match a fresh opponent at the attacker's cup
    opp = find_opponent(user)
    if opp is None:
        return None
    if opp.get("is_fake"):
        loot_gold, loot_dna = constants.arena_loot_roll(user.cup)
    else:
        loot_gold, loot_dna = constants.arena_real_loot(
            user.cup, opp["user"].coins, opp["user"].dna_fragments,
        )
    return {
        "is_fake": opp["is_fake"],
        "user_id": None if opp["is_fake"] else opp["user"].id,
        "label": opp["label"], "creature_name": opp.get("creature_name", "؟"),
        "defender_creature_id": opp.get("defender_creature_id"),
        "cup": opp["cup"], "power": opp["power"], "element": opp.get("element"),
        "loot_pool": opp["loot_pool"], "loot_gold": loot_gold, "loot_dna": loot_dna,
    }


async def _rematch_after_unavailable(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The chosen opponent can't be attacked (shielded, gone, lost their creature, or an
    ally) — drop the stale pending and show a freshly-matched opponent with a heads-up
    note, so the player is never stuck on an un-attackable target."""
    context.user_data.pop(PENDING_OPPONENT_KEY, None)
    await arena_find_callback(
        update, context,
        note="⚠️ حریف قبلی الان قابل حمله نیست (سپر گرفت یا در دسترس نیست) — یه حریف تازه برات پیدا شد:",
    )


async def arena_attack_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    # callback_data is "arena_attack[:<ref>][:c]" — <ref> is the opponent token (real
    # user id, or 'f' for a bot) and ":c" marks the shield-warning confirmation.
    parts = query.data.split(":")[1:]
    confirmed = bool(parts) and parts[-1] == "c"
    ref_parts = [p for p in parts if p != "c"]
    ref = ref_parts[0] if ref_parts else None

    # If the attacker currently holds a shield, warn FIRST — attacking spends
    # SHIELD_ATTACK_COST_HOURS off it, and players kept losing their shield without
    # realising it ("سپر مشکل داره، بازم اتک می‌خوریم"). Only attack once they accept.
    if not confirmed:
        shield_secs = await run_db(_attacker_shield_secs_sync, update.effective_user)
        if shield_secs > 0:
            await query.answer()
            confirm_cb = f"arena_attack:{ref}:c" if ref else "arena_attack:c"
            keyboard = InlineKeyboardMarkup([
                [
                    btn("تأیید حمله", emoji_key="btn_confirm", style=BATTLE, callback_data=confirm_cb),
                    btn(f"حفظ {constants.ARENA_SHIELD_LABEL}", emoji_key="btn_cancel", style=NAV, callback_data="arena_opp_back"),
                ]
            ])
            await safe_edit_message_text(
                query,
                f"⚠️ <b>الان {constants.ARENA_SHIELD_LABEL} داری</b> ({_fmt_hm(shield_secs)} مونده).\n"
                f"اگه حمله کنی <b>{constants.SHIELD_ATTACK_COST_HOURS} ساعت</b> از "
                f"<b>{constants.ARENA_SHIELD_LABEL}</b> کم می‌شه "
                f"(به {constants.GROUP_SHIELD_LABEL} کاری نداره) "
                "و ممکنه دوباره غارت بشی.\nبازم حمله می‌کنی؟",
                parse_mode="HTML", reply_markup=keyboard,
            )
            return

    # CLAIM the pending opponent up front (pop before the await), so a rapid double-tap
    # on «حمله» can't attack — and loot — the same opponent twice. On failure we put it
    # back so the player can retry. If the in-memory pending is gone, rebuild it from the
    # button's ref (survives bot restarts / stale cards — the reported bug).
    pending = context.user_data.pop(PENDING_OPPONENT_KEY, None)
    if pending is not None and ref and ref != _opp_ref(pending):
        # the tapped card belongs to an OLDER opponent than the one currently pending:
        # attack the one on the card (rebuilt below), not whoever is pending now
        context.user_data[PENDING_OPPONENT_KEY] = pending
        pending = None
    if pending is None and (not ref or ref == "f"):
        # a bot card with nothing pending = a second tap (the first already attacked) or
        # a restart. Don't silently fight a brand-new opponent — show a fresh card.
        await arena_find_callback(update, context, note="این کارت قدیمی بود؛ حریف تازه برات پیدا کردم.")
        return
    if pending is None:
        try:
            pending = await run_db(_reconstruct_pending_sync, update.effective_user, ref)
        except OpponentUnavailableError:
            # the specific opponent this (stale) card pointed at is gone/shielded/an ally
            # now — auto-rematch to a fresh one instead of leaving the player stuck
            await _rematch_after_unavailable(update, context)
            return
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        if pending is None:
            await query.answer("حریفی پیدا نشد، «حریف بعدی» رو بزن.", show_alert=True)
            return
    await query.answer()

    try:
        result, completed_missions = await run_db(_attack_sync, update.effective_user, pending)
    except OpponentUnavailableError:
        # opponent got shielded / lost their creature between find and attack (someone
        # raided them first) — don't dead-end; find a fresh opponent and show it
        await _rematch_after_unavailable(update, context)
        return
    except GameError as exc:
        from bot.handlers.energy import show_energy_error

        context.user_data[PENDING_OPPONENT_KEY] = pending  # restore for a retry
        if not await show_energy_error(query, exc):
            await query.answer(alert_text(exc), show_alert=True)
        return

    context.user_data[ARENA_DETAIL_KEY] = result.get("detail_log", "")

    # INSTANT defense report to the raided player (no 5-minute delay)
    from bot.handlers.notify import send_defense_report_now

    await send_defense_report_now(context, result.get("defense"))

    _ally = result.get("opponent_alliance")
    opp_alliance = f" <i>(🤝 {_ally})</i>" if _ally else ""

    loot_gold = result.get("loot", 0)
    loot_dna = result.get("dna", 0)
    league_gold = result.get("league_coins", 0)
    league_dna = result.get("league_dna", 0)

    def_name = result.get("defender_creature_name") or "موجود حریف"
    def_elem = result.get("defender_element")
    elem_lbl = constants.element_label(def_elem) if def_elem else ""

    sa = result.get("sa")
    sb = result.get("sb")
    if sa and sb:
        hp_a, max_a = sa["hp"], sa["max_hp"]
        icon_a = "💀" if hp_a <= 0 else "❤️"
        pct_a = round(100 * max(hp_a, 0) / max(1, max_a))
        bar_a = constants.render_bar(hp_a, max_a, width=10)
        hp_line_a = f"{icon_a}  {sa['name']} [{bar_a}] {pct_a}%"

        hp_b, max_b = sb["hp"], sb["max_hp"]
        icon_b = "💀" if hp_b <= 0 else "❤️"
        pct_b = round(100 * max(hp_b, 0) / max(1, max_b))
        bar_b = constants.render_bar(hp_b, max_b, width=10)
        hp_line_b = f"{icon_b}  {sb['name']} [{bar_b}] {pct_b}%"
    else:
        atk_name = result.get("attacker_creature_name", "موجود شما")
        if result["won"]:
            hp_line_a = f"❤️  {atk_name} [■■■■■■■■■■] 100%"
            hp_line_b = f"💀  {def_name} [□□□□□□□□□□] 0%"
        else:
            hp_line_a = f"💀  {atk_name} [□□□□□□□□□□] 0%"
            hp_line_b = f"❤️  {def_name} [■■■■■■■■■■] 100%"

    from bot import live

    ends = [100 * max(0, s["hp"]) / max(1, s["max_hp"]) for s in (sa, sb)] if sa and sb else [100, 0] if result["won"] else [0, 100]
    await live.play(update, context, live.fight(result.get("attacker_creature_name") or "کایجوی تو", def_name, *ends), key="arena")
    div = dividers.line()   # the result's two «6-2» lines
    coin_e, dna_e = get_emoji("coin"), get_emoji("dna")

    def _pair(gold: int, dna: int) -> str:
        """«💰 +N · 🧬 +N» on one line, skipping whichever side is zero."""
        bits = []
        if gold:
            bits.append(f"{coin_e} <code>+{gold:,}</code>")
        if dna:
            bits.append(f"{dna_e} <code>+{dna:,}</code>")
        return " · ".join(bits)

    elem_tag = f" [{elem_lbl}]" if elem_lbl else ""
    # win and loss share one frame: title → opponent → HP bars → what changed
    head = [
        *([result["defense_note"], ""] if result.get("defense_note") else []),
        f"👤 حریف: <b>{result['opponent_label']}</b>{opp_alliance}",
        f"{get_emoji('opponent_creature', '👹')} موجود حریف: <b>{def_name}</b>{elem_tag}",
        f"{hp_line_a}\n{hp_line_b}",
        div,
    ]
    cup_delta_val = result["cup_delta"]
    cup_sign = f"+{cup_delta_val}" if cup_delta_val > 0 else str(cup_delta_val)
    cup_line = f"{get_emoji('trophy')} کاپ: <code>{cup_sign}</code> (الان <code>{result['new_cup']:,}</code>)"
    if result["won"]:
        # one «غنیمت» line = the loot + what came from the rival's mines (owner, 2026-12-03:
        # no separate «از معدن‌های حریف» line)
        loot_gold += result.get("plundered_collector_gold", 0)
        loot_dna += result.get("plundered_collector_dna", 0)
        reward_lines = [
            f"{get_emoji('gift')} غنیمت: {coin_e} <code>+{loot_gold:,}</code> · {dna_e} <code>+{loot_dna:,}</code>",
        ]
        if league_gold or league_dna:
            lg_emoji = result.get("league_emoji", "🥉")
            lg_name = result.get("league_name", "")
            reward_lines.append(f"{lg_emoji} پاداش لیگ {lg_name}: {_pair(league_gold, league_dna)}")
        reward_lines.append(cup_line)
        if result.get("awarded_chest"):
            awarded = result["awarded_chest"]
            awarded_cfg = ARENA_CHEST_TIERS.get(awarded.chest_type, {})
            reward_lines.append(
                f"{get_emoji(f'chest_{awarded.chest_type}', awarded_cfg.get('emoji', '📦'))} <b>جعبه جدید:</b> {awarded_cfg.get('name', 'جعبه آرنا')} (جایگاه <code>{awarded.slot}</code>)"
            )

        body_lines = [f"{get_emoji('celebrate')} <b>پیروزی در نبرد آرنا!</b>", div] + head + reward_lines
    else:
        body_lines = ["😔 <b>شکست در نبرد آرنا!</b>", div] + head + [cup_line]
        if result.get("weak_loss"):
            body_lines.append(WEAK_FIGHTER_LOST)
    from game.daily import early_play_note

    early = early_play_note(int(result.get("early_play_diamonds") or 0))
    if early:
        body_lines.append(early.strip())
    body = "\n".join(body_lines)

    # the loop action first («حریف بعدی»), then the look-ups, then back
    buttons = [[btn("حریف بعدی", emoji_key="btn_attack", style=BATTLE, callback_data="arena_find")]]
    info_row = [details_btn("arena_detail", "جزئیات حمله")]
    if result.get("awarded_chest"):
        info_row.append(btn("جعبه‌ها", emoji_key="btn_chests", style=SHOP, callback_data="arena_chests:ar"))
    buttons.append(info_row)
    buttons.append([back_btn("menu:arena", "بازگشت به آرنا")])
    keyboard = InlineKeyboardMarkup(buttons)
    await safe_edit_message_text(
        query,
        body,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def arena_detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    detail = context.user_data.get(ARENA_DETAIL_KEY)
    if not detail:
        await query.answer("جزییاتی ذخیره نشده — یه حمله‌ی تازه بزن.", show_alert=True)
        return
    await query.answer()
    keyboard = InlineKeyboardMarkup([[back_btn("menu:arena", "بازگشت به آرنا")]])
    await safe_edit_message_text(query, detail, parse_mode="HTML", reply_markup=keyboard)


# ── shared: view any player's active-creature details (defense reports + revenge) ─
def _user_details_sync(user_id: int) -> dict:
    from bio_lab.models import Creature, User
    from bio_lab.repository import lab_display
    from game.equipment import get_equipped_items

    u = User.objects.filter(id=user_id).first()
    if u is None:
        return {"is_fake": True, "label": "این بازیکن", "power": 0, "element": None}
    creature = Creature.objects.filter(owner=u, is_active=True).first()
    power = creature_power(creature, get_equipped_items(creature)) if creature else 0
    element = creature.element if creature else None
    return _opponent_details_sync({
        "is_fake": creature is None, "user_id": user_id,
        "label": lab_display(u), "power": power, "element": element,
    })


async def defense_opp_details_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«🔍 جزییات حریف» from a defense report or the revenge list — shows the
    attacker's active creature (level/stars/gear/parts)."""
    query = update.callback_query
    user_id = int(query.data.split(":")[1])
    await query.answer()
    d = await run_db(_user_details_sync, user_id)
    rows = [[back_btn("arena_revenges", "بازگشت به انتقام‌ها")]]
    # this screen replaces the report: its «انتقام» stays (a list of several attackers has
    # one button per attacker, so there it's the list's job)
    markup = getattr(query.message, "reply_markup", None)
    revenge = [b.callback_data for row in (markup.inline_keyboard if markup else ()) for b in row
               if (b.callback_data or "").startswith("arena_revenge:")]
    if len(revenge) == 1:
        rows.insert(0, [revenge_btn(revenge[0])])
    await safe_edit_message_text(query, opponent_details_text(d), parse_mode="HTML",
                                 reply_markup=InlineKeyboardMarkup(rows))


# ── Revenge panel ─────────────────────────────────────────────────────────────

def _revenges_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    now = tz.now()
    items = []
    for log in revengeable_attacks(user):
        atk = log.attacker
        items.append({
            "log_id": log.id,
            "attacker_id": log.attacker_id,
            "name": log.attacker_label or (lab_display(atk) if atk else "یه مهاجم"),
            "power": log.attacker_power or 0,
            "loot": log.loot_gold or 0,
            "won": log.attacker_won,
            "hrs_left": max(0, int((log.created_at + datetime.timedelta(days=3) - now).total_seconds() // 3600)),
            "shield_secs": max(shield_remaining_seconds(atk), newcomer_left(atk)) if atk is not None else 0,
        })
    # revenge-able (unshielded) first, so the actionable ones are at the top
    items.sort(key=lambda it: (it["shield_secs"] > 0, -it["power"]))
    return user, items


async def arena_revenges_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user, items = await run_db(_revenges_sync, update.effective_user)

    if not items:
        keyboard = InlineKeyboardMarkup([[back_btn("menu:arena")]])
        await safe_edit_message_text(
            query,
            "⚔️ <b>انتقام‌ها</b>\n\nهیچ‌کس اخیراً بهت حمله نکرده — لیست خالیه.\n"
            "<i>هر حمله‌ی آرنایی که دفاعت رو شکست بده تا 3 روز اینجا قابل انتقامه — از هر نفر روزی حداکثر ۲ بار.</i>",
            parse_mode="HTML", reply_markup=keyboard,
        )
        return

    ready = [it for it in items if it["shield_secs"] <= 0]
    shielded = [it for it in items if it["shield_secs"] > 0]
    lines = [f"⚔️ <b>انتقام‌ها</b> — <code>{len(items)}</code> مورد (<code>{len(ready)}</code> آماده)", _ARENA_DIV]
    rows = []
    # with several attackers every row would read «انتقام | جزئیات» — number the entries
    # and the buttons so it's obvious which row belongs to whom
    numbered = len(ready) > 1
    for n, it in enumerate(ready, start=1):
        res = "غارتت کرد" if it["won"] else "دفاع کردی"
        loot = f" · {get_emoji('coin')} <code>−{it['loot']:,}</code>" if it["loot"] else ""
        tag = f"<code>{n}</code>. " if numbered else "🔴 "
        suffix = f" {n}" if numbered else ""
        lines.append(
            f"{tag}<b>{it['name']}</b> · {get_emoji('power')} <code>{it['power']:,}</code>\n"
            f"  {res}{loot} · ⏳ <code>{it['hrs_left']}</code> ساعت مهلت"
        )
        row = [revenge_btn(f"arena_revenge:{it['log_id']}", f"انتقام{suffix}")]
        if it["attacker_id"]:
            row.append(details_btn(f"defrep_opp:{it['attacker_id']}", f"جزئیات{suffix}"))
        rows.append(row)
    if shielded:
        lines.append("\n🛡 <b>سپر دارند</b> <i>(تا تمام نشود نمی‌شود انتقام گرفت):</i>")
        for it in shielded:
            lines.append(
                f"▫️ <b>{it['name']}</b> · {get_emoji('power')} <code>{it['power']:,}</code>"
                f" · ⏳ <code>{_fmt_hm(it['shield_secs'])}</code>"
            )

    rows.append([back_btn("menu:arena", "بازگشت به آرنا")])
    await safe_edit_message_text(
        query, "\n".join(lines), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )


def _revenge_find_sync(tg_user, log_id: int):
    user, _ = get_or_create_user(tg_user)
    try:
        log = AttackLog.objects.select_related("attacker").get(
            id=log_id, defender=user, revenge_taken=False, is_fake_defender=False, from_group=False, attacker_won=True
        )
    except AttackLog.DoesNotExist:
        raise GameError("این انتقام دیگه در دسترس نیست.")
    from game.arena import assert_can_revenge

    assert_can_revenge(user, log.attacker_id)

    if log.created_at < tz.now() - datetime.timedelta(days=3):
        raise GameError("مهلت 3 روزه‌ی انتقام گذشته.")

    from bio_lab.models import Creature
    from game.defense import pick_defender

    vs_cup = log.attacker.cup if log.attacker is not None else 0
    my_power = attack_power(user, vs_cup=vs_cup)
    mine = Creature.objects.filter(owner=user, is_active=True).first()
    opponent_power = pick_defender(log.attacker, mine, active_power(user))[1] if log.attacker else 0
    attacker_name = log.attacker_label or lab_display(log.attacker)
    _with_serum(user)
    return user, log, my_power, opponent_power, attacker_name


def _revenge_serum_sync(tg_user, log_id: int):
    from game import serums

    user, log, my_power, opp_power, attacker_name = _revenge_find_sync(tg_user, log_id)
    vs_cup = log.attacker.cup if log.attacker is not None else 0
    m = serums.toggle(user, "rage", vs_cup=vs_cup)
    user, log, my_power, opp_power, attacker_name = _revenge_find_sync(tg_user, log_id)
    return m, (user, log, my_power, opp_power, attacker_name)


async def arena_revenge_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The revenge screen; «arena_rsrm:<id>» first toggles «سرم خشم» for this revenge."""
    from bot.handlers.serums import moment_btn, moment_lines, moment_locked_btn, moment_locked_lines, moment_toast
    from game import serums as _serums

    query = update.callback_query
    log_id = int(query.data.split(":")[1])
    toggling = query.data.startswith("arena_rsrm:")

    try:
        if toggling:
            m, (user, log, my_power, opp_power, attacker_name) = await run_db(
                _revenge_serum_sync, update.effective_user, log_id
            )
        else:
            user, log, my_power, opp_power, attacker_name = await run_db(
                _revenge_find_sync, update.effective_user, log_id
            )
            m = None
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(moment_toast(m, "rage") if toggling else None)

    vs_cup = log.attacker.cup if log.attacker is not None else 0
    lines = [
        f"{get_emoji('battle')} <b>انتقام از {attacker_name}</b>",
        _ARENA_DIV,
        f"{get_emoji('power')} قدرت حریف: <code>{opp_power:,}</code>\n"
        f"{get_emoji('power')} قدرت شما: <code>{my_power:,}</code>\n"
        f"{get_emoji('energy')} هزینه نبرد: <code>{constants.ARENA_ATTACK_ENERGY_COST}</code> انرژی",
    ]
    if log.loot_gold:
        lines.append(f"{get_emoji('coin')} غنیمت قابل بازپس‌گیری: <code>{log.loot_gold:,}</code>")
    if getattr(log, "loot_dna", 0):
        lines.append(f"{get_emoji('dna')} دی‌ان‌ای: <code>{log.loot_dna:,}</code>")
    serum = getattr(user, "_serum_rage", None)
    serum_locked = _serums.arena_target_blocks_rage(vs_cup)
    if serum_locked and serum:
        lines += moment_locked_lines("rage")
        sbtn = moment_locked_btn("rage")
    else:
        lines += moment_lines(serum)
        sbtn = moment_btn(serum, f"arena_rsrm:{log_id}")
    keyboard = InlineKeyboardMarkup([
        [revenge_btn(f"arena_revenge_atk:{log_id}", "شروع انتقام")],
        *([[sbtn]] if sbtn else []),
        [back_btn("arena_revenges", "بازگشت به انتقام‌ها")],
    ])
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


@transaction.atomic
def _revenge_attack_sync(tg_user, log_id: int):
    from bio_lab.models import Creature
    user, _ = get_or_create_user(tg_user)

    log = mark_revenge_taken(log_id, user)
    if log is None:
        raise GameError("این انتقام قبلاً گرفته شده یا دیگه معتبر نیست.")

    if log.created_at < tz.now() - datetime.timedelta(days=3):
        raise GameError("مهلت 3 روزه‌ی انتقام گذشته.")

    target = log.attacker
    if target is None:
        raise GameError("حریف دیگه در دسترس نیست.")

    from game.defense import pick_defender

    mine = Creature.objects.filter(owner=user, is_active=True).first()
    target_creature, target_power = pick_defender(target, mine, active_power(user))

    spend_energy(user, constants.ARENA_ATTACK_ENERGY_COST, "انتقام")
    user.save(update_fields=["energy", "energy_updated_at"])

    opponent = {
        "is_fake": False,
        "user": target,
        "label": log.attacker_label or lab_display(target),
        "cup": target.cup,
        "power": target_power,  # same pick and number the revenge card showed
        "defender_creature_id": target_creature.id if target_creature else None,
        "loot_pool": target.coins,
    }
    result = attack(user, opponent, revenge=True)
    _, early = record_play_action(user, "arena_attack")
    result["early_play_diamonds"] = early
    # grant any arena mission just completed — the revenge path used to record the
    # action but skip this, so a mission finished by revenge paid out nothing
    result["missions"] = check_missions(user, "arena_attack")
    return result


async def arena_revenge_attack_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    log_id = int(query.data.split(":")[1])
    try:
        result = await run_db(_revenge_attack_sync, update.effective_user, log_id)
    except GameError as exc:
        from bot.handlers.energy import show_energy_error

        if not await show_energy_error(query, exc):
            await query.answer(alert_text(exc), show_alert=True)
        return

    from bot.handlers.notify import send_defense_report_now

    await send_defense_report_now(context, result.get("defense"))

    loot_gold = result.get("loot", 0)
    loot_dna = result.get("dna", 0)
    from bot import live

    sides = [result.get("sa"), result.get("sb")]
    ends = [100 * max(0, s["hp"]) / max(1, s["max_hp"]) for s in sides] if all(sides) else [100, 0] if result["won"] else [0, 100]
    await live.play(update, context, live.fight(result.get("attacker_creature_name") or "کایجوی تو",
                                                result.get("defender_creature_name") or "موجود حریف", *ends), key="arena")
    div = dividers.line()   # two «6-2» lines; the report uses blank lines
    report = "" if await live.off(update, "log") else f"{div}\n{result['log_text']}"

    if result["won"]:
        cup_sign = f"+{result['cup_delta']}" if result['cup_delta'] > 0 else str(result['cup_delta'])
        body = (
            f"{get_emoji('celebrate')} <b>انتقام گرفتی! پیروزی در نبرد!</b>\n"
            f"{div}\n"
            f"{get_emoji('gift')} <b>غنیمت دریافتی:</b>\n"
            f"{get_emoji('coin')} طلا: <code>+{loot_gold:,}</code>\n"
            f"{get_emoji('dna')} دی‌ان‌ای: <code>+{loot_dna:,}</code>\n"
            f"{get_emoji('trophy')} تغییر کاپ: <code>{cup_sign}</code> <i>(کاپ جدید: <code>{result['new_cup']:,}</code>)</i>\n"
            + report
        )
    else:
        cup_str = str(result['cup_delta'])
        body = (
            f"😔 <b>شکست — انتقام گرفته نشد</b>\n"
            f"{div}\n"
            f"🏆 تغییر کاپ: <code>{cup_str}</code> <i>(کاپ جدید: <code>{result['new_cup']:,}</code>)</i>\n"
            f"{WEAK_FIGHTER_LOST + chr(10) if result.get('weak_loss') else ''}"
            + report
        )

    keyboard = InlineKeyboardMarkup([
        [back_btn("menu:arena", "بازگشت به آرنا")],
    ])
    await query.answer("🟢 بردی!" if result["won"] else "🔴 باختی.")
    await safe_edit_message_text(
        query,
        body,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


# ── Leaderboard ───────────────────────────────────────────────────────────────

ARENA_TOP_PAGE_SIZE = 10
ARENA_TOP_LIMIT = 100  # 10 pages × 10 ranks


def _top_sync(user_id: int, page: int = 1):
    close_due_season()
    ranked = standings(ARENA_TOP_LIMIT)
    max_pages = ARENA_TOP_LIMIT // ARENA_TOP_PAGE_SIZE
    total_pages = max(1, min(max_pages, (len(ranked) + ARENA_TOP_PAGE_SIZE - 1) // ARENA_TOP_PAGE_SIZE))
    page = max(1, min(int(page or 1), total_pages))
    start = (page - 1) * ARENA_TOP_PAGE_SIZE
    chunk = ranked[start:start + ARENA_TOP_PAGE_SIZE]

    from bio_lab.models import User

    me_user = User.objects.filter(id=user_id).first()
    me = None
    if me_user is not None and not me_user.is_banned:
        hit = next((r for r in ranked if r["user"].id == user_id), None)
        me = {
            "rank": hit["rank"] if hit else cup_rank(me_user),
            "cup": me_user.cup,
        }
    return chunk, page, total_pages, current_week(), seconds_until_season_end(), me


def _arena_top_keyboard(page: int, total_pages: int) -> InlineKeyboardMarkup:
    nav: list = []
    if page > 1:
        nav.append(btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"arena_top:{page - 1}"))
    if page < total_pages:
        nav.append(btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"arena_top:{page + 1}"))
    rows: list[list] = []
    if nav:
        rows.append(nav)
    rows.append([btn("فصل قبل", emoji_key="btn_last_season", style=NAV, callback_data="arena_last_season")])
    rows.append([back_btn("menu:arena")])
    return InlineKeyboardMarkup(rows)


async def arena_top_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    raw = (query.data or "arena_top").split(":")
    page = int(raw[1]) if len(raw) > 1 and raw[1].isdigit() else 1
    data = await run_db(_top_sync, update.effective_user.id, page)
    await query.answer()
    text, kb = _arena_top_render(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _arena_top_render(data) -> tuple[str, InlineKeyboardMarkup]:
    """«جدول فصل» (the button and the group word «جدول آرنا»)."""
    ranked, page, total_pages, week, season_secs, me = data
    lo = (page - 1) * ARENA_TOP_PAGE_SIZE + 1
    hi = lo + ARENA_TOP_PAGE_SIZE - 1
    caption = (
        f"🏆 <b>جدول فصل <code>{week}</code></b><br/>"
        f"⏳ <b>{_format_remaining(season_secs)}</b> تا ریست · "
        f"رتبه <code>{lo}</code>–<code>{hi}</code> · صفحه <code>{page}/{total_pages}</code>"
    )
    if me is not None:
        caption += (
            f"<br/>📍 رتبه تو: <b><code>{me['rank']}</code></b> · "
            f"کاپ <code>{me['cup']:,}</code>"
        )
    if not ranked:
        text = rich_page(caption, "<p><i>هنوز کسی کاپ نگرفته — اولین نفر باش!</i></p>")
    else:
        medals = ["🥇", "🥈", "🥉"]
        rows = []
        for row in ranked:
            rank = medals[row["rank"] - 1] if row["rank"] <= 3 else str(row["rank"])
            rows.append([
                rank,
                f"<b>{lab_display(row['user'])}</b>",
                f"{row['cup']:,}",
            ])
        text = rich_page(caption, html_table(["#", "آزمایشگاه", "کاپ"], rows))
    return text, _arena_top_keyboard(page, total_pages)


def _last_season_sync():
    close_due_season()
    return last_season_results(10)


async def arena_last_season_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = await run_db(_last_season_sync)
    await query.answer()
    text, kb = _last_season_render(*data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _last_season_render(week, results) -> tuple[str, InlineKeyboardMarkup]:
    keyboard = InlineKeyboardMarkup([[back_btn("arena_top", "بازگشت به جدول فصل")]])
    if not results:
        return "🗓 هنوز هیچ فصلی تموم نشده — اولین ریست آخر همین فصله (هر دو هفته یک بار).", keyboard
    if brief.on():
        return "\n".join(["🗓 <b>نتایج فصل قبل</b>", *(f"{brief.place(r.rank - 1)} {mention(r.user)} · <code>{r.cup_before:,}</code>"
                                                      for r in results)]), keyboard
    medals = [get_emoji("medal_gold"), get_emoji("medal_silver"), get_emoji("medal_bronze")]
    lines = [f"🗓 <b>نتایج فصل <code>{week}</code></b>", _ARENA_DIV]
    for r in results:
        rank = medals[r.rank - 1] if r.rank <= 3 else f"{r.rank}."
        lines.append(f"{rank} {mention(r.user)}\n  🏆 کاپ: <code>{r.cup_before:,}</code> ➔ <code>{r.cup_after:,}</code>")
    return "\n".join(lines), keyboard


# ── Arena Chests UI ────────────────────────────────────────────────────────────

def _chest_content_lines(box: dict) -> list[str]:
    """The «what's inside» lines of a chest card (game.arena_chests.contents)."""
    label = constants.RARITY_LABELS
    lines = [
        f"{get_emoji('coin')} <code>{box['coins']:,}</code> طلا",
        f"{get_emoji('dna')} <code>{box['dna']:,}</code> دی‌ان‌ای",
    ]
    lo, hi = box["diamonds"]
    if hi:
        lines.append(f"{get_emoji('diamond')} <code>{lo}</code> تا <code>{hi}</code> الماس")
    lines.append(f"⚙️ <code>{box['dust']}</code> خاکه فلز "
                 f"(<code>{round(box['shard_chance'] * 100)}%</code> شانس یه خرده ستاره)")
    if box["creature_chance"] >= 1:
        what = f"{get_emoji('hunt')} <b>همیشه یه هیولا</b>"
    else:
        what = (f"{get_emoji('hunt')} <code>{round(box['creature_chance'] * 100)}%</code> شانس یه هیولا، "
                f"وگرنه یه تجهیزات")
    lines.append(what)
    if box["floor"] == box["best"]:
        quality = f"⭐ کیفیت: <b>{label[box['floor']]}</b>"
    else:
        quality = f"⭐ کیفیت: <b>{label[box['floor']]}</b> تا <b>{label[box['best']]}</b>"
    if box["mythic_chance"] is not None:
        quality += f" (شانس {label['mythic']}: <code>{round(box['mythic_chance'] * 100)}%</code>)"
    lines.append(quality)
    return lines


def _chests_panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    chests = get_user_chests(user)
    has_sub = is_subscription_active(user)
    # rem must be computed in sync — seconds_until_ready may touch user/sub ORM.
    rem = {c.id: seconds_until_ready(c, user=user) for c in chests}
    return user, chests, has_sub, rem


def _arena_chests_help_text(cup: int = 0) -> str:
    """Odds / unlock / contents — moved off the main panel into an inline Help screen."""
    from game.arena_chests import contents as chest_contents

    lines = [
        f"📖 <b>راهنمای جعبه‌های آرنا</b>",
        _ARENA_DIV,
        "هر برد آرنا یه جعبه می‌ده (اگه جایگاه خالی داشته باشی).",
        "کمیاب‌تر = جایزه بیشتر و زمان باز شدن طولانی‌تر.",
        "",
        "<b>انواع و شانس برد</b>",
    ]
    total = sum(t["weight"] for t in ARENA_CHEST_TIERS.values())
    for key, t in ARENA_CHEST_TIERS.items():
        share = f"{t['weight'] * 100 / total:g}"
        lines.append("")
        lines.append(
            f"{get_emoji(f'chest_{key}', t['emoji'])} <b>{t['name']}</b>\n"
            f"⏱ <code>{t['unlock_hours']}</code> ساعت · شانس برد <code>{share}٪</code>"
        )
        box = chest_contents(key, int(cup or 0))
        for row in _chest_content_lines(box):
            lines.append(f"   {row}")
    lines += [
        "",
        _ARENA_DIV,
        "<b>قواعد</b>",
        "• در هر لحظه فقط ۱ جعبه باز می‌شه؛ با اشتراک ویژه می‌تونی ۱ جعبه هم توی صف بذاری.",
        "• لیگِ لحظه‌ی برد روی طلا، دی‌ان‌ای و کیفیت اثر داره — نه لیگِ الان.",
        "• جزئیات جوایز هر لیگ رو از دکمهٔ «جوایز لیگ‌ها» ببین.",
    ]
    return "\n".join(lines)


def _render_chests_text(user, chests: list, has_sub: bool, rem: dict | None = None) -> str:
    if brief.on():
        lines = [f"📦 <b>جعبه‌های آرنا</b> · <code>{len(chests)}</code>/<code>{ARENA_CHEST_MAX_SLOTS}</code>"]
        for c in sorted(chests, key=lambda c: c.slot):
            cfg = ARENA_CHEST_TIERS.get(c.chest_type, {})
            state = ("🎁 <b>آماده‌ست!</b>" if c.status == "ready" else
                     f"⏳ {_format_remaining((rem or {}).get(c.id, 0))}" if c.status == "unlocking" else
                     "📋 توی صف" if c.status == "queued" else f"🔒 <code>{cfg.get('unlock_hours', 3)}</code> ساعت")
            lines.append(f"{c.slot}. {get_emoji(f'chest_{c.chest_type}', cfg.get('emoji', '📦'))} "
                         f"{cfg.get('name', c.chest_type).removeprefix('جعبه ').removeprefix('جعبه‌ی ')} · {state}")
        lines += ["", "یکی رو بزن تا باز شدنش شروع بشه." if any(c.status == "locked" for c in chests) else
                  "با برد آرنا جعبه می‌گیری." if not chests else "روی جعبه بزن."]
        return "\n".join(lines)
    lines = [
        f"{get_emoji('chest_arena')} <b>جعبه‌های نبرد آرنا</b>",
        _ARENA_DIV,
        "<i>برای درصدها و محتویات هر نوع جعبه، دکمهٔ راهنما رو بزن.</i>",
        _ARENA_DIV,
        f"<b>جایگاه‌های تو (حداکثر {ARENA_CHEST_MAX_SLOTS} جعبه):</b>\n",
    ]

    digit_emojis = {
        1: ("5845974321247297274", "1️⃣"),
        2: ("5843861725618642819", "2️⃣"),
        3: ("5843973811380167207", "3️⃣"),
        4: ("5846158858812136854", "4️⃣"),
    }

    slots_map = {c.slot: c for c in chests}
    for slot in range(1, 5):
        c = slots_map.get(slot)
        cid, num_fallback = digit_emojis.get(slot, ("", f"{slot}️⃣"))
        num_e = f'<tg-emoji emoji-id="{cid}">{num_fallback}</tg-emoji>' if cid else num_fallback
        if c:
            cfg = ARENA_CHEST_TIERS.get(c.chest_type, {})
            c_emoji = get_emoji(f"chest_{c.chest_type}", cfg.get("emoji", "📦"))
            name = cfg.get("name", c.chest_type)
            if c.status == "ready":
                st_text = f"{get_emoji('gift')} <b>آماده باز کردن!</b>"
            elif c.status == "unlocking":
                left = (rem or {}).get(c.id, 0)
                st_text = f"⏳ در حال باز شدن (<code>{_format_remaining(left)}</code> باقی‌مانده)"
            elif c.status == "queued":
                st_text = "📋 <b>در صف</b> (بعد از جعبه فعلی خودکار باز می‌شود)"
            else:
                st_text = f"{get_emoji('lock')} <b>قفل</b> (زمان بازگشایی: <code>{cfg.get('unlock_hours', 3)}</code> ساعت)"
            lines.append(f"{num_e} <b>جایگاه {slot}: {c_emoji} {name}</b>\n   ┘ وضعیت: {st_text}")
        else:
            lines.append(f"{num_e} <b>جایگاه {slot}: 🔘 خالی</b> <i>(با پیروزی در آرنا به دست می‌آید)</i>")

    lines.append("")
    lines.append(_ARENA_DIV)
    if has_sub:
        lines.append(f"{get_emoji('sub_vip')} <i>اشتراک ویژه فعال است — امکان در صف گذاشتن ۱ جعبه برای بازگشایی خودکار وجود دارد.</i>")
    else:
        lines.append(f"💡 <i>در هر زمان ۱ جعبه باز می‌شود. با {get_emoji('sub_vip')} اشتراک ویژه می‌توانید ۱ جعبه را در صف بگذارید.</i>")

    return "\n".join(lines)


def _render_chests_keyboard(
    chests: list,
    rem: dict | None = None,
    back: tuple[str, str] | None = ("menu:arena", "آرنا"),
) -> InlineKeyboardMarkup:
    rows = []
    slots_map = {c.slot: c for c in chests}
    for slot in range(1, 5):
        c = slots_map.get(slot)
        if c:
            cfg = ARENA_CHEST_TIERS.get(c.chest_type, {})
            name = cfg.get("name", c.chest_type)
            emoji_key = f"btn_chest_{c.chest_type}"
            if c.status == "ready":
                label = f"باز کردن {name} (اسلات {slot})"
                rows.append([btn(label, emoji_key="btn_chest_open", style=SHOP, callback_data=f"arena_chest_open:{c.id}")])
            else:
                if c.status == "unlocking":
                    st = f"⏳ {_format_remaining((rem or {}).get(c.id, 0))}"
                elif c.status == "queued":
                    st = "📋 در صف"
                else:
                    st = "🔒 قفل"
                label = f"جایگاه {slot}: {name} ({st})"
                rows.append([btn(label, emoji_key=emoji_key, style=NAV, callback_data=f"arena_chest_detail:{c.id}")])

    rows.append([
        btn("راهنما", emoji_key="btn_report", style=NAV, callback_data="arena_chest_help"),
        btn("جوایز لیگ‌ها", emoji_key="btn_chest_rewards", style=NAV, callback_data="arena_chest_rewards:silver"),
    ])
    if back is not None:
        rows.append([back_btn(back[0], f"بازگشت به {back[1]}")])
    return InlineKeyboardMarkup(rows)


def _chests_panel_back(update: Update, context) -> tuple[str, str] | None:
    """Parent for the chests screen — never a private-menu jump inside a group."""
    from bot import nav

    q = update.callback_query
    chat = update.effective_chat
    in_group = chat is not None and chat.type in ("group", "supergroup")
    # Always stamp origin (including groups): «arena_chests:bp» must return to انبار.
    nav.remember(
        context,
        "arena_chests",
        nav.origin_of(q.data if q else None, "arena_chests", "arena_chests", "bt"),
    )
    if in_group:
        return nav.group_safe_back(context, "arena_chests", "bp")
    return nav.back_of(context, "arena_chests", "ar")


async def arena_chests_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user, chests, has_sub, rem = await run_db(_chests_panel_sync, update.effective_user)
    text = _render_chests_text(user, chests, has_sub, rem)
    keyboard = _render_chests_keyboard(chests, rem, _chests_panel_back(update, context))

    from game.media import get_feature_image_path
    photo = get_feature_image_path("arena_chests")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _chest_help_cup_sync(tg_user) -> int:
    user, _ = get_or_create_user(tg_user)
    return int(user.cup or 0)


async def arena_chest_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    cup = await run_db(_chest_help_cup_sync, update.effective_user)
    await query.answer()
    await safe_edit_message_text(
        query,
        _arena_chests_help_text(cup),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [back_btn("arena_chests", "بازگشت به جعبه‌ها")],
        ]),
    )


def _chest_detail_sync(tg_user, chest_id: int):
    from bio_lab.models import ArenaChest
    from game.arena_chests import advance_user_chests, first_chest, speedup_diamond_cost as _speedup_cost
    user, _ = get_or_create_user(tg_user)
    advance_user_chests(user)
    chest = (
        ArenaChest.objects.select_related("user")
        .filter(id=chest_id, user=user)
        .first()
    )
    has_sub = is_subscription_active(user)
    active_unlocking = (
        ArenaChest.objects.filter(user=user, status="unlocking")
        .exclude(id=chest_id)
        .first()
    )
    cost = _speedup_cost(chest, user=user) if chest else 0
    rem = seconds_until_ready(chest, user=user) if chest else 0
    return user, chest, has_sub, active_unlocking, cost, rem, first_chest(user)


async def arena_chest_detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, answer: bool = True) -> None:
    from bot import live
    from game.arena_chests import FIRST_CHEST_SECONDS

    query = update.callback_query
    chest_id = int(query.data.split(":")[1])

    user, chest, has_sub, active_unlocking, cost, rem, first = await run_db(
        _chest_detail_sync, update.effective_user, chest_id,
    )
    if not chest:
        await query.answer("این جعبه پیدا نشد.", show_alert=True)
        return

    if answer:
        await query.answer()
    cfg = ARENA_CHEST_TIERS.get(chest.chest_type, ARENA_CHEST_TIERS["silver"])
    from game.arena_chests import contents as chest_contents
    box = chest_contents(chest.chest_type, chest.cup_at_drop)
    lg = constants.league_for_cup(chest.cup_at_drop)
    lines = [
        f"{get_emoji(f'chest_{chest.chest_type}', cfg['emoji'])} <b>{cfg['name']}</b> · جایگاه <code>{chest.slot}</code>",
        _ARENA_DIV,
        f"{get_emoji('trophy')} لیگ موقع برد: <b>{lg['name']}</b> (<code>{chest.cup_at_drop:,}</code> کاپ)",
        f"⏱ زمان باز شدن: <code>{FIRST_CHEST_SECONDS}</code> ثانیه · اولین جعبه‌ته!" if first
        else f"⏱ زمان باز شدن: <code>{cfg['unlock_hours']}</code> ساعت",
        "",
        "<b>🎁 توی این جعبه:</b>",
        *_chest_content_lines(box),
        "",
        "<i>هرچی لیگت بالاتر باشه، طلا و دی‌ان‌ای و کیفیت جعبه بیشتره. "
        "لیگِ لحظه‌ی برد حساب می‌شه، نه لیگِ الان.</i>",
        _ARENA_DIV,
    ]

    rows, base = [], len(lines)
    instant = btn("همین الان تمومش کن · رایگان", emoji_key="btn_chest_speedup", style=CONFIRM, callback_data=f"arena_chest_speedup:{chest.id}")
    if chest.status == "ready":
        lines.append(f"وضعیت: {get_emoji('gift')} <b>آماده باز کردن است!</b>")
        rows.append([btn("باز کردن جعبه", emoji_key="btn_chest_open", style=SHOP, callback_data=f"arena_chest_open:{chest.id}")])
    elif first and not active_unlocking:   # the newcomer's one: seconds, or one free tap without a question
        lines.append(f"وضعیت: {get_emoji('lock')} <b>قفل</b>" if chest.status == "locked" else "وضعیت: ⏳ در حال باز شدن")
        if chest.status == "locked":
            rows.append([btn("شروع بازگشایی", emoji_key="btn_chest_start", style=BATTLE, callback_data=f"arena_chest_start:{chest.id}")])
        rows.append([instant])
    elif chest.status == "unlocking":
        lines.append(f"وضعیت: ⏳ در حال باز شدن (<code>{_format_remaining(rem)}</code> باقی‌مانده · ساعت {live.at(rem)})")
        lines.append(f"⚡ <b>هزینه بازگشایی فوری:</b> <code>{cost}</code> الماس {get_emoji('diamond')}")
        rows.append([btn("بازگشایی فوری", emoji_key="btn_chest_speedup", style=SHOP, callback_data=f"arena_chest_speedup:{chest.id}")])
    elif chest.status == "queued":
        lines.append("وضعیت: 📋 <b>در صف بازگشایی</b> (بعد از اتمام جعبه فعلی خودکار باز می‌شود)")
        lines.append(f"⚡ <b>هزینه بازگشایی فوری:</b> <code>{cost}</code> الماس {get_emoji('diamond')}")
        rows.append([btn("بازگشایی فوری", emoji_key="btn_chest_speedup", style=SHOP, callback_data=f"arena_chest_speedup:{chest.id}")])
    else:  # locked
        lines.append(f"وضعیت: {get_emoji('lock')} <b>قفل</b> (نیازمند <code>{cfg['unlock_hours']}</code> ساعت زمان)")
        lines.append(f"⚡ <b>هزینه بازگشایی فوری:</b> <code>{cost}</code> الماس {get_emoji('diamond')}")
        if not active_unlocking:
            rows.append([btn("شروع بازگشایی", emoji_key="btn_chest_start", style=BATTLE, callback_data=f"arena_chest_start:{chest.id}")])
        else:
            if has_sub:
                rows.append([btn("در صف گذاشتن", emoji_key="btn_chest_queue", style=PRIMARY, callback_data=f"arena_chest_queue:{chest.id}")])
            else:
                lines.append("<i>⚠️ جعبه دیگری در حال باز شدن است.</i>")
        rows.append([btn("بازگشایی فوری", emoji_key="btn_chest_speedup", style=SHOP, callback_data=f"arena_chest_speedup:{chest.id}")])

    rows.append([back_btn("arena_chests", "بازگشت به جعبه‌ها")])

    photo = get_arena_chest_image_path(chest.chest_type, chest.status)
    keyboard = InlineKeyboardMarkup(rows)
    sent = await send_screen(update, "\n".join(lines), photo=photo, parse_mode="HTML", reply_markup=keyboard)
    if chest.status == "unlocking":
        rest = lines[base]

        def ticking(clock):
            lines[base] = rest if clock is None else f"وضعیت: ⏳ در حال باز شدن · <b><code>{clock}</code></b>"
            return "\n".join(lines), keyboard

        def finished():
            return (f"🎉 <b>«{cfg['name']}» باز شد!</b>\nبزن ببین توش چیه.", InlineKeyboardMarkup([
                [btn("باز کردن جعبه", emoji_key="btn_chest_open", style=SHOP, callback_data=f"arena_chest_open:{chest.id}")]]))

        live.tick(update, sent, rem, ticking, finished)


def _chest_start_sync(tg_user, chest_id: int):
    user, _ = get_or_create_user(tg_user)
    chest = start_unlock(user, chest_id)
    return chest, seconds_until_ready(chest, user=user)


async def arena_chest_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chest_id = int(query.data.split(":")[1])
    try:
        chest, secs = await run_db(_chest_start_sync, update.effective_user, chest_id)
        await query.answer("🔓 باز کردن جعبه شروع شد!")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from bot import live

    if secs <= 10:   # the first chest of a newcomer: they watch the lock give way
        name, total = ARENA_CHEST_TIERS.get(chest.chest_type, {}).get("name", "جعبه"), secs + 1
        free = InlineKeyboardMarkup([[btn("همین الان تمومش کن · رایگان", emoji_key="btn_chest_speedup", style=CONFIRM,
                                          callback_data=f"arena_chest_speedup:{chest_id}")]])
        if not await live.countdown(update, total, lambda left: (live.chest_frame(name, left, total), free)):
            return
    await arena_chest_detail_callback(update, context, answer=False)


def _chest_queue_sync(tg_user, chest_id: int):
    user, _ = get_or_create_user(tg_user)
    return queue_chest(user, chest_id)


async def arena_chest_queue_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chest_id = int(query.data.split(":")[1])
    try:
        await run_db(_chest_queue_sync, update.effective_user, chest_id)
        await query.answer("📋 جعبه در صف بازگشایی قرار گرفت!")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await arena_chest_detail_callback(update, context)


def _chest_speedup_info_sync(tg_user, chest_id: int):
    from bio_lab.models import ArenaChest
    from game.arena_chests import advance_user_chests, speedup_diamond_cost, ARENA_CHEST_TIERS
    user, _ = get_or_create_user(tg_user)
    advance_user_chests(user)
    chest = (
        ArenaChest.objects.select_related("user")
        .filter(id=chest_id, user=user)
        .first()
    )
    if not chest:
        raise GameError("این جعبه پیدا نشد.")
    cost = 0 if chest.status == "ready" else speedup_diamond_cost(chest, user=user)
    cfg = ARENA_CHEST_TIERS.get(chest.chest_type, ARENA_CHEST_TIERS["silver"])
    if cost == 0 and chest.status != "ready":
        speedup_with_diamonds(user, chest_id)   # nothing to pay (the newcomer's first one): nothing to ask
    return user, chest, cfg, cost


def _chest_speedup_sync(tg_user, chest_id: int):
    user, _ = get_or_create_user(tg_user)
    return speedup_with_diamonds(user, chest_id)


async def arena_chest_speedup_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chest_id = int(query.data.split(":")[1])
    try:
        user, chest, cfg, cost = await run_db(_chest_speedup_info_sync, update.effective_user, chest_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    if cost == 0:
        await arena_chest_open_callback(update, context)
        return
    await query.answer()
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید بازگشایی", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"arena_chest_speedup_do:{chest_id}"),
            btn("انصراف", emoji_key="btn_cancel", style=DANGER, callback_data=f"arena_chest_detail:{chest_id}"),
        ]
    ])
    from game.emoji import get_emoji
    await safe_edit_message_text(
        query,
        f"⚡ <b>باز کردن فوری {cfg['name']} (جایگاه <code>{chest.slot}</code>)</b>\n\n"
        f"{get_emoji('diamond')} <b>هزینه:</b> <code>{cost}</code> الماس\n"
        f"💎 <b>موجودی شما:</b> <code>{user.diamonds}</code> الماس"
        "\n\n"
        "<i>آیا از باز کردن فوری این جعبه با الماس مطمئن هستید؟</i>",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def arena_chest_speedup_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chest_id = int(query.data.split(":")[1])
    try:
        await run_db(_chest_speedup_sync, update.effective_user, chest_id)
        await query.answer("⚡ جعبه آماده باز کردن شد!")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await arena_chest_detail_callback(update, context)


def _chest_open_sync(tg_user, chest_id: int):
    user, _ = get_or_create_user(tg_user)
    return open_chest(user, chest_id)


def _chests_back_row(update: Update, context) -> list:
    from bot import nav

    chat = update.effective_chat
    in_group = chat is not None and chat.type in ("group", "supergroup")
    parent = (
        nav.group_safe_back(context, "arena_chests", "bp")
        if in_group else
        nav.back_of(context, "arena_chests", "ar")
    )
    row = [btn("جعبه‌های آرنا", emoji_key="btn_chests", style=SHOP, callback_data="arena_chests")]
    if parent is not None:
        row.append(back_btn(parent[0], f"بازگشت به {parent[1]}"))
    return row


async def arena_chest_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chest_id = int(query.data.split(":")[1])
    try:
        res = await run_db(_chest_open_sync, update.effective_user, chest_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return

    await query.answer()
    tier = res["tier"]

    from bot import live
    from bot.loot_text import chest_card

    await live.play(update, context, live.chest_open(ARENA_CHEST_TIERS.get(tier, {}).get("name", "جعبه")), key="chest")

    footer = ""
    if res.get("next_started"):
        next_c = res["next_started"]
        next_cfg = ARENA_CHEST_TIERS.get(next_c.chest_type, {})
        footer = (f"⏳ جعبه‌ی بعدی خودکار شروع شد: {get_emoji(f'chest_{next_c.chest_type}', next_cfg.get('emoji', '🎁'))} "
                  f"{next_cfg.get('name', '')} (جایگاه <code>{next_c.slot}</code>)")
    lines = [chest_card(res, sub=f"جایگاه <code>{res['slot']}</code>", footer=footer)]

    photo = get_arena_chest_image_path(tier, "open")
    kb = InlineKeyboardMarkup([_chests_back_row(update, context)])
    await send_screen(update, "\n".join(lines), photo=photo, parse_mode="HTML", reply_markup=kb)


async def arena_chest_rewards_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """League rewards guide for arena chests across all leagues, paginated in 2 pages."""
    query = update.callback_query
    await query.answer()

    data_parts = query.data.split(":")
    tier = data_parts[1] if len(data_parts) > 1 and data_parts[1] else "silver"
    if tier not in ARENA_CHEST_TIERS:
        tier = "silver"

    page = int(data_parts[2]) if len(data_parts) > 2 and data_parts[2].isdigit() else 1
    if page not in (1, 2):
        page = 1

    cfg = ARENA_CHEST_TIERS[tier]
    tier_name = cfg["name"]
    tier_emoji = get_emoji(f"chest_{tier}", cfg.get("emoji", "📦"))

    # Tabs for 4 tiers — keep current page
    tier_tabs = []
    for t_key, t_cfg in ARENA_CHEST_TIERS.items():
        is_sel = (t_key == tier)
        short_name = t_cfg["name"].replace("جعبه ", "")
        label = f"• {short_name} •" if is_sel else short_name
        tier_tabs.append(btn(label, emoji_key=f"btn_chest_{t_key}", style=PRIMARY if is_sel else NAV, callback_data=f"arena_chest_rewards:{t_key}:{page}"))

    if tier == "mega":
        min_info = ("▫️ کاپ <code>0</code>+: حداقل حماسی\n▫️ کاپ <code>1,500</code>+: حداقل افسانه‌ای\n"
                    "▫️ شانس اساطیری: از <code>30%</code> در پایین‌ترین لیگ تا <code>70%</code> در بالاترین لیگ")
    elif tier == "magical":
        min_info = ("▫️ کاپ <code>0</code>+: حداقل کمیاب\n▫️ کاپ <code>1,500</code>+: حداقل حماسی\n▫️ کاپ <code>3,500</code>+: حداقل افسانه‌ای\n"
                    "▫️ توی هر کاپی شانس افسانه‌ای و اساطیری هم هست")
    elif tier == "golden":
        min_info = ("▫️ کاپ <code>0</code>+: حداقل معمولی\n▫️ کاپ <code>1,500</code>+: حداقل کمیاب\n▫️ کاپ <code>3,500</code>+: حداقل حماسی\n"
                    "▫️ شانس کم افسانه‌ای هم هست")
    else:  # silver
        min_info = "▫️ کاپ <code>0</code>+: حداقل معمولی\n▫️ کاپ <code>3,500</code>+: حداقل کمیاب"

    page_label = "لیگ‌های ۱ تا ۸" if page == 1 else "لیگ‌های ۹ تا ۱۶"
    lines = [
        f"{tier_emoji} <b>راهنمای جوایز {tier_name}</b> ({page_label})",
        _ARENA_DIV,
        f"⏱ زمان بازگشایی پایه: <code>{cfg['unlock_hours']}</code> ساعت",
        "🎁 محتوا: " + ("<b>همیشه یه هیولا</b>" if cfg["creature_chance"] >= 1
                        else f"<code>{round(cfg['creature_chance'] * 100)}%</code> یه هیولا، وگرنه یه تجهیزات"),
        f"🎯 <b>حداقل نایابی هیولا/تجهیزات</b> <i>(بالاترش هم ممکنه)</i>:\n{min_info}",
    ]
    d_lo, d_hi = cfg.get("diamonds", (0, 0))
    if d_hi:
        lines.append(f"{get_emoji('diamond')} الماس: <code>{d_lo}</code> تا <code>{d_hi}</code>")

    lines += [
        "",
        "🏆 <b>میزان جوایز بر اساس لیگ و کاپ:</b>",
        _ARENA_DIV,
    ]

    from game.arena_chests import league_multiplier
    leagues = constants.LEAGUES[:8] if page == 1 else constants.LEAGUES[8:]
    for lg in leagues:
        min_cup = lg["min_cup"]
        mult = league_multiplier(min_cup)
        gold_val = round(cfg["base_gold"] * mult)
        dna_val = round(cfg["base_dna"] * mult)
        lg_emoji = lg.get("emoji", "🎖")
        lines.append(
            f"{lg_emoji} <b>{lg['name']}</b> (کاپ <code>{min_cup:,}</code>+):\n"
            f"  {get_emoji('coin')} طلا: <code>+{gold_val:,}</code>\n"
            f"  {get_emoji('dna')} دی‌ان‌ای: <code>+{dna_val:,}</code>"
        )

    lines += [
        _ARENA_DIV,
        "💡 <i>جوایز بر اساس لیگ شما در لحظه پیروزی محاسبه می‌شوند.</i>",
    ]

    # Pagination navigation row
    if page == 1:
        nav_row = [btn("لیگ‌های برتر", emoji_key="btn_next", style=PRIMARY, callback_data=f"arena_chest_rewards:{tier}:2")]
    else:
        nav_row = [btn("لیگ‌های پایه", emoji_key="btn_prev", style=PRIMARY, callback_data=f"arena_chest_rewards:{tier}:1")]

    kb = InlineKeyboardMarkup([
        tier_tabs,
        nav_row,
        [back_btn("arena_chests", "بازگشت به جعبه‌ها")],
    ])

    from game.media import get_arena_chest_image_path
    photo = get_arena_chest_image_path(tier, "ready")
    await send_screen(update, "\n".join(lines), photo=photo, parse_mode="HTML", reply_markup=kb)


def register(application) -> None:
    application.add_handler(CommandHandler("arena", arena_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(arena_chests_panel, pattern=r"^arena_chests(?::[a-z]+)?$"))
    application.add_handler(CallbackQueryHandler(arena_chest_help_callback, pattern=r"^arena_chest_help$"))
    application.add_handler(CallbackQueryHandler(arena_chest_detail_callback, pattern=r"^arena_chest_detail:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_chest_start_callback, pattern=r"^arena_chest_start:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_chest_queue_callback, pattern=r"^arena_chest_queue:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_chest_speedup_callback, pattern=r"^arena_chest_speedup:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_chest_speedup_do_callback, pattern=r"^arena_chest_speedup_do:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_chest_open_callback, pattern=r"^arena_chest_open:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_chest_rewards_callback, pattern=r"^arena_chest_rewards(:[a-z]+)?(:\d+)?$"))
    application.add_handler(CallbackQueryHandler(arena_find_callback, pattern=r"^arena_find$"))
    application.add_handler(CallbackQueryHandler(arena_opp_details_callback, pattern=r"^arena_opp_details$"))
    application.add_handler(CallbackQueryHandler(arena_opp_back_callback, pattern=r"^arena_opp_back$"))
    application.add_handler(CallbackQueryHandler(arena_attack_callback, pattern=r"^arena_attack(:.+)?$"))
    application.add_handler(CallbackQueryHandler(arena_swap_callback, pattern=r"^arena_swap$"))
    application.add_handler(CallbackQueryHandler(arena_swap_pick_callback, pattern=r"^arena_swap_pick:\d+$"))
    application.add_handler(CallbackQueryHandler(arena_swap_back_callback, pattern=r"^arena_swap_back$"))
    application.add_handler(CallbackQueryHandler(arena_serum_callback, pattern=r"^arena_srm$"))
    application.add_handler(CallbackQueryHandler(arena_serum_lock_callback, pattern=r"^arena_srm_lock$"))
    application.add_handler(CallbackQueryHandler(arena_detail_callback, pattern=r"^arena_detail$"))
    application.add_handler(CallbackQueryHandler(arena_top_callback, pattern=r"^arena_top(:\d+)?$"))
    application.add_handler(
        CallbackQueryHandler(arena_last_season_callback, pattern=r"^arena_last_season$")
    )
    application.add_handler(
        CallbackQueryHandler(arena_revenges_callback, pattern=r"^arena_revenges$")
    )
    application.add_handler(
        CallbackQueryHandler(arena_revenge_callback, pattern=r"^arena_(revenge|rsrm):\d+$")
    )
    application.add_handler(
        CallbackQueryHandler(arena_revenge_attack_callback, pattern=r"^arena_revenge_atk:\d+$")
    )
    application.add_handler(
        CallbackQueryHandler(defense_opp_details_callback, pattern=r"^defrep_opp:\d+$")
    )

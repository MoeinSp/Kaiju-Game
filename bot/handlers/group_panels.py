"""Group words for the DM-only sections — «سیاه‌چال», «سیاه‌چال کابوس», «فرم سیاه», «امروز»,
«دریافت همه», «برداشت», «پژوهش آتش», «آهنگری», «جعبه‌ها», «باز کردن جعبه», «اعزامی»,
«برداشت اعزامی», «غول سرگردان», «ضربه غول», «جام», «ثبت نام جام», «جشنواره», «تاجر», «انرژی»,
«دانجن», and «هیولاش» (a reply: the other player's kaiju card).

Each word answers with the sender's own panel — the very screen the DM shows, built by the
section's own handler — as a reply to the word. Those panels carry no user id in their buttons,
so a panel opened here is locked to its sender by `guard` (a pre-handler): a tap from anyone
else on a reply to a recorded word is refused. The DM-menu buttons inside them are already
refused in groups by private.menu_callback.

Dispatched from group_words.handle_group_text (the one group text handler), before the
plain keyword table — none of these phrases is a keyword there.
"""

from __future__ import annotations

import html
import re

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ApplicationHandlerStop, CallbackQueryHandler, ContextTypes, TypeHandler

from bio_lab.repository import get_or_create_user
from bot import gates
from bot.buttons import CONFIRM, PRIMARY, btn
from bot.utils import alert_text, run_db, send_screen
from game.creature import GameError
from game.emoji import get_emoji

_remember = gates.remember_card_owner   # a word's message / its panel → who typed it


async def guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Refuse a tap on someone else's panel in a group (فروشگاه، سیاه‌چال، پژوهش، …).

    Shared buttons (raid / duel / trade / …, gates.SHARED_CALLBACK_RE) check the player
    themselves. Every other button works only for the card's owner; when the owner isn't
    known any more the tap is refused too, so a stranger can never take over a card.
    """
    q, chat, user = update.callback_query, update.effective_chat, update.effective_user
    if q is None or q.message is None or chat is None or user is None or chat.type not in ("group", "supergroup"):
        return
    data = q.data or ""
    if gates.is_shared_callback(data):
        return
    refusal = gates.tap_refusal(update)
    if refusal == gates._EXPIRED_ALERT and not gates.is_personal_callback(data):
        return   # a menu button on a card nobody owns: menu_callback answers it
    if refusal:
        await q.answer(refusal, show_alert=True)
        raise ApplicationHandlerStop
    # known through the replied-to word: keep it, so a reply to this card is known too
    _remember(chat.id, q.message.message_id, user.id)


# ── the words ─────────────────────────────────────────────────────────────────
_RESEARCH = {
    "آتش": "elem_fire", "اتش": "elem_fire", "آب": "elem_water", "اب": "elem_water", "خاک": "elem_earth",
    "برق": "elem_electric", "الکتریسیته": "elem_electric", "کریستال": "elem_crystal", "پلاسما": "elem_plasma",
    "خشم": "might", "خشمباستانی": "might", "حمله": "might", "سرزندگی": "vigor", "جون": "vigor", "جان": "vigor",
}
_DIFF = {"معمولی": "normal", "سخت": "hard", "کابوس": "nightmare", "بیانتها": "endless", "بی انتها": "endless"}

# whole message (spaces dropped) → action. Compared without spaces so «سیاه چال» = «سیاه‌چال».
WORDS = {
    **{w: "dungeon" for w in ("سیاهچال", "پنلسیاهچال")},
    **{w: "dungeon_run" for w in ("ادامهسیاهچال", "ادامهورود")},
    **{w: "dungeon_board" for w in ("جدولبیانتها", "جدولسیاهچال", "جدولهفتگیبیانتها")},
    # the tables (owner's list 2026-12-21); a bare «جدول» stays this group's own table
    **{w: "boards" for w in ("جدولها", "لیستجدولها", "رتبهبندیها")},
    **{w: "arena_board" for w in ("جدولآرنا", "جدولارنا", "جدولکاپ", "جدولفصل", "رتبهآرنا", "رتبهارنا")},
    **{w: "arena_last" for w in ("فصلقبل", "جدولفصلقبل", "نتایجفصل", "نتیجهفصل")},
    **{w: "league" for w in ("لیگ", "جدوللیگ", "لیگآرنا", "لیگارنا")},
    **{w: "raid_board" for w in ("جدولرید", "جدولدمیج")},
    **{w: "raid_rank" for w in ("رتبهرید", "رتبهبندیرید", "جدولریداتحادها")},
    **{w: "ally_board" for w in ("جدولاتحادها", "جدولاتحاد", "لیگاتحادها", "رتبهاتحادها")},
    **{w: "treasury_board" for w in ("جدولخزانه", "رتبهخزانه")},
    **{w: "tower_board" for w in ("جدولبرج", "جدولفاتحان", "رتبهبرج")},
    **{w: "spit_board" for w in ("جدولتف", "جدولتفبازی", "رتبهتف")},
    **{w: "shadow" for w in ("فرمسیاه", "فرمسایه")},
    **{w: "today" for w in ("امروز", "پاداشامروز", "پاداشهایامروز")},
    **{w: "today_all" for w in ("دریافتهمه", "دریافتهمهپاداشها", "گرفتنهمه")},
    **{w: "collect" for w in ("برداشت", "برداشتهمه", "جمعآوری", "جمعاوری", "جمعآوریهمه")},
    **{w: "buildings" for w in ("ارتقاساختمان", "ارتقایساختمان")},
    **{w: "research" for w in ("پژوهش", "پژوهشها", "آزمایشگاهپژوهش")},
    # bare «آهنگری» opens the building card (upgrade/build); forge UI stays on these:
    **{w: "forge" for w in ("فورج", "ارتقاتجهیز", "ارتقایتجهیز", "ارتقاتجهیزات", "فورج تجهیزات")},
    **{w: "chests" for w in ("جعبهها", "جعبه", "جعبههایآرنا", "جعبهآرنا")},
    **{w: "chests_open" for w in ("بازکردنجعبه", "بازکردنجعبهها", "بازکردنهمهجعبهها")},
    **{w: "dispatch" for w in ("اعزامی", "ماموریتاعزامی", "مأموریتاعزامی", "ماموریتهایاعزامی")},
    **{w: "dispatch_all" for w in ("برداشتاعزامی", "دریافتاعزامی", "جایزهاعزامی")},
    **{w: "worldboss" for w in ("غولسرگردان", "غول", "باسجهانی")},
    **{w: "worldboss_hit" for w in ("ضربهغول", "زدنغول", "حملهبهغول")},   # never a bare «ضربه»: it spends energy
    **{w: "tournament" for w in ("جام", "جامآخرهفته", "تورنمنت")},
    **{w: "tournament_join" for w in ("ثبتنامجام", "ثبتنامتوجام")},
    **{w: "festival" for w in ("جشنواره", "فستیوال")},
    **{w: "merchant" for w in ("تاجر", "سفارشتاجر", "سفارشها")},
    **{w: "energy" for w in ("انرژی", "انرژیم")},
    **{w: "campaign" for w in ("دانجن", "کمپین", "مرحله")},
    **{w: "peek" for w in ("هیولاش", "کایجوش", "پروفایلش", "هیولاشو", "کایجوشو")},
}
# the menu sections behind each action (main-hall gate, same as the DM menu)
_HALL = {"dispatch": "dispatch", "dispatch_all": "dispatch", "merchant": "merchant", "forge": "blacksmith",
         "research": "research", "research_start": "research", "campaign": "campaign"}


def parse(norm: str) -> tuple[str, str | None] | None:
    """keywords.normalize()d group text → (action, arg) or None."""
    key = norm.replace(" ", "")
    if key in WORDS:
        return WORDS[key], None
    m = re.match(r"^(\S+)\s+(\d{4,15})$", norm) or re.match(r"^(\d{4,15})\s+(\S+)$", norm)
    if m and "peek" in (WORDS.get(m.group(1)), WORDS.get(m.group(2))):
        return "peek", None   # «هیولاش 123456» / «123456 هیولاش» — _peek reads the id
    for head in ("سیاهچال", "ورود"):
        if key.startswith(head) and key[len(head):] in {k.replace(" ", "") for k in _DIFF}:
            return "dungeon_start", _DIFF.get(key[len(head):], "endless")
    if key.startswith("پژوهش") and key[len("پژوهش"):] in _RESEARCH:
        return "research_start", _RESEARCH[key[len("پژوهش"):]]
    return None


async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str, arg: str | None) -> None:
    message = update.effective_message
    user = update.effective_user
    _remember(message.chat_id, message.message_id, user.id)
    section = _HALL.get(action)
    if section:
        from bot.handlers import private

        req = private.SECTION_HALL_REQ.get(section)
        if req is not None:
            level, story_action = await run_db(private._hall_gate_sync, user)
            if level < req and section != story_action:
                await message.reply_text(f"🔒 این بخش از سطح {req} «تالار مِهر» باز می‌شه (الان سطح {level}).")
                return
    try:
        sent = await _ACTIONS[action](update, context, arg)
    except GameError as exc:
        sent = await message.reply_text(alert_text(exc, 3500))
    mid = getattr(sent, "message_id", None)
    if mid is None and update.callback_query and update.callback_query.message:
        mid = update.callback_query.message.message_id
    if mid is not None:
        _remember(message.chat_id, mid, user.id)


# ── one function per action; each returns the message it sent when it knows it ──
async def _dungeon(update, context, _arg):
    from bot.handlers.dungeon import dungeon_home

    return await dungeon_home(update, context)


async def _dungeon_start(update, context, diff):
    from bot.handlers import dungeon as DH
    from bot.handlers.dungeon import _dungeon_photo
    from game import dungeon as D

    try:
        _out, v = await run_db(DH._act_sync, update.effective_user, "start", diff)
    except D.EmptyTeamError as exc:
        return await update.effective_message.reply_text(
            f"⚠️ {exc}\nتیم حمله‌ت رو توی پیوی ربات بچین (تا ۳ هیولا) و دوباره بفرست.")
    text, kb = DH._run_render(v)
    return await send_screen(update, text, photo=_dungeon_photo(), parse_mode="HTML", reply_markup=kb)


async def _dungeon_run(update, context, _arg):
    from bot.handlers import dungeon as DH
    from bot.handlers.dungeon import _dungeon_photo

    _out, v = await run_db(DH._act_sync, update.effective_user, "view", None)
    text, kb = DH._run_render(v)
    return await send_screen(update, text, photo=_dungeon_photo(), parse_mode="HTML", reply_markup=kb)


async def _dungeon_board(update, context, _arg):
    from bot.handlers import dungeon as DH

    b = await run_db(DH._board_sync, update.effective_user)
    text, kb = DH._board_render(b)
    return await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


# word shown to players → what the table is (also the «گروه» page of the command list)
BOARDS = (
    ("جدول آرنا", "جدول کاپ این فصل · «فصل قبل» = نتیجه‌ی فصل قبل"),
    ("لیگ", "لیگ تو و جایزه‌ی آخر فصل"),
    ("جدول رید", "دمیج باس رید اتحادت · «رتبه رید» = رتبه‌ی اتحادها"),
    ("جدول اتحادها", "قوی‌ترین اتحادها · «جدول خزانه» = خزانه‌ها"),
    ("جدول بی‌انتها", "جدول هفتگی سیاه‌چال بی‌انتها"),
    ("جدول برج", "برترین فاتحان برج موگن"),
    ("جدول تف", "جدول هفتگی تف‌بازی"),
    ("جدول گروه‌ها", "رتبه‌ی گروه‌ها"),
)


async def _boards(update, context, _arg):
    lines = [f"{get_emoji('trophy')} <b>جدول‌ها</b>", "<i>هر کدوم رو بنویسی همین‌جا میاد:</i>", ""]
    lines += [f"• <code>{word}</code> — {what}" for word, what in BOARDS]
    lines.append("• <code>جدول</code> — برترین‌های همین گروه")
    return await send_screen(update, "\n".join(lines), parse_mode="HTML")


async def _arena_board(update, context, _arg):
    from bot.handlers import arena as AH

    text, kb = AH._arena_top_render(await run_db(AH._top_sync, update.effective_user.id, 1))
    return await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


async def _arena_last(update, context, _arg):
    from bot.handlers import arena as AH

    text, kb = AH._last_season_render(*await run_db(AH._last_season_sync))
    return await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


async def _league(update, context, _arg):
    from bot.handlers.league import league_panel

    return await league_panel(update, context)


async def _raid_board(update, context, _arg):
    from bot.handlers import group as GH

    lb = await run_db(GH._raid_lb_for_user_sync, update.effective_user)
    if lb is None:
        return await update.effective_message.reply_text(
            "الان باس رید فعالی برای اتحادت نیست (یا عضو اتحاد نیستی).\nرتبه‌ی همه‌ی اتحادها: «رتبه رید»")
    return await send_screen(update, GH._raid_leaderboard_text(lb), parse_mode="HTML", reply_markup=GH._raid_lb_keyboard())


async def _raid_rank(update, context, _arg):
    from bot.handlers.private import raid_rank_panel

    return await raid_rank_panel(update, context)


async def _ally_board(update, context, _arg):
    from bot.handlers.private import alliance_league_panel

    return await alliance_league_panel(update, context)


async def _treasury_board(update, context, _arg):
    from bot.handlers.private import rank

    return await rank(update, context)


async def _tower_board(update, context, _arg):
    from bot.handlers import mugen_tower as MH
    from game import mugen_tower

    text, kb = MH._lb_render(await run_db(mugen_tower.top_climbers, 15))
    return await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


async def _spit_board(update, context, _arg):
    from game import spitgame

    info = await run_db(spitgame.week_info, update.effective_user.id)
    lines = [f"{get_emoji('trophy')} <b>جدول هفتگی تف‌بازی</b>", "━━━━━━━━━━━━━━━━━━━━"]
    medals = ["🥇", "🥈", "🥉"]
    for row in info["top"]:
        badge = medals[row["rank"] - 1] if row["rank"] <= 3 else f"{row['rank']}."
        lines.append(f"{badge} <b>{html.escape(row['name'])}</b> · {row['wins']} برد{' 📍' if row['me'] else ''}")
    if not info["top"]:
        lines.append("<i>این هفته هنوز کسی نبرده — با کلمه‌ی «تف» شروع کن.</i>")
    elif info["rank"]:
        lines += ["", f"📍 رتبه‌ی تو: <b>{info['rank']}</b> با {info['wins']} برد"]
    lines.append(f"⏳ {info['left'] // 86400} روز و {info['left'] % 86400 // 3600} ساعت تا جایزه‌ی 3 نفر اول")
    return await send_screen(update, "\n".join(lines), parse_mode="HTML")


async def _shadow(update, context, _arg):
    from bot.handlers import dungeon as DH

    v = await run_db(DH._shadow_sync, update.effective_user, None, None)
    text, kb = DH._shadow_render(v)
    return await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


async def _today(update, context, _arg):
    from bot.handlers.today import today_panel

    return await today_panel(update, context)


async def _today_all(update, context, _arg):
    from bot.handlers import today as T

    res = await run_db(T._collect_all_sync, update.effective_user)
    if not res["sections"]:
        return await T.today_panel(update, context, note="<i>فعلاً چیزی برای دریافت نیست.</i>")
    return await T.today_panel(update, context, note=T._result_note(res), photo=res["photo"])


def _collect_sync(tg_user):
    from game import constants
    from game.buildings import collect
    from game.today import _pending_buildings

    user, _ = get_or_create_user(tg_user)
    lines, total = [], {}
    for building, _amount, _res in _pending_buildings(user):
        try:
            amount, resource = collect(user, building)
        except GameError:
            continue
        if amount:
            total[resource] = total.get(resource, 0) + amount
            lines.append(f"• {constants.BUILDING_LABELS.get(building.building_type, building.building_type)}: "
                         f"<code>+{amount:,}</code> {_RES_LABEL.get(resource, resource)}")
    return lines, total


_RES_LABEL = {"coins": "طلا", "dna_fragments": "دی‌ان‌ای", "diamonds": "الماس"}


def _collect_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        btn("برداشت", emoji_key="btn_collect", style=CONFIRM, callback_data=f"grp_collect:{user_id}"),
    ]])


def _collect_message(lines, total) -> str:
    if not lines:
        return "🏗 فعلاً ساختمونی چیزی برای برداشت نداره (هر چند دقیقه یه بار پر می‌شه)."
    head = "🏗 <b>برداشت از ساختمون‌ها</b> · " + " · ".join(
        f"<code>+{v:,}</code> {_RES_LABEL.get(k, k)}" for k, v in total.items()
    )
    return "\n".join([head, *lines])


async def _collect(update, context, _arg):
    user = update.effective_user
    lines, total = await run_db(_collect_sync, user)
    return await update.effective_message.reply_text(
        _collect_message(lines, total),
        parse_mode="HTML",
        reply_markup=_collect_keyboard(user.id),
    )


async def collect_again(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = (query.data or "").split(":")
    if query.from_user is None or len(parts) < 2 or str(query.from_user.id) != parts[1]:
        await query.answer("این دکمه مال تو نیست — خودت «برداشت» را بفرست.", show_alert=True)
        return
    lines, total = await run_db(_collect_sync, query.from_user)
    if not lines:
        await query.answer("چیزی برای برداشت نیست.", show_alert=True)
        return
    await query.answer("برداشت شد.")
    await query.edit_message_text(
        _collect_message(lines, total),
        parse_mode="HTML",
        reply_markup=_collect_keyboard(query.from_user.id),
    )


async def _buildings(update, context, _arg):
    from bot.handlers.buildings import buildings_panel

    return await buildings_panel(update, context)


async def _research(update, context, _arg):
    from bot.handlers.research import research_panel

    return await research_panel(update, context)


async def _research_start(update, context, key):
    from bot.handlers import research as RH

    lab_level, level, remaining, target, fin_price, _d = await run_db(RH._start_sync, update.effective_user, key)
    return await send_screen(update, "🔬 <b>پژوهش شروع شد!</b>\n\n" + RH._detail_text(key, lab_level, level, remaining, target),
                             parse_mode="HTML", reply_markup=RH._detail_keyboard(key, lab_level, level, remaining, fin_price))


async def _forge(update, context, _arg):
    from bot.handlers.inventory import blacksmith_panel

    return await blacksmith_panel(update, context)


async def _chests(update, context, _arg):
    from bot.handlers.arena import arena_chests_panel

    return await arena_chests_panel(update, context)


def _open_ready_sync(tg_user):
    from bio_lab.models import ArenaChest
    from game.arena_chests import advance_user_chests, open_chest

    user, _ = get_or_create_user(tg_user)
    advance_user_chests(user)
    out = []
    for cid in ArenaChest.objects.filter(user=user, status="ready").order_by("slot").values_list("id", flat=True):
        try:
            out.append(open_chest(user, cid))
        except GameError:
            continue
    return out


async def _chests_open(update, context, _arg):
    from bot.loot_text import chest_card

    opened = await run_db(_open_ready_sync, update.effective_user)
    if not opened:
        return await update.effective_message.reply_text("🎁 هیچ جعبه‌ی آرنایی آماده‌ی باز شدن نیست. «جعبه‌ها» رو بفرست تا ببینی کی آماده می‌شن.")
    text = f"🎉 <b>{len(opened)} جعبه باز شد!</b>\n\n" + "\n\n".join(chest_card(r, sub=f"جایگاه <code>{r['slot']}</code>") for r in opened[:4])
    return await update.effective_message.reply_text(text[:4000], parse_mode="HTML")


async def _dispatch(update, context, _arg):
    from bot.handlers.dispatch import dispatch_panel

    return await dispatch_panel(update, context)


async def _dispatch_all(update, context, _arg):
    from bot.handlers import dispatch as DSP

    lines = await run_db(DSP._collect_all_sync, update.effective_user)
    note = ("🎉 <b>جایزه‌ی مأموریت‌ها:</b>\n" + "\n".join(lines)) if lines else "<i>هنوز هیچ مأموریتی تموم نشده.</i>"
    return await DSP._show_panel(update, note=note)


async def _worldboss(update, context, _arg):
    from bot.handlers.worldboss import worldboss_panel

    return await worldboss_panel(update, context)


async def _worldboss_hit(update, context, _arg):
    from bot.handlers import worldboss as WB

    note, data = await run_db(WB._hit_sync, update.effective_user)
    text, kb = WB._render(data, note)
    return await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


async def _tournament(update, context, _arg):
    from bot.handlers.tournament import tournament_panel

    return await tournament_panel(update, context)


async def _tournament_join(update, context, _arg):
    from bot.handlers import tournament as TR

    await run_db(TR._join_sync, update.effective_user)
    return await TR._refresh(update, "✅ <b>توی جام این هفته ثبت‌نام شدی.</b> جمعه ساعت ۱۹:۳۰ قرعه‌کشی می‌شه.")


async def _festival(update, context, _arg):
    from bot.handlers.festival import festival_panel

    return await festival_panel(update, context)


async def _merchant(update, context, _arg):
    from bot.handlers.merchant import merchant_board

    return await merchant_board(update, context)


def _energy_sync(tg_user):
    from game.energy import get_max_energy, seconds_until_next_point, sync_energy

    user, _ = get_or_create_user(tg_user)
    now, cap = sync_energy(user), get_max_energy(user)
    return now, cap, (seconds_until_next_point(user) if now < cap else 0)


def _energy_quote_sync(tg_user):
    from game.energy import refill_quote, seconds_until_next_point, sync_energy, get_max_energy

    user, _ = get_or_create_user(tg_user)
    quote = refill_quote(user)
    now, cap = quote["energy"], quote["max_energy"]
    nxt = seconds_until_next_point(user) if now < cap else 0
    return now, cap, nxt, quote


async def _energy(update, context, _arg):
    from bot.handlers.energy import charge_button_rows
    from game.blackmarket import format_time_remaining
    from game.emoji import get_emoji

    now, cap, nxt, quote = await run_db(_energy_quote_sync, update.effective_user)
    lines = [f"{get_emoji('energy')} <b>انرژی:</b> <code>{now}/{cap}</code>"]
    rows = []
    if now < cap:
        lines.append(f"⏳ یه واحد دیگه تا {format_time_remaining(nxt)}")
        rows.extend(charge_button_rows(update.effective_user.id, quote))
    else:
        lines.append("✅ انرژیت پره — برو شکار!")
    return await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML",
                                                     reply_markup=InlineKeyboardMarkup(rows) if rows else None)


async def _campaign(update, context, _arg):
    from bot.handlers.campaign import campaign_panel

    return await campaign_panel(update, context)


_ANON_ADMIN_ID = 1087968824   # @GroupAnonymousBot — an anonymous admin's messages come from it
_SCOPED_ID = re.compile(r"^(?:grp|grpa):[a-z_]+:(\d+)(?::|$)|^enr:askh?:(\d+)$")


def _owner_of_bot_message(chat_id: int, rep) -> int | None:
    """Whose card a message of the bot is: the owners recorded when it was sent, else the user
    id the card's own buttons carry (`grp:creature:<id>`, `enr:ask:<id>`, …)."""
    owner = gates.owner_of_message(chat_id, rep.message_id)
    if owner is not None:
        return owner
    markup = getattr(rep, "reply_markup", None)
    for row in getattr(markup, "inline_keyboard", None) or ():
        for b in row:
            m = _SCOPED_ID.search(getattr(b, "callback_data", None) or "")
            if m:
                return int(m.group(1) or m.group(2))
    for ent in (getattr(rep, "entities", None) or ()) + (getattr(rep, "caption_entities", None) or ()):
        if ent.type == "text_mention" and ent.user is not None and not ent.user.is_bot:
            return ent.user.id
    return None


_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def aim_of(message, bot, is_word) -> tuple[int | None, str | None] | None:
    """A word aimed at a player, in either order: «<word> <target>» or «<target> <word>»;
    target = @username, a numeric id (@ optional, Persian digits ok) or a text-mention.
    → (user id, None) / (None, username), or None when the text isn't word + target."""
    toks = (message.text or "").split()
    if len(toks) < 2:
        return None
    if is_word(toks[0]):
        rest = toks[1:]
    elif is_word(toks[-1]):
        rest = toks[:-1]
    else:
        return None
    for ent in message.entities or ():
        if ent.type == "text_mention" and ent.user is not None and not ent.user.is_bot:
            return ent.user.id, None
    if len(rest) != 1:
        return None
    tok = rest[0].translate(_FA_DIGITS).strip("()«»\"'.,!؟?")
    m = re.fullmatch(r"@?(\d{4,15})", tok)
    if m:
        return int(m.group(1)), None
    m = re.fullmatch(r"@([A-Za-z]\w{3,31})", tok)
    if m and m.group(1).lower() != (bot.username or "").lower():
        return None, m.group(1)
    return None


def _is_peek_word(tok: str) -> bool:
    from game.keywords import normalize

    return WORDS.get(normalize(tok).replace(" ", "")) == "peek"


def _peek_target(message, bot):
    """→ (user id | None, @username | None, why-not text | None) for «هیولاش»: a reply to a
    player, a reply to one of the bot's cards (its owner), or «هیولاش @someone»."""
    aim = aim_of(message, bot, _is_peek_word)
    if aim is not None:
        return aim[0], aim[1], None
    rep = message.reply_to_message
    if rep is None or getattr(rep, "forum_topic_created", None) is not None:
        return None, None, "👀 روی پیام یه بازیکن ریپلای کن و بنویس «هیولاش» (یا «هیولاش @آیدی»)."
    if getattr(rep, "sender_chat", None) is not None or getattr(rep.from_user, "id", None) == _ANON_ADMIN_ID:
        return None, None, "این پیام به اسم گروه/کانال فرستاده شده؛ نمی‌شه فهمید مال کدوم بازیکنه."
    sender = rep.from_user
    if sender is None:
        return None, None, "👀 روی پیام یه بازیکن ریپلای کن و بنویس «هیولاش»."
    if sender.id == bot.id:
        owner = _owner_of_bot_message(message.chat_id, rep)
        if owner is None:
            return None, None, "این پیام ربات مال بازیکن خاصی نیست — روی پیام خود بازیکن ریپلای کن."
        return owner, None, None
    if sender.is_bot:
        return None, None, "ربات‌ها هیولا ندارن 🙂 روی پیام یه بازیکن ریپلای کن."
    return sender.id, None, None


def _peek_sync(target_id: int | None, chat, username: str | None = None):
    """The data of group_words' «هیولا» card for ANOTHER player — read without
    get_or_create_user, which would rewrite their name from a made-up Telegram user."""
    from bio_lab.models import User
    from bio_lab.repository import get_active_creature, get_or_create_group
    from game.equipment import get_equipped_items, slot_loadout

    if target_id is not None:
        user = User.objects.filter(id=target_id).first()
    else:
        user = User.objects.filter(username__iexact=username).order_by("-id").first()
    if user is None:
        return None
    creature = get_active_creature(user)
    data = {"user": user, "group": get_or_create_group(chat) if chat is not None else None, "creature": creature}
    if creature is not None:
        from game import research

        research.attach_research(user, creature)   # «هیولاش» shows the power WITH their lab's buffs
        data["equipped"] = get_equipped_items(creature)
        data["slots"] = slot_loadout(user, creature)
    return data


async def _peek(update, context, _arg):
    """A reply «هیولاش»: the replied-to player's kaiju card (read-only)."""
    from bot.handlers import group_words as GW

    message = update.effective_message
    target_id, username, why = _peek_target(message, context.bot)
    if why:
        return await message.reply_text(why)
    data = await run_db(_peek_sync, target_id, message.chat, username)
    if data is None:
        who = f"@{username}" if username else "این بازیکن"
        return await message.reply_text(f"{who} هنوز توی بازی نیست.")
    if not data.get("creature"):
        return await message.reply_text("این بازیکن هنوز هیولای فعالی نداره.")
    text, _kb = GW._render("creature", data)
    from game.media import get_creature_image_path

    photo = get_creature_image_path(data["creature"])
    return await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=None)


_ACTIONS = {
    "dungeon": _dungeon, "dungeon_start": _dungeon_start, "dungeon_run": _dungeon_run,
    "dungeon_board": _dungeon_board, "shadow": _shadow, "today": _today, "today_all": _today_all,
    "collect": _collect, "buildings": _buildings, "research": _research, "research_start": _research_start,
    "forge": _forge, "chests": _chests, "chests_open": _chests_open, "dispatch": _dispatch,
    "dispatch_all": _dispatch_all, "worldboss": _worldboss, "worldboss_hit": _worldboss_hit,
    "tournament": _tournament, "tournament_join": _tournament_join, "festival": _festival,
    "merchant": _merchant, "energy": _energy, "campaign": _campaign, "peek": _peek,
    "boards": _boards, "arena_board": _arena_board, "arena_last": _arena_last, "league": _league,
    "raid_board": _raid_board, "raid_rank": _raid_rank, "ally_board": _ally_board,
    "treasury_board": _treasury_board, "tower_board": _tower_board, "spit_board": _spit_board,
}


def register(application) -> None:
    # Before the middlewares (-4..-1): a refused tap stops here. It needs a group of its OWN:
    # only the first matching handler of a group runs, and in -4 `track_group_title` shadowed
    # this one, so no group panel was locked at all (c43a640, found 2026-12-01).
    application.add_handler(TypeHandler(Update, guard), group=-5)
    application.add_handler(CallbackQueryHandler(collect_again, pattern=r"^grp_collect:"))

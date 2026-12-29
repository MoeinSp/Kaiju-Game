"""«تیم من» — pick up to three creatures for 3v3 team battles (the campaign).

A toggle picker: tap a creature to add it to the team, tap again to remove. The
panel shows the current squad, its team power, and any same-element synergy.
"""

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot import brief
from bot.gates import hall_gated
from bot.utils import alert_text
from bio_lab.models import Creature, Team
from bio_lab.repository import creature_name, get_or_create_user
from bot.buttons import LIST, NAV, PRIMARY, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game import attack_team, constants
from game.creature import GameError
from game.emoji import get_emoji
from game.teambattle import team_power

MAX_SLOTS = attack_team.MAX_SLOTS
TEAM_PAGE = 8


def _team_members(team: Team) -> list[int]:
    return [cid for cid in (team.slot1_id, team.slot2_id, team.slot3_id) if cid is not None]


def _prune_team(team: Team, owned_ids: set[int]) -> list[int]:
    return attack_team.prune(team, owned_ids)


def _panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    team, _ = Team.objects.get_or_create(owner=user)
    creatures = list(Creature.objects.filter(owner=user))
    member_ids = _prune_team(team, {c.id for c in creatures})
    # rarest-then-strongest first, so the best options are on the first page
    rank = {r: i for i, r in enumerate(constants.RARITY_ORDER)}
    ranked = sorted(
        creatures,
        key=lambda c: (rank.get(c.rarity, 0), c.star_level, c.base_hp + c.base_atk + c.base_def + c.base_spd),
        reverse=True,
    )
    by_id = {c.id: c for c in creatures}
    members = [by_id[cid] for cid in member_ids if cid in by_id]   # slot order (it listed DB order)
    from game.defense import attack_team

    arena_ids = {c.id for c in attack_team(user)} if members else set()   # the two that fight in the arena
    power = team_power(members) if members else 0
    same_element = len(members) == 3 and len({c.element for c in members}) == 1
    return {
        "member_ids": member_ids,
        "members": members,
        "arena_ids": arena_ids,
        "ranked": ranked,  # full list — the renderer paginates
        "power": power,
        "synergy": same_element,
    }


def _render(view: dict, filt: str = "all", page: int = 0, is_group: bool = False,
            back: str = "menu:hub_creature") -> tuple[str, InlineKeyboardMarkup]:
    from bot.handlers.private import creature_picker_frame

    lines = [
        f"{get_emoji('atk')} <b>تیم من</b>  (برای دانجن و نبرد تیمی)",
        "━━━━━━━━━━━━━━━━━━━━"
    ]
    if brief.on():
        lines = [f"{get_emoji('atk')} <b>تیم من</b> · <code>{len(view['members'])}</code>/<code>3</code>"]
        lines += [f"{constants.RARITY_LABELS[c.rarity].split()[0]} {creature_name(c)} {get_emoji('star') * c.star_level} · سطح <code>{c.level}</code>"
                  for c in view["members"]]
        if view["members"]:
            lines.append(f"💪 قدرت تیم: <b>{view['power']:,}</b>" + (" · ✨ هم‌عنصرن (<code>+10٪</code>)" if view["synergy"] else ""))
    elif view["members"]:
        arena_ids = view.get("arena_ids", set())
        for c in view["members"]:
            stars = get_emoji("star") * c.star_level
            arena = f" · {get_emoji('atk')} آرنا" if c.id in arena_ids and len(view["members"]) > 2 else ""
            lines.append(f"  {constants.RARITY_LABELS[c.rarity]} <b>{creature_name(c)}</b> {stars} · Lv{c.level}{arena}")
        lines.append(f"\n💪 قدرت تیم: <b>{view['power']:,}</b>")
        if view["synergy"]:
            lines.append("✨ <b>هم‌افزایی عنصری فعاله!</b> (+۱۰٪ حمله چون هر ۳ هم‌عنصر هستن)")
    else:
        lines.append("هنوز کسی توی تیمت نیست. تا ۳ هیولا انتخاب کن.")

    tab_rows, chunk, nav_rows, total_pages, page, _n = creature_picker_frame(
        view["ranked"], filt, page, TEAM_PAGE,
        tab_cb=lambda f: f"team_page:{f}:0",
        nav_cb=lambda f, p: f"team_page:{f}:{p}",
    )
    page_note = f"  <i>(صفحه {page + 1}/{total_pages})</i>" if total_pages > 1 else ""
    if brief.on():
        lines.append(f"روی هیولا بزن تا بیاد توی تیم یا بره بیرون.{page_note}")
    else:
        lines.append(f"\n<i>با تب‌های بالا بر اساس نایابی جدا کن. روی هیولا بزن تا اضافه/حذف شه (حداکثر ۳).\nتوی آرنا و «اتک» گروه فقط دو تای قوی‌ترِ این تیم می‌جنگن (علامت آرنا)؛ دانجن، سیاه‌چال، برج و شکار هر ۳ تا.</i>{page_note}")

    rows = list(tab_rows)
    for c in chunk:
        in_team = c.id in view["member_ids"]
        mark = f"{get_emoji('confirm')} " if in_team else ""
        power = c.base_hp + c.base_atk + c.base_def + c.base_spd
        rarity_short = constants.RARITY_LABELS[c.rarity].split()[0]
        rows.append([
            btn(f"{mark}{creature_name(c)} ({rarity_short})", style=PRIMARY if in_team else LIST, callback_data=f"team_tog:{c.id}"),
            btn(f"{c.star_level} | سطح {c.level} | 💪 {power:,}", emoji_key="btn_star", style=PRIMARY if in_team else NAV, callback_data=f"team_tog:{c.id}"),
        ])
    rows += nav_rows
    if brief.on():
        rows.append([brief.help_button("team")])
    if not is_group:
        rows.append([back_btn("menu:arena", "بازگشت به آرنا") if back == "menu:arena"
                     else back_btn("dg:home", "بازگشت به سیاه‌چال") if back == "dg:home"
                     else back_btn("menu:hub_creature", "بازگشت به هیولا")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _team_view(context):
    return context.user_data.get("team_view", ("all", 0))


def _team_back(context) -> str:
    return context.user_data.get("team_back", "menu:hub_creature")


async def team_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    if update.callback_query:
        await update.callback_query.answer()
    # opened from the arena («تیم حمله») → back to the arena; from the dungeon → there; else the creature hub
    data = update.callback_query.data if update.callback_query else ""
    context.user_data["team_back"] = {"arena_team": "menu:arena", "dg_team": "dg:home"}.get(data, "menu:hub_creature")
    view = await run_db(_panel_sync, update.effective_user)
    filt, page = _team_view(context)
    text, keyboard = _render(view, filt, page, is_group=is_group, back=_team_back(context))
    from game.media import get_feature_image_path
    photo = get_feature_image_path("team")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def team_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    _, filt, page = query.data.split(":")
    context.user_data["team_view"] = (filt, int(page))
    view = await run_db(_panel_sync, update.effective_user)
    await query.answer()
    text, keyboard = _render(view, filt, int(page), is_group=is_group, back=_team_back(context))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _toggle_sync(tg_user, creature_id):
    user, _ = get_or_create_user(tg_user)
    attack_team.toggle(user, creature_id)   # GameError: not yours / the team is full
    return _panel_sync(tg_user)


async def team_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    creature_id = int(query.data.split(":")[1])
    try:
        view = await run_db(_toggle_sync, update.effective_user, creature_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    filt, page = _team_view(context)
    text, keyboard = _render(view, filt, page, is_group=is_group, back=_team_back(context))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def register(application) -> None:
    application.add_handler(CommandHandler("team", hall_gated("team", team_panel), filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(team_panel, pattern=r"^menu:team$"))
    application.add_handler(CallbackQueryHandler(hall_gated("team", team_panel), pattern=r"^arena_team$"))
    application.add_handler(CallbackQueryHandler(hall_gated("team", team_panel), pattern=r"^dg_team$"))
    application.add_handler(CallbackQueryHandler(team_toggle_callback, pattern=r"^team_tog:"))
    application.add_handler(CallbackQueryHandler(team_page_callback, pattern=r"^team_page:"))

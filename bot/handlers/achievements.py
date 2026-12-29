"""«🏅 دستاوردها» — the achievements screen.

One screen: a scrollable list of milestones with progress bars, plus a single
"claim everything ready" button. Progress is derived live (game/achievements),
so the panel is always current without any background bookkeeping.
"""

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot import brief
from bot.buttons import CONFIRM, NAV, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game import achievements, constants
from game.emoji import get_emoji


def _panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return user, achievements.evaluate(user)


def _render(user, view: dict, is_group: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        f"🏅 <b>دستاوردها</b> ({view['done']}/{view['total']})",
        "هدف‌های بلندمدت؛ با تکمیل هر مرحله، پاداشش رو دریافت کن.",
        "",
    ]
    for item in view["items"]:
        ach = item["ach"]
        reward = achievements._reward_text(item["reward"])
        if item["claimed"]:
            status = f"{get_emoji('check')}️ دریافت‌شده"
        elif item["earned"]:
            status = f"{get_emoji('confirm')} <b>آماده‌ی دریافت!</b>"
        else:
            bar = constants.render_bar(item["current"], item["target"], width=8)
            status = f"{bar} {item['current']}/{item['target']}"
        lines.append(f"{ach.emoji} <b>{ach.title}</b> — {ach.desc}")
        lines.append("")
        lines.append(f"{status} | 🎁 {reward}")
        lines.append("")
    if brief.on():
        near = sorted((i for i in view["items"] if not i["earned"] and not i["claimed"]),
                      key=lambda i: -(i["current"] / max(1, i["target"])))[:2]
        lines = [f"🏅 <b>دستاوردها</b> · <code>{view['done']}</code>/<code>{view['total']}</code>"]
        if view["claimable"]:
            lines.append(f"✅ <b>{view['claimable']} تا آماده‌ی دریافته!</b>")
        if near:
            lines += ["", "نزدیک‌ترین‌ها:"]
            lines += [f"{'' if i['ach'].title.startswith(i['ach'].emoji) else i['ach'].emoji + ' '}{i['ach'].title} · <code>{i['current']:,}/{i['target']:,}</code> · 🎁 {achievements._reward_text(i['reward'])}"
                      for i in near]
        elif not view["claimable"]:
            lines.append("🎉 همه رو گرفتی!")
    rows = []
    if view["claimable"]:
        rows.append(
            [btn(f"🎁 دریافت همه ({view['claimable']})", emoji_key="btn_confirm", style=CONFIRM, callback_data="ach_claim")]
        )
    if brief.on():
        rows.append([btn("دیدن همه", emoji_key="btn_achievements", style=NAV, callback_data="ach_all")])
    if not is_group:
        rows.append([back_btn("menu:hub_city", "بازگشت به شهر")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def achievements_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«دیدن همه» on a group's short card: the whole list, with the way back."""
    query = update.callback_query
    user, view = await run_db(_panel_sync, update.effective_user)
    await query.answer()
    with brief.full():
        text, keyboard = _render(user, view, is_group=True)
    await send_screen(update, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(
        [*keyboard.inline_keyboard, [back_btn("menu:achievements", "بازگشت")]]))


async def achievements_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    user, view = await run_db(_panel_sync, update.effective_user)
    text, keyboard = _render(user, view, is_group=is_group)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("achievements")
    await send_screen(update, text, photo=photo, reply_markup=keyboard)


def _claim_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    result = achievements.claim_all(user)
    return user, result, achievements.evaluate(user)


async def achievements_claim_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    user, result, view = await run_db(_claim_sync, update.effective_user)
    if not result["claimed"]:
        await query.answer("چیزی برای دریافت نیست.", show_alert=True)
        return
    await query.answer(f"🎉 {len(result['claimed'])} دستاورد دریافت شد!")
    got = achievements._reward_text(result["reward"]) or "—"
    names = "، ".join(a.title for a in result["claimed"])
    text, keyboard = _render(user, view, is_group=is_group)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("achievements")
    await send_screen(
        update,
        f"🎉 <b>دستاورد دریافت شد!</b>\n{names}\n🎁 <b>{got}</b>\n\n━━━━━━━━━━━━━━━━━━━━\n" + text,
        photo=photo,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


def register(application) -> None:
    application.add_handler(CommandHandler("achievements", achievements_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(achievements_claim_callback, pattern=r"^ach_claim$"))
    application.add_handler(CallbackQueryHandler(achievements_all_callback, pattern=r"^ach_all$"))

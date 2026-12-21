"""Admin «اسکین‌های انحصاری»: open / close the real-money sale (game/skin_sales.py)."""
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.buttons import ADMIN, CONFIRM, DANGER, btn
from bot.utils import run_db, safe_edit_message_text
from game import skin_sales, skins

_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _panel_sync(action: str | None = None) -> tuple[str, bool]:
    if action:
        skin_sales.set_open(action == "on")
    st, sold = skin_sales.state(), skin_sales.sold()
    lines = ["🎭 <b>اسکین‌های انحصاری</b>", _DIV,
             "وضعیت فروش: " + ("✅ <b>باز</b>" if st["on"] else "⛔️ <b>بسته</b>"),
             f"💳 قیمت: <b>{skin_sales.PRICE:,}</b> تومان",
             f"🏷 {skin_sales.ALBUM_DISCOUNT}% تخفیف برای کسی که هر 6 اسکین همون هیولا رو داره",
             f"🛒 فروش کل: <b>{sum(sold.values()):,}</b>"]
    if st["on"]:
        lines += [_DIV, "🆕 <b>این هفته:</b>"]
        for key in st["fresh"]:
            slug = skin_sales.slug_of(key)
            lines.append(f"• {skins.EXCLUSIVES[slug]} ({skins.NAMES[slug]}) — {sold.get(key, 0):,} فروش")
        lines.append(f"عرضه‌شده: <code>{len(st['released'])}/{len(skin_sales.ORDER)}</code>")
        if st["next_in"] is not None:
            lines.append(f"⏳ 3 اسکین بعدی: {st['next_in'] // 86400} روز و {st['next_in'] % 86400 // 3600} ساعت دیگه")
    elif st["start"] is None:
        lines += [_DIV, "<i>با باز کردن فروش، 3 اسکین اول عرضه می‌شه و هر هفته 3 تا اضافه می‌شه.</i>"]
    else:
        lines += [_DIV, "<i>تقویم عرضه از قبل شروع شده و با باز کردن ادامه پیدا می‌کنه.</i>"]
    return "\n".join(lines), st["on"]


def _kb(on: bool) -> InlineKeyboardMarkup:
    switch = (btn("بستن فروش", emoji_key="btn_cancel", style=DANGER, callback_data="skadm:off") if on
              else btn("باز کردن فروش", emoji_key="btn_confirm", style=CONFIRM, callback_data="skadm:on"))
    return InlineKeyboardMarkup([[switch], [btn("بازگشت", emoji_key="btn_back", style=ADMIN, callback_data="menu:admin")]])


async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.owner import _is_admin

    query = update.callback_query
    if not _is_admin(update):
        await query.answer("⛔ فقط برای سازنده.", show_alert=True)
        return
    data = query.data or ""
    action = data.split(":")[1] if data.startswith("skadm:") else None
    text, on = await run_db(_panel_sync, action)
    if action:
        await query.answer("فروش باز شد" if on else "فروش بسته شد")
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=_kb(on))


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(panel, pattern=r"^skadm:(on|off)$"))

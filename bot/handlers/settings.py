"""«تنظیمات» — /setting in the DM and the word «تنظیمات» in the DM and in groups (owner 2026-12-25): every
animation and long message has its own switch (game/fx.py). In a group the panel belongs to whoever wrote the
word (bot/gates.py locks it); the notification switches stay in the DM."""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, DANGER, NAV, PRIMARY, back_btn, btn
from bot.utils import alert_text, get_emoji, run_db, send_screen
from game import dividers, fx
from game.creature import GameError

WORDS = ("تنظیمات", "تنظیمات من", "تنظیمات ربات", "setting", "settings")


def _hub(user, private: bool) -> tuple[str, InlineKeyboardMarkup]:
    rows, lines = [], []
    for place in fx.view(user):
        lines.append(f"{'🤖' if place['key'] == fx.BOT else '📱'} {place['title']}: <code>{place['on']}/{place['of']}</code> روشن")
        rows.append([btn(f"انیمیشن‌های {place['title']}", emoji_key="btn_settings", style=PRIMARY, callback_data=f"fx:p:{place['key']}")])
    if private:
        lines.append(f"🔔 اعلان‌ها: <b>{'روشن' if user.notifications_on else 'خاموش'}</b>")
        rows.append([btn("اعلان‌ها", emoji_key="btn_settings", style=NAV, callback_data="notif:menu")])
        rows.append([back_btn("menu:profile", "بازگشت به پروفایل")])
    return (f"{get_emoji('gear')} <b>تنظیمات</b>\n{dividers.line()}\n" + "\n".join(lines)
            + "\n\n<i>انیمیشن دوست نداری؟ هرکدوم رو جدا خاموش کن تا نتیجه همون لحظه بیاد.</i>"), InlineKeyboardMarkup(rows)


_SHORT = {"برج، سیاه‌چال و کمپین": "برج و کمپین", "تولد هیولا و اسکین": "تولد هیولا", "گزارش کامل نبرد": "گزارش نبرد"}


def _place(user, key: str) -> tuple[str, InlineKeyboardMarkup]:
    place = next(p for p in fx.view(user) if p["key"] == key)
    lines = [f"{get_emoji('gear')} <b>انیمیشن‌های {place['title']}</b>", dividers.line()]
    lines += [f"{i['emoji']} <b>{i['title']}</b>\n<i>{i['desc']}</i>" for i in place["items"]]
    # on / off is the ✅ / ❌ and the colour
    buttons = [btn(_SHORT.get(i["title"], i["title"]), emoji_key="btn_check" if i["on"] else "btn_cancel",
                   style=CONFIRM if i["on"] else DANGER, callback_data=f"fx:t:{i['key']}") for i in place["items"]]
    rows = [buttons[n:n + 2] for n in range(0, len(buttons), 2)]
    every = place["on"] == place["of"]
    rows.insert(0, [btn("خاموش کردن همه" if every else "روشن کردن همه", style=DANGER if every else CONFIRM, callback_data=f"fx:t:{key}")])
    rows.append([back_btn("fx:h", "بازگشت به تنظیمات")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _screen_sync(tg_user, private: bool, action: str = "h", key: str = ""):
    user, _ = get_or_create_user(tg_user)
    if action == "t":
        fx.change(user, key)
        key = key if key in fx.PLACES else fx.SWITCHES[key][0]
    return _hub(user, private) if action == "h" else _place(user, key)


async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text, keyboard = await run_db(_screen_sync, update.effective_user, update.effective_chat.type == "private")
    await send_screen(update, text, parse_mode="HTML", reply_markup=keyboard)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, action, *rest = query.data.split(":")
    try:
        text, keyboard = await run_db(_screen_sync, update.effective_user, update.effective_chat.type == "private", action, rest[0] if rest else "")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("ذخیره شد." if action == "t" else None)
    await send_screen(update, text, parse_mode="HTML", reply_markup=keyboard)


def register(application) -> None:
    application.add_handler(CommandHandler(["setting", "settings"], panel))
    application.add_handler(CallbackQueryHandler(callback, pattern=r"^fx:(?:h|p:(?:bot|app)|t:[a-z_]{3,12})$"))

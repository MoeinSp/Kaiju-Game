"""«آموزش‌ها» — how-to entries with the owner's videos (game/tutorials.py, owner 2026-12-05).

Players: «راهنما» → «آموزش‌ها» (tut:home) → an entry (tut:o:<key>); the «تف‌بازی» panel has a
direct button; a channel post can link to /start tut_<key>. With a video the entry is sent as
that video with the text as its caption; without one, just the text.

Owner / admins: «آموزش‌ها (ویدیو)» in the admin panel (tutadm:home) → «آپلود ویدیو» → send the
video in the private chat (a plain video, a GIF, or a video sent as a file all work). The upload
handler only acts while that prompt is open, so every other
video or file keeps going where it went before (registered in group 0 ahead of main.py's
private text/document dispatcher)."""

from __future__ import annotations

import logging

from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ApplicationHandlerStop, CallbackQueryHandler, ContextTypes, MessageHandler, filters

from bot.buttons import ADMIN, BACK, BATTLE, DANGER, LIST, NAV, PRIMARY, back_btn, btn
from bot.utils import run_db, safe_edit_message_text
from game import tutorials

logger = logging.getLogger(__name__)

AWAITING_KEY = "awaiting_tutorial_video"
CAPTION_MAX = 1024   # Telegram's caption limit (visible characters)


# ── the texts ─────────────────────────────────────────────────────────────────

def _spit_inline_text(username: str) -> str:
    from game import spit_texts
    from game.spitgame import NEWBIE_DIAMONDS

    at, g = f"@{username}", spit_texts.GAMES
    return (
        "🎬 <b>آموزش: تف‌بازی با آیدی توی هر چتی</b>\n"
        "توی پیوی رفیقت یا هر گروهی می‌تونی تف‌بازی راه بندازی، حتی اگه ربات اونجا نباشه.\n\n"
        "<b>روش 1: از لیست بازی‌ها</b>\n"
        f"1. توی چت بنویس <b>{at}</b> و یه فاصله بزن (نفرست)\n"
        "2. چند لحظه صبر کن تا لیست بازی‌ها بالای کیبورد بیاد\n"
        f"3. یکی رو بزن: {g['far']['title']}، {g['luck']['title']}، {g['hide']['title']} یا «هر سه بازی»\n\n"
        "<b>روش 2: کارت خود ربات</b>\n"
        f"بنویس <b>{at} دوربرد</b> (یا شانسی / قایم) و بفرست. "
        "ربات خودش کارت دعوت رو با ایموجی‌های ویژه می‌فرسته. اسم بازی رو ننویسی، هر سه بازی رو میاره.\n\n"
        "<b>بعدش چی؟</b>\n"
        "• رفیقت روی کارت، بازی رو قبول می‌کنه و یه‌راست می‌ره توی بازی\n"
        "• تو هم روی همون کارت «ورود به بازی» رو بزن\n"
        "• بازی با ورود هر دو نفر شروع می‌شه و برنده روی همون کارت نوشته می‌شه\n\n"
        "💡 توی گروهی که ربات عضوشه، کافیه بنویسی «تف‌بازی».\n"
        "💎 رفیقت تازه‌وارده؟ اول یه هیولا می‌گیره و بعد می‌ره سر بازی. "
        f"اولین تف‌بازیش با تو باشه، هر دوتون {NEWBIE_DIAMONDS} الماس می‌گیرین."
    )


_TEXTS = {"spit_inline": _spit_inline_text}


def tutorial_text(key: str, username: str) -> str:
    return _TEXTS[key](username or "bot")


# ── players ───────────────────────────────────────────────────────────────────

def _home_markup(back: str = "guide:home") -> InlineKeyboardMarkup:
    rows = [[btn(title, emoji_key="btn_tutorial", style=LIST, callback_data=f"tut:o:{key}")]
            for key, (title, _line) in tutorials.TUTORIALS.items()]
    rows.append([back_btn(back, "بازگشت به راهنما")])
    return InlineKeyboardMarkup(rows)


def _home_text() -> str:
    lines = ["🎬 <b>آموزش‌ها</b>", "آموزش‌های کوتاه، با فیلم.", ""]
    for title, line in tutorials.TUTORIALS.values():
        lines.append(f"▫️ <b>{title}</b>\n    <i>{line}</i>")
    return "\n".join(lines)


def _entry_markup(key: str) -> InlineKeyboardMarkup:
    rows = []
    if key == "spit_inline":
        rows.append([btn("امتحانش کن: دعوت رفیق", emoji_key="btn_friends", style=BATTLE, switch_inline_query="")])
    rows.append([btn("همه‌ی آموزش‌ها", emoji_key="btn_tutorial", style=NAV, callback_data="tut:home")])
    return InlineKeyboardMarkup(rows)


async def send_tutorial(bot, chat_id: int, key: str) -> None:
    """The entry as a new message: its video with the text as caption, or the text alone."""
    text = tutorial_text(key, bot.username)
    markup = _entry_markup(key)
    video = await run_db(tutorials.get_video, key)
    if video:
        file_id, kind = video
        send = {"video": bot.send_video, "animation": bot.send_animation, "document": bot.send_document}[kind]
        long = len(_visible(text)) > CAPTION_MAX
        try:
            await send(chat_id, file_id, caption=None if long else text, parse_mode="HTML",
                       reply_markup=None if long else markup)
            if not long:
                return
        except TelegramError as exc:   # a stale file_id (another bot token?) — fall back to the text
            logger.warning("tutorial %s video failed: %s", key, exc)
    await bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)


def _visible(html_text: str) -> str:
    import re

    return re.sub(r"<[^>]+>", "", html_text)


async def tutorial_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    if parts[1] == "home":
        await query.answer()
        await safe_edit_message_text(query, _home_text(), parse_mode="HTML", reply_markup=_home_markup())
        return
    key = parts[2] if len(parts) > 2 else ""
    if key not in tutorials.TUTORIALS:
        await query.answer("این آموزش دیگه نیست.", show_alert=True)
        return
    await query.answer()
    chat = query.message.chat if query.message else None
    await send_tutorial(context.bot, chat.id if chat else update.effective_user.id, key)


async def start_link(update: Update, context: ContextTypes.DEFAULT_TYPE, arg: str) -> bool:
    """/start tut_<key> (a channel post's button) or /start tut (the list)."""
    key = arg[4:]
    if not key:
        await update.effective_message.reply_text(_home_text(), parse_mode="HTML", reply_markup=_home_markup())
        return True
    if key not in tutorials.TUTORIALS:
        return False
    await send_tutorial(context.bot, update.effective_chat.id, key)
    return True


# ── the owner's upload ────────────────────────────────────────────────────────

def _is_admin(update: Update) -> bool:
    from bot.handlers.owner import _is_admin as is_admin

    return is_admin(update)


def _admin_markup(have: dict[str, str]) -> InlineKeyboardMarkup:
    rows = []
    for key, (title, _line) in tutorials.TUTORIALS.items():
        rows.append([btn(("✅ " if key in have else "➕ ") + title, style=LIST, callback_data=f"tutadm:k:{key}")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return InlineKeyboardMarkup(rows)


def _admin_key_markup(key: str, has_video: bool) -> InlineKeyboardMarkup:
    rows = [[btn("عوض کردن ویدیو" if has_video else "آپلود ویدیو", emoji_key="btn_tutorial", style=PRIMARY,
                 callback_data=f"tutadm:up:{key}")],
            [btn("پیش‌نمایش (همون که بازیکن می‌بینه)", style=ADMIN, callback_data=f"tut:o:{key}")]]
    if has_video:
        rows.append([btn("حذف ویدیو", emoji_key="btn_delete", style=DANGER, callback_data=f"tutadm:rm:{key}")])
    rows.append([back_btn("tutadm:home", "بازگشت به آموزش‌ها")])
    return InlineKeyboardMarkup(rows)


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    have = await run_db(tutorials.videos)
    text = ("🎬 <b>آموزش‌ها (ویدیو)</b>\n"
            "بازیکن‌ها از «راهنما» ← «آموزش‌ها» می‌بیننشون. هر آموزش یه متن ثابت داره و یه ویدیو که خودت آپلود می‌کنی.\n"
            "✅ ویدیو داره · ➕ هنوز ویدیو نداره\n\n"
            "لینک مستقیم برای کانال:\n" +
            "\n".join(f"<b>{t}</b>: https://t.me/{context.bot.username}?start=tut_{k}" for k, (t, _l) in tutorials.TUTORIALS.items()))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=_admin_markup(have),
                                 disable_web_page_preview=True)


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    verb, key = parts[1], (parts[2] if len(parts) > 2 else "")
    if verb == "home":
        context.user_data.pop(AWAITING_KEY, None)
        await query.answer()
        await admin_panel(update, context)
        return
    if key not in tutorials.TUTORIALS:
        await query.answer("این آموزش نیست.", show_alert=True)
        return
    title = tutorials.TUTORIALS[key][0]
    if verb == "up":
        context.user_data[AWAITING_KEY] = key
        await query.answer()
        await safe_edit_message_text(
            query, f"🎬 <b>{title}</b>\n\nحالا ویدیو رو همین‌جا بفرست (ویدیو، گیف یا فایل ویدیویی).\n"
                   "متن آموزش خودکار زیرش می‌آد، کپشن لازم نیست.",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[btn("انصراف", emoji_key="btn_cancel", style=BACK,
                                                                       callback_data=f"tutadm:k:{key}")]]))
        return
    if verb == "rm":
        await run_db(tutorials.clear_video, key)
        await query.answer("ویدیو حذف شد. حالا فقط متن نشون داده می‌شه.", show_alert=True)
    else:
        context.user_data.pop(AWAITING_KEY, None)
        await query.answer()
    has_video = await run_db(tutorials.get_video, key) is not None
    await safe_edit_message_text(
        query, f"🎬 <b>{title}</b>\n" + ("✅ ویدیو داره." if has_video else "➕ هنوز ویدیو نداره؛ فعلاً فقط متن نشون داده می‌شه."),
        parse_mode="HTML", reply_markup=_admin_key_markup(key, has_video))


async def capture_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    key = context.user_data.get(AWAITING_KEY)
    if not key:
        return                       # not ours: other handlers see this message as before
    if not _is_admin(update):
        context.user_data.pop(AWAITING_KEY, None)
        return
    msg = update.effective_message
    if msg.video:
        file_id, kind = msg.video.file_id, "video"
    elif msg.animation:
        file_id, kind = msg.animation.file_id, "animation"
    elif msg.document and (msg.document.mime_type or "").startswith("video/"):
        file_id, kind = msg.document.file_id, "document"
    else:
        return
    context.user_data.pop(AWAITING_KEY, None)
    await run_db(tutorials.set_video, key, file_id, kind)
    await msg.reply_text(
        f"✅ ویدیوی «{tutorials.TUTORIALS[key][0]}» ذخیره شد. این شکلی به بازیکن‌ها نشون داده می‌شه:",
        parse_mode="HTML")
    await send_tutorial(context.bot, msg.chat_id, key)
    await msg.reply_text("برگشت به پنل:", reply_markup=InlineKeyboardMarkup([[back_btn("tutadm:home", "آموزش‌ها (ویدیو)")]]))
    raise ApplicationHandlerStop     # a video file must not reach the backup-restore upload too


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(tutorial_callback, pattern=r"^tut:(home|o:[a-z_]+)$"))
    application.add_handler(CallbackQueryHandler(admin_callback, pattern=r"^tutadm:(home|k:[a-z_]+|up:[a-z_]+|rm:[a-z_]+)$"))
    application.add_handler(
        # group 0, registered before main.py's private text/document dispatcher: no other private
        # handler takes videos (the receipt one takes photos/images/PDF only)
        MessageHandler(filters.ChatType.PRIVATE & (filters.VIDEO | filters.ANIMATION | filters.Document.VIDEO), capture_video))

"""«هدیه‌ی برگشت» (game/comeback.py): the message to players who have been away for a week, and taking the gift."""

import asyncio
import html
import logging

from telegram import InlineKeyboardMarkup, Update
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import creature_name, get_or_create_user
from bot.buttons import CONFIRM, NAV, PRIMARY, back_btn, btn
from bot.utils import alert_text, get_cached_file_id, invalidate_cached_file_id, run_db, safe_edit_message_text, store_cached_file_id
from game import comeback, constants
from game.creature import GameError

logger = logging.getLogger(__name__)
SECONDS = 300
PAUSE = 0.08   # between two messages


def render(msg: dict) -> tuple[str, InlineKeyboardMarkup]:
    days, kaiju = msg["days"], msg["kaiju"]
    if kaiju is None:
        head = [f"🥚 <b>تخمت هنوز منتظرته!</b>\n<code>{days}</code> روزه گرمه و هیچ‌کس نشکسته‌ش."]
    else:
        head = [f"🦖 <b>{html.escape(creature_name(kaiju))} دلش برات تنگ شده!</b>\n<code>{days}</code> روزه چشمش به دره."]
    lines = head + ["", "🎁 <b>یه هدیه برات کنار گذاشته:</b>", *comeback.gift_lines()]
    rows = []
    if kaiju is None:
        lines += ["", "تخمت رو بشکن تا هدیه‌ت هم باز شه."]
        rows.append([btn("شکستن تخم", emoji_key="btn_hatch", style=CONFIRM, callback_data="menu:me")])
    else:
        rows.append([btn("گرفتن هدیه", emoji_key="btn_gift", style=CONFIRM, callback_data="cbk:claim")])
        if msg["steps_left"]:
            lines += ["", f"📖 آموزشت هم نصفه مونده: فقط <code>{msg['steps_left']}</code> قدم تا آخر فصل <code>{msg['chapter']}</code>."]
            rows.append([btn("ادامه‌ی آموزش", emoji_key="btn_skill", style=PRIMARY, callback_data="step:card")])
    rows.append([btn("دیگه نفرست", emoji_key="btn_cancel", style=NAV, callback_data="cbk:off")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def _send(bot, msg: dict) -> None:
    text, kb = render(msg)
    try:
        path = await run_db(comeback.picture, msg["kaiju"])
    except Exception:  # noqa: BLE001 — a card that cannot be drawn must not cost the message
        logger.exception("comeback card failed")
        path = None
    if not path:
        await bot.send_message(chat_id=msg["user_id"], text=text, parse_mode="HTML", reply_markup=kb)
        return
    known = get_cached_file_id(path)
    if known:
        try:
            await bot.send_photo(chat_id=msg["user_id"], photo=known, caption=text, parse_mode="HTML", reply_markup=kb)
            return
        except BadRequest:
            invalidate_cached_file_id(path)
    with open(path, "rb") as f:
        sent = await bot.send_photo(chat_id=msg["user_id"], photo=f, caption=text, parse_mode="HTML", reply_markup=kb)
    if getattr(sent, "photo", None):
        store_cached_file_id(path, sent.photo[-1].file_id)


async def comeback_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.notify import _opt_out

    for user_id in await run_db(comeback.due):
        msg = await run_db(comeback.open_gift, user_id)
        if msg is None:
            continue
        try:
            await _send(context.bot, msg)
        except Forbidden:   # blocked the bot, or never opened it
            await run_db(comeback.undo, msg)
            await run_db(_opt_out, user_id)
        except RetryAfter:   # Telegram asks for a break: the rest next time
            await run_db(comeback.undo, msg)
            return
        except BadRequest:   # this chat cannot be written to: stays marked, or it would be tried every 5 minutes
            logger.warning("comeback message refused for one player", exc_info=True)
        except TelegramError:
            await run_db(comeback.undo, msg)
        await asyncio.sleep(PAUSE)


def _claim_sync(tg_user):
    from game import story

    user, _ = get_or_create_user(tg_user)
    child = comeback.claim(user)
    return child, story.get_active_quest(user) is not None


async def claim_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot import live
    from bot.handlers.breeding import _GLOW
    from game.media import get_creature_image_path

    query = update.callback_query
    try:
        child, learning = await run_db(_claim_sync, update.effective_user)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🎁 هدیه‌ت رسید!")
    # already rolled and saved; no buttons meanwhile
    for beat in () if await live.off(update, "hatch") else (
        "🥚 <b>تخم داره تکون می‌خوره…</b>",
        "🐣 <b>ترک برداشت!</b>\n<i>یه چیزی داره از توش بیرون میاد…</i>",
        f"🐣💥 <b>داره می‌شکنه!</b>\nیه نور {_GLOW.get(child.rarity, '✨')} از ترک‌ها بیرون می‌زنه…",
    ):
        await safe_edit_message_text(query, beat, parse_mode="HTML")
        await asyncio.sleep(1.1)
    rows = [[btn("هیولاهام", emoji_key="btn_collection", style=PRIMARY, callback_data="menu:collection")]]
    if learning:
        rows.insert(0, [btn("ادامه‌ی آموزش", emoji_key="btn_skill", style=CONFIRM, callback_data="step:card")])
    rows.append([back_btn("menu:me", "منوی اصلی")])
    await safe_edit_message_text(
        query,
        "🎉 <b>خوش برگشتی!</b>\n\n"
        f"🦖 از تخم شانسیت <b>{child.name}</b> بیرون اومد\n"
        f"✨ نایابی: <b>{constants.RARITY_LABELS[child.rarity]}</b>\n\n"
        f"💎 <code>{comeback.DIAMONDS}</code> الماس و یه کارت سرعت <code>{comeback.CARD_MINUTES}</code> دقیقه‌ای هم گرفتی.",
        photo=get_creature_image_path(child), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )


def _off_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    comeback.mute(user)


async def off_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await run_db(_off_sync, update.effective_user)
    await query.answer("باشه، دیگه این پیام رو نمی‌فرستم. هدیه‌ت سر جاشه. از «پروفایل ← اعلان‌ها» دوباره روشن می‌شه.", show_alert=True)
    old = query.message.reply_markup if query.message else None
    if old:
        rows = [r for r in old.inline_keyboard if r[0].callback_data != "cbk:off"]
        try:
            await query.edit_message_reply_markup(InlineKeyboardMarkup(rows))
        except TelegramError:
            pass


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(claim_callback, pattern=r"^cbk:claim$"))
    application.add_handler(CallbackQueryHandler(off_callback, pattern=r"^cbk:off$"))
    if application.job_queue:
        application.job_queue.run_repeating(comeback_job, interval=SECONDS, first=150)

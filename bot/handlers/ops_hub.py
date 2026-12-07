"""Activate the owner ops Topics hub — with a PV confirm before creating topics."""

from __future__ import annotations

import html
import logging

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.buttons import ADMIN, NAV, btn
from bot.utils import run_db, safe_edit_message_text
from config import OWNER_TELEGRAM_ID

log = logging.getLogger("kaiju.ops_hub")


def _is_owner_user(user) -> bool:
    return user is not None and user.id == OWNER_TELEGRAM_ID


def _choice_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("📊 گروه گزارشات (تاپیک)", style=ADMIN, callback_data=f"ops_pick:reports:{chat_id}")],
        [btn("🎮 گروه معمولی بازی", style=NAV, callback_data=f"ops_pick:normal:{chat_id}")],
    ])


async def _ask_owner_role(bot, chat, *, title: str | None = None) -> bool:
    """DM the owner: reports hub vs normal game group. Returns True if the ask was sent."""
    chat_id = chat.id
    name = html.escape(title or getattr(chat, "title", None) or str(chat_id))
    text = (
        "🏷 <b>این گروه رو چطور استفاده کنم؟</b>\n\n"
        f"گروه: <b>{name}</b>\n"
        f"آیدی: <code>{chat_id}</code>\n\n"
        "📊 <b>گروه گزارشات</b> — تاپیک می‌سازم و بکاپ/گزارش‌ها رو اینجا می‌فرستم "
        "(رسید خرید همچنان فقط توی پیوی بات می‌مونه).\n\n"
        "🎮 <b>گروه معمولی</b> — مثل بقیه‌ی گروه‌های بازی، بدون هاب گزارشات."
    )
    try:
        await bot.send_message(
            chat_id=OWNER_TELEGRAM_ID,
            text=text,
            parse_mode="HTML",
            reply_markup=_choice_keyboard(chat_id),
        )
        return True
    except Exception:  # noqa: BLE001
        log.exception("could not DM owner for ops role pick chat=%s", chat_id)
        return False


async def activate_ops_hub(bot, chat, *, announce: bool = True) -> str:
    """Create topics in `chat` and save as the ops hub. Returns a status message."""
    from game import ops_hub

    chat_id = chat.id if hasattr(chat, "id") else int(chat)
    try:
        full = await bot.get_chat(chat_id)
    except Exception as exc:  # noqa: BLE001
        return f"نتونستم اطلاعات گروه رو بخونم: {exc}"

    if not getattr(full, "is_forum", False):
        return (
            "این گروه Topics نداره.\n"
            "اول توی تنظیمات گروه «Topics / موضوعات» رو روشن کن، بعد دوباره تأیید کن یا /ops_setup بزن."
        )

    try:
        me = await bot.get_chat_member(chat_id, (await bot.get_me()).id)
    except Exception as exc:  # noqa: BLE001
        return f"نتونستم وضعیت ادمین خودم رو چک کنم: {exc}"

    if getattr(me, "status", None) not in ("administrator", "creator"):
        return "اول من رو ادمین کن (با دسترسی مدیریت Topics)، بعد دوباره تأیید کن."

    can_topics = getattr(me, "can_manage_topics", None)
    if can_topics is False:
        return "دسترسی «Manage Topics / مدیریت موضوعات» رو برای من روشن کن و دوباره بزن."

    try:
        topics = await ops_hub.ensure_topics(bot, chat_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("ops ensure_topics failed chat=%s", chat_id)
        return f"ساخت تاپیک‌ها شکست خورد: {exc}"

    lines = [
        "✅ <b>هاب گزارشات فعال شد</b>",
        f"گروه: <code>{chat_id}</code>",
        "",
        "تاپیک‌ها:",
    ]
    for key, title in ops_hub.TOPICS:
        tid = topics.get(key)
        lines.append(f"• {title} → <code>{tid}</code>" if tid else f"• {title} → —")
    lines.append("")
    lines.append(
        "<i>بکاپ دیتابیس و گزارش‌های سیستمی اینجا میان. "
        "رسید خرید با دکمه‌ی تأیید مثل قبل فقط توی پیوی بات می‌مونه.</i>"
    )
    text = "\n".join(lines)
    if announce:
        from game import ops_hub as oh

        posted = await oh.send_text(bot, "misc", text)
        if not posted:
            try:
                await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML")
            except Exception:  # noqa: BLE001
                pass
    return text


async def maybe_activate_on_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Owner just promoted the bot to admin → ask in PV (don't create topics yet)."""
    result = update.my_chat_member
    if result is None or result.chat.type not in ("group", "supergroup"):
        return False
    if not _is_owner_user(result.from_user):
        return False

    new = result.new_chat_member
    old = result.old_chat_member
    if new.status not in ("administrator", "creator"):
        return False
    if old.status in ("administrator", "creator"):
        return False

    asked = await _ask_owner_role(context.bot, result.chat, title=result.chat.title)
    if asked:
        try:
            await context.bot.send_message(
                chat_id=result.chat.id,
                text="⏳ منتظر تأیید سازنده توی پیوی بات هستم (گروه معمولی یا گزارشات).",
            )
        except Exception:  # noqa: BLE001
            pass
    log.info("ops role ask sent for chat=%s ok=%s", result.chat.id, asked)
    return True  # skip normal welcome until owner picks


async def ops_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner_user(query.from_user):
        await query.answer("فقط مالک.", show_alert=True)
        return
    parts = (query.data or "").split(":")
    if len(parts) != 3:
        await query.answer()
        return
    _, choice, chat_s = parts
    try:
        chat_id = int(chat_s)
    except ValueError:
        await query.answer("آیدی گروه نامعتبر.", show_alert=True)
        return

    await query.answer()

    if choice == "reports":
        # Minimal chat-like object with .id
        class _Chat:
            id = chat_id

        status = await activate_ops_hub(context.bot, _Chat(), announce=True)
        await safe_edit_message_text(query, status, parse_mode="HTML")
        return

    if choice == "normal":
        from bot.handlers.welcome import _build_welcome_text
        from bot.handlers.group_words import announce_setup

        try:
            await context.bot.send_message(
                chat_id=chat_id, text=_build_welcome_text(), parse_mode="HTML",
            )
            await announce_setup(context.bot, chat_id)
        except Exception:  # noqa: BLE001
            log.exception("normal-group welcome failed chat=%s", chat_id)
        await safe_edit_message_text(
            query,
            f"🎮 اوکی — گروه <code>{chat_id}</code> به‌عنوان <b>گروه معمولی بازی</b> موند.\n"
            "هاب گزارشات روش فعال نشد.",
            parse_mode="HTML",
        )
        return

    await safe_edit_message_text(query, "گزینه نامعتبر.")


async def ops_setup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner-only: ask in PV (from a group) or remind to open the group."""
    if not _is_owner_user(update.effective_user):
        return
    chat = update.effective_chat
    if chat is None or chat.type not in ("group", "supergroup"):
        await update.effective_message.reply_text(
            "این دستور رو داخل گروهی بزن که می‌خوای نقشش رو مشخص کنی؛ "
            "بعد توی پیوی ازت می‌پرسم معمولی باشه یا گزارشات."
        )
        return
    asked = await _ask_owner_role(context.bot, chat, title=chat.title)
    if asked:
        await update.effective_message.reply_text(
            "✅ سؤال رو توی پیوی برات فرستادم — یکی از دو گزینه رو بزن.",
        )
    else:
        await update.effective_message.reply_text(
            "نتونستم پیوی برات پیام بفرستم؛ اول /start بزن توی پیوی بات.",
        )


async def ops_status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner_user(update.effective_user):
        return
    from game import ops_hub

    hub = await run_db(ops_hub.get_hub)
    if not hub:
        text = (
            "هاب گزارشات هنوز تنظیم نشده.\n"
            "توی گروه Topics ادمینم کن یا /ops_setup بزن؛ بعد توی پیوی «گروه گزارشات» رو انتخاب کن."
        )
    else:
        # backfill any newly-added topic keys (safe if already complete)
        try:
            topics = await ops_hub.ensure_topics(context.bot, hub["chat_id"])
            hub = {"chat_id": hub["chat_id"], "topics": topics}
        except Exception:  # noqa: BLE001
            log.exception("ops_status ensure_topics failed")
        lines = [
            f"📍 هاب فعال: <code>{hub['chat_id']}</code>",
            f"تاپیک‌ها ({len(hub['topics'])}/{len(ops_hub.TOPICS)}):",
        ]
        for key, title in ops_hub.TOPICS:
            lines.append(f"• {title}: <code>{hub['topics'].get(key, '—')}</code>")
        text = "\n".join(lines)
    await update.effective_message.reply_text(text, parse_mode="HTML")


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(ops_pick_callback, pattern=r"^ops_pick:(reports|normal):-?\d+$"))
    application.add_handler(CommandHandler("ops_setup", ops_setup_cmd, filters=filters.ChatType.GROUPS))
    application.add_handler(CommandHandler("ops_status", ops_status_cmd, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("ops_status", ops_status_cmd, filters=filters.ChatType.GROUPS))

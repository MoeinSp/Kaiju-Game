"""Activate the owner ops Topics hub and /ops_setup command."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes, filters

from bot.utils import run_db
from config import OWNER_TELEGRAM_ID

log = logging.getLogger("kaiju.ops_hub")


def _is_owner_user(user) -> bool:
    return user is not None and user.id == OWNER_TELEGRAM_ID


async def activate_ops_hub(bot, chat, *, announce: bool = True) -> str:
    """Create topics in `chat` and save as the ops hub. Returns a status message."""
    from game import ops_hub

    chat_id = chat.id
    try:
        full = await bot.get_chat(chat_id)
    except Exception as exc:  # noqa: BLE001
        return f"نتونستم اطلاعات گروه رو بخونم: {exc}"

    if not getattr(full, "is_forum", False):
        return (
            "این گروه Topics نداره.\n"
            "اول توی تنظیمات گروه «Topics / موضوعات» رو روشن کن، بعد دوباره /ops_setup بزن."
        )

    try:
        me = await bot.get_chat_member(chat_id, (await bot.get_me()).id)
    except Exception as exc:  # noqa: BLE001
        return f"نتونستم وضعیت ادمین خودم رو چک کنم: {exc}"

    if getattr(me, "status", None) not in ("administrator", "creator"):
        return "اول من رو ادمین کن (با دسترسی مدیریت Topics)، بعد /ops_setup بزن."

    can_topics = getattr(me, "can_manage_topics", None)
    # Some clients leave the flag None when "all rights" are granted.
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
    """If the owner just promoted the bot to admin in a forum group, set up the hub.

    Returns True when this update was handled as an ops-hub activation.
    """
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
        return False  # already admin — don't recreate on every right tweak

    # Small private ops groups are OK (skip the normal MIN_GROUP_MEMBERS leave).
    status = await activate_ops_hub(context.bot, result.chat, announce=True)
    log.info("ops hub auto-activate by owner: %s", status[:120])
    return True


async def ops_setup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner-only: /ops_setup in a Topics group → create hub topics."""
    if not _is_owner_user(update.effective_user):
        return
    chat = update.effective_chat
    if chat is None or chat.type not in ("group", "supergroup"):
        await update.effective_message.reply_text(
            "این دستور رو داخل همون گروهی بزن که می‌خوای هاب گزارشات باشه (با Topics)."
        )
        return
    status = await activate_ops_hub(context.bot, chat, announce=True)
    try:
        await update.effective_message.reply_text(status, parse_mode="HTML")
    except Exception:  # noqa: BLE001
        pass


async def ops_status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner_user(update.effective_user):
        return
    from game import ops_hub

    hub = await run_db(ops_hub.get_hub)
    if not hub:
        text = "هاب گزارشات هنوز تنظیم نشده. توی گروه Topics بزن: /ops_setup"
    else:
        lines = [f"📍 هاب فعال: <code>{hub['chat_id']}</code>", "تاپیک‌ها:"]
        for key, title in ops_hub.TOPICS:
            lines.append(f"• {title}: <code>{hub['topics'].get(key, '—')}</code>")
        text = "\n".join(lines)
    await update.effective_message.reply_text(text, parse_mode="HTML")


def register(application) -> None:
    application.add_handler(CommandHandler("ops_setup", ops_setup_cmd, filters=filters.ChatType.GROUPS))
    application.add_handler(CommandHandler("ops_status", ops_status_cmd, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("ops_status", ops_status_cmd, filters=filters.ChatType.GROUPS))

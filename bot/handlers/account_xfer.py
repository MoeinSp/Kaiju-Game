"""Public account handoff via ``/transfer`` (sell / new Telegram id).

Admin panel still has the same token tools; this is the player-facing command path.
Redeem also works through ``/start axfer_<code>`` (see private.start).
"""

from __future__ import annotations

import html

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, DANGER, PRIMARY, btn
from bot.utils import alert_text, run_db
from game.account_transfer import (
    TOKEN_TTL_CHOICES,
    active_token_for,
    create_token,
    overwrite_confirm_phrase,
    parse_code_arg,
    preview_token,
    preview_transfer,
    revoke_active_for,
    _token_public,
)
from game.creature import GameError


def _help_text(live: dict | None) -> str:
    ttl_opts = " · ".join(f"<code>{h}</code>={label}" for h, label in TOKEN_TTL_CHOICES)
    lines = [
        "🔄 <b>انتقال اکانت</b>",
        "",
        "برای فروش اکانت یا عوض کردن تلگرام:",
        "• <code>/transfer new</code> — ساخت توکن ۲۴ ساعته",
        "• <code>/transfer new 48</code> — مهلت دلخواه",
        f"  ساعت‌های مجاز: {ttl_opts}",
        "• <code>/transfer revoke</code> — باطل کردن توکن فعال",
        "• <code>/transfer کد</code> — دریافت اکانت (خریدار)",
        "",
        "<blockquote>توکن یک‌بارمصرفه. لینک رو فقط به خریدار بده. "
        "تا وقتی مصرف نشده خودت هنوز با همین تلگرام بازی می‌کنی؛ "
        "بعد از مصرف، اکانت می‌چسبه به تلگرام خریدار.</blockquote>",
    ]
    if live:
        lines.extend([
            "",
            f"🔑 توکن فعال: <code>{live['code']}</code>",
            f"⏰ تا: <b>{html.escape(live['expires_label'])}</b>",
            f"لینک:\n<code>{html.escape(live['link'])}</code>",
        ])
    return "\n".join(lines)


def _token_card(info: dict) -> str:
    return (
        f"🔑 <b>توکن انتقال ساخته شد</b>\n\n"
        f"کد: <code>{info['code']}</code>\n"
        f"لینک:\n<code>{html.escape(info['link'])}</code>\n\n"
        f"⏰ معتبر تا: <b>{html.escape(info['expires_label'])}</b> (تهران)\n\n"
        "<blockquote>این رو به خریدار بده. با باز کردن لینک (یا "
        f"<code>/transfer {info['code']}</code>) اکانت می‌ره روش. "
        "توکن جدید قبلی رو باطل می‌کنه.</blockquote>"
    )


def _load_live(user_id: int) -> dict | None:
    tok = active_token_for(user_id)
    return _token_public(tok) if tok else None


async def transfer_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """``/transfer`` — status/help, new, revoke, or redeem a code."""
    message = update.effective_message
    if message is None or update.effective_user is None:
        return
    user, _ = await run_db(get_or_create_user, update.effective_user)
    args = [a.strip() for a in (context.args or []) if a.strip()]

    if not args:
        live = await run_db(_load_live, user.id)
        rows = [
            [btn("🔑 ساخت توکن ۲۴ساعته", style=CONFIRM, callback_data="axfer_cmd:new:24")],
            [btn("🔑 ۴۸ ساعت", style=PRIMARY, callback_data="axfer_cmd:new:48"),
             btn("🔑 ۷ روز", style=PRIMARY, callback_data="axfer_cmd:new:168")],
        ]
        if live:
            rows.append([btn("🚫 باطل کردن توکن", style=DANGER, callback_data="axfer_cmd:revoke")])
        await message.reply_text(
            _help_text(live), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    head = args[0].lower()

    if head in ("new", "create", "ساخت", "بساز"):
        hours = 24
        if len(args) >= 2:
            if not args[1].isdigit():
                await message.reply_text(
                    "ساعت اعتبار باید عدد باشه؛ مثلاً <code>/transfer new 48</code>",
                    parse_mode="HTML",
                )
                return
            hours = int(args[1])
        try:
            info = await run_db(create_token, user.id, hours, user.id)
        except GameError as exc:
            await message.reply_text(f"❌ {exc}", parse_mode="HTML")
            return
        await message.reply_text(
            _token_card(info), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("🚫 باطل کردن", style=DANGER, callback_data="axfer_cmd:revoke")],
            ]),
        )
        return

    if head in ("revoke", "cancel", "باطل", "لغو"):
        try:
            info = await run_db(revoke_active_for, user.id)
        except GameError as exc:
            await message.reply_text(f"❌ {exc}", parse_mode="HTML")
            return
        await message.reply_text(
            f"🚫 توکن <code>{html.escape(info['code'])}</code> باطل شد.",
            parse_mode="HTML",
        )
        return

    if head in ("help", "راهنما", "?"):
        live = await run_db(_load_live, user.id)
        await message.reply_text(_help_text(live), parse_mode="HTML")
        return

    # Anything else → try redeem as a code
    code = parse_code_arg(args[0])
    if code is None:
        await message.reply_text(
            "دستور نامعتبره.\n"
            "<code>/transfer</code> · <code>/transfer new</code> · "
            "<code>/transfer revoke</code> · <code>/transfer کد</code>",
            parse_mode="HTML",
        )
        return
    await _start_redeem(update, context, code)


async def _start_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE, code: str) -> None:
    """Show confirm (and typed overwrite if needed) for a buyer redeeming a code."""
    from bot.handlers.private import AWAITING_PLAYER_KEY, _axfer_offer_text

    message = update.effective_message
    buyer_id = int(update.effective_user.id)
    try:
        info = await run_db(preview_token, code)
        dest = await run_db(preview_transfer, info["from_id"], buyer_id)
    except GameError as exc:
        await message.reply_text(f"❌ {exc}", parse_mode="HTML")
        return
    if int(info["from_id"]) == buyer_id:
        await message.reply_text("این توکن مال همون اکانتیه که الان روشی.")
        return

    overwrite = bool(dest.get("overwrite_dest"))
    if overwrite:
        phrase = dest.get("confirm_phrase") or overwrite_confirm_phrase(buyer_id)
        context.user_data[AWAITING_PLAYER_KEY] = {
            "action": "axfer_phrase",
            "code": code,
            "phrase": phrase,
            "to_id": buyer_id,
        }
        await message.reply_text(
            _axfer_offer_text(info, overwrite=True, dest_info=dest)
            + f"\n\nبرای ادامه دقیقاً این رو بفرست:\n<code>{html.escape(phrase)}</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data="axfer_no")],
            ]),
        )
        return

    # Empty / free dest — one-tap confirm
    await message.reply_text(
        _axfer_offer_text(info, overwrite=False, dest_info=dest),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                btn("✅ دریافت اکانت", emoji_key="btn_confirm", style=CONFIRM,
                    callback_data=f"axfer_ok:{info['code']}"),
                btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data="axfer_no"),
            ],
        ]),
    )


async def axfer_cmd_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Inline helpers under ``/transfer``: new:<hours> / revoke."""
    query = update.callback_query
    if query is None or update.effective_user is None:
        return
    parts = (query.data or "").split(":")
    # axfer_cmd:new:24 | axfer_cmd:revoke
    if len(parts) < 2:
        await query.answer()
        return
    action = parts[1]
    user, _ = await run_db(get_or_create_user, update.effective_user)

    if action == "revoke":
        try:
            info = await run_db(revoke_active_for, user.id)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer("باطل شد")
        await query.edit_message_text(
            f"🚫 توکن <code>{html.escape(info['code'])}</code> باطل شد.",
            parse_mode="HTML",
        )
        return

    if action == "new":
        hours = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 24
        try:
            info = await run_db(create_token, user.id, hours, user.id)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer("ساخته شد")
        await query.edit_message_text(
            _token_card(info), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("🚫 باطل کردن", style=DANGER, callback_data="axfer_cmd:revoke")],
            ]),
        )
        return

    await query.answer()


def register(application) -> None:
    from telegram.ext import CallbackQueryHandler

    application.add_handler(CommandHandler("transfer", transfer_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("axfer", transfer_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(axfer_cmd_callback, pattern=r"^axfer_cmd:(new:\d+|revoke)$"))

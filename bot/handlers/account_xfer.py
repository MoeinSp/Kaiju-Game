"""Public account handoff via ``/transfer`` — fully button-driven.

Admin panel still has the same token tools. Redeem also works through
``/start axfer_<code>`` (see private.start).
"""

from __future__ import annotations

import html

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, DANGER, PRIMARY, btn
from bot.utils import alert_text, run_db, safe_edit_message_text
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


def _panel_text(live: dict | None) -> str:
    lines = [
        "🔄 <b>انتقال اکانت</b>",
        "",
        "با توکن می‌تونی اکانتت رو به یه نفر دیگه یا تلگرام جدید بسپری.",
        "توکن یک‌بارمصرفه؛ لینک رو فقط به همون نفر بده.",
        "تا وقتی مصرف نشده خودت هنوز با همین تلگرام بازی می‌کنی.",
    ]
    if live:
        lines.extend([
            "",
            f"🔑 توکن فعال: <code>{live['code']}</code>",
            f"⏰ تا: <b>{html.escape(live['expires_label'])}</b>",
            f"لینک:\n<code>{html.escape(live['link'])}</code>",
        ])
    else:
        lines.extend(["", "مدت اعتبار توکن جدید رو انتخاب کن:"])
    return "\n".join(lines)


def _panel_keyboard(live: dict | None) -> InlineKeyboardMarkup:
    rows = []
    if live:
        rows.append([btn("🚫 باطل کردن توکن", style=DANGER, callback_data="axfer_cmd:revoke")])
        rows.append([btn("🔑 توکن جدید (قبلی باطل می‌شه)", style=CONFIRM, callback_data="axfer_cmd:ttl")])
    else:
        row = []
        for hours, label in TOKEN_TTL_CHOICES:
            row.append(btn(label, style=CONFIRM, callback_data=f"axfer_cmd:new:{hours}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
    rows.append([btn("📥 دریافت اکانت با کد", style=PRIMARY, callback_data="axfer_cmd:claim")])
    return InlineKeyboardMarkup(rows)


def _ttl_keyboard() -> InlineKeyboardMarkup:
    rows = []
    row = []
    for hours, label in TOKEN_TTL_CHOICES:
        row.append(btn(label, style=CONFIRM, callback_data=f"axfer_cmd:new:{hours}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([btn("◀️ بازگشت", style=PRIMARY, callback_data="axfer_cmd:home")])
    return InlineKeyboardMarkup(rows)


def _token_card(info: dict) -> str:
    return (
        f"🔑 <b>توکن انتقال ساخته شد</b>\n\n"
        f"کد: <code>{info['code']}</code>\n"
        f"لینک:\n<code>{html.escape(info['link'])}</code>\n\n"
        f"⏰ معتبر تا: <b>{html.escape(info['expires_label'])}</b> (تهران)\n\n"
        "<blockquote>این رو به طرف مقابل بده. با باز کردن لینک، اکانت می‌چسبه به تلگرامش. "
        "ساخت توکن جدید، قبلی رو باطل می‌کنه.</blockquote>"
    )


def _load_live(user_id: int) -> dict | None:
    tok = active_token_for(user_id)
    return _token_public(tok) if tok else None


async def _send_panel(message, user_id: int, *, edit: bool = False) -> None:
    live = await run_db(_load_live, user_id)
    text = _panel_text(live)
    kb = _panel_keyboard(live)
    if edit:
        await safe_edit_message_text(message, text, parse_mode="HTML", reply_markup=kb)
    else:
        await message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def transfer_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """``/transfer`` — open the button panel (optional: bare code as arg)."""
    message = update.effective_message
    if message is None or update.effective_user is None:
        return
    user, _ = await run_db(get_or_create_user, update.effective_user)
    args = [a.strip() for a in (context.args or []) if a.strip()]

    # Optional: paste a code after the command — no slash-docs, just redeem.
    if args:
        code = parse_code_arg(args[0])
        if code:
            await _start_redeem(update, context, code)
            return

    await _send_panel(message, user.id)


async def _start_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE, code: str) -> None:
    """Show confirm (and typed overwrite if needed) for a buyer redeeming a code."""
    from bot.handlers.private import AWAITING_PLAYER_KEY, _axfer_offer_text

    message = update.effective_message
    buyer_id = int(update.effective_user.id)
    try:
        info = await run_db(preview_token, code)
    except GameError as exc:
        await message.reply_text(f"❌ {exc}", parse_mode="HTML")
        return
    if int(info["from_id"]) == buyer_id:
        await message.reply_text("این توکن مال همون اکانتیه که الان روشی.")
        return
    try:
        dest = await run_db(preview_transfer, info["from_id"], buyer_id)
    except GameError as exc:
        await message.reply_text(f"❌ {exc}", parse_mode="HTML")
        return

    overwrite = bool(dest.get("overwrite_dest"))
    if overwrite:
        from bot.handlers.private import _axfer_phrase_prompt

        phrase = dest.get("confirm_phrase") or overwrite_confirm_phrase(buyer_id)
        context.user_data[AWAITING_PLAYER_KEY] = {
            "action": "axfer_phrase",
            "code": code,
            "phrase": phrase,
            "to_id": buyer_id,
        }
        await message.reply_text(
            _axfer_offer_text(info, overwrite=True, dest_info=dest)
            + "\n\n"
            + _axfer_phrase_prompt(phrase),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data="axfer_no")],
            ]),
        )
        return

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
    query = update.callback_query
    if query is None or update.effective_user is None:
        return
    parts = (query.data or "").split(":")
    if len(parts) < 2:
        await query.answer()
        return
    action = parts[1]
    user, _ = await run_db(get_or_create_user, update.effective_user)

    if action == "home":
        from bot.handlers.private import AWAITING_PLAYER_KEY

        awaiting = context.user_data.get(AWAITING_PLAYER_KEY) or {}
        if awaiting.get("action") in ("axfer_enter_code", "axfer_phrase"):
            context.user_data.pop(AWAITING_PLAYER_KEY, None)
        await query.answer()
        await _send_panel(query, user.id, edit=True)
        return

    if action == "ttl":
        await query.answer()
        await safe_edit_message_text(
            query,
            "🔑 <b>توکن جدید</b>\n\nمدت اعتبار رو انتخاب کن "
            "(توکن قبلی اگه باشه باطل می‌شه):",
            parse_mode="HTML",
            reply_markup=_ttl_keyboard(),
        )
        return

    if action == "claim":
        from bot.handlers.private import AWAITING_PLAYER_KEY

        context.user_data[AWAITING_PLAYER_KEY] = {"action": "axfer_enter_code"}
        await query.answer()
        await safe_edit_message_text(
            query,
            "📥 <b>دریافت اکانت</b>\n\n"
            "کد توکن، لینک کامل t.me، یا <code>axfer_…</code> رو همینجا بفرست.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("◀️ بازگشت", style=PRIMARY, callback_data="axfer_cmd:home")],
            ]),
        )
        return

    if action == "revoke":
        try:
            info = await run_db(revoke_active_for, user.id)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer("باطل شد")
        await safe_edit_message_text(
            query,
            f"🚫 توکن <code>{html.escape(info['code'])}</code> باطل شد.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("🔄 انتقال اکانت", style=PRIMARY, callback_data="axfer_cmd:home")],
            ]),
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
        await safe_edit_message_text(
            query,
            _token_card(info),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("🚫 باطل کردن", style=DANGER, callback_data="axfer_cmd:revoke")],
                [btn("◀️ بازگشت", style=PRIMARY, callback_data="axfer_cmd:home")],
            ]),
        )
        return

    await query.answer()


def register(application) -> None:
    application.add_handler(CommandHandler("transfer", transfer_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("axfer", transfer_cmd, filters.ChatType.PRIVATE))
    application.add_handler(
        CallbackQueryHandler(
            axfer_cmd_callback,
            pattern=r"^axfer_cmd:(home|ttl|claim|revoke|new:\d+)$",
        )
    )

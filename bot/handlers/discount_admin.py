"""Admin «کد تخفیف» in the bot: the same codes as the web panel (game/discounts.py).

One card holds the draft; every line has a button. Common values are one tap, anything else is typed.
Picking single packs / items is only in the web panel; here a code is for a whole group or for all.
"""

from __future__ import annotations

import datetime
import html

from django.utils import timezone
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.buttons import ADMIN, CONFIRM, DANGER, NAV, SHOP, back_btn, btn
from bot.utils import alert_text, run_db, safe_edit_message_text
from game import discounts as DC
from game.creature import GameError

DRAFT_KEY = "discount_draft"
_DIV = "━━━━━━━━━━━━━━━━━━━━"
SHOWN = 12   # codes in the list; the web panel has them all

# field → (question, [(label, value)])
_ASK = {
    "code": ("کد رو بنویس (3 تا 24 حرف یا عدد).", [("کد تصادفی", "")]),
    "value": ("مقدار تخفیف؟\nدرصد: عدد 1 تا 95 · مبلغ ثابت: تومان (از 1,000 به بالا)",
              [("10٪", "10"), ("20٪", "20"), ("30٪", "30"), ("50٪", "50"), ("20,000 تومان", "20000"), ("50,000 تومان", "50000")]),
    "max_off": ("بیشترین مبلغی که کم بشه چند تومان باشه؟", [("بدون سقف", "0"), ("50,000", "50000"), ("100,000", "100000"), ("200,000", "200000")]),
    "min_order": ("کمترین مبلغ سفارش چند تومان باشه؟", [("بدون حداقل", "0"), ("50,000", "50000"), ("100,000", "100000"), ("300,000", "300000")]),
    "max_uses": ("کل کد چند بار استفاده بشه؟", [("نامحدود", "0"), ("10", "10"), ("50", "50"), ("100", "100")]),
    "per_user": ("هر نفر چند بار؟", [("1 بار", "1"), ("2 بار", "2"), ("نامحدود", "0")]),
    "hours": ("چند ساعت کار کنه؟", [("6 ساعت", "6"), ("1 روز", "24"), ("3 روز", "72"), ("7 روز", "168"), ("30 روز", "720"), ("بی‌پایان", "0")]),
    "only_user": ("فقط برای کدوم بازیکن؟ آیدی عددی یا یوزرنیمش رو بنویس.", [("همه", "")]),
}


def _is_admin(update: Update) -> bool:
    from bot.handlers.owner import _is_admin as is_admin

    return is_admin(update)


def _new_draft() -> dict:
    return {"code": "", "value": "", "max_off": "0", "min_order": "0", "max_uses": "0", "per_user": "1", "hours": "0",
            "only_user": "", "targets": [], "first_buy": False, "on_sale": False}


def _panel_sync() -> tuple[str, InlineKeyboardMarkup]:
    rows = DC.report()
    lines = ["🏷 <b>کد تخفیف</b>", _DIV]
    if not rows:
        lines.append("هنوز کدی نساختی. تا وقتی کد فعالی نباشه، بازیکن دکمه‌ی کد تخفیف رو نمی‌بینه.")
    else:
        lines.append(f"خرید با کد: <code>{sum(r['used'] for r in rows):,}</code> · فروش: <code>{sum(r['sold'] for r in rows):,}</code> تومان")
    kb = [[btn("کد جدید", emoji_key="btn_discount", style=CONFIRM, callback_data="dcode:new")]]
    for r in rows[:SHOWN]:
        kb.append([btn(f"{r['row'].code} · {r['off']} · {r['status_label']}", style=SHOP if r["status"] == "on" else ADMIN,
                       callback_data=f"dcode:v:{r['row'].id}")])
    if len(rows) > SHOWN:
        lines.append(f"<i>{len(rows) - SHOWN} کد قدیمی‌تر توی پنل وب هست.</i>")
    lines.append("<i>انتخاب یه پک یا آیتم خاص و زمان شروع، توی پنل وب، صفحه‌ی «کد تخفیف».</i>")
    kb.append([back_btn("menu:admin", "بازگشت")])
    return "\n".join(lines), InlineKeyboardMarkup(kb)


def _view_sync(pk: int) -> tuple[str, InlineKeyboardMarkup]:
    rows = DC.report(pk)
    if not rows:
        raise GameError("این کد پیدا نشد.")
    r = rows[0]
    row = r["row"]
    when = "بی‌پایان"
    if row.ends_at:
        when = f"تا <code>{timezone.localtime(row.ends_at):%Y/%m/%d %H:%M}</code>"
    if row.starts_at:
        when = f"از <code>{timezone.localtime(row.starts_at):%Y/%m/%d %H:%M}</code> " + when
    lines = [f"🏷 کد <code>{html.escape(row.code)}</code> · <b>{r['status_label']}</b>", _DIV,
             f"تخفیف: <b>{r['off']}</b>", f"روی: {html.escape(r['targets_text'])}", f"زمان: {when}",
             f"استفاده: <code>{r['used']}/{row.max_uses or '∞'}</code> · هر نفر: <code>{row.per_user or '∞'}</code>"]
    if row.min_order:
        lines.append(f"حداقل سفارش: <code>{row.min_order:,}</code> تومان")
    if row.first_buy:
        lines.append("فقط برای اولین خرید")
    if row.on_sale:
        lines.append("با تخفیف همگانی هم جمع می‌شه")
    if row.only_user_id:
        lines.append(f"فقط برای: {html.escape(row.only_user.first_name or '')} <code>{row.only_user_id}</code>")
    lines += [_DIV, f"فروش: <code>{r['sold']:,}</code> تومان · تخفیف داده‌شده: <code>{r['given']:,}</code> تومان"]
    if r["waiting"]:
        lines.append(f"منتظر تأیید رسید: <code>{r['waiting']}</code>")
    kb = [[btn("خاموش کن" if row.active else "روشن کن", emoji_key="btn_cancel" if row.active else "btn_confirm",
               style=ADMIN if row.active else CONFIRM, callback_data=f"dcode:{'off' if row.active else 'on'}:{pk}")]]
    if not r["used"] and not r["waiting"]:
        kb.append([btn("حذف کد", emoji_key="btn_cancel", style=DANGER, callback_data=f"dcode:del:{pk}")])
    kb.append([back_btn("admin_menu:discount_codes", "کدها")])
    return "\n".join(lines), InlineKeyboardMarkup(kb)


def _is_amount(d: dict) -> bool:
    return d["value"].isdigit() and int(d["value"]) > DC.MAX_PERCENT


def _toman(raw: str, none: str) -> str:
    return f"{int(raw):,} تومان" if int(raw or 0) else none


def _hours_text(raw: str) -> str:
    h = int(raw or 0)
    return "بی‌پایان" if not h else f"{h // 24} روز" if h % 24 == 0 else f"{h} ساعت"


def _draft_screen(d: dict) -> tuple[str, InlineKeyboardMarkup]:
    value = "؟" if not d["value"] else _toman(d["value"], "") if _is_amount(d) else f"{d['value']}٪"
    names = dict(DC.GROUPS)
    where = "، ".join(names[t] for t in d["targets"]) or "همه‌ی محصولات (جز اسکین انحصاری)"
    lines = ["🏷 <b>کد تخفیف جدید</b>", _DIV,
             f"کد: <b>{html.escape(d['code']) or 'تصادفی'}</b>", f"تخفیف: <b>{value}</b>", f"روی: <b>{where}</b>",
             f"مدت: <b>{_hours_text(d['hours'])}</b>",
             f"کل استفاده: <b>{int(d['max_uses'] or 0) or 'نامحدود'}</b> · هر نفر: <b>{int(d['per_user'] or 0) or 'نامحدود'}</b>",
             f"حداقل سفارش: <b>{_toman(d['min_order'], 'ندارد')}</b>"]
    if not _is_amount(d):
        lines.append(f"سقف تخفیف: <b>{_toman(d['max_off'], 'ندارد')}</b>")
    lines.append(f"برای: <b>{html.escape(d['only_user']) or 'همه'}</b>")

    def field(key, label):
        return btn(label, style=ADMIN, callback_data=f"dcode:f:{key}")

    def tick(on, label, data):
        return btn(("✅ " if on else "▫️ ") + label, style=SHOP if on else NAV, callback_data=data)

    kb = [[field("code", "اسم کد"), field("value", "مقدار تخفیف")],
          [field("hours", "مدت"), field("max_off", "سقف تخفیف")],
          [field("max_uses", "تعداد کل"), field("per_user", "هر نفر")],
          [field("min_order", "حداقل سفارش"), field("only_user", "فقط یه بازیکن")]]
    ticks = [tick(k in d["targets"], label, f"dcode:t:{k}") for k, label in DC.GROUPS]
    kb += [ticks[i:i + 1] for i in range(len(ticks))]
    kb.append([tick(d["first_buy"], "فقط اولین خرید", "dcode:b:first_buy"), tick(d["on_sale"], "جمع با تخفیف همگانی", "dcode:b:on_sale")])
    kb.append([btn("بساز", emoji_key="btn_confirm", style=CONFIRM, callback_data="dcode:go")])
    kb.append([back_btn("admin_menu:discount_codes", "انصراف")])
    return "\n".join(lines), InlineKeyboardMarkup(kb)


def _create_sync(d: dict):
    hours = int(d["hours"] or 0)
    return DC.save({**d, "kind": "amount" if _is_amount(d) else "percent", "starts_at": None,
                    "ends_at": timezone.now() + datetime.timedelta(hours=hours) if hours else None})


async def codes_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    context.user_data.pop(DRAFT_KEY, None)
    text, kb = await run_db(_panel_sync)
    await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)


def _set(d: dict, field: str, raw: str) -> None:
    """Store one value; a wrong one raises GameError and changes nothing."""
    if field == "code":
        d["code"] = DC.normalize(raw)
    elif field == "only_user":
        d["only_user"] = raw.strip()
    else:
        d[field] = str(DC.whole(raw))
        if field == "hours" and int(d[field]) > 24 * 365:
            d[field] = "0"
            raise GameError("حداکثر یک سال.")


async def code_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from bot.handlers.owner import AWAITING_ADMIN_KEY

    _, step, *rest = query.data.split(":")
    arg = rest[0] if rest else ""
    if (context.user_data.get(AWAITING_ADMIN_KEY) or {}).get("action") == "discount_field":
        context.user_data.pop(AWAITING_ADMIN_KEY)
    try:
        if step in ("v", "on", "off", "del"):
            if step == "del":
                await run_db(DC.delete, int(arg))
                await query.answer("کد پاک شد.")
                await codes_panel(update, context)
                return
            if step != "v":
                await run_db(DC.set_active, int(arg), step == "on")
            text, kb = await run_db(_view_sync, int(arg))
        else:
            d = _new_draft() if step == "new" else context.user_data.get(DRAFT_KEY) or _new_draft()
            context.user_data[DRAFT_KEY] = d
            if step == "go":
                row = await run_db(_create_sync, d)
                context.user_data.pop(DRAFT_KEY, None)
                await query.answer(f"کد {row.code} ساخته شد.")
                text, kb = await run_db(_view_sync, row.id)
            elif step == "f":
                question, presets = _ASK[arg]
                context.user_data[AWAITING_ADMIN_KEY] = {"action": "discount_field", "field": arg}
                buttons = [btn(label, style=SHOP, callback_data=f"dcode:s:{arg}:{value}") for label, value in presets]
                text = f"🏷 {question}\n\n<i>یکی رو بزن یا خودت بنویس.</i>"
                kb = InlineKeyboardMarkup([buttons[i:i + 3] for i in range(0, len(buttons), 3)] + [[back_btn("dcode:show", "برگشت")]])
            else:
                if step == "s":
                    _set(d, arg, rest[1])
                elif step == "t":
                    d["targets"] = [t for t in d["targets"] if t != arg] if arg in d["targets"] else d["targets"] + [arg]
                elif step == "b":
                    d[arg] = not d[arg]
                text, kb = _draft_screen(d)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def capture_value(update: Update, context: ContextTypes.DEFAULT_TYPE, field: str, raw: str) -> None:
    """A typed value for the draft (owner.capture_admin_reply)."""
    from bot.handlers.owner import AWAITING_ADMIN_KEY

    d = context.user_data.setdefault(DRAFT_KEY, _new_draft())
    try:
        _set(d, field, raw)
    except GameError as exc:
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "discount_field", "field": field}
        await update.effective_message.reply_text(f"⚠️ {alert_text(exc, 3500)}")
        return
    text, kb = _draft_screen(d)
    await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=kb)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(code_callback, pattern=r"^dcode:"))

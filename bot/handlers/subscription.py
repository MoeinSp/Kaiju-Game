"""«اشتراک‌های ویژه» — VIP Subscriptions management and purchase.

Two tiers:
- Silver (۲۵۰,۰۰۰ تومان - ۳۰ روزه)
- Gold (۵۰۰,۰۰۰ تومان - ۳۰ روزه)

Gift flow: buyer pays, recipient gets the tier. Three ways to pick the recipient
(numeric Telegram id, @username, alliance mate), then a confirm screen with
lab name + tg:// mention before payment.
"""

from __future__ import annotations

import html

from django.utils import timezone
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user, lab_mention, lab_plain, resolve_user
from bot.buttons import CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from game import botconfig, purchase
from game.creature import GameError
from game.emoji import get_emoji
from game.subscription import SUBSCRIPTION_TIERS, get_subscription_info

# Reuses private.py's single text-capture dispatcher (AWAITING_PLAYER_KEY).
AWAITING_PLAYER_KEY = "awaiting_player_input"


def _prices_sync() -> dict:
    """{tier: (price now, list price, discount %, seconds left)} — read in the DB thread, the
    render helpers below only format it (they run in the event loop)."""
    from game.subscription import effective_price

    out = {}
    for tier in ("silver", "gold"):
        price, base, d = effective_price(tier)
        left = max(0, int((d.ends_at - timezone.now()).total_seconds())) if d else 0
        out[tier] = (price, base, d.percent if d else 0, left)
    return out


def _sub_panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    info = get_subscription_info(user)
    info["prices"] = _prices_sync()
    return user, info


def _render_subscription_text(info: dict) -> str:
    lines = [
        f"{get_emoji('sub_vip')} <b>اشتراک‌های ویژه کایجو</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    if info["is_active"]:
        tier_emoji = get_emoji(f"sub_{info['tier']}", info['badge'])
        lines += [
            f"✨ اشتراک فعال شما: {tier_emoji} <b>{info['tier_name']}</b>",
            f"⏳ زمان باقی‌مانده: <b>{info['days_left']} روز و {info['hours_left']} ساعت</b>",
            "",
            "<b>مزایای فعال شما:</b>",
        ]
        cfg = SUBSCRIPTION_TIERS.get(info["tier"])
        if cfg:
            for p in cfg["perks"]:
                lines.append(f"  • {p}")
        lines.append("")
        lines.append("<i>با خرید مجدد، ۳۰ روز به مدت اشتراک فعلی شما افزوده می‌شود.</i>")
    else:
        lines += [
            "وضعیت اشتراک: <b>عادی (بدون اشتراک فعال)</b>",
            "",
            "با تهیه اشتراک ویژه، قابلیت‌های استثنایی و سرعت رشد چند برابری به دست آورید!",
        ]

    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{get_emoji('sub_silver')} <b>اشتراک نقره‌ای (۳۰ روزه):</b>",
        f"  • {get_emoji('sub_silver')} نشان اختصاصی پرمیوم نقره‌ای در کنار نام شما",
        f"  • {get_emoji('energy')} افزایش سقف انرژی به ۶۰ (به جای ۳۰)",
        f"  • {get_emoji('energy')} <b>۱۰٪ سرعت شارژ سریع‌تر انرژی</b>",
        f"  • 📋 امکان در صف گذاشتن یک جعبه آرنا (بازگشایی خودکار)",
        f"  • ⏱ نصف شدن زمان باز شدن جعبه‌های آرنا",
        f"  • {get_emoji('hunt')} افزایش ۲۵ درصدی جوایز و درآمد شکار خودکار",
        _price_line(info, "silver"),
        "",
        f"{get_emoji('sub_gold')} <b>اشتراک طلایی (۳۰ روزه):</b>",
        f"  • {get_emoji('sub_gold')} نشان اختصاصی پرمیوم طلایی در کنار نام شما",
        f"  • {get_emoji('ticket')} <b>باز شدن «مسیر سلطنتی» پاس فصلی:</b> طلا و دی‌ان‌ای فراوان، یک جعبه در هر سطح "
        f"و جعبه‌ی امگا هر 5 سطح (جایزه‌ی سطح‌هایی که قبلاً رسیدی هم باز می‌شه)",
        f"  • {get_emoji('energy')} افزایش سقف انرژی به ۶۰ (به جای ۳۰)",
        f"  • {get_emoji('energy')} <b>۲۰٪ سرعت شارژ سریع‌تر انرژی</b>",
        f"  • 🕳 افزایش ظرفیت همزمانی غار هیولا به ۲ جفت همزمان",
        f"  • 📋 امکان در صف گذاشتن یک جعبه آرنا (بازگشایی خودکار)",
        f"  • ⏱ نصف شدن زمان باز شدن جعبه‌های آرنا",
        f"  • {get_emoji('hunt')} افزایش ۵۰ درصدی جوایز و درآمد شکار خودکار",
        _price_line(info, "gold"),
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    return "\n".join(lines)


def _price_line(info: dict, tier: str) -> str:
    """«قیمت» line of a tier — with the running discount (struck list price + time left) if any."""
    price, base, pct, left = info["prices"][tier]
    if not pct:
        return f"  {get_emoji('coin')} قیمت: <b>{base:,} تومان</b>"
    return (f"  {get_emoji('coin')} قیمت: <s>{base:,}</s> ← <b>{price:,} تومان</b> 🔥 <b>{pct}٪ تخفیف</b>\n"
            f"  ⏳ تخفیف تا {left // 3600} ساعت و {left % 3600 // 60} دقیقه‌ی دیگه")


def _buy_label(info: dict, tier: str, name: str) -> str:
    pct = info["prices"][tier][2]
    return f"خرید {name} ({pct}٪ تخفیف)" if pct else f"خرید {name}"


def _render_subscription_keyboard(info: dict, is_group: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [btn(_buy_label(info, "silver", "اشتراک نقره‌ای"), emoji_key="btn_sub_silver", style=PRIMARY, callback_data="sub_pick:silver")],
        [btn(f"🎁 هدیه نقره‌ای", emoji_key="btn_gift", style=SHOP, callback_data="sub_gift:silver")],
        [btn(_buy_label(info, "gold", "اشتراک طلایی"), emoji_key="btn_sub_gold", style=CONFIRM, callback_data="sub_pick:gold")],
        [btn(f"🎁 هدیه طلایی", emoji_key="btn_gift", style=SHOP, callback_data="sub_gift:gold")],
    ]
    if not is_group:
        rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return InlineKeyboardMarkup(rows)


async def subscription_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    # Leaving the gift-lookup prompt via «بازگشت» must drop the awaiting text state.
    awaiting = context.user_data.get(AWAITING_PLAYER_KEY) or {}
    if awaiting.get("action") == "sub_gift_lookup":
        context.user_data.pop(AWAITING_PLAYER_KEY, None)
    user, info = await run_db(_sub_panel_sync, update.effective_user)
    text = _render_subscription_text(info)
    keyboard = _render_subscription_keyboard(info, is_group=is_group)

    from game.media import get_feature_image_path
    photo = get_feature_image_path("subscription")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _create_sub_req_sync(tg_user, tier: str, gift_to_id: int | None = None):
    user, _ = get_or_create_user(tg_user)
    gift_to = None
    if gift_to_id:
        from bio_lab.models import User as U

        gift_to = U.objects.filter(id=int(gift_to_id)).first()
        if gift_to is None:
            raise GameError("گیرنده پیدا نشد.")
    return purchase.create_subscription_pending(user, tier, gift_to=gift_to)


async def send_subscription_invoice(
    target,
    tg_user,
    tier: str,
    context: ContextTypes.DEFAULT_TYPE,
    origin: str = "sub",
    gift_to_id: int | None = None,
) -> None:
    chat = getattr(getattr(target, "message", target), "chat", None)
    if chat is not None and chat.type in ("group", "supergroup"):
        # the receipt photo is only accepted in the private chat, and the card number
        # must not be posted in a public group
        msg = "خرید اشتراک فقط توی پیوی ربات انجام می‌شه. اونجا /start بزن و «اشتراک ویژه» رو باز کن."
        if hasattr(target, "answer"):
            await target.answer(msg, show_alert=True)
        else:
            await target.reply_text(msg)
        return
    # Memory-only getters — never refresh_cache() here (async handler).
    if not (botconfig.get_buy_card()[0] or botconfig.zibal_ready()):
        msg = "سیستم پرداخت موقتاً در دسترس نیست."
        if hasattr(target, "answer"):
            await target.answer(msg, show_alert=True)
        else:
            await target.reply_text(msg)
        return

    try:
        req = await run_db(_create_sub_req_sync, tg_user, tier, gift_to_id)
    except GameError as exc:
        if hasattr(target, "answer"):
            await target.answer(alert_text(exc), show_alert=True)
        else:
            await target.reply_text(alert_text(exc, 3500))
        return

    from bot.handlers.purchase import _AWAIT_RECEIPT_KEY, _open_receipt_screen

    context.user_data[_AWAIT_RECEIPT_KEY] = req.id
    if hasattr(target, "answer"):
        await target.answer()

    text, kb = await run_db(_open_receipt_screen, req.id)
    if hasattr(target, "edit_message_text"):
        await safe_edit_message_text(target, text, parse_mode="HTML", reply_markup=kb)
    else:
        await target.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def sub_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    tier = parts[1]
    origin = parts[2] if len(parts) > 2 else "sub"

    user, info = await run_db(_sub_panel_sync, update.effective_user)
    if info["is_active"]:
        sub_cfg = SUBSCRIPTION_TIERS.get(tier, {})
        new_days = info["days_left"] + 30
        result_tier = sub_cfg.get("name", tier)
        cur_cfg = SUBSCRIPTION_TIERS.get(info["tier"] or "", {})
        if cur_cfg and info["tier"] != tier and sub_cfg:
            # mirrors game.subscription.activate_subscription: a different tier is
            # converted by money value
            old_p, new_p = cur_cfg["price_toman"], sub_cfg["price_toman"]
            left = info["days_left"] + info["hours_left"] / 24
            if new_p < old_p:  # cheaper tier bought → the running one is extended by its worth
                new_days = int(left + 30 * new_p / old_p)
                result_tier = cur_cfg["name"]
            else:              # upgrade → remaining days carried over at their value
                new_days = int(left * old_p / new_p + 30)
        cancel_cb = "menu:subscription"
        if origin == "hunt":
            cancel_cb = "hunt_next"
        elif origin == "arena":
            cancel_cb = "arena_find"
        elif origin == "camp":
            cancel_cb = "menu:campaign"
        elif origin == "upg":
            cancel_cb = "menu:upgrade"
        elif origin == "me":
            cancel_cb = "menu:me"
        elif origin and origin.startswith("menu:"):
            cancel_cb = origin

        lines = [
            f"⚠️ <b>تأیید تمدید {get_emoji('sub_vip')} اشتراک ویژه</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"<blockquote>✨ اشتراک فعال شما: <b>{info['badge']} {info['tier_name']}</b>\n"
            f"⏳ زمان باقی‌مانده فعلی: <b>{info['days_left']} روز و {info['hours_left']} ساعت</b>\n\n"
            f"📦 اشتراک انتخابی: <b>{sub_cfg.get('name', tier)}</b> (۳۰ روزه)\n"
            f"{get_emoji('coin')} مبلغ: <b>{info['prices'][tier][0]:,} تومان</b></blockquote>\n\n"
            f"⚡️ <b>بعد از تأیید پرداخت: {result_tier}، حدود {new_days} روز.</b>"
            + ("\n<i>چون رده‌ی انتخابی با اشتراک فعلیت فرق داره، مدت بر اساس ارزش پولی تبدیل می‌شه.</i>"
               if cur_cfg and info["tier"] != tier else ""),
            "━━━━━━━━━━━━━━━━━━━━",
            "آیا مایل به دریافت اطلاعات کارت و واریز هستید؟",
        ]
        keyboard = InlineKeyboardMarkup([
            [
                btn("تأیید و پرداخت", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"sub_conf:{tier}:{origin}"),
                btn("انصراف", emoji_key="btn_cancel", style=NAV, callback_data=cancel_cb),
            ],
        ])
        await query.answer()
        await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
        return

    await send_subscription_invoice(query, update.effective_user, tier, context, origin=origin)


async def sub_conf_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    tier = parts[1]
    origin = parts[2] if len(parts) > 2 else "sub"
    await send_subscription_invoice(query, update.effective_user, tier, context, origin=origin)


# ── gift subscription ─────────────────────────────────────────────────────────

def _tier_label(tier: str) -> str:
    cfg = SUBSCRIPTION_TIERS.get(tier) or {}
    return cfg.get("name") or tier


def _gift_method_text(tier: str) -> str:
    return (
        f"{get_emoji('gift')} <b>هدیه {_tier_label(tier)}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "اشتراک رو برای کی می‌خوای بخری؟\n\n"
        "• <b>آیدی عددی</b> — همون عدد تلگرام (مثلاً <code>123456789</code>)\n"
        "• <b>آیدی اکانت</b> — یوزرنیم با یا بدون @\n"
        "• <b>هم‌اتحادی</b> — انتخاب از لیست اعضای اتحادت\n\n"
        "<i>بعد از انتخاب، اسم آزمایشگاه گیرنده رو می‌بینی و با منشن می‌تونی پروفایلش رو باز کنی.</i>"
    )


def _gift_method_keyboard(tier: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("آیدی عددی", emoji_key="btn_profile", style=PRIMARY, callback_data=f"sub_gift_m:{tier}:id")],
        [btn("آیدی اکانت (@username)", emoji_key="btn_profile", style=PRIMARY, callback_data=f"sub_gift_m:{tier}:user")],
        [btn("انتخاب هم‌اتحادی", emoji_key="btn_alliance", style=CONFIRM, callback_data=f"sub_gift_m:{tier}:ally")],
        [back_btn("menu:subscription", "بازگشت")],
    ])


def _gift_confirm_sync(buyer_tg, target_id: int, tier: str) -> dict:
    buyer, _ = get_or_create_user(buyer_tg)
    from bio_lab.models import User as U

    target = U.objects.filter(id=int(target_id)).first()
    if target is None:
        raise GameError("گیرنده پیدا نشد.")
    if target.id == buyer.id:
        raise GameError("نمی‌تونی اشتراک رو به خودت هدیه بدی.")
    prices = _prices_sync()
    price = prices[tier][0]
    return {
        "target_id": target.id,
        "mention": lab_mention(target),
        "lab": lab_plain(target),
        "tier": tier,
        "tier_name": _tier_label(tier),
        "badge": (SUBSCRIPTION_TIERS.get(tier) or {}).get("badge") or get_emoji("star"),
        "price": price,
    }


def _gift_lookup_sync(buyer_tg, raw: str, mode: str) -> dict:
    buyer, _ = get_or_create_user(buyer_tg)
    text = (raw or "").strip()
    if mode == "id":
        digits = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).lstrip("@")
        if not digits.isdigit():
            raise GameError("فقط آیدی عددی بفرست (مثلاً 123456789).")
        target = resolve_user(digits)
    else:
        target = resolve_user(text)
    if target is None:
        raise GameError("بازیکنی با این مشخصات پیدا نشد. باید حداقل یک‌بار ربات رو استارت زده باشه.")
    if target.id == buyer.id:
        raise GameError("نمی‌تونی اشتراک رو به خودت هدیه بدی.")
    return {
        "target_id": target.id,
        "mention": lab_mention(target),
        "lab": lab_plain(target),
    }


def _gift_ally_list_sync(buyer_tg) -> list[dict]:
    buyer, _ = get_or_create_user(buyer_tg)
    if not buyer.alliance_id:
        raise GameError("عضو هیچ اتحادی نیستی — از آیدی عددی یا یوزرنیم استفاده کن.")
    from game.alliance import member_roster

    rows = []
    for row in member_roster(buyer.alliance):
        if row["id"] == buyer.id:
            continue
        label = (row.get("lab_name") or row.get("name") or str(row["id"]))[:28]
        if row.get("is_leader"):
            label = f"👑 {label}"
        elif row.get("is_deputy"):
            label = f"⭐ {label}"
        rows.append({"id": row["id"], "label": label})
    if not rows:
        raise GameError("هم‌اتحادی دیگه‌ای نداری که بشه هدیه داد.")
    return rows


def _confirm_keyboard(tier: str, target_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("تأیید و پرداخت", emoji_key="btn_confirm", style=CONFIRM,
             callback_data=f"sub_gift_ok:{tier}:{target_id}")],
        [btn("عوض کردن گیرنده", emoji_key="btn_cancel", style=DANGER,
             callback_data=f"sub_gift:{tier}")],
        [back_btn("menu:subscription", "بازگشت به اشتراک")],
    ])


def _confirm_text(data: dict) -> str:
    return (
        f"{get_emoji('gift')} <b>تأیید هدیه {_html_tier(data)}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"گیرنده: <b>{data['mention']}</b>\n"
        f"آزمایشگاه: <b>{html.escape(data['lab'])}</b>\n"
        f"آیدی: <code>{data['target_id']}</code>\n\n"
        f"{data['badge']} <b>{html.escape(data['tier_name'])} (۳۰ روزه)</b>\n"
        f"{get_emoji('coin')} مبلغ: <b>{data['price']:,} تومان</b>\n\n"
        "<blockquote>روی اسم گیرنده بزن تا پروفایل تلگرامش باز بشه و مطمئن شو درست انتخاب کردی.</blockquote>\n"
        "اگه درسته، تأیید و پرداخت رو بزن."
    )


def _html_tier(data: dict) -> str:
    return html.escape(data.get("tier_name") or data.get("tier") or "")


async def _show_gift_confirm(query, data: dict) -> None:
    await query.answer()
    await safe_edit_message_text(
        query,
        _confirm_text(data),
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(data["tier"], data["target_id"]),
    )


async def sub_gift_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """sub_gift:silver|gold — pick how to find the recipient."""
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in ("silver", "gold"):
        await query.answer("سطح نامعتبر.", show_alert=True)
        return
    context.user_data.pop(AWAITING_PLAYER_KEY, None)
    await query.answer()
    await safe_edit_message_text(
        query,
        _gift_method_text(tier),
        parse_mode="HTML",
        reply_markup=_gift_method_keyboard(tier),
    )


async def sub_gift_method(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """sub_gift_m:tier:id|user|ally"""
    query = update.callback_query
    parts = query.data.split(":")
    tier, mode = parts[1], parts[2]
    if tier not in ("silver", "gold") or mode not in ("id", "user", "ally"):
        await query.answer("درخواست نامعتبر.", show_alert=True)
        return

    if mode == "ally":
        try:
            rows = await run_db(_gift_ally_list_sync, update.effective_user)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        kb_rows = []
        for r in rows[:40]:
            kb_rows.append([btn(
                r["label"],
                style=PRIMARY,
                callback_data=f"sub_gift_ally:{tier}:{r['id']}",
            )])
        kb_rows.append([btn("◀️ روش دیگه", style=NAV, callback_data=f"sub_gift:{tier}")])
        await query.answer()
        await safe_edit_message_text(
            query,
            f"{get_emoji('gift')} <b>هم‌اتحادی رو انتخاب کن</b>\n"
            f"هدیه: <b>{html.escape(_tier_label(tier))}</b>\n\n"
            "بعد از انتخاب، اسم آزمایشگاه و منشن تأیید می‌شه.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb_rows),
        )
        return

    prompt = (
        "آیدی عددی تلگرام گیرنده رو بفرست (فقط عدد):"
        if mode == "id"
        else "یوزرنیم گیرنده رو بفرست (با یا بدون @):"
    )
    context.user_data[AWAITING_PLAYER_KEY] = {
        "action": "sub_gift_lookup",
        "tier": tier,
        "mode": mode,
    }
    await query.answer()
    await safe_edit_message_text(
        query,
        f"{get_emoji('gift')} <b>هدیه {_html_escape(_tier_label(tier))}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{prompt}\n\n"
        "<i>بعدش اسم آزمایشگاه رو می‌بینی تا تأیید کنی.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"sub_gift:{tier}")],
        ]),
    )


def _html_escape(s: str) -> str:
    return html.escape(s)


async def sub_gift_ally_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """sub_gift_ally:tier:user_id → confirm screen."""
    query = update.callback_query
    parts = query.data.split(":")
    tier, target_id = parts[1], int(parts[2])
    try:
        data = await run_db(_gift_confirm_sync, update.effective_user, target_id, tier)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await _show_gift_confirm(query, data)


async def sub_gift_confirm_pay(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """sub_gift_ok:tier:user_id → open payment with gift_to set."""
    query = update.callback_query
    parts = query.data.split(":")
    tier, target_id = parts[1], int(parts[2])
    # Re-validate right before charging path opens.
    try:
        await run_db(_gift_confirm_sync, update.effective_user, target_id, tier)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await send_subscription_invoice(
        query, update.effective_user, tier, context, gift_to_id=target_id,
    )


async def handle_sub_gift_text(update: Update, context: ContextTypes.DEFAULT_TYPE, awaiting: dict) -> bool:
    """Called from private.capture_player_text_reply for action=sub_gift_lookup."""
    message = update.effective_message
    text = (message.text if message else "") or ""
    tier = awaiting.get("tier") or "silver"
    mode = awaiting.get("mode") or "id"
    try:
        looked = await run_db(_gift_lookup_sync, update.effective_user, text, mode)
        data = await run_db(_gift_confirm_sync, update.effective_user, looked["target_id"], tier)
    except GameError as exc:
        context.user_data[AWAITING_PLAYER_KEY] = awaiting
        await message.reply_text(
            alert_text(exc, 3500),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"sub_gift:{tier}")],
            ]),
        )
        return True

    await message.reply_text(
        _confirm_text(data),
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(tier, data["target_id"]),
    )
    return True


def register(application) -> None:
    application.add_handler(CommandHandler("subscription", subscription_panel, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("vip", subscription_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(sub_pick_callback, pattern=r"^sub_pick:(silver|gold)(:[a-z_]+)?$"))
    application.add_handler(CallbackQueryHandler(sub_conf_callback, pattern=r"^sub_conf:(silver|gold)(:[a-z_]+)?$"))
    application.add_handler(CallbackQueryHandler(sub_gift_start, pattern=r"^sub_gift:(silver|gold)$"))
    application.add_handler(CallbackQueryHandler(sub_gift_method, pattern=r"^sub_gift_m:(silver|gold):(id|user|ally)$"))
    application.add_handler(CallbackQueryHandler(sub_gift_ally_pick, pattern=r"^sub_gift_ally:(silver|gold):\d+$"))
    application.add_handler(CallbackQueryHandler(sub_gift_confirm_pay, pattern=r"^sub_gift_ok:(silver|gold):\d+$"))

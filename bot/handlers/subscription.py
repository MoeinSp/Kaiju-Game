"""«اشتراک‌های ویژه» — VIP Subscriptions management and purchase.

Two tiers:
- Silver (۲۵۰,۰۰۰ تومان - ۳۰ روزه)
- Gold (۵۰۰,۰۰۰ تومان - ۳۰ روزه)
"""

from django.utils import timezone
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.utils import alert_text
from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game import botconfig, purchase
from game.creature import GameError
from game.emoji import get_emoji
from game.subscription import SUBSCRIPTION_TIERS, get_subscription_info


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
        [btn(_buy_label(info, "gold", "اشتراک طلایی"), emoji_key="btn_sub_gold", style=CONFIRM, callback_data="sub_pick:gold")],
    ]
    if not is_group:
        rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return InlineKeyboardMarkup(rows)


async def subscription_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    user, info = await run_db(_sub_panel_sync, update.effective_user)
    text = _render_subscription_text(info)
    keyboard = _render_subscription_keyboard(info, is_group=is_group)

    from game.media import get_feature_image_path
    photo = get_feature_image_path("subscription")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _create_sub_req_sync(tg_user, tier: str):
    user, _ = get_or_create_user(tg_user)
    return purchase.create_subscription_pending(user, tier)


async def send_subscription_invoice(target, tg_user, tier: str, context: ContextTypes.DEFAULT_TYPE, origin: str = "sub") -> None:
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
    if not botconfig.get_buy_card()[0]:
        msg = "سیستم پرداخت موقتاً در دسترس نیست."
        if hasattr(target, "answer"):
            await target.answer(msg, show_alert=True)
        else:
            await target.reply_text(msg)
        return

    try:
        req = await run_db(_create_sub_req_sync, tg_user, tier)
    except GameError as exc:
        if hasattr(target, "answer"):
            await target.answer(alert_text(exc), show_alert=True)
        else:
            await target.reply_text(alert_text(exc, 3500))
        return

    context.user_data["buy_awaiting_receipt_req"] = req.id
    card_number, holder = botconfig.get_buy_card()
    if hasattr(target, "answer"):
        await target.answer()

    sub_cfg = SUBSCRIPTION_TIERS.get(tier, {})
    lines = [
        f"🧾 <b>پرداخت و فعال‌سازی {get_emoji('sub_vip')} اشتراک ویژه</b>",
        "",
        f"<blockquote>⭐ سطح انتخابی: <b>{sub_cfg.get('name', tier)}</b> (۳۰ روزه)\n"
        f"{get_emoji('coin')} مبلغ قابل پرداخت: <b>{req.price_toman:,} تومان</b></blockquote>",
        "",
        "💳 <b>مبلغ رو به این کارت واریز کن:</b>",
        f"<code>{card_number}</code>",
    ]
    if holder:
        lines.append(f"به نام: <b>{holder}</b>")
    lines += [
        "",
        "📸 بعد از واریز، <b>عکس رسید</b> رو همین‌جا بفرست تا بلافاصله بررسی و فعال بشه.",
        "<i>به‌محض تأیید رسید توسط پشتیبانی، اشتراک به مدت ۳۰ روز روی اکانتت اعمال می‌شه.</i>",
    ]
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

    kb = InlineKeyboardMarkup([[back_btn(cancel_cb, "انصراف")]])
    text = "\n".join(lines)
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
            f"{get_emoji('coin')} مبلغ: <b>{info["prices"][tier][0]:,} تومان</b></blockquote>\n\n"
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


def register(application) -> None:
    application.add_handler(CommandHandler("subscription", subscription_panel, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("vip", subscription_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(sub_pick_callback, pattern=r"^sub_pick:(silver|gold)(:[a-z_]+)?$"))
    application.add_handler(CallbackQueryHandler(sub_conf_callback, pattern=r"^sub_conf:(silver|gold)(:[a-z_]+)?$"))

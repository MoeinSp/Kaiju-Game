"""«اشتراک‌های ویژه» — VIP Subscriptions management and purchase.

Two tiers:
- Silver and Gold, 30 days each (prices: game/subscription.py)
- while silver runs, buying gold is an upgrade: the silver days left come off the price

After picking a tier (and renew confirm if needed), the shared purchase who-step
asks «برای خودم» / «برای شخص دیگه» before payment.
"""

from __future__ import annotations

from django.utils import timezone
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot import brief
from bot.buttons import CONFIRM, NAV, PRIMARY, back_btn, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from game import botconfig, purchase
from game.creature import GameError
from game.emoji import get_emoji
from game.subscription import SUBSCRIPTION_TIERS, get_subscription_info, upgrade_quote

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
    from game.battlepass import gold_skin_perk

    user, _ = get_or_create_user(tg_user)
    info = get_subscription_info(user)
    info["prices"] = _prices_sync()
    info["upgrade"] = upgrade_quote(user)
    info["pass_skin"] = gold_skin_perk()
    return user, info


def _render_subscription_text(info: dict) -> str:
    """Kept under a photo caption's 1,024 characters in every state: a longer text loses its end, the price."""
    if brief.on():
        def tier(name: str, title: str, perks: str) -> list[str]:
            price, base, pct, left = info["prices"][name]
            cost = f"<s>{base:,}</s> <b>{price:,}</b> تومان 🔥 <code>{pct}٪</code>" if pct else f"<code>{base:,}</code> تومان"
            return ["", f"{get_emoji(f'sub_{name}')} <b>{title}</b> · {cost}", perks,
                    *([f"⏳ تخفیف تا {left // 3600} ساعت و {left % 3600 // 60} دقیقه‌ی دیگه"] if pct else [])]

        state = (f"{info['tier_name']}: {info['days_left']} روز و {info['hours_left']} ساعت مونده" if info["is_active"] else "الان نداری")
        return "\n".join([
            f"{get_emoji('sub_vip')} <b>اشتراک</b> · {state}",
            *tier("silver", "نقره‌ای", "⚡ انرژی 60 · صف جعبه · شکار خودکار <code>+25٪</code>"),
            *tier("gold", "طلایی", "همه‌ی نقره‌ای + پاس سلطنتی، گردونه‌ی طلایی و شکار خودکار <code>+50٪</code>"),
            "", _own_line(info) or "<i>30 روزه</i>"])
    lines = [f"{get_emoji('sub_vip')} <b>اشتراک‌های ویژه کایجو</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if info["is_active"]:
        tier_emoji = get_emoji(f"sub_{info['tier']}", info["badge"])
        lines += [
            f"✨ اشتراک فعال: {tier_emoji} <b>{info['tier_name']}</b>",
            f"⏳ مونده: <b>{info['days_left']} روز و {info['hours_left']} ساعت</b>",
            _own_line(info),
        ]
    else:
        lines.append("وضعیت: <b>بدون اشتراک فعال</b>")

    lines += [
        "",
        f"{get_emoji('sub_silver')} <b>اشتراک نقره‌ای (30 روزه)</b>",
        "• نشان نقره‌ای کنار اسمت",
        f"• {get_emoji('energy')} سقف انرژی 60 (به جای 30) و شارژ 10% سریع‌تر",
        "• 📋 صف جعبه‌ی آرنا و نصف شدن زمان باز شدنش",
        f"• {get_emoji('hunt')} درآمد شکار خودکار 25% بیشتر",
        _price_line(info, "silver"),
        "",
        f"{get_emoji('sub_gold')} <b>اشتراک طلایی (30 روزه)</b>",
        "• نشان طلایی کنار اسمت",
        f"• {get_emoji('ticket')} <b>مسیر سلطنتی پاس:</b> طلا و دی‌ان‌ای فراوان، یه جعبه توی هر سطح و جعبه‌ی امگا هر 5 سطح",
        *([f"• {info['pass_skin']}"] if info.get("pass_skin") else []),
        "• 🎡 <b>گردونه‌ی طلایی:</b> هر روز یه چرخش اضافه با جایزه‌های بزرگ‌تر",
        f"• {get_emoji('energy')} سقف انرژی 60 و شارژ 20% سریع‌تر",
        "• 🕳 2 جفت هم‌زمان توی غار و 1 کلید بیشتر سیاه‌چال در روز",
        "• 📋 صف جعبه‌ی آرنا و نصف شدن زمان باز شدنش",
        f"• {get_emoji('hunt')} درآمد شکار خودکار 50% بیشتر",
        _price_line(info, "gold"),
    ]
    return "\n".join(lines)


def _price_line(info: dict, tier: str) -> str:
    """«قیمت» line of a tier — with the running discount (struck list price + time left) if any."""
    price, base, pct, left = info["prices"][tier]
    if not pct:
        return f"  {get_emoji('coin')} قیمت: <b>{base:,} تومان</b>"
    return (f"  {get_emoji('coin')} قیمت: <s>{base:,}</s> ← <b>{price:,} تومان</b> 🔥 <b>{pct}٪ تخفیف</b>\n"
            f"  ⏳ تخفیف تا {left // 3600} ساعت و {left % 3600 // 60} دقیقه‌ی دیگه")


def _own_line(info: dict) -> str:
    """What buying again does to the running subscription."""
    up = info.get("upgrade")
    if up:
        return f"⬆️ <b>ارتقا به طلایی: <code>{up['price']:,}</code> تومان</b> (روزهای نقره‌ایت ازش کم شده)"
    return "<i>با تمدید، 30 روز به همین اشتراک اضافه می‌شه.</i>" if info["is_active"] else ""


def _buy_label(info: dict, tier: str, name: str) -> str:
    pct = info["prices"][tier][2]
    if tier == "gold" and info.get("upgrade"):
        return "ارتقا به طلایی"
    if tier == "silver" and info.get("tier") == "gold":
        return "نقره‌ای"
    return f"{'تمدید' if info.get('tier') == tier else 'خرید'} {name}" + (f" · {pct}٪ تخفیف" if pct else "")


def _render_subscription_keyboard(info: dict, is_group: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [btn(_buy_label(info, "gold", "طلایی"), emoji_key="btn_sub_gold", style=CONFIRM, callback_data="sub_pick:gold")],
        [btn(_buy_label(info, "silver", "نقره‌ای"), emoji_key="btn_sub_silver", style=PRIMARY, callback_data="sub_pick:silver")],
    ]
    if brief.on():
        rows.append([btn("همه‌ی مزایا", emoji_key="btn_help", style=NAV, callback_data="sub_all")])
    if not is_group:
        rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return InlineKeyboardMarkup(rows)


async def sub_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«همه‌ی مزایا» on a group's short card: the whole screen, with the way back."""
    query = update.callback_query
    _user, info = await run_db(_sub_panel_sync, update.effective_user)
    await query.answer()
    with brief.full():
        text, keyboard = _render_subscription_text(info), _render_subscription_keyboard(info, is_group=True)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(
        [*keyboard.inline_keyboard, [back_btn("menu:subscription", "بازگشت")]]))


async def subscription_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    awaiting = context.user_data.get(AWAITING_PLAYER_KEY) or {}
    if awaiting.get("action") == "purchase_gift_lookup":
        context.user_data.pop(AWAITING_PLAYER_KEY, None)
    from bot.handlers.purchase import clear_gift_pending

    clear_gift_pending(context)
    user, info = await run_db(_sub_panel_sync, update.effective_user)
    text = _render_subscription_text(info)
    keyboard = _render_subscription_keyboard(info, is_group=is_group)

    from game.media import get_feature_image_path
    photo = get_feature_image_path("subscription")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _sub_who_pending(tier: str, info: dict, origin: str = "sub") -> dict:
    cfg = SUBSCRIPTION_TIERS.get(tier) or {}
    price = info["prices"][tier][0]
    return {
        "kind": "sub",
        "tier": tier,
        "origin": origin,
        "label": f"{cfg.get('badge', '⭐')} {cfg.get('name', tier)} (۳۰ روزه)",
        "price": price,
        "cancel_cb": "menu:subscription",
        "group_back": "menu:subscription",
    }


def _upgrade_card(info: dict, back: str) -> tuple[str, InlineKeyboardMarkup]:
    """Silver runs and the player wants gold: the sum, and what happens to the silver one."""
    up = info["upgrade"]
    text = "\n".join([
        f"{get_emoji('sub_gold')} <b>ارتقا به طلایی</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{get_emoji('sub_silver')} نقره‌ایت: {info['days_left']} روز و {info['hours_left']} ساعت مونده",
        "",
        f"قیمت طلایی: <code>{up['full']:,}</code> تومان",
        f"ارزش روزهای نقره‌ای: <code>{up['off']:,}</code> تومان کمتر",
        f"{get_emoji('coin')} <b>می‌پردازی: <code>{up['price']:,}</code> تومان</b>",
        "",
        f"از لحظه‌ی پرداخت <b>{up['days']} روز طلایی</b> داری و نقره‌ای با طلایی عوض می‌شه.",
    ])
    return text, InlineKeyboardMarkup([
        [btn("ادامه و پرداخت", emoji_key="btn_confirm", style=CONFIRM, callback_data="sub_up")],
        [btn("طلایی برای دوستم", emoji_key="btn_gift", style=NAV, callback_data="sub_conf:gold")],
        [back_btn(back, "بازگشت")],
    ])


async def sub_up_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«ادامه و پرداخت»: straight to the payment, an upgrade is always one's own."""
    from bot.handlers.purchase import deliver_payment_screen

    query = update.callback_query
    if not (botconfig.get_buy_card()[0] or botconfig.zibal_ready()):
        await query.answer("سیستم پرداخت موقتاً در دسترس نیست.", show_alert=True)
        return
    try:
        req = await run_db(_create_sub_self_sync, update.effective_user, "gold")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await deliver_payment_screen(query, context, req.id, group_back="menu:subscription")


def _create_sub_self_sync(tg_user, tier: str):
    user, _ = get_or_create_user(tg_user)
    return purchase.create_subscription_pending(user, tier)


async def send_subscription_invoice(
    target,
    tg_user,
    tier: str,
    context: ContextTypes.DEFAULT_TYPE,
    origin: str = "sub",
    gift_to_id: int | None = None,
) -> None:
    """Deep-link /start=sub_* entry. Callback targets get the who-step; plain messages buy for self."""
    from bot.handlers.purchase import deliver_payment_screen, show_gift_who_step

    if not (botconfig.get_buy_card()[0] or botconfig.zibal_ready()):
        msg = "سیستم پرداخت موقتاً در دسترس نیست."
        if hasattr(target, "answer"):
            await target.answer(msg, show_alert=True)
        else:
            await target.reply_text(msg)
        return

    _, info = await run_db(_sub_panel_sync, tg_user)
    if hasattr(target, "data") and hasattr(target, "answer"):
        await show_gift_who_step(target, context, _sub_who_pending(tier, info, origin))
        return
    try:
        req = await run_db(_create_sub_self_sync, tg_user, tier)
    except GameError as exc:
        await target.reply_text(alert_text(exc, 3500))
        return
    await deliver_payment_screen(
        target, context, req.id, tg_user=tg_user, group_back="menu:subscription",
    )


async def sub_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.purchase import show_gift_who_step

    query = update.callback_query
    parts = query.data.split(":")
    tier = parts[1]
    origin = parts[2] if len(parts) > 2 else "sub"

    user, info = await run_db(_sub_panel_sync, update.effective_user)
    if tier == "gold" and info["upgrade"]:
        text, keyboard = _upgrade_card(info, "menu:subscription")
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return
    if info["is_active"]:
        sub_cfg = SUBSCRIPTION_TIERS.get(tier, {})
        new_days = info["days_left"] + 30
        result_tier = sub_cfg.get("name", tier)
        cur_cfg = SUBSCRIPTION_TIERS.get(info["tier"] or "", {})
        if cur_cfg and info["tier"] != tier and sub_cfg:
            old_p, new_p = cur_cfg["price_toman"], sub_cfg["price_toman"]
            left = info["days_left"] + info["hours_left"] / 24
            if new_p < old_p:
                new_days = int(left + 30 * new_p / old_p)
                result_tier = cur_cfg["name"]
            else:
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
            f"✨ اشتراک فعال شما: <b>{info['badge']} {info['tier_name']}</b>\n"
            f"⏳ زمان باقی‌مانده فعلی: <b>{info['days_left']} روز و {info['hours_left']} ساعت</b>\n\n"
            f"📦 اشتراک انتخابی: <b>{sub_cfg.get('name', tier)}</b> (۳۰ روزه)\n"
            f"{get_emoji('coin')} مبلغ: <b>{info['prices'][tier][0]:,} تومان</b>\n\n"
            f"⚡️ <b>بعد از تأیید پرداخت: {result_tier}، حدود {new_days} روز.</b>"
            + ("\n<i>طلاییت می‌مونه؛ پول نقره‌ای به روزهای طلایی تبدیل و بهش اضافه می‌شه.</i>"
               if cur_cfg and info["tier"] != tier else ""),
            "━━━━━━━━━━━━━━━━━━━━",
            "ادامه می‌دی؟",
        ]
        keyboard = InlineKeyboardMarkup([
            [
                btn("ادامه", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"sub_conf:{tier}:{origin}"),
                btn("انصراف", emoji_key="btn_cancel", style=NAV, callback_data=cancel_cb),
            ],
        ])
        await query.answer()
        await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
        return

    await show_gift_who_step(query, context, _sub_who_pending(tier, info, origin))


async def sub_conf_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.purchase import show_gift_who_step

    query = update.callback_query
    parts = query.data.split(":")
    tier = parts[1]
    origin = parts[2] if len(parts) > 2 else "sub"
    _, info = await run_db(_sub_panel_sync, update.effective_user)
    await show_gift_who_step(query, context, _sub_who_pending(tier, info, origin))


def register(application) -> None:
    application.add_handler(CommandHandler("subscription", subscription_panel, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("vip", subscription_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(sub_all_callback, pattern=r"^sub_all$"))
    application.add_handler(CallbackQueryHandler(sub_up_callback, pattern=r"^sub_up$"))
    application.add_handler(CallbackQueryHandler(sub_pick_callback, pattern=r"^sub_pick:(silver|gold)(:[a-z_]+)?$"))
    application.add_handler(CallbackQueryHandler(sub_conf_callback, pattern=r"^sub_conf:(silver|gold)(:[a-z_]+)?$"))

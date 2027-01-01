"""«🛒 شاپ» — the rotating daily shop."""

import json

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.gates import hall_gated
from bot.handlers import store
from bot.utils import alert_text
from bio_lab.repository import get_or_create_user
from bot.buttons import BUILD, CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game import constants, shop
from game.creature import GameError
from game.emoji import get_emoji


def _panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return shop.offers_with_remaining(user), user.coins, user.diamonds


_SHOWN_OFFERS_KEY = "shop_shown_offers"


def _remember_offers(context, offers) -> None:
    """Remember exactly what prices we showed this player, so a purchase can be charged
    at the shown price and never more (see shop.buy)."""
    context.user_data[_SHOWN_OFFERS_KEY] = {
        o["key"]: {"price": o["price"], "currency": o["currency"]} for o in offers
    }


async def shop_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await store.home(update, context)


async def _bought(update, context, cat: str, head: str) -> None:
    """After a purchase: what was bought, above the shelf it came from."""
    shown = await store.page(update, context, cat)
    await safe_edit_message_text(
        update.callback_query, f"{head}\n━━━━━━━━━━━━━━━━━━━━\n" + shown["text"], parse_mode="HTML", reply_markup=shown["markup"],
    )


def _buy_sync(tg_user, key, shown_price, shown_currency, count=1):
    user, _ = get_or_create_user(tg_user)
    return shop.buy(user, key, count=count, shown_price=shown_price, shown_currency=shown_currency)


def is_quantity_offer(offer_or_key) -> bool:
    key = offer_or_key if isinstance(offer_or_key, str) else offer_or_key.get("key", "")
    return key in ("cap_small", "cap_medium", "cap_large")


def _render_qty_picker(offer: dict, coins: int, diamonds: int) -> tuple[str, InlineKeyboardMarkup]:
    key = offer["key"]
    title = offer["title"]
    emoji = offer["emoji"]
    cur = "الماس" if offer["currency"] == "diamonds" else "طلا"
    price = offer["price"]
    user_bal = diamonds if offer["currency"] == "diamonds" else coins
    max_afford = user_bal // max(1, price)
    rem = offer.get("remaining")
    if rem is not None:
        max_qty = min(max_afford, rem)
    else:
        max_qty = max_afford

    lines = [
        f"{emoji} <b>خرید {title}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 قیمت هر عدد: <code>{price:,} {cur}</code>",
        f"👛 موجودی شما: <code>{user_bal:,} {cur}</code>",
        f"📊 حداکثر قابل خرید: <code>{max_qty:,} عدد</code>" + (f" <i>(سقف: <code>{rem}</code>)</i>" if rem is not None else ""),
        "━━━━━━━━━━━━━━━━━━━━",
        "چند عدد می‌خوای بخری؟",
    ]

    presets = [1, 5, 10, 25, 50, 100]
    valid_presets = [p for p in presets if p <= max_qty]
    if not valid_presets:
        valid_presets = [1]

    rows = []
    btn_row = []
    for p in valid_presets:
        btn_row.append(btn(f"{p} عدد", style=SHOP, callback_data=f"shop_do_buy:{key}:{p}"))
        if len(btn_row) == 3:
            rows.append(btn_row)
            btn_row = []
    if btn_row:
        rows.append(btn_row)

    action_row = []
    if max_qty > 1 and max_qty not in valid_presets:
        action_row.append(btn(f"همه · {max_qty:,}", emoji_key="btn_buy", style=BUILD, callback_data=f"shop_do_buy:{key}:{max_qty}"))
    action_row.append(btn("تعداد دلخواه", emoji_key="btn_custom_amt", style=NAV, callback_data=f"shop_custom_qty:{key}"))
    rows.append(action_row)
    rows.append([back_btn("store:food", "بازگشت")])

    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def _render_shop_confirm(query, title: str, emoji: str, price: int, currency: str, count: int, key: str, diamonds: int) -> None:
    cur_label = "الماس" if currency == "diamonds" else "طلا"
    lines = [
        f"{get_emoji('diamond')} <b>تأیید خرید</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"آیتم: {emoji} <b>{title}</b>\n"
        f"تعداد: <code>{count:,} عدد</code>\n"
        f"مبلغ پرداختی: <code>{price:,} {cur_label}</code>\n"
        f"موجودی الماس شما: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "آیا برای انجام این خرید اطمینان داری؟",
    ]
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"shop_confirm_buy:{key}:{count}"),
            back_btn("store:food", "انصراف"),
        ],
    ])
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


async def shop_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    key = query.data.split(":")[1]
    offers, coins, diamonds = await run_db(_panel_sync, update.effective_user)
    _remember_offers(context, offers)
    target_offer = next((o for o in offers if o["key"] == key), None)
    if target_offer is None:
        await query.answer("این آفر در دسترس نیست.", show_alert=True)
        return

    if is_quantity_offer(key):
        await query.answer()
        text, keyboard = _render_qty_picker(target_offer, coins, diamonds)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    shown = context.user_data.get(_SHOWN_OFFERS_KEY, {}).get(key, {})
    currency = shown.get("currency") or target_offer["currency"]
    price = shown.get("price") or target_offer["price"]

    # Diamond purchases MUST ask for confirmation before deducting diamonds
    if currency == "diamonds":
        await query.answer()
        await _render_shop_confirm(query, target_offer["title"], target_offer["emoji"], price, currency, 1, key, diamonds)
        return

    try:
        offer = await run_db(
            _buy_sync, update.effective_user, key, price, currency, count=1
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"✅ خریدی: {shop.offer_reward_text(offer)}")
    await _bought(update, context, "food", f"✅ <b>خرید موفق:</b> {offer['emoji']} {offer['title']}")


async def shop_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, key, raw_count = query.data.split(":")
    count = int(raw_count)
    offers, coins, diamonds = await run_db(_panel_sync, update.effective_user)
    _remember_offers(context, offers)
    target_offer = next((o for o in offers if o["key"] == key), None)
    if target_offer is None:
        await query.answer("این آفر در دسترس نیست.", show_alert=True)
        return

    shown = context.user_data.get(_SHOWN_OFFERS_KEY, {}).get(key, {})
    currency = shown.get("currency") or target_offer["currency"]
    unit_price = shown.get("price") or target_offer["price"]
    tot_price = unit_price * count

    # Diamond purchases MUST ask for confirmation before deducting diamonds
    if currency == "diamonds":
        await query.answer()
        await _render_shop_confirm(query, target_offer["title"], target_offer["emoji"], tot_price, currency, count, key, diamonds)
        return

    try:
        offer = await run_db(
            _buy_sync, update.effective_user, key, unit_price, currency, count=count
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"✅ خریدی: {shop.offer_reward_text(offer)}")
    cur = "الماس" if offer["currency"] == "diamonds" else "طلا"
    await _bought(update, context, "food", f"✅ <b>خرید موفق ({count:,} عدد):</b> {offer['emoji']} {offer['title']}\n"
                  f"💳 کل مبلغ پرداختی: <code>{tot_price:,} {cur}</code>")


async def shop_confirm_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Execute confirmed diamond/coin purchase."""
    query = update.callback_query
    _, key, raw_count = query.data.split(":")
    count = int(raw_count)
    shown = context.user_data.get(_SHOWN_OFFERS_KEY, {}).get(key, {})
    try:
        offer = await run_db(
            _buy_sync, update.effective_user, key, shown.get("price"), shown.get("currency"), count=count
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"✅ خریدی: {shop.offer_reward_text(offer)}")
    tot_price = offer.get("total_price", offer["price"] * count)
    cur = "الماس" if offer["currency"] == "diamonds" else "طلا"
    await _bought(update, context, "food", f"✅ <b>خرید موفق ({count:,} عدد):</b> {offer['emoji']} {offer['title']}\n"
                  f"💳 کل مبلغ پرداختی: <code>{tot_price:,} {cur}</code>")


async def shop_custom_qty_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    key = query.data.split(":")[1]
    offers, coins, diamonds = await run_db(_panel_sync, update.effective_user)
    _remember_offers(context, offers)
    target_offer = next((o for o in offers if o["key"] == key), None)
    if target_offer is None:
        await query.answer("این آفر در دسترس نیست.", show_alert=True)
        return
    shown = context.user_data.get(_SHOWN_OFFERS_KEY, {}).get(key, {})
    context.user_data["awaiting_player_input"] = {
        "action": "shop_buy_qty",
        "key": key,
        "shown_price": shown.get("price"),
        "shown_currency": shown.get("currency"),
    }
    await query.answer()
    cur = "الماس" if target_offer["currency"] == "diamonds" else "طلا"
    await safe_edit_message_text(
        query,
        f"🔢 <b>خرید تعداد دلخواه {target_offer['emoji']} {target_offer['title']}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 قیمت هر عدد: <code>{target_offer['price']:,} {cur}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "لطفاً <b>تعداد</b> مورد نظر خود را ارسال کنید:\n"
        "<i>(مثال: <code>20</code>)</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[back_btn("store:food", "انصراف")]]),
    )


async def handle_custom_qty_buy(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str, qty: int, shown_price, shown_currency) -> None:
    message = update.effective_message
    if shown_currency == "diamonds":
        offers, coins, diamonds = await run_db(_panel_sync, update.effective_user)
        target_offer = next((o for o in offers if o["key"] == key), None)
        if target_offer is None and not shown_price:
            await message.reply_text("این آیتم دیگه توی فروشگاه امروز نیست. دوباره فروشگاه رو باز کن.")
            return
        title = target_offer["title"] if target_offer else key
        emoji = target_offer["emoji"] if target_offer else f"{get_emoji('gift')}"
        tot_price = (shown_price or target_offer["price"]) * qty
        lines = [
            f"{get_emoji('diamond')} <b>تأیید خرید</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"آیتم: {emoji} <b>{title}</b>\n"
            f"تعداد: <code>{qty:,} عدد</code>\n"
            f"مبلغ پرداختی: <code>{tot_price:,} الماس</code>\n"
            f"موجودی شما: <code>{diamonds:,} الماس</code>",
            "━━━━━━━━━━━━━━━━━━━━",
            "آیا از انجام این خرید اطمینان داری؟",
        ]
        keyboard = InlineKeyboardMarkup([
            [
                btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"shop_confirm_buy:{key}:{qty}"),
                back_btn("store:food", "انصراف"),
            ],
        ])
        await message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
        return

    try:
        offer = await run_db(
            _buy_sync, update.effective_user, key, shown_price, shown_currency, count=qty
        )
    except GameError as exc:
        await message.reply_text(f"⚠️ {exc}")
        return
    shown = await store.page(update, context, "food")
    tot_price = offer.get("total_price", offer["price"] * qty)
    cur = "الماس" if offer["currency"] == "diamonds" else "طلا"
    await message.reply_text(
        f"✅ <b>خرید موفق ({qty:,} عدد):</b> {offer['emoji']} {offer['title']}\n"
        f"💳 کل مبلغ پرداختی: <code>{tot_price:,} {cur}</code>\n\n━━━━━━━━━━━━━━━━━━━━\n" + shown["text"],
        parse_mode="HTML",
        reply_markup=shown["markup"],
    )


# ── 🛡 shield shop (diamonds) ─────────────────────────────────────────────────
def _shield_state_sync(tg_user):
    from game.arena import shield_remaining_seconds

    user, _ = get_or_create_user(tg_user)
    return user.diamonds, shield_remaining_seconds(user)


def _fmt_hours(seconds: int) -> str:
    hours, rem = divmod(max(0, seconds), 3600)
    minutes = rem // 60
    if hours and minutes:
        return f"{hours} ساعت و {minutes} دقیقه"
    if hours:
        return f"{hours} ساعت"
    return f"{minutes} دقیقه"


def _shield_render(diamonds: int, shield_secs: int) -> tuple[str, InlineKeyboardMarkup]:
    sh = get_emoji("shield")
    al = constants.ARENA_SHIELD_LABEL
    status = (
        f"⏱ مدت باقیمانده: <code>{_fmt_hours(shield_secs)}</code>"
        if shield_secs > 0
        else f"{get_emoji('sub_silver')}️ <i>الان {al} فعال نیست</i>"
    )
    lines = [
        f"{sh} <b>خرید {al}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"📌 وضعیت فعلی:\n{status}",
        f"💎 موجودی الماس: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"تا وقتی <b>{al}</b> داری کسی نمی‌تونه در آرنا بهت حمله کنه.\n"
        f"هر حملهٔ آرنای خودت <code>{constants.SHIELD_ATTACK_COST_HOURS} ساعت</code> از {al} کم می‌کنه.\n"
        f"بعد از تموم شدنش، تا <code>{constants.ARENA_GUARD_MAX_MINUTES} دقیقه</code> "
        f"اگه توی آرنا فعال باشی (۵ دقیقهٔ اخیر) حفاظ موقت داری.\n"
        f"این از <b>{constants.GROUP_SHIELD_LABEL}</b> کاملاً جداست.\n"
        "خریدها روی هم جمع می‌شوند.",
    ]
    rows = []
    for tier, cfg in constants.SHIELD_SHOP_TIERS.items():
        rows.append([btn(
            f"{al} {constants._shield_duration_word(cfg['hours'])}",
            emoji_key="btn_shield",
            style=SHOP, callback_data=f"shield_buy:{tier}",
        )])
    rows.append([back_btn("menu:shield_shop", "بازگشت")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def shield_shop_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The «خرید سپر» entry — first choose which shield to buy (arena vs group)."""
    sh = get_emoji("shield")
    text = (
        f"{sh} <b>خرید حفاظت</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{constants.ARENA_SHIELD_EMOJI} <b>{constants.ARENA_SHIELD_LABEL}:</b> جلوی غارت آرنا\n"
        f"{constants.GROUP_SHIELD_EMOJI} <b>{constants.GROUP_SHIELD_LABEL}:</b> جلوی «اتک» گروهی\n"
        "اینا دو تا حفاظ جدا هستن؛ یکی جاشون یکی دیگه رو نمی‌گیره.\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "کدام را می‌خواهید؟"
    )
    rows = InlineKeyboardMarkup([
        [
            btn(constants.ARENA_SHIELD_LABEL, emoji_key="btn_shield", style=SHOP, callback_data="shield_arena"),
            btn(constants.GROUP_SHIELD_LABEL, emoji_key="btn_shield", style=SHOP, callback_data="gshield_shop"),
        ],
        [back_btn("menu:hub_shop", "بازگشت به فروشگاه")],
    ])
    from game.media import get_feature_image_path
    photo = get_feature_image_path("shield_shop")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=rows)


async def shield_arena_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    diamonds, shield_secs = await run_db(_shield_state_sync, update.effective_user)
    text, keyboard = _shield_render(diamonds, shield_secs)
    await send_screen(update, text, parse_mode="HTML", reply_markup=keyboard)


def _shield_buy_sync(tg_user, tier):
    from game.arena import buy_shield, shield_remaining_seconds

    user, _ = get_or_create_user(tg_user)
    result = buy_shield(user, tier)
    user.refresh_from_db()  # buy_shield charged via a locked re-fetch; outer instance is stale
    return result, user.diamonds, shield_remaining_seconds(user)


async def shield_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    cfg = constants.SHIELD_SHOP_TIERS.get(tier)
    if not cfg:
        await query.answer(f"این {constants.ARENA_SHIELD_LABEL} پیدا نشد.", show_alert=True)
        return
    diamonds, _ = await run_db(_shield_state_sync, update.effective_user)
    await query.answer()
    lines = [
        f"{get_emoji('def')} <b>تأیید خرید {constants.ARENA_SHIELD_LABEL}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"نوع: <b>{cfg['label']}</b>\n"
        f"مدت زمان: <code>{cfg['hours']} ساعت</code>\n"
        f"هزینه: <code>{cfg['diamonds']} الماس</code>\n"
        f"موجودی الماس شما: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "آیا تأیید می‌کنی؟",
    ]
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"shield_do_buy:{tier}"),
            back_btn("shield_arena", "انصراف"),
        ],
    ])
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


async def shield_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    try:
        result, diamonds, shield_secs = await run_db(_shield_buy_sync, update.effective_user, tier)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"{constants.ARENA_SHIELD_EMOJI} {constants.ARENA_SHIELD_LABEL} فعال شد!")
    text, keyboard = _shield_render(diamonds, shield_secs)
    await safe_edit_message_text(
        query,
        f"✅ <b>{constants.ARENA_SHIELD_LABEL} خریداری شد!</b> الان <code>{_fmt_hours(shield_secs)}</code> محافظت آرنا داری.\n\n━━━━━━━━━━━━━━━━━━━━\n" + text,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


# ── 🛍 owner-authored item shop / packs ───────────────────────────────────────
async def item_shop_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await shop_panel(update, context)


def _item_buy_sync(tg_user, item_id):
    from game import itemshop
    user, _ = get_or_create_user(tg_user)
    return itemshop.buy(user, item_id)


def _item_contents_sync(tg_user, item) -> str:
    """What this player gets from the item, as one line."""
    from game import itemshop

    user, _ = get_or_create_user(tg_user)
    return itemshop.content_summary(itemshop.contents_for(user, item))


async def item_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    from game.itemshop import get_item
    item = await run_db(get_item, item_id)
    if item is None or not item.is_active:
        await query.answer("این آیتم در دسترس نیست.", show_alert=True)
        return

    if item.price_toman:   # real money: show what it holds, then the card-to-card flow
        from game import globalsale

        await query.answer()
        gets = await run_db(_item_contents_sync, update.effective_user, item)
        lines = [
            "🛍 <b>خرید بسته‌ی ویژه</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"📦 بسته: {item.emoji} <b>{item.title}</b>\n"
            f"🎁 محتویات: <i>{gets}</i>\n"
            f"💰 قیمت: <b>{globalsale.apply(item.price_toman):,} تومان</b>",
            "",
            "پرداخت کارت‌به‌کارته: کارت رو می‌بینی، واریز می‌کنی و عکس رسید رو همین‌جا می‌فرستی.",
        ]
        keyboard = InlineKeyboardMarkup([[
            btn("پرداخت", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"sitem_pay:{item.id}"),
            back_btn("store:packs", "انصراف"),
        ]])
        await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
        return

    # If it costs diamonds, ask for confirmation
    if item.price_diamonds > 0:
        _, _, diamonds = await run_db(_panel_sync, update.effective_user)
        await query.answer()
        gets = await run_db(_item_contents_sync, update.effective_user, item)
        from game import itemshop
        lines = [
            f"🛍 <b>تأیید خرید آیتم ویژه</b>",
            f"━━━━━━━━━━━━━━━━━━━━",
            f"📦 آیتم: {item.emoji} <b>{item.title}</b>\n"
            f"🎁 محتویات: <i>{gets}</i>\n"
            f"💰 قیمت: <b>{itemshop.price_text(item)}</b>\n"
            f"💎 موجودی الماس: <code>{diamonds:,} الماس</code>",
            "━━━━━━━━━━━━━━━━━━━━",
            "آیا از خرید این آیتم اطمینان داری؟",
        ]
        keyboard = InlineKeyboardMarkup([
            [
                btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"sitem_do_buy:{item.id}"),
                back_btn("store:packs", "انصراف"),
            ],
        ])
        await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
        return

    # If coins only, buy directly
    await item_do_buy_callback(update, context)


def _item_who_preview_sync(tg_user, item_id: int) -> dict:
    """Validate a toman shop item and return label/price for the who-step."""
    from django.utils import timezone

    from bio_lab.models import PurchaseRequest, ShopItem, ShopItemPurchase
    from game import globalsale, paid_offers

    user, _ = get_or_create_user(tg_user)
    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    item = ShopItem.objects.filter(id=item_id, is_active=True).first()
    if item is None or not item.price_toman:
        raise GameError("این بسته دیگه در دسترس نیست.")
    cadence = (getattr(item, "offer_cadence", "") or "").strip()
    if cadence:
        paid_offers.cleanup_stale_awaiting(user)
        paid_offers.assert_buyable(user, item)
    elif item.is_offer and item.offer_ends_at and item.offer_ends_at <= timezone.now():
        raise GameError("زمان این پیشنهاد ویژه تموم شده.")
    if item.max_per_user:
        bought = ShopItemPurchase.objects.filter(user=user, item=item).values_list("count", flat=True).first() or 0
        waiting = PurchaseRequest.objects.filter(user=user, shop_item=item, status="pending").count()
        if bought + waiting >= item.max_per_user:
            raise GameError(
                f"این بسته رو هر نفر حداکثر {item.max_per_user} بار می‌تونه بخره و تو سقفت رو زدی"
                + (" (یکی هم در انتظار تأییده)." if waiting else ".")
            )
    sale = globalsale.active_sync()
    return {
        "title": f"{item.emoji} {item.title}".strip(),
        "price": globalsale.apply(item.price_toman, sale),
    }


async def item_pay_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A real-money pack: who-step (self / gift), then payment buttons."""
    from bot.handlers.purchase import show_gift_who_step

    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        preview = await run_db(_item_who_preview_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await show_gift_who_step(query, context, {
        "kind": "item",
        "item_id": item_id,
        "label": preview["title"],
        "price": preview["price"],
        "cancel_cb": "store:packs",
        "group_back": "store:packs",
    })


async def item_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        result = await run_db(_item_buy_sync, update.effective_user, item_id)
    except GameError as exc:
        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ خریداری شد!")
    got = "، ".join(result["notes"])
    await _bought(update, context, "packs", f"✅ <b>خرید موفق: {result['emoji']} {result['title']}</b>\n🎁 دریافتی: <i>{got}</i>\n")


def _gem_sync(tg_user, kind: str):
    from game import gemkaiju
    user, _ = get_or_create_user(tg_user)
    return (gemkaiju.ancient_offer if kind == "ancient" else gemkaiju.gem_offer)(user), user.diamonds


def _gem_buy_sync(tg_user, kind: str = "gem", ref: str | None = None):
    from game import gemkaiju
    user, _ = get_or_create_user(tg_user)
    return (gemkaiju.buy_ancient_kaiju if kind == "ancient" else gemkaiju.buy_gem_kaiju)(user, ref)


async def gem_kaiju_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    kind = "ancient" if query.data.startswith("gemk_ancient") else "gem"
    offer, diamonds = await run_db(_gem_sync, update.effective_user, kind)
    title = (offer or {}).get("title") or ("کایجوی باستانی" if kind == "ancient" else "کایجوی الماسی")
    if not offer or offer.get("claimed"):
        await query.answer(f"آفر {title} امروز فعال نیست یا دریافت شده.", show_alert=True)
        return
    if offer["maxed"]:
        from game.gemkaiju import maxed_text

        await query.answer(maxed_text(offer), show_alert=True)
        return
    await query.answer()
    label = constants.RARITY_LABELS[offer["rarity"]]
    el = constants.ELEMENT_LABELS.get(offer["element"], offer["element"])
    confirm_cb = "gemk_ancient_do" if kind == "ancient" else "gemk_do_buy"
    lines = [
        f"{get_emoji('diamond')} <b>تأیید خرید {title}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🧬 هیولا: <b>{offer['name']}</b> ({label} · {el})\n"
        f"💰 قیمت: <code>{offer['price']:,} الماس</code>\n"
        f"💎 موجودی الماس: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "آیا از خرید این کایجو اطمینان داری؟",
    ]
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"{confirm_cb}:{offer['ref']}"),
            back_btn("store:kaiju", "انصراف"),
        ],
    ])
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


async def gem_kaiju_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    kind = "ancient" if "ancient" in query.data else "gem"
    ref = query.data.partition(":")[2] or None   # (a confirm screen from before this has none)
    try:
        result = await run_db(_gem_buy_sync, update.effective_user, kind, ref)
    except GameError as exc:
        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    title = (result.get("offer") or {}).get("title") or (
        "کایجوی باستانی" if kind == "ancient" else "کایجوی الماسی"
    )
    await query.answer(f"✅ {title} خریداری شد!")
    c = result["creature"]
    await _bought(
        update, context, "kaiju",
        f"✅ <b>{title} خریده شد!</b>\n"
        f"🧬 <b>{c.name}</b> ({constants.RARITY_LABELS[c.rarity]}) به کلکسیونت اضافه شد.\n"
        f"💎 هزینه: <code>{result['price']:,}</code> الماس\n\n"
        f"از «🗂 کلکسیون» می‌تونی فعالش کنی یا برای فیوژن استفاده کنی.\n",
    )


# ── 🛡 group-shield shop (cheaper, protects from group «اتک») ─────────────────
def _gshield_state_sync(tg_user):
    from game.arena import group_shield_remaining_seconds

    user, _ = get_or_create_user(tg_user)
    return user.diamonds, group_shield_remaining_seconds(user)


def _gshield_render(diamonds: int, shield_secs: int) -> tuple[str, InlineKeyboardMarkup]:
    gl = constants.GROUP_SHIELD_LABEL
    status = (
        f"⏱ زمان باقیمانده: <code>{_fmt_hours(shield_secs)}</code>"
        if shield_secs > 0
        else f"{get_emoji('sub_silver')}️ <i>الان {gl} فعال نیست</i>"
    )
    lines = [
        f"{get_emoji('def')} <b>خرید {gl}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{status}",
        f"💎 موجودی الماس: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"تا وقتی <b>{gl}</b> داری، کسی نمی‌تونه توی گروه با «اتک» بهت حمله کنه.\n"
        f"هر «اتک» خودت <code>{constants.GROUP_SHIELD_ATTACK_COST_HOURS} ساعت</code> از {gl} کم می‌کنه "
        f"(حفاظ رایگان ۱۲ ساعته با یک حمله تمام می‌شه).\n"
        f"این از <b>{constants.ARENA_SHIELD_LABEL}</b> کاملاً جداست و ارزون‌تره.",
    ]
    rows = []
    for tier, cfg in constants.GROUP_SHIELD_SHOP_TIERS.items():
        rows.append([btn(f"{gl} {constants._shield_duration_word(cfg['hours'])}",
                         emoji_key="btn_shield", style=SHOP, callback_data=f"gshield_buy:{tier}")])
    rows.append([back_btn("menu:shield_shop", "بازگشت")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def group_shield_shop_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    diamonds, shield_secs = await run_db(_gshield_state_sync, update.effective_user)
    text, keyboard = _gshield_render(diamonds, shield_secs)
    await send_screen(update, text, parse_mode="HTML", reply_markup=keyboard)


def _gshield_buy_sync(tg_user, tier):
    from game.arena import buy_group_shield, group_shield_remaining_seconds

    user, _ = get_or_create_user(tg_user)
    result = buy_group_shield(user, tier)
    user.refresh_from_db()
    return result, user.diamonds, group_shield_remaining_seconds(user)


async def group_shield_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    cfg = constants.GROUP_SHIELD_SHOP_TIERS.get(tier)
    if not cfg:
        await query.answer(f"این {constants.GROUP_SHIELD_LABEL} پیدا نشد.", show_alert=True)
        return
    diamonds, _ = await run_db(_gshield_state_sync, update.effective_user)
    await query.answer()
    lines = [
        f"{get_emoji('def')} <b>تأیید خرید {constants.GROUP_SHIELD_LABEL}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"نوع: <b>{cfg['label']}</b>\n"
        f"⏱ مدت زمان: <code>{cfg['hours']} ساعت</code>\n"
        f"💰 هزینه: <code>{cfg['diamonds']:,} الماس</code>\n"
        f"💎 موجودی الماس: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "آیا از خرید این حفاظ اطمینان داری؟",
    ]
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"gshield_do_buy:{tier}"),
            back_btn("gshield_shop", "انصراف"),
        ],
    ])
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


async def group_shield_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    try:
        result, diamonds, shield_secs = await run_db(_gshield_buy_sync, update.effective_user, tier)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"{constants.GROUP_SHIELD_EMOJI} {constants.GROUP_SHIELD_LABEL} فعال شد!")
    text, keyboard = _gshield_render(diamonds, shield_secs)
    await safe_edit_message_text(
        query,
        f"✅ <b>{constants.GROUP_SHIELD_LABEL} خریداری شد!</b>\n"
        f"⏱ زمان محافظت گروهی: <code>{_fmt_hours(shield_secs)}</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n" + text,
        parse_mode="HTML", reply_markup=keyboard,
    )


# ── 💰 gold exchange (diamonds → gold), always available ──────────────────────
def gold_shop_button():
    """A button that jumps straight to the gold exchange — hung under any
    'not enough gold' message so the player has an immediate way out."""
    return btn("خرید طلا با الماس", emoji_key="btn_gold_shop", style=BUILD, callback_data="gold_shop")


async def show_gold_error(query, exc) -> bool:
    """If `exc` is an InsufficientGoldError, re-render the message with it + a
    «خرید طلا با الماس» button and return True; else return False. Mirrors the
    energy handler's show_energy_error so any diamond/gold spend can offer a way out."""
    from game.creature import InsufficientGoldError

    if isinstance(exc, InsufficientGoldError):
        await query.answer()
        await safe_edit_message_text(
            query, f"{get_emoji('coin')} {exc}", parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[gold_shop_button()]]),
        )
        return True
    return False


def _gold_shop_render(coins: int, diamonds: int) -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        f"{get_emoji('coin')} <b>خرید طلا با الماس</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 موجودی طلا: <code>{coins:,}</code>",
        f"💎 موجودی الماس: <code>{diamonds:,}</code>",
        "",
        "بسته‌های بزرگ‌تر تخفیف بیشتری دارند و به‌صرفه‌تر هستند.",
    ]
    rows = []
    for i, pack in enumerate(shop.GOLD_PACKS):
        rows.append([btn(
            f"بسته {pack['gold']:,} طلا",
            emoji_key="btn_gold_shop",
            style=SHOP, callback_data=f"gold_buy:{i}",
        )])
    rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _gold_shop_state_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return user.coins, user.diamonds


async def gold_shop_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    coins, diamonds = await run_db(_gold_shop_state_sync, update.effective_user)
    text, keyboard = _gold_shop_render(coins, diamonds)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("gold_shop")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _gold_buy_sync(tg_user, idx):
    user, _ = get_or_create_user(tg_user)
    pack = shop.buy_gold_pack(user, idx)
    return pack, user.coins, user.diamonds


async def gold_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    idx = int(query.data.split(":")[1])
    if idx < 0 or idx >= len(shop.GOLD_PACKS):
        await query.answer("این بسته پیدا نشد.", show_alert=True)
        return
    pack = shop.GOLD_PACKS[idx]
    coins, diamonds = await run_db(_gold_shop_state_sync, update.effective_user)
    await query.answer()
    lines = [
        f"{get_emoji('coin')} <b>تأیید خرید طلا با الماس</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🎁 دریافتی: <code>+{pack['gold']:,} طلا</code>\n"
        f"💎 پرداختی: <code>{pack['diamonds']:,} الماس</code>\n"
        f"💎 موجودی الماس: <code>{diamonds:,} الماس</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "آیا از تبدیل الماس به طلا اطمینان داری؟",
    ]
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"gold_do_buy:{idx}"),
            back_btn("gold_shop", "انصراف"),
        ],
    ])
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


async def gold_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    idx = int(query.data.split(":")[1])
    try:
        pack, coins, diamonds = await run_db(_gold_buy_sync, update.effective_user, idx)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"✅ {pack['gold']:,} طلا گرفتی!")
    text, keyboard = _gold_shop_render(coins, diamonds)
    await safe_edit_message_text(
        query,
        f"✅ <b>خرید طلا با موفقیت انجام شد!</b>\n"
        f"💰 دریافتی: <code>+{pack['gold']:,} طلا</code>\n"
        f"💎 پرداختی: <code>{pack['diamonds']:,} الماس</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n" + text,
        parse_mode="HTML", reply_markup=keyboard,
    )


def register(application) -> None:
    application.add_handler(CommandHandler("shop", shop_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(gold_shop_panel, pattern=r"^gold_shop$"))
    application.add_handler(CallbackQueryHandler(gold_buy_callback, pattern=r"^gold_buy:\d+$"))
    application.add_handler(CallbackQueryHandler(gold_do_buy_callback, pattern=r"^gold_do_buy:\d+$"))
    application.add_handler(CallbackQueryHandler(shop_buy_callback, pattern=r"^shop_buy:"))
    application.add_handler(CallbackQueryHandler(shop_do_buy_callback, pattern=r"^shop_do_buy:"))
    application.add_handler(CallbackQueryHandler(shop_confirm_buy_callback, pattern=r"^shop_confirm_buy:"))
    application.add_handler(CallbackQueryHandler(shop_custom_qty_callback, pattern=r"^shop_custom_qty:"))
    application.add_handler(CommandHandler("shield", shield_shop_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(shield_arena_panel, pattern=r"^shield_arena$"))
    application.add_handler(CallbackQueryHandler(shield_buy_callback, pattern=r"^shield_buy:"))
    application.add_handler(CallbackQueryHandler(shield_do_buy_callback, pattern=r"^shield_do_buy:"))
    application.add_handler(CallbackQueryHandler(group_shield_shop_panel, pattern=r"^gshield_shop$"))
    application.add_handler(CallbackQueryHandler(group_shield_buy_callback, pattern=r"^gshield_buy:"))
    application.add_handler(CallbackQueryHandler(group_shield_do_buy_callback, pattern=r"^gshield_do_buy:"))
    application.add_handler(CommandHandler("items", hall_gated("item_shop", item_shop_panel), filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(store.callback, pattern=r"^store:"))
    application.add_handler(CallbackQueryHandler(item_buy_callback, pattern=r"^sitem_buy:\d+$"))
    application.add_handler(CallbackQueryHandler(item_do_buy_callback, pattern=r"^sitem_do_buy:\d+$"))
    application.add_handler(CallbackQueryHandler(item_pay_callback, pattern=r"^sitem_pay:\d+$"))
    application.add_handler(CallbackQueryHandler(gem_kaiju_buy_callback, pattern=r"^gemk_(ancient_)?buy$"))
    application.add_handler(CallbackQueryHandler(gem_kaiju_do_buy_callback, pattern=r"^gemk_(do_buy|ancient_do)(:[0-9a-f]+)?$"))

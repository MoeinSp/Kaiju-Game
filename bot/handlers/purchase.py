"""«🛒 خرید درون‌بازی» — the in-bot purchase flow.

Player side: pick amounts with steppers → see the Toman price and the owner's card →
upload a receipt photo. Owner side: gets the receipt with تایید / رد / بلاک / آنبلاک /
مدیریت کاربر buttons. Approval credits the resources (game.purchase).
"""

import html

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes, MessageHandler, filters

from bot.utils import alert_text
from bio_lab.repository import display_name, get_or_create_user
from bot.buttons import ADMIN, BACK, CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import run_db, safe_edit_message_text
from config import OWNER_TELEGRAM_ID
from game import botconfig, purchase
from game.creature import GameError
from game.emoji import get_emoji

_AMOUNTS_KEY = "buy_amounts"
_AWAIT_RECEIPT_KEY = "buy_awaiting_receipt_req"


def _is_reviewer(update: Update) -> bool:
    """Who may act on a receipt: the owner, or any granted admin."""
    u = update.effective_user
    if u is None:
        return False
    if u.id == OWNER_TELEGRAM_ID:
        return True
    from game import admins

    return admins.is_admin(u.id)


# ── player: amount selection ──────────────────────────────────────────────────
def _amounts(context) -> dict:
    return context.user_data.setdefault(_AMOUNTS_KEY, {"coins": 0, "dna": 0, "diamonds": 0})


def _sellable(prices: dict) -> list[str]:
    return [res for res in ("coins", "dna", "diamonds") if prices[res] > 0]


_RULE = "━━━━━━━━━━━━━━━━━━━━"
_RES_TITLE = {"coins": f"{get_emoji('coin')} طلا", "dna": f"{get_emoji('dna')} دی‌ان‌ای", "diamonds": f"{get_emoji('diamond')} الماس"}
_RES_UNIT_WORD = {"coins": "طلا", "dna": "عدد", "diamonds": "عدد"}


def _amount_screen(context, is_sub: bool = True, is_group: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    from game import globalsale

    prices = botconfig.get_buy_prices()
    amounts = _amounts(context)
    sellable = _sellable(prices)
    lines = [
        "💎 <b>خرید طلا و الماس</b>",
        _RULE,
    ]
    banner = globalsale.banner_text()
    if banner:
        lines += [banner, _RULE]
    lines += [
        "مقدار مورد نظرت رو با دکمه‌های ➖ و➕ تنظیم کن:",
        "",
    ]
    rows = []
    for res in sellable:
        amt = amounts.get(res, 0)
        step = purchase.STEP[res]
        step_price = round(prices[res] * step)
        lines.append(f"{_RES_TITLE[res]}: <b>{amt:,}</b>")
        # ┘ (RTL branch) and = read correctly right-to-left, unlike └ and ⟵
        lines.append(f"┘ نرخ: هر {step:,} {_RES_UNIT_WORD[res]} = {step_price:,} تومان")
        lines.append("")
        rows.append([
            btn(f"➖ {step:,}", style=NAV, callback_data=f"buy_adj:{res}:-"),
            btn(f"{purchase.RES_LABEL[res]}", style=NAV, callback_data="buy_noop"),
            btn(f"➕ {step:,}", style=CONFIRM, callback_data=f"buy_adj:{res}:+"),
        ])
        rows.append([btn(f"عدد دلخواه ({purchase.RES_LABEL[res]})", emoji_key="btn_custom_amt", style=NAV, callback_data=f"buy_custom:{res}")])
    list_total = purchase.price_for(
        amounts["coins"], amounts["dna"], amounts["diamonds"], apply_sale=False,
    )
    total = purchase.price_for(amounts["coins"], amounts["dna"], amounts["diamonds"])
    minimum = botconfig.get_buy_min()
    if list_total > total > 0:
        lines += [_RULE, f"💳 <b>مبلغ قابل پرداخت: <s>{list_total:,}</s> ← {total:,} تومان</b>"]
    else:
        lines += [_RULE, f"💳 <b>مبلغ قابل پرداخت: {total:,} تومان</b>"]
    if minimum > 0:
        lines.append(f"<i>حداقل خرید: {minimum:,} تومان</i>")
    if total > 0 and total >= minimum:
        rows.append([btn("ثبت سفارش و پرداخت", emoji_key="btn_confirm", style=PRIMARY, callback_data="buy_submit")])
    elif total > 0 and minimum > 0:
        lines.append(f"⚠️ <b>برای ثبت خرید حداقل {minimum:,} تومان لازمه</b> — کمی بیشتر انتخاب کن.")
    if total > 0:
        rows.append([btn("صفر کردن", emoji_key="btn_reset", style=DANGER, callback_data="buy_reset")])
    if is_sub:
        rows.append([back_btn("menu:buy_open", "بازگشت")])
    elif not is_group:
        rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _fmt_ends(sec: int) -> str:
    h, rem = divmod(max(0, int(sec)), 3600)
    m = rem // 60
    if h >= 24:
        return f"{h // 24} روز و {h % 24}س"
    return f"{h}س و {m}د" if h else f"{m} دقیقه"


def _store_screen(
    packs: list[dict],
    custom_ok: bool,
    deals: dict | None = None,
    *,
    is_group: bool = False,
) -> tuple[str, InlineKeyboardMarkup]:
    """Buy-store home: daily/weekly deals, owner packs, optional custom amount."""
    from game import globalsale
    from game.paid_offers import CADENCE_DAILY, CADENCE_EMOJI, CADENCE_LABEL, CADENCE_WEEKLY

    lines = ["💎 <b>خرید طلا و الماس</b>", _RULE]
    banner = globalsale.banner_text()
    if banner:
        lines += [banner, _RULE]
    rows = []
    deals = deals or {}
    for cadence in (CADENCE_WEEKLY, CADENCE_DAILY):
        bucket = deals.get(cadence) or []
        if not bucket:
            continue
        lines.append(f"{CADENCE_EMOJI[cadence]} <b>{CADENCE_LABEL[cadence]}</b>")
        lines.append(f"<i>تموم می‌شه تا {_fmt_ends(bucket[0]['ends_in'])}</i>")
        lines.append("")
        for d in bucket:
            badge = f"  🔥 {d['discount']}٪" if d["discount"] else ""
            if d.get("purchased"):
                status = " — ✅ خریداری شده"
            elif d.get("waiting"):
                status = " — ⏳ در انتظار تأیید"
            elif d.get("sold_out"):
                status = " — ❌ سقف پر"
            else:
                status = ""
            lines.append(f"{d['emoji']} <b>{html.escape(d['title'])}</b>{badge}{status}")
            lines.append(f"┘ {html.escape(d['gets'])}")
            if d["discount"]:
                lines.append(f"┘ <s>{d['original']:,}</s> ← <b>{d['price']:,} تومان</b>")
            else:
                lines.append(f"┘ <b>{d['price']:,} تومان</b>")
            lines.append("")
            if d.get("purchased"):
                rows.append([btn(
                    f"✅ خریداری شده · {d['emoji']} {d['title']}"[:64],
                    emoji_key="btn_shop", style=NAV, callback_data=f"buy_deal_done:{d['id']}",
                )])
            elif not d.get("sold_out"):
                label = f"{CADENCE_EMOJI[cadence]} {d['emoji']} {d['title']}"
                if d["discount"]:
                    label = f"🔥{d['discount']}% · {d['emoji']} {d['title']}"
                rows.append([btn(label[:64], emoji_key="btn_shop", style=SHOP, callback_data=f"buy_deal:{d['id']}")])
        lines.append(_RULE)
    if packs:
        lines.append("🎁 <b>پک‌های ویژه</b>")
        lines.append("")
        for p in packs:
            badge = f"  🔥 {p['discount']}٪ تخفیف" if p["discount"] > 0 else ""
            lines.append(f"{p['emoji']} <b>{p['title']}</b>{badge}")
            lines.append(f"┘ {p['contents']}")
            if p["discount"] > 0:
                lines.append(f"┘ <s>{p['original']:,}</s> ← <b>{p['price']:,} تومان</b>")
            else:
                lines.append(f"┘ <b>{p['price']:,} تومان</b>")
            lines.append("")
            label = f"{p['emoji']} {p['title']}"
            if p["discount"] > 0:
                label = f"🔥 {p['discount']}% · {p['emoji']} {p['title']}"
            rows.append([btn(label, emoji_key="btn_shop", style=SHOP, callback_data=f"buy_pack:{p['id']}")])
    if not packs and not any(deals.get(c) for c in (CADENCE_DAILY, CADENCE_WEEKLY)):
        lines.append("مقدار مورد نظرت رو بساز و پرداخت کن:")
    if custom_ok:
        rows.append([btn("مقدار دلخواه", emoji_key="btn_custom_amt", style=NAV, callback_data="buy_custom_home")])
    if not is_group:
        rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _store_state_for(tg_user):
    from game import globalsale, paid_offers

    user, _ = get_or_create_user(tg_user)
    globalsale.active_sync()  # warm async-safe cache for the store banner
    return (
        purchase.list_active_packs(),
        botconfig.inbot_purchase_ready(),
        paid_offers.list_for_user(user),
    )


def _purchase_is_group(update: Update) -> bool:
    chat = update.effective_chat
    return bool(chat is not None and chat.type in ("group", "supergroup"))


async def buy_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = _purchase_is_group(update)
    buy_link = botconfig.get_buy_link()
    card_ok = bool(botconfig.get_buy_card()[0])
    pay_ok = card_ok or botconfig.zibal_ready()
    # packs/custom are cache-only; daily/weekly deals need a sync check — allow through
    # whenever payment is configured so we can see them even before any PurchasePack exists
    if not botconfig.store_ready() and not pay_ok:
        if buy_link is not None:
            burl, btitle = buy_link
            await query.answer()
            rows = [[btn(btitle or "ورود به درگاه خرید", emoji_key="btn_buy", style=PRIMARY, url=burl)]]
            if not is_group:
                rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
            await safe_edit_message_text(
                query,
                f"💎 <b>خرید طلا و الماس</b>\n\nجهت خرید بسته‌ها و الماس به درگاه رسمی زیر مراجعه کنید:\n\n{burl}",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(rows),
            )
            return
        await query.answer("💎 بخش خرید طلا و الماس در حال راه‌اندازی است.", show_alert=True)
        return
    context.user_data[_AMOUNTS_KEY] = {"coins": 0, "dna": 0, "diamonds": 0}
    context.user_data.pop(_AWAIT_RECEIPT_KEY, None)
    packs, custom_ok, deals = await run_db(_store_state_for, update.effective_user)
    has_deals = bool((deals or {}).get("daily") or (deals or {}).get("weekly"))
    if not botconfig.store_ready() and not has_deals:
        await query.answer("💎 بخش خرید طلا و الماس در حال راه‌اندازی است.", show_alert=True)
        return
    await query.answer()
    if packs or has_deals:
        text, kb = _store_screen(packs, custom_ok, deals, is_group=is_group)
    else:
        text, kb = _amount_screen(context, is_sub=False, is_group=is_group)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def buy_custom_home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«مقدار دلخواه» — open the classic stepper amount screen."""
    query = update.callback_query
    if not botconfig.inbot_purchase_ready():
        await query.answer("خرید مقدار دلخواه فعال نیست.", show_alert=True)
        return
    context.user_data[_AMOUNTS_KEY] = {"coins": 0, "dna": 0, "diamonds": 0}
    await query.answer()
    packs = await run_db(purchase.list_active_packs)
    text, kb = _amount_screen(
        context, is_sub=bool(packs), is_group=_purchase_is_group(update),
    )
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _deal_preview_sync(tg_user, item_id: int) -> dict:
    """Validate a deal is buyable and return title/price — no PurchaseRequest yet."""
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
        "title": item.title,
        "price": globalsale.apply(item.price_toman, sale),
    }


async def buy_deal_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Daily/weekly paid deal → who-step (self / gift), then receipt flow.

    A tap on yesterday's store message after the daily rotation must not look like a
    successful buy: show why it failed and redraw today's deals so the dead button goes."""
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        preview = await run_db(_deal_preview_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        try:
            packs, custom_ok, deals = await run_db(_store_state_for, update.effective_user)
            body, kb = _store_screen(
                packs, custom_ok, deals, is_group=_purchase_is_group(update),
            )
            await safe_edit_message_text(query, body, parse_mode="HTML", reply_markup=kb)
        except Exception:  # noqa: BLE001 — alert already shown; redraw is best-effort
            pass
        return
    await show_gift_who_step(query, context, {
        "kind": "item",
        "item_id": item_id,
        "label": preview["title"],
        "price": preview["price"],
        "cancel_cb": "menu:buy_open",
        "group_back": "menu:buy_open",
    })


def _deal_done_sync(tg_user, item_id: int):
    """(alert text, fresh store state | None). The state comes back only when the tapped
    «خریداری شده» button is out of date, so the old message can be redrawn."""
    from bio_lab.models import ShopItem
    from game import paid_offers

    state = _store_state_for(tg_user)
    deal = next((d for bucket in state[2].values() for d in bucket if d["id"] == item_id), None)
    item = ShopItem.objects.filter(id=item_id).first()
    if item is None:
        return "این افر دیگه توی فروش نیست.", state
    if deal is None:
        return paid_offers.not_live_text(item), state
    if deal["purchased"]:
        return paid_offers.bought_text(item), None
    if deal["sold_out"]:
        return "سفارشت در انتظار تأییده ⏳", state
    return "این افر دوباره فعاله ✅ از همین لیست انتخابش کن.", state


async def buy_deal_done_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Tapping a «خریداری شده» deal. The button may sit in YESTERDAY's message, so the status
    is read again: it used to answer «قبلاً خریدی» forever and players couldn't rebuy."""
    query = update.callback_query
    text, state = await run_db(_deal_done_sync, update.effective_user, int(query.data.split(":")[1]))
    await query.answer(text, show_alert=True)
    if state is None:
        return
    packs, custom_ok, deals = state
    body, kb = _store_screen(
        packs, custom_ok, deals, is_group=_purchase_is_group(update),
    )
    await safe_edit_message_text(query, body, parse_mode="HTML", reply_markup=kb)


def _pack_detail_screen(p: dict) -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        f"{p['emoji']} <b>{p['title']}</b>",
        _RULE,
        f"🎁 محتوا: {p['contents']}",
    ]
    if p["discount"] > 0:
        lines.append(f"🔥 <b>{p['discount']}٪ تخفیف</b>")
        lines.append(f"💰 قیمت: <s>{p['original']:,}</s> ← <b>{p['price']:,} تومان</b>")
    else:
        lines.append(f"💰 قیمت: <b>{p['price']:,} تومان</b>")
    lines += ["", "بعد از تأیید، کارت پرداخت رو می‌بینی و رسیدت رو می‌فرستی."]
    kb = InlineKeyboardMarkup([
        [
            btn("خرید این پک", emoji_key="btn_confirm", style=PRIMARY, callback_data=f"buy_pack_go:{p['id']}"),
            back_btn("menu:buy_open", "انصراف"),
        ],
    ])
    return "\n".join(lines), kb


async def buy_pack_detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pack_id = int(query.data.split(":")[1])
    p = await run_db(purchase.get_pack, pack_id)
    if p is None or not p["active"]:
        await query.answer("این پک دیگه در دسترس نیست.", show_alert=True)
        return
    await query.answer()
    text, kb = _pack_detail_screen(p)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _pack_preview_sync(tg_user, pack_id: int) -> dict:
    from bio_lab.models import PurchasePack
    from game import globalsale

    user, _ = get_or_create_user(tg_user)
    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    p = PurchasePack.objects.filter(id=pack_id, active=True).first()
    if p is None:
        raise GameError("این پک دیگه در دسترس نیست.")
    sale = globalsale.active_sync()
    return {
        "title": p.title,
        "price": globalsale.apply(p.price_toman, sale),
        "emoji": p.emoji or "🎁",
    }


async def buy_pack_go_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pack_id = int(query.data.split(":")[1])
    try:
        preview = await run_db(_pack_preview_sync, update.effective_user, pack_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await show_gift_who_step(query, context, {
        "kind": "pack",
        "pack_id": pack_id,
        "label": f"{preview['emoji']} {preview['title']}",
        "price": preview["price"],
        "cancel_cb": f"buy_pack:{pack_id}",
        "group_back": "menu:buy_open",
    })


async def buy_noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer()


async def buy_adjust_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, res, sign = query.data.split(":")
    amounts = _amounts(context)
    step = purchase.STEP.get(res, 0)
    delta = step if sign == "+" else -step
    amounts[res] = max(0, min(purchase.MAX_UNITS.get(res, 0), amounts.get(res, 0) + delta))
    await query.answer()
    packs = await run_db(purchase.list_active_packs)
    text, kb = _amount_screen(
        context, is_sub=bool(packs), is_group=_purchase_is_group(update),
    )
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def buy_reset_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[_AMOUNTS_KEY] = {"coins": 0, "dna": 0, "diamonds": 0}
    await update.callback_query.answer("صفر شد.")
    packs = await run_db(purchase.list_active_packs)
    text, kb = _amount_screen(
        context, is_sub=bool(packs), is_group=_purchase_is_group(update),
    )
    await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)


async def buy_custom_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«🔢 عدد دلخواه» — arm a capture so the user's next typed number sets this
    resource's amount directly."""
    query = update.callback_query
    res = query.data.split(":")[1]
    from bot.handlers.private import AWAITING_PLAYER_KEY

    context.user_data[AWAITING_PLAYER_KEY] = {"action": "buy_custom", "res": res}
    await query.answer()
    await safe_edit_message_text(
        query,
        f"🔢 چه مقدار <b>{purchase.RES_LABEL[res]}</b> می‌خوای؟ عدد رو همین‌جا بفرست.\n"
        f"<i>مثلاً <code>{purchase.STEP[res] * 3:,}</code></i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[back_btn("menu:buy_open", "انصراف")]]),
    )


async def handle_custom_amount(update: Update, context: ContextTypes.DEFAULT_TYPE, awaiting: dict) -> None:
    """The user typed a number after «عدد دلخواه». Set it (clamped) and re-show the
    amount screen as a fresh message. Called from private.capture_player_text_reply."""
    from bot.handlers.private import AWAITING_PLAYER_KEY

    res = awaiting.get("res")
    message = update.effective_message
    raw = (message.text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    raw = raw.replace(",", "").replace("٬", "")
    if not raw.isdigit():
        context.user_data[AWAITING_PLAYER_KEY] = awaiting  # keep waiting
        await message.reply_text("فقط یه عدد بفرست (مثلاً 50000).")
        return
    if res in purchase.STEP:
        _amounts(context)[res] = max(0, min(purchase.MAX_UNITS.get(res, 0), int(raw)))
    packs = await run_db(purchase.list_active_packs)
    text, kb = _amount_screen(context, is_sub=bool(packs))
    await message.reply_text(text, parse_mode="HTML", reply_markup=kb)


def _create_pending_sync(tg_user, coins, dna, diamonds, gift_to_id=None):
    from bio_lab.models import User as U

    user, _ = get_or_create_user(tg_user)
    gift_to = U.objects.filter(id=int(gift_to_id)).first() if gift_to_id else None
    return purchase.create_pending(user, coins, dna, diamonds, gift_to=gift_to)


def _custom_preview_sync(tg_user, coins, dna, diamonds) -> dict:
    """Validate custom amounts; return payable price (no draft)."""
    user, _ = get_or_create_user(tg_user)
    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    botconfig.refresh_cache()   # the web panel may have changed the price
    prices = botconfig.get_buy_prices()
    coins, dna, diamonds = max(0, int(coins)), max(0, int(dna)), max(0, int(diamonds))
    for res, amount in (("coins", coins), ("dna", dna), ("diamonds", diamonds)):
        if amount > 0 and prices[res] <= 0:
            raise GameError(f"{purchase.RES_LABEL[res]} الان برای فروش نیست — مقدارش رو صفر کن.")
    price = purchase.price_for(coins, dna, diamonds)
    if price <= 0:
        raise GameError("اول مقدار چیزی که می‌خوای بخری رو انتخاب کن.")
    minimum = botconfig.get_buy_min()
    if minimum > 0 and price < minimum:
        raise GameError(
            f"حداقل مبلغ خرید {minimum:,} تومان است. الان سبد تو {price:,} تومانه — "
            f"مقدارِ بیشتری انتخاب کن."
        )
    return {"price": price}


def _zibal_pay_btn(req_id: int, *, url: str | None = None):
    """Gateway button: live URL when we already have a track, else callback fallback."""
    label = "💳 پرداخت با درگاه بانکی آنلاین"
    if url:
        return btn(label, emoji_key="btn_buy", style=PRIMARY, url=url)
    return btn(
        label, emoji_key="btn_buy", style=PRIMARY,
        callback_data=f"buy_zibal:{req_id}",
    )


def _existing_zibal_url(req) -> str | None:
    if not req.zibal_track_id or not botconfig.zibal_ready():
        return None
    try:
        return purchase.checkout_url(req.id)
    except GameError:
        return None


def _store_credit_of(req) -> int:
    from bio_lab.models import User

    return int(
        User.objects.filter(id=req.user_id).values_list("store_credit_toman", flat=True).first() or 0
    )


def _code_rows(req) -> list[list]:
    """«کد تخفیف» on an open order (game/discounts.py) — hidden while no code is running."""
    from game import discounts

    if req.discount_code:
        return [[btn(f"برداشتن کد {req.discount_code}", emoji_key="btn_cancel", style=NAV, callback_data=f"buy_codeoff:{req.id}")]]
    if req.status in discounts.OPEN and discounts.any_live():
        return [[btn("کد تخفیف دارم", emoji_key="btn_discount", style=PRIMARY, callback_data=f"buy_code:{req.id}")]]
    return []


def _receipt_screen(req, *, zibal_url: str | None = None) -> tuple[str, InlineKeyboardMarkup]:
    """Method picker for an open order: gateway first (default), card-to-card second.

    Shared by custom amount, packs, deals, shop items, subscription, and notify outbox.
    Card-only installs skip the picker and open the card instructions directly.

    Prefer ``_open_receipt_screen`` so the gateway button is a real URL from the first paint.
    Store credit is only mentioned / offered when the balance is > 0.
    """
    zibal_on = botconfig.zibal_ready()
    card_on = bool(botconfig.get_buy_card()[0])
    credit = 0 if purchase.is_topup(req) else _store_credit_of(req)
    if card_on and not zibal_on and credit <= 0:
        return _card_screen(req)
    text = purchase.payment_choice_html(req, store_credit=credit)
    rows = []
    if credit >= int(req.price_toman or 0) > 0:
        rows.append([btn(
            "🎫 پرداخت از کیف پول",
            emoji_key="btn_confirm", style=CONFIRM,
            callback_data=f"buy_credit:{req.id}",
        )])
    if zibal_on:
        rows.append([_zibal_pay_btn(req.id, url=zibal_url or _existing_zibal_url(req))])
    if card_on:
        rows.append([btn(
            "🏦 کارت‌به‌کارت",
            emoji_key="btn_confirm", style=NAV,
            callback_data=f"buy_card:{req.id}",
        )])
    rows += _code_rows(req)
    rows.append([btn("لغو سفارش", emoji_key="btn_cancel", style=DANGER, callback_data="buy_cancel")])
    return text, InlineKeyboardMarkup(rows)


def _card_screen(req, *, zibal_url: str | None = None) -> tuple[str, InlineKeyboardMarkup]:
    """Card-to-card details after the player picks that method."""
    text = purchase.receipt_instructions_html(req)
    rows = []
    if botconfig.zibal_ready():
        rows.append([_zibal_pay_btn(req.id, url=zibal_url or _existing_zibal_url(req))])
    rows += _code_rows(req)
    rows.append([btn("لغو سفارش", emoji_key="btn_cancel", style=DANGER, callback_data="buy_cancel")])
    return text, InlineKeyboardMarkup(rows)


def _open_receipt_screen(req_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """Start Zibal (if enabled) and return the payment keyboard with a live URL button.

    Sync — call via ``run_db``. On gateway failure, falls back to the callback button.
    """
    from bio_lab.models import PurchaseRequest

    req = PurchaseRequest.objects.filter(id=req_id).first()
    if req is None:
        raise GameError("این سفارش پیدا نشد.")
    zibal_on = botconfig.zibal_ready()
    card_on = bool(botconfig.get_buy_card()[0])
    if card_on and not zibal_on:
        return _card_screen(req)
    zibal_url = None
    if zibal_on:
        try:
            zibal_url = purchase.start_zibal(req.id, user_id=req.user_id)["url"]
        except GameError:
            zibal_url = _existing_zibal_url(req)
        req.refresh_from_db()   # a code that ran out may have been taken off just now
    return _receipt_screen(req, zibal_url=zibal_url)


_GROUP_PAYMENT_NOTICE = (
    "💳 مراحل خرید پیوی شما فرستاده شد.\n"
    "لطفاً از ربات ادامه دهید."
)
_GROUP_PAYMENT_NEED_START = (
    "اول توی پیوی ربات /start بزن، بعد دوباره خرید رو از گروه بزن "
    "تا مراحل پرداخت برات فرستاده بشه."
)


def _resolve_payment_chat(target):
    if hasattr(target, "data") and hasattr(target, "message"):
        return getattr(target.message, "chat", None)
    chat = getattr(target, "chat", None)
    if chat is not None:
        return chat
    q = getattr(target, "callback_query", None)
    if q is not None:
        return getattr(getattr(q, "message", None), "chat", None)
    return getattr(target, "effective_chat", None)


def _resolve_payment_user(target, tg_user=None):
    if tg_user is not None:
        return tg_user
    user = getattr(target, "from_user", None) or getattr(target, "effective_user", None)
    if user is not None:
        return user
    q = getattr(target, "callback_query", None)
    return getattr(q, "from_user", None) if q is not None else None


def _resolve_payment_query(target):
    if hasattr(target, "data") and hasattr(target, "answer"):
        return target
    return getattr(target, "callback_query", None)


def _is_group_payment_chat(chat) -> bool:
    return chat is not None and getattr(chat, "type", None) in ("group", "supergroup")


def _arm_await_receipt(context: ContextTypes.DEFAULT_TYPE, user_id: int, req_id: int) -> None:
    context.user_data[_AWAIT_RECEIPT_KEY] = req_id
    try:
        context.application.user_data[user_id][_AWAIT_RECEIPT_KEY] = req_id
    except Exception:
        pass


async def deliver_payment_ui(
    target,
    context: ContextTypes.DEFAULT_TYPE,
    req_id: int,
    text: str,
    kb: InlineKeyboardMarkup,
    *,
    tg_user=None,
    group_back: str | None = None,
) -> None:
    """Show a payment screen. Private: edit/reply in place. Group: DM the screen and
    leave a short notice in the group (never posts card / gateway details there).

    ``group_back`` is a menu callback (e.g. ``menu:subscription``) so the player can
    return to the group root panel they came from; that root has no further back.
    """
    from telegram.error import TelegramError

    from config import BOT_USERNAME

    user = _resolve_payment_user(target, tg_user)
    chat = _resolve_payment_chat(target)
    query = _resolve_payment_query(target)
    if user is None:
        if query is not None:
            await query.answer("کاربر پیدا نشد.", show_alert=True)
        return

    _arm_await_receipt(context, user.id, req_id)

    if not _is_group_payment_chat(chat):
        if query is not None:
            try:
                await query.answer()
            except Exception:
                pass
            await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)
            return
        msg = getattr(target, "effective_message", None) or target
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        return

    dm_ok = False
    try:
        await context.bot.send_message(
            chat_id=user.id, text=text, parse_mode="HTML", reply_markup=kb,
        )
        dm_ok = True
    except TelegramError:
        try:
            await context.bot.send_message(chat_id=user.id, text=text, parse_mode="HTML")
            dm_ok = True
        except TelegramError:
            dm_ok = False

    if not dm_ok:
        if query is not None:
            await query.answer(_GROUP_PAYMENT_NEED_START, show_alert=True)
        return

    notice_rows = []
    if group_back:
        notice_rows.append([back_btn(group_back, "بازگشت")])
    uname = (BOT_USERNAME or "").lstrip("@")
    if uname:
        notice_rows.append([
            btn("ادامه در ربات", emoji_key="btn_buy", style=PRIMARY, url=f"https://t.me/{uname}"),
        ])
    notice_kb = InlineKeyboardMarkup(notice_rows) if notice_rows else None
    if query is not None:
        try:
            await query.answer()
        except Exception:
            pass
        await safe_edit_message_text(
            query, _GROUP_PAYMENT_NOTICE, parse_mode="HTML", reply_markup=notice_kb,
        )
    else:
        await context.bot.send_message(
            chat_id=chat.id, text=_GROUP_PAYMENT_NOTICE, parse_mode="HTML", reply_markup=notice_kb,
        )


async def deliver_payment_screen(
    target,
    context: ContextTypes.DEFAULT_TYPE,
    req_id: int,
    *,
    tg_user=None,
    group_back: str | None = None,
) -> None:
    """Build the receipt/payment keyboard and deliver it (DM if the tap was in a group)."""
    text, kb = await run_db(_open_receipt_screen, req_id)
    await deliver_payment_ui(
        target, context, req_id, text, kb, tg_user=tg_user, group_back=group_back,
    )


# ── gift: «برای خودم» / «برای شخص دیگه» (all paid flows) ───────────────────────
GIFT_PENDING_KEY = "purchase_gift_pending"
AWAITING_PLAYER_KEY = "awaiting_player_input"  # same key as private.py


def set_gift_pending(context: ContextTypes.DEFAULT_TYPE, pending: dict) -> None:
    context.user_data[GIFT_PENDING_KEY] = pending


def get_gift_pending(context: ContextTypes.DEFAULT_TYPE) -> dict | None:
    pending = context.user_data.get(GIFT_PENDING_KEY)
    return pending if isinstance(pending, dict) else None


def clear_gift_pending(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop(GIFT_PENDING_KEY, None)


def gift_who_text(pending: dict) -> str:
    label = html.escape(str(pending.get("label") or "خرید"))
    price = int(pending.get("price") or 0)
    price_line = f"\n💰 مبلغ: <b>{price:,} تومان</b>" if price > 0 else ""
    return (
        f"{get_emoji('gift')} <b>این خرید برای کیه؟</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 {label}{price_line}\n\n"
        "یکی رو انتخاب کن:"
    )


def gift_who_keyboard(pending: dict | None = None) -> InlineKeyboardMarkup:
    cancel = (pending or {}).get("cancel_cb") or "menu:hub_shop"
    return InlineKeyboardMarkup([
        [btn("برای خودم", emoji_key="btn_confirm", style=CONFIRM, callback_data="gift_self")],
        [btn("برای شخص دیگه", emoji_key="btn_gift", style=SHOP, callback_data="gift_other")],
        [back_btn(cancel, "انصراف")],
    ])


async def show_gift_who_step(
    query, context: ContextTypes.DEFAULT_TYPE, pending: dict, *, answer: bool = True,
) -> None:
    set_gift_pending(context, pending)
    if answer:
        try:
            await query.answer()
        except Exception:
            pass
    await safe_edit_message_text(
        query, gift_who_text(pending), parse_mode="HTML", reply_markup=gift_who_keyboard(pending),
    )


def _gift_method_text(pending: dict) -> str:
    label = html.escape(str(pending.get("label") or "خرید"))
    return (
        f"{get_emoji('gift')} <b>هدیه برای کی؟</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 {label}\n\n"
        "• <b>آیدی عددی</b> — عدد تلگرام (مثلاً <code>123456789</code>)\n"
        "• <b>آیدی اکانت</b> — یوزرنیم با یا بدون @\n"
        "• <b>اسم آزمایشگاه</b> — کامل یا فقط یه تیکه ازش\n"
        "• <b>هم‌اتحادی</b> — از اعضای اتحادت\n\n"
        "<i>بعدش اسم آزمایشگاه رو می‌بینی و با منشن می‌تونی پروفایلش رو باز کنی.</i>"
    )


def _gift_method_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("آیدی عددی", emoji_key="btn_profile", style=PRIMARY, callback_data="gift_m:id")],
        [btn("آیدی اکانت (@username)", emoji_key="btn_profile", style=PRIMARY, callback_data="gift_m:user")],
        [btn("اسم آزمایشگاه", emoji_key="btn_search", style=PRIMARY, callback_data="gift_m:name")],
        [btn("انتخاب هم‌اتحادی", emoji_key="btn_alliance", style=CONFIRM, callback_data="gift_m:ally")],
        [btn("◀️ مرحله قبل", style=NAV, callback_data="gift_who_back")],
    ])


def _gift_lookup_sync(buyer_tg, raw: str, mode: str):
    from bio_lab.repository import lab_mention, lab_plain, resolve_user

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
        raise GameError("نمی‌تونی خرید رو به خودت هدیه بدی.")
    return {
        "target_id": target.id,
        "mention": lab_mention(target),
        "lab": lab_plain(target),
    }


def _gift_name_sync(buyer_tg, raw: str) -> dict:
    """{"target": …} when the name leaves no doubt, else {"rows": [(id, name)], "total": n}."""
    from bio_lab.repository import find_by_lab_name, lab_mention, lab_plain

    text = (raw or "").strip()
    if len(text) < 2:
        raise GameError("حداقل 2 حرف از اسم آزمایشگاه رو بفرست.")
    buyer, _ = get_or_create_user(buyer_tg)
    users, total = find_by_lab_name(text, exclude_user_id=buyer.id)
    if not users:
        raise GameError("آزمایشگاهی با این اسم پیدا نشد. اسم یا یه تیکه‌ی دیگه ازش رو بفرست.")
    if total == 1:
        return {"target": {"target_id": users[0].id, "mention": lab_mention(users[0]), "lab": lab_plain(users[0])}}
    return {"rows": [(u.id, u.lab_name) for u in users], "total": total}


def _gift_target_sync(buyer_tg, target_id: int):
    from bio_lab.models import User as U
    from bio_lab.repository import lab_mention, lab_plain

    buyer, _ = get_or_create_user(buyer_tg)
    target = U.objects.filter(id=int(target_id)).first()
    if target is None:
        raise GameError("گیرنده پیدا نشد.")
    if target.id == buyer.id:
        raise GameError("نمی‌تونی خرید رو به خودت هدیه بدی.")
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


def _gift_confirm_text(pending: dict, target: dict) -> str:
    label = html.escape(str(pending.get("label") or "خرید"))
    price = int(pending.get("price") or 0)
    price_line = f"\n💰 مبلغ: <b>{price:,} تومان</b>" if price > 0 else ""
    return (
        f"{get_emoji('gift')} <b>تأیید هدیه</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"گیرنده: <b>{target['mention']}</b>\n"
        f"آزمایشگاه: <b>{html.escape(target['lab'])}</b>\n"
        f"آیدی: <code>{target['target_id']}</code>\n\n"
        f"📦 {label}{price_line}\n\n"
        "<blockquote>روی اسم گیرنده بزن تا پروفایل تلگرامش باز بشه و مطمئن شو درست انتخاب کردی.</blockquote>\n"
        "اگه درسته، تأیید و پرداخت رو بزن."
    )


def _gift_confirm_keyboard(target_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("تأیید و پرداخت", emoji_key="btn_confirm", style=CONFIRM,
             callback_data=f"gift_ok:{target_id}")],
        [btn("عوض کردن گیرنده", emoji_key="btn_cancel", style=DANGER, callback_data="gift_other")],
        [btn("◀️ مرحله قبل", style=NAV, callback_data="gift_who_back")],
    ])


def _create_gift_req_sync(tg_user, pending: dict, gift_to_id: int | None):
    from bio_lab.models import User as U

    user, _ = get_or_create_user(tg_user)
    gift_to = U.objects.filter(id=int(gift_to_id)).first() if gift_to_id else None
    if gift_to_id and gift_to is None:
        raise GameError("گیرنده پیدا نشد.")
    kind = pending.get("kind")
    if kind == "sub":
        return purchase.create_subscription_pending(user, pending["tier"], gift_to=gift_to)
    if kind == "pack":
        return purchase.create_pack_pending(user, int(pending["pack_id"]), gift_to=gift_to)
    if kind == "item":
        return purchase.create_item_pending(user, int(pending["item_id"]), gift_to=gift_to)
    if kind == "custom":
        return purchase.create_pending(
            user,
            int(pending.get("coins") or 0),
            int(pending.get("dna") or 0),
            int(pending.get("diamonds") or 0),
            gift_to=gift_to,
        )
    raise GameError("نوع خرید نامعتبره.")


async def _finish_gift_purchase(query, context, gift_to_id: int | None = None) -> None:
    pending = get_gift_pending(context)
    if not pending:
        await query.answer("سفارش پیدا نشد — دوباره از اول شروع کن.", show_alert=True)
        return
    if not (botconfig.get_buy_card()[0] or botconfig.zibal_ready()):
        await query.answer("سیستم پرداخت موقتاً در دسترس نیست.", show_alert=True)
        return
    try:
        req = await run_db(_create_gift_req_sync, query.from_user, pending, gift_to_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    clear_gift_pending(context)
    await deliver_payment_screen(
        query, context, req.id,
        group_back=pending.get("group_back") or pending.get("cancel_cb"),
    )


async def gift_self_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _finish_gift_purchase(update.callback_query, context, gift_to_id=None)


async def gift_who_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = get_gift_pending(context)
    if not pending:
        await query.answer("سفارش منقضی شده.", show_alert=True)
        return
    context.user_data.pop(AWAITING_PLAYER_KEY, None)
    await show_gift_who_step(query, context, pending)


async def gift_other_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = get_gift_pending(context)
    if not pending:
        await query.answer("سفارش منقضی شده — دوباره از اول شروع کن.", show_alert=True)
        return
    context.user_data.pop(AWAITING_PLAYER_KEY, None)
    await query.answer()
    await safe_edit_message_text(
        query, _gift_method_text(pending), parse_mode="HTML", reply_markup=_gift_method_keyboard(),
    )


async def gift_method_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = get_gift_pending(context)
    if not pending:
        await query.answer("سفارش منقضی شده.", show_alert=True)
        return
    mode = query.data.split(":")[1]
    if mode not in ("id", "user", "name", "ally"):
        await query.answer("درخواست نامعتبر.", show_alert=True)
        return
    if mode == "ally":
        try:
            rows = await run_db(_gift_ally_list_sync, update.effective_user)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        kb_rows = [[btn(r["label"], style=PRIMARY, callback_data=f"gift_ally:{r['id']}")]
                   for r in rows[:40]]
        kb_rows.append([btn("◀️ روش دیگه", style=NAV, callback_data="gift_other")])
        await query.answer()
        await safe_edit_message_text(
            query,
            f"{get_emoji('gift')} <b>هم‌اتحادی رو انتخاب کن</b>\n"
            f"📦 {html.escape(str(pending.get('label') or 'خرید'))}\n\n"
            "بعد از انتخاب، اسم آزمایشگاه تأیید می‌شه.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb_rows),
        )
        return

    prompt = {
        "id": "آیدی عددی تلگرام گیرنده رو بفرست (فقط عدد):",
        "user": "یوزرنیم گیرنده رو بفرست (با یا بدون @):",
        "name": "اسم آزمایشگاه گیرنده رو بفرست.\nلازم نیست کامل باشه، یه تیکه ازش هم کافیه:",
    }[mode]
    context.user_data[AWAITING_PLAYER_KEY] = {"action": "purchase_gift_lookup", "mode": mode}
    await query.answer()
    await safe_edit_message_text(
        query,
        f"{get_emoji('gift')} <b>هدیه</b>\n━━━━━━━━━━━━━━━━━━━━\n{prompt}\n\n"
        "<i>بعدش اسم آزمایشگاه رو می‌بینی تا تأیید کنی.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data="gift_other")],
        ]),
    )


async def gift_ally_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    pending = get_gift_pending(context)
    if not pending:
        await query.answer("سفارش منقضی شده.", show_alert=True)
        return
    target_id = int(query.data.split(":")[1])
    try:
        target = await run_db(_gift_target_sync, update.effective_user, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    context.user_data.pop(AWAITING_PLAYER_KEY, None)   # chosen from the name list: the next text is not a name any more
    await query.answer()
    await safe_edit_message_text(
        query, _gift_confirm_text(pending, target), parse_mode="HTML",
        reply_markup=_gift_confirm_keyboard(target_id),
    )


async def gift_ok_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    target_id = int(query.data.split(":")[1])
    try:
        await run_db(_gift_target_sync, update.effective_user, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await _finish_gift_purchase(query, context, gift_to_id=target_id)


async def handle_purchase_gift_text(
    update: Update, context: ContextTypes.DEFAULT_TYPE, awaiting: dict,
) -> bool:
    """Called from private.capture_player_text_reply for action=purchase_gift_lookup."""
    from bot.handlers.private import AWAITING_PLAYER_KEY as _AW

    message = update.effective_message
    text = (message.text if message else "") or ""
    pending = get_gift_pending(context)
    mode = awaiting.get("mode") or "id"
    if not pending:
        await message.reply_text("سفارش منقضی شده — دوباره از منوی خرید شروع کن.")
        return True
    try:
        if mode == "name":
            found = await run_db(_gift_name_sync, update.effective_user, text)
            target = found.get("target")
        else:
            target = await run_db(_gift_lookup_sync, update.effective_user, text, mode)
    except GameError as exc:
        context.user_data[_AW] = awaiting
        await message.reply_text(
            alert_text(exc, 3500), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data="gift_other")],
            ]),
        )
        return True
    if target is None:   # several labs: the player taps one, or sends a longer piece of the name
        context.user_data[_AW] = awaiting
        rows, total = found["rows"], found["total"]
        more = f"\n<i>{len(rows)} تای اول از {total} تا. اگه توشون نیست، اسم رو کامل‌تر بفرست.</i>" if total > len(rows) else ""
        await message.reply_text(
            f"{get_emoji('gift')} <b>کدوم آزمایشگاه؟</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            f"<b>{total}</b> آزمایشگاه با این اسم پیدا شد. گیرنده رو انتخاب کن:{more}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[btn(name, emoji_key="btn_lab", style=PRIMARY, callback_data=f"gift_ally:{uid}")] for uid, name in rows]
                + [[btn("◀️ روش دیگه", style=NAV, callback_data="gift_other")]]),
        )
        return True
    await message.reply_text(
        _gift_confirm_text(pending, target), parse_mode="HTML",
        reply_markup=_gift_confirm_keyboard(target["target_id"]),
    )
    return True


def _start_zibal_sync(tg_user, req_id: int):
    user, _ = get_or_create_user(tg_user)
    return purchase.start_zibal(req_id, user_id=user.id)


def _owned_req_sync(tg_user, req_id: int):
    from bio_lab.models import PurchaseRequest

    user, _ = get_or_create_user(tg_user)
    return PurchaseRequest.objects.filter(id=req_id, user_id=user.id).first()


def _mark_card_path_sync(req_id: int) -> None:
    from bio_lab.models import PurchaseRequest

    PurchaseRequest.objects.filter(id=req_id).update(
        status="awaiting_receipt", payment_method="card",
    )


def _buy_card_screen_sync(tg_user, req_id: int):
    """Mark card path + build the card instructions screen (must stay sync — URL
    helpers / BotConfig may touch ORM). Returns (text, kb, req_id) or raises GameError."""
    from bio_lab.models import PurchaseRequest

    user, _ = get_or_create_user(tg_user)
    req = PurchaseRequest.objects.filter(id=req_id, user_id=user.id).first()
    if req is None or req.status not in ("awaiting_receipt", "awaiting_payment"):
        raise GameError("این سفارش دیگه قابل پرداخت نیست.")
    if not botconfig.get_buy_card()[0]:
        raise GameError("کارت‌به‌کارت الان فعال نیست.")
    # Card path keeps/returns the draft to awaiting_receipt so photo upload matches.
    if req.status == "awaiting_payment" or (req.payment_method or "") == "zibal":
        PurchaseRequest.objects.filter(id=req.id).update(
            status="awaiting_receipt", payment_method="card",
        )
        req.status = "awaiting_receipt"
        req.payment_method = "card"
    text, kb = _card_screen(req)
    return text, kb, req.id


async def buy_card_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show card-to-card instructions for an open order."""
    query = update.callback_query
    try:
        req_id = int(query.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await query.answer("سفارش نامعتبر.", show_alert=True)
        return
    try:
        text, kb, owned_id = await run_db(_buy_card_screen_sync, update.effective_user, req_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await deliver_payment_ui(query, context, owned_id, text, kb)


async def buy_zibal_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fallback: older messages still use callback_data; refresh into a live URL button."""
    query = update.callback_query
    try:
        req_id = int(query.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await query.answer("سفارش نامعتبر.", show_alert=True)
        return
    if (context.user_data.get(AWAITING_PLAYER_KEY) or {}).get("action") == "discount_code":
        context.user_data.pop(AWAITING_PLAYER_KEY)   # «برگشت به سفارش» from the code prompt
    try:
        await deliver_payment_screen(query, context, req_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return


# ── discount code on an open order ────────────────────────────────────────────
def _code_sync(tg_user, req_id: int, raw: str | None):
    from game import discounts

    user, _ = get_or_create_user(tg_user)
    if raw is None:
        return discounts.remove(req_id, user.id)
    return discounts.apply(req_id, user.id, raw)


def _code_prompt_keyboard(req_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[back_btn(f"buy_zibal:{req_id}", "برگشت به سفارش")]])


async def buy_code_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«کد تخفیف دارم»: ask for the code; «برداشتن کد»: take it off and show the order again."""
    from bot.handlers.private import AWAITING_PLAYER_KEY as _AW

    query = update.callback_query
    action, req_id = query.data.split(":")
    if action == "buy_codeoff":
        try:
            await run_db(_code_sync, update.effective_user, int(req_id), None)
            await deliver_payment_screen(query, context, int(req_id))
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    context.user_data[_AW] = {"action": "discount_code", "req": int(req_id)}
    await safe_edit_message_text(
        query, "🏷 <b>کد تخفیف</b>\n\nکد رو همین‌جا بنویس و بفرست.", parse_mode="HTML",
        reply_markup=_code_prompt_keyboard(int(req_id)),
    )


async def handle_code_text(update: Update, context: ContextTypes.DEFAULT_TYPE, awaiting: dict) -> None:
    """The code the player typed (private.capture_player_text_reply, action «discount_code»)."""
    from bot.handlers.private import AWAITING_PLAYER_KEY as _AW

    message, req_id = update.effective_message, int(awaiting["req"])
    try:
        await run_db(_code_sync, update.effective_user, req_id, message.text or "")
    except GameError as exc:
        context.user_data[_AW] = awaiting   # let them try another one
        await message.reply_text(f"⚠️ {alert_text(exc, 3500)}", reply_markup=_code_prompt_keyboard(req_id))
        return
    await deliver_payment_screen(update, context, req_id)


def _pay_credit_sync(tg_user, req_id: int):
    user, _ = get_or_create_user(tg_user)
    res = purchase.pay_with_store_credit(req_id, user_id=user.id)
    purchase.announce_purchase_approved(res, method="credit")
    return res


async def buy_credit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pay an open order entirely from store credit (hidden unless balance covers price)."""
    query = update.callback_query
    try:
        req_id = int(query.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await query.answer("سفارش نامعتبر.", show_alert=True)
        return
    try:
        res = await run_db(_pay_credit_sync, update.effective_user, req_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    context.user_data.pop(_AWAIT_RECEIPT_KEY, None)
    await query.answer("✅ از کیف پول پرداخت شد", show_alert=True)
    text = purchase.player_approved_html(res, method="credit")
    back = (
        back_btn("menu:buy_open", "بازگشت")
        if _purchase_is_group(update)
        else back_btn("menu:hub_shop", "بازگشت به فروشگاه")
    )
    await safe_edit_message_text(
        query, text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[back]]),
    )


def _cancel_awaiting_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return purchase.cancel_awaiting(user)


async def buy_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Drop the awaiting-receipt draft and return to the store."""
    query = update.callback_query
    cancelled = await run_db(_cancel_awaiting_sync, update.effective_user)
    context.user_data.pop(_AWAIT_RECEIPT_KEY, None)
    await query.answer("سفارش لغو شد." if cancelled else "سفارشی برای لغو نبود.", show_alert=not cancelled)
    context.user_data[_AMOUNTS_KEY] = {"coins": 0, "dna": 0, "diamonds": 0}
    packs, custom_ok, deals = await run_db(_store_state_for, update.effective_user)
    has_deals = bool((deals or {}).get("daily") or (deals or {}).get("weekly"))
    is_group = _purchase_is_group(update)
    if packs or has_deals:
        text, kb = _store_screen(packs, custom_ok, deals, is_group=is_group)
    else:
        text, kb = _amount_screen(context, is_sub=False, is_group=is_group)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def buy_submit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    amounts = _amounts(context)
    coins, dna, diamonds = amounts["coins"], amounts["dna"], amounts["diamonds"]
    try:
        preview = await run_db(_custom_preview_sync, update.effective_user, coins, dna, diamonds)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    bits = []
    if coins:
        bits.append(f"{coins:,} طلا")
    if dna:
        bits.append(f"{dna:,} دی‌ان‌ای")
    if diamonds:
        bits.append(f"{diamonds:,} الماس")
    await show_gift_who_step(query, context, {
        "kind": "custom",
        "coins": coins,
        "dna": dna,
        "diamonds": diamonds,
        "label": " · ".join(bits) or "خرید دلخواه",
        "price": preview["price"],
        "cancel_cb": "buy_custom_home",
        "group_back": "menu:buy_open",
    })


# ── player: receipt photo upload ──────────────────────────────────────────────
def _attach_sync(tg_user, req_id, file_id):
    user, _ = get_or_create_user(tg_user)
    req = purchase.attach_receipt(req_id, user.id, file_id)
    return user, req


def _recent_awaiting_req_id_sync(tg_id):
    """The player's open «awaiting receipt» request from the last 2 hours — the durable
    fallback for when the bot restarted between the invoice and the receipt photo (the
    in-memory pointer is gone, but the paid player must not be ignored)."""
    import datetime

    from django.utils import timezone

    from bio_lab.models import PurchaseRequest

    since = timezone.now() - datetime.timedelta(hours=2)
    return (
        PurchaseRequest.objects.filter(user_id=tg_id, status="awaiting_receipt", created_at__gte=since)
        .order_by("-id").values_list("id", flat=True).first()
    )


def _recent_pending_req_sync(tg_id):
    """A receipt already attached in the last 2 hours but still waiting for owner review —
    used when the player resends the photo after a network blip ate the confirmation."""
    import datetime

    from django.utils import timezone

    from bio_lab.models import PurchaseRequest

    since = timezone.now() - datetime.timedelta(hours=2)
    return (
        PurchaseRequest.objects.filter(
            user_id=tg_id, status="pending", created_at__gte=since,
        ).exclude(receipt_file_id="")
        .select_related("user").order_by("-id").first()
    )


def _receipt_file_id(message) -> str | None:
    """Largest photo size, or an image/PDF document (Telegram «send as file»)."""
    if message.photo:
        return message.photo[-1].file_id
    doc = message.document
    if doc is None:
        return None
    mime = (doc.mime_type or "").lower()
    name = (doc.file_name or "").lower()
    if mime.startswith("image/") or mime == "application/pdf":
        return doc.file_id
    if name.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".pdf")):
        return doc.file_id
    return None


def _review_caption(user, req, came: str = "") -> str:
    from game.discounts import price_html

    return (
        f"🧾 <b>درخواست خرید جدید</b>\n"
        f"👤 {display_name(user)} (<code>{user.id}</code>)\n"
        f"🛒 {purchase.request_summary(req)}\n"
        f"{price_html(req)}"
        + (f"\n{came}" if came else "")
    )


def _review_keyboard(user, req) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("تأیید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"buyok:{req.id}"),
         btn("رد", emoji_key="btn_cancel", style=DANGER, callback_data=f"buyno:{req.id}")],
        [btn("بلاک رسید", emoji_key="btn_cancel", style=DANGER, callback_data=f"buyblk:{user.id}"),
         btn("آنبلاک", emoji_key="btn_confirm", style=NAV, callback_data=f"buyunblk:{user.id}")],
        [btn("مدیریت کاربر", emoji_key="btn_profile", style=ADMIN, callback_data=f"buymgr:{user.id}")],
    ])


async def _forward_receipt_media(bot, chat_id, file_id: str, as_doc: bool, caption: str, markup=None):
    if as_doc:
        return await bot.send_document(
            chat_id=chat_id, document=file_id, caption=caption, parse_mode="HTML", reply_markup=markup,
        )
    return await bot.send_photo(
        chat_id=chat_id, photo=file_id, caption=caption, parse_mode="HTML", reply_markup=markup,
    )


async def deliver_receipt_review(
    bot, user, req, file_id: str, as_doc: bool = False, *, queue_retry: bool = True,
) -> bool:
    """Send the receipt to the owner (with approve/reject) and an info copy to ops/channel.
    Returns True when the owner got the reviewable message. Never raises.
    `queue_retry=False` for the outbox worker so a failed retry doesn't re-enqueue forever."""
    import logging

    from game import botconfig, ops_hub, origin, outbox

    # in the DB thread: a gift's caption reads the receiver's row (it broke here on 2026-12-24, receipt undelivered)
    base_caption = await run_db(lambda: _review_caption(user, req, origin.report_html(user.id)))
    kb = _review_keyboard(user, req)
    owner_ok = False
    try:
        await _forward_receipt_media(bot, OWNER_TELEGRAM_ID, file_id, as_doc, base_caption, kb)
        owner_ok = True
    except Exception:  # noqa: BLE001 — queue a retry; the order is already pending
        logging.getLogger(__name__).exception(
            "purchase receipt could not be delivered to the owner (request %s)", req.id,
        )
        if queue_retry:
            try:
                await run_db(outbox.push, "receipt_review", {
                    "req_id": int(req.id), "user_id": int(user.id),
                    "file_id": file_id, "as_doc": bool(as_doc),
                })
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "could not queue receipt_review outbox for request %s", req.id,
                )

    status_caption = base_caption + "\n\n⏳ <b>وضعیت: در حال انتظار</b>"
    # Ops hub topic AND the dedicated buy-report channel are independent mirrors.
    # `not posted_ops` used to skip the channel whenever the hub succeeded — so with
    # both configured, card receipts never appeared in «کانال گزارش خرید».
    try:
        if as_doc:
            await ops_hub.send_document(bot, "purchases", file_id, caption=status_caption)
        else:
            await ops_hub.send_photo(bot, "purchases", file_id, caption=status_caption)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception(
            "purchase receipt ops-hub mirror failed (request %s)", req.id,
        )

    channel_id = botconfig.get_buy_channel_id()
    if channel_id:
        try:
            msg = await _forward_receipt_media(bot, channel_id, file_id, as_doc, status_caption)
            await run_db(purchase.set_channel_message, req.id, int(channel_id), msg.message_id)
        except Exception:  # noqa: BLE001 — a channel delivery hiccup must not break the flow
            logging.getLogger(__name__).exception(
                "purchase receipt buy-channel mirror failed (request %s)", req.id,
            )
    return owner_ok


async def receipt_photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A photo/image-doc sent in private WHILE a purchase is awaiting its receipt is
    treated as that receipt. Otherwise ignored (so ordinary photos aren't captured).

    Owner delivery is the critical path: a NetworkError on the player's «رسید دریافت شد»
    reply must never skip the approve/reject forward (that left orphan pending rows)."""
    import logging

    message = update.effective_message
    if message is None or update.effective_user is None:
        return
    file_id = _receipt_file_id(message)
    if not file_id:
        return
    as_doc = bool(message.document) and not message.photo
    req_id = context.user_data.get(_AWAIT_RECEIPT_KEY)
    if req_id is None:
        req_id = await run_db(_recent_awaiting_req_id_sync, update.effective_user.id)
    if req_id is None:
        # Player resends after a blip: receipt already pending — re-ping owner, reassure them.
        pending = await run_db(_recent_pending_req_sync, update.effective_user.id)
        if pending is None:
            return
        await deliver_receipt_review(
            context.bot, pending.user, pending, pending.receipt_file_id or file_id, as_doc,
        )
        try:
            await message.reply_text(
                "✅ رسیدت از قبل دریافت شده و برای تأیید ارسال شده. اگه هنوز فعال نشده، چند دقیقه صبر کن."
            )
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("pending-receipt reassure reply failed req=%s", pending.id)
        return

    user, req = await run_db(_attach_sync, update.effective_user, req_id, file_id)
    context.user_data.pop(_AWAIT_RECEIPT_KEY, None)
    if req is None:
        try:
            await message.reply_text("این درخواست دیگه معتبر نیست. از منو دوباره «خرید» رو بزن.")
        except Exception:  # noqa: BLE001
            pass
        return

    # Owner first — then the player. A ConnectError on reply used to abort before forward.
    await deliver_receipt_review(context.bot, user, req, file_id, as_doc)
    try:
        await message.reply_text(
            "✅ رسیدت دریافت شد و برای تأیید ارسال شد. به‌محض تأیید، موجودی اضافه می‌شه. 🙏"
        )
    except Exception:  # noqa: BLE001 — order is pending and owner was (or will be) notified
        logging.getLogger(__name__).exception(
            "receipt confirm reply failed for request %s (owner delivery still attempted)", req.id,
        )


# ── owner: review actions ─────────────────────────────────────────────────────
async def _notify_user(context, user_id: int, text: str, reply_markup=None) -> None:
    try:
        await context.bot.send_message(chat_id=user_id, text=text, parse_mode="HTML", reply_markup=reply_markup)
    except Exception:  # noqa: BLE001
        pass


async def _update_channel_status(context, res: dict, status_html: str) -> None:
    """Edit the purchase-report channel message so its status reflects approve/reject."""
    bits = []
    if res.get("summary") and res.get("item"):
        bits.append(res["summary"])
    if res.get("subscription_tier"):
        from game.subscription import SUBSCRIPTION_TIERS
        sub = SUBSCRIPTION_TIERS.get(res["subscription_tier"])
        name = sub["name"] if sub else res["subscription_tier"]
        badge = sub["badge"] if sub else f"{get_emoji('star')}"
        bits.append(f"{badge} {name} (۳۰ روزه)")
    if res.get("coins"):
        bits.append(f"{res['coins']:,} 🪙")
    if res.get("dna"):
        bits.append(f"{res['dna']:,} 🧬")
    if res.get("diamonds"):
        bits.append(f"{res['diamonds']:,} 💎")
    from game import origin
    from game.purchase import buyer_label_html

    came = await run_db(origin.report_html, int(res["user_id"]))
    caption = (
        f"🧾 <b>درخواست خرید</b>\n"
        f"👤 کاربر: {buyer_label_html(res)}\n"
        f"🛒 {' · '.join(bits) or '—'}\n"
        f"💰 مبلغ: <b>{res['price']:,} تومان</b>\n{came}\n\n{status_html}"
    )
    # Always mirror approve/reject into the ops purchases topic (informational).
    try:
        from game import ops_hub

        await ops_hub.send_text(context.bot, "purchases", caption)
    except Exception:  # noqa: BLE001
        pass
    chat_id, msg_id = res.get("channel_chat_id"), res.get("channel_message_id")
    if chat_id and msg_id:
        try:
            await context.bot.edit_message_caption(
                chat_id=chat_id, message_id=msg_id, caption=caption, parse_mode="HTML",
            )
            return
        except Exception:  # noqa: BLE001 — fall through to a fresh post
            pass
    # No stored channel message (older card receipts skipped the channel) → post anew.
    from game import botconfig

    channel_id = botconfig.get_buy_channel_id()
    if not channel_id:
        return
    try:
        await context.bot.send_message(chat_id=int(channel_id), text=caption, parse_mode="HTML")
    except Exception:  # noqa: BLE001
        pass


async def buy_approve_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_reviewer(update):
        await query.answer()
        return
    req_id = int(query.data.split(":")[1])
    try:
        res = await run_db(purchase.approve, req_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ تأیید شد و اعمال شد.")
    notify_text = purchase.player_approved_html(res, method="card")
    rows = []
    if res.get("item") and not res.get("gift_to_id"):
        if res.get("chests"):
            rows.append([btn("باز کردن جعبه‌ها", emoji_key="btn_chest_open", style=CONFIRM,
                             callback_data="rc:open:offer")])
        if res.get("picks"):
            from game import constants as _c

            nxt = (res.get("pick_rarity") or "mythic")
            rar_key = f"btn_rarity_{nxt}" if nxt in _c.RARITY_ORDER else "btn_rarity_mythic"
            rows.append([btn(
                res.get("pick_label") or f"انتخاب هیولای دلخواه ({res['picks']})",
                emoji_key=rar_key, style=PRIMARY, callback_data="cpick:open",
            )])
    if res.get("wheel"):
        from bot.handlers.skin_wheel import resume_rows

        rows += resume_rows(res["wheel"])
    elif rows or (res.get("item") and not res.get("gift_to_id")):
        rows.append([btn("انبار", emoji_key="btn_backpack", style=SHOP, callback_data="bp:home")])
    markup = InlineKeyboardMarkup(rows) if rows else None
    await _notify_user(context, res["user_id"], notify_text, markup)
    if res.get("gift_to_id"):
        from bio_lab.repository import lab_plain
        from bio_lab.models import User as _U

        buyer_id = int(res["user_id"])

        def _buyer_lab() -> str:
            buyer = _U.objects.filter(id=buyer_id).first()
            return lab_plain(buyer) if buyer else "یک دوست"

        buyer_lab = await run_db(_buyer_lab)
        if res.get("subscription_tier"):
            from game.subscription import SUBSCRIPTION_TIERS as _ST

            sub = _ST.get(res["subscription_tier"]) or {}
            badge = sub.get("badge") or get_emoji("star")
            name = sub.get("name") or res["subscription_tier"]
            gift_body = (
                f"{badge} <b>{html.escape(str(name))} (۳۰ روزه)</b> از طرف "
                f"<b>{html.escape(buyer_lab)}</b> برات فعال شد."
            )
        elif res.get("item"):
            gift_body = (
                f"<b>{html.escape(str(res['item']))}</b> از طرف "
                f"<b>{html.escape(buyer_lab)}</b> برات اومد.\n"
                + "\n".join(f"• {html.escape(str(n))}" for n in (res.get("notes") or [])[:6])
            )
        else:
            bits = []
            if res.get("coins"):
                bits.append(f"{res['coins']:,} {get_emoji('coin')}")
            if res.get("dna"):
                bits.append(f"{res['dna']:,} {get_emoji('dna')}")
            if res.get("diamonds"):
                bits.append(f"{res['diamonds']:,} {get_emoji('diamond')}")
            gift_body = (
                f"از طرف <b>{html.escape(buyer_lab)}</b>: "
                + (" · ".join(bits) if bits else "هدیه خرید")
            )
        gift_text = f"{get_emoji('gift')} <b>هدیه گرفتی!</b>\n{gift_body}"
        await _notify_user(context, int(res["gift_to_id"]), gift_text, None)
    if query.message is not None and query.message.caption is not None:
        await query.edit_message_caption(
            caption=(query.message.caption_html or "") + f"\n\n{get_emoji('confirm')} <b>تأیید شد.</b>", parse_mode="HTML"
        )
    await _update_channel_status(context, res, f"{get_emoji('confirm')} <b>وضعیت: تأیید شد</b>")


async def buy_reject_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_reviewer(update):
        await query.answer()
        return
    req_id = int(query.data.split(":")[1])
    try:
        res = await run_db(purchase.reject, req_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("❌ رد شد.")
    await _notify_user(
        context, res["user_id"],
        f"{get_emoji('cancel')} <b>رسید خریدت تأیید نشد.</b> اگه واریز کردی، عکس واضح‌ترِ رسید رو برای پشتیبانی بفرست تا دوباره بررسی بشه.",
    )
    if query.message is not None and query.message.caption is not None:
        await query.edit_message_caption(
            caption=(query.message.caption_html or "") + f"\n\n{get_emoji('cancel')} <b>رد شد.</b>", parse_mode="HTML"
        )
    await _update_channel_status(context, res, f"{get_emoji('cancel')} <b>وضعیت: رد شد</b>")


async def buy_block_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_reviewer(update):
        await query.answer()
        return
    parts = query.data.split(":")
    block = parts[0] == "buyblk"
    user_id = int(parts[1])
    try:
        await run_db(purchase.set_receipt_block, user_id, block)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🚫 بلاک شد." if block else "♻️ آنبلاک شد.")
    if query.message is not None:
        tag = f"{get_emoji('banned')} <b>ثبت رسید این کاربر بلاک شد.</b>" if block else "♻️ <b>بلاک رسید برداشته شد.</b>"
        await query.edit_message_caption(
            caption=(query.message.caption_html or "") + f"\n\n{tag}", parse_mode="HTML"
        )


async def buy_manage_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«مدیریت کاربر» — open the same user-management card the admin search shows."""
    query = update.callback_query
    if not _is_reviewer(update):
        await query.answer()
        return
    user_id = query.data.split(":")[1]
    from bot.handlers.owner import _user_info_text, _user_manage_keyboard
    from game.moderation import user_info

    try:
        data = await run_db(user_info, user_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    u = data["user"]
    # the review message is a photo; a fresh text message is cleaner than editing a caption
    await context.bot.send_message(
        chat_id=query.message.chat_id, text=_user_info_text(data), parse_mode="HTML",
        reply_markup=_user_manage_keyboard(u.id, u.is_banned),
    )


# ── creature pick («اساطیری دلخواه») ──────────────────────────────────────────
def _cpick_screen_sync(tg_user, element: str | None, page: int):
    from bot.handlers.serums import loot_nav_rows
    from game import constants, creature_pick

    user, _ = get_or_create_user(tg_user)
    left = creature_pick.pending_count(user)
    if left <= 0:
        raise GameError("بلیت انتخاب هیولا نداری — اگه خریدی، از «انبار» چک کن.")
    data = creature_pick.options(element, page)
    nxt = creature_pick.next_rarity(user) or "mythic"
    rar_label = constants.RARITY_LABELS.get(nxt, nxt)  # «🟡 افسانه‌ای» / «🔴 اساطیری»
    rar_emoji_key = f"btn_rarity_{nxt}" if nxt in constants.RARITY_ORDER else "btn_rarity_mythic"
    lines = [
        f"🦕 <b>{rar_label} دلخواه</b> — {left} بلیت باقی",
        "یه گونه انتخاب کن؛ عنصرش از روی اسم مشخص می‌شه.",
        "<i>بلیت‌ها توی انبار می‌مونن تا مصرف بشن.</i>",
        "",
    ]
    rows = []
    # element filter row
    el_row = [btn(
        "همه" if element else "✅ همه",
        emoji_key="btn_filter" if element else "btn_check", style=NAV if element else PRIMARY,
        callback_data="cpick:e:all:0",
    )]
    for el in constants.ELEMENTS:
        mark = "✅ " if element == el else ""
        el_row.append(btn(
            f"{mark}{constants.ELEMENT_WORDS[el]}",
            emoji_key=f"element_{el}", style=PRIMARY if element == el else NAV,
            callback_data=f"cpick:e:{el}:0",
        ))
        if len(el_row) == 3:
            rows.append(el_row)
            el_row = []
    if el_row:
        rows.append(el_row)
    for it in data["items"]:
        rows.append([btn(
            f"{constants.ELEMENT_WORDS[it['element']]} · {it['name']}",
            emoji_key=rar_emoji_key, style=CONFIRM,
            callback_data=f"cpick:n:{it['idx']}",
        )])
    nav = []
    if data["page"] > 0:
        el_key = element or "all"
        nav.append(btn("‹ قبل", emoji_key="btn_prev", style=NAV,
                       callback_data=f"cpick:e:{el_key}:{data['page'] - 1}"))
    if data["page"] + 1 < data["pages"]:
        el_key = element or "all"
        nav.append(btn("بعد ›", emoji_key="btn_next", style=NAV,
                       callback_data=f"cpick:e:{el_key}:{data['page'] + 1}"))
    if nav:
        rows.append(nav)
    rows.extend(loot_nav_rows(user, skip={"picks"}))
    text = "\n".join(lines)
    if data["pages"] > 1:
        text += f"\n\nصفحه {data['page'] + 1}/{data['pages']}"
    return text, InlineKeyboardMarkup(rows)


async def cpick_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    # fresh open = new picking session (don't merge with an older half-finished run)
    context.user_data.pop("cpick_session", None)
    try:
        text, kb = await run_db(_cpick_screen_sync, update.effective_user, None, 0)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, text, reply_markup=kb, parse_mode="HTML")


async def cpick_element_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    # cpick:e:<element|all>:<page>
    parts = query.data.split(":")
    el = None if parts[2] == "all" else parts[2]
    page = int(parts[3]) if len(parts) > 3 else 0
    try:
        text, kb = await run_db(_cpick_screen_sync, update.effective_user, el, page)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, text, reply_markup=kb, parse_mode="HTML")


def _cpick_redeem_sync(tg_user, idx: int):
    from game import creature_pick

    user, _ = get_or_create_user(tg_user)
    return creature_pick.redeem(user, idx)


def _cpick_line(name: str, rarity: str, element: str) -> str:
    from game import constants

    return (
        f"✅ <b>{html.escape(name)}</b> "
        f"({constants.RARITY_LABELS[rarity]} · {constants.ELEMENT_WORDS[element]})"
    )


def _cpick_session_lines(session: list[dict]) -> str:
    """All picks redeemed in this go — so 2 tickets don't end on only the last name."""
    lines = [_cpick_line(p["name"], p["rarity"], p["element"]) for p in session]
    if len(session) <= 1:
        return lines[0] + " به کلکسیت اضافه شد." if lines else ""
    return "\n".join(lines) + "\nبه کلکسیت اضافه شدن."


async def cpick_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    idx = int(query.data.split(":")[2])
    try:
        res = await run_db(_cpick_redeem_sync, update.effective_user, idx)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return

    session = context.user_data.setdefault("cpick_session", [])
    session.append({"name": res["name"], "rarity": res["rarity"], "element": res["element"]})
    left = res["left"]
    msg = _cpick_session_lines(session)
    if left:
        msg += f"\nهنوز {left} بلیت داری — یکی دیگه انتخاب کن."
        text, kb = await run_db(_cpick_screen_sync, update.effective_user, None, 0)
        await query.answer("✅ ساخته شد")
        await safe_edit_message_text(query, msg + "\n\n" + text, reply_markup=kb, parse_mode="HTML")
    else:
        context.user_data.pop("cpick_session", None)

        def _done_nav(tg_user):
            from bot.handlers.serums import loot_nav_rows
            user, _ = get_or_create_user(tg_user)
            return loot_nav_rows(user, skip={"picks"})

        rows = await run_db(_done_nav, update.effective_user)
        await query.answer("✅ ساخته شد")
        await safe_edit_message_text(
            query, msg, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows) if rows else None,
        )


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(buy_open_callback, pattern=r"^buy_open$"))
    application.add_handler(CallbackQueryHandler(buy_custom_home_callback, pattern=r"^buy_custom_home$"))
    application.add_handler(CallbackQueryHandler(buy_pack_detail_callback, pattern=r"^buy_pack:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_pack_go_callback, pattern=r"^buy_pack_go:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_deal_callback, pattern=r"^buy_deal:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_deal_done_callback, pattern=r"^buy_deal_done:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_noop_callback, pattern=r"^buy_noop$"))
    application.add_handler(CallbackQueryHandler(buy_adjust_callback, pattern=r"^buy_adj:(coins|dna|diamonds):[+-]$"))
    application.add_handler(CallbackQueryHandler(buy_custom_callback, pattern=r"^buy_custom:(coins|dna|diamonds)$"))
    application.add_handler(CallbackQueryHandler(buy_reset_callback, pattern=r"^buy_reset$"))
    application.add_handler(CallbackQueryHandler(buy_submit_callback, pattern=r"^buy_submit$"))
    application.add_handler(CallbackQueryHandler(gift_self_callback, pattern=r"^gift_self$"))
    application.add_handler(CallbackQueryHandler(gift_other_callback, pattern=r"^gift_other$"))
    application.add_handler(CallbackQueryHandler(gift_who_back_callback, pattern=r"^gift_who_back$"))
    application.add_handler(CallbackQueryHandler(gift_method_callback, pattern=r"^gift_m:(id|user|name|ally)$"))
    application.add_handler(CallbackQueryHandler(gift_ally_callback, pattern=r"^gift_ally:\d+$"))
    application.add_handler(CallbackQueryHandler(gift_ok_callback, pattern=r"^gift_ok:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_zibal_callback, pattern=r"^buy_zibal:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_card_callback, pattern=r"^buy_card:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_credit_callback, pattern=r"^buy_credit:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_code_callback, pattern=r"^buy_code(off)?:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_cancel_callback, pattern=r"^buy_cancel$"))
    application.add_handler(CallbackQueryHandler(buy_approve_callback, pattern=r"^buyok:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_reject_callback, pattern=r"^buyno:\d+$"))
    application.add_handler(CallbackQueryHandler(buy_block_callback, pattern=r"^(buyblk|buyunblk):\d+$"))
    application.add_handler(CallbackQueryHandler(buy_manage_callback, pattern=r"^buymgr:\d+$"))
    application.add_handler(CallbackQueryHandler(cpick_open_callback, pattern=r"^cpick:open$"))
    application.add_handler(CallbackQueryHandler(cpick_element_callback, pattern=r"^cpick:e:(all|[a-z]+):\d+$"))
    application.add_handler(CallbackQueryHandler(cpick_pick_callback, pattern=r"^cpick:n:\d+$"))
    # Photo or image/PDF document in private. group=0 so it runs with the other private
    # message handlers; Document.IMAGE won't steal owner .json.gz restore uploads.
    _receipt_media = filters.PHOTO | filters.Document.IMAGE | filters.Document.MimeType("application/pdf")
    application.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & _receipt_media, receipt_photo_handler),
    )


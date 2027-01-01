"""In-bot purchase flow — buy gold / دی‌ان‌ای / diamonds with real money.

The player picks amounts (stepper buttons), the bot quotes a Toman price from the
owner-set per-unit prices (game.botconfig) and shows the owner's card, the player
uploads a receipt photo, and the owner approves or rejects. Approval credits the
resources.

Online gateway (Zibal) uses the same PurchaseRequest row: start_zibal → pay on
Zibal → handle_zibal_callback verifies and calls approve(). Card-to-card stays.

Zibal merchant is registered on starsino.ir (shared). callbackUrl always goes to
ZIBAL_RELAY_URL?pid=… which redirects to our /pay/zibal/callback. orderId is
always GAME-<id>.
"""

from __future__ import annotations

import logging
import os
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from bio_lab.models import PurchaseRequest, StoreCreditLedger, User
from game import botconfig
from game.creature import GameError

log = logging.getLogger(__name__)

ZIBAL_CHECKOUT_MINUTES = 15
ZIBAL_VERIFY_GRACE = timedelta(hours=2)
_DEFAULT_ZIBAL_RELAY = "https://starsino.ir/api/payments/relay/game"

# stepper increments per tap, and a sane ceiling so a mis-tap can't request millions
STEP = {"coins": 10_000, "dna": 1_000, "diamonds": 50}
MAX_UNITS = {"coins": 50_000_000, "dna": 500_000, "diamonds": 1_000_000}
RES_LABEL = {"coins": "طلا", "dna": "دی‌ان‌ای", "diamonds": "الماس"}
RES_EMOJI = {"coins": "🪙", "dna": "🧬", "diamonds": "💎"}
# Drafts the player can still cancel / replace before review or gateway settle
_OPEN_DRAFT = ("awaiting_receipt", "awaiting_payment")
REAL_SALES = ~Q(payment_method="wallet")   # for every sum of money that came in


def is_topup(req: PurchaseRequest) -> bool:
    """«شارژ کیف پول» (game/skin_wheel.py charge)."""
    return (req.product or "").startswith("credit:")


def drop_drafts(qs) -> int:
    """Clear unfinished orders (a new order replaces them, «لغو» cancels them). One that went to the
    gateway is closed as «failed» instead of deleted: the player may be paying it right now, and the
    callback needs the order to know whose money it is (it then goes to the wallet). Deleting it lost
    a 50,000 payment on 2026-12-22."""
    gone = qs.filter(zibal_track_id__isnull=False).exclude(status__in=("approved", "pending")).update(status="failed")
    deleted, _ = qs.filter(zibal_track_id__isnull=True).delete()
    return gone + deleted


def price_for(coins: int, dna: int, diamonds: int, *, apply_sale: bool = True) -> int:
    """Toman total for a custom basket. ``apply_sale=False`` returns the pre-sale list price."""
    from game import globalsale

    p = botconfig.get_buy_prices()
    raw = round(coins * p["coins"] + dna * p["dna"] + diamonds * p["diamonds"])
    return globalsale.apply(raw) if apply_sale else raw


def _sale_percent(price: int, list_price: int) -> int:
    """How much of a running sale is already in `price` (discount codes ask)."""
    return max(1, round(100 - price * 100 / list_price)) if 0 < price < list_price else 0


def _validate_gift_to(buyer: User, gift_to: User | None) -> User | None:
    if gift_to is None:
        return None
    if gift_to.id == buyer.id:
        raise GameError("نمی‌تونی خرید رو به خودت هدیه بدی — «برای خودم» رو بزن.")
    return gift_to


def create_pending(
    user: User, coins: int, dna: int, diamonds: int, gift_to: User | None = None,
) -> PurchaseRequest:
    """Create an awaiting-receipt request for the chosen amounts. Raises if the player
    is receipt-blocked, picked nothing, or picked a resource that isn't for sale."""
    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    gift_to = _validate_gift_to(user, gift_to)
    botconfig.refresh_cache()   # the price may have been changed in the other process (bot / site)
    prices = botconfig.get_buy_prices()
    coins, dna, diamonds = max(0, int(coins)), max(0, int(dna)), max(0, int(diamonds))
    for res, amount in (("coins", coins), ("dna", dna), ("diamonds", diamonds)):
        if amount > 0 and prices[res] <= 0:
            raise GameError(f"{RES_LABEL[res]} الان برای فروش نیست — مقدارش رو صفر کن.")
    from game import globalsale

    globalsale.active_sync()
    price = price_for(coins, dna, diamonds)
    if price <= 0:
        raise GameError("اول مقدار چیزی که می‌خوای بخری رو انتخاب کن.")
    minimum = botconfig.get_buy_min()
    if minimum > 0 and price < minimum:
        raise GameError(
            f"حداقل مبلغ خرید {minimum:,} تومان است. الان سبد تو {price:,} تومانه — "
            f"مقدارِ بیشتری انتخاب کن."
        )
    from game.discounts import custom_product

    # keep only one live draft per user — drop any older unfinished ones
    drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=_OPEN_DRAFT))
    return PurchaseRequest.objects.create(
        user=user, coins=coins, dna=dna, diamonds=diamonds, price_toman=price,
        gift_to=gift_to, status="awaiting_receipt", product=custom_product(coins, dna, diamonds),
        sale_percent=_sale_percent(price, price_for(coins, dna, diamonds, apply_sale=False)),
    )


def create_subscription_pending(user: User, tier: str, gift_to: User | None = None) -> PurchaseRequest:
    """Create an awaiting-receipt request for a 30-day VIP subscription.

    When ``gift_to`` is set, the buyer pays and approval activates the tier on that
    recipient instead (cannot gift yourself).
    """
    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    from game.subscription import SUBSCRIPTION_TIERS
    cfg = SUBSCRIPTION_TIERS.get(tier)
    if not cfg:
        raise GameError("سطح اشتراک نامعتبر است.")
    gift_to = _validate_gift_to(user, gift_to)
    from game.subscription import effective_price, upgrade_quote

    price, list_price, _discount = effective_price(tier)   # a running «تخفیف اشتراک» is honoured here
    sale = _sale_percent(price, list_price)
    # gold for oneself while silver runs = «ارتقا»: the silver days that are left come off the price
    upgrade = upgrade_quote(user) if tier == "gold" and gift_to is None else None
    if upgrade:
        price = upgrade["price"]
    drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=_OPEN_DRAFT))
    return PurchaseRequest.objects.create(
        user=user,
        coins=0,
        dna=0,
        diamonds=0,
        subscription_tier=tier,
        gift_to=gift_to,
        price_toman=price,
        status="awaiting_receipt",
        product=f"vip:{tier}",
        sale_percent=sale,
        upgrade_days=upgrade["used_days"] if upgrade else None,
    )


# ── purchase packs (owner-authored fixed-price bundles) ───────────────────────

def _refresh_pack_cache() -> None:
    """Keep botconfig's cached active-pack count in sync after a pack write, so the menu
    (built in async code) shows/hides the buy button without a DB hit."""
    from game import botconfig

    botconfig.refresh_cache()


def pack_original_price(price_toman: int, discount_percent: int) -> int:
    """The struck-through "before discount" price implied by a final price + discount %.
    Returns the final price itself when there's no discount."""
    d = max(0, min(95, int(discount_percent or 0)))
    if d <= 0:
        return int(price_toman)
    return round(int(price_toman) / (1 - d / 100))


def _pack_to_dict(p, sale=None) -> dict:
    from game import globalsale

    v = globalsale.view(p.price_toman, p.discount_percent, sale=sale)
    return {
        "id": p.id,
        "title": p.title,
        "emoji": p.emoji or "🎁",
        "coins": p.coins,
        "dna": p.dna,
        "diamonds": p.diamonds,
        "price": v["price"],
        "discount": v["discount"],
        "original": v["original"],
        "sale_percent": v["sale_percent"],
        "sale_reason": v["sale_reason"],
        "list_price": v["list_price"], "own_discount": p.discount_percent,   # what the owner set, without a running sale
        "active": p.active,
        "sort_order": p.sort_order,
        "contents": pack_contents_summary(p),
    }


def pack_contents_summary(p) -> str:
    """A one-line «🪙 X · 🧬 Y · 💎 Z» summary of a pack's contents (non-zero only)."""
    parts = []
    for res in ("coins", "dna", "diamonds"):
        amount = getattr(p, res)
        if amount:
            parts.append(f"{RES_EMOJI[res]} {amount:,} {RES_LABEL[res]}")
    return " · ".join(parts) or "—"


def list_active_packs() -> list[dict]:
    """Active packs for the player-facing store, ordered by sort_order then id."""
    from bio_lab.models import PurchasePack
    from game import globalsale

    sale = globalsale.active_sync()
    return [_pack_to_dict(p, sale=sale) for p in PurchasePack.objects.filter(active=True)]


def list_all_packs() -> list[dict]:
    """Every pack (active + inactive) for the admin manager."""
    from bio_lab.models import PurchasePack

    return [_pack_to_dict(p, sale=False) for p in PurchasePack.objects.all()]


def get_pack(pack_id: int) -> dict | None:
    from bio_lab.models import PurchasePack
    from game import globalsale

    p = PurchasePack.objects.filter(id=pack_id).first()
    return _pack_to_dict(p, sale=globalsale.active_sync()) if p else None


def create_pack(title, coins, dna, diamonds, price_toman, discount_percent, emoji="🎁"):
    """Create a pack. Raises GameError on invalid input (empty contents / non-positive
    price). Returns the new pack's dict."""
    from bio_lab.models import PurchasePack

    title = (title or "").strip()[:64]
    if not title:
        raise GameError("عنوان پک نمی‌تونه خالی باشه.")
    coins, dna, diamonds = max(0, int(coins)), max(0, int(dna)), max(0, int(diamonds))
    if coins == 0 and dna == 0 and diamonds == 0:
        raise GameError("پک باید حداقل یکی از طلا / دی‌ان‌ای / الماس رو داشته باشه.")
    price_toman = int(price_toman)
    if price_toman <= 0:
        raise GameError("قیمت پک باید بزرگ‌تر از صفر باشه.")
    discount_percent = max(0, min(95, int(discount_percent or 0)))
    last = PurchasePack.objects.order_by("-sort_order").first()
    sort_order = (last.sort_order + 1) if last else 0
    p = PurchasePack.objects.create(
        title=title, emoji=(emoji or "🎁")[:8], coins=coins, dna=dna, diamonds=diamonds,
        price_toman=price_toman, discount_percent=discount_percent, sort_order=sort_order,
    )
    _refresh_pack_cache()
    return _pack_to_dict(p)


def update_pack(pack_id, title, coins, dna, diamonds, price_toman, discount_percent, emoji="🎁"):
    from bio_lab.models import PurchasePack

    p = PurchasePack.objects.filter(id=pack_id).first()
    if p is None:
        raise GameError("این پک پیدا نشد.")
    title = (title or "").strip()[:64]
    if not title:
        raise GameError("عنوان پک نمی‌تونه خالی باشه.")
    coins, dna, diamonds = max(0, int(coins)), max(0, int(dna)), max(0, int(diamonds))
    if coins == 0 and dna == 0 and diamonds == 0:
        raise GameError("پک باید حداقل یکی از طلا / دی‌ان‌ای / الماس رو داشته باشه.")
    price_toman = int(price_toman)
    if price_toman <= 0:
        raise GameError("قیمت پک باید بزرگ‌تر از صفر باشه.")
    p.title = title
    p.emoji = (emoji or "🎁")[:8]
    p.coins, p.dna, p.diamonds = coins, dna, diamonds
    p.price_toman = price_toman
    p.discount_percent = max(0, min(95, int(discount_percent or 0)))
    p.save(update_fields=["title", "emoji", "coins", "dna", "diamonds",
                          "price_toman", "discount_percent"])
    return _pack_to_dict(p)


def toggle_pack(pack_id: int) -> dict:
    from bio_lab.models import PurchasePack

    p = PurchasePack.objects.filter(id=pack_id).first()
    if p is None:
        raise GameError("این پک پیدا نشد.")
    p.active = not p.active
    p.save(update_fields=["active"])
    _refresh_pack_cache()
    return _pack_to_dict(p)


def delete_pack(pack_id: int) -> bool:
    from bio_lab.models import PurchasePack

    deleted, _ = PurchasePack.objects.filter(id=pack_id).delete()
    _refresh_pack_cache()
    return deleted > 0


def create_pack_pending(user: User, pack_id: int, gift_to: User | None = None) -> PurchaseRequest:
    """Create an awaiting-receipt request for a fixed-price pack. Raises if the player
    is receipt-blocked or the pack is gone/inactive."""
    from bio_lab.models import PurchasePack

    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    gift_to = _validate_gift_to(user, gift_to)
    from game import globalsale

    p = PurchasePack.objects.filter(id=pack_id, active=True).first()
    if p is None:
        raise GameError("این پک دیگه در دسترس نیست.")
    sale = globalsale.active_sync()
    price = globalsale.apply(p.price_toman, sale)
    drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=_OPEN_DRAFT))
    return PurchaseRequest.objects.create(
        user=user, coins=p.coins, dna=p.dna, diamonds=p.diamonds, price_toman=price, gift_to=gift_to,
        status="awaiting_receipt", product=f"pack:{p.id}", sale_percent=_sale_percent(price, p.price_toman),
    )


def create_item_pending(user: User, item_id: int, gift_to: User | None = None) -> PurchaseRequest:
    """An awaiting-receipt request for a real-money shop item («پیشنهاد ویژه» / بسته‌ی ویژه).
    Its contents are snapshotted now; the per-player limit counts orders under review too."""
    import json

    from bio_lab.models import ShopItem, ShopItemPurchase

    if user.receipt_blocked:
        raise GameError("⛔ دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    gift_to = _validate_gift_to(user, gift_to)
    from game import globalsale

    item = ShopItem.objects.filter(id=item_id, is_active=True).first()
    if item is None or not item.price_toman:
        raise GameError("این بسته دیگه در دسترس نیست.")
    cadence = (getattr(item, "offer_cadence", "") or "").strip()

    # Keep an open draft for THIS item so a midnight rotation cannot wipe a player who
    # already started paying (paid at 23:50, photo at 00:30). Never delete before the
    # live-check — that used to erase the draft and then fail with «افر تموم شده».
    existing = (
        PurchaseRequest.objects.filter(user=user, shop_item=item, status__in=_OPEN_DRAFT)
        .order_by("-id")
        .first()
    )
    if existing is not None:
        want_id = gift_to.id if gift_to else None
        if existing.gift_to_id != want_id:
            existing.gift_to = gift_to
            existing.save(update_fields=["gift_to"])
        _follow_hall(existing, user)
        return existing

    if cadence:
        from game import paid_offers

        paid_offers.cleanup_stale_awaiting(user)
        paid_offers.assert_buyable(user, item)
    elif item.is_offer and item.offer_ends_at and item.offer_ends_at <= timezone.now():
        raise GameError("زمان این پیشنهاد ویژه تموم شده.")
    if item.max_per_user:
        bought = ShopItemPurchase.objects.filter(user=user, item=item).values_list("count", flat=True).first() or 0
        waiting = PurchaseRequest.objects.filter(user=user, shop_item=item, status="pending").count()
        if bought + waiting >= item.max_per_user:
            raise GameError(f"این بسته رو هر نفر حداکثر {item.max_per_user} بار می‌تونه بخره و تو سقفت رو زدی"
                            + (" (یکی هم در انتظار تأییده)." if waiting else "."))

    # Drop drafts for OTHER items only — same-item draft already returned above.
    drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=_OPEN_DRAFT).exclude(shop_item=item))

    sale = globalsale.active_sync()
    from game import itemshop
    from game.buildings import main_hall_level

    # what the buyer was shown: gold and DNA at the buyer's own main hall, a gift too
    hall = main_hall_level(user)
    snapshot = {"id": item.id, "title": item.title, "contents": itemshop.contents_for(user, item, hall),
                "full": json.loads(item.contents_json), "hall": hall}
    if cadence:
        from game import paid_offers

        snapshot["period_key"] = paid_offers.period_key(cadence)
    price = globalsale.apply(item.price_toman, sale)
    return PurchaseRequest.objects.create(
        user=user, price_toman=price, status="awaiting_receipt",
        shop_item=item, item_json=json.dumps(snapshot, ensure_ascii=False), gift_to=gift_to,
        product=f"item:{item.id}", sale_percent=_sale_percent(price, item.price_toman),
    )


def _follow_hall(req: PurchaseRequest, user: User) -> None:
    """An open draft was written at the hall of that moment. The store now shows more gold because the
    main hall went up: the order must not stay behind it. (It never goes down.)"""
    import json

    from game import itemshop
    from game.buildings import main_hall_level

    snap, hall = item_snapshot(req) or {}, main_hall_level(user)
    if "full" in snap and hall > int(snap.get("hall") or 0):
        snap.update(contents=itemshop.at_hall(snap["full"], hall), hall=hall)
        req.item_json = json.dumps(snap, ensure_ascii=False)
        req.save(update_fields=["item_json"])


def is_buyer(user: User) -> bool:
    """Has this player ever paid for something (pack, offer, VIP, wallet charge)? The limits that keep
    throwaway accounts from trading are not for them (owner 2027-01-01)."""
    return PurchaseRequest.objects.filter(user_id=user.pk, status="approved", price_toman__gt=0).exists()


def _free_newcomer(user: User) -> bool:
    """Right BEFORE the first purchase is marked approved: open every section of the menu and say whether
    there was anything to lift. The trade limits themselves ask `is_buyer`."""
    from game import bank, story, transfer

    if is_buyer(user):
        return False
    guided = story.guided_step(user) is not None or story.bot_guided_step(user) is not None
    if guided:
        user.coach_seen = [*(user.coach_seen or []), story.SHOW_ALL_KEY]
        user.save(update_fields=["coach_seen"])
    return guided or bank.is_young(user) or transfer.maturity_problem(user) is not None


def item_snapshot(req: PurchaseRequest) -> dict | None:
    import json

    try:
        return json.loads(req.item_json) if req.item_json else None
    except ValueError:
        return None


def cancel_awaiting(user: User) -> bool:
    """Drop the player's open draft (awaiting receipt or awaiting gateway payment).
    Returns True if something was cancelled. Pending-under-review orders are left alone."""
    return drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=_OPEN_DRAFT)) > 0


def attach_receipt(req_id: int, user_id: int, file_id: str) -> PurchaseRequest | None:
    """Bind the uploaded receipt photo to the request and move it to 'pending' review.
    Returns the request, or None if it's gone / not this user's / not awaiting a receipt."""
    req = PurchaseRequest.objects.filter(id=req_id, user_id=user_id).first()
    if req is None or req.status != "awaiting_receipt":
        return None
    req.receipt_file_id = file_id
    req.status = "pending"
    req.payment_method = req.payment_method or "card"
    req.save(update_fields=["receipt_file_id", "status", "payment_method"])
    return req


def zibal_relay_callback_url(pid: int) -> str:
    """Callback registered with Zibal — always the shared starsino relay + pid."""
    base = (os.environ.get("ZIBAL_RELAY_URL") or _DEFAULT_ZIBAL_RELAY).strip()
    if not base:
        base = _DEFAULT_ZIBAL_RELAY
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}pid={int(pid)}"


def public_base_url() -> str:
    """HTTPS origin of THIS game host (result page / mini app), not the merchant domain.

    Order: PUBLIC_BASE_URL → WEBHOOK_URL → ZIBAL_CALLBACK_BASE env → BotConfig
    (legacy). Env is checked first so async callers (and cold cache) never need a
    sync ORM hit when the deploy already set PUBLIC_BASE_URL / WEBHOOK_URL.
    """
    base = (
        (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
        or (os.environ.get("WEBHOOK_URL") or "").strip().rstrip("/")
        or (os.environ.get("ZIBAL_CALLBACK_BASE") or "").strip().rstrip("/")
    )
    if not base:
        from bio_lab.models import BotConfig

        row = BotConfig.objects.filter(id=1).only("zibal_callback_base").first()
        base = ((row.zibal_callback_base if row else "") or "").strip().rstrip("/")
    if not base:
        raise GameError(
            "آدرس عمومی سایت بازی تنظیم نشده "
            "(PUBLIC_BASE_URL یا WEBHOOK_URL)."
        )
    if not base.startswith("http://") and not base.startswith("https://"):
        base = "https://" + base
    return base.rstrip("/")


def checkout_url(pid: int) -> str:
    """Our pre-gateway page (VPN/Iran check) — what Telegram URL buttons open."""
    return f"{public_base_url()}/pay/zibal/go/{int(pid)}/"


def start_zibal(req_id: int, user_id: int | None = None) -> dict:
    """Ask Zibal for a payment track and mark the order awaiting_payment.
    Returns ``{"url": checkout_url, "gateway_url": ..., "track_id": ..., "req_id": ...}``.

    ``url`` is our /pay/zibal/go/ page (VPN check), not the raw Zibal start link.
    HTTP to Zibal is outside the DB lock so a slow gateway never holds a row lock.

    Reuses an unexpired ``zibal_track_id`` instead of requesting a new one — a second
    tap on «پرداخت» must not orphan a track the player may already be paying on.
    """
    from game import zibal as zibal_api

    if not botconfig.zibal_ready():
        raise GameError("درگاه بانکی آنلاین الان فعال نیست.")
    from game import discounts

    discounts.settle(req_id, user_id)

    with transaction.atomic():
        qs = PurchaseRequest.objects.select_for_update().filter(id=req_id)
        if user_id is not None:
            qs = qs.filter(user_id=user_id)
        req = qs.first()
        if req is None:
            raise GameError("این سفارش پیدا نشد.")
        if req.status not in ("awaiting_receipt", "awaiting_payment"):
            raise GameError("این سفارش دیگه قابل پرداخت نیست.")
        if req.price_toman <= 0:
            raise GameError("مبلغ سفارش نامعتبر است.")
        price_toman = int(req.price_toman)
        pid = req.id
        now = timezone.now()
        if (
            req.zibal_track_id
            and req.zibal_expires_at is not None
            and now <= req.zibal_expires_at
        ):
            if req.status != "awaiting_payment" or req.payment_method != "zibal":
                req.status = "awaiting_payment"
                req.payment_method = "zibal"
                req.save(update_fields=["status", "payment_method"])
            track_id = int(req.zibal_track_id)
            gateway = zibal_api.gateway_start_url(track_id)
            return {
                "url": checkout_url(pid),
                "gateway_url": gateway,
                "track_id": track_id,
                "req_id": pid,
                "reused": True,
            }

    merchant = botconfig.get_zibal_merchant()
    callback = zibal_relay_callback_url(pid)
    order_id = zibal_api.game_order_id(pid)
    amount_rial = zibal_api.toman_to_rial(price_toman)
    track_id = zibal_api.request_payment(
        merchant=merchant,
        amount_rial=amount_rial,
        callback_url=callback,
        order_id=order_id,
        description=f"Game #{pid}"[:200],
    )
    expires = timezone.now() + timedelta(minutes=ZIBAL_CHECKOUT_MINUTES)
    with transaction.atomic():
        locked = PurchaseRequest.objects.select_for_update().filter(id=pid).first()
        if locked is None or locked.status not in ("awaiting_receipt", "awaiting_payment"):
            raise GameError("این سفارش دیگه قابل پرداخت نیست.")
        if int(locked.price_toman) != price_toman:   # a discount code landed while Zibal was answering
            raise GameError("مبلغ سفارش همین الان عوض شد؛ دوباره دکمه‌ی پرداخت رو بزن.")
        # Another concurrent start may have just set a fresh track — keep that one.
        if (
            locked.zibal_track_id
            and locked.zibal_expires_at is not None
            and timezone.now() <= locked.zibal_expires_at
            and locked.status == "awaiting_payment"
        ):
            track_id = int(locked.zibal_track_id)
        else:
            locked.zibal_track_id = track_id
            locked.zibal_expires_at = expires
            locked.payment_method = "zibal"
            locked.status = "awaiting_payment"
            locked.save(update_fields=[
                "zibal_track_id", "zibal_expires_at", "payment_method", "status",
            ])
    gateway = zibal_api.gateway_start_url(track_id)
    return {
        "url": checkout_url(pid),
        "gateway_url": gateway,
        "track_id": track_id,
        "req_id": pid,
        "reused": False,
    }


def player_approved_html(res: dict, *, ref: str = "", method: str = "zibal") -> str:
    """Player-facing HTML after an auto/manual approve (escaped)."""
    import html as _html

    from game.emoji import get_emoji

    gift_lab = _html.escape(str(res.get("gift_to_lab") or res.get("gift_to_id") or ""))
    is_gift = bool(res.get("gift_to_id"))
    bits = []
    if res.get("subscription_tier"):
        from game.subscription import SUBSCRIPTION_TIERS

        sub = SUBSCRIPTION_TIERS.get(res["subscription_tier"])
        name = sub["name"] if sub else res["subscription_tier"]
        badge = sub["badge"] if sub else get_emoji("star")
        if is_gift:
            bits.append(
                f"{badge} <b>{_html.escape(str(name))} (۳۰ روزه)</b> به‌عنوان هدیه برای "
                f"<b>{gift_lab}</b> فعال شد! 🎉"
            )
        else:
            bits.append(f"{badge} <b>{_html.escape(str(name))}</b> فعال شد! 🎉\n<code>{res['sub_days']}</code> روز طلایی داری؛ نقره‌ایت با همین عوض شد."
                        if res.get("sub_days") else f"{badge} <b>{_html.escape(str(name))} (۳۰ روزه)</b> فعال شد! 🎉")
    if res.get("coins"):
        bits.append(f"{int(res['coins']):,} {get_emoji('coin')}")
    if res.get("dna"):
        bits.append(f"{int(res['dna']):,} {get_emoji('dna')}")
    if res.get("diamonds"):
        bits.append(f"{int(res['diamonds']):,} {get_emoji('diamond')}")

    if res.get("item"):
        stash = []
        if res.get("chests"):
            stash.append("جعبه‌ها")
        if res.get("picks"):
            stash.append("بلیت انتخاب هیولا")
        note = (
            f"\n\n<i>{' و '.join(stash)} توی «انبار»ت ذخیره شدن — همین الان باز کن یا بعداً از انبار.</i>"
            if stash and not is_gift else ""
        )
        notes = res.get("notes") or []
        if is_gift:
            body = (
                f"{get_emoji('confirm')} <b>خریدت تأیید شد!</b>\n"
                f"{get_emoji('gift')} <b>{_html.escape(str(res['item']))}</b> "
                f"به‌عنوان هدیه برای <b>{gift_lab}</b> ارسال شد!\n"
                + "\n".join(f"• {_html.escape(str(n))}" for n in notes)
            )
        else:
            body = (
                f"{get_emoji('confirm')} <b>خریدت تأیید شد!</b>\n"
                f"{get_emoji('gift')} <b>{_html.escape(str(res['item']))}</b>\n"
                + "\n".join(f"• {_html.escape(str(n))}" for n in notes)
                + note
            )
    elif res.get("subscription_tier"):
        body = (
            f"{get_emoji('confirm')} <b>خریدت تأیید شد!</b>\n"
            f"{get_emoji('gift')} " + "\n".join(bits)
        )
    elif is_gift:
        body = (
            f"{get_emoji('confirm')} <b>خریدت تأیید شد!</b>\n"
            f"{get_emoji('gift')} برای <b>{gift_lab}</b> ارسال شد: "
            + (" · ".join(bits) if bits else "—")
        )
    else:
        body = (
            f"{get_emoji('confirm')} <b>خریدت تأیید شد!</b>\n"
            f"{get_emoji('gift')} به حسابت اضافه شد: " + (" · ".join(bits) if bits else "—")
        )

    if res.get("freed"):
        body += "\n\n🔓 محدودیت‌های تازه‌واردها برات برداشته شد: انتقال، بانک و همه‌ی بخش‌ها باز شدن."

    extras = [f"سفارش <code>#{int(res.get('req_id') or 0)}</code>"]
    if ref:
        extras.append(f"پیگیری: <code>{_html.escape(str(ref))}</code>")
    if method == "zibal":
        extras.append("پرداخت از درگاه بانکی")
    elif method == "credit":
        extras.append("پرداخت از کیف پول")
    return body + "\n" + " · ".join(extras)


def buyer_label_html(res: dict) -> str:
    """``@username`` when known, else numeric id — safe for HTML parse_mode."""
    import html as _html

    uid = int(res.get("user_id") or 0)
    uname = str(res.get("username") or "").strip().lstrip("@")
    if uname:
        return f"@{_html.escape(uname)} (<code>{uid}</code>)"
    return f"<code>{uid}</code>"


def ops_approved_html(res: dict, *, ref: str = "", method: str = "zibal", card_masked: str = "") -> str:
    """Ops / buy-channel status line after approve (escaped)."""
    import html as _html

    from game import origin

    if method == "zibal":
        method_label = "درگاه زیبال"
    elif method == "credit":
        method_label = "کیف پول"
    else:
        method_label = "کارت‌به‌کارت"
    lines = [
        f"🛍️ <b>خرید تأیید شد</b> — {method_label}",
        f"👤 کاربر: {buyer_label_html(res)}",
        f"🛒 {_html.escape(str(res.get('summary') or '—'))}",
        f"💰 مبلغ: <b>{int(res.get('price') or 0):,}</b> تومان",
    ]
    if res.get("code"):
        lines.append(f"🏷 کد تخفیف: <code>{_html.escape(res['code'])}</code> ({int(res['code_off']):,} تومان)")
    if res.get("req_id"):
        lines.append(f"🧾 سفارش: <code>#{int(res['req_id'])}</code>")
    came = origin.report_html(int(res.get("user_id") or 0))
    if came:
        lines.append(came)
    if ref:
        lines.append(f"🔖 پیگیری: <code>{_html.escape(str(ref))}</code>")
    if card_masked:
        lines.append(f"💳 کارت: <code>{_html.escape(str(card_masked))}</code>")
    lines.append("✅ وضعیت: واریز شد")
    return "\n".join(lines)


def announce_purchase_approved(
    res: dict,
    *,
    ref: str = "",
    method: str = "zibal",
    card_masked: str = "",
) -> None:
    """Notify player + owner + ops purchases topic + buy channel.

    Immediate best-effort via ``tg_notify`` (web process), then a durable
    ``purchase_approved`` outbox row so the bot retries anything that failed
    (and always delivers the keyboard-bearing player DM).
    """
    from config import OWNER_TELEGRAM_ID
    from game import outbox, ops_hub, tg_notify

    try:
        botconfig.refresh_cache()
    except Exception:
        pass

    player_text = player_approved_html(res, ref=ref, method=method)
    ops_text = ops_approved_html(res, ref=ref, method=method, card_masked=card_masked)
    user_id = int(res.get("user_id") or 0)
    gift_to_id = int(res.get("gift_to_id") or 0)

    # Player DM always goes through the bot outbox (inline keyboard for chests/picks).
    # Owner / ops / buy-channel: try immediately from web, bot retries whatever fails.
    owner_ok = False
    ops_ok = False
    channel_ok = False
    try:
        if OWNER_TELEGRAM_ID:
            owner_ok = tg_notify.send_html(int(OWNER_TELEGRAM_ID), ops_text)
    except Exception:
        log.exception("purchase approved owner notify failed")
    try:
        target = ops_hub.dest("purchases")
        if target:
            chat_id, thread_id = target
            ops_ok = tg_notify.send_html(chat_id, ops_text, message_thread_id=thread_id)
    except Exception:
        log.exception("purchase approved ops notify failed")
    try:
        channel_id = botconfig.get_buy_channel_id()
        if channel_id:
            channel_ok = tg_notify.send_html(int(channel_id), ops_text)
    except Exception:
        log.exception("purchase approved buy-channel notify failed")

    # Gift recipient: separate DM (best-effort now + durable outbox as mail-style dm).
    if gift_to_id:
        import html as _html
        from bio_lab.repository import lab_plain
        from game.emoji import get_emoji

        buyer_lab = lab_plain(User.objects.filter(id=user_id).first()) if user_id else "یک دوست"
        gift_title = "هدیه گرفتی!"
        if res.get("subscription_tier"):
            from game.subscription import SUBSCRIPTION_TIERS

            sub = SUBSCRIPTION_TIERS.get(res["subscription_tier"]) or {}
            badge = sub.get("badge") or get_emoji("star")
            name = sub.get("name") or res["subscription_tier"]
            gift_body = f"{badge} {name} (۳۰ روزه) از طرف {buyer_lab} برات فعال شد."
        elif res.get("item"):
            gift_body = f"«{res['item']}» از طرف {buyer_lab} برات اومد."
            for n in (res.get("notes") or [])[:6]:
                gift_body += f"\n• {n}"
        else:
            bits = []
            if res.get("coins"):
                bits.append(f"{int(res['coins']):,} طلا")
            if res.get("dna"):
                bits.append(f"{int(res['dna']):,} دی‌ان‌ای")
            if res.get("diamonds"):
                bits.append(f"{int(res['diamonds']):,} الماس")
            gift_body = (
                f"از طرف {buyer_lab}: " + (" · ".join(bits) if bits else "هدیه خرید")
            )
        try:
            tg_notify.send_html(
                gift_to_id,
                f"{get_emoji('gift')} <b>{_html.escape(gift_title)}</b>\n"
                f"{_html.escape(gift_body)}",
            )
        except Exception:
            log.exception("gift recipient notify failed")
        try:
            outbox.push("dm", {
                "user_id": gift_to_id,
                "title": gift_title,
                "body": gift_body,
            })
        except Exception:
            log.exception("gift recipient outbox failed")

    try:
        outbox.push("purchase_approved", {
            "user_id": user_id,
            "req_id": int(res.get("req_id") or 0),
            "player_text": player_text,
            "ops_text": ops_text,
            "chests": bool(res.get("chests")),
            "picks": int(res.get("picks") or 0),
            "pick_label": res.get("pick_label") or "",
            "pick_rarity": res.get("pick_rarity") or "mythic",
            "wheel": res.get("wheel") or "",
            "item": bool(res.get("item")),
            "need_user": True,
            "need_owner": not owner_ok,
            "need_ops": not ops_ok,
            "need_channel": not channel_ok,
        })
    except Exception:
        log.exception("purchase approved outbox push failed req=%s", res.get("req_id"))


def _apply_verified_credit(
    *,
    user_id: int,
    paid_rial: int,
    track_id: int,
    req_id: int | None,
    req: PurchaseRequest | None,
    reason: str,
) -> dict:
    """Park a verified Zibal payment as store credit (toman)."""
    from game import store_credit, zibal as zibal_api

    amount_toman = zibal_api.rial_to_toman(paid_rial)
    if amount_toman <= 0:
        return {
            "ok": False, "status": "mismatch", "req": req, "retry": False,
            "message": "مبلغ پرداخت نامعتبر بود.",
        }
    try:
        res = store_credit.credit_from_zibal(
            user_id, amount_toman, track_id=track_id, req_id=req_id,
        )
    except GameError as exc:
        log.exception("store credit failed track=%s: %s", track_id, exc)
        return {
            "ok": False, "status": "retry", "req": req, "retry": True,
            "message": "چند لحظه بعد دوباره همین صفحه را باز کنید.",
        }
    bal = int(res.get("balance") or 0)
    log.info(
        "zibal → store credit reason=%s track=%s amount=%s balance=%s new=%s",
        reason, track_id, amount_toman, bal, res.get("credited"),
    )
    return {
        "ok": True,
        "status": "credited",
        "req": req,
        "retry": False,
        "amount_toman": amount_toman,
        "balance": bal,
        "message": (
            f"پرداخت تأیید شد و {amount_toman:,} تومان به کیف پولت اضافه شد "
            f"(موجودی کیف پول: {bal:,} تومان). "
            "دفعهٔ بعد از صفحهٔ پرداخت می‌تونی از کیف پولت خرید کنی."
        ),
    }


def _credit_orphan_zibal(
    *,
    req: PurchaseRequest,
    track_id: int,
    order_id: str | None,
    pid: int,
) -> dict:
    """Verify a paid track that doesn't match the stored one; credit the wallet."""
    from game import zibal as zibal_api

    # orderId (if present) must already have passed the GAME-/pid checks above.
    try:
        merchant = botconfig.get_zibal_merchant()
        verified = zibal_api.verify_payment(merchant=merchant, track_id=int(track_id))
    except GameError:
        return {
            "ok": False, "status": "retry", "req": req, "retry": True,
            "message": "چند لحظه بعد دوباره همین صفحه را باز کنید.",
        }
    if not zibal_api.verify_ok(verified):
        return {
            "ok": False, "status": "mismatch", "req": req, "retry": False,
            "message": "شناسه پرداخت با سفارش هم‌خوانی ندارد.",
        }
    verified_order = str(verified.get("orderId") or "").strip()
    expected_order = zibal_api.game_order_id(pid)
    if verified_order and verified_order != expected_order:
        log.error(
            "zibal orphan orderId mismatch pid=%s track=%s got=%s",
            pid, track_id, verified_order,
        )
        return {
            "ok": False, "status": "mismatch", "req": req, "retry": False,
            "message": "شماره سفارش با پرداخت هم‌خوانی ندارد.",
        }
    if order_id is None and not verified_order:
        # Refuse to credit without a proven GAME- order binding.
        return {
            "ok": False, "status": "mismatch", "req": req, "retry": False,
            "message": "شناسه پرداخت با سفارش هم‌خوانی ندارد.",
        }
    paid_rial = int(verified.get("amount") or 0)
    return _apply_verified_credit(
        user_id=req.user_id,
        paid_rial=paid_rial,
        track_id=int(track_id),
        req_id=req.id,
        req=req,
        reason="track_mismatch",
    )


def handle_zibal_callback(
    *,
    pid: int,
    success: int,
    track_id: int | None,
    order_id: str | None = None,
) -> dict:
    """Process Zibal's browser redirect (via starsino relay). Idempotent.

    Returns a dict for the result page:
      ok, status (approved/failed/mismatch/retry/expired/credited), req, message, retry
    """
    from game import zibal as zibal_api

    # Foreign / non-GAME order ids never touch verify.
    if order_id is not None and str(order_id).strip():
        parsed = zibal_api.parse_game_order_id(order_id)
        if parsed is None:
            log.warning("zibal reject non-GAME orderId=%s pid=%s", order_id, pid)
            return {
                "ok": False, "status": "mismatch", "req": None, "retry": False,
                "message": "این پرداخت متعلق به این بازی نیست.",
            }
        if parsed != int(pid):
            log.warning("zibal orderId/pid mismatch orderId=%s pid=%s", order_id, pid)
            return {
                "ok": False, "status": "mismatch", "req": None, "retry": False,
                "message": "شماره سفارش با پرداخت هم‌خوانی ندارد.",
            }

    req = PurchaseRequest.objects.filter(id=pid).first()
    if req is None:
        log.error("zibal callback for a missing order pid=%s track=%s success=%s: verify + credit by hand", pid, track_id, success)
        return {
            "ok": False, "status": "mismatch", "req": None, "retry": False,
            "message": "سفارش پیدا نشد.",
        }

    track_matches = (
        track_id is not None
        and req.zibal_track_id is not None
        and int(track_id) == int(req.zibal_track_id)
    )
    # a second payment on an order that is already paid is not the same one: it goes to the wallet below
    if req.status == "approved" and (track_matches or track_id is None or int(success) != 1):
        return {
            "ok": True, "status": "approved", "req": req, "retry": False,
            "message": "پرداخت قبلاً تأیید شده و موجودی واریز شده است.",
        }
    if not track_matches:
        log.warning(
            "zibal track mismatch pid=%s got=%s expected=%s",
            pid, track_id, req.zibal_track_id,
        )
        if int(success) == 1 and track_id is not None:
            return _credit_orphan_zibal(
                req=req, track_id=int(track_id), order_id=order_id, pid=pid,
            )
        return {
            "ok": False, "status": "mismatch", "req": req, "retry": False,
            "message": "شناسه پرداخت با سفارش هم‌خوانی ندارد.",
        }

    if int(success) != 1:
        if req.status not in ("approved", "pending", "rejected"):
            PurchaseRequest.objects.filter(id=req.id).exclude(
                status__in=("approved", "pending", "rejected"),
            ).update(status="failed")
            req.status = "failed"
        return {
            "ok": False, "status": "failed", "req": req, "retry": False,
            "message": (
                "پرداخت انجام نشد یا توسط شما لغو شد. "
                "اگر مبلغ از حسابتان کسر شده، تا ۷۲ ساعت آینده به حسابتان برمی‌گردد."
            ),
        }

    # Only pending (awaiting_payment) may buy the order. One that was replaced or cancelled while the
    # player sat on the bank page, or is already under review, still got real money: the wallet takes it.
    if req.status != "awaiting_payment":
        return _credit_orphan_zibal(req=req, track_id=int(track_id), order_id=order_id, pid=pid)

    now = timezone.now()
    if req.zibal_expires_at is not None and now > req.zibal_expires_at + ZIBAL_VERIFY_GRACE:
        return {
            "ok": False, "status": "expired", "req": req, "retry": False,
            "message": (
                "مهلت تأیید این پرداخت تمام شده. "
                "اگر مبلغ کسر شده، زیبال آن را خودکار برمی‌گرداند."
            ),
        }

    try:
        merchant = botconfig.get_zibal_merchant()
        verified = zibal_api.verify_payment(merchant=merchant, track_id=int(track_id))
    except GameError:
        # Network blip — do NOT mark failed; player reloads the same page.
        return {
            "ok": False, "status": "retry", "req": req, "retry": True,
            "message": "چند لحظه بعد دوباره همین صفحه را باز کنید.",
        }

    if not zibal_api.verify_ok(verified):
        log.warning("zibal verify rejected pid=%s result=%s", pid, verified.get("result"))
        if req.status not in ("approved", "pending", "rejected"):
            PurchaseRequest.objects.filter(id=req.id).exclude(
                status__in=("approved", "pending", "rejected"),
            ).update(status="failed")
            req.status = "failed"
        return {
            "ok": False, "status": "failed", "req": req, "retry": False,
            "message": (
                "تأیید پرداخت ناموفق بود. "
                "اگر مبلغ کسر شده، تا ۷۲ ساعت آینده به حسابتان برمی‌گردد."
            ),
        }

    expected_rial = zibal_api.toman_to_rial(req.price_toman)
    paid_rial = int(verified.get("amount") or 0)
    if paid_rial != expected_rial:
        log.error(
            "zibal amount mismatch pid=%s paid=%s expected=%s",
            pid, paid_rial, expected_rial,
        )
        # Money was taken — park it as store credit instead of silently losing it.
        return _apply_verified_credit(
            user_id=req.user_id,
            paid_rial=paid_rial,
            track_id=int(track_id),
            req_id=req.id,
            req=req,
            reason="amount",
        )

    expected_order = zibal_api.game_order_id(req.id)
    verified_order = str(verified.get("orderId") or "").strip()
    if verified_order and verified_order != expected_order:
        log.error("zibal verify orderId mismatch pid=%s got=%s", pid, verified_order)
        return {
            "ok": False, "status": "mismatch", "req": req, "retry": False,
            "message": "شماره سفارش با پرداخت هم‌خوانی ندارد.",
        }

    ref = str(verified.get("refNumber") or "")
    card = str(verified.get("cardNumber") or verified.get("cardMasked") or "")
    approve_res = None
    with transaction.atomic():
        locked = PurchaseRequest.objects.select_for_update().filter(id=req.id).first()
        if locked is None:
            return {
                "ok": False, "status": "mismatch", "req": None, "retry": False,
                "message": "سفارش پیدا نشد.",
            }
        if locked.status == "approved":
            return {
                "ok": True, "status": "approved", "req": locked, "retry": False,
                "message": "پرداخت قبلاً تأیید شده و موجودی واریز شده است.",
            }
        if locked.status != "awaiting_payment":
            return {
                "ok": False, "status": "mismatch", "req": locked, "retry": False,
                "message": "این سفارش دیگر در انتظار پرداخت نیست.",
            }
        locked.zibal_ref_number = ref[:64]
        locked.zibal_card_masked = card[:32]
        locked.payment_method = "zibal"
        locked.status = "pending"
        locked.save(update_fields=[
            "zibal_ref_number", "zibal_card_masked", "payment_method", "status",
        ])
        try:
            approve_res = approve(locked.id)
        except GameError as exc:
            locked.refresh_from_db()
            if locked.status == "approved":
                return {
                    "ok": True, "status": "approved", "req": locked, "retry": False,
                    "message": "پرداخت با موفقیت انجام شد و موجودی واریز شد.",
                }
            log.exception("zibal approve failed pid=%s: %s", pid, exc)
            return {
                "ok": False, "status": "retry", "req": locked, "retry": True,
                "message": "چند لحظه بعد دوباره همین صفحه را باز کنید.",
            }
        locked.refresh_from_db()

    if approve_res and locked.status == "approved":
        # Outside the DB txn: Telegram / outbox must not roll back the credit.
        try:
            announce_purchase_approved(
                approve_res, ref=ref, method="zibal", card_masked=card,
            )
        except Exception:
            log.exception("zibal announce failed pid=%s", pid)

    return {
        "ok": True, "status": "approved", "req": locked, "retry": False,
        "message": "پرداخت با موفقیت انجام شد و موجودی واریز شد.",
        "ref": ref,
        "card": card,
    }


@transaction.atomic
def approve(req_id: int) -> dict:
    """Credit the requested resources and mark the request approved. Idempotent-safe:
    a request that isn't 'pending' any more is reported, not double-granted."""
    req = PurchaseRequest.objects.select_for_update().filter(id=req_id).first()
    if req is None:
        raise GameError("این درخواست پیدا نشد.")
    if req.status != "pending":
        raise GameError(f"این درخواست قبلاً رسیدگی شده (وضعیت: {req.status}).")
    user = User.objects.select_for_update().get(id=req.user_id)
    gift_to = None
    gift_to_id = getattr(req, "gift_to_id", None)
    if gift_to_id:
        gift_to = User.objects.select_for_update().get(id=gift_to_id)
    # Buyer pays; contents / resources / VIP go to the giftee when set.
    beneficiary = gift_to or user
    sub_days = 0
    if req.subscription_tier:
        from game.subscription import activate_subscription, activate_upgrade

        if req.upgrade_days is not None and gift_to is None:
            sub_days = activate_upgrade(beneficiary, req.upgrade_days)
        else:
            activate_subscription(beneficiary, req.subscription_tier, days=30)
    notes, chests, picks, refund_note, wheel = [], False, 0, "", ""
    snap = item_snapshot(req)
    if snap:
        from bio_lab.models import ShopItemPurchase
        from game import itemshop

        contents = snap["contents"] or []
        if any(c.get("type") == "skin" for c in contents):
            from game import skin_sales

            kept = skin_sales.refund_duplicates(req, beneficiary, contents)
            if len(kept) != len(contents):
                refund_note = "این اسکین رو از قبل داشت؛ مبلغ به کیف پول خریدار برگشت"
            contents = kept
        for c in contents:
            if c.get("type") == "credit":
                from game import store_credit

                store_credit.topup(user.id, int(c["amount"]), req.id)
                wheel = c.get("key") or ""
        contents = [c for c in contents if c.get("type") != "credit"]
        notes = itemshop.grant_contents(beneficiary, contents, ref=snap.get("id"))
        if wheel:
            notes.append(f"{int(req.price_toman):,} تومان به کیف پولت اضافه شد")
        # only THIS pack — never bleed prior warehouse tickets into the confirm buttons
        chests = any(c.get("type") == "chest" for c in contents)
        picks = sum(
            max(1, int(c.get("count", 1)))
            for c in contents
            if c.get("type") == "creature_pick"
        )
        if refund_note:
            notes.append(refund_note)
        if req.shop_item_id:
            # Purchase limit / deal cadence stays on the buyer (who paid).
            row, _ = ShopItemPurchase.objects.select_for_update().get_or_create(user=user, item_id=req.shop_item_id)
            row.count += 1
            row.save(update_fields=["count"])
            item = req.shop_item
            if item is not None and getattr(item, "offer_cadence", ""):
                from game import paid_offers

                paid_offers.record_purchase(
                    user, item, period_key_override=(snap or {}).get("period_key"),
                )
    beneficiary.coins += req.coins
    beneficiary.dna_fragments += req.dna
    beneficiary.diamonds += req.diamonds
    beneficiary.save(update_fields=["coins", "dna_fragments", "diamonds"])
    freed = int(req.price_toman or 0) > 0 and _free_newcomer(user)
    req.status = "approved"
    req.reviewed_at = timezone.now()
    req.save(update_fields=["status", "reviewed_at"])
    from game.ledger import record_gain

    record_gain(beneficiary, "purchase", coins=req.coins, dna=req.dna, diamonds=req.diamonds)
    try:
        from game import referral

        with transaction.atomic():   # a savepoint: a commission hiccup never undoes the purchase
            if req.payment_method != "wallet":   # its commission was paid when the wallet was filled
                referral.on_purchase_approved(user, int(req.price_toman or 0))
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("referral commission failed for request %s", req.id)
    pick_label, pick_rarity = None, None
    if picks and snap and gift_to is None:
        from game import creature_pick as _cpick

        pick_label = _cpick.pick_button_text(user, count=picks)
        # rarity of THIS pack's pick component (not leftover tickets of another rarity)
        for c in snap["contents"] or []:
            if c.get("type") == "creature_pick":
                pick_rarity = c.get("rarity") or "mythic"
                break
    from bio_lab.repository import lab_plain

    return {
        "req_id": req.id,
        "user_id": user.id,
        "username": (user.username or "").strip().lstrip("@"),
        "coins": req.coins,
        "dna": req.dna,
        "diamonds": req.diamonds,
        "subscription_tier": req.subscription_tier, "sub_days": sub_days,
        "gift_to_id": gift_to.id if gift_to else None,
        "gift_to_lab": lab_plain(gift_to) if gift_to else "",
        "price": req.price_toman, "code": req.discount_code, "code_off": req.discount_off,
        "channel_chat_id": req.channel_chat_id,
        "channel_message_id": req.channel_message_id,
        "item": snap["title"] if snap else None, "notes": notes,
        # Warehouse open buttons only for self-buy — giftee gets a separate DM.
        "chests": chests if gift_to is None else False,
        "picks": picks if gift_to is None else 0,
        "pick_label": pick_label,
        "pick_rarity": pick_rarity,
        "freed": freed,   # the newcomer limits were lifted by this purchase
        "wheel": wheel,   # «شارژ کیف پول»: the exclusive the player is on the way to
        "summary": request_summary(req),
    }


def pay_with_store_credit(req_id: int, user_id: int | None = None) -> dict:
    """Fulfill an open order by spending ``User.store_credit_toman`` (full price only)."""
    from game import discounts

    discounts.settle(req_id, user_id)
    return _pay_with_store_credit(req_id, user_id)


@transaction.atomic
def _pay_with_store_credit(req_id: int, user_id: int | None) -> dict:
    from game import store_credit

    qs = PurchaseRequest.objects.select_for_update().filter(id=req_id)
    if user_id is not None:
        qs = qs.filter(user_id=user_id)
    req = qs.first()
    if req is None:
        raise GameError("این سفارش پیدا نشد.")
    if req.status not in _OPEN_DRAFT:
        raise GameError("این سفارش دیگه قابل پرداخت نیست.")
    price = int(req.price_toman or 0)
    if price <= 0:
        raise GameError("مبلغ سفارش نامعتبر است.")
    if is_topup(req):
        raise GameError("کیف پول رو نمی‌شه با خودش شارژ کرد.")
    store_credit.spend_credit(req.user_id, price, req_id=req.id)
    # «wallet»: money the player had put in themselves. It was counted as a sale then, so the sales
    # sums (REAL_SALES) and the invite commission leave this order out. The owner's own charges too: a gift is no sale.
    req.payment_method = "wallet" if StoreCreditLedger.objects.filter(
        user_id=req.user_id, reason__in=("topup", "admin_adjust"), amount_toman__gt=0).exists() else "credit"
    req.status = "pending"
    req.save(update_fields=["payment_method", "status"])
    return approve(req.id)


@transaction.atomic
def reject(req_id: int) -> dict:
    req = PurchaseRequest.objects.select_for_update().filter(id=req_id).first()
    if req is None:
        raise GameError("این درخواست پیدا نشد.")
    if req.status != "pending":
        raise GameError(f"این درخواست قبلاً رسیدگی شده (وضعیت: {req.status}).")
    req.status = "rejected"
    req.reviewed_at = timezone.now()
    req.save(update_fields=["status", "reviewed_at"])
    uname = ""
    try:
        uname = (User.objects.filter(id=req.user_id).values_list("username", flat=True).first() or "")
    except Exception:
        pass
    return {
        "user_id": req.user_id,
        "username": str(uname or "").strip().lstrip("@"),
        "price": req.price_toman,
        "coins": req.coins,
        "dna": req.dna,
        "diamonds": req.diamonds,
        "subscription_tier": req.subscription_tier,
        "channel_chat_id": req.channel_chat_id,
        "channel_message_id": req.channel_message_id,
        "summary": request_summary(req),
    }


def set_channel_message(req_id: int, chat_id: int, message_id: int) -> None:
    """Remember the purchase-report message posted to the channel so approve/reject can
    edit it to reflect the final status."""
    PurchaseRequest.objects.filter(id=req_id).update(
        channel_chat_id=chat_id, channel_message_id=message_id
    )


def set_receipt_block(user_id: int, blocked: bool) -> User:
    user = User.objects.filter(id=user_id).first()
    if user is None:
        raise GameError("این کاربر پیدا نشد.")
    user.receipt_blocked = blocked
    user.save(update_fields=["receipt_blocked"])
    return user


def daily_purchase_report(day) -> dict:
    """Build the owner's daily sales report for a single local (Tehran) calendar day.

    Only APPROVED purchases count — a sale is "made" the moment the owner approves the
    receipt, so we key off ``reviewed_at`` (the approval time), and rejected / pending /
    still-awaiting-receipt requests are deliberately excluded. Returns fully pre-rendered
    rows + aggregates so the async handler never touches the DB while formatting.

    ``day`` is a ``datetime.date`` in the game timezone.
    """
    import html as _html

    from bio_lab.repository import display_name

    qs = (
        PurchaseRequest.objects.filter(status="approved", reviewed_at__date=day)
        .select_related("user")
        .order_by("reviewed_at")
    )
    rows: list[dict] = []
    total_toman = 0
    sub_counts: dict[str, int] = {}
    res_totals = {"coins": 0, "dna": 0, "diamonds": 0}
    for req in qs:
        total_toman += req.price_toman or 0
        if req.subscription_tier:
            sub_counts[req.subscription_tier] = sub_counts.get(req.subscription_tier, 0) + 1
        elif req.item_json:
            pass   # a pack: counted in the total, its contents are in the row summary
        else:
            res_totals["coins"] += req.coins
            res_totals["dna"] += req.dna
            res_totals["diamonds"] += req.diamonds
        local_dt = timezone.localtime(req.reviewed_at) if req.reviewed_at else None
        rows.append(
            {
                "time": local_dt.strftime("%H:%M") if local_dt else "—",
                "name": _html.escape(display_name(req.user)),
                "user_id": req.user_id,
                "summary": request_summary(req),
                "price": req.price_toman or 0,
                "is_sub": bool(req.subscription_tier),
            }
        )
    return {
        "day": day,
        "count": len(rows),
        "total_toman": total_toman,
        "sub_counts": sub_counts,
        "res_totals": res_totals,
        "rows": rows,
    }


def request_summary(req: PurchaseRequest) -> str:
    """A one-line-per-resource summary of what a request buys (only non-zero items)."""
    snap = item_snapshot(req)
    if snap:
        from game import itemshop

        if is_topup(req):
            return f"💳 {snap['title']}"
        if any(c.get("type") == "skin" for c in snap["contents"]):   # the title already says it all
            return f"🎭 {snap['title']}"
        return f"🎁 {snap['title']}: {itemshop.content_summary(snap['contents'])}"
    if getattr(req, "subscription_tier", None):
        from game.subscription import SUBSCRIPTION_TIERS
        from bio_lab.repository import lab_plain

        sub = SUBSCRIPTION_TIERS.get(req.subscription_tier)
        name = sub["name"] if sub else req.subscription_tier
        badge = sub["badge"] if sub else "⭐"
        base = f"{badge} {'ارتقا از نقره‌ای به طلایی' if getattr(req, 'upgrade_days', None) is not None else name} (۳۰ روزه)"
        if getattr(req, "gift_to_id", None):
            return f"{base} · هدیه برای {lab_plain(req.gift_to)}"
        return base
    parts = []
    for res in ("coins", "dna", "diamonds"):
        amount = getattr(req, res if res != "coins" else "coins")
        if amount:
            parts.append(f"{RES_EMOJI[res]} {amount:,} {RES_LABEL[res]}")
    return " · ".join(parts) or "—"


def payment_choice_html(req: PurchaseRequest, *, store_credit: int = 0) -> str:
    """Order summary for the method-picker screen (gateway first, card second).

    ``store_credit`` is only shown when > 0 — keep it off the main menu.
    """
    import html as _html

    from game.discounts import price_html

    summary = _html.escape(request_summary(req))
    zibal_on = botconfig.zibal_ready()
    card_on = bool(botconfig.get_buy_card()[0])
    credit = max(0, int(store_credit or 0))
    lines = [
        "🧾 <b>پرداخت سفارش</b>",
        "",
        f"سفارش تو: {summary}",
        price_html(req),
    ]
    if credit > 0:
        lines.append(f"🎫 کیف پول: <b>{credit:,} تومان</b>")
    lines.append("")
    if credit >= int(req.price_toman or 0) > 0:
        lines.append("می‌تونی همین سفارش رو از کیف پولت پرداخت کنی.")
    elif zibal_on and card_on:
        lines.append(
            "با دکمهٔ درگاه مستقیم پرداخت کن — "
            "<b>درگاه آنلاین پیشنهادی و سریع‌تره</b> "
            "(یا کارت‌به‌کارت):"
        )
    elif zibal_on:
        lines.append("با دکمهٔ زیر مستقیم وارد درگاه بانکی شو؛ بعد از پرداخت موجودی خودکار واریز می‌شه.")
    else:
        lines.append("با دکمهٔ زیر مشخصات کارت‌به‌کارت رو ببین و بعد از واریز، عکس رسید رو بفرست.")
    return "\n".join(lines)


def receipt_instructions_html(req: PurchaseRequest, card: str = "", holder: str = "") -> str:
    """HTML body for the card-to-card path only (after the player picks that method)."""
    import html as _html

    if not card:
        card, holder = botconfig.get_buy_card()
    from game.discounts import price_html

    summary = _html.escape(request_summary(req))
    lines = [
        "🏦 <b>پرداخت کارت‌به‌کارت</b>",
        "",
        f"سفارش تو: {summary}",
        price_html(req),
        "",
        "💳 <b>مبلغ رو به این کارت واریز کن:</b>",
        f"<code>{_html.escape(card)}</code>",
    ]
    if holder:
        lines.append(f"به نام: <b>{_html.escape(holder)}</b>")
    lines += [
        "",
        "📸 بعد از واریز، <b>عکس رسید</b> رو همین‌جا بفرست تا برای تأیید ارسال بشه.",
        "<i>پس از تأیید توسط پشتیبانی، موجودی بلافاصله به حسابت اضافه می‌شه.</i>",
    ]
    return "\n".join(lines)


def deliver_receipt_card(user_id: int, req: PurchaseRequest) -> bool:
    """Send the card DM right now from the web process; also queue the bot outbox
    as a durable backup (with keyboard). Returns True if the immediate send worked."""
    from game import outbox, tg_notify

    botconfig.refresh_cache()
    card, holder = botconfig.get_buy_card()
    sent = False
    if card:
        sent = tg_notify.send_html(int(user_id), receipt_instructions_html(req, card, holder))
    try:
        outbox.push("purchase_card", {"user_id": int(user_id), "req_id": int(req.id)})
    except Exception:  # noqa: BLE001 — order already saved; player still has the Mini sheet
        pass
    return sent

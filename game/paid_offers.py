"""Rotating real-money deals for the buy store — daily + weekly.

Catalog rows are ordinary ``ShopItem``s with ``offer_cadence`` set and a Toman price.
Each Tehran day / ISO week a deterministic subset is shown (so every player sees the
same deals). Per-period purchase caps use ``PaidOfferClaim``, separate from the
lifetime ``ShopItemPurchase`` counter.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from bio_lab.models import PaidOfferClaim, PurchaseRequest, ShopItem, User
from game.creature import GameError

CADENCE_DAILY = "daily"
CADENCE_WEEKLY = "weekly"
CADENCES = (CADENCE_DAILY, CADENCE_WEEKLY)

DAILY_SLOTS = 2
WEEKLY_SLOTS = 2   # «پک هفتگی هسته» is pinned to one, the other rotates

# An unpaid-looking draft may already be PAID (the receipt photo comes later), so a new day
# alone must not delete it: only drafts at least this old are dropped.
STALE_DRAFT_HOURS = 24

CADENCE_LABEL = {CADENCE_DAILY: "افر روزانه", CADENCE_WEEKLY: "افر هفتگی"}
CADENCE_EMOJI = {CADENCE_DAILY: "🔥", CADENCE_WEEKLY: "📅"}


def period_key(cadence: str) -> str:
    from game.daily import today_str, week_key

    if cadence == CADENCE_DAILY:
        return f"d:{today_str()}"
    if cadence == CADENCE_WEEKLY:
        return f"w:{week_key()}"
    raise ValueError(cadence)


def period_start(cadence: str):
    """Aware Tehran datetime when the current daily/weekly period began."""
    now = timezone.localtime()
    if cadence == CADENCE_DAILY:
        return timezone.make_aware(datetime.combine(now.date(), time.min))
    # ISO week starts Monday 00:00 Tehran
    monday = now.date() - timedelta(days=now.weekday())
    return timezone.make_aware(datetime.combine(monday, time.min))


def seconds_left(cadence: str) -> int:
    """Seconds until the current Tehran day / week rolls over."""
    now = timezone.localtime()
    if cadence == CADENCE_DAILY:
        end = timezone.make_aware(datetime.combine(now.date() + timedelta(days=1), time.min))
    else:
        # ISO week ends Monday 00:00 Tehran (week_key uses ISO weeks)
        days_to_monday = (7 - now.weekday()) % 7
        if days_to_monday == 0:
            days_to_monday = 7
        end = timezone.make_aware(datetime.combine(now.date() + timedelta(days=days_to_monday), time.min))
    return max(0, int((end - now).total_seconds()))


def _pool(cadence: str) -> list[ShopItem]:
    return list(
        ShopItem.objects.filter(
            is_active=True, offer_cadence=cadence, price_toman__gt=0,
        ).order_by("sort_order", "id")
    )


def _pick(pool: list[ShopItem], cadence: str, key: str) -> list[ShopItem]:
    """The deals of `pool` on sale in the period `key` (deterministic).

    ``sort_order < 0`` pins a deal into every period (still counts toward the slot
    cap) so a featured offer can stay in the daily loop without hoping the RNG
    picks it.
    """
    n = DAILY_SLOTS if cadence == CADENCE_DAILY else WEEKLY_SLOTS
    if len(pool) <= n:
        return sorted(pool, key=lambda it: (it.sort_order, it.id))
    pinned = [it for it in pool if it.sort_order < 0]
    rest = [it for it in pool if it.sort_order >= 0]
    chosen = list(pinned[:n])
    need = n - len(chosen)
    if need > 0:
        if len(rest) <= need:
            chosen.extend(rest)
        else:
            chosen.extend(random.Random(key).sample(rest, need))
    return sorted(chosen, key=lambda it: (it.sort_order, it.id))


def live_items(cadence: str) -> list[ShopItem]:
    """The deals currently on sale for this cadence (deterministic for the period)."""
    return _pick(_pool(cadence), cadence, period_key(cadence))


def next_sale_text(item: ShopItem) -> str:
    """When this deal is next on sale AFTER the current period («فردا», «2 روز دیگه», …), from
    the same rotation the store uses, or "" when that isn't known. The old texts promised
    «بعد از ریست», but a daily deal is often rotated out the very next day."""
    cadence = (item.offer_cadence or "").strip()
    if cadence not in CADENCES:
        return ""
    pool = _pool(cadence)
    if item.id not in {it.id for it in pool}:
        return ""
    if cadence == CADENCE_WEEKLY:
        return "هفته‌ی بعد" if len(pool) <= WEEKLY_SLOTS or item.sort_order < 0 else ""
    today = timezone.localdate()
    for n in range(1, 31):
        key = f"d:{(today + timedelta(days=n)).isoformat()}"
        if item.id in {it.id for it in _pick(pool, cadence, key)}:
            return "فردا" if n == 1 else f"{n} روز دیگه"
    return ""


def bought_text(item: ShopItem) -> str:
    """«You already bought this» + the day it can really be bought again."""
    unit = "این هفته" if item.offer_cadence == CADENCE_WEEKLY else "امروز"
    when = next_sale_text(item)
    return f"این افر رو {unit} خریدی ✅" + (f" — {when} دوباره می‌تونی بخریش." if when else "")


def not_live_text(item: ShopItem) -> str:
    when = next_sale_text(item)
    return "این افر الان توی فروش نیست" + (f" — {when} دوباره میاد." if when else ".")


def any_live() -> bool:
    return bool(live_items(CADENCE_DAILY) or live_items(CADENCE_WEEKLY))


def _was_price(price: int, discount: int) -> int:
    d = max(0, min(95, int(discount or 0)))
    if d <= 0 or price <= 0:
        return int(price)
    return int(round(price / (1 - d / 100)))


def _bought_this_period(user: User, item: ShopItem) -> int:
    row = PaidOfferClaim.objects.filter(
        user=user, item=item, period_key=period_key(item.offer_cadence),
    ).first()
    return int(row.count) if row else 0


def _pending_review(user: User, item: ShopItem) -> int:
    """Receipts under admin review that still count against THIS period's cap.

    ``awaiting_receipt`` drafts do **not** — create_*_pending replaces them, and
    counting them locked players out after opening the receipt screen.
    Older pending rows from a previous day/week also must not block repurchase.
    """
    qs = PurchaseRequest.objects.filter(user=user, shop_item=item, status="pending")
    cadence = (item.offer_cadence or "").strip()
    if cadence in CADENCES:
        qs = qs.filter(created_at__gte=period_start(cadence))
    return qs.count()


def _waiting(user: User, item: ShopItem) -> int:
    """Back-compat alias used by UI («در انتظار تأیید» = under review only)."""
    return _pending_review(user, item)


def cleanup_stale_awaiting(user: User) -> int:
    """Drop abandoned «awaiting receipt» drafts: from a previous cadence period AND old enough
    that no receipt is coming. Dropping them right at midnight lost the order of a player who
    paid at 23:50 and sent the photo after opening the store at 00:05. Drafts never count
    toward the period cap, so keeping them blocks nobody."""
    n = 0
    old = timezone.now() - timedelta(hours=STALE_DRAFT_HOURS)
    for cadence in CADENCES:
        deleted, _ = PurchaseRequest.objects.filter(
            user=user,
            status="awaiting_receipt",
            shop_item__offer_cadence=cadence,
            created_at__lt=min(period_start(cadence), old),
        ).delete()
        n += deleted
    return n


def _deal_dict(user: User, item: ShopItem, hall: int) -> dict:
    from game import itemshop

    try:
        contents = itemshop.contents_for(user, item, hall)
    except (TypeError, ValueError):
        contents = []
    limit = int(item.offer_period_limit or 1)
    bought = _bought_this_period(user, item)
    waiting = _pending_review(user, item)
    left = max(0, limit - bought - waiting) if limit else None
    purchased = bool(limit and bought >= limit)
    from game import globalsale

    # list_for_user warms the cache once; per-deal view then reads it.
    v = globalsale.view(int(item.price_toman), int(item.offer_discount or 0), sale=globalsale.active())
    return {
        "id": item.id,
        "title": item.title,
        "emoji": item.emoji or "🎁",
        "cadence": item.offer_cadence,
        "label": CADENCE_LABEL.get(item.offer_cadence, "افر"),
        "gets": itemshop.content_summary(contents),
        "contents": contents,
        "hall_note": itemshop.hall_note(hall) if any(c["type"] in itemshop.HALL_SCALED for c in contents) else "",
        "price": v["price"],
        "discount": v["discount"],
        "original": v["original"],
        "sale_percent": v["sale_percent"],
        "sale_reason": v["sale_reason"],
        "list_price": v["list_price"],
        "ends_in": seconds_left(item.offer_cadence),
        "limit": limit,
        "bought": bought,
        "waiting": waiting,
        "left": left,
        "art": f"img/{item.offer_art or 'hub_shop'}.jpg",
        "purchased": purchased,
        "sold_out": left == 0,
    }


def list_for_user(user: User) -> dict:
    """``{"daily": [...], "weekly": [...]}`` for the buy store."""
    from game import globalsale
    from game.buildings import main_hall_level

    hall = main_hall_level(user)
    cleanup_stale_awaiting(user)
    globalsale.active_sync()
    return {
        CADENCE_DAILY: [_deal_dict(user, it, hall) for it in live_items(CADENCE_DAILY)],
        CADENCE_WEEKLY: [_deal_dict(user, it, hall) for it in live_items(CADENCE_WEEKLY)],
    }


def assert_buyable(user: User, item: ShopItem) -> None:
    """Raise if this cadence deal isn't live right now or the period cap is hit."""
    cadence = (item.offer_cadence or "").strip()
    if not cadence:
        return
    if cadence not in CADENCES:
        raise GameError("این افر نامعتبره.")
    if item.id not in {it.id for it in live_items(cadence)}:
        raise GameError(not_live_text(item))
    limit = int(item.offer_period_limit or 1)
    if not limit:
        return
    bought = _bought_this_period(user, item)
    waiting = _pending_review(user, item)
    if bought >= limit:
        raise GameError(bought_text(item))
    if bought + waiting >= limit:
        unit = "امروز" if cadence == CADENCE_DAILY else "این هفته"
        raise GameError(
            f"سقف خرید {unit} این افر پر شده"
            + (" (یکی هم در انتظار تأییده)." if waiting else ".")
        )


@transaction.atomic
def record_purchase(user: User, item: ShopItem, period_key_override: str | None = None) -> None:
    """Bump the period claim after a receipt is approved.

    ``period_key_override`` freezes the Tehran day/week from order time so a
    receipt approved the next day still counts against the period of the buy.
    """
    cadence = (item.offer_cadence or "").strip()
    if cadence not in CADENCES:
        return
    pk = (period_key_override or "").strip() or period_key(cadence)
    row, _ = PaidOfferClaim.objects.select_for_update().get_or_create(
        user=user, item=item, period_key=pk, defaults={"count": 0},
    )
    row.count += 1
    row.save(update_fields=["count"])


# A little food and a few speed cards in every offer, for variety (owner 2027-01-01: «نه زیاد»).
# (up to this price, 60-minute cards, cats)
EXTRAS = ((100_000, 2, 2), (250_000, 3, 3), (None, 5, 5))


def with_extras(contents: list[dict], price_toman: int) -> list[dict]:
    """The contents plus speed cards and monster food, each only when the offer has none of its kind.
    Skins and wallet charges are not offers of goods: left alone."""
    have = {c["type"] for c in contents}
    if not contents or have & {"skin", "credit"}:
        return contents
    cards, food = next((c, f) for top, c, f in EXTRAS if top is None or int(price_toman or 0) <= top)
    out = list(contents)
    if "speedup" not in have:
        out.append({"type": "speedup", "minutes": 60, "count": cards})
    if "xp_capsule" not in have:
        out.append({"type": "xp_capsule", "tier": "large", "count": food})
    return out


def add_extras() -> list[str]:
    """Run once after the deploy: `with_extras` on every active offer. Returns the titles it changed."""
    changed = []
    with transaction.atomic():
        for item in ShopItem.objects.select_for_update().filter(Q(price_toman__gt=0) | Q(is_offer=True), is_active=True):
            contents = json.loads(item.contents_json or "[]")
            new = with_extras(contents, item.price_toman)
            if new != contents:
                item.contents_json = json.dumps(new, ensure_ascii=False)
                item.save(update_fields=["contents_json"])
                changed.append(item.title)
    return changed


def ensure_dust_daily_offer() -> ShopItem:
    """Upsert the pinned daily dust+shard deal (idempotent by title)."""
    return seed_demo_catalog(only_titles={"افر روزانه خاکه"})[0]


def ensure_core_weekly_offer() -> ShopItem:
    """«پک هفتگی هسته» (owner, 2027-01-01): star cores once a week, 500,000 Toman. Made once after the
    deploy; the amount and the price are then the owner's, in the panel. 10 cores ≈ two weeks of a busy
    player's own (4 from shards + a couple from the nightmare dungeon), or one cosmic ascension."""
    return ShopItem.objects.get_or_create(title="پک هفتگی هسته", defaults={
        "emoji": "🌟", "price_toman": 500_000, "contents_json": json.dumps(with_extras([{"type": "star_cores", "amount": 10}], 500_000)),
        "is_active": True, "is_offer": True, "offer_art": "hub_forge", "offer_cadence": CADENCE_WEEKLY,
        "offer_period_limit": 1, "sort_order": -1,
    })[0]


def seed_demo_catalog(only_titles: set[str] | None = None) -> list[ShopItem]:
    """Upsert a small demo catalog for local / first-run testing. Idempotent by title."""
    specs = [
        {
            "title": "افر هفتگی افسانه‌ای",
            "emoji": "🐉",
            "cadence": CADENCE_WEEKLY,
            "discount": 50,
            "price": 500_000,
            "art": "hub_chests",
            "sort": 0,
            "contents": [
                {"type": "coins", "amount": 4_000_000},
                {"type": "chest", "tier": "mega", "count": 2},
                {"type": "shadow_cores", "amount": 10},
                {"type": "dna", "amount": 200_000},
                {"type": "creature_pick", "rarity": "mythic", "count": 2},
            ],
        },
        {
            "title": "افر روزانه طلایی",
            "emoji": "🪙",
            "cadence": CADENCE_DAILY,
            "discount": 40,
            "price": 79_000,
            "art": "gold_5",
            "sort": 1,
            "contents": [
                {"type": "coins", "amount": 1_000_000},
                {"type": "dna", "amount": 32_000},
                {"type": "diamonds", "amount": 80},
                {"type": "chest", "tier": "golden", "count": 1},
            ],
        },
        {
            "title": "افر روزانه سایه",
            "emoji": "🌑",
            "cadence": CADENCE_DAILY,
            "discount": 35,
            "price": 99_000,
            "art": "hub_dungeon",
            "sort": 2,
            "contents": [
                {"type": "shadow_cores", "amount": 5},
                {"type": "dungeon_keys", "amount": 10},
                {"type": "coins", "amount": 600_000},
                {"type": "creature_pick", "rarity": "legendary", "count": 1},
            ],
        },
        {
            "title": "افر روزانه انرژی",
            "emoji": "⚡",
            "cadence": CADENCE_DAILY,
            "discount": 30,
            "price": 49_000,
            "art": "hub_energy",
            "sort": 3,
            "contents": [
                {"type": "diamonds", "amount": 150},
                {"type": "speedup", "minutes": 60, "count": 3},
                {"type": "coins", "amount": 400_000},
            ],
        },
        # Pinned (sort < 0): always one of today's daily slots. Sized vs ~13k-power
        # earners (~1.5k dust/day, ~6 shards/day from live ledger); −30% from first cut.
        {
            "title": "افر روزانه خاکه",
            "emoji": "⛏",
            "cadence": CADENCE_DAILY,
            "discount": 45,
            "price": 200_000,
            "art": "hub_forge",
            "sort": -1,
            "contents": [
                {"type": "metal_dust", "amount": 35_000},
                {"type": "star_shards", "amount": 70},
            ],
        },
    ]
    out = []
    for s in specs:
        if only_titles is not None and s["title"] not in only_titles:
            continue
        item, _ = ShopItem.objects.update_or_create(
            title=s["title"],
            defaults={
                "emoji": s["emoji"],
                "price_coins": 0,
                "price_diamonds": 0,
                "price_toman": s["price"],
                "contents_json": json.dumps(with_extras(s["contents"], s["price"]), ensure_ascii=False),
                "is_active": True,
                "is_offer": True,
                "offer_ends_at": None,
                "offer_discount": s["discount"],
                "offer_art": s["art"],
                "offer_cadence": s["cadence"],
                "offer_period_limit": 1,
                "max_per_user": 0,
                "sort_order": s["sort"],
            },
        )
        out.append(item)
    # deactivate any leftover demo titles we renamed away — nothing else
    return out


def double_cadence_gold_dna() -> int:
    """×2 every ``coins`` / ``dna`` amount on active daily+weekly paid deals.
    Idempotent only if run once — prefer ``seed_demo_catalog`` for the known titles."""
    n = 0
    for item in ShopItem.objects.filter(offer_cadence__in=CADENCES, is_active=True):
        try:
            contents = json.loads(item.contents_json or "[]")
        except json.JSONDecodeError:
            continue
        changed = False
        for part in contents:
            if part.get("type") in ("coins", "dna") and isinstance(part.get("amount"), (int, float)):
                part["amount"] = int(part["amount"]) * 2
                changed = True
        if changed:
            item.contents_json = json.dumps(contents, ensure_ascii=False)
            item.save(update_fields=["contents_json"])
            n += 1
    return n

"""VIP Subscriptions — 30-day Silver & Gold tiers with exclusive gameplay perks.

Silver (۲۵۰,۰۰۰ تومان):
- Special premium badge 🥈 next to name in reports, attacks, and groups
- Max energy capped at 100 (refills up to 100)
- Ability to queue a 2nd arena chest
- Arena chest unlock time halved
- +25% income from auto-hunt (automated only, manual unchanged)

Gold (۵۰۰,۰۰۰ تومان):
- All Silver perks + special premium badge 👑
- Concurrent cave breeding limit increased to 2
- Arena chest unlock time halved
- +50% income from auto-hunt (automated only, manual unchanged)
"""

from __future__ import annotations

import datetime
from django.utils import timezone
from bio_lab.models import User

SUBSCRIPTION_TIERS = {
    "silver": {
        "key": "silver",
        "name": "اشتراک نقره‌ای",
        "badge": "🥈",
        "price_toman": 100_000,
        "energy_cap": 60,
        "cave_limit": 1,
        "auto_hunt_bonus": 0.25,
        "queue_chest": True,
        "duration_days": 30,
        "perks": [
            "🥈 نشان اختصاصی پرمیوم در کنار نام",
            "⚡ سقف انرژی ۶۰ (به جای ۳۰)",
            "⚡ ۱۰٪ سرعت شارژ سریع‌تر انرژی",
            "📋 امکان در صف گذاشتن یک جعبه آرنا",
            "⏱ نصف شدن زمان باز شدن جعبه‌های آرنا",
            "🎯 افزایش ۲۵ درصدی درآمد شکار خودکار",
        ],
    },
    "gold": {
        "key": "gold",
        "name": "اشتراک طلایی",
        "badge": "👑",
        "price_toman": 500_000,
        "energy_cap": 60,
        "cave_limit": 2,
        "auto_hunt_bonus": 0.50,
        "queue_chest": True,
        "duration_days": 30,
        "perks": [
            "👑 نشان اختصاصی پرمیوم طلایی در کنار نام",
            "🎟 باز شدن «مسیر سلطنتی» پاس فصلی: طلا و دی‌ان‌ای فراوان، یک جعبه در هر سطح و جعبه‌ی امگا هر 5 سطح",
            "🎡 «گردونه‌ی طلایی»: هر روز یک چرخش اضافه با جایزه‌های خیلی بزرگ‌تر",
            "⚡ سقف انرژی ۶۰ (به جای ۳۰)",
            "⚡ ۲۰٪ سرعت شارژ سریع‌تر انرژی",
            "🕳 افزایش ظرفیت همزمانی غار هیولا به ۲ جفت",
            "📋 امکان در صف گذاشتن یک جعبه آرنا",
            "⏱ نصف شدن زمان باز شدن جعبه‌های آرنا",
            "🎯 افزایش ۵۰ درصدی درآمد شکار خودکار",
            "🗝 +۱ کلید رایگان سیاه‌چال در روز",
        ],
    },
}


def is_subscription_active(user: User) -> bool:
    if not getattr(user, "subscription_tier", ""):
        return False
    until = getattr(user, "subscription_until", None)
    return bool(until and until > timezone.now())


def get_subscription_tier(user: User) -> str | None:
    if is_subscription_active(user):
        return user.subscription_tier
    return None


def subscription_badge(user: User) -> str:
    from game.emoji import get_emoji

    tier = get_subscription_tier(user)
    if tier == "gold":
        return f" {get_emoji('sub_gold', '👑')}"
    if tier == "silver":
        return f" {get_emoji('sub_silver', '🥈')}"
    return ""


def get_subscription_info(user: User) -> dict:
    from game.emoji import get_emoji

    active = is_subscription_active(user)
    tier = get_subscription_tier(user)
    cfg = SUBSCRIPTION_TIERS.get(tier) if tier else None
    until = getattr(user, "subscription_until", None)
    days_left = 0
    hours_left = 0
    if active and until:
        diff = until - timezone.now()
        days_left = diff.days
        hours_left = int(diff.seconds // 3600)

    badge = get_emoji(f"sub_{tier}", cfg["badge"]) if cfg else ""
    return {
        "is_active": active,
        "tier": tier,
        "tier_name": cfg["name"] if cfg else "عادی",
        "badge": badge,
        "badge_plain": cfg["badge"] if cfg else "",
        "until": until,
        "days_left": days_left,
        "hours_left": hours_left,
        "energy_cap": cfg["energy_cap"] if cfg else 30,
        "cave_limit": cfg["cave_limit"] if cfg else 1,
        "auto_hunt_bonus": cfg["auto_hunt_bonus"] if cfg else 0.0,
        "can_queue_chest": cfg["queue_chest"] if cfg else False,
    }


def activate_subscription(user: User, tier: str, days: int = 30) -> User:
    if tier not in SUBSCRIPTION_TIERS:
        raise ValueError(f"Unknown subscription tier: {tier}")

    now = timezone.now()
    active = is_subscription_active(user)

    current = user.subscription_tier if active else None
    if active and user.subscription_until and current in SUBSCRIPTION_TIERS and current != tier:
        # Different tier than the running one: convert by MONEY VALUE, both ways —
        #  • gold running, silver bought → stays gold, extended by what the silver
        #    payment is worth in gold days (it used to add a full 30 gold days at the
        #    silver price);
        #  • silver running, gold bought → becomes gold; the remaining silver days are
        #    carried over at their gold value (they used to turn into gold 1:1).
        old_price = SUBSCRIPTION_TIERS[current]["price_toman"]
        new_price = SUBSCRIPTION_TIERS[tier]["price_toman"]
        if new_price < old_price:
            user.subscription_until += datetime.timedelta(days=days * new_price / old_price)
        else:
            remaining = max(datetime.timedelta(0), user.subscription_until - now)
            user.subscription_tier = tier
            user.subscription_until = now + remaining * (old_price / new_price) + datetime.timedelta(days=days)
    elif active and user.subscription_until:
        # same tier (or an unknown legacy one): plain extension
        user.subscription_until += datetime.timedelta(days=days)
        user.subscription_tier = tier
    else:
        user.subscription_tier = tier
        user.subscription_until = now + datetime.timedelta(days=days)

    # Bump energy if needed
    if user.energy < 60:
        user.energy = max(user.energy, 60)

    user.save(update_fields=["subscription_tier", "subscription_until", "energy"])
    return user


# ── silver → gold ────────────────────────────────────────────────────────────────
# What is left of the silver one is taken off the price, and 30 gold days start at the payment (owner
# 2026-12-30: people bought silver, wanted gold and did not know what happens to the old one). Up to 30 silver
# days count as money; more than that is carried over as gold days of the same worth, as before.
GOLD_DAYS = 30


def upgrade_quote(user: User) -> dict | None:
    """The price of going from the running silver to gold, or None when there is nothing to upgrade."""
    if get_subscription_tier(user) != "silver":
        return None
    left = (user.subscription_until - timezone.now()).total_seconds() / 86400
    ratio = SUBSCRIPTION_TIERS["silver"]["price_toman"] / SUBSCRIPTION_TIERS["gold"]["price_toman"]
    used = min(left, GOLD_DAYS)
    full, list_price, _d = effective_price("gold")
    price = int(full * (1 - used / GOLD_DAYS * ratio) // 1000) * 1000
    return {"price": price, "full": full, "list_price": list_price, "off": full - price, "used_days": used,
            "left_days": left, "days": GOLD_DAYS + int((left - used) * ratio)}


def activate_upgrade(user: User, used_days: float) -> int:
    """The paid upgrade of an order that took `used_days` silver days off its price. Returns the gold days added.
    A receipt may be approved hours later, so the running subscription is read again here."""
    now = timezone.now()
    ratio = SUBSCRIPTION_TIERS["silver"]["price_toman"] / SUBSCRIPTION_TIERS["gold"]["price_toman"]
    if get_subscription_tier(user) == "gold":
        # gold already (a gift, or a second order): only what was really paid for, or an upgrade twice is cheap gold
        added = datetime.timedelta(days=GOLD_DAYS * (1 - min(used_days, GOLD_DAYS) / GOLD_DAYS * ratio))
        user.subscription_until += added
    else:
        silver = max(datetime.timedelta(0), user.subscription_until - now) if is_subscription_active(user) else datetime.timedelta(0)
        rest = max(datetime.timedelta(0), silver - datetime.timedelta(days=used_days))
        added = datetime.timedelta(days=GOLD_DAYS) + rest * ratio
        user.subscription_until = now + added
    user.subscription_tier = "gold"
    user.energy = max(user.energy, 60)
    user.save(update_fields=["subscription_tier", "subscription_until", "energy"])
    return round(added.total_seconds() / 86400)


def extend_subscription(user: User, days: int) -> User:
    """Admin helper to extend a subscription, or activate silver if currently inactive."""
    if not is_subscription_active(user):
        return activate_subscription(user, "silver", days=days)
    user.subscription_until += datetime.timedelta(days=days)
    user.save(update_fields=["subscription_until"])
    return user


def cancel_subscription(user: User) -> User:
    """Admin helper to immediately cancel/remove a user's subscription."""
    user.subscription_tier = ""
    user.subscription_until = None
    user.save(update_fields=["subscription_tier", "subscription_until"])
    return user



# ── time-limited discounts («تخفیف اشتراک», admin panel) ─────────────────────────
MAX_DISCOUNT_PERCENT = 90


def discounted(price: int, percent: int) -> int:
    """Price after `percent` off, rounded to a thousand toman."""
    return int(round(price * (100 - percent) / 100 / 1000) * 1000)


def active_discounts():
    from bio_lab.models import SubscriptionDiscount

    now = timezone.now()
    return list(SubscriptionDiscount.objects.filter(cancelled=False, starts_at__lte=now, ends_at__gt=now).order_by("-percent"))


def active_discount(tier: str):
    """The best running discount for this tier, or None."""
    return next((d for d in active_discounts() if d.tier in (tier, "all")), None)


def effective_price(tier: str) -> tuple[int, int, object]:
    """(price to pay now, list price, the subscription-discount row or None).

    A running «تخفیف همگانی» stacks on top of any subscription-only discount.
    """
    from game import globalsale

    base = SUBSCRIPTION_TIERS[tier]["price_toman"]
    d = active_discount(tier)
    price = discounted(base, d.percent) if d else base
    price = globalsale.apply(price, globalsale.active_sync())
    return price, base, d


def start_discount(tier: str, percent: int, hours: int, broadcast: bool) -> list:
    from bio_lab.models import SubscriptionDiscount
    from game.creature import GameError

    if tier not in ("gold", "silver", "all"):
        raise GameError("اشتراک نامعتبره.")
    if not 1 <= int(percent) <= MAX_DISCOUNT_PERCENT:
        raise GameError(f"تخفیف باید بین ۱ تا {MAX_DISCOUNT_PERCENT} درصد باشه.")
    if not 1 <= int(hours) <= 24 * 30:
        raise GameError("مدت نامعتبره.")
    now = timezone.now()
    return [SubscriptionDiscount.objects.create(tier=tier, percent=int(percent), starts_at=now,
                                                ends_at=now + datetime.timedelta(hours=int(hours)), broadcast=broadcast)]


def stop_discounts() -> int:
    from bio_lab.models import SubscriptionDiscount

    now = timezone.now()
    return SubscriptionDiscount.objects.filter(cancelled=False, ends_at__gt=now).update(cancelled=True)

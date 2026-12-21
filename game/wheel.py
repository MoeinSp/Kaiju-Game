"""The luck wheels.

«گردونه‌ی روزانه»: one free spin per Tehran day for everybody. «گردونه‌ی طلایی»: a second one for gold
subscribers, with richer slices. Gold and DNA come from the reward engine (game/rewards.py: the
strongest kaiju's power). Both have twelve slices whose amounts and odds the player sees before spinning.

Every STREAK_DAYS-th day in a row the daily wheel is «چرخش بزرگ»: the small slices (big=False) are off.
"""

from __future__ import annotations

import random

from django.db import transaction
from django.db.models import F

from bio_lab.models import User
from bio_lab.repository import lock_row
from game import constants
from game.buildings import grant_speedup_card
from game.creature import GameError
from game.daily import check_missions, consume_daily
from game.equipment import roll_equipment
from game.lootbox import _roll_creature
from game.rewards import Calc


def _roll_creature_rarity(cup: int, power: int) -> str:
    """Creature rarity when the creature slot hits — luckier at higher power."""
    if cup >= 3500 or power >= 10_000:
        rarities = ["epic", "legendary", "mythic"]
        weights = [35, 45, 20]
    elif cup >= 2000 or power >= 4_000:
        rarities = ["rare", "epic", "legendary", "mythic"]
        weights = [18, 45, 28, 9]
    elif cup >= 800 or power >= 1_800:
        rarities = ["common", "rare", "epic", "legendary", "mythic"]
        weights = [12, 45, 30, 10, 3]
    else:
        rarities = ["common", "rare", "epic", "legendary"]
        weights = [45, 38, 14, 3]
    return random.choices(rarities, weights=weights, k=1)[0]


def _roll_equip_rarity(power: int) -> str:
    if power >= 10_000:
        rarities = ["epic", "legendary", "mythic"]
        weights = [40, 40, 20]
    elif power >= 4_000:
        rarities = ["rare", "epic", "legendary", "mythic"]
        weights = [25, 40, 28, 7]
    elif power >= 1_800:
        rarities = ["common", "rare", "epic", "legendary"]
        weights = [20, 45, 28, 7]
    else:
        rarities = ["common", "rare", "epic"]
        weights = [50, 38, 12]
    return random.choices(rarities, weights=weights, k=1)[0]


STREAK_DAYS = 7
WHEELS = {"daily": "wheel_spin", "gold": "wheel_gold"}   # wheel → its DailyActionLog action
NAMES = {"daily": "گردونه‌ی روزانه", "gold": "گردونه‌ی طلایی"}


def _slices(which: str, calc: Calc) -> list[dict]:
    """The twelve slices in the order they sit on the wheel. Weights sum to 100. Gold and دی‌ان‌ای are
    shares of the engine's prize for this wheel (game/rewards.py), so one number there moves them all."""
    key = f"wheel_{which}"

    def coins(share: float, weight: int, **kw) -> dict:
        return {"kind": "coins", "amount": calc.gold(key, share), "weight": weight, **kw}

    def dna(share: float, weight: int, **kw) -> dict:
        return {"kind": "dna", "amount": calc.dna(key, share), "weight": weight, **kw}

    def jackpot(coin_share: float, dna_share: float, diamonds: int, weight: int) -> dict:
        return {"kind": "jackpot", "coins": calc.gold(key, coin_share), "dna": calc.dna(key, dna_share),
                "diamonds": diamonds, "speedup": 60, "weight": weight, "big": True}

    if which == "gold":
        return [
            coins(1, 13),
            {"kind": "creature", "tier": "gold", "weight": 8, "big": True},
            dna(1, 12),
            {"kind": "diamonds", "amount": 60, "weight": 3, "big": True},
            {"kind": "dust", "amount": calc.mats(600), "weight": 10},
            coins(3.4, 12, big=True),
            {"kind": "speedup", "amount": 60, "count": 3, "weight": 7},
            {"kind": "equipment", "tier": "gold", "weight": 6, "big": True},
            {"kind": "diamonds", "amount": 20, "weight": 10},
            {"kind": "skin_shards", "amount": 10, "weight": 7},
            dna(2.5, 6, big=True),
            jackpot(4.5, 3.1, 100, 6),
        ]
    return [
        coins(1, 22),
        {"kind": "creature", "tier": "daily", "weight": 7, "big": True},
        dna(1, 15),
        {"kind": "diamonds", "amount": 50, "weight": 3, "big": True},
        {"kind": "dust", "amount": calc.mats(250), "weight": 9},
        coins(12.5, 4, big=True),
        {"kind": "speedup", "amount": 60, "count": 1, "weight": 6},
        {"kind": "equipment", "tier": "daily", "weight": 5, "big": True},
        {"kind": "diamonds", "amount": 10, "weight": 10},
        coins(2.75, 10, big=True),
        dna(4, 6, big=True),
        jackpot(15, 6, 80, 3),
    ]


def _label(p: dict) -> str:
    kind = p["kind"]
    if kind == "coins":
        return f"{p['amount']:,} طلا"
    if kind == "dna":
        return f"{p['amount']:,} دی‌ان‌ای"
    if kind == "diamonds":
        return f"{p['amount']} الماس"
    if kind == "dust":
        return f"{p['amount']:,} خاکه"
    if kind == "skin_shards":
        return f"{p['amount']} تکه‌ی اسکین"
    if kind == "speedup":
        return ("" if p["count"] == 1 else f"{p['count']}× ") + "کارت سرعت 1 ساعته"
    if kind == "creature":
        return "هیولای افسانه‌ای یا اساطیری" if p["tier"] == "gold" else "هیولای تصادفی"
    if kind == "equipment":
        return "تجهیز افسانه‌ای یا اساطیری" if p["tier"] == "gold" else "تجهیز تصادفی"
    return f"جک‌پات: {p['coins']:,} طلا + {p['dna']:,} دی‌ان‌ای + {p['diamonds']} الماس + کارت سرعت 1 ساعته"


def slices_for(which: str, calc: Calc, big_only: bool = False) -> list[dict]:
    """The slices with what the player may read: label and odds (0 for one that is off today)."""
    rows = _slices(which, calc)
    for p in rows:
        p["big"] = p.get("big", False)
        if big_only and not p["big"]:
            p["weight"] = 0
        p["label"] = _label(p)
    total = sum(p["weight"] for p in rows)
    for p in rows:
        p["pct"] = round(100 * p["weight"] / total, 1)
    return rows


def streak(user: User) -> int:
    """Days in a row the daily wheel was spun, today included once it was."""
    import datetime

    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    today = datetime.date.fromisoformat(today_str())
    days = set(DailyActionLog.objects.filter(
        user=user, action="wheel_spin", count__gte=1, day__gte=(today - datetime.timedelta(days=400)).isoformat(),
    ).values_list("day", flat=True))
    n, day = 0, today if today.isoformat() in days else today - datetime.timedelta(days=1)
    while day.isoformat() in days:
        n, day = n + 1, day - datetime.timedelta(days=1)
    return n


def available(user: User, which: str = "daily") -> bool:
    """A spin is waiting right now."""
    from game.daily import get_daily_count
    from game.subscription import get_subscription_tier

    if which == "gold" and get_subscription_tier(user) != "gold":
        return False
    return get_daily_count(user, WHEELS[which]) < constants.ENERGY_CAPS[WHEELS[which]]


def view(user: User) -> dict:
    """Both wheels for a screen: {"daily": {...}, "gold": {...}}."""
    from game.subscription import get_subscription_tier

    calc = Calc.for_user(user)
    row = streak(user)
    can = available(user)
    # the days filled on the way to the big spin; the seventh day itself still counts as seven after it
    filled = row % STREAK_DAYS if can else (row % STREAK_DAYS or STREAK_DAYS if row else 0)
    big = can and filled == STREAK_DAYS - 1
    return {
        "daily": {"available": can, "slices": slices_for("daily", calc, big), "streak": filled,
                  "streak_need": STREAK_DAYS, "big": big},
        "gold": {"available": available(user, "gold"), "slices": slices_for("gold", calc),
                 "member": get_subscription_tier(user) == "gold"},
    }


@transaction.atomic
def spin(user: User, which: str = "daily") -> dict:
    if which not in WHEELS:
        raise GameError("این گردونه پیدا نشد.")
    if which == "gold":
        from game.subscription import get_subscription_tier

        if get_subscription_tier(user) != "gold":
            raise GameError("گردونه‌ی طلایی فقط برای اشتراک طلاییه.")
    if not available(user, which):
        raise GameError(f"{NAMES[which]} رو امروز چرخوندی. فردا دوباره بیا.")
    big = which == "daily" and streak(user) % STREAK_DAYS == STREAK_DAYS - 1
    consume_daily(user, WHEELS[which])
    lock_row(user)

    calc = Calc.for_user(user)
    power, cup = calc.power, user.cup or 0
    rows = slices_for(which, calc, big)
    index = random.choices(range(len(rows)), weights=[p["weight"] for p in rows], k=1)[0]
    prize = dict(rows[index], index=index, wheel=which, big_spin=big)
    if prize["kind"] in ("creature", "equipment"):
        prize["rarity"] = (random.choices(["legendary", "mythic"], weights=[70, 30])[0] if which == "gold"
                           else _roll_creature_rarity(cup, power) if prize["kind"] == "creature" else _roll_equip_rarity(power))
    _apply_prize(user, prize)
    prize["missions"] = check_missions(user, "wheel_spin") if which == "daily" else []
    prize["power"] = power
    return prize


def _apply_prize(user: User, prize: dict) -> None:
    kind = prize["kind"]
    if kind == "coins":
        amount = prize["amount"]
        user.coins += amount
        user.save(update_fields=["coins"])
        _ledger(user, coins=amount)
    elif kind == "dna":
        amount = prize["amount"]
        user.dna_fragments += amount
        user.save(update_fields=["dna_fragments"])
        _ledger(user, dna=amount)
    elif kind == "diamonds":
        amount = prize["amount"]
        user.diamonds += amount
        user.save(update_fields=["diamonds"])
        _ledger(user, diamonds=amount)
    elif kind == "dust":
        from game import forge_mats

        forge_mats.add(user, metal_dust=prize["amount"], source="wheel")
    elif kind == "skin_shards":
        from bio_lab.models import SkinAlbum

        SkinAlbum.objects.get_or_create(user=user)
        SkinAlbum.objects.filter(user=user).update(shards=F("shards") + prize["amount"])
    elif kind == "speedup":
        grant_speedup_card(user, prize["amount"], count=prize["count"])
    elif kind == "creature":
        rarity = prize["rarity"]
        creature = _roll_creature(user, rarity)
        rarity_fa = constants.RARITY_LABELS.get(rarity, rarity)
        elem_fa = constants.ELEMENT_WORDS.get(creature.element, creature.element)
        prize["label"] = f"هیولای جدید: [{rarity_fa}] {creature.name} ({elem_fa})"
        prize["creature_id"] = creature.id
        prize["creature_name"] = creature.name
        prize["rarity"] = rarity
    elif kind == "equipment":
        rarity = prize["rarity"]
        item = roll_equipment(user, rarity)
        rarity_fa = constants.RARITY_LABELS.get(rarity, rarity)
        prize["label"] = f"تجهیز جدید: [{rarity_fa}] {item.name}"
        prize["item_id"] = item.id
        prize["item_name"] = item.name
        prize["rarity"] = rarity
    elif kind == "jackpot":
        user.coins += prize["coins"]
        user.dna_fragments += prize["dna"]
        user.diamonds += prize["diamonds"]
        user.save(update_fields=["coins", "dna_fragments", "diamonds"])
        _ledger(user, coins=prize["coins"], dna=prize["dna"], diamonds=prize["diamonds"])
        grant_speedup_card(user, prize["speedup"], count=1)


def _ledger(user: User, **kw) -> None:
    from game.ledger import record_gain

    record_gain(user, "wheel", **kw)

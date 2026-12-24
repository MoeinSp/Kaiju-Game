"""The luck wheels.

«گردونه‌ی روزانه»: one free spin per Tehran day for everybody. «گردونه‌ی طلایی»: a second one for gold
subscribers, with richer slices. Gold and diamonds are written at the real power cap and scaled with
the strongest kaiju; DNA still comes from the reward engine. Both have twelve slices whose amounts
and odds the player sees before spinning. A maxed daily spin averages about 500k gold and 10 diamonds;
the 3M gold and 100 diamond slices stay rare.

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

# A newcomer (owner 2026-12-23: easier and better for them only). Diamonds follow the power, so a
# first-week player's 100 became 16; for the first days a diamond slice pays at least this much, and the
# gold wheel pays as if the kaiju had NEWCOMER_GOLD_POWER.
NEWCOMER_DAYS = 14
NEWCOMER_DIAMONDS = {"daily": 60, "gold": 90}
NEWCOMER_GOLD_POWER = 6_000


def newcomer_days(user: User) -> int:
    """Days left of the newcomer's wheel (0: an ordinary player)."""
    import math

    from django.utils import timezone

    start = user.started_at or user.created_at
    if start is None:
        return 0
    left = NEWCOMER_DAYS - (timezone.now() - start).total_seconds() / 86_400
    return max(0, math.ceil(left))


def starter(user: User) -> bool:
    """A newcomer whose kaiju is still below the floor of the ordinary wheel: that floor paid 104,000 gold to
    somebody whose hunts pay 100, and dust they know nothing about (owner 2026-12-24)."""
    from game.rewards import FLOOR

    return newcomer_days(user) > 0 and Calc.for_user(user).power < FLOOR


def _starter_slices(power: int) -> list[dict]:
    """Only what the tutorial has already shown: gold, DNA, food, diamonds, speed-up cards and kaijus. The gold
    grows with the kaiju, so it meets the ordinary wheel about where that one begins."""
    from game.rewards import nice

    unit, dna = nice(max(2_000, power * 20)), nice(max(150, power // 5))
    return [
        {"kind": "coins", "amount": unit, "weight": 22},
        {"kind": "food", "tier": "small", "amount": 3, "weight": 14},
        {"kind": "dna", "amount": dna, "weight": 14},
        {"kind": "diamonds", "amount": 10, "weight": 10},
        {"kind": "coins", "amount": unit * 2, "weight": 12, "big": True},
        {"kind": "food", "tier": "medium", "amount": 1, "weight": 8, "big": True},
        {"kind": "speedup", "amount": 15, "count": 1, "weight": 6},
        {"kind": "dna", "amount": dna * 3, "weight": 5, "big": True},
        {"kind": "creature", "tier": "daily", "weight": 3, "big": True},
        {"kind": "coins", "amount": unit * 4, "weight": 3, "big": True},
        {"kind": "diamonds", "amount": 30, "weight": 2, "big": True},
        {"kind": "jackpot", "coins": unit * 6, "dna": dna * 4, "diamonds": 30, "speedup": 15, "weight": 1, "big": True},
    ]


def prize_power(user: User) -> int:
    """Strongest kaiju, floored like the other daily prizes and capped at the real game ceiling."""
    from game.rewards import FLOOR

    power = Calc.for_user(user).power
    return max(FLOOR, min(power, constants.real_kaiju_power_cap()))


def prize_calc(user: User) -> Calc:
    return Calc(prize_power(user))


def prize_scale(power: int) -> float:
    return prize_power_value(power) / constants.real_kaiju_power_cap()


def prize_power_value(power: int) -> int:
    from game.rewards import FLOOR

    return max(FLOOR, min(int(power or 0), constants.real_kaiju_power_cap()))


def _scaled_gold(calc: Calc, key: str, amount_at_cap: int, power: int) -> int:
    from game.rewards import RULES, nice

    rate = calc.rate(key) / RULES[key].gold
    return nice(amount_at_cap * prize_scale(power) * rate)


def _scaled_diamonds(amount_at_cap: int, power: int) -> int:
    return max(1, round(amount_at_cap * prize_scale(power)))


def _slices(which: str, calc: Calc, newcomer: bool = False) -> list[dict]:
    """Twelve slices, weights summing to 100. Gold and diamonds are written at the real
    power cap and scaled down with the player's power. DNA and dust still follow the
    reward engine. A maxed daily spin averages about 500k gold and 10 diamonds; the
    3M gold and 100 diamond slices stay rare. `newcomer`: see NEWCOMER_DAYS."""
    key = f"wheel_{which}"
    least = NEWCOMER_DIAMONDS[which] if newcomer else 1
    power = calc.power
    gold_power = max(power, NEWCOMER_GOLD_POWER) if newcomer and which == "gold" else power

    def coins(amount_at_cap: int, weight: int, **kw) -> dict:
        return {"kind": "coins", "amount": _scaled_gold(calc, key, amount_at_cap, gold_power), "weight": weight, **kw}

    def dna(share: float, weight: int, **kw) -> dict:
        return {"kind": "dna", "amount": calc.dna(key, share), "weight": weight, **kw}

    def diamonds(amount_at_cap: int, weight: int, **kw) -> dict:
        return {"kind": "diamonds", "amount": max(least, _scaled_diamonds(amount_at_cap, power)), "weight": weight, **kw}

    def jackpot(gold_at_cap: int, dna_share: float, diamond_at_cap: int, weight: int) -> dict:
        return {"kind": "jackpot", "coins": _scaled_gold(calc, key, gold_at_cap, gold_power),
                "dna": calc.dna(key, dna_share), "diamonds": max(least, _scaled_diamonds(diamond_at_cap, power)),
                "speedup": 60, "weight": weight, "big": True}

    if which == "gold":
        return [
            coins(1_200_000, 30),
            {"kind": "creature", "tier": "gold", "weight": 7, "big": True},
            dna(1, 10),
            diamonds(100, 6, big=True),
            {"kind": "dust", "amount": calc.mats(600), "weight": 11},
            coins(4_000_000, 3, big=True),
            {"kind": "speedup", "amount": 60, "count": 3, "weight": 6},
            {"kind": "equipment", "tier": "gold", "weight": 6, "big": True},
            diamonds(150, 2, big=True),
            {"kind": "skin_shards", "amount": 10, "weight": 8},
            dna(2.5, 8, big=True),
            jackpot(5_000_000, 3.1, 150, 3),
        ]
    return [
        coins(650_000, 24),
        {"kind": "creature", "tier": "daily", "weight": 7, "big": True},
        dna(1, 13),
        diamonds(100, 6, big=True),
        {"kind": "dust", "amount": calc.mats(250), "weight": 9},
        coins(3_000_000, 2, big=True),
        {"kind": "speedup", "amount": 60, "count": 1, "weight": 8},
        {"kind": "equipment", "tier": "daily", "weight": 5, "big": True},
        diamonds(100, 2, big=True),
        coins(1_600_000, 14, big=True),
        dna(4, 8, big=True),
        jackpot(3_000_000, 6, 100, 2),
    ]


def _card(minutes: int) -> str:
    return "کارت سرعت " + (f"{minutes // 60} ساعته" if minutes % 60 == 0 else f"{minutes} دقیقه‌ای")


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
        return ("" if p["count"] == 1 else f"{p['count']}× ") + _card(p["amount"])
    if kind == "food":
        return f"{p['amount']} {constants.XP_CAPSULES[p['tier']]['label']}"
    if kind == "creature":
        return "هیولای افسانه‌ای یا اساطیری" if p["tier"] == "gold" else "هیولای تصادفی"
    if kind == "equipment":
        return "تجهیز افسانه‌ای یا اساطیری" if p["tier"] == "gold" else "تجهیز تصادفی"
    return f"جک‌پات: {p['coins']:,} طلا + {p['dna']:,} دی‌ان‌ای + {p['diamonds']} الماس + {_card(p['speedup'])}"


def slices_for(which: str, calc: Calc, big_only: bool = False, newcomer: bool = False, start_power: int | None = None) -> list[dict]:
    """The slices with their label. The odds are for the draw only: no screen shows them (owner 2026-12-24);
    `off` is one that is out of today's big spin. `start_power`: the starter's daily wheel."""
    rows = _starter_slices(start_power) if start_power is not None and which == "daily" else _slices(which, calc, newcomer)
    for p in rows:
        p["big"] = p.get("big", False)
        if big_only and not p["big"]:
            p["weight"] = 0
        p["off"] = not p["weight"]
        p["label"] = _label(p)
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

    calc = prize_calc(user)
    row = streak(user)
    can = available(user)
    # the days filled on the way to the big spin; the seventh day itself still counts as seven after it
    filled = row % STREAK_DAYS if can else (row % STREAK_DAYS or STREAK_DAYS if row else 0)
    big = can and filled == STREAK_DAYS - 1
    from game.story import guided_step

    new, first = newcomer_days(user), starter(user)
    member = get_subscription_tier(user) == "gold"
    return {
        "newcomer_days": 0 if first else new,   # the starter's wheel has no «more diamonds» to promise
        "gold_hidden": guided_step(user) is not None and not member,   # nothing to sell in the middle of the tutorial
        "daily": {"available": can, "slices": slices_for("daily", calc, big, bool(new), _start_power(user)), "streak": filled,
                  "streak_need": STREAK_DAYS, "big": big},
        "gold": {"available": available(user, "gold"), "slices": slices_for("gold", calc, newcomer=bool(new)),
                 "member": member},
    }


def _start_power(user: User) -> int | None:
    return Calc.for_user(user).power if starter(user) else None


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

    calc = prize_calc(user)
    power, cup = calc.power, user.cup or 0
    rows = slices_for(which, calc, big, newcomer_days(user) > 0, _start_power(user))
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
    elif kind == "food":
        from game.creature import add_capsules

        add_capsules(user, prize["tier"], prize["amount"])
        user.save(update_fields=["xp_capsules"])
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

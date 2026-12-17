"""Daily luck wheel — power-scaled prizes with a long lucky tail.

One free spin per Tehran day (`consume_daily(..., "wheel_spin")`). Gold / DNA /
jackpot scale with active-creature power (and lightly with cups). High-power
players can hit up to ~1M gold or a mythic kaiju / mythic gear, but those are
rare weighted slots — most spins stay modest.
"""

from __future__ import annotations

import random

from django.db import transaction

from bio_lab.models import User
from bio_lab.repository import get_active_creature, lock_row
from game import constants
from game.buildings import grant_speedup_card
from game.creature import add_capsules, creature_power
from game.daily import check_missions, consume_daily
from game.equipment import get_equipped_items, roll_equipment
from game.lootbox import _roll_creature


# Power bands used for the prize table / docs. Soft edges — scale is continuous.
WHEEL_POWER_BANDS = (
    ("starter", 0, 1_200),
    ("mid", 1_200, 4_000),
    ("high", 4_000, 10_000),
    ("elite", 10_000, 999_999),
)


def _compute_user_scale(user: User) -> tuple[float, int, int]:
    """Power + cup → continuous scale factor for gold/DNA amounts."""
    active = get_active_creature(user)
    if active:
        power = max(400, creature_power(active, get_equipped_items(active)))
    else:
        power = 400

    cup = max(0, getattr(user, "cup", 0) or 0)
    # Soft curve so mid-game grows fast, late game still climbs toward the 1M cap
    # without linear explosion: power 500→1.0, 2500→~2.6, 8000→~5.5, 18000→~9.5
    power_factor = max(1.0, (power / 500.0) ** 0.70)
    cup_factor = 1.0 + min(1.5, cup / 2500.0)
    scale = power_factor * cup_factor
    return scale, power, cup


def _power_band(power: int) -> str:
    for key, lo, hi in WHEEL_POWER_BANDS:
        if lo <= power < hi:
            return key
    return "elite"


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


def _build_prize_pool(scale: float, power: int, cup: int) -> list[dict]:
    """Weighted pool. Approx % of a spin (weights sum ~100):

    coins 32% · dna 18% · diamonds 12% · speedup 10% · capsule 7% ·
    creature 8% · equipment 6% · mega gold 4% · jackpot 3%.
    """
    # Gold tiers — mega can reach ~1M at elite power (scale≈10 → 100k*10)
    coins_small = max(2_000, round(2_500 * scale))
    coins_med = max(6_000, round(8_000 * scale))
    coins_large = max(15_000, round(22_000 * scale))
    coins_mega = min(1_000_000, max(80_000, round(100_000 * scale)))

    dna_small = max(20, round(25 * scale * 0.7))
    dna_med = max(50, round(70 * scale * 0.7))
    dna_large = max(120, round(160 * scale * 0.7))

    if power < 1_500:
        capsule_tier, capsule_label = "small", "۳× غذای موش (XP)"
    elif power < 4_000:
        capsule_tier, capsule_label = "medium", "۳× غذای مرغ (XP)"
    else:
        capsule_tier, capsule_label = "large", "۳× غذای گربه (XP)"

    dia_small = random.choice([5, 8, 10])
    dia_med = random.choice([15, 20, 25])
    dia_large = random.choice([40, 50, 60])

    jackpot_coins = min(1_000_000, round(120_000 * scale))
    jackpot_dna = round(300 * scale * 0.7)
    jackpot_dia = 80

    creature_rarity = _roll_creature_rarity(cup, power)
    equip_rarity = _roll_equip_rarity(power)
    cr_fa = constants.RARITY_LABELS.get(creature_rarity, creature_rarity)
    eq_fa = constants.RARITY_LABELS.get(equip_rarity, equip_rarity)

    return [
        {"kind": "coins", "amount": coins_small, "weight": 18, "label": f"{coins_small:,} طلا"},
        {"kind": "coins", "amount": coins_med, "weight": 10, "label": f"{coins_med:,} طلا"},
        {"kind": "coins", "amount": coins_large, "weight": 4, "label": f"{coins_large:,} طلا (بسته بزرگ)"},
        {
            "kind": "coins", "amount": coins_mega, "weight": 4,
            "label": f"💰 گنج بزرگ: {coins_mega:,} طلا",
        },
        {"kind": "dna", "amount": dna_small, "weight": 10, "label": f"{dna_small:,} دی‌ان‌ای"},
        {"kind": "dna", "amount": dna_med, "weight": 5, "label": f"{dna_med:,} دی‌ان‌ای"},
        {"kind": "dna", "amount": dna_large, "weight": 3, "label": f"{dna_large:,} دی‌ان‌ای (ویال)"},
        {"kind": "diamonds", "amount": dia_small, "weight": 7, "label": f"{dia_small} الماس"},
        {"kind": "diamonds", "amount": dia_med, "weight": 3, "label": f"{dia_med} الماس"},
        {"kind": "diamonds", "amount": dia_large, "weight": 2, "label": f"{dia_large} الماس (صندوق جواهر)"},
        {"kind": "xp_capsule", "tier": capsule_tier, "count": 3, "weight": 7, "label": capsule_label},
        {"kind": "speedup", "amount": 15, "weight": 6, "label": "کارت سرعت ۱۵ دقیقه"},
        {"kind": "speedup", "amount": 30, "weight": 3, "label": "کارت سرعت ۳۰ دقیقه"},
        {"kind": "speedup", "amount": 60, "weight": 1, "label": "کارت سرعت ۱ ساعت"},
        {
            "kind": "creature", "rarity": creature_rarity, "weight": 8,
            "label": f"🐾 هیولای تصادفی ({cr_fa})!",
        },
        {
            "kind": "equipment", "rarity": equip_rarity, "weight": 6,
            "label": f"⚔️ تجهیزات تصادفی ({eq_fa})!",
        },
        {
            "kind": "jackpot",
            "coins": jackpot_coins,
            "dna": jackpot_dna,
            "diamonds": jackpot_dia,
            "speedup": 60,
            "capsule_tier": capsule_tier,
            "capsule_count": 5,
            "weight": 3,
            "label": (
                f"🎉 جک‌پات: {jackpot_coins:,} طلا + {jackpot_dna:,} دی‌ان‌ای "
                f"+ {jackpot_dia} الماس + کارت ۱ ساعته!"
            ),
        },
    ]


def describe_pool_for_power(power: int, cup: int = 0) -> list[dict]:
    """Static preview of amounts/weights for docs & admin."""
    power = max(400, int(power))
    cup = max(0, int(cup))
    power_factor = max(1.0, (power / 500.0) ** 0.70)
    cup_factor = 1.0 + min(1.5, cup / 2500.0)
    scale = power_factor * cup_factor
    pool = _build_prize_pool(scale, power, cup)
    total_w = sum(p["weight"] for p in pool)
    out = []
    for p in pool:
        out.append({
            "kind": p["kind"],
            "label": p["label"],
            "weight": p["weight"],
            "pct": round(100.0 * p["weight"] / total_w, 2),
            "amount": p.get("amount"),
            "rarity": p.get("rarity"),
            "coins": p.get("coins"),
            "dna": p.get("dna"),
            "diamonds": p.get("diamonds"),
        })
    return out


@transaction.atomic
def spin(user: User) -> dict:
    consume_daily(user, "wheel_spin")
    lock_row(user)

    scale, power, cup = _compute_user_scale(user)
    prizes = _build_prize_pool(scale, power, cup)
    weights = [p["weight"] for p in prizes]
    prize = random.choices(prizes, weights=weights, k=1)[0]

    _apply_prize(user, prize)
    prize["missions"] = check_missions(user, "wheel_spin")
    prize["power"] = power
    prize["scale"] = round(scale, 2)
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
    elif kind == "xp_capsule":
        tier = prize["tier"]
        count = prize.get("count", 1)
        add_capsules(user, tier, count)
        user.save(update_fields=["xp_capsules"])
    elif kind == "speedup":
        grant_speedup_card(user, prize["amount"], count=1)
    elif kind == "creature":
        rarity = prize["rarity"]
        creature = _roll_creature(user, rarity)
        rarity_fa = constants.RARITY_LABELS.get(rarity, rarity)
        elem_fa = constants.ELEMENT_WORDS.get(creature.element, creature.element)
        prize["label"] = f"🐾 هیولای جدید: [{rarity_fa}] {creature.name} ({elem_fa})"
        prize["creature_id"] = creature.id
        prize["creature_name"] = creature.name
        prize["rarity"] = rarity
    elif kind == "equipment":
        rarity = prize["rarity"]
        item = roll_equipment(user, rarity)
        rarity_fa = constants.RARITY_LABELS.get(rarity, rarity)
        prize["label"] = f"⚔️ تجهیزات جدید: [{rarity_fa}] {item.name}"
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
        add_capsules(user, prize["capsule_tier"], prize["capsule_count"])
        user.save(update_fields=["xp_capsules"])


def _ledger(user: User, **kw) -> None:
    from game.ledger import record_gain

    record_gain(user, "wheel", **kw)

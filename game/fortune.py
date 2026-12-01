"""«فال هیولا»: one fortune per player per Tehran day, across every group, always with a prize.

The prize is rolled FIRST and the line is picked to match it (game/fortune_texts.py).
Amounts come from TIERS by the card power (gear included) of the player's STRONGEST kaiju,
whichever one is active, and the fortune carries that kaiju's name.
"""

from __future__ import annotations

import datetime
import random
from typing import NamedTuple

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Creature, User
from bio_lab.repository import creature_name, lock_row
from game import constants
from game.creature import GameError

ACTION = "fortune"          # DailyActionLog key + ledger source (its cap lives in ENERGY_CAPS)
NEW_ACCOUNT_DAYS = 7        # younger accounts get the tier's gold instead of gems / golden


class Tier(NamedTuple):
    min_power: int
    coins: tuple[int, int]
    dna: tuple[int, int]
    dust: tuple[int, int]
    diamonds: tuple[int, int]
    energy: int
    cards: tuple[int, int]    # (how many, minutes each)
    golden: tuple[int, int]   # (gold, gems)


# The last tier is 15,500, not 16,000: a normal-element kaiju in 4 full titans tops out at 15,960.
TIERS = (
    Tier(0, (3_000, 8_000), (150, 400), (100, 250), (2, 4), 5, (1, 30), (40_000, 10)),
    Tier(1_000, (8_000, 20_000), (400, 1_000), (200, 500), (3, 5), 6, (1, 30), (80_000, 12)),
    Tier(2_500, (20_000, 50_000), (1_000, 2_500), (400, 900), (4, 7), 8, (2, 30), (200_000, 15)),
    Tier(5_000, (40_000, 100_000), (2_500, 5_000), (700, 1_500), (5, 9), 10, (1, 60), (400_000, 20)),
    Tier(8_000, (80_000, 180_000), (5_000, 9_000), (1_000, 2_200), (6, 11), 12, (2, 60), (750_000, 25)),
    Tier(11_000, (150_000, 350_000), (8_000, 18_000), (1_500, 3_500), (8, 15), 15, (3, 60), (1_500_000, 30)),
    Tier(12_500, (220_000, 450_000), (11_000, 22_000), (2_000, 4_000), (10, 17), 17, (4, 60), (2_000_000, 35)),
    Tier(14_000, (300_000, 580_000), (15_000, 28_000), (2_500, 5_000), (12, 20), 18, (5, 60), (2_600_000, 40)),
    Tier(15_500, (400_000, 750_000), (20_000, 36_000), (3_000, 6_000), (14, 24), 20, (6, 60), (3_500_000, 50)),
)

CHANCES = {"coins": 35, "dna": 25, "energy": 15, "speedup": 12, "dust": 8, "diamonds": 4, "golden": 1}


def tier_for(power: int) -> Tier:
    return next(t for t in reversed(TIERS) if power >= t.min_power)


def seconds_until_next() -> int:
    """Until the next Tehran midnight (the day game.daily.today_str() counts)."""
    now = timezone.localtime()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=1)
    return max(1, int((midnight - now).total_seconds()))


def _strongest(user: User) -> tuple[Creature, int] | None:
    """(the player's strongest kaiju, its card power): one gear query for the whole collection."""
    from game.creature import creature_power
    from game.equipment import equipped_items_map
    from game.research import attach_research

    creatures = list(Creature.objects.filter(owner=user).order_by("id"))
    if not creatures:
        return None
    attach_research(user, creatures)
    gear = equipped_items_map(creatures)
    powers = {c.id: creature_power(c, gear.get(c.id, [])) for c in creatures}
    best = max(creatures, key=lambda c: powers[c.id])
    return best, powers[best.id]


def _between(bounds: tuple[int, int]) -> int:
    """A random round number inside the bounds, both ends included."""
    lo, hi = bounds
    step = 1_000 if hi >= 50_000 else 100 if hi >= 5_000 else 10 if hi >= 250 else 1
    return random.randrange(lo, hi + 1, step)


def _is_new(user: User) -> bool:
    return bool(user.created_at) and timezone.now() - user.created_at < datetime.timedelta(days=NEW_ACCOUNT_DAYS)


def _roll_kind(user: User, tier: Tier) -> str:
    from game.energy import get_max_energy, sync_energy

    kind = random.choices(list(CHANCES), weights=list(CHANCES.values()), k=1)[0]
    if kind in ("diamonds", "golden") and _is_new(user):
        return "coins"
    if kind == "energy" and sync_energy(user) + tier.energy > get_max_energy(user):
        return "coins"   # the full prize wouldn't fit
    return kind


def _grant(user: User, kind: str, tier: Tier) -> dict:
    """Pay the prize onto the (locked) user and return its amounts."""
    from game.ledger import record_gain

    prize: dict[str, int] = {}
    if kind == "speedup":
        from game.buildings import grant_speedup_card

        prize["cards"], prize["minutes"] = tier.cards
        grant_speedup_card(user, prize["minutes"], count=prize["cards"])
        return prize
    if kind == "dust":
        from game import forge_mats

        prize["dust"] = _between(tier.dust)
        forge_mats.add(user, metal_dust=prize["dust"], source=ACTION)
        return prize
    if kind == "energy":
        from game.energy import get_max_energy

        # _roll_kind already synced the energy and checked that all of it fits
        prize["energy"] = tier.energy
        user.energy += tier.energy
        if user.energy >= get_max_energy(user):
            user.energy_updated_at = timezone.now()
        user.save(update_fields=["energy", "energy_updated_at"])
        return prize
    if kind == "golden":
        prize["coins"], prize["diamonds"] = tier.golden
    else:
        prize[kind] = _between(getattr(tier, kind))
    user.coins += prize.get("coins", 0)
    user.dna_fragments += prize.get("dna", 0)
    user.diamonds += prize.get("diamonds", 0)
    user.save(update_fields=["coins", "dna_fragments", "diamonds"])
    record_gain(user, ACTION, **prize)
    return prize


@transaction.atomic
def draw(user: User) -> dict:
    """Today's fortune. {"ok": False, "wait": seconds} when today's was already taken, else
    {"ok": True, "kind", "prize", "text", "name", "power"}. The text still holds «{k}», the
    place of the kaiju's name.

    The user row is locked first, so two taps (or two groups) at the same moment run one
    after the other and only the first one is paid."""
    from game.daily import consume_daily, get_daily_count
    from game.fortune_texts import lines_for

    lock_row(user)
    if get_daily_count(user, ACTION) >= constants.ENERGY_CAPS[ACTION]:
        return {"ok": False, "wait": seconds_until_next()}
    found = _strongest(user)
    if found is None:   # nothing is used up: they can come back today with a kaiju
        raise GameError("هنوز هیولایی نداری! توی پیوی ربات /start رو بزن و بعد فالت رو بگیر.")
    creature, power = found
    tier = tier_for(power)
    consume_daily(user, ACTION)
    kind = _roll_kind(user, tier)
    prize = _grant(user, kind, tier)
    return {
        "ok": True, "kind": kind, "prize": prize, "power": power,
        "text": random.choice(lines_for(kind, creature.element)),
        "name": creature_name(creature, mark=False),
    }

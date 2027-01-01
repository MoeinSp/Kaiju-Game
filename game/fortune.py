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

from bio_lab.models import User
from bio_lab.repository import creature_name, lock_row
from game import constants
from game.creature import GameError
from game.fairplay import strongest as _strongest

ACTION = "fortune"          # DailyActionLog key + ledger source (its cap lives in ENERGY_CAPS)
NEW_ACCOUNT_DAYS = 7        # younger accounts get the tier's gold instead of gems / golden


class Prizes(NamedTuple):
    """The sizes. Gold / دی‌ان‌ای are shares of the engine's «fortune» prize (game/rewards.py), dust is the
    amount at its PIVOT; the rest is the same for everybody."""
    coins: float = 1.0
    dna: float = 1.0
    spread: float = 0.4
    dust: tuple[int, int] = (700, 1_500)
    diamonds: tuple[int, int] = (5, 9)
    energy: int = 10
    cards: tuple[int, int] = (2, 60)       # (how many, minutes each)
    golden: tuple[float, int] = (6, 20)    # (share of the gold, gems)


PRIZES = Prizes()

CHANCES = {"coins": 35, "dna": 25, "energy": 15, "speedup": 12, "dust": 8, "diamonds": 4, "golden": 1}


def seconds_until_next() -> int:
    """Until the next Tehran midnight (the day game.daily.today_str() counts)."""
    now = timezone.localtime()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=1)
    return max(1, int((midnight - now).total_seconds()))


def _is_new(user: User) -> bool:
    if not user.created_at or timezone.now() - user.created_at >= datetime.timedelta(days=NEW_ACCOUNT_DAYS):
        return False
    from game.purchase import is_buyer

    return not is_buyer(user)


def _roll_kind(user: User) -> str:
    from game.energy import get_max_energy, sync_energy

    kind = random.choices(list(CHANCES), weights=list(CHANCES.values()), k=1)[0]
    if kind in ("diamonds", "golden") and _is_new(user):
        return "coins"
    if kind == "energy" and sync_energy(user) + PRIZES.energy > get_max_energy(user):
        return "coins"   # the full prize wouldn't fit
    return kind


def _grant(user: User, kind: str, power: int) -> dict:
    """Pay the prize onto the (locked) user and return its amounts."""
    from game.ledger import record_gain
    from game.rewards import Calc

    calc = Calc(power)
    prize: dict[str, int] = {}
    if kind == "speedup":
        from game.buildings import grant_speedup_card

        prize["cards"], prize["minutes"] = PRIZES.cards
        grant_speedup_card(user, prize["minutes"], count=prize["cards"])
        return prize
    if kind == "dust":
        from game import forge_mats

        prize["dust"] = calc.mats(random.randint(*PRIZES.dust))
        forge_mats.add(user, metal_dust=prize["dust"], source=ACTION)
        return prize
    if kind == "energy":
        from game.energy import get_max_energy

        # _roll_kind already synced the energy and checked that all of it fits
        prize["energy"] = PRIZES.energy
        user.energy += PRIZES.energy
        if user.energy >= get_max_energy(user):
            user.energy_updated_at = timezone.now()
        user.save(update_fields=["energy", "energy_updated_at"])
        return prize
    if kind == "golden":
        prize["coins"], prize["diamonds"] = calc.gold(ACTION, PRIZES.golden[0]), PRIZES.golden[1]
    elif kind == "diamonds":
        prize[kind] = random.randint(*PRIZES.diamonds)
    elif kind == "dna":
        prize[kind] = calc.roll_dna(ACTION, PRIZES.dna, PRIZES.spread)
    else:
        prize[kind] = calc.roll_gold(ACTION, PRIZES.coins, PRIZES.spread)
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
        raise GameError(constants.NO_KAIJU)
    creature, power = found
    consume_daily(user, ACTION)
    kind = _roll_kind(user)
    prize = _grant(user, kind, power)
    return {
        "ok": True, "kind": kind, "prize": prize, "power": power,
        "text": random.choice(lines_for(kind, creature.element)),
        "name": creature_name(creature, mark=False),
    }

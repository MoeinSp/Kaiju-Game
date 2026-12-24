"""Mugen Tower (برج موگن - 無限の塔) - Infinite Roguelike Tower.

Floors scale infinitely with challenging elemental guardians, milestone boss rewards,
and a global climbing leaderboard.
"""

from __future__ import annotations

import math
import random

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Creature, User
from game import constants, lab
from game.combat import resolve_duel
from game.creature import add_xp, effective_stats


MUGEN_MILESTONE_BOSSES: dict[int, tuple[str, str, str]] = {
    10: ("تایتان خاکستری دوزخ", "fire", "epic"),
    20: ("ارباب صاعقه‌های تاریک", "electric", "legendary"),
    30: ("کراکن اقیانوس خونین", "water", "legendary"),
    40: ("غول سنگی کوهستان مرگ", "earth", "legendary"),
    50: ("پادشاه آتشین جهنم", "fire", "mythic"),
    60: ("اژدهای توفان‌های کهن", "electric", "mythic"),
    70: ("شبح اعماق پوچی", "water", "mythic"),
    80: ("تایتان بلورین ویرانگر", "earth", "mythic"),
    90: ("ارباب شعله‌های ابدی", "fire", "mythic"),
    100: ("امپراتور بی‌همتای موگن", "electric", "mythic"),
}

GUARDIAN_PREFIXES = [
    "نگهبان", "روح شمشیرزن", "شبح سرگردان", "کالبد سنگی", "غول زره‌پوش", "شکارچی سایه‌ها", 
    "مار افعی", "اژدهای دوزخ", "تایتان کهن", "اهریمن باستانی", "ارباب تاریکی", "پادشاه خاکستر", 
    "دیو ویرانگر", "کراکن اعماق", "لویاتان طوفان", "شوالیه سیاه", "ققنوس شعله‌ور", "گرگ برفی"
]

GUARDIAN_SUFFIXES = [
    "سایه‌ها", "تاریکی مطلق", "خاکستری", "صخره‌های سرخ", "اعماق تاریک", "رعدآسا", "شعله‌ور", "مرداب سمی", 
    "جهنمی", "بلورین", "ویرانگر", "نفرین‌شده", "باستانی", "خونین", "پوچی", "کهن", "موگن", "کوهستان"
]

MUGEN_ENERGY_COST = 3  # was 5 when the bar was 50 (5 × 30/50)


TOWER_TOP_FLOOR = 100   # the LAST floor: clearing it finishes the tower (no floor 101+)
CURVE_KNEE = 60   # up to here the original curve; above it a straight climb to the top


def tower_done(floor: int | None) -> bool:
    """True once floor 100 is cleared. `mugen_tower_floor` is the NEXT floor to fight, so a
    finished climber sits at 101 (two players climbed past 100 before the cap — their rows
    may still say 571/431, and they count as finished too)."""
    return (floor or 1) > TOWER_TOP_FLOOR


def shown_floor(floor: int | None) -> int:
    """The floor a screen/leaderboard shows: never above the top (a finished climber is 100)."""
    return min(floor or 1, TOWER_TOP_FLOOR)


def cleared_floors(floor: int | None) -> int:
    return min(max(0, (floor or 1) - 1), TOWER_TOP_FLOOR)


def _curve(floor: int) -> int:
    return max(50, round(50 + (floor ** 1.32) * 40))


def floor_guardian_power(floor: int) -> int:
    """Power of floor N's guardian. Floors 1-60 follow the original curve; from there each
    guardian climbs in a straight line to the floor-100 ceiling, and the ceiling depends on
    whether the guardian's element CAN be countered:

    * fire / water / earth / electric — something beats each of them, so their line ends
      at MAX_KAIJU_POWER × the element advantage (11,500 × 1.2 = 13,800). On the top floors
      even a maxed kaiju has to bring the right element: that is the point of the tower.
    * crystal / plasma — no element beats them (constants.ELEMENT_STRONG_AGAINST), so the
      advantage can never help; their line ends at MAX_KAIJU_POWER, beatable by a maxed
      kaiju of any element (a tie goes to the challenger)."""
    if floor <= CURVE_KNEE:
        return _curve(floor)
    _name, element, _rarity = get_floor_guardian_info(floor)
    counterable = any(constants.is_strong_against(e, element) for e in constants.ELEMENTS)
    top = constants.MAX_KAIJU_POWER
    if counterable:
        top = int(top * constants.ELEMENT_ADVANTAGE_POWER_FACTOR)
    knee = _curve(CURVE_KNEE)
    step = (top - knee) / (TOWER_TOP_FLOOR - CURVE_KNEE)
    return round(knee + step * (min(floor, TOWER_TOP_FLOOR) - CURVE_KNEE))


def get_floor_guardian_info(floor: int) -> tuple[str, str, str]:
    """Get fixed name, element, and rarity for floor N."""
    if floor in MUGEN_MILESTONE_BOSSES:
        return MUGEN_MILESTONE_BOSSES[floor]
    
    if floor == 9:
        return "اختاپوس اساطیری اعماق", "water", "mythic"

    # Deterministic elements cycle across all 6 elements
    elems = constants.ELEMENTS
    elem = elems[(floor * 7 + 3) % len(elems)]

    # Deterministic rarity progression
    if floor >= 50:
        rarity = "mythic"
    elif floor >= 30:
        rarity = "legendary"
    elif floor >= 15:
        rarity = "epic"
    elif floor >= 5:
        rarity = "rare"
    else:
        rarity = "common"

    p = GUARDIAN_PREFIXES[(floor * 3) % len(GUARDIAN_PREFIXES)]
    s = GUARDIAN_SUFFIXES[(floor * 5 + 2) % len(GUARDIAN_SUFFIXES)]
    name = f"{p} {s}"
    return name, elem, rarity


def floor_guardian(floor: int) -> Creature:
    """Build ephemeral Creature for floor N guardian with fixed stats, name, element, and rarity."""
    from game.creature import base_share_for_rating

    p = floor_guardian_power(floor)
    share = base_share_for_rating(p)
    name, element, rarity = get_floor_guardian_info(floor)

    return Creature(
        name=f"{name} (طبقه {floor})",
        element=element,
        rarity=rarity,
        level=floor,
        base_hp=share,
        base_atk=share,
        base_def=share,
        base_spd=share,
    )


def floor_rewards(floor: int) -> dict:
    """Reward calculation for clearing floor N (Boss vs Regular Floor balance). Never above the
    top floor's: the guardian stops growing at 100, so the prize must too (before the cap,
    floor 570 paid 63M gold + 50 tickets for the same 13,800-power guardian as floor 100)."""
    floor = max(1, min(floor, TOWER_TOP_FLOOR))
    is_boss = (floor % 10 == 0)

    if is_boss:
        tier = floor // 10
        # Tickets requested by user:
        # Floors 10 to 50 -> 5 tickets
        # Floors 60 to 90 -> 20 tickets
        # Floor 100 -> 50 tickets
        if tier <= 5:
            tickets = 5
        elif tier <= 9:
            tickets = 20
        else: # tier == 10 (floor 100)
            tickets = 50

        diamonds = tier * 10
        if floor == 100:
            diamonds = 150

        # Massive Gold & دی‌ان‌ای spike for defeating milestone boss
        coins = round(20000 + (floor ** 2.7) * 2.3)
        dna = round(200 + (floor ** 2.2) * 2.1)
        xp_gain = 100 + floor * 15
        lab_xp = 50 + floor * 10
    else:
        tickets = 0
        diamonds = 0
        # Regular floors: moderate progression rewards
        coins = round(2000 + (floor ** 1.8) * 16)
        dna = round(20 + (floor ** 1.4) * 2.5)
        xp_gain = 30 + floor * 3
        lab_xp = 15 + floor * 2

    return {
        "coins": coins,
        "dna": dna,
        "diamonds": diamonds,
        "tickets": tickets,
        "xp": xp_gain,
        "lab_xp": lab_xp,
    }


def get_mugen_status(user: User) -> dict:
    """Summary of user's Mugen tower status, next floor boss, and leaderboard."""
    raw = getattr(user, "mugen_tower_floor", 1) or 1
    floor = shown_floor(raw)
    guardian = floor_guardian(floor)
    power = floor_guardian_power(floor)
    rewards = floor_rewards(floor)

    return {
        "floor": floor,
        "done": tower_done(raw),
        "guardian_name": guardian.name,
        "guardian_element": guardian.element,
        "guardian_power": power,
        "guardian_rarity": guardian.rarity,
        "rewards": rewards,
        "leaderboard": top_climbers(10),
    }


def top_climbers(limit: int) -> list[dict]:
    """Best climbers, `mugen_tower_floor` capped at 101 (finished) so the two who climbed past
    100 before the cap don't outrank everyone else who finishes.

    Ties on a floor go to whoever GOT there first (owner, 2026-11-24) — before this they went
    to the lower id, i.e. whoever registered first. `mugen_tower_cleared_at` is the moment of
    the last floor win, so it is exactly the time that floor was reached. It is nullable: rows
    from before the column existed (and anyone who never won a floor) have no time and rank
    after the timed ones. The time itself is NEVER shown — only used to break a tie.

    Each row's `mugen_tower_floor` is the SHOWN floor (<= 100) and `done` marks a finished
    climber."""
    from django.db.models import F, Value
    from django.db.models.functions import Least

    rows = list(
        User.objects.filter(mugen_tower_floor__gt=1)
        .annotate(_capped=Least("mugen_tower_floor", Value(TOWER_TOP_FLOOR + 1)))
        .order_by("-_capped", F("mugen_tower_cleared_at").asc(nulls_last=True), "id")[:limit]
        .values("id", "username", "first_name", "lab_name", "mugen_tower_floor")
    )
    for r in rows:
        r["done"] = tower_done(r["mugen_tower_floor"])
        r["mugen_tower_floor"] = shown_floor(r["mugen_tower_floor"])
    return rows


@transaction.atomic
def _duel(player_creature: Creature, floor: int):
    """(winner, log) of this floor: no luck in it, the same kaiju always gets the same answer."""
    return resolve_duel(
        player_creature,
        floor_guardian(floor),
        seed=floor * 10007 + player_creature.id,
        deterministic=True,
        power_b=floor_guardian_power(floor),
        boss_b=True,  # tower guardians: no execute/stun/berserk_exec
    )


def too_strong(user: User) -> tuple[int, int, int] | None:
    """(floor, the guardian's power, the active kaiju's power) while the next guardian cannot be beaten yet, else None.
    The tutorial sends the player to «ارتقا» then instead of into the same lost fight (game/story.py)."""
    from bio_lab.repository import get_active_creature
    from game import research
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    floor, creature = user.mugen_tower_floor or 1, get_active_creature(user)
    if creature is None or tower_done(floor):
        return None
    research.attach_research(user, creature)
    if _duel(creature, floor)[0] is creature:
        return None
    return floor, floor_guardian_power(floor), creature_power(creature, get_equipped_items(creature))


def fight_mugen_floor(user: User, player_creature: Creature) -> dict:
    """Fight the current floor guardian in Mugen Tower."""
    user = User.objects.select_for_update().get(id=user.id)
    player_creature = Creature.objects.select_for_update().get(id=player_creature.id)

    from game.energy import spend_energy
    from game.equipment import get_equipped_items
    from game.creature import creature_power
    from game.ledger import record_gain
    from game import research

    floor = getattr(user, "mugen_tower_floor", 1) or 1
    if tower_done(floor):
        from game.creature import GameError
        raise GameError(f"برج موگن رو تا طبقه‌ی {TOWER_TOP_FLOOR} کامل فتح کردی — این آخرین طبقه‌ست.")
    spend_energy(user, MUGEN_ENERGY_COST, "برج موگن")

    research.attach_research(user, player_creature)
    guardian = floor_guardian(floor)
    winner, log_text = _duel(player_creature, floor)
    won = winner is player_creature
    rew = floor_rewards(floor)
    player_power = creature_power(player_creature, get_equipped_items(player_creature))

    user_fields = ["energy", "energy_updated_at"]

    if won:
        user.mugen_tower_floor = floor + 1
        # the moment this floor was reached: the leaderboard's tie-break (top_climbers)
        user.mugen_tower_cleared_at = timezone.now()
        user.coins += rew["coins"]
        user.dna_fragments += rew["dna"]
        if rew["diamonds"]:
            user.diamonds += rew["diamonds"]
        if rew["tickets"]:
            user.biocrate_tickets = (user.biocrate_tickets or 0) + rew["tickets"]
        user_fields.extend(["mugen_tower_floor", "mugen_tower_cleared_at", "coins", "dna_fragments", "diamonds", "biocrate_tickets"])
        user.save(update_fields=user_fields)

        record_gain(
            user, "mugen_tower",
            coins=rew["coins"],
            dna=rew["dna"],
            diamonds=rew["diamonds"],
        )

        add_xp(player_creature, rew["xp"])
        player_creature.save()
        lab.add_lab_xp(user, rew["lab_xp"])
    else:
        user.save(update_fields=user_fields)
        # Small consolation XP on loss
        add_xp(player_creature, 10)
        player_creature.save()

    return {
        "won": won,
        "floor": floor,
        "guardian_name": guardian.name,
        "guardian_element": guardian.element,
        "guardian_power": floor_guardian_power(floor),
        "player_power": player_power,
        "log_text": log_text,
        "rewards": rew if won else None,
        "next_floor": floor + 1 if won else floor,
    }

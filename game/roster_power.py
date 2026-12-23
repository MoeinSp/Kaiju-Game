"""Exact card power for a whole roster, without building a Creature per kaiju.

Prices, rewards and the group-fight defender all ask «what is this account's
strongest kaiju right now?». Loading every model and then fetching gear one
creature at a time made that question take tens of seconds on a collection of
several thousand. This scan reads only the fields `creature_power` uses, one
gear query for the owner, and one research read, then runs the same formula.
"""

from __future__ import annotations

from bio_lab.models import Creature, Equipment, User
from game.creature import creature_power

# Fields creature_power / effective_stats / power_cap actually read.
_POWER_FIELDS = (
    "id", "owner_id", "element", "star_level",
    "base_hp", "base_atk", "base_def", "base_spd",
    "wings_lvl", "armor_lvl", "fangs_lvl", "poison_lvl",
    "shadow_level", "is_active",
)
_GEAR_FIELDS = ("id", "equipped_on_id", "slot", "rarity", "level", "perks")


class _Card:
    """Duck-typed creature: creature_power only touches these attributes."""

    __slots__ = _POWER_FIELDS + ("pk", "_research")

    def __init__(self, row: dict):
        for name in _POWER_FIELDS:
            setattr(self, name, row[name])
        self.pk = row["id"]
        self._research = None


class RosterScan:
    """Powers in the same order the roster query returned them."""

    __slots__ = ("order", "powers", "elements", "active")

    def __init__(self, order, powers, elements, active):
        self.order = order
        self.powers = powers
        self.elements = elements
        self.active = active


def scan_owner(user: User) -> RosterScan:
    """Card power of every creature `user` owns. Empty roster → empty scan."""
    from game import research
    from game.research import combat_bonuses

    rows = list(Creature.objects.filter(owner_id=user.id).values(*_POWER_FIELDS))
    if not rows:
        return RosterScan([], {}, {}, {})

    levels = research.research_levels(user)
    by_element: dict[str, dict | None] = {}
    if any(levels.values()):
        for row in rows:
            element = row["element"]
            if element not in by_element:
                by_element[element] = combat_bonuses(levels, element)

    gear: dict[int, list] = {row["id"]: [] for row in rows}
    for item in Equipment.objects.filter(owner_id=user.id, equipped_on_id__isnull=False).only(*_GEAR_FIELDS):
        bucket = gear.get(item.equipped_on_id)
        if bucket is not None:
            bucket.append(item)

    order: list[int] = []
    powers: dict[int, int] = {}
    elements: dict[int, str] = {}
    active: dict[int, bool] = {}
    for row in rows:
        card = _Card(row)
        card._research = by_element.get(row["element"])
        cid = row["id"]
        order.append(cid)
        powers[cid] = creature_power(card, gear[cid])
        elements[cid] = row["element"]
        active[cid] = bool(row["is_active"])
    return RosterScan(order, powers, elements, active)


def roster_powers(user: User) -> dict[int, int]:
    """{creature_id: card power} for the whole collection."""
    return scan_owner(user).powers


def best_power(user: User) -> int:
    """Strongest card power in the collection, or 0 when the player has none."""
    powers = roster_powers(user)
    return max(powers.values(), default=0)


def strongest_id(user: User) -> tuple[int, int] | None:
    """(creature_id, power) of the strongest kaiju. Ties keep the lower id."""
    scan = scan_owner(user)
    if not scan.powers:
        return None
    best_id = None
    best = None
    for cid in sorted(scan.powers):
        power = scan.powers[cid]
        if best is None or power > best:
            best_id, best = cid, power
    return best_id, best

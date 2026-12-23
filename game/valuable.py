"""Which kaiju would the player regret losing? Asked before a kaiju is eaten («بلعیدن»).

`hard` reasons are about THIS kaiju (in a team, starred, geared …): every one needs its own yes.
`soft` is only its rarity: a player feeding a pile of mythics says yes once per rarity.
Below mythic a kaiju counts only when the player put something into it. Its rarity or element alone is
not a reason: whole lists of 1★ crystal commons were blocked and players hated it (owner 2026-12-22).
"""

from __future__ import annotations

from typing import NamedTuple

from bio_lab.models import Creature, User
from game import constants

SOFT_RARITIES = ("mythic",)
MIN_STAR = 3
MIN_LEVEL = 30


class Worth(NamedTuple):
    hard: tuple[str, ...] = ()
    soft: tuple[str, ...] = ()

    @property
    def reasons(self) -> tuple[str, ...]:
        return self.hard + self.soft


def _places(user: User) -> dict[int, list[str]]:
    """creature id → where the player is using it right now (the busy ones can't be eaten anyway)."""
    from bio_lab.models import DefenseTeam, DungeonRun, Team, TournamentEntry

    out: dict[int, list[str]] = {}
    for model, label in ((Team, "توی تیم نبرد"), (DefenseTeam, "توی تیم دفاع")):
        for row in model.objects.filter(owner=user).values_list("slot1_id", "slot2_id", "slot3_id"):
            for cid in filter(None, row):
                out.setdefault(cid, []).append(label)
    for run in DungeonRun.objects.filter(user=user, status=DungeonRun.ACTIVE).only("state"):
        for member in (run.state or {}).get("team", []):
            out.setdefault(member["id"], []).append("وسط سیاه‌چال")
    for cid in TournamentEntry.objects.filter(user=user, place=0).exclude(creature=None).values_list("creature_id", flat=True):
        out.setdefault(cid, []).append("توی تورنومنت")
    return out


def judge(user: User, creatures: list[Creature]) -> dict[int, Worth]:
    """id → Worth, only for the valuable ones. A fixed number of queries for any list size."""
    from bio_lab.models import Equipment, SkillBook
    from game.roster_power import strongest_id

    if not creatures:
        return {}
    places = _places(user)
    ids = [c.id for c in creatures]
    gear: dict[int, int] = {}
    for cid in Equipment.objects.filter(owner=user, equipped_on_id__in=ids).values_list("equipped_on_id", flat=True):
        gear[cid] = gear.get(cid, 0) + 1
    skilled = {cid for cid, ranks in SkillBook.objects.filter(user=user, creature_id__in=ids).values_list("creature_id", "ranks") if ranks}
    top = strongest_id(user)
    out = {}
    for c in creatures:
        hard = list(places.get(c.id, ()))
        if top and top[0] == c.id:
            hard.append("قوی‌ترین هیولات")
        if c.shadow_level:
            hard.append(f"فرم سیاه {c.shadow_level}")
        if c.star_level >= MIN_STAR:
            hard.append(f"{c.star_level} ستاره")
        if c.level >= MIN_LEVEL:
            hard.append(f"سطح {c.level}")
        if gear.get(c.id):
            hard.append(f"{gear[c.id]} تجهیز پوشیده")
        if c.skin_key:
            hard.append("اسکین‌دار")
        if c.id in skilled:
            hard.append("آموزش‌دیده")
        if (c.custom_name or "").strip():
            hard.append("نام‌دار")
        soft = (constants.RARITY_LABELS[c.rarity].split()[-1],) if c.rarity in SOFT_RARITIES else ()
        if hard or soft:
            out[c.id] = Worth(tuple(hard), soft)
    return out

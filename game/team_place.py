"""«جاش بده توی تیم» — right after the player makes a creature active.

The arena and the dungeon fight with the «تیم حمله», not with the active creature. With a free
seat the new one joins by itself (defense.adopt_active). With a full team the player used to read
a warning and had to find the team screen alone; new players got lost there (owner, 2026-12-22).
Now the bot and the Mini App ask at once: who leaves the attack or defense team for it? One tap
and it is in. The rules live here; the screens only draw `offer` and call `put`.
"""

from __future__ import annotations

from django.db import transaction

from bio_lab.models import Creature, DefenseTeam, Team, User
from bio_lab.repository import creature_name
from game import attack_team, defense
from game.creature import GameError

ATTACK, DEFENSE = "a", "d"


def after_select(user: User, creature: Creature) -> tuple[str | None, dict | None]:
    """(note, offer) for a creature just made active. It joins the attack team by itself when there
    is room; `offer` is set only when that team is full without it."""
    note = defense.adopt_active(user, creature)
    if creature.id in attack_team.member_ids(user):
        return note, None
    return None, offer(user, creature)


def offer(user: User, creature: Creature) -> dict:
    """Who could make room: {"creature", "power", "attack": [(creature, power)…], "defense": the same
    or None when it already defends, "defense_free": empty defense seats}. Slot order."""
    attack_ids, defense_ids = attack_team.member_ids(user), defense.member_ids(user)
    by_id = {c.id: c for c in Creature.objects.filter(owner=user, id__in=attack_ids + defense_ids)}

    def rows(ids):
        return [(by_id[i], defense.power_of(user, by_id[i])) for i in ids if i in by_id]

    defends = creature.id in defense_ids
    return {
        "creature": creature, "power": defense.power_of(user, creature), "attack": rows(attack_ids),
        "defense": None if defends else rows(defense_ids),
        "defense_free": 0 if defends else defense.MAX_SLOTS - len(defense_ids),
    }


def weakest_id(members: list[tuple[Creature, int]]) -> int | None:
    """The one member that is clearly the weakest; None when there is no such one."""
    low = sorted(members, key=lambda m: m[1])
    return low[0][0].id if len(low) > 1 and low[0][1] < low[1][1] else None


def put(user: User, creature_id: int, kind: str, out_id: int = 0) -> str:
    """Seat the creature in the attack ("a") or defense ("d") team, in the place of `out_id`
    (0 = a free seat). A repeated tap changes nothing. Returns what to tell the player (plain text)."""
    if kind not in (ATTACK, DEFENSE):
        raise GameError("این تیم پیدا نشد.")
    creature = Creature.objects.filter(id=creature_id, owner=user).first()
    if creature is None:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    model, rules = (Team, attack_team) if kind == ATTACK else (DefenseTeam, defense)
    title, yours = ("تیم حمله", "تیم حمله‌ت") if kind == ATTACK else ("تیم دفاع", "تیم دفاعت")
    name, gone = creature_name(creature, mark=False), None
    model.objects.get_or_create(owner=user)
    with transaction.atomic():   # the row lock keeps two quick taps from taking two members out
        model.objects.select_for_update().get(owner=user)
        members = rules.member_ids(user)
        if creature.id not in members:
            if out_id:
                if out_id not in members:
                    raise GameError(f"{yours} عوض شده؛ دوباره انتخاب کن.")
                gone = Creature.objects.get(id=out_id)
                members[members.index(out_id)] = creature.id
            elif len(members) < rules.MAX_SLOTS:
                members.append(creature.id)
            else:
                raise GameError(f"{yours} پره؛ بگو کی بره بیرون.")
            team = model.objects.get(owner=user)
            team.slot1_id, team.slot2_id, team.slot3_id = (members + [None, None, None])[:3]
            team.save(update_fields=["slot1", "slot2", "slot3", "updated_at"])
    text = (f"«{name}» جای «{creature_name(gone, mark=False)}» اومد توی {title}." if gone
            else f"«{name}» الان توی {yours} هست.")
    if kind == ATTACK and creature.id not in {c.id for c in defense.attack_team(user)}:
        text += (f" توی سیاه‌چال می‌جنگه، ولی توی آرنا فقط {defense.ATTACK_SLOTS} هیولای قوی‌ترِ تیم می‌جنگن؛ "
                 "قوی‌ترش کن تا اونجا هم بیاد.")
    return text

"""«تیم دفاع» — up to two creatures that defend a player in the arena and in group «اتک».

When someone attacks (a search, a held card, a revenge), `pick_defender` chooses, among the
defense team, the creature that does best against the ATTACKER's creature under the game's
one duel rule (constants.duel_attacker_wins: higher effective power wins, ×1.20 for the
element-advantaged side, a tie goes to the attacker):

  1. one that WINS, if any — the one with the widest margin;
  2. otherwise the one that loses by the least.

The pick is re-made every time the attacker's creature changes («تعویض»), and once more at the
fight itself: the defender is ALWAYS the team's best answer to the creature that really
attacks (owner's rule, 2026-11-06). When the pick changes, the attacker is told why
(`swap_note`) — the new face is another member of the same defense team.

A creature busy elsewhere (mine, mission, cave) doesn't defend. A creature may be in both the
normal Team and the defense team. No defense team (or every member busy) → the active
creature defends, exactly as before.
"""

from __future__ import annotations

from bio_lab.models import Creature, DefenseTeam, User
from game import constants
from game.creature import GameError, creature_power

MAX_SLOTS = 2   # was 3 until 2026-11-06; older teams keep their two strongest (member_ids)

# The arena and group «اتک» fight with ATTACK_SLOTS of the «تیم حمله» only (the dungeon,
# black dungeon, tower and hunt use all 3). The fighter is the ACTIVE creature, and any
# creature could be made active from the collection, which walked round the cap (owner,
# 2026-11-15: «همون 2 باشه، روش دور زدنشو ببند»). So: a swap may only pick one of these two,
# and before a fight an active creature outside them is replaced by the first free one.
# The two are the team's STRONGEST two, not slots 1–2: the slot order is invisible to the
# player (the team screen listed members in another order), so a 5★ added third never
# fought and the arena kept swapping it for a weak kaiju (report 2026-11-15).
ATTACK_SLOTS = 2


def attack_team(user: User) -> list[Creature]:
    """The creatures allowed to fight in the arena / group «اتک»: the two strongest of the
    team (power with gear + research), kept in team order; ties keep the earlier slot."""
    from bio_lab.repository import team_choices

    team = list(team_choices(user, limit=3))
    if len(team) <= ATTACK_SLOTS:
        return team
    order = {c.id: i for i, c in enumerate(team)}
    best = sorted(team, key=lambda c: (-power_of(user, c), order[c.id]))[:ATTACK_SLOTS]
    keep = {c.id for c in best}
    return [c for c in team if c.id in keep]


def adopt_active(user: User, creature: Creature) -> str | None:
    """The player made `creature` active by hand. The arena and the dungeon fight with the «تیم حمله»,
    not the active creature, so a kaiju picked from the collection used to be swapped back without a
    word (report 2026-12-05: «خود به خود تغییرش میده»). When the team has room it joins the team; the
    arena's cap of ATTACK_SLOTS stays. Returns a plain note when it is in the team but still won't
    fight there; a FULL team is asked about instead (game/team_place.py)."""
    from game import attack_team as team_mod

    members = team_mod.member_ids(user)
    if creature.id not in members and len(members) < team_mod.MAX_SLOTS:
        members = team_mod.toggle(user, creature.id)
    if creature.id not in members or creature.id in {c.id for c in attack_team(user)}:
        return None
    return (f"توی آرنا فقط {ATTACK_SLOTS} هیولای قوی‌ترِ «تیم حمله» می‌جنگن و این یکی سومیه؛ "
            "توی آرنا یکی از اون دو تا جاش می‌جنگه.")


def check_attack_pick(user: User, creature_id: int) -> None:
    """A «تعویض» pick must be one of the two (a hand-made callback could name any creature)."""
    if creature_id not in {c.id for c in attack_team(user)}:
        raise GameError(f"توی آرنا و اتک گروه فقط {ATTACK_SLOTS} هیولای قوی‌ترِ «تیم حمله» می‌جنگن؛ "
                        "این هیولا رو اول توی تیم حمله بذار.")


def ensure_attack_fighter(user: User) -> Creature | None:
    """The creature that fights an arena / group «اتک» battle: the active one when it is one of
    the attack team's two; otherwise the first free one of them is made active (what a
    «تعویض» would do). Raises GameError when both are busy (mine / breeding cave)."""
    from game.creature import set_active_creature
    from game.workers import creature_status

    allowed = attack_team(user)
    active = Creature.objects.filter(owner=user, is_active=True).first()
    if not allowed or (active is not None and active.id in {c.id for c in allowed}):
        return active
    for c in allowed:
        if creature_status(user, c) is None:
            return set_active_creature(user, c.id)
    raise GameError(f"هر {ATTACK_SLOTS} هیولای قوی‌ترِ «تیم حمله»ت مشغولن (معدن یا غار)؛ "
                    "یکی رو آزاد کن یا تیم حمله‌ت رو عوض کن.")


def _slots(team: DefenseTeam) -> list[int]:
    return [cid for cid in (team.slot1_id, team.slot2_id, team.slot3_id) if cid is not None]


def member_ids(user: User) -> list[int]:
    """The defense team, pruned to creatures the player still owns (fused / transferred ones
    drop out and the cleanup is saved)."""
    team = DefenseTeam.objects.filter(owner=user).first()
    if team is None:
        return []
    ids = _slots(team)
    owned = {c.id: c for c in Creature.objects.filter(owner=user, id__in=ids)}
    valid = [cid for cid in ids if cid in owned]
    if len(valid) > MAX_SLOTS:   # a team picked under the old cap of 3: keep its strongest two
        strongest = set(sorted(valid, key=lambda cid: power_of(user, owned[cid]), reverse=True)[:MAX_SLOTS])
        valid = [cid for cid in valid if cid in strongest]
    if valid != ids:
        team.slot1_id, team.slot2_id, team.slot3_id = (valid + [None, None, None])[:3]
        team.save(update_fields=["slot1", "slot2", "slot3", "updated_at"])
    return valid


def swap_note(old_name: str, new_name: str, new_element: str | None, plain: bool = False) -> str:
    """What the attacker reads when the defender changes under their eyes (a swap of theirs made
    another member of the target's defense team the better answer). `plain`: the Mini App —
    no HTML, no emoji."""
    if plain:   # the bare word: no Premium emoji tag in the Mini App
        elem = constants.ELEMENT_WORDS.get(new_element, "") if new_element else ""
    else:
        elem = constants.element_label(new_element) if new_element else ""
    elem_tag = f" ({elem})" if elem else ""
    if plain:
        return (f"مدافع حریف عوض شد: «{new_name}»{elem_tag} هم عضو تیم دفاع همین حریفه و در برابر هیولای تو "
                f"بهتر دفاع می‌کنه، برای همین جای «{old_name}» اومد. ربات همیشه بهترین مدافع تیم دفاع رو می‌فرسته.")
    return (f"🛡 <b>مدافع حریف عوض شد!</b>\n<blockquote>«{new_name}»{elem_tag} هم عضو <b>تیم دفاع</b> همین حریفه "
            f"و در برابر هیولای تو بهتر دفاع می‌کنه، برای همین جای «{old_name}» اومد وسط.\n"
            f"<i>ربات همیشه بهترین مدافع تیم دفاع رو در برابر هیولای مهاجم می‌فرسته.</i></blockquote>")


def toggle(user: User, creature_id: int) -> list[int]:
    """Add the creature to the defense team, or take it out. Returns the new member ids."""
    if not Creature.objects.filter(id=creature_id, owner=user).exists():
        raise GameError("این موجود توی کلکسیون تو نیست.")
    team, _ = DefenseTeam.objects.select_for_update().get_or_create(owner=user)
    members = member_ids(user)
    if creature_id in members:
        members = [m for m in members if m != creature_id]
    else:
        if len(members) >= MAX_SLOTS:
            raise GameError(f"تیم دفاع پره! (حداکثر {MAX_SLOTS} هیولا) — اول یکی رو بردار.")
        members.append(creature_id)
    team.refresh_from_db()
    team.slot1_id, team.slot2_id, team.slot3_id = (members + [None, None, None])[:3]
    team.save(update_fields=["slot1", "slot2", "slot3", "updated_at"])
    return members


def power_of(owner: User, creature: Creature) -> int:
    """The creature's fighting power with gear and the owner's research — what the duel uses."""
    from game import research
    from game.equipment import get_equipped_items

    research.attach_research(owner, creature)
    return creature_power(creature, get_equipped_items(creature))


def _available(owner: User) -> list[Creature]:
    """Defense-team members that are free to fight; falls back to the active creature."""
    from game.workers import creature_status

    ids = member_ids(owner)
    pool = []
    if ids:
        by_id = {c.id: c for c in Creature.objects.filter(owner=owner, id__in=ids)}
        pool = [by_id[i] for i in ids if i in by_id and (by_id[i].is_active or creature_status(owner, by_id[i]) is None)]
    if not pool:
        active = Creature.objects.filter(owner=owner, is_active=True).first()
        pool = [active] if active is not None else []
    return pool


def pick_defender(owner: User, attacker_creature: Creature | None = None, attacker_power: int | None = None,
                  prefer_id: int | None = None) -> tuple[Creature | None, int]:
    """(creature, power) that defends `owner` against `attacker_creature`. `prefer_id` keeps
    the defender already shown on a card, as long as it can still defend."""
    c, p = _pick_defender(owner, attacker_creature, attacker_power, prefer_id)
    if c is not None:
        from game import serums

        p = round(p * serums.peek(owner, "shell"))   # «سرم پوسته»: every card shows what attack() will fight
    return c, p


def _pick_defender(owner: User, attacker_creature: Creature | None, attacker_power: int | None,
                   prefer_id: int | None) -> tuple[Creature | None, int]:
    pool = _available(owner)
    if not pool:
        return None, 0
    if prefer_id is not None:
        for c in pool:
            if c.id == prefer_id:
                return c, power_of(owner, c)
    powered = [(c, power_of(owner, c)) for c in pool]
    if attacker_creature is None or len(powered) == 1:
        return max(powered, key=lambda cp: cp[1])
    if attacker_power is None:
        attacker_power = power_of(attacker_creature.owner, attacker_creature)
    a_elem = attacker_creature.element

    def score(cp):
        c, p = cp
        ea, eb = constants.effective_duel_powers(attacker_power, a_elem, p, c.element)
        return (eb > ea, eb - ea, p)

    return max(powered, key=score)


def group_fight_defender(owner: User, attacker_creature: Creature | None, attacker_power: int | None) -> Creature | None:
    """Group «اتک» defender. A defense team weaker than 80% of the account's two strongest
    creatures does not fight: the better of those two does, and nobody is unassigned
    (they still fight even if they are in a mine / cave / dispatch).

    The 80% check uses only members that can actually show up. Counting a busy mythic on
    the roster inflated the sum, then `pick_defender` skipped it, so a weak active fought
    and fake accounts farmed group gold (player reports, 2026-11-25)."""
    from game.roster_power import scan_owner
    from game.workers import busy_creature_ids

    scan = scan_owner(owner)
    if not scan.order:
        return None
    powers = scan.powers
    ranked = sorted(scan.order, key=lambda cid: powers[cid], reverse=True)
    top = ranked[:2]
    top_sum = sum(powers[cid] for cid in top)
    ids = member_ids(owner)
    busy = busy_creature_ids(owner)   # mine + cave + dispatch (active is never in here)
    if ids:
        team = [cid for cid in ids if cid in powers and cid not in busy]
    else:
        team = [cid for cid in scan.order if scan.active.get(cid)][:1]
    team_sum = sum(powers[cid] for cid in team)
    if top_sum <= 0 or team_sum * 5 >= top_sum * 4:
        creature, _power = pick_defender(owner, attacker_creature, attacker_power)
        return creature
    if attacker_creature is None or len(top) == 1:
        chosen_id = max(top, key=lambda cid: powers[cid])
    else:
        if attacker_power is None:
            attacker_power = powers.get(attacker_creature.id) or power_of(attacker_creature.owner, attacker_creature)
        a_elem = attacker_creature.element

        def score(cid):
            p = powers[cid]
            ea, eb = constants.effective_duel_powers(attacker_power, a_elem, p, scan.elements[cid])
            return (eb > ea, eb - ea, p)

        chosen_id = max(top, key=score)
    return Creature.objects.filter(id=chosen_id, owner=owner).first()

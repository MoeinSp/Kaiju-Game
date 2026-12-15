import random

from django.db import transaction

from bio_lab.models import Creature, Equipment, User
from bio_lab.repository import lock_row
from game import constants, lab
from game.buildings import is_built, star_cap
from game.creature import GameError, InsufficientGoldError
from game.equipment import equipment_power, get_equipped_items, rarity_rank

FUSION_BUILDING = "fusion_lab"


def assert_fusion_available(user: User) -> None:
    if not is_built(user, FUSION_BUILDING):
        raise GameError("اول باید 🔮 تالار ادغام رو از «🏗 ساختمون‌ها» بسازی.")


def ready_pairs(user: User) -> list[dict]:
    """Every (species, star) group the player owns two or more of, i.e. every pair
    they could fuse right now. Powers the fusion screen so a player is shown what
    they *can* do instead of hunting for a valid pair themselves.

    Returns [] when the lab isn't built — the caller explains that separately."""
    if not is_built(user, FUSION_BUILDING):
        return []

    from game.workers import busy_creature_ids

    busy = busy_creature_ids(user)  # creatures mining or in the cave can't be fused
    cap = star_cap(user)
    # fusion identity is (name, rarity, star): two creatures only fuse if all three
    # match, so rarity is preserved up the whole 1★→5★ pyramid (16 same-rarity base
    # creatures for one 5★).
    groups: dict[tuple[str, str, int], list[Creature]] = {}
    for creature in Creature.objects.filter(owner=user, star_level__lt=cap).order_by("-level"):
        if creature.id in busy:
            continue
        groups.setdefault((creature.name, creature.rarity, creature.star_level), []).append(creature)

    pairs = []
    for (name, rarity, star), members in groups.items():
        if len(members) < 2:
            continue
        pairs.append(
            {
                "name": name,
                "rarity": rarity,
                "star": star,
                "count": len(members),
                "parent_a": members[0],  # highest level first, so fusing keeps the best
                "parent_b": members[1],
            }
        )
    pairs.sort(key=lambda p: (-p["star"], p["name"]))
    return pairs


def fusion_partners_annotated(user: User, creature: Creature) -> list[tuple[Creature, bool]]:
    """Like fusion_partners but INCLUDES busy same-species/star creatures, each tagged
    (creature, is_busy). The picker shows busy ones marked «مشغول» and unselectable
    instead of hiding them."""
    if not is_built(user, FUSION_BUILDING) or creature.star_level >= star_cap(user):
        return []
    from game.workers import busy_creature_ids

    busy = busy_creature_ids(user)
    return [
        (c, c.id in busy)
        for c in Creature.objects.filter(
            owner=user, name=creature.name, rarity=creature.rarity, star_level=creature.star_level
        ).exclude(id=creature.id).order_by("-level")
    ]


def fusion_partners(user: User, creature: Creature) -> list[Creature]:
    """Everything this creature can legally fuse with: same species name, same
    rarity, same star. Powers the picker UI so a player never gets offered an
    invalid pair. Empty when the fusion lab isn't built or the creature is already
    at the player's main-hall-derived star cap."""
    if not is_built(user, FUSION_BUILDING):
        return []
    if creature.star_level >= star_cap(user):
        return []
    from game.workers import busy_creature_ids

    busy = busy_creature_ids(user)
    return [
        c for c in Creature.objects.filter(
            owner=user, name=creature.name, rarity=creature.rarity, star_level=creature.star_level
        ).exclude(id=creature.id).order_by("-level")
        if c.id not in busy
    ]


def _better_equip(a: Equipment, b: Equipment) -> Equipment:
    """Stronger piece wins: power → rarity → level. Tie → keep `a`."""
    pa, pb = equipment_power(a), equipment_power(b)
    if pa != pb:
        return a if pa > pb else b
    ra, rb = rarity_rank(a.rarity), rarity_rank(b.rarity)
    if ra != rb:
        return a if ra > rb else b
    return a if a.level >= b.level else b


def _transfer_parent_gear(child: Creature, parent_a: Creature, parent_b: Creature) -> dict:
    """Per-slot: sole wearer keeps it on the child; both wearing → stronger stays,
    weaker returns to inventory. Nothing is deleted. Titan/cosmic transfer the same way."""
    by_slot: dict[str, list[Equipment]] = {s: [] for s in constants.EQUIPMENT_SLOTS}
    for item in get_equipped_items(parent_a) + get_equipped_items(parent_b):
        if item.slot in by_slot:
            by_slot[item.slot].append(item)
    kept: list[Equipment] = []
    returned: list[Equipment] = []
    for slot in constants.EQUIPMENT_SLOTS:
        items = by_slot[slot]
        if not items:
            continue
        if len(items) == 1:
            winner, losers = items[0], []
        else:
            # at most one piece per parent per slot
            a, b = items[0], items[1]
            winner = _better_equip(a, b)
            losers = [b if winner is a else a]
        winner.equipped_on = child
        winner.save(update_fields=["equipped_on"])
        kept.append(winner)
        for loser in losers:
            loser.equipped_on = None
            loser.save(update_fields=["equipped_on"])
            returned.append(loser)
    return {"kept": kept, "returned": returned}


@transaction.atomic
def fuse(user: User, parent_a: Creature, parent_b: Creature) -> tuple[Creature, dict]:
    """Burns both parents (gold cost, permanent deletion) and forges one creature a
    star above them. Both parents must be the SAME species at the SAME star — that
    restriction is what makes 1★→5★ a collection goal instead of a side effect of
    fusing whatever's lying around. The child keeps both parents' XP.

    Returns (child, gear) where gear is {"kept": [...], "returned": [...]} — every
    equipped piece is either worn by the child or back in the player's inventory."""
    # lock the player and BOTH parents: two confirms at once used to forge two children
    # from one pair (and pay once). The loser of the race now finds the parents gone.
    lock_row(user)
    locked = {
        c.id: c
        for c in Creature.objects.select_for_update().filter(id__in=[parent_a.id, parent_b.id])
    }
    if parent_a.id != parent_b.id and len(locked) != 2:
        raise GameError("این دو هیولا دیگه در دسترس نیستن (شاید همین الان ترکیب شدن).")
    parent_a, parent_b = locked.get(parent_a.id, parent_a), locked.get(parent_b.id, parent_b)
    assert_fusion_available(user)
    if parent_a.owner_id != user.id or parent_b.owner_id != user.id:
        raise GameError("هر دو موجود باید مال خودت باشن.")
    if parent_a.id == parent_b.id:
        raise GameError("نمی‌تونی یه موجود رو با خودش ترکیب کنی.")
    if parent_a.name != parent_b.name:
        raise GameError("فقط دو هیولای هم‌نوع (با اسم یکسان) با هم ترکیب می‌شن.")
    if parent_a.rarity != parent_b.rarity:
        raise GameError("هر دو هیولا باید نایابیِ یکسان داشته باشن (مثلاً هر دو اساطیری).")
    if parent_a.star_level != parent_b.star_level:
        raise GameError("هر دو هیولا باید ستاره‌ی یکسان داشته باشن.")

    # a busy parent (working a mine, or in the cave) can't be consumed by fusion —
    # free it first, otherwise a stationed/breeding creature would vanish mid-task
    from game.workers import busy_creature_ids, creature_status

    busy = busy_creature_ids(user)
    for p in (parent_a, parent_b):
        if p.id in busy:
            reason = creature_status(user, p) or "مشغول"
            raise GameError(
                f"«{p.name}» الان مشغوله ({reason}) و نمی‌شه فیوژنش کرد. "
                "اول از معدن/غار آزادش کن، بعد دوباره امتحان کن."
            )

    cap = star_cap(user)
    if parent_a.star_level >= cap:
        raise GameError(
            f"سقف ستاره‌ی فعلی تو {cap}⭐ ـه — برای رسیدن به {parent_a.star_level + 1}⭐ باید "
            f"🔮 تالار ادغام رو به سطح {parent_a.star_level + 1} ارتقا بدی."
        )
    # rarity is now a fixed fusion-identity dimension, so the child keeps it (no
    # random tier upgrade) — that's what makes the same-name+same-rarity pyramid work
    rarity = parent_a.rarity
    cost = constants.fusion_cost(parent_a.star_level, rarity)
    from game import alchemy_buffs

    free_fuse = alchemy_buffs.consume_charge(user, "fusion_free")
    if free_fuse:
        cost = 0
    if user.coins < cost:
        raise InsufficientGoldError(
            f"طلا کافی نداری! فیوژن این جفت <b>{cost:,}</b> طلا می‌خواد (الان {user.coins:,} داری).",
            need=cost, have=user.coins,
        )

    if cost:
        user.coins -= cost
        user.save(update_fields=["coins"])

    star_level = parent_a.star_level + 1  # both parents share a star, verified above

    child_level = max(parent_a.level, parent_b.level)
    # Base stats are CANONICAL for the child's rarity+level — fusion no longer compounds
    # base stats across generations (that's what let two 'maxed' mythics differ by ~25%).
    # Fusion's payoff is the higher star tier (star_mult in effective_stats) + the raised
    # level ceiling + carried-over body parts + the XP refund below, not inflated bases.
    canon = constants.canonical_base_stats(rarity, child_level)

    child = Creature.objects.create(
        owner=user,
        name=parent_a.name,  # same species in, same species out — only the star climbs
        element=random.choice([parent_a.element, parent_b.element]),
        rarity=rarity,
        star_level=star_level,
        level=child_level,
        xp=parent_a.xp + parent_b.xp,
        base_hp=canon["base_hp"],
        base_atk=canon["base_atk"],
        base_def=canon["base_def"],
        base_spd=canon["base_spd"],
        # carry over the BEST body-part upgrades — the old code dropped these to 0,
        # so every gold spent upgrading fangs/armor/wings/poison was lost on fusion
        fangs_lvl=max(parent_a.fangs_lvl, parent_b.fangs_lvl),
        armor_lvl=max(parent_a.armor_lvl, parent_b.armor_lvl),
        wings_lvl=max(parent_a.wings_lvl, parent_b.wings_lvl),
        poison_lvl=max(parent_a.poison_lvl, parent_b.poison_lvl),
        is_active=True,
    )

    # the weaker parent's build is otherwise lost (child keeps the STRONGER one's
    # max stats/parts); refund a modest slice of its investment as XP to the child
    from game.creature import add_xp, creature_power

    weaker = parent_a if creature_power(parent_a) <= creature_power(parent_b) else parent_b
    weak_parts = weaker.fangs_lvl + weaker.armor_lvl + weaker.wings_lvl + weaker.poison_lvl
    xp_refund = (weak_parts * constants.FUSION_WEAK_XP_PER_PART_LEVEL
                 + weaker.level * constants.FUSION_WEAK_XP_PER_LEVEL)
    if xp_refund > 0:
        add_xp(child, xp_refund)
        child.save()

    # move gear BEFORE deleting parents — Equipment.equipped_on is SET_NULL on delete,
    # which would dump everything to inventory and lose the "keep stronger" choice
    gear = _transfer_parent_gear(child, parent_a, parent_b)

    lab.award(user, "fusion")

    parent_a.delete()
    parent_b.delete()
    # child is the new active creature — get_active_creature() assumes exactly one
    # is_active=True row per owner, so every other creature must yield the slot
    Creature.objects.filter(owner=user).exclude(id=child.id).update(is_active=False)

    return child, gear

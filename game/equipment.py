import random

from django.db import transaction
from django.db.models import Count

from bio_lab.models import Creature, Equipment, User
from bio_lab.repository import lock_row
from game import constants
from game.creature import GameError, InsufficientGoldError


def _is_ascended(rarity: str) -> bool:
    return rarity in constants.EQUIP_ASCENDED_RARITIES


def _assert_not_ascended(item: Equipment, verb: str = "مصرف") -> None:
    if _is_ascended(item.rarity):
        label = constants.equip_rarity_label(item.rarity)
        raise GameError(f"تجهیزات {label} رو نمی‌شه {verb} کرد.")


def get_equipped_items(creature: Creature) -> list[Equipment]:
    """Returns [] for an unsaved (pk-less) creature — e.g. hunt.py's ephemeral wild
    opponents, which only ever exist in memory for combat math and never own gear."""
    if creature.pk is None:
        return []
    return list(Equipment.objects.filter(equipped_on=creature))


# ── «بازیافت به طلا» ────────────────────────────────────────────────────────────
# group key -> rarities it recycles (the bot's buttons; «low» = the everyday clutter)
RECYCLE_GROUPS = {
    "low": ("common", "rare"),
    "common": ("common",), "rare": ("rare",), "epic": ("epic",),
    "legendary": ("legendary",), "mythic": ("mythic",),
}


def recycle_value(item: Equipment) -> int:
    base = constants.EQUIP_RECYCLE_GOLD.get(item.rarity, 0)
    return round(base * (1 + constants.EQUIP_RECYCLE_LEVEL_BONUS * max(0, item.level - 1)))


def recycle_summary(user: User) -> dict[str, tuple[int, int]]:
    """{group: (pieces, gold)} over the player's UNEQUIPPED gear — what each button would pay."""
    per_rarity: dict[str, list[int]] = {r: [0, 0] for r in constants.RARITY_ORDER}
    for rarity, level in Equipment.objects.filter(owner=user, equipped_on__isnull=True).values_list("rarity", "level"):
        if rarity in per_rarity:
            per_rarity[rarity][0] += 1
            per_rarity[rarity][1] += round(constants.EQUIP_RECYCLE_GOLD.get(rarity, 0)
                                           * (1 + constants.EQUIP_RECYCLE_LEVEL_BONUS * max(0, level - 1)))
    return {key: (sum(per_rarity[r][0] for r in rars), sum(per_rarity[r][1] for r in rars))
            for key, rars in RECYCLE_GROUPS.items()}


@transaction.atomic
def recycle_to_gold(user: User, group: str) -> dict:
    """Turn every UNEQUIPPED piece of the group's rarities into gold. Worn gear is never touched."""
    from game.ledger import record_gain

    rarities = RECYCLE_GROUPS.get(group)
    if not rarities:
        raise GameError("این دسته وجود نداره.")
    user = User.objects.select_for_update().get(pk=user.pk)
    items = list(Equipment.objects.select_for_update()
                 .filter(owner=user, equipped_on__isnull=True, rarity__in=rarities))
    if not items:
        raise GameError("تجهیزات پوشیده‌نشده‌ای از این دسته نداری.")
    gold = sum(recycle_value(i) for i in items)
    Equipment.objects.filter(id__in=[i.id for i in items], equipped_on__isnull=True).delete()
    user.coins += gold
    user.save(update_fields=["coins"])
    record_gain(user, "recycle", coins=gold)
    return {"count": len(items), "gold": gold, "coins": user.coins}


def rarity_rank(rarity: str) -> int:
    """Position in EQUIP_RARITY_ORDER (common = 0 … cosmic = 6). Falls back to 0."""
    try:
        return constants.EQUIP_RARITY_ORDER.index(rarity)
    except ValueError:
        try:
            return constants.RARITY_ORDER.index(rarity)
        except ValueError:
            return 0


def equipped_items_map(creatures) -> dict[int, list[Equipment]]:
    """get_equipped_items() for MANY creatures in ONE query → {creature_id: [items]}.

    Every creature passed in gets a key (an empty list when it wears nothing), so
    callers can index it directly. Use this anywhere a loop would otherwise call
    get_equipped_items() per creature — the collection and upgrade pickers used to
    fire one query per kaiju (800+ queries for a big roster)."""
    ids = [c.pk for c in creatures if c is not None and c.pk is not None]
    out: dict[int, list[Equipment]] = {i: [] for i in ids}
    if not ids:
        return out
    # A huge IN-list is slower than «this owner's worn gear», and a full collection
    # screen asks for every kaiju at once. Mixed owners still use the id list.
    owners = {getattr(c, "owner_id", None) for c in creatures if c is not None and c.pk is not None}
    owners.discard(None)
    if len(ids) > 64 and len(owners) == 1:
        worn = Equipment.objects.filter(owner_id=next(iter(owners)), equipped_on_id__isnull=False)
    else:
        worn = Equipment.objects.filter(equipped_on_id__in=ids)
    for item in worn:
        bucket = out.get(item.equipped_on_id)
        if bucket is not None:
            bucket.append(item)
    return out


def list_inventory(user: User) -> list[Equipment]:
    return sorted(Equipment.objects.filter(owner=user),
                  key=lambda e: (e.slot, -rarity_rank(e.rarity), -e.level, e.id))


def slot_loadout(user: User, creature: Creature) -> list[dict]:
    """Every equipment slot for this creature: what's in it, and what could be.

    One row per slot in constants.EQUIPMENT_SLOTS — **including empty ones**.
    Listing only equipped gear meant an empty slot was invisible, so a player
    with a spare weapon in their bag had no way to learn the slot existed. The
    empty rows are the point of this function.

    `candidates` excludes anything already equipped on *this* creature in this
    slot (that's `item`), but does include gear equipped on a *different*
    creature — equip_item moves it, which is usually what a player means when
    they pick it, and hiding it would look like the item had vanished.

    `candidates` is only a COUNT (len()/bool() work, iterating doesn't): the items
    themselves used to be loaded here on every upgrade / equipment tap, and a player
    with 76k pieces of gear pinned the bot at 100% CPU (2026-11-13). The one screen
    that lists them pages through the DB with slot_candidates(). `rarity_counts` is
    {rarity: n} for that screen's tabs.
    """
    if creature.pk is None:
        return []

    equipped = {i.slot: i for i in Equipment.objects.filter(equipped_on=creature)}
    counts: dict[str, dict[str, int]] = {}
    for slot, rarity, n in (
        Equipment.objects.filter(owner=user)
        .exclude(equipped_on=creature)
        .order_by()
        .values("slot", "rarity")
        .annotate(n=Count("id"))
        .values_list("slot", "rarity", "n")
    ):
        counts.setdefault(slot, {})[rarity] = n

    rows = []
    for slot in constants.EQUIPMENT_SLOTS:
        item = equipped.get(slot)
        by_rarity = counts.get(slot, {})
        rows.append(
            {
                "slot": slot,
                "label": constants.EQUIPMENT_SLOT_LABELS[slot],
                "item": item,
                "is_empty": item is None,
                "candidates": SpareCount(sum(by_rarity.values())),
                "rarity_counts": by_rarity,
            }
        )
    return rows


class SpareCount:
    """How many spare pieces fit a slot, without loading them — len() and bool() only."""

    __slots__ = ("n",)

    def __init__(self, n: int):
        self.n = int(n)

    def __len__(self) -> int:
        return self.n

    def __bool__(self) -> bool:
        return self.n > 0

    def __repr__(self) -> str:
        return f"SpareCount({self.n})"


def slot_candidates(user: User, creature: Creature, slot: str, rarity: str | None = None,
                    offset: int = 0, limit: int = 8) -> list[Equipment]:
    """One page of the gear that fits `slot` (best level first) — straight from the DB,
    so a huge bag costs the same as a small one."""
    qs = Equipment.objects.filter(owner=user, slot=slot).exclude(equipped_on=creature)
    if rarity:
        qs = qs.filter(rarity=rarity)
    return list(qs.select_related("equipped_on").order_by("-level", "id")[offset:offset + limit])


def equipment_bonus(item: Equipment) -> dict[str, float]:
    base = constants.EQUIPMENT_BASE_BONUS[item.slot]
    curve = constants.EQUIP_ASCENDED_CURVE.get(item.rarity)
    if curve:
        start, growth, _cap = curve
        mult = start * (1 + (item.level - 1) * growth)
    else:
        rarity_mult = constants.EQUIP_RARITY_STAT_MULTIPLIER.get(
            item.rarity, constants.RARITY_STAT_MULTIPLIER.get(item.rarity, 1.0)
        )
        mult = rarity_mult * constants.equip_level_mult(item.level)
    return {stat: value * mult for stat, value in base.items()}


def bonus_text(item: Equipment) -> str:
    """An item's bonuses as one readable clause, e.g. "حمله +۵، کریتیکال +۳٪".

    Lives here next to equipment_bonus() so every screen that shows gear renders
    it identically — and so the percent-vs-flat distinction is decided once."""
    parts = []
    for stat, value in equipment_bonus(item).items():
        if not value:
            continue
        label, is_percent = constants.EQUIPMENT_BONUS_LABELS.get(stat, (stat, False))
        parts.append(f"{label} +{value * 100:.0f}٪" if is_percent else f"{label} +{value:.0f}")
    return "، ".join(parts)


def equipment_power(item: Equipment) -> int:
    """A single 💪 figure for a piece of gear so players can compare items and see
    what upgrading adds. Uses the same stat weights as game.creature.combat_rating;
    the multiplicative stats (crit/lifesteal) get a fixed additive weight here since
    a standalone item has no base ATK to multiply."""
    b = equipment_bonus(item)
    return round(
        b.get("hp", 0) * 0.45
        + b.get("atk", 0) * 4.0
        + b.get("def", 0) * 2.0
        + b.get("spd", 0) * 1.4
        + b.get("poison", 0) * 6.0
        + b.get("crit_rate", 0) * 100.0
        + b.get("lifesteal", 0) * 200.0
    )


def creature_equipment_bonus(equipped_items: list[Equipment]) -> dict[str, float]:
    total: dict[str, float] = {}
    for item in equipped_items:
        for stat, value in equipment_bonus(item).items():
            total[stat] = total.get(stat, 0) + value
    return total


def roll_equipment(owner: User, rarity: str) -> Equipment:
    """Creates a brand-new equipment piece of a given rarity with a random slot/template.
    Used by the Bio-Crate lootbox and by Fusion's equipment-inheritance roll.
    Titan/cosmic NEVER drop — they are ascension-only."""
    if rarity in constants.EQUIP_ASCENDED_RARITIES:
        raise GameError("رده‌ی تایتان/کیهانی فقط از تکامل ساخته می‌شه، نه از دراپ.")
    if rarity not in constants.RARITY_ORDER:
        raise GameError("نایابی نامعتبر برای تجهیزات.")
    slot = random.choice(constants.EQUIPMENT_SLOTS)
    template = random.choice(constants.EQUIPMENT_TEMPLATES[slot])
    return Equipment.objects.create(owner=owner, slot=slot, template_key=template, name=template, rarity=rarity)


def equip_item(user: User, creature: Creature, item_id: int) -> Equipment:
    try:
        item = Equipment.objects.get(id=item_id)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    if item.owner_id != user.id:
        raise GameError("این تجهیزات مال تو نیست.")
    if creature.owner_id != user.id:
        raise GameError("این موجود مال تو نیست.")
    Equipment.objects.filter(equipped_on=creature, slot=item.slot).update(equipped_on=None)
    item.equipped_on = creature
    item.save(update_fields=["equipped_on"])
    return item


def unequip_item(user: User, item_id: int) -> Equipment:
    try:
        item = Equipment.objects.get(id=item_id)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    if item.owner_id != user.id:
        raise GameError("این تجهیزات مال تو نیست.")
    item.equipped_on = None
    item.save(update_fields=["equipped_on"])
    return item


def upgrade_preview(item: Equipment) -> dict:
    """Cost/risk for the next +level via the duplicate path (shown before confirm)."""
    target = item.level + 1
    return {
        "target_level": target,
        "gold": constants.high_level_gold(target, item.rarity) or constants.EQUIPMENT_UPGRADE_GOLD_COST * item.level,
        "shards": constants.hard_upgrade_shard_cost(target),
        "fail_chance": constants.hard_upgrade_fail_chance(target),
    }


@transaction.atomic
def upgrade_item(user: User, item_id: int, dupe_item_id: int, *, rng: random.Random | None = None) -> dict:
    """Upgrade with an exact duplicate. Returns {success, item, ...}. On a hard-tier
    failure (+21…+30) gold+shards burn but the item AND the duplicate stay intact."""
    rng = rng or random
    lock_row(user)
    try:
        item = Equipment.objects.select_for_update().get(id=item_id)
        dupe = Equipment.objects.select_for_update().get(id=dupe_item_id)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    if item.owner_id != user.id or dupe.owner_id != user.id:
        raise GameError("این تجهیزات مال تو نیست.")
    if item.id == dupe.id:
        raise GameError("باید یه تجهیزات تکراری متفاوت انتخاب کنی.")
    if _is_ascended(item.rarity) or _is_ascended(dupe.rarity):
        raise GameError("تایتان و کیهانی فقط با طلا و مواد کوره ارتقا می‌شن — از آهنگری استفاده کن.")

    from game.blacksmith import assert_forge_available, equipment_cap
    from game import forge_mats

    assert_forge_available(user)
    cap = equipment_cap(user)
    if item.level >= cap:
        raise GameError(f"این تجهیزات به سقف فعلی (+{cap}) رسیده — اول ⚒ آهنگری رو ارتقا بده.")
    if dupe.slot != item.slot or dupe.template_key != item.template_key or dupe.rarity != item.rarity:
        raise GameError("تجهیزات دوم باید هم‌نوع (اسلات/مدل/نایابی یکسان) باشه.")
    preview = upgrade_preview(item)
    cost = preview["gold"]
    shards = preview["shards"]
    fail_chance = preview["fail_chance"]
    if user.coins < cost:
        raise InsufficientGoldError(
            f"طلا کافی نداری! ارتقا <b>{cost:,}</b> طلا می‌خواد (الان {user.coins:,} داری).",
            need=cost, have=user.coins,
        )
    if shards:
        forge_mats.spend(user, star_shards=shards)
    user.coins -= cost
    user.save(update_fields=["coins"])

    if fail_chance and rng.random() < fail_chance:
        # gold + shards burned; item and dupe untouched
        return {
            "success": False, "item": item, "dupe": dupe,
            "cost": cost, "shards": shards, "fail_chance": fail_chance,
        }

    dupe.delete()
    item.level += 1
    item.save(update_fields=["level"])
    return {
        "success": True, "item": item,
        "cost": cost, "shards": shards, "fail_chance": fail_chance,
    }


def _fuse_fail_chance(target: Equipment, sacrifice: Equipment) -> float:
    """Same-slot fusion odds: the rarer (and higher-level) the sacrifice, the better
    the odds — a mythic sacrifice is almost a guaranteed success, so a valuable item
    fed in is really worth it."""
    order = constants.RARITY_ORDER
    chance = constants.EQUIPMENT_FUSE_FAIL_CHANCE
    # scales with the sacrifice's rarity: common 0, … mythic −0.40
    try:
        chance -= 0.10 * order.index(sacrifice.rarity)
    except ValueError:
        chance -= 0.40  # ascended sacrifice would be broken; blocked earlier
    chance -= 0.04 * max(0, sacrifice.level - 1)
    return max(0.03, min(0.6, chance))


def fuse_gold(target: Equipment) -> int:
    """Gold of one same-slot fusion roll on `target` (0 up to +25)."""
    return constants.high_level_gold(target.level + 1, target.rarity)


@transaction.atomic
def fuse_equipment(user: User, target_id: int, sacrifice_id: int, *, rng: random.Random | None = None) -> dict:
    """Sacrifice a SAME-SLOT item (sword into sword) to try to raise another by one
    level. Flexible (no exact-duplicate needed) but risky: on failure the sacrifice
    is still consumed and the level doesn't go up. Hard-tier (+21+) also burns shards
    and can fail without consuming the sacrifice. Returns the outcome."""
    rng = rng or random
    lock_row(user)
    try:
        target = Equipment.objects.select_for_update().get(id=target_id)
        sacrifice = Equipment.objects.select_for_update().get(id=sacrifice_id)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    if target.owner_id != user.id or sacrifice.owner_id != user.id:
        raise GameError("این تجهیزات مال تو نیست.")
    if target.id == sacrifice.id:
        raise GameError("باید دو تجهیزات متفاوت انتخاب کنی.")
    if sacrifice.slot != target.slot:
        raise GameError("باید هم‌نوع باشن — مثلاً شمشیر با شمشیر.")
    _assert_not_ascended(target, "ترکیب")
    _assert_not_ascended(sacrifice, "قربانی")

    from game.blacksmith import assert_forge_available, equipment_cap
    from game import forge_mats

    assert_forge_available(user)
    cap = equipment_cap(user)
    if target.level >= cap:
        raise GameError(f"این تجهیزات به سقف فعلی (+{cap}) رسیده — اول ⚒ آهنگری رو ارتقا بده.")

    target_level = target.level + 1
    shards = constants.hard_upgrade_shard_cost(target_level)
    hard_fail = constants.hard_upgrade_fail_chance(target_level)
    fuse_fail = _fuse_fail_chance(target, sacrifice)
    fail_chance = max(fuse_fail, hard_fail)
    gold = fuse_gold(target)          # +26…+30: the same gold an attempt as the forge
    if gold and user.coins < gold:
        raise InsufficientGoldError(
            f"طلا کافی نداری! هر تلاش برای +{target_level} <b>{gold:,}</b> طلا می‌خواد (الان {user.coins:,} داری).",
            need=gold, have=user.coins,
        )
    if shards:
        forge_mats.spend(user, star_shards=shards)
    if gold:
        user.coins -= gold
        user.save(update_fields=["coins"])

    if hard_fail and rng.random() < hard_fail:
        # hard-tier failure: shards burned, sacrifice AND target stay
        return {
            "success": False, "target": target, "fail_chance": fail_chance,
            "new_level": target.level, "shards": shards, "kept_sacrifice": True,
        }

    sacrifice.delete()  # normal fuse: sacrifice is consumed either way
    success = rng.random() >= fuse_fail
    if success:
        target.level += 1
        target.save(update_fields=["level"])
    return {
        "success": success, "target": target, "fail_chance": fail_chance,
        "new_level": target.level, "shards": shards, "kept_sacrifice": False,
    }


@transaction.atomic
def fuse_equipment_many(user: User, target_id: int, sacrifice_ids: list[int]) -> dict:
    """Multi-select fusion: feed several same-slot sacrifices into one target, one
    roll each, stopping early if the target reaches the forge cap (remaining picks
    are left untouched). Skips ids that became invalid instead of aborting the batch.
    Returns aggregate successes/fails and the final level."""
    from game.blacksmith import assert_forge_available, equipment_cap

    successes = 0
    fails = 0
    consumed = 0
    gold_short = False
    target = Equipment.objects.filter(id=target_id, owner=user).first()
    if target is None:
        raise GameError("این تجهیزات پیدا نشد.")
    assert_forge_available(user)
    cap = equipment_cap(user)
    for sac_id in dict.fromkeys(sacrifice_ids):
        if sac_id == target_id:
            continue
        if target.level >= cap:
            break  # can't go higher until the forge is upgraded
        sacrifice = Equipment.objects.filter(id=sac_id, owner=user, slot=target.slot).first()
        if sacrifice is None:
            continue
        try:
            result = fuse_equipment(user, target_id, sac_id)
        except InsufficientGoldError:
            if consumed == 0:
                raise
            gold_short = True     # the rolls already made stay; the rest of the picks are kept
            break
        consumed += 1
        if result["success"]:
            successes += 1
            target = result["target"]
        else:
            fails += 1
    if consumed == 0:
        raise GameError("هیچ‌کدوم از انتخاب‌ها قابل استفاده نبودن.")
    return {
        "target": target,
        "successes": successes,
        "fails": fails,
        "consumed": consumed,
        "new_level": target.level,
        "capped": target.level >= cap,
        "gold_short": gold_short,
    }


def ticket_value(item: Equipment) -> int:
    """Genetic-box tickets a piece is worth when exchanged (0 for anything below
    legendary). Titan/cosmic are never ticket-worthy."""
    if _is_ascended(item.rarity):
        return 0
    return constants.EQUIP_TICKET_VALUE.get(item.rarity, 0)


def exchangeable_equipment(user: User) -> list[Equipment]:
    """The player's gear that can be traded for tickets: legendary/mythic pieces that
    are NOT currently equipped. Rarest first, then highest level."""
    keys = list(constants.EQUIP_TICKET_VALUE)
    return sorted(
        Equipment.objects.filter(owner=user, equipped_on__isnull=True, rarity__in=keys),
        key=lambda e: (-rarity_rank(e.rarity), -e.level, e.id),
    )


@transaction.atomic
def exchange_for_tickets(user: User, equip_ids: list[int]) -> dict:
    """Trade the given equipment pieces for genetic-box tickets. Skips anything that
    isn't owned / is equipped / isn't ticket-worthy (so a stale selection can't grant
    tickets for gear that was meanwhile equipped or sold). Returns a summary."""
    user = User.objects.select_for_update().get(id=user.id)
    ids = list(dict.fromkeys(int(i) for i in equip_ids))
    items = list(
        Equipment.objects.select_for_update().filter(
            id__in=ids, owner=user, equipped_on__isnull=True
        )
    )
    items = [it for it in items if ticket_value(it) > 0]
    if not items:
        raise GameError("هیچ تجهیزِ قابل‌مبادله‌ای انتخاب نشده (فقط افسانه‌ای/اساطیریِ غیرفعال).")
    tickets = sum(ticket_value(it) for it in items)
    count = len(items)
    Equipment.objects.filter(id__in=[it.id for it in items]).delete()
    user.biocrate_tickets += tickets
    user.save(update_fields=["biocrate_tickets"])
    return {"tickets": tickets, "count": count, "total": user.biocrate_tickets}


def _binomial(n: int, p: float, rng: random.Random) -> int:
    """One aggregate binomial sample — no per-item Python loop for large n."""
    if n <= 0 or p <= 0:
        return 0
    if p >= 1:
        return n
    if n > 40:
        mean = n * p
        std = (n * p * (1 - p)) ** 0.5
        return max(0, min(n, int(round(rng.gauss(mean, std)))))
    return sum(1 for _ in range(n) if rng.random() < p)


def _mythic_melt_left(user: User) -> int:
    from bio_lab.models import ForgeMaterials
    from game import forge_mats

    return forge_mats.mythic_melts_left(ForgeMaterials.objects.filter(user_id=user.pk).first())


def _cap_mythics(rows: list, left: int) -> list:
    """rows of (id, rarity, level): keep every non-mythic and only today's allowance of
    mythics, LOWEST level first — high pieces (titan bases) are the last to burn."""
    others = [r for r in rows if r[1] != "mythic"]
    myth = sorted((r for r in rows if r[1] == "mythic"), key=lambda r: (r[2], r[0]))
    return others + myth[:max(0, left)]


def mythic_melt_status(user: User) -> dict:
    """{left, daily, spare}: today's mythic melt allowance and spare mythics owned."""
    spare = (Equipment.objects.filter(owner=user, equipped_on__isnull=True, rarity="mythic").count())
    return {"left": _mythic_melt_left(user), "daily": constants.EQUIP_MELT_MYTHIC_DAILY, "spare": spare}


def melt_summary(user: User) -> dict[str, tuple[int, int, int]]:
    """{group: (pieces, dust, expected_shards)} over UNEQUIPPED non-ascended gear —
    mythics only up to today's melt allowance (what a melt would really take)."""
    per_rarity: dict[str, list[int]] = {r: [0, 0, 0] for r in constants.RARITY_ORDER}
    rows = list(
        Equipment.objects.filter(owner=user, equipped_on__isnull=True)
        .exclude(rarity__in=constants.EQUIP_ASCENDED_RARITIES)
        .values_list("id", "rarity", "level")
    )
    if any(r[1] == "mythic" for r in rows):
        rows = _cap_mythics(rows, _mythic_melt_left(user))
    for _id, rarity, level in rows:
        if rarity not in per_rarity:
            continue
        per_rarity[rarity][0] += 1
        per_rarity[rarity][1] += constants.melt_dust_for(rarity, level)
        if rarity == "mythic":
            per_rarity[rarity][2] += constants.EQUIP_MELT_MYTHIC_SHARDS
        elif rarity == "legendary":
            # expected value for preview (actual melt rolls)
            per_rarity[rarity][2] += 0  # filled as expected below
    # legendary expected shards for preview
    leg_n = per_rarity["legendary"][0]
    per_rarity["legendary"][2] = int(round(leg_n * constants.EQUIP_MELT_LEGENDARY_SHARD_CHANCE))
    return {
        key: (
            sum(per_rarity[r][0] for r in rars),
            sum(per_rarity[r][1] for r in rars),
            sum(per_rarity[r][2] for r in rars),
        )
        for key, rars in RECYCLE_GROUPS.items()
    }


@transaction.atomic
def melt_to_mats(user: User, group: str, *, rng: random.Random | None = None) -> dict:
    """Melt every UNEQUIPPED piece in the group's rarities into dust (+ shards).
    Titan/cosmic are never melted. Batch delete — no per-row ORM loop for wipe."""
    from game import forge_mats

    rng = rng or random
    rarities = RECYCLE_GROUPS.get(group)
    if not rarities:
        raise GameError("این دسته وجود نداره.")
    user = User.objects.select_for_update().get(pk=user.pk)
    qs = (
        Equipment.objects.select_for_update()
        .filter(owner=user, equipped_on__isnull=True, rarity__in=rarities)
        .exclude(rarity__in=constants.EQUIP_ASCENDED_RARITIES)
    )
    rows = list(qs.values_list("id", "rarity", "level"))
    if not rows:
        raise GameError("تجهیزات پوشیده‌نشده‌ای از این دسته نداری.")
    if any(r[1] == "mythic" for r in rows):
        rows = _cap_mythics(rows, _mythic_melt_left(user))
        if not rows:
            raise GameError(
                f"سقف ذوب اساطیری امروز پر شده — هر روز حداکثر "
                f"{constants.EQUIP_MELT_MYTHIC_DAILY} تا. فردا دوباره امتحان کن."
            )
    dust = 0
    mythic_shards = 0
    legendary_n = 0
    for _id, rarity, level in rows:
        dust += constants.melt_dust_for(rarity, level)
        if rarity == "mythic":
            mythic_shards += constants.EQUIP_MELT_MYTHIC_SHARDS
        elif rarity == "legendary":
            legendary_n += 1
    shards = mythic_shards + _binomial(legendary_n, constants.EQUIP_MELT_LEGENDARY_SHARD_CHANCE, rng)
    ids = [r[0] for r in rows]
    Equipment.objects.filter(id__in=ids, equipped_on__isnull=True).delete()
    forge_mats.add(user, metal_dust=dust, star_shards=shards, source="melt")
    forge_mats.note_mythic_melts(user, sum(1 for r in rows if r[1] == "mythic"))
    mats = forge_mats.snapshot(user)
    return {
        "count": len(ids),
        "dust": dust,
        "shards": shards,
        "mats": mats,
    }


def melt_unlocked(user: User) -> bool:
    """«ذوب تجهیزات» under a box result — from lab level BIOCRATE_MELT_MIN_LAB."""
    from game import lab

    return lab.lab_level(user) >= constants.BIOCRATE_MELT_MIN_LAB


def melt_choices(rolls: list[dict]) -> list[dict]:
    """The gear a box opening just gave, for the «ذوب تجهیزات» tick list: common..legendary
    ticked, mythic listed unticked. Each with the dust it would melt for."""
    order = {r: i for i, r in enumerate(constants.RARITY_ORDER)}
    out = []
    for r in rolls:
        it = r.get("item")
        if r.get("kind") != "equipment" or it is None or r["rarity"] in constants.EQUIP_ASCENDED_RARITIES:
            continue
        out.append({"id": it.id, "name": it.name, "rarity": r["rarity"], "level": it.level, "slot": it.slot,
                    "dust": constants.melt_dust_for(r["rarity"], it.level),
                    "on": r["rarity"] in constants.BIOCRATE_QUICK_MELT})
    out.sort(key=lambda d: (order.get(d["rarity"], 0), d["id"]))
    return out


@transaction.atomic
def melt_selected(user: User, ids: list[int], *, rng: random.Random | None = None) -> dict:
    """«ذوب تجهیزات» under a genetic-box result: melt the ticked pieces that are still owned,
    unworn and not titan/cosmic. Same yields as the furnace (legendary 20% shard, mythic 1
    shard) and mythics count against today's EQUIP_MELT_MYTHIC_DAILY."""
    from game import forge_mats

    rng = rng or random
    if not melt_unlocked(user):
        raise GameError(f"ذوب تجهیزات از سطح {constants.BIOCRATE_MELT_MIN_LAB} آزمایشگاه باز می‌شه.")
    ids = [int(i) for i in ids][:200]
    user = User.objects.select_for_update().get(pk=user.pk)
    rows = list(
        Equipment.objects.select_for_update()
        .filter(owner=user, id__in=ids, equipped_on__isnull=True)
        .exclude(rarity__in=constants.EQUIP_ASCENDED_RARITIES)
        .values_list("id", "rarity", "level")
    )
    if not rows:
        raise GameError("این تجهیزات دیگه نیستن — یا ذوب شدن، یا پوشیدیشون.")
    wanted_mythic = sum(1 for r in rows if r[1] == "mythic")
    if wanted_mythic:
        rows = _cap_mythics(rows, _mythic_melt_left(user))
        if not rows:
            raise GameError(
                f"سقف ذوب اساطیری امروز پر شده — هر روز حداکثر {constants.EQUIP_MELT_MYTHIC_DAILY} تا."
            )
    mythic_n = sum(1 for r in rows if r[1] == "mythic")
    legendary_n = sum(1 for r in rows if r[1] == "legendary")
    dust = sum(constants.melt_dust_for(r, lv) for _id, r, lv in rows)
    shards = mythic_n * constants.EQUIP_MELT_MYTHIC_SHARDS + _binomial(
        legendary_n, constants.EQUIP_MELT_LEGENDARY_SHARD_CHANCE, rng)
    Equipment.objects.filter(id__in=[r[0] for r in rows], equipped_on__isnull=True).delete()
    forge_mats.add(user, metal_dust=dust, star_shards=shards, source="melt")
    forge_mats.note_mythic_melts(user, mythic_n)
    return {"count": len(rows), "dust": dust, "shards": shards,
            "mythic_skipped": wanted_mythic - mythic_n, "mats": forge_mats.snapshot(user)}


def same_slot_candidates(user: User, target_id: int) -> list[Equipment]:
    """Other unequipped-preferred items in the same slot as `target`, usable as a
    fusion sacrifice (any rarity/model — just the slot must match)."""
    target = Equipment.objects.filter(id=target_id, owner=user).first()
    if target is None:
        return []
    # unequipped first, then the cheapest sacrifice (lowest rarity, lowest level). Sorted in
    # Python: ORDER BY equipped_on puts NULLs LAST on Postgres (worn pieces came first) and
    # ORDER BY rarity sorts the keys alphabetically, not by rank.
    return sorted(
        # titan/cosmic can never be a fusion sacrifice (fuse_equipment refuses them)
        Equipment.objects.filter(owner=user, slot=target.slot).exclude(id=target.id)
        .exclude(rarity__in=constants.EQUIP_ASCENDED_RARITIES),
        key=lambda e: (e.equipped_on_id is not None, rarity_rank(e.rarity), e.level, e.id),
    )

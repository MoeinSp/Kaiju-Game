"""«کیمیاگری» — burn free kaiju/gear with a 3/6/10 ticket for a scored random reward.

Replaces the player-facing black-market hub slot (hall 4). Auctions stay in
game/blackmarket.py for admin/settle only.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from django.db import transaction
from django.db.models import F

from bio_lab.models import Creature, Equipment, User
from bio_lab.repository import creature_name, lock_row
from game import constants, forge_mats, ledger
from game.creature import GameError
from game.equipment import get_equipped_items, roll_equipment

# Owner 2026-12-15: feature parked until reward/score balance is locked.
ALCHEMY_ENABLED = False


def assert_alchemy_open() -> None:
    if not ALCHEMY_ENABLED:
        raise GameError("⚗ کیمیاگری فعلاً خاموشه — به‌زودی با بالانس جدید برمی‌گرده.")

# ── Tickets ───────────────────────────────────────────────────────────────────

TICKET_SIZES = (3, 6, 10)
TICKET_FIELD = {3: "alchemy_ticket_3", 6: "alchemy_ticket_6", 10: "alchemy_ticket_10"}
TICKET_CAP = {3: 30, 6: 15, 10: 8}
TICKET_SCORE_CAP = {3: 55.0, 6: 80.0, 10: 100.0}
TICKET_DNA_MULT = {3: 1.0, 6: 1.15, 10: 1.35}
TICKET_LABEL = {3: "بلیط ۳تایی", 6: "بلیط ۶تایی", 10: "بلیط ۱۰تایی"}

CREATURE_RARITY_W = {
    "common": 2.0, "rare": 4.0, "epic": 7.0, "legendary": 12.0, "mythic": 20.0,
}
EQUIP_RARITY_W = {
    "common": 1.5, "rare": 3.0, "epic": 5.5, "legendary": 10.0, "mythic": 16.0,
    "titan": 28.0, "cosmic": 40.0,
}
RARITY_RANK = {
    "common": 0, "rare": 1, "epic": 2, "legendary": 3, "mythic": 4,
    "titan": 5, "cosmic": 6,
}

BANDS = (
    ("D", 0.0, 24.99),
    ("C", 25.0, 44.99),
    ("B", 45.0, 64.99),
    ("A", 65.0, 84.99),
    ("S", 85.0, 94.99),
    ("SS", 95.0, 100.0),
)
BAND_ORDER = [b[0] for b in BANDS]


@dataclass
class AlchemyInput:
    kind: str  # "creature" | "equipment"
    obj_id: int
    label: str
    rarity: str
    raw_score: float
    detail: str


def ticket_balance(user: User) -> dict[int, int]:
    return {n: max(0, int(getattr(user, TICKET_FIELD[n], 0) or 0)) for n in TICKET_SIZES}


def grant_tickets(user: User, size: int, amount: int = 1) -> int:
    """Add tickets clamped to TICKET_CAP. Returns how many were actually added."""
    if size not in TICKET_FIELD or amount <= 0:
        return 0
    field = TICKET_FIELD[size]
    cap = TICKET_CAP[size]
    have = max(0, int(getattr(user, field, 0) or 0))
    add = min(int(amount), max(0, cap - have))
    if add <= 0:
        return 0
    User.objects.filter(pk=user.pk).update(**{field: F(field) + add})
    setattr(user, field, have + add)
    return add


def _creature_raw(creature: Creature, power: float | None = None) -> float:
    from game.creature import creature_power

    if power is None:
        power = creature_power(creature, get_equipped_items(creature))
    rarity_w = CREATURE_RARITY_W.get(creature.rarity, 2.0)
    star = max(1, int(creature.star_level or 1))
    level = max(1, int(creature.level or 1))
    power_term = min(1.0, float(power) / max(1.0, float(constants.MAX_KAIJU_POWER))) * 8.0
    return rarity_w + 4.0 * (star - 1) + level * 0.12 + power_term


def _equip_raw(item: Equipment) -> float:
    rarity_w = EQUIP_RARITY_W.get(item.rarity, 1.5)
    level = min(30, max(1, int(item.level or 1)))
    bonus = 0.0
    if item.rarity == "titan":
        bonus = 8.0
    elif item.rarity == "cosmic":
        bonus = 14.0
    return rarity_w + level * 0.55 + bonus


def score_creature(creature: Creature) -> AlchemyInput:
    raw = _creature_raw(creature)
    return AlchemyInput(
        kind="creature",
        obj_id=creature.id,
        label=creature_name(creature),
        rarity=creature.rarity,
        raw_score=round(raw, 2),
        detail=f"{constants.RARITY_LABELS.get(creature.rarity, creature.rarity)} · "
               f"{creature.star_level}★ · سطح {creature.level}",
    )


def score_equipment(item: Equipment) -> AlchemyInput:
    raw = _equip_raw(item)
    name = getattr(item, "name", None) or constants.equip_rarity_label(item.rarity)
    return AlchemyInput(
        kind="equipment",
        obj_id=item.id,
        label=str(name),
        rarity=item.rarity,
        raw_score=round(raw, 2),
        detail=f"{constants.equip_rarity_label(item.rarity)} · +{item.level}",
    )


def normalize_score(raw_total: float, size: int) -> float:
    """Map raw sum into 0..ticket_cap with soft saturation so 10 mythics hit ~100."""
    cap = TICKET_SCORE_CAP[size]
    # Expected strong fill: ~size * 22 raw (mythic mid) → near cap
    soft = size * 22.0
    if soft <= 0:
        return 0.0
    ratio = max(0.0, float(raw_total)) / soft
    # ease-out so mid packs still feel rewarding but need a 10-ticket for 100
    scored = cap * (1.0 - (1.0 - min(1.0, ratio)) ** 1.35)
    return round(min(cap, scored), 2)


def dna_cost(score: float, size: int) -> int:
    s = max(0.0, float(score))
    base = round(40.0 * (s ** 1.85)) + 200
    return max(200, int(round(base * TICKET_DNA_MULT[size])))


def band_for_score(score: float) -> str:
    for key, lo, hi in BANDS:
        if lo <= score <= hi:
            return key
    return "SS" if score >= 95 else "D"


def guarantee_floor(inputs: list[AlchemyInput]) -> str | None:
    """Raise the reward band floor from input quality (soft guarantee)."""
    if not inputs:
        return None
    mythicish = sum(1 for i in inputs if RARITY_RANK.get(i.rarity, 0) >= 4)
    ascended = sum(1 for i in inputs if i.rarity in ("titan", "cosmic"))
    avg = sum(RARITY_RANK.get(i.rarity, 0) for i in inputs) / len(inputs)
    if ascended >= 3 or (mythicish >= 10):
        return "SS"
    if mythicish >= 8 or (mythicish >= 6 and avg >= 3.5):
        return "S"
    if mythicish >= 5 or avg >= 3.2:
        return "A"
    if avg >= 2.5:
        return "B"
    return None


def effective_band(score: float, inputs: list[AlchemyInput]) -> str:
    band = band_for_score(score)
    floor = guarantee_floor(inputs)
    if floor is None:
        return band
    return floor if BAND_ORDER.index(floor) > BAND_ORDER.index(band) else band


def _assert_creature_ok(user: User, creature: Creature) -> None:
    from game.workers import creature_status

    if creature.owner_id != user.id:
        raise GameError("این هیولا مال تو نیست.")
    if creature.is_active:
        raise GameError(f"«{creature_name(creature)}» هیولای فعاله — اول یکی دیگه رو فعال کن.")
    status = creature_status(user, creature)
    if status is not None:
        raise GameError(f"«{creature_name(creature)}» مشغوله ({status}) — اول آزادش کن.")


def _assert_equip_ok(user: User, item: Equipment) -> None:
    if item.owner_id != user.id:
        raise GameError("این تجهیز مال تو نیست.")
    if item.equipped_on_id is not None:
        raise GameError("تجهیز پوشیده‌شده رو نمی‌شه قربانی کرد — اول دربیار.")


def resolve_inputs(user: User, picks: list[dict]) -> list[AlchemyInput]:
    """picks: [{kind, id}, ...] — validated and scored."""
    if not picks:
        raise GameError("حداقل یک ورودی انتخاب کن.")
    seen: set[tuple[str, int]] = set()
    out: list[AlchemyInput] = []
    for p in picks:
        kind = p.get("kind")
        oid = int(p.get("id") or 0)
        if kind not in ("creature", "equipment") or oid <= 0:
            raise GameError("انتخاب نامعتبر.")
        key = (kind, oid)
        if key in seen:
            raise GameError("یه آیتم رو دو بار انتخاب کردی.")
        seen.add(key)
        if kind == "creature":
            c = Creature.objects.filter(id=oid, owner=user).first()
            if c is None:
                raise GameError("هیولا پیدا نشد.")
            _assert_creature_ok(user, c)
            out.append(score_creature(c))
        else:
            it = Equipment.objects.filter(id=oid, owner=user).first()
            if it is None:
                raise GameError("تجهیز پیدا نشد.")
            _assert_equip_ok(user, it)
            out.append(score_equipment(it))
    return out


def preview(user: User, size: int, picks: list[dict]) -> dict:
    assert_alchemy_open()
    if size not in TICKET_SIZES:
        raise GameError("نوع بلیط نامعتبره.")
    if len(picks) != size:
        raise GameError(f"برای {TICKET_LABEL[size]} باید دقیقاً {size} ورودی انتخاب کنی.")
    have = ticket_balance(user).get(size, 0)
    if have < 1:
        raise GameError(f"{TICKET_LABEL[size]} نداری.")
    inputs = resolve_inputs(user, picks)
    raw_total = round(sum(i.raw_score for i in inputs), 2)
    score = normalize_score(raw_total, size)
    cost = dna_cost(score, size)
    band = effective_band(score, inputs)
    return {
        "size": size,
        "inputs": inputs,
        "raw_total": raw_total,
        "score": score,
        "score_cap": TICKET_SCORE_CAP[size],
        "dna_cost": cost,
        "dna_have": int(user.dna_fragments or 0),
        "band": band,
        "band_floor": guarantee_floor(inputs),
        "tickets": ticket_balance(user),
    }


# ── Rewards ───────────────────────────────────────────────────────────────────

def _roll_table(band: str) -> dict:
    """Weighted reward templates per band. amount ranges are inclusive."""
    tables = {
        "D": [
            ("gold", 40, {"lo": 2_000, "hi": 8_000}),
            ("dna", 25, {"lo": 80, "hi": 250}),
            ("dust", 20, {"lo": 15, "hi": 60}),
            ("speedup", 15, {"minutes": 15, "count": 1}),
        ],
        "C": [
            ("gold_dna", 25, {"gold": (8_000, 25_000), "dna": (200, 600)}),
            ("dust", 18, {"lo": 80, "hi": 200}),
            ("shards", 12, {"lo": 1, "hi": 2}),
            ("equip", 18, {"rarity": "epic", "level": 1}),
            ("creature", 15, {"rarity": "rare", "star": 1}),
            ("speedup", 12, {"minutes": 30, "count": 2}),
        ],
        "B": [
            ("gold_dna", 18, {"gold": (30_000, 80_000), "dna": (800, 2_000)}),
            ("diamonds", 12, {"lo": 5, "hi": 15}),
            ("shards", 12, {"lo": 2, "hi": 4}),
            ("dust", 10, {"lo": 250, "hi": 600}),
            ("equip", 15, {"rarity": "legendary", "level": 1}),
            ("creature", 15, {"rarity": "legendary", "star": 1}),
            ("biocrate_ticket", 10, {"amount": 2}),
            ("buff", 8, {"key": "hunt_loot"}),
        ],
        "A": [
            ("diamonds", 12, {"lo": 20, "hi": 40}),
            ("dust_shards", 14, {"dust": (800, 2_000), "shards": (3, 6)}),
            ("equip", 14, {"rarity": "mythic", "level": (1, 5)}),
            ("creature", 16, {"rarity": "mythic", "star": (1, 2)}),
            ("dungeon_key", 10, {"amount": 1}),
            ("biocrate_ticket", 8, {"amount": 5}),
            ("buff", 10, {"key": "mine_prod"}),
            ("gold_dna", 8, {"gold": (100_000, 250_000), "dna": (2_000, 5_000)}),
            ("alchemy_ticket", 8, {"size": 6, "amount": 1}),
        ],
        "S": [
            ("creature", 18, {"rarity": "mythic", "star": (3, 4)}),
            ("equip", 14, {"rarity": "titan", "level": (1, 3)}),
            ("cores", 12, {"lo": 1, "hi": 2}),
            ("shards", 12, {"lo": 8, "hi": 15}),
            ("diamonds", 12, {"lo": 50, "hi": 100}),
            ("dust", 8, {"lo": 3_000, "hi": 8_000}),
            ("buff", 10, {"key": "fusion_free"}),
            ("alchemy_ticket", 8, {"size": 10, "amount": 1}),
            ("pack", 6, {"gold": 500_000, "dna": 10_000, "diamonds": 30, "dust": 2_000}),
        ],
        "SS": [
            ("creature", 16, {"rarity": "mythic", "star": 5}),
            ("equip", 16, {"rarity": "cosmic", "level": (1, 2)}),
            ("pack", 14, {"gold": 1_500_000, "dna": 25_000, "diamonds": 120,
                          "dust": 8_000, "shards": 20, "cores": 2}),
            ("cores", 10, {"lo": 2, "hi": 4}),
            ("diamonds", 10, {"lo": 150, "hi": 250}),
            ("buff", 12, {"key": "free_hunt"}),
            ("buff2", 8, {"key": "arena_no_shield_cost"}),
            ("alchemy_ticket", 8, {"size": 10, "amount": 2}),
            ("equip_titan", 6, {"rarity": "titan", "level": 5}),
        ],
    }
    rows = tables[band]
    weights = [r[1] for r in rows]
    pick = random.choices(rows, weights=weights, k=1)[0]
    return {"kind": pick[0], "band": band, **pick[2]}


def _rand_range(spec) -> int:
    if isinstance(spec, tuple):
        return random.randint(int(spec[0]), int(spec[1]))
    return int(spec)


def _make_creature(user: User, rarity: str, star: int) -> Creature:
    mult = constants.RARITY_STAT_MULTIPLIER.get(rarity, 1.0)
    element = constants.random_element()
    # star bump: small flat stats so 5★ feels earned without breaking combat
    star_mult = 1.0 + 0.04 * max(0, star - 1)
    return Creature.objects.create(
        owner=user,
        name=constants.random_species_name(element),
        element=element,
        rarity=rarity,
        star_level=max(1, min(constants.STAR_MAX, star)),
        base_hp=round(constants.STARTER_BASE_HP * mult * star_mult),
        base_atk=round(constants.STARTER_BASE_ATK * mult * star_mult),
        base_def=round(constants.STARTER_BASE_DEF * mult * star_mult),
        base_spd=round(constants.STARTER_BASE_SPD * mult * star_mult),
        is_active=False,
    )


def _make_equip(user: User, rarity: str, level: int) -> Equipment:
    level = max(1, int(level))
    if rarity in constants.EQUIP_ASCENDED_RARITIES:
        slot = random.choice(constants.EQUIPMENT_SLOTS)
        template = random.choice(constants.EQUIPMENT_TEMPLATES[slot])
        return Equipment.objects.create(
            owner=user, slot=slot, template_key=template, name=template,
            rarity=rarity, level=level,
        )
    item = roll_equipment(user, rarity)
    if level > 1:
        item.level = level
        item.save(update_fields=["level"])
    return item


def _grant_reward(user: User, spec: dict) -> dict:
    """Apply rolled reward; returns a display dict."""
    from game import alchemy_buffs
    from game.buildings import grant_speedup_card
    from bio_lab.models import DungeonProfile
    from game.dungeon import KEY_HARD_CAP

    kind = spec["kind"]
    out: dict = {"kind": kind, "band": spec["band"], "lines": []}

    def add_line(text: str) -> None:
        out["lines"].append(text)

    if kind == "gold":
        n = random.randint(spec["lo"], spec["hi"])
        User.objects.filter(pk=user.pk).update(coins=F("coins") + n)
        user.coins = int(user.coins or 0) + n
        add_line(f"{n:,} طلا")
        ledger.record_gain(user, "alchemy", coins=n)
    elif kind == "dna":
        n = random.randint(spec["lo"], spec["hi"])
        User.objects.filter(pk=user.pk).update(dna_fragments=F("dna_fragments") + n)
        user.dna_fragments = int(user.dna_fragments or 0) + n
        add_line(f"{n:,} دی‌ان‌ای")
        ledger.record_gain(user, "alchemy", dna=n)
    elif kind == "gold_dna":
        g = random.randint(*spec["gold"])
        d = random.randint(*spec["dna"])
        User.objects.filter(pk=user.pk).update(coins=F("coins") + g, dna_fragments=F("dna_fragments") + d)
        user.coins = int(user.coins or 0) + g
        user.dna_fragments = int(user.dna_fragments or 0) + d
        add_line(f"{g:,} طلا + {d:,} دی‌ان‌ای")
        ledger.record_gain(user, "alchemy", coins=g, dna=d)
    elif kind == "diamonds":
        n = random.randint(spec["lo"], spec["hi"])
        User.objects.filter(pk=user.pk).update(diamonds=F("diamonds") + n)
        user.diamonds = int(user.diamonds or 0) + n
        add_line(f"{n:,} الماس")
        ledger.record_gain(user, "alchemy", diamonds=n)
    elif kind == "dust":
        n = random.randint(spec["lo"], spec["hi"])
        forge_mats.add(user, metal_dust=n, source="alchemy")
        add_line(f"{n:,} خاکه فلز")
    elif kind == "shards":
        n = random.randint(spec["lo"], spec["hi"])
        forge_mats.add(user, star_shards=n, source="alchemy")
        add_line(f"{n:,} خرده‌ی ستاره")
    elif kind == "dust_shards":
        dust = random.randint(*spec["dust"])
        shards = random.randint(*spec["shards"])
        forge_mats.add(user, metal_dust=dust, star_shards=shards, source="alchemy")
        add_line(f"{dust:,} خاکه + {shards:,} خرده")
    elif kind == "cores":
        n = random.randint(spec["lo"], spec["hi"])
        forge_mats.add(user, star_cores=n, source="alchemy")
        add_line(f"{n:,} هسته‌ی ستاره")
    elif kind == "speedup":
        grant_speedup_card(user, spec["minutes"], count=spec.get("count", 1))
        add_line(f"{spec.get('count', 1)}× کارت سرعت {spec['minutes']} دقیقه")
    elif kind == "biocrate_ticket":
        n = int(spec["amount"])
        User.objects.filter(pk=user.pk).update(biocrate_tickets=F("biocrate_tickets") + n)
        user.biocrate_tickets = int(user.biocrate_tickets or 0) + n
        add_line(f"{n} بلیط باکس ژنتیکی")
    elif kind == "alchemy_ticket":
        added = grant_tickets(user, int(spec["size"]), int(spec.get("amount", 1)))
        add_line(f"{added}× {TICKET_LABEL[int(spec['size'])]}" if added else "سقف بلیط کیمیا پر بود")
    elif kind == "dungeon_key":
        prof, _ = DungeonProfile.objects.get_or_create(user=user)
        n = int(spec["amount"])
        if prof.keys >= KEY_HARD_CAP:
            add_line("کلید سیاه‌چال به سقف رسیده بود")
        else:
            add = min(n, KEY_HARD_CAP - prof.keys)
            prof.keys += add
            prof.save(update_fields=["keys"])
            add_line(f"{add} کلید سیاه‌چال")
    elif kind in ("equip", "equip_titan"):
        rarity = spec["rarity"]
        level = _rand_range(spec.get("level", 1))
        item = _make_equip(user, rarity, level)
        out["equipment"] = item
        add_line(f"تجهیز {constants.equip_rarity_label(rarity)} +{item.level}")
    elif kind == "creature":
        rarity = spec["rarity"]
        star = _rand_range(spec.get("star", 1))
        c = _make_creature(user, rarity, star)
        out["creature"] = c
        add_line(f"هیولای {constants.RARITY_LABELS.get(rarity, rarity)} {star}★")
    elif kind in ("buff", "buff2"):
        key = spec["key"]
        alchemy_buffs.grant(user, key)
        add_line(f"بوست: {alchemy_buffs.label(key)}")
    elif kind == "pack":
        g = int(spec.get("gold", 0))
        d = int(spec.get("dna", 0))
        dia = int(spec.get("diamonds", 0))
        dust = int(spec.get("dust", 0))
        shards = int(spec.get("shards", 0))
        cores = int(spec.get("cores", 0))
        updates = {}
        if g:
            updates["coins"] = F("coins") + g
        if d:
            updates["dna_fragments"] = F("dna_fragments") + d
        if dia:
            updates["diamonds"] = F("diamonds") + dia
        if updates:
            User.objects.filter(pk=user.pk).update(**updates)
            if g:
                user.coins = int(user.coins or 0) + g
            if d:
                user.dna_fragments = int(user.dna_fragments or 0) + d
            if dia:
                user.diamonds = int(user.diamonds or 0) + dia
        if dust or shards or cores:
            forge_mats.add(user, metal_dust=dust, star_shards=shards, star_cores=cores, source="alchemy")
        parts = []
        if g:
            parts.append(f"{g:,} طلا")
        if d:
            parts.append(f"{d:,} دی‌ان‌ای")
        if dia:
            parts.append(f"{dia:,} الماس")
        if dust:
            parts.append(f"{dust:,} خاکه")
        if shards:
            parts.append(f"{shards:,} خرده")
        if cores:
            parts.append(f"{cores:,} هسته")
        add_line("پک ویژه: " + " · ".join(parts))
        ledger.record_gain(user, "alchemy", coins=g, dna=d, diamonds=dia)
    else:
        add_line("جایزه‌ای رول نشد")
    out["text"] = " · ".join(out["lines"])
    return out


@transaction.atomic
def perform(user: User, size: int, picks: list[dict]) -> dict:
    """Spend ticket + DNA, burn inputs, grant reward."""
    assert_alchemy_open()
    user = lock_row(user)
    prev = preview(user, size, picks)
    cost = prev["dna_cost"]
    if int(user.dna_fragments or 0) < cost:
        raise GameError(
            f"دی‌ان‌ای کافی نیست — نیاز به <code>{cost:,}</code> "
            f"(داری <code>{int(user.dna_fragments or 0):,}</code>)."
        )
    field = TICKET_FIELD[size]
    if int(getattr(user, field, 0) or 0) < 1:
        raise GameError(f"{TICKET_LABEL[size]} نداری.")

    # re-lock and burn creatures / gear
    creature_ids = [i.obj_id for i in prev["inputs"] if i.kind == "creature"]
    equip_ids = [i.obj_id for i in prev["inputs"] if i.kind == "equipment"]
    creatures = list(Creature.objects.select_for_update().filter(id__in=creature_ids, owner=user))
    equips = list(Equipment.objects.select_for_update().filter(id__in=equip_ids, owner=user))
    if len(creatures) != len(creature_ids) or len(equips) != len(equip_ids):
        raise GameError("یکی از ورودی‌ها دیگه در دسترس نیست — دوباره انتخاب کن.")
    for c in creatures:
        _assert_creature_ok(user, c)
    for it in equips:
        _assert_equip_ok(user, it)

    User.objects.filter(pk=user.pk).update(
        dna_fragments=F("dna_fragments") - cost,
        **{field: F(field) - 1},
    )
    user.dna_fragments = int(user.dna_fragments or 0) - cost
    setattr(user, field, max(0, int(getattr(user, field, 0) or 0) - 1))

    # Unequip gear on sacrificed creatures, then delete
    if creature_ids:
        Equipment.objects.filter(equipped_on_id__in=creature_ids).update(equipped_on=None)
        Creature.objects.filter(id__in=creature_ids, owner=user).delete()
    if equip_ids:
        Equipment.objects.filter(id__in=equip_ids, owner=user, equipped_on__isnull=True).delete()

    band = prev["band"]
    reward_spec = _roll_table(band)
    reward = _grant_reward(user, reward_spec)
    return {
        "score": prev["score"],
        "raw_total": prev["raw_total"],
        "dna_cost": cost,
        "band": band,
        "size": size,
        "reward": reward,
        "tickets": ticket_balance(user),
    }


def candidates_creatures(user: User) -> list[AlchemyInput]:
    from game.workers import busy_creature_ids

    busy = busy_creature_ids(user)
    rows = []
    for c in Creature.objects.filter(owner=user, is_active=False).exclude(id__in=busy).order_by(
        "-rarity", "-star_level", "-level", "id"
    )[:200]:
        rows.append(score_creature(c))
    # Sort by raw score desc for picker UX
    rows.sort(key=lambda x: -x.raw_score)
    return rows


def candidates_equipment(user: User) -> list[AlchemyInput]:
    rows = [
        score_equipment(it)
        for it in Equipment.objects.filter(owner=user, equipped_on__isnull=True).order_by(
            "-rarity", "-level", "id"
        )[:200]
    ]
    rows.sort(key=lambda x: -x.raw_score)
    return rows

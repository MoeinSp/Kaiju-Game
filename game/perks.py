"""Equipment special powers (phase 2): engrave / reforge / level-merge / hybrids.

Perk slots live on Equipment.perks as a list like
[{"key": "double_strike", "lvl": 2}, null] — length = EQUIP_PERK_SLOTS[rarity].
Power (what decides a fight) adds up EVERY worn power, copies included; the show effects of a fight
(dodge chance, crit edge…) use the best level of each key.
"""

from __future__ import annotations

import random
from typing import Any

from django.db import IntegrityError, transaction

from bio_lab.models import Equipment, PerkDiscovery, User
from bio_lab.repository import lock_row
from game import constants
from game.creature import GameError

# key → (fa_name, rarity, (v1, v2, v3), kind, boss_ok)
# values are fractions unless noted in comments
PERKS: dict[str, dict[str, Any]] = {
    "stone_skin": {
        "name": "پوست سنگی", "rarity": "common",
        "values": (0.04, 0.06, 0.08), "kind": "defense", "boss_ok": True,
        "desc": "آسیب دریافتی {pct}٪ کمتر",
    },
    "sharpness": {
        "name": "تیزی", "rarity": "common",
        "values": (0.15, 0.25, 0.35), "kind": "on_hit", "boss_ok": True,
        "desc": "آسیب بحرانی {pct}٪ بیشتر",
    },
    "agility": {
        "name": "چابکی", "rarity": "common",
        "values": (0.05, 0.08, 0.12), "kind": "defense", "boss_ok": True,
        "desc": "سرعت {pct}٪ بیشتر",
    },
    "double_strike": {
        "name": "ضربه‌ی دوبل", "rarity": "rare",
        "values": (0.06, 0.09, 0.12), "kind": "on_hit", "boss_ok": True,
        "desc": "{pct}٪ شانس یه ضربه‌ی اضافه",
    },
    "reflect": {
        "name": "بازتاب", "rarity": "rare",
        "values": (0.08, 0.12, 0.16), "kind": "defense", "boss_ok": True,
        "desc": "{pct}٪ آسیب دریافتی برمی‌گرده",
    },
    "dodge": {
        "name": "جاخالی", "rarity": "rare",
        "values": (0.04, 0.06, 0.08), "kind": "defense", "boss_ok": True,
        "desc": "{pct}٪ شانس اینکه ضربه نخوره",
    },
    "bleed": {
        "name": "خونریزی", "rarity": "rare",
        "values": (0.03, 0.05, 0.07), "kind": "on_hit", "boss_ok": True,
        "desc": "هر ضربه {pct}٪ آسیبش رو دوباره در دو نوبت بعد می‌زنه",
    },
    "stun": {
        "name": "گیج‌کننده", "rarity": "epic",
        "values": (0.04, 0.06, 0.08), "kind": "on_hit", "boss_ok": False,
        "desc": "{pct}٪ شانس اینکه حریف نوبت بعدش رو از دست بده",
    },
    "rage": {
        "name": "خشم", "rarity": "epic",
        "values": (0.15, 0.25, 0.35), "kind": "conditional", "boss_ok": True,
        "desc": "زیر ۳۰٪ جان، حمله {pct}٪ بیشتر",
    },
    "venom": {
        "name": "زهر غلیظ", "rarity": "epic",
        "values": (1.5, 2.0, 2.5), "kind": "on_hit", "boss_ok": True,
        "desc": "زهر {x} برابر",
    },
    "phoenix": {
        "name": "ققنوس", "rarity": "legendary",
        "values": (0.15, 0.20, 0.25), "kind": "once", "boss_ok": True,
        "desc": "یه بار در هر نبرد با {pct}٪ جان زنده می‌شه",
    },
    "execute": {
        "name": "اعدام", "rarity": "legendary",
        "values": (0.06, 0.08, 0.10), "kind": "on_hit", "boss_ok": False,
        "desc": "حریف زیر {pct}٪ جان همون لحظه می‌میره",
    },
}

# formula (frozenset of two base keys) → hybrid key
HYBRID_FORMULAS: dict[frozenset[str], str] = {
    frozenset({"double_strike", "sharpness"}): "barrage",
    frozenset({"phoenix", "stone_skin"}): "undying",
    frozenset({"rage", "execute"}): "berserk_exec",
    frozenset({"reflect", "venom"}): "thorn_venom",
    frozenset({"dodge", "reflect"}): "mirror_shade",
    frozenset({"stun", "agility"}): "thunder",
}

HYBRIDS: dict[str, dict[str, Any]] = {
    "barrage": {
        "name": "رگبار", "rarity": "legendary", "kind": "on_hit", "boss_ok": True,
        "desc": "۱۶٪ ضربه‌ی اضافه که همیشه بحرانیه",
        "parents": ("double_strike", "sharpness"),
    },
    "undying": {
        "name": "نامیرا", "rarity": "legendary", "kind": "once", "boss_ok": True,
        "desc": "با ۳۰٪ جان زنده می‌شه و تا ۳ نوبت آسیب دریافتی ۲۰٪ کمتره",
        "parents": ("phoenix", "stone_skin"),
    },
    "berserk_exec": {
        "name": "جلاد خشمگین", "rarity": "legendary", "kind": "on_hit", "boss_ok": False,
        "desc": "زیر ۳۰٪ جان، حریف زیر ۱۵٪ جان رو اعدام می‌کنه",
        "parents": ("rage", "execute"),
    },
    "thorn_venom": {
        "name": "خار سمی", "rarity": "legendary", "kind": "defense", "boss_ok": True,
        "desc": "۲۰٪ بازتاب، و آسیب برگشتی زهر هم می‌ذاره",
        "parents": ("reflect", "venom"),
    },
    "mirror_shade": {
        "name": "سایه‌ی آینه", "rarity": "legendary", "kind": "defense", "boss_ok": True,
        "desc": "۱۰٪ جاخالی، و ضربه‌ی جاخالی‌شده کامل برمی‌گرده",
        "parents": ("dodge", "reflect"),
    },
    "thunder": {
        "name": "صاعقه", "rarity": "legendary", "kind": "on_hit", "boss_ok": False,
        "desc": "همیشه اول می‌زنه و ۱۰٪ شانس گیج کردن داره",
        "parents": ("stun", "agility"),
    },
}

# What each perk level is worth, as a FRACTION of the kaiju's power. Duels are decided by power
# (game.combat._simulate: the exchange is the show, power picks the winner), so this table IS a
# perk's real strength. creature_power applies it on top of the ceiling, so a capped kaiju still
# gains from its powers. The total is clamped at PERK_POWER_PCT_CAP.
PERK_POWER_PCT: dict[str, tuple[float, float, float]] = {
    "stone_skin": (0.005, 0.010, 0.015),
    "sharpness": (0.005, 0.010, 0.015),
    "agility": (0.005, 0.010, 0.015),
    "double_strike": (0.008, 0.016, 0.024),
    "reflect": (0.008, 0.016, 0.024),
    "dodge": (0.008, 0.016, 0.024),
    "bleed": (0.008, 0.016, 0.024),
    "stun": (0.012, 0.024, 0.035),
    "rage": (0.012, 0.024, 0.035),
    "venom": (0.012, 0.024, 0.035),
    "phoenix": (0.020, 0.035, 0.050),
    "execute": (0.020, 0.035, 0.050),
    # A hybrid is worth what it costs to make (owner 2026-12-04: at a flat 6% the 7-week «رگبار»
    # was as good as the 8-month «جلاد خشمگین», so nobody chased the hard ones). The order follows
    # how rare the two parents are: common+rare … legendary+epic.
    "barrage": (0.040, 0.040, 0.040),        # double_strike (rare) + sharpness (common)
    "mirror_shade": (0.050, 0.050, 0.050),   # dodge (rare) + reflect (rare)
    "thunder": (0.060, 0.060, 0.060),        # stun (epic) + agility (common)
    "thorn_venom": (0.070, 0.070, 0.070),    # reflect (rare) + venom (epic)
    "undying": (0.090, 0.090, 0.090),        # phoenix (legendary) + stone_skin (common)
    "berserk_exec": (0.100, 0.100, 0.100),   # execute (legendary) + rage (epic)
}
PERK_POWER_PCT_CAP = 0.40   # owner 2026-12-30 (was 0.20: two or three hybrids filled it)

_PERK_BY_RARITY: dict[str, list[str]] = {}
for _k, _d in PERKS.items():
    _PERK_BY_RARITY.setdefault(_d["rarity"], []).append(_k)


def slot_count(rarity: str) -> int:
    return int(constants.EQUIP_PERK_SLOTS.get(rarity, 0))


def ensure_slots(item: Equipment, *, save: bool = True) -> list:
    """Pad/truncate item.perks to the rarity's slot count. Preserves filled entries."""
    n = slot_count(item.rarity)
    raw = list(item.perks or [])
    # keep only valid entries; pad with None
    cleaned: list = []
    for entry in raw:
        if entry is None:
            cleaned.append(None)
        elif isinstance(entry, dict) and entry.get("key"):
            cleaned.append({"key": entry["key"], "lvl": max(1, min(3, int(entry.get("lvl", 1))))})
        else:
            cleaned.append(None)
    if len(cleaned) < n:
        cleaned.extend([None] * (n - len(cleaned)))
    elif len(cleaned) > n:
        cleaned = cleaned[:n]
    if cleaned != list(item.perks or []) or (item.perks is None and n):
        item.perks = cleaned
        if save and item.pk:
            item.save(update_fields=["perks"])
    return cleaned


def filled_keys(item: Equipment) -> set[str]:
    return {e["key"] for e in (item.perks or []) if isinstance(e, dict) and e.get("key")}


def perk_value(key: str, lvl: int) -> float:
    data = PERKS.get(key) or HYBRIDS.get(key)
    if not data:
        return 0.0
    vals = data.get("values")
    if not vals:
        return 0.0
    return float(vals[max(0, min(2, lvl - 1))])


def perk_label(key: str, lvl: int | None = None) -> str:
    data = PERKS.get(key) or HYBRIDS.get(key)
    if not data:
        return key
    name = data["name"]
    if lvl is None:
        return name
    roman = {1: "I", 2: "II", 3: "III"}.get(lvl, str(lvl))
    return f"{name} {roman}"


def perk_desc(key: str, lvl: int) -> str:
    data = PERKS.get(key) or HYBRIDS.get(key)
    if not data:
        return ""
    desc = data.get("desc", "")
    if key in HYBRIDS:   # the power is what really decides a fight — say it
        return f"{desc} · قدرت +{PERK_POWER_PCT[key][2] * 100:g}٪"
    v = perk_value(key, lvl)
    if key == "venom":
        return desc.format(x=f"{v:g}")
    return desc.format(pct=f"{v * 100:.0f}" if v <= 1 else f"{v:g}")


def perk_power(key: str, lvl: int) -> float:
    """What one power at this level adds, as a fraction (0 for level 0)."""
    vals = PERK_POWER_PCT.get(key)
    return vals[min(2, lvl - 1)] if vals and lvl > 0 else 0.0


def worn_perks(equipped_items: list[Equipment]) -> list[tuple[str, int]]:
    """Every engraved power on the worn gear as (key, level), copies included."""
    out = []
    for item in equipped_items or []:
        # only the rarity's real slots count — a stray entry on mythic (no slots) is ignored
        for entry in (item.perks or [])[:slot_count(getattr(item, "rarity", ""))]:
            if isinstance(entry, dict) and (entry.get("key") in PERKS or entry.get("key") in HYBRIDS):
                out.append((entry["key"], int(entry.get("lvl", 1))))
    return out


def aggregate_creature_perks(equipped_items: list[Equipment]) -> dict[str, int]:
    """Best level per perk key across all worn gear: the effects of a fight, where two chances to dodge
    are not added up."""
    best: dict[str, int] = {}
    for key, lvl in worn_perks(equipped_items):
        best[key] = max(lvl, best.get(key, 0))
    return best


def perk_power_sum(equipped_items: list[Equipment]) -> float:
    """The worn powers' share of the kaiju's power before the total limit. A copy counts like any other
    (owner 2026-12-29: a second «خشم» used to add nothing)."""
    return sum(PERK_POWER_PCT[key][max(0, min(2, lvl - 1))] for key, lvl in worn_perks(equipped_items) if key in PERK_POWER_PCT)


def perk_power_pct(equipped_items: list[Equipment]) -> float:
    """Total power fraction of the worn perks (no ORM: works on the pre-fetched items)."""
    return min(PERK_POWER_PCT_CAP, perk_power_sum(equipped_items))


def format_item_perk_lines(item: Equipment) -> list[str]:
    """Bot/Mini lines for an item's perk slots."""
    from game.emoji import get_emoji

    slots = ensure_slots(item, save=False)
    if not slots and slot_count(item.rarity) == 0:
        return []
    lines = []
    n = max(len(slots), slot_count(item.rarity))
    while len(slots) < n:
        slots.append(None)
    for entry in slots:
        if entry is None:
            lines.append("▫️ جای خالی قدرت")
            continue
        key, lvl = entry["key"], int(entry.get("lvl", 1))
        data = PERKS.get(key) or HYBRIDS.get(key) or {}
        desc = perk_desc(key, lvl)
        if key in PERKS:   # what it adds to the kaiju's power (hybrids already say theirs)
            desc += f" · قدرت +{PERK_POWER_PCT[key][lvl - 1] * 100:g}٪"
        icon = get_emoji(f"perk_{key}", "⚡")
        lines.append(f"{icon} {perk_label(key, lvl)} — {desc}")
        _ = data  # silence unused in some builds
    return lines


def format_creature_perk_summary(equipped_items: list[Equipment]) -> str:
    count: dict[tuple[str, int], int] = {}
    for one in worn_perks(equipped_items):
        count[one] = count.get(one, 0) + 1
    if not count:
        return ""
    bits = [perk_label(k, lvl) + (f" ×{n}" if n > 1 else "") for (k, lvl), n in sorted(count.items(), key=lambda x: -x[0][1])]
    return "⚡ " + " · ".join(bits[:6])


def _roll_perk_key(exclude: set[str], rng: random.Random) -> str:
    weights = constants.EQUIP_PERK_RARITY_WEIGHTS
    rarities = list(weights.keys())
    w = [weights[r] for r in rarities]
    # retry a few times if the rolled rarity's pool is fully excluded
    for _ in range(20):
        rarity = rng.choices(rarities, weights=w, k=1)[0]
        pool = [k for k in _PERK_BY_RARITY.get(rarity, []) if k not in exclude]
        if pool:
            return rng.choice(pool)
    # fallback: any non-excluded base perk
    all_keys = [k for k in PERKS if k not in exclude]
    if not all_keys:
        raise GameError("قدرت جدیدی برای حکاکی باقی نمونده.")
    return rng.choice(all_keys)


def assert_perk_forge(user: User) -> None:
    from game.buildings import building_level

    if building_level(user, "blacksmith") < constants.EQUIP_BLACKSMITH_PERK_LEVEL:
        raise GameError(
            f"برای قدرت‌ها باید آهنگری سطح {constants.EQUIP_BLACKSMITH_PERK_LEVEL} باشه."
        )


def _load_item(user: User, item_id: int, *, must_unequipped: bool = False) -> Equipment:
    item = Equipment.objects.select_for_update().filter(id=item_id, owner=user).first()
    if item is None:
        raise GameError("این تجهیزات پیدا نشد.")
    if must_unequipped and item.equipped_on_id is not None:
        raise GameError("اول تجهیز اهداکننده رو از تنش دربیار.")
    if slot_count(item.rarity) <= 0:
        raise GameError("فقط تجهیزات 🔱 تایتان و 🌌 کیهانی جای قدرت دارن — اساطیری‌ات رو اول تایتان کن.")
    ensure_slots(item)
    return item


@transaction.atomic
def engrave(user: User, item_id: int, *, rng: random.Random | None = None) -> dict:
    """Fill one empty perk slot with a random level-I power."""
    from game import forge_mats

    rng = rng or random.Random()
    lock_row(user)
    assert_perk_forge(user)
    item = _load_item(user, item_id)
    slots = list(item.perks or [])
    try:
        empty_i = next(i for i, e in enumerate(slots) if e is None)
    except StopIteration:
        raise GameError("جای خالی قدرت نداری — اول بازحکاکی کن یا سطح بالا ببر.")
    cost = constants.EQUIP_PERK_ENGRAVE
    forge_mats.spend(user, star_cores=cost["cores"], star_shards=cost["shards"], metal_dust=cost["dust"])
    key = _roll_perk_key(filled_keys(item), rng)
    slots[empty_i] = {"key": key, "lvl": 1}
    item.perks = slots
    item.save(update_fields=["perks"])
    announce = None
    if (
        constants.EQUIP_PERK_ANNOUNCE_LEGENDARY
        and PERKS.get(key, {}).get("rarity") == "legendary"
    ):
        announce = _announce_legendary(user, item, key)
    return {"item": item, "key": key, "lvl": 1, "slot": empty_i, "announce": announce}


@transaction.atomic
def reforge(
    user: User, item_id: int, slot_index: int,
    *, lock_slot: int | None = None, rng: random.Random | None = None,
) -> dict:
    """Replace the perk at slot_index with a new level-I roll. Cosmic may lock one other slot."""
    from game import forge_mats

    rng = rng or random.Random()
    lock_row(user)
    assert_perk_forge(user)
    item = _load_item(user, item_id)
    slots = list(item.perks or [])
    if slot_index < 0 or slot_index >= len(slots) or slots[slot_index] is None:
        raise GameError("این جای قدرت خالیه یا وجود نداره.")
    if lock_slot is not None:
        if item.rarity != "cosmic":
            raise GameError("قفل فقط روی تجهیزات کیهانی کار می‌کنه.")
        if lock_slot == slot_index:
            raise GameError("نمی‌تونی همون جایی که بازحکاکی می‌کنی رو قفل کنی.")
        if lock_slot < 0 or lock_slot >= len(slots) or slots[lock_slot] is None:
            raise GameError("جای قفل باید یه قدرت پر باشه.")
    cost = dict(constants.EQUIP_PERK_REFORGE)
    if lock_slot is not None:
        cost["cores"] += constants.EQUIP_PERK_REFORGE_LOCK_EXTRA_CORE
    forge_mats.spend(user, star_cores=cost["cores"], star_shards=cost["shards"], metal_dust=cost["dust"])
    old = slots[slot_index]
    exclude = filled_keys(item) - {old["key"]}
    key = _roll_perk_key(exclude, rng)
    slots[slot_index] = {"key": key, "lvl": 1}
    item.perks = slots
    item.save(update_fields=["perks"])
    announce = None
    if constants.EQUIP_PERK_ANNOUNCE_LEGENDARY and PERKS.get(key, {}).get("rarity") == "legendary":
        announce = _announce_legendary(user, item, key)
    return {"item": item, "old": old, "key": key, "lvl": 1, "slot": slot_index, "cost": cost,
            "announce": announce}


@transaction.atomic
def merge_perk_level(user: User, target_id: int, donor_id: int, key: str) -> dict:
    """Consume donor (unequipped) that has the same perk at the same level → target level+1."""
    from game import forge_mats

    lock_row(user)
    assert_perk_forge(user)
    if target_id == donor_id:
        raise GameError("اهداکننده باید یه تجهیز دیگه باشه.")
    target = _load_item(user, target_id)
    donor = _load_item(user, donor_id, must_unequipped=True)
    if key not in PERKS and key not in HYBRIDS:
        raise GameError("این قدرت وجود نداره.")
    t_slots = list(target.perks or [])
    d_slots = list(donor.perks or [])
    t_i = next((i for i, e in enumerate(t_slots) if isinstance(e, dict) and e.get("key") == key), None)
    d_i = next((i for i, e in enumerate(d_slots) if isinstance(e, dict) and e.get("key") == key), None)
    if t_i is None or d_i is None:
        raise GameError("هر دو تجهیز باید همین قدرت رو داشته باشن.")
    t_lvl = int(t_slots[t_i]["lvl"])
    d_lvl = int(d_slots[d_i]["lvl"])
    if t_lvl != d_lvl:
        raise GameError("سطح قدرت روی هر دو تجهیز باید یکسان باشه.")
    if t_lvl >= 3:
        raise GameError("این قدرت همین الان سطح III ـه.")
    dust = constants.EQUIP_PERK_MERGE_DUST_PER_LEVEL * t_lvl
    forge_mats.spend(user, metal_dust=dust)
    t_slots[t_i] = {"key": key, "lvl": t_lvl + 1}
    target.perks = t_slots
    target.save(update_fields=["perks"])
    donor_name = donor.name
    donor.delete()
    return {
        "item": target, "key": key, "lvl": t_lvl + 1,
        "dust": dust, "donor_name": donor_name,
    }


@transaction.atomic
def level_up_perk(user: User, item_id: int, slot: int) -> dict:
    """«تقویت قدرت»: raise the base perk in `slot` one level with forge mats (no donor)."""
    from game import forge_mats

    lock_row(user)
    assert_perk_forge(user)
    item = _load_item(user, item_id)
    slots = list(item.perks or [])
    if not (0 <= slot < len(slots)) or not isinstance(slots[slot], dict):
        raise GameError("این جای قدرت خالیه یا وجود نداره.")
    key, lvl = slots[slot]["key"], int(slots[slot].get("lvl", 1))
    if key not in PERKS:
        raise GameError("قدرت دورگه سطح نداره — همین حالا در اوجه.")
    if lvl >= 3:
        raise GameError("این قدرت همین الان سطح III ـه.")
    cost = constants.EQUIP_PERK_LEVELUP[lvl]
    forge_mats.spend(user, star_cores=cost["cores"], star_shards=cost["shards"], metal_dust=cost["dust"])
    slots[slot] = {"key": key, "lvl": lvl + 1}
    item.perks = slots
    item.save(update_fields=["perks"])
    return {"item": item, "key": key, "lvl": lvl + 1, "cost": cost}


def hybrid_ready(item: Equipment) -> str | None:
    """If two level-III base perks on this item match a formula, return the hybrid key."""
    lvl3 = {
        e["key"] for e in (item.perks or [])
        if isinstance(e, dict) and int(e.get("lvl", 0)) >= 3 and e["key"] in PERKS
    }
    for pair, hybrid in HYBRID_FORMULAS.items():
        if pair <= lvl3:
            return hybrid
    return None


@transaction.atomic
def craft_hybrid(user: User, item_id: int) -> dict:
    from game import forge_mats

    lock_row(user)
    assert_perk_forge(user)
    item = _load_item(user, item_id)
    hybrid = hybrid_ready(item)
    if not hybrid:
        raise GameError("فرمولی آماده نیست — دو قدرت سطح III که با هم ترکیب بشن لازم داری.")
    parents = set(HYBRIDS[hybrid]["parents"])
    forge_mats.spend(user, star_cores=constants.EQUIP_PERK_HYBRID_CORES)
    slots = list(item.perks or [])
    # replace first parent slot with hybrid; clear second parent slot
    parent_indices = [
        i for i, e in enumerate(slots)
        if isinstance(e, dict) and e.get("key") in parents and int(e.get("lvl", 0)) >= 3
    ]
    if len(parent_indices) < 2:
        raise GameError("فرمولی آماده نیست.")
    first, second = parent_indices[0], parent_indices[1]
    slots[first] = {"key": hybrid, "lvl": 3}
    slots[second] = None
    item.perks = slots
    item.save(update_fields=["perks"])
    first_ever, discoverer = _record_discovery(user, hybrid)
    announce = None
    if first_ever and constants.EQUIP_PERK_ANNOUNCE_HYBRID_FIRST:
        announce = _announce_hybrid(user, item, hybrid)
    return {
        "item": item, "hybrid": hybrid, "first_ever": first_ever,
        "discoverer": discoverer, "announce": announce,
    }


def _record_discovery(user: User, hybrid: str) -> tuple[bool, User | None]:
    # nested atomic → IntegrityError stays in a savepoint and doesn't poison the outer txn
    try:
        with transaction.atomic():
            PerkDiscovery.objects.create(perk_key=hybrid, discoverer=user)
            return True, user
    except IntegrityError:
        row = PerkDiscovery.objects.filter(perk_key=hybrid).select_related("discoverer").first()
        return False, row.discoverer if row else None


def discoveries() -> dict[str, dict]:
    """{hybrid_key: {lab_name, user_id, at}} for all discovered hybrids."""
    out = {}
    for row in PerkDiscovery.objects.select_related("discoverer").all():
        out[row.perk_key] = {
            "user_id": row.discoverer_id,
            "lab_name": row.discoverer.lab_name or row.discoverer.first_name,
            "at": row.discovered_at,
        }
    return out


def guide_text() -> str:
    found = discoveries()
    n = len(found)
    lines = [
        "✒️ <b>قدرت‌های تجهیز</b>",
        "🔱 تایتان 2 · 🌌 کیهانی 3 جای قدرت دارن (اساطیری جای قدرت نداره).",
        f"6 قدرت دورگه‌ی مخفی وجود داره · کشف‌شده: <code>{n}</code> از <code>6</code>",
        "هرچی ساختن یه دورگه سخت‌تر باشه، قوی‌تره: از +4٪ تا +10٪ قدرت هیولا.",
        f"قدرت‌های همه‌ی تجهیزات با هم جمع می‌شن، حتی تکراری‌ها (جمعاً حداکثر +{PERK_POWER_PCT_CAP * 100:g}٪).",
    ]
    for key, meta in HYBRIDS.items():
        if key in found:
            a, b = meta["parents"]
            lines.append(
                f"🧬 <b>{meta['name']}</b> (+{PERK_POWER_PCT[key][2] * 100:g}٪) = {perk_label(a)} III + {perk_label(b)} III"
                f"\n   کاشف: {found[key]['lab_name']}"
            )
    return "\n".join(lines)


def _announce_legendary(user: User, item: Equipment, key: str) -> str:
    import html

    from bio_lab.repository import lab_mention

    from game.blacksmith import push_group_announcement

    text = (
        f"⚡ <b>قدرت افسانه‌ای حکاکی شد!</b>\n"
        f"{lab_mention(user)} «{html.escape(item.name)}» گرفت: "
        f"<b>{perk_label(key, 1)}</b>"
    )
    push_group_announcement(user, text)
    return text


def _announce_hybrid(user: User, item: Equipment, hybrid: str) -> str:
    import html

    from bio_lab.repository import lab_mention

    from game.blacksmith import push_group_announcement

    text = (
        f"🧬 <b>اولین {HYBRIDS[hybrid]['name']} سرور ساخته شد!</b>\n"
        f"{lab_mention(user)} روی «{html.escape(item.name)}» کشف کرد."
    )
    push_group_announcement(user, text)
    return text

"""«کیمیاگری» — burn free kaiju/gear with a 2/4/6 ticket for a scored random reward.

Replaces the player-facing black-market hub slot (hall 4). Auctions stay in
game/blackmarket.py for admin/settle only.

Rewards: creature / equipment / mats / 1-day buff / diamonds — tables per ticket.

The 6-seal with six mythic KAIJU brings a mythic kaiju for sure, 1★ or by luck 2★ (owner, 2026-12-25).
Mythic gear, alone or among them, and the smaller seals keep the tables below.

Reopened 2026-12-21 with the owner's balance. What comes out is otherwise 1★ / level 1 and never above
mythic (a full 6-seal used to give a 5★ kaiju): stars and levels stay the business of fusion and the
forge. Titan and cosmic gear neither comes out nor goes in. Six slots need about five mythic pieces.
Diamonds fall once a day; after that their share goes to the other prizes. «صبر طلایی» counts the
6-seal only. Victims that share an element pass it on to the kaiju that comes out.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from django.db import transaction
from django.db.models import F

from bio_lab.models import Creature, Equipment, User
from bio_lab.repository import creature_name, lock_row
from game import constants
from game.creature import GameError
from game.equipment import roll_equipment

ALCHEMY_ENABLED = True


def assert_alchemy_open() -> None:
    if not ALCHEMY_ENABLED:
        raise GameError("⚗ کیمیاگری فعلاً خاموشه — به‌زودی با بالانس جدید برمی‌گرده.")

# ── Tickets ───────────────────────────────────────────────────────────────────

TICKET_SIZES = (2, 4, 6)
TICKET_FIELD = {2: "alchemy_ticket_2", 4: "alchemy_ticket_4", 6: "alchemy_ticket_6"}
TICKET_CAP = {2: 40, 4: 20, 6: 12}
# points a full furnace needs: the same per victim for every seal
TICKET_SCORE_CAP = {2: 33.0, 4: 67.0, 6: 100.0}
# DNA to cast (sink). Soft enough for midgame; top rite is a real spend.
TICKET_DNA_COST = {2: 1_500, 4: 6_000, 6: 18_000}
TICKET_LABEL = {2: "مُهر خرد", 4: "مُهر آذر", 6: "مُهر سیمرغ"}
TICKET_BLURB = {
    2: "۲ قربانی · کوره با ۳۳ امتیاز پر می‌شه",
    4: "۴ قربانی · کوره با ۶۷ امتیاز پر می‌شه",
    6: "۶ قربانی · کوره با ۱۰۰ امتیاز پر می‌شه",
}

# Points of a 1★ level-1 victim (owner, 2026-12-21): six mythic pieces make 30, a mythic kaiju 11,
# legendary is half of mythic, and each rarity below is 20% less than the one above it — except the
# junk kaiju, which drop: a common one is worth an epic piece, not more than a legendary one.
# Level and stars multiply it the same way for every rarity, so the ratios always hold.
CREATURE_POINTS = {"common": 2.0, "rare": 3.0, "epic": 4.4, "legendary": 5.5, "mythic": 11.0}
CREATURE_STAR_GROWTH = 0.18      # each star above the first
CREATURE_LEVEL_GROWTH = 0.0084   # each level above the first
PREMIUM_ELEMENT_MULT = 1.5       # crystal and plasma

EQUIP_POINTS = {"common": 1.3, "rare": 1.6, "epic": 2.0, "legendary": 2.5, "mythic": 5.0}
EQUIP_LEVEL_GROWTH = 0.029       # each + above the first: +30 is worth 1.84×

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

# «صبر طلایی», the 6-seal only (owner, 2026-12-21): PITY_GOAL of its rites in a row without a mythic
# pay a mythic kaiju of the player's choice (a CreaturePickTicket). Smaller seals, and a furnace below
# PITY_MIN_FILL, neither fill nor reset it — otherwise five cheap rites would buy a chosen mythic.
PITY_SIZE = 6
PITY_GOAL = 5
PITY_MIN_FILL = 0.70
# this seal with only mythic kaiju → a mythic kaiju for sure; the chance, in percent, that it has two stars
SURE_SIZE = 6
SURE_TWO_STARS = 30
DIAMOND_ACTION = "alchemy_diamond"   # DailyActionLog: diamonds were won today
BANNED_INPUTS = ("titan", "cosmic")


@dataclass
class AlchemyInput:
    kind: str  # "creature" | "equipment"
    obj_id: int
    label: str
    rarity: str
    raw_score: float
    detail: str
    element: str = ""    # kaiju only
    guarded: str = ""    # why the player probably wants to keep it ("" = spare)


def ticket_balance(user: User) -> dict[int, int]:
    return {n: max(0, int(getattr(user, TICKET_FIELD[n], 0) or 0)) for n in TICKET_SIZES}


def seals_total(user: User) -> int:
    return sum(ticket_balance(user).values()) if ALCHEMY_ENABLED else 0


def seals_ready(user: User) -> int:
    """Seals whose rite the player can pay for now."""
    dna = int(user.dna_fragments or 0)
    return sum(n for size, n in ticket_balance(user).items() if dna >= dna_cost_for(size)) if ALCHEMY_ENABLED else 0


def full_seal(user: User) -> int | None:
    """The dearest seal that is at its cap (a new one becomes gold)."""
    have = ticket_balance(user)
    return next((size for size in reversed(TICKET_SIZES) if have[size] >= TICKET_CAP[size]), None)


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


# A seal that does not fit under TICKET_CAP is paid out in gold, dearer seals for more (owner,
# 2026-12-21: it used to vanish without a word). The basic box costs 500 gold and drops a small seal every fourth
# time: anything near its price would let a player with full seals print gold from boxes.
OVERFLOW_GOLD = {2: 500, 4: 5_000, 6: 25_000}


def give(user: User, size: int, amount: int = 1) -> dict:
    """grant_tickets + gold for the ones that did not fit → {"size", "added", "over", "gold"}.
    The caller holds the player's row."""
    amount = max(0, int(amount))
    added = grant_tickets(user, size, amount)
    over = amount - added
    gold = over * OVERFLOW_GOLD.get(size, 0)
    if gold:
        from game import ledger

        User.objects.filter(pk=user.pk).update(coins=F("coins") + gold)
        user.coins = int(user.coins or 0) + gold
        ledger.record_gain(user, "alchemy", coins=gold)
    return {"size": size, "added": added, "over": over, "gold": gold}


def over_text(size: int, over: int, gold: int) -> str:
    return f"{TICKET_LABEL[size]} پر بود؛ {over} تا شد {gold:,} طلا"


def seal_notes(seals: list[dict], *, gained: bool = True) -> list[str]:
    """Plain lines for the results of give(), summed per seal: what came in, what became gold."""
    out = []
    for size in reversed(TICKET_SIZES):
        rows = [s for s in seals if s["size"] == size]
        added, over, gold = (sum(s[k] for s in rows) for k in ("added", "over", "gold"))
        if added and gained:
            out.append(f"{added}× {TICKET_LABEL[size]}")
        if over:
            out.append(over_text(size, over, gold))
    return out


def dna_cost_for(size: int) -> int:
    return int(TICKET_DNA_COST.get(size, 0))


def _creature_raw(creature: Creature) -> float:
    star = max(1, int(creature.star_level or 1))
    level = max(1, int(creature.level or 1))
    points = CREATURE_POINTS.get(creature.rarity, CREATURE_POINTS["common"]) * (
        1 + CREATURE_STAR_GROWTH * (star - 1) + CREATURE_LEVEL_GROWTH * (level - 1)
    )
    return points * PREMIUM_ELEMENT_MULT if constants.is_premium_element(creature.element or "") else points


def _equip_raw(item: Equipment) -> float:
    level = min(30, max(1, int(item.level or 1)))
    return EQUIP_POINTS.get(item.rarity, EQUIP_POINTS["common"]) * (1 + EQUIP_LEVEL_GROWTH * (level - 1))


def _guard_reason(creature: Creature, team_ids=()) -> str:
    """A kaiju the player likely cares about: shown last, never auto-picked, confirmed twice."""
    if creature.id in team_ids:
        return "توی تیم"
    if getattr(creature, "shadow_level", 0):
        return "فرم سیاه"
    if getattr(creature, "skin_key", ""):
        return "اسکین‌دار"
    if int(creature.star_level or 1) >= 3:
        return f"{creature.star_level} ستاره"
    if (getattr(creature, "custom_name", "") or "").strip():
        return "نام‌دار"
    return ""


def _team_ids(user: User) -> set[int]:
    from bio_lab.models import DefenseTeam, Team

    out: set[int] = set()
    for model in (Team, DefenseTeam):
        for row in model.objects.filter(owner=user).values_list("slot1_id", "slot2_id", "slot3_id"):
            out.update(i for i in row if i)
    return out


def shared_element(inputs: list[AlchemyInput]) -> str | None:
    """The element every victim has — all of them kaiju. Crystal / plasma never pass on: that
    would turn junk premium kaiju into guaranteed premium mythics."""
    els = {i.element for i in inputs}
    if len(els) != 1:
        return None
    el = els.pop()
    return el if el and not constants.is_premium_element(el) else None


def sure_mythic(size: int, inputs: list[AlchemyInput]) -> bool:
    return size == SURE_SIZE and bool(inputs) and all(i.kind == "creature" and i.rarity == "mythic" for i in inputs)


def score_creature(creature: Creature, team_ids=()) -> AlchemyInput:
    raw = _creature_raw(creature)
    return AlchemyInput(
        kind="creature",
        obj_id=creature.id,
        label=creature_name(creature),
        rarity=creature.rarity,
        raw_score=round(raw, 2),
        detail=f"{constants.RARITY_LABELS.get(creature.rarity, creature.rarity)} · "
               f"{creature.star_level}★ · سطح {creature.level}",
        element=creature.element or "",
        guarded=_guard_reason(creature, team_ids),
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
    """The victims' points, up to what fills this seal's furnace."""
    return round(max(0.0, min(TICKET_SCORE_CAP[size], float(raw_total))), 2)


def score_fill(score: float, size: int) -> float:
    """0..1 how full the ticket score bar is."""
    cap = TICKET_SCORE_CAP.get(size) or 100.0
    return max(0.0, min(1.0, float(score) / float(cap)))


def band_for_score(percent: float) -> str:
    """The rite's label, by how full the furnace is (0..100)."""
    return next((key for key, lo, _hi in reversed(BANDS) if percent >= lo), "D")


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
    if item.rarity in BANNED_INPUTS:
        raise GameError("تجهیز تایتان و کیهانی توی کوره نمی‌ره.")
    if item.equipped_on_id is not None:
        raise GameError("تجهیز پوشیده‌شده رو نمی‌شه قربانی کرد — اول دربیار.")


def resolve_inputs(user: User, picks: list[dict]) -> list[AlchemyInput]:
    if not picks:
        raise GameError("حداقل یک ورودی انتخاب کن.")
    seen: set[tuple[str, int]] = set()
    out: list[AlchemyInput] = []
    team = _team_ids(user)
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
            out.append(score_creature(c, team_ids=team))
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
        raise GameError("نوع مُهر نامعتبره.")
    if len(picks) != size:
        raise GameError(f"برای {TICKET_LABEL[size]} باید دقیقاً {size} قربانی انتخاب کنی.")
    have = ticket_balance(user).get(size, 0)
    if have < 1:
        raise GameError(f"{TICKET_LABEL[size]} نداری.")
    inputs = resolve_inputs(user, picks)
    raw_total = round(sum(i.raw_score for i in inputs), 2)
    score = normalize_score(raw_total, size)
    fill = score_fill(score, size)
    loot = loot_preview(size, score, fill, diamonds=diamonds_left(user))
    sure = sure_mythic(size, inputs)
    if sure:
        loot["sure"] = True
    band = band_for_score(100 * fill)
    cost = dna_cost_for(size)
    return {
        "size": size,
        "inputs": inputs,
        "raw_total": raw_total,
        "score": score,
        "score_cap": TICKET_SCORE_CAP[size],
        "fill": round(fill, 4),
        "band": band,
        "power": fill,
        "loot": loot,
        "dna_cost": cost,
        "dna_have": int(user.dna_fragments or 0),
        "sure": sure,
        "pity_counts": not sure and pity_counts(size, fill),   # a certain mythic neither fills nor empties it
        "element": shared_element(inputs),
        "tickets": ticket_balance(user),
    }


# ── Reward tables ─────────────────────────────────────────────────────────────

CREATURE_RARITY_LADDER = ["common", "rare", "epic", "legendary", "mythic"]
EQUIP_RARITY_LADDER = ["common", "rare", "epic", "legendary", "mythic"]

# Full-bar tables (fill ≈ 1). Weights sum to 100.
# unit = creature or equipment (split inside).
_FULL_TABLES: dict[int, list[tuple[str, float]]] = {
    # سیمرغ, full: 70% mythic unit, 15% mats, 10% buff, 5% diamonds
    6: [("unit_mythic", 70.0), ("mats", 15.0), ("buff", 10.0), ("diamonds", 5.0)],
    # آذر, full: legendary floor + some mythic; smaller mats/diamonds
    4: [("unit_legend", 55.0), ("mats", 20.0), ("buff", 15.0), ("diamonds", 10.0)],
    # خرد, full: epic floor + legendary sprinkle
    2: [("unit_epic", 45.0), ("mats", 30.0), ("buff", 15.0), ("diamonds", 10.0)],
}

# Low fill: mostly mats, weak unit
_LOW_TABLES: dict[int, list[tuple[str, float]]] = {
    6: [("unit_weak", 40.0), ("mats", 40.0), ("buff", 12.0), ("diamonds", 8.0)],
    4: [("unit_weak", 35.0), ("mats", 45.0), ("buff", 12.0), ("diamonds", 8.0)],
    2: [("unit_weak", 30.0), ("mats", 50.0), ("buff", 12.0), ("diamonds", 8.0)],
}


def diamonds_left(user: User) -> bool:
    """Diamonds fall from the furnace once a day."""
    from game.daily import get_daily_count

    return get_daily_count(user, DIAMOND_ACTION) == 0


def _blend_tables(size: int, fill: float, diamonds: bool = True) -> list[tuple[str, float]]:
    """Lerp low→full table by fill^1.2 so mid scores still lean safe. `diamonds=False` drops that
    row: weights are relative, so its share spreads over the others."""
    low = dict(_LOW_TABLES[size])
    full = dict(_FULL_TABLES[size])
    keys = list(dict.fromkeys([*low, *full]))
    t = max(0.0, min(1.0, float(fill))) ** 1.2
    out = []
    for k in keys:
        w = (1.0 - t) * low.get(k, 0.0) + t * full.get(k, 0.0)
        if w > 0.01 and (diamonds or k != "diamonds"):
            out.append((k, w))
    return out


def _pick_weighted(rows: list[tuple[str, float]]) -> str:
    keys = [k for k, _ in rows]
    weights = [w for _, w in rows]
    return random.choices(keys, weights=weights, k=1)[0]


def _unit_rarity(kind: str, size: int, fill: float) -> tuple[str, str]:
    """Return (creature_or_equip, rarity)."""
    is_cre = random.random() < 0.5
    fill = max(0.0, min(1.0, fill))
    if kind == "unit_mythic":
        rarity = "mythic"
    elif kind == "unit_legend":
        # legendary base, mythic climb with fill
        if random.random() < 0.25 + 0.35 * fill:
            rarity = "mythic"
        else:
            rarity = "legendary"
    elif kind == "unit_epic":
        roll = random.random()
        if roll < 0.08 * fill:
            rarity = "mythic"
        elif roll < 0.35 + 0.25 * fill:
            rarity = "legendary"
        else:
            rarity = "epic"
    else:  # unit_weak
        ladder = ["common", "rare", "epic", "legendary"]
        idx = min(len(ladder) - 1, int((0.15 + 0.7 * fill) * (len(ladder) - 1) + random.random()))
        rarity = ladder[idx]
        if size >= 4 and rarity == "common" and fill > 0.4:
            rarity = "rare"
    return ("creature" if is_cre else "equip"), rarity


def _mats_amount(size: int, fill: float) -> tuple[int, int]:
    """(dust, shards) — scales with ticket + fill."""
    base = {2: (80, 2), 4: (250, 4), 6: (600, 8)}[size]   # dust ×10, shards ×2: owner 2026-12-21
    mult = 0.4 + 0.9 * fill
    dust = max(1, int(round(base[0] * mult * random.uniform(0.85, 1.15))))
    shards = max(1, int(round(base[1] * mult * random.uniform(0.7, 1.2))))
    return dust, shards


def _diamonds_range(size: int, fill: float) -> tuple[int, int]:
    base = {2: (2, 6), 4: (5, 14), 6: (12, 28)}[size]
    lo = max(1, int(base[0] * (0.5 + 0.5 * fill)))
    return lo, max(lo, int(base[1] * (0.5 + 0.5 * fill)))


def _diamonds_amount(size: int, fill: float) -> int:
    return random.randint(*_diamonds_range(size, fill))


def loot_preview(size: int, score: float, fill: float | None = None, diamonds: bool = True) -> dict:
    """Human-readable odds snapshot for confirm UI."""
    fill = score_fill(score, size) if fill is None else float(fill)
    rows = _blend_tables(size, fill, diamonds)
    total = sum(w for _, w in rows) or 1.0
    pct = {k: round(100.0 * w / total, 1) for k, w in rows}
    tip = {
        6: "اساطیری (هیولا یا تجهیز)",
        4: "افسانه‌ای…اساطیری",
        2: "حماسی…افسانه‌ای",
    }[size]
    return {
        "fill": round(fill, 4),
        "power": round(fill, 4),
        "table_pct": pct,
        "unit_tip": tip,
        "buff_chance_pct": int(round(pct.get("buff", 0))),
        "mats_chance_pct": int(round(pct.get("mats", 0))),
        "diamonds_chance_pct": int(round(pct.get("diamonds", 0))),
        "diamonds_range": _diamonds_range(size, fill), "diamonds_today": not diamonds,
        # two numbers: a half-empty furnace mostly pays the weaker unit, not what `unit_tip` names
        "unit_chance_pct": int(round(sum(pct.get(k, 0) for k in ("unit_mythic", "unit_legend", "unit_epic")))),
        "weak_chance_pct": int(round(pct.get("unit_weak", 0))),
        "dna_cost": dna_cost_for(size),
    }


def prize_rows(loot: dict) -> list[list[str]]:
    """What may come out, as [kind, text]: the players see no chance anywhere (owner, 2026-12-25)."""
    if loot.get("sure"):
        return [["unit", "حتماً یه هیولای اساطیری، 1 یا 2 ستاره"]]
    low, high = loot["diamonds_range"]
    rows = [
        ("unit", loot["unit_tip"], loot["unit_chance_pct"]),
        ("weak", "هیولا یا تجهیز ضعیف‌تر", loot["weak_chance_pct"]),
        ("mats", "خرده و خاکه", loot["mats_chance_pct"]),
        ("buff", "بوست 1 روزه", loot["buff_chance_pct"]),
        ("diamonds", f"{low} تا {high} الماس", loot["diamonds_chance_pct"]),
    ]
    return [[kind, text] for kind, text, may in rows if may > 0]


def _make_creature(user: User, rarity: str, element: str | None = None, stars: int = 1) -> Creature:
    """A level-1 kaiju, whatever burned for it."""
    mult = constants.RARITY_STAT_MULTIPLIER.get(rarity, 1.0)
    element = element or constants.random_element()
    return Creature.objects.create(
        owner=user,
        name=constants.random_species_name(element),
        element=element,
        rarity=rarity,
        star_level=stars,
        base_hp=round(constants.STARTER_BASE_HP * mult),
        base_atk=round(constants.STARTER_BASE_ATK * mult),
        base_def=round(constants.STARTER_BASE_DEF * mult),
        base_spd=round(constants.STARTER_BASE_SPD * mult),
        is_active=False,
    )


def _grant_buff_day(user: User) -> str:
    """One-day timed buff (or a charge buff, which waits until it is used). Returns the full label."""
    from game import alchemy_buffs

    # Prefer timed day buffs; sometimes a charge utility.
    if random.random() < 0.65:
        key = random.choice(("hunt_loot", "mine_prod"))
        alchemy_buffs.grant(user, key, hours=24)
        return f"{alchemy_buffs.label(key)} تا 24 ساعت"
    else:
        key = random.choice(("free_hunt", "arena_no_shield_cost", "fusion_free"))
        alchemy_buffs.grant(user, key)
    return alchemy_buffs.label(key)


def grant_alchemy_rewards(
    user: User, size: int, score: float, inputs: list[AlchemyInput], band: str,
) -> dict:
    fill = score_fill(score, size)
    sure = sure_mythic(size, inputs)
    kind = "unit_mythic" if sure else _pick_weighted(_blend_tables(size, fill, diamonds_left(user)))
    lines: list[str] = []
    out: dict = {
        "kind": "alchemy",
        "band": band,
        "power": round(fill, 4),
        "fill": round(fill, 4),
        "roll": kind,
        "lines": lines,
    }

    if kind.startswith("unit_"):
        slot, rarity = ("creature", "mythic") if sure else _unit_rarity(kind, size, fill)
        if slot == "creature":
            stars = 2 if sure and random.random() * 100 < SURE_TWO_STARS else 1
            c = _make_creature(user, rarity, shared_element(inputs), stars)
            out["creature"] = c
            out["primary"] = {"kind": "creature", "rarity": rarity}
            lines.append(f"هیولای {constants.RARITY_LABELS.get(rarity, rarity)} «{c.name}»" + (" · 2 ستاره" if stars == 2 else ""))
        else:
            item = roll_equipment(user, rarity)
            out["equipment"] = item
            out["primary"] = {"kind": "equip", "rarity": rarity}
            lines.append(f"تجهیز {constants.equip_rarity_label(rarity)} «{item.name}»")
    elif kind == "mats":
        from game import forge_mats

        dust, shards = _mats_amount(size, fill)
        forge_mats.add(user, metal_dust=dust, star_shards=shards, source="alchemy")
        out["mats"] = {"dust": dust, "shards": shards}
        bit = [f"{dust:,} خاکه‌ی فلز"]
        if shards:
            bit.append(f"{shards:,} خرده‌ی ستاره")
        lines.append(" + ".join(bit))
    elif kind == "buff":
        label = _grant_buff_day(user)
        out["buff"] = {"label": label}
        lines.append(f"بوست: {label}")
    elif kind == "diamonds":
        from game.daily import record_action

        record_action(user, DIAMOND_ACTION)
        n = _diamonds_amount(size, fill)
        User.objects.filter(pk=user.pk).update(diamonds=F("diamonds") + n)
        user.diamonds = int(user.diamonds or 0) + n
        out["diamonds"] = n
        lines.append(f"{n:,} الماس")
        from game import ledger
        ledger.record_gain(user, "alchemy", diamonds=n)
    else:
        lines.append("جایزه رول نشد")

    out["text"] = " · ".join(lines)
    return out


def pity_counts(size: int, fill: float) -> bool:
    return size == PITY_SIZE and fill >= PITY_MIN_FILL


def _advance_pity(user: User, counts: bool, reward: dict) -> None:
    """«صبر طلایی»: count a 6-seal rite (the caller holds the player's row) and pay when it fills."""
    if not counts:
        return
    if (reward.get("primary") or {}).get("rarity") == "mythic":
        points = 0
    else:
        points = int(user.alchemy_pity or 0) + 1
    if points >= PITY_GOAL:
        from game import creature_pick

        points = 0
        creature_pick.grant_tickets(user, "mythic", 1, star_level=1)
        reward["pity"] = True
        reward["lines"].append("صبر طلایی: یه هیولای اساطیری به انتخاب خودت")
        reward["text"] = " · ".join(reward["lines"])
    User.objects.filter(pk=user.pk).update(alchemy_pity=points)
    user.alchemy_pity = points


@transaction.atomic
def perform(user: User, size: int, picks: list[dict]) -> dict:
    """Spend ticket + DNA, burn inputs, grant table reward."""
    assert_alchemy_open()
    user = lock_row(user)
    prev = preview(user, size, picks)
    cost = int(prev["dna_cost"])
    if int(user.dna_fragments or 0) < cost:
        raise GameError(
            f"دی‌ان‌ای کافی نیست — نیاز به <code>{cost:,}</code> "
            f"(داری <code>{int(user.dna_fragments or 0):,}</code>)."
        )
    field = TICKET_FIELD[size]
    if int(getattr(user, field, 0) or 0) < 1:
        raise GameError(f"مُهر {TICKET_LABEL[size]} نداری.")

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

    if creature_ids:
        Equipment.objects.filter(equipped_on_id__in=creature_ids).update(equipped_on=None)
        Creature.objects.filter(id__in=creature_ids, owner=user).delete()
    if equip_ids:
        Equipment.objects.filter(id__in=equip_ids, owner=user, equipped_on__isnull=True).delete()

    band = prev["band"]
    reward = grant_alchemy_rewards(user, size, prev["score"], prev["inputs"], band)
    _advance_pity(user, prev["pity_counts"], reward)
    return {
        "score": prev["score"],
        "raw_total": prev["raw_total"],
        "band": band,
        "power": prev["power"],
        "fill": prev["fill"],
        "loot": prev["loot"],
        "dna_cost": cost,
        "size": size,
        "reward": reward,
        "pity": int(user.alchemy_pity or 0),
        "pity_counts": prev["pity_counts"],
        "tickets": ticket_balance(user),
    }


def _by_rarity():
    """Best rarity first in SQL (the column is text: plain "-rarity" sorts alphabetically)."""
    from django.db.models import Case, IntegerField, Value, When

    return Case(*[When(rarity=r, then=Value(n)) for r, n in RARITY_RANK.items()],
                default=Value(0), output_field=IntegerField()).desc()


def candidates_creatures(user: User, *, below_mythic: bool = False) -> list[AlchemyInput]:
    """Free kaiju, the spare ones first (highest score first), the ones worth keeping last."""
    from game.workers import busy_creature_ids

    qs = Creature.objects.filter(owner=user, is_active=False).exclude(id__in=busy_creature_ids(user))
    if below_mythic:
        qs = qs.exclude(rarity="mythic")
    pool = list(qs.order_by(_by_rarity(), "-star_level", "-level", "id")[:200])
    team = _team_ids(user)
    rows = [score_creature(c, team) for c in pool]
    rows.sort(key=lambda x: (bool(x.guarded), -x.raw_score))
    return rows


def suggest(user: User, size: int) -> list[AlchemyInput]:
    """«چیدن خودکار»: the strongest SPARE victims — nothing guarded, nothing mythic or above."""
    if size not in TICKET_SIZES:
        raise GameError("نوع مُهر نامعتبره.")
    # asked of the DB without the mythics: a rich bag has more than one page of them
    pool = [i for i in (*candidates_creatures(user, below_mythic=True), *candidates_equipment(user, below_mythic=True))
            if not i.guarded]
    pool.sort(key=lambda i: -i.raw_score)
    return pool[:size]


def candidates_equipment(user: User, *, below_mythic: bool = False) -> list[AlchemyInput]:
    qs = Equipment.objects.filter(owner=user, equipped_on__isnull=True).exclude(rarity__in=BANNED_INPUTS)
    if below_mythic:
        qs = qs.exclude(rarity="mythic")
    rows = [score_equipment(it) for it in qs.order_by(_by_rarity(), "-level", "id")[:200]]
    rows.sort(key=lambda x: -x.raw_score)
    return rows

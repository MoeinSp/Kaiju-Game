"""«کیمیاگری» — mini adapter over game/alchemy.py (hub slot formerly black market).

Leftover auction chest opens stay on open/ for players who still have unopened BM boxes.
"""

from __future__ import annotations

from game import alchemy as alch
from game import alchemy_buffs
from bio_lab.models import Creature, Equipment
from game import constants
from game.creature import GameError
from telgame_site.mini.api.shop import feature_img, hall_gate, item_dict
from telgame_site.mini.core import clean, creature_dict, creature_list, endpoint, need_int


def _input_dict(inp: alch.AlchemyInput) -> dict:
    return {
        "kind": inp.kind, "id": inp.obj_id, "label": clean(inp.label),
        "rarity": inp.rarity, "score": inp.raw_score, "detail": clean(inp.detail),
        "element": inp.element, "guarded": inp.guarded,
    }


def _tiles(user, inputs: list[alch.AlchemyInput]) -> list[dict]:
    """The inputs with the picture and numbers of a normal kaiju / gear tile, order kept."""
    ids = {k: [i.obj_id for i in inputs if i.kind == k] for k in ("creature", "equipment")}
    cards = {("creature", c["id"]): c
             for c in creature_list(user, Creature.objects.filter(owner=user, id__in=ids["creature"]))} if ids["creature"] else {}
    cards.update({("equipment", it.id): item_dict(it)
                  for it in Equipment.objects.filter(owner=user, id__in=ids["equipment"])})
    return [{**_input_dict(i), "card": cards[(i.kind, i.obj_id)]} for i in inputs if (i.kind, i.obj_id) in cards]


def _picks(data) -> tuple[int, list[dict]]:
    size = need_int(data, "size", 2, 6)
    picks = data.get("picks")
    if size not in alch.TICKET_SIZES or not isinstance(picks, list) or len(picks) > size:
        raise GameError("انتخاب نامعتبره.")
    try:
        return size, [{"kind": p["kind"], "id": int(p["id"])} for p in picks]
    except (KeyError, TypeError, ValueError):
        raise GameError("انتخاب نامعتبره.")


@endpoint()
def panel(request, user):
    hall_gate(user, "blackmarket")
    if not alch.ALCHEMY_ENABLED:
        return {
            "disabled": True,
            "message": "کیمیاگری فعلاً خاموشه — به‌زودی با بالانس جدید برمی‌گرده.",
            "img": feature_img("blackmarket"),
            "unopened": _unopened(user),
            "tickets": {2: 0, 4: 0, 6: 0},
            "caps": dict(alch.TICKET_CAP),
            "dna": int(user.dna_fragments or 0),
            "buffs": [],
        }
    return {
        "tickets": alch.ticket_balance(user),
        "caps": dict(alch.TICKET_CAP),
        "score_caps": {k: alch.TICKET_SCORE_CAP[k] for k in alch.TICKET_SIZES},
        "labels": {k: alch.TICKET_LABEL[k] for k in alch.TICKET_SIZES},
        "blurbs": {k: alch.TICKET_BLURB[k] for k in alch.TICKET_SIZES},
        "dna_costs": {k: alch.dna_cost_for(k) for k in alch.TICKET_SIZES},
        "dna": int(user.dna_fragments or 0),
        "buffs": alchemy_buffs.snapshot(user),
        "img": feature_img("blackmarket"),
        "unopened": _unopened(user),
        "pity": int(user.alchemy_pity or 0), "pity_goal": alch.PITY_GOAL, "pity_min": round(100 * alch.PITY_MIN_FILL),
        # what a full bar can bring, for the seal cards
        "prizes": {k: alch.prize_rows(alch.loot_preview(k, alch.TICKET_SCORE_CAP[k], 1.0, diamonds=alch.diamonds_left(user))) for k in alch.TICKET_SIZES},
        "picks_waiting": _picks_waiting(user), "overflow": alch.OVERFLOW_GOLD,
    }


def hub_badges(user) -> dict:
    """The number on the tile: seals the player can burn right now (their DNA is enough)."""
    return {"market": alch.seals_ready(user)}


def home_line(user, hall: int) -> dict | None:
    """The lobby's chip, only when something is being missed: a mythic waiting to be picked, or a
    full seal pouch (every new seal of that kind turns into gold)."""
    from bot.handlers.private import SECTION_HALL_REQ

    picks = _picks_waiting(user)
    if picks:
        return {"picks": picks}
    if not alch.ALCHEMY_ENABLED or hall < SECTION_HALL_REQ["blackmarket"]:
        return None
    full = alch.full_seal(user)
    return {"full": alch.TICKET_LABEL[full]} if full else None


def _picks_waiting(user) -> int:
    from game import creature_pick

    return creature_pick.pending_count(user)


def _unopened(user) -> int:
    from game import reward_chests

    return reward_chests.unopened(user, "blackmarket").count()


@endpoint("POST")
def open_boxes(request, user, data):
    """Leftover black-market auction chests."""
    from game import reward_chests, worldboss

    from game.arena_chests import mat_totals

    results = reward_chests.open_all(user, "blackmarket")
    return {
        "count": len(results), "unopened": _unopened(user),
        "coins": sum(r["coins"] for r in results), "dna": sum(r["dna"] for r in results),
        "diamonds": sum(r["diamonds"] for r in results), **mat_totals(results),
        "lines": [clean(worldboss._chest_line(r)) for r in results],
        "creatures": [creature_dict(r["creature"]) for r in results if r.get("creature") is not None],
    }


@endpoint()
def candidates(request, user):
    hall_gate(user, "blackmarket")
    alch.assert_alchemy_open()
    tab = (request.GET.get("tab") or "creature").strip()
    if tab == "equipment":
        rows = alch.candidates_equipment(user)
    else:
        rows = alch.candidates_creatures(user)
        tab = "creature"
    return {"tab": tab, "items": _tiles(user, rows)}


@endpoint()
def suggest(request, user):
    """«چیدن خودکار»: spare victims only (game.alchemy.suggest)."""
    hall_gate(user, "blackmarket")
    alch.assert_alchemy_open()
    return {"items": _tiles(user, alch.suggest(user, need_int(request.GET, "size", 2, 6)))}


@endpoint("POST")
def preview(request, user, data):
    hall_gate(user, "blackmarket")
    alch.assert_alchemy_open()
    size, norm = _picks(data)
    prev = alch.preview(user, size, norm)
    return {
        "size": prev["size"],
        "score": prev["score"],
        "score_cap": prev["score_cap"],
        "raw_total": prev["raw_total"],
        "band": prev["band"],
        "power": prev.get("power"),
        "fill": prev.get("fill"),
        "pity_on": size == alch.PITY_SIZE and not prev["sure"], "pity_counts": prev["pity_counts"], "pity_min": round(100 * alch.PITY_MIN_FILL),
        "dna_cost": prev["dna_cost"],
        "dna_have": prev["dna_have"],
        "prizes": alch.prize_rows(prev["loot"]), "sure": prev["sure"],
        "element": constants.ELEMENT_WORDS.get(prev["element"], "") if prev["element"] else "",
        "inputs": [_input_dict(i) for i in prev["inputs"]],
    }


@endpoint("POST")
def perform(request, user, data):
    hall_gate(user, "blackmarket")
    alch.assert_alchemy_open()
    size, norm = _picks(data)
    result = alch.perform(user, size, norm)
    reward = result["reward"]
    return {
        "score": result["score"],
        "band": result["band"],
        "dna_cost": result.get("dna_cost", 0),
        "reward_text": clean(reward.get("text", "")),
        "roll": reward["roll"],
        "creature": creature_dict(reward["creature"]) if reward.get("creature") else None,
        "item": item_dict(reward["equipment"]) if reward.get("equipment") else None,
        "mats": reward.get("mats"), "buff": (reward.get("buff") or {}).get("label"),
        "diamonds": reward.get("diamonds", 0),
        "pity": result["pity"], "pity_goal": alch.PITY_GOAL, "pity_paid": bool(reward.get("pity")), "pity_on": result["pity_counts"],
        "tickets": result["tickets"], "dna": int(user.dna_fragments or 0),
    }


routes = [
    ("", panel),
    ("candidates/", candidates),
    ("suggest/", suggest),
    ("preview/", preview),
    ("perform/", perform),
    ("open/", open_boxes),
]

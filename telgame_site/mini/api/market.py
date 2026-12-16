"""«کیمیاگری» — mini adapter over game/alchemy.py (hub slot formerly black market).

Leftover auction chest opens stay on open/ for players who still have unopened BM boxes.
"""

from __future__ import annotations

from game import alchemy as alch
from game import alchemy_buffs
from telgame_site.mini.api.shop import feature_img, hall_gate
from telgame_site.mini.core import clean, endpoint, need_int


def _input_dict(inp: alch.AlchemyInput) -> dict:
    return {
        "kind": inp.kind, "id": inp.obj_id, "label": clean(inp.label),
        "rarity": inp.rarity, "score": inp.raw_score, "detail": clean(inp.detail),
    }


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
        "note": "مُهرها از باکس ژنتیکی و امگا/جادویی. هزینهٔ اجرا دی‌ان‌ای است؛ باند فقط برچسب است.",
    }


def _unopened(user) -> int:
    from game import reward_chests

    return reward_chests.unopened(user, "blackmarket").count()


@endpoint("POST")
def open_boxes(request, user, data):
    """Leftover black-market auction chests."""
    from game import reward_chests, worldboss
    from telgame_site.mini.core import creature_dict

    results = reward_chests.open_all(user, "blackmarket")
    return {
        "count": len(results), "unopened": _unopened(user),
        "coins": sum(r["coins"] for r in results), "dna": sum(r["dna"] for r in results),
        "diamonds": sum(r["diamonds"] for r in results),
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
    return {"tab": tab, "items": [_input_dict(i) for i in rows]}


@endpoint("POST")
def preview(request, user, data):
    hall_gate(user, "blackmarket")
    alch.assert_alchemy_open()
    size = need_int(data, "size", 2, 6)
    if size not in alch.TICKET_SIZES:
        from game.creature import GameError
        raise GameError("نوع مُهر نامعتبره.")
    picks = data.get("picks") or []
    if not isinstance(picks, list):
        from game.creature import GameError
        raise GameError("انتخاب نامعتبر.")
    norm = [{"kind": p.get("kind"), "id": int(p.get("id") or 0)} for p in picks]
    prev = alch.preview(user, size, norm)
    loot = prev.get("loot") or {}
    return {
        "size": prev["size"],
        "score": prev["score"],
        "score_cap": prev["score_cap"],
        "raw_total": prev["raw_total"],
        "band": prev["band"],
        "power": prev.get("power"),
        "fill": prev.get("fill"),
        "quality_bonus": prev.get("quality_bonus"),
        "dna_cost": prev["dna_cost"],
        "dna_have": prev["dna_have"],
        "loot": loot,
        "inputs": [_input_dict(i) for i in prev["inputs"]],
    }


@endpoint("POST")
def perform(request, user, data):
    hall_gate(user, "blackmarket")
    alch.assert_alchemy_open()
    size = need_int(data, "size", 2, 6)
    if size not in alch.TICKET_SIZES:
        from game.creature import GameError
        raise GameError("نوع مُهر نامعتبره.")
    picks = data.get("picks") or []
    norm = [{"kind": p.get("kind"), "id": int(p.get("id") or 0)} for p in picks]
    result = alch.perform(user, size, norm)
    reward = result["reward"]
    return {
        "score": result["score"],
        "band": result["band"],
        "dna_cost": result.get("dna_cost", 0),
        "reward_text": clean(reward.get("text", "")),
        "tickets": result["tickets"],
    }


routes = [
    ("", panel),
    ("candidates/", candidates),
    ("preview/", preview),
    ("perform/", perform),
    ("open/", open_boxes),
]

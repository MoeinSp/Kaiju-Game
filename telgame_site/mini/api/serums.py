"""Mini App: «آزمایشگاه سرم» and «انبار» (game/serums.py, game/arena_chests.py) — the bot's
menu:serums / menu:backpack screens, same game functions."""

from __future__ import annotations

from game import serums as SR
from telgame_site.mini.core import clean, endpoint, need_int, need_str


def _decorate(st: dict) -> dict:
    for k in st["kinds"]:
        k["img"] = f"img/serum_{k['key']}.jpg"
        k["effect"], k["next_effect"], k["where"] = clean(k["effect"]), clean(k["next_effect"]), clean(k["where"])
        k["all"] = [clean(x) for x in k["all"]]
        k["moment"] = clean(k["moment"])
    return st


def _state(user) -> dict:
    return _decorate(SR.state(user))


def moment(user, kind: str) -> dict | None:
    """The «سر بزنگاه» toggle of an action screen (arena / hunt / boss) — K.serumToggle draws it."""
    m = SR.moment(user, kind)
    if m:
        m["effect"], m["img"] = clean(m["effect"]), f"img/serum_{kind}.jpg"
    return m


@endpoint("POST")
def toggle(request, user, data):
    """Choose a serum for this attack / hunt / hit, or put it back on the shelf.
    Optional `vs_cup`: arena cards pass the opponent's cup so «خشم» cannot arm against 4000+."""
    kind = need_str(data, "kind", choices=list(SR.MOMENT))
    vs_cup = data.get("vs_cup")
    try:
        vs_cup = int(vs_cup) if vs_cup is not None and vs_cup != "" else None
    except (TypeError, ValueError):
        vs_cup = None
    SR.toggle(user, kind, vs_cup=vs_cup)
    m = moment(user, kind)
    if m and SR.arena_target_blocks_rage(vs_cup) and kind == "rage":
        m = {**m, "locked": True, "lock_reason": SR.TARGET_NO_SERUM_TEXT}
    return {"serum": m}


@endpoint("POST")
def unarm(request, user, data):
    SR.unarm(user, need_str(data, "kind", choices=list(SR.MOMENT)))
    return {"state": _state(user)}


@endpoint()
def home(request, user):
    return _state(user)


@endpoint("POST")
def brew(request, user, data):
    count = need_int(data, "count", 1, 8) if data.get("count") not in (None, "") else 1
    r = SR.brew(user, need_str(data, "kind", choices=SR.ORDER), count)
    return {"queued": r["queued"], "cost": r["cost"], "state": _decorate(r["state"])}


@endpoint("POST")
def cancel(request, user, data):
    r = SR.cancel_last(user)
    return {"refund": r["refund"], "state": _decorate(r["state"])}


@endpoint("POST")
def remove(request, user, data):
    """Cancel any queued serum (دی‌ان‌ای back); `kind` guards against a queue that moved on."""
    r = SR.remove_queued(user, need_int(data, "index", 0, 50), need_str(data, "kind", choices=SR.ORDER))
    return {"refund": r["refund"], "state": _decorate(r["state"])}


@endpoint("POST")
def discard(request, user, data):
    """Throw one shelf serum away (no refund) to free a place."""
    r = SR.discard(user, need_str(data, "kind", choices=SR.ORDER), need_int(data, "count", 1, 50) if data.get("count") else 1)
    return {"label": clean(r["label"]), "count": r["count"], "state": _decorate(r["state"])}


@endpoint("POST")
def remove_kind(request, user, data):
    """Cancel `count` queued serums of a kind (دی‌ان‌ای back)."""
    r = SR.remove_kind(user, need_str(data, "kind", choices=SR.ORDER), need_int(data, "count", 1, 50))
    return {"count": r["count"], "refund": r["refund"], "state": _decorate(r["state"])}


@endpoint("POST")
def clear(request, user, data):
    """«حذف همه»: the whole queue (دی‌ان‌ای back) and the shelf (no refund)."""
    r = SR.clear_all(user)
    return {"queued": r["queued"], "shelf": r["shelf"], "refund": r["refund"], "state": _decorate(r["state"])}


@endpoint("POST")
def finish(request, user, data):
    """Land the queue now for diamonds; `price` is what the player was shown (never charged more)."""
    r = SR.finish_with_diamonds(user, max_cost=need_int(data, "price", 0, 100_000))
    return {"count": r["count"], "cost": r["cost"], "state": _decorate(r["state"])}


@endpoint("POST")
def use(request, user, data):
    member = data.get("member")
    r = SR.use(user, need_str(data, "kind", choices=SR.ORDER), int(member) if str(member or "").isdigit() else None)
    return {"label": clean(r["label"]), "note": clean(r["note"]), "state": _decorate(r["state"])}


@endpoint("POST")
def notify(request, user, data):
    SR.set_notify(user, bool(data.get("on")))
    return {"state": _state(user)}


@endpoint("POST")
def upgrade(request, user, data):
    r = SR.upgrade(user, need_str(data, "kind", choices=SR.ORDER))
    return {"to": r["to"], "hours": r["hours"], "state": _decorate(r["state"])}


# ── «انبار» ───────────────────────────────────────────────────────────────────
def _backpack(user) -> dict:
    from bio_lab.models import SerumLab
    from game import alchemy as alchemy_mod
    from game import creature_pick, reward_chests
    from game.buildings import list_speedup_cards

    boss = reward_chests.unopened(user, "worldboss").count()
    cup = reward_chests.unopened(user, "tournament").count()
    war = reward_chests.unopened(user, "alliance_war").count()
    offer = reward_chests.unopened(user, "offer").count()
    pass_chests = reward_chests.unopened(user, "pass").count()
    picks = creature_pick.pending_count(user)
    row = SerumLab.objects.filter(user_id=user.id).first()
    stock = {k: int(v) for k, v in ((row.stock if row else {}) or {}).items() if int(v) > 0}
    tickets = alchemy_mod.ticket_balance(user)
    return {
        "boss_chests": boss, "cup_chests": cup, "war_chests": war, "offer_chests": offer, "pass_chests": pass_chests,
        "mythic_picks": picks,
        "speedups": [{"minutes": c.minutes, "count": c.count} for c in list_speedup_cards(user)],
        "serums": [{"key": k, "label": SR.KINDS[k]["label"], "count": stock[k], "img": f"img/serum_{k}.jpg"} for k in SR.ORDER if k in stock],
        "alchemy": [
            {"size": size, "label": alchemy_mod.TICKET_LABEL[size], "count": tickets[size]}
            for size in alchemy_mod.TICKET_SIZES
            if tickets[size] > 0
        ],
    }


@endpoint()
def backpack(request, user):
    return _backpack(user)


@endpoint("POST")
def backpack_open(request, user, data):
    """«باز کردن جعبه‌ها» for boxes with no screen of their own — the boxes in a bought pack
    (bot: serums.open_chests, «rc:open:offer»)."""
    import html

    from game import reward_chests, worldboss
    from telgame_site.mini.core import creature_dict

    source = need_str(data, "source", ("offer", "pass"))
    from game import creature_pick

    from game.arena_chests import mat_totals

    results = reward_chests.open_all(user, source)
    return {
        "count": len(results),
        "unopened": reward_chests.unopened(user, source).count(),
        "mythic_picks": creature_pick.pending_count(user),
        "coins": sum(r["coins"] for r in results),
        "dna": sum(r["dna"] for r in results),
        "diamonds": sum(r["diamonds"] for r in results), **mat_totals(results),
        "lines": [html.unescape(clean(worldboss._chest_line(r))) for r in results],
        "creatures": [creature_dict(r["creature"]) for r in results if r.get("creature") is not None],
    }


routes = [
    ("", home),
    ("brew/", brew),
    ("cancel/", cancel),
    ("remove/", remove),
    ("discard/", discard),
    ("remove_kind/", remove_kind),
    ("clear/", clear),
    ("finish/", finish),
    ("use/", use),
    ("toggle/", toggle),
    ("unarm/", unarm),
    ("upgrade/", upgrade),
    ("notify/", notify),
    ("backpack/", backpack),
    ("backpack/open/", backpack_open),
]

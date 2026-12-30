"""The daily loop: «پاداش امروز» (game/today.py), the missions and their weekly box track
(game/daily.py), the story quest «قدم بعدی» (game/story.py) and the daily wheel
(game/wheel.py). Thin adapters over the functions the bot's handlers call
(bot/handlers/today.py, wheel.py and the missions/story parts of private.py)."""

import datetime

from django.utils import timezone

from django.db import transaction

from bio_lab.models import Creature, User
from game import constants
from telgame_site.mini.core import GameError, clean, creature_list, endpoint, equipment_img, need_int

_RESOURCE_KEY = {
    "coins": "coins", "dna_fragments": "dna", "diamonds": "diamonds", "metal_dust": "dust",
}
# game.today.collect_all names its result blocks; the app draws an icon per block
_SECTION_KIND = {
    "ساختمان‌ها": "building", "مأموریت‌های اعزامی": "dispatch", "جایزه‌ها": "gift",
    "گردونه": "wheel", "باکس‌ها و جعبه‌ها": "box",
}


# ── serialisers (also used by api/dispatch.py) ────────────────────────────────
def capsule_dict(tier: str, count) -> dict:
    return {"tier": tier, "count": int(count or 1), "label": constants.XP_CAPSULES[tier]["label"]}


def speedup_dict(minutes, count: int = 1) -> dict:
    label = constants.speedup_plain_label(int(minutes))
    return {"minutes": int(minutes), "label": label if count == 1 else f"{count}× {label}"}


def mission_dict(m: dict) -> dict:
    """A mission row of game.daily.mission_status / a mission game.daily.check_missions
    just completed (same keys; the second has no progress)."""
    out = {
        "key": m["key"], "label": clean(m["label"]), "target": m["target"],
        "progress": m.get("progress"), "done": bool(m.get("done", True)), "weekly": bool(m.get("weekly")),
        "points": m.get("points", 0), "coins": m.get("coins", 0), "dna": m.get("dna", 0),
        "diamonds": m.get("diamonds", 0),
    }
    if m.get("capsule"):
        out["capsule"] = capsule_dict(*m["capsule"])
    if m.get("speedup"):
        out["speedup"] = speedup_dict(m["speedup"])
    return out


def missions_list(done) -> list[dict]:
    return [mission_dict(m) for m in (done or [])]


def item_dict(item) -> dict:
    from game.equipment import equipment_power

    return {"id": item.id, "name": item.name, "slot": item.slot, "rarity": item.rarity, "level": item.level,
            "power": equipment_power(item), "img": equipment_img(item)}


def seal_notes(seals: list[dict]) -> list[str]:
    from game import alchemy

    return alchemy.seal_notes(seals)


def loot_dict(user, contents: dict) -> dict:
    """A chest / box result (game.arena_chests.grant_chest_contents and friends)."""
    creature, item = contents.get("creature"), contents.get("item")
    return {
        "name": clean(contents.get("name", "")), "tier": contents.get("tier"),
        "coins": int(contents.get("coins", 0) or 0), "dna": int(contents.get("dna", 0) or 0),
        "diamonds": int(contents.get("diamonds", 0) or 0), "rarity": contents.get("rarity"),
        "dust": int(contents.get("mat_dust", 0) or 0), "shards": int(contents.get("mat_shards", 0) or 0),
        "creatures": creature_list(user, [creature]) if creature is not None else [],
        "items": [item_dict(item)] if item is not None else [],
        "seal_notes": seal_notes(contents.get("seals") or []),
    }


def quest_dict(quest: dict | None) -> dict | None:
    if not quest:
        return None
    reward = quest["reward"]
    cb = quest["cta_callback"]
    return {
        "id": quest["id"], "chapter": quest["chapter"], "chapter_name": clean(quest["chapter_name"]),
        "title": clean(quest["title"]), "desc": clean(quest["desc"]),
        "cur": min(quest["cur"], quest["target"]), "target": quest["target"], "done": bool(quest["is_done"]),
        "step": quest["ch_step"], "total": quest["ch_total"],   # inside the chapter
        "reward": _story_reward(reward),
        "cta": cb[5:] if cb.startswith("menu:") else None, "cta_label": clean(quest["cta_label"]),
    }


def _story_reward(reward: dict) -> dict:
    out = {"coins": reward.get("coins", 0), "dna": reward.get("dna", 0), "diamonds": reward.get("diamonds", 0),
           "tickets": reward.get("biocrate_tickets", 0)}
    if reward.get("speedup"):
        out["speedup"] = speedup_dict(reward["speedup"])
    if reward.get("food"):
        tier, count = reward["food"]
        out["capsule"] = {"tier": tier, "count": count, "label": clean(constants.XP_CAPSULES.get(tier, {}).get("label", "غذا"))}
    return out


def _seconds_until_day_reset() -> int:
    """Daily counters reset at midnight of the game's timezone (game.daily.today_str)."""
    now = timezone.localtime()
    nxt = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(0, int((nxt - now).total_seconds()))


def _live(st: dict) -> dict:
    return {
        "boss": {"name": clean(st["boss"]["name"]), "hits_left": st["boss"]["hits_left"]} if st["boss"] else None,
        "tournament_open": bool(st["tournament_open"]),
        "festival": {"title": clean(st["festival"]["title"]), "element": st["festival"].get("element")}
        if st["festival"] else None,
        "rule": clean(st["rule"]),
    }


# ── home summary (cheap: opened on every visit of the home screen) ────────────
PASS_HALL = 2   # same as api/events.py _HALL_REQ["battlepass"]


def _players_this_hour() -> int:
    """Players active in the game this hour and the last one (game/metrics.py hourly marks),
    counted at most once a minute per web worker: every lobby shows it."""
    import time

    from django.core.cache import cache

    hit = cache.get("home:players_hour")
    if hit is not None:
        return hit
    from django.utils import timezone

    from bio_lab.models import ActivityHour

    now = timezone.localtime()
    before = now - timezone.timedelta(hours=1)
    n = (ActivityHour.objects.filter(day=now.date().isoformat(), hour=now.hour)
         | ActivityHour.objects.filter(day=before.date().isoformat(), hour=before.hour)).values("user_id").distinct().count()
    cache.set("home:players_hour", n, 60 + int(time.time()) % 7)   # the workers do not all expire together
    return n


def _pass_line(user, hall: int) -> dict | None:
    """The lobby's «پاس فصلی» strip: tier and the way to the next one (None while it is locked)."""
    if hall < PASS_HALL:
        return None
    from game import battlepass

    st = battlepass.status(user, prizes=False)
    # the strip's badge is a NUMBER: how many tier rewards wait to be claimed on the tracks the player owns
    t = st["can_take"]
    claim = max(0, t - st["free_claimed"]) + (max(0, t - st["premium_claimed"]) if st["premium"] else 0) + (max(0, t - st["royal_claimed"]) if st["royal"] else 0)
    claim += int(bool(st["skin"] and st["skin"]["ready"]))
    return {"tier": st["tier"], "max": st["max_tier"], "into": st["into"], "span": st["span"], "claim": claim}


@endpoint()
def home(request, user):
    from game import story, today
    from telgame_site.mini.api import market

    st = today.state(user, full=False)
    out = _live(st)
    out.update({
        "hall": st["hall"], "waiting": today.waiting_count(st), "collectable": today.collectable_count(st),
        "wheel": int(st["wheel"]) + int(st["wheel_gold"]), "dispatch_ready": st["dispatch_ready"], "boxes_ready": st["boxes_ready"],
        "free_boxes": len(st["free_boxes"]),   # the badge of the «باکس‌ها» tile (no request of its own)
        "quest": quest_dict(story.get_active_quest(user)),
        "pass": _pass_line(user, st["hall"]),
        "players": _players_this_hour(),
        "fight": _fight_info(user),
        "alchemy": market.home_line(user, st["hall"]),
    })
    return out


def _fight_info(user) -> dict:
    """The small number beside the home «نبرد» button: a hunt's energy cost and this week's deepest
    dungeon floor (one indexed row; the cups come with `res`)."""
    from bio_lab.models import EndlessScore
    from game.season import week_key

    floor = (EndlessScore.objects.filter(user=user, week=week_key())
             .values_list("best_floor", flat=True).first()) or 0
    return {"hunt_cost": constants.HUNT_ENERGY_COST, "dungeon_floor": floor}


# ── «پاداش امروز» ─────────────────────────────────────────────────────────────
def _today_payload(user) -> dict:
    """The «پاداش امروز» screen: game.today.state, row by row."""
    from game import events, story, today

    st = today.state(user)
    ready = [{"kind": "building", "label": clean(label), "amount": amount, "resource": _RESOURCE_KEY.get(resource, resource)}
             for label, amount, resource in st["pending"]]
    if st["dispatch_ready"]:
        ready.append({"kind": "dispatch", "count": st["dispatch_ready"]})
    if st["event_daily"]:
        reward = events.status(user)["today_reward"] or {}
        ready.append({"kind": "event", "reward": {
            "coins": reward.get("coins", 0), "dna": reward.get("dna", 0), "diamonds": reward.get("diamonds", 0),
            **({"speedup": speedup_dict(reward["speedup"])} if reward.get("speedup") else {}),
        }})
    if st["story_ready"]:
        quest = story.get_active_quest(user)
        ready.append({"kind": "story", "label": clean(quest["title"]) if quest else "",
                      "reward": _story_reward(quest["reward"]) if quest else {}})
    if st["wheel"]:
        ready.append({"kind": "wheel"})
    if st["wheel_gold"]:
        ready.append({"kind": "wheel", "gold": True})
    if st["free_boxes"]:
        ready.append({"kind": "free_box", "count": len(st["free_boxes"]), "tiers": st["free_boxes"]})
    if st["chests_ready"]:
        ready.append({"kind": "chest", "count": st["chests_ready"]})
    if st["boxes_ready"]:
        ready.append({"kind": "mission_box", "count": st["boxes_ready"]})

    next_box = st["next_box"]
    out = _live(st)
    out.update({
        "hall": st["hall"], "energy": st["energy"], "max_energy": st["max_energy"],
        "ready": ready, "collectable": today.collectable_count(st), "waiting": today.waiting_count(st),
        "missions_done": st["missions_done"], "missions_total": st["missions_total"], "points": st["points"],
        "next_box": {"index": next_box["index"], "need": next_box["need"], "tier": next_box["tier"],
                     "left": max(0, next_box["need"] - st["points"])} if next_box else None,
        "can_dispatch": bool(st["can_dispatch"]),
    })
    return out


@endpoint()
def today_state(request, user):
    return _today_payload(user)


def _collect_line(line: str) -> dict:
    """One line of a game.today.collect_all section. Indented lines belong to the line
    above them (what a dispatch mission paid, its «شگفتی», a level-up)."""
    sub = line.startswith(" ")
    text = clean(line.replace("┃", "·"))
    return {"text": text, "sub": sub,
            "tone": ("bonus" if text.startswith("شگفتی") else "level" if "به سطح" in text else "") if sub else ""}


@endpoint("POST")
def today_collect(request, user, data):
    """«دریافت همه»: game.today.collect_all — buildings, returned dispatch missions, the
    event's daily reward, a finished story quest, the wheel, free boxes, ready arena chests
    and reached mission boxes. Everything it returns is sent back."""
    from game import today

    res = today.collect_all(user)
    totals = res["totals"]
    creatures = [r["creature"] for r in res["rolls"] if r.get("kind") == "creature" and r.get("creature") is not None]
    items = [r["item"] for r in res["rolls"] if r.get("kind") == "equipment" and r.get("item") is not None]
    sections = []
    for title, lines in res["sections"]:
        rows = [_collect_line(line) for line in lines]
        sections.append({"title": clean(title), "kind": _SECTION_KIND.get(title, "gift"),
                         "lines": [r for r in rows if r["text"]]})
    return {
        "empty": not res["sections"],
        "totals": {"coins": int(totals.get("coins", 0)), "dna": int(totals.get("dna_fragments", 0)),
                   "diamonds": int(totals.get("diamonds", 0)),
                   "dust": int(totals.get("metal_dust", 0)), "shards": int(totals.get("star_shards", 0))},
        "sections": sections,
        "creatures": creature_list(user, creatures) if creatures else [],
        "items": [item_dict(i) for i in items],
        "missions": missions_list(res["missions"]),
        # the screen as it is NOW (balances, energy and the story step changed under `user`)
        "today": _today_payload(User.objects.get(pk=user.pk)),
    }


# ── missions ──────────────────────────────────────────────────────────────────
@endpoint()
def missions(request, user):
    from game.arena_chests import ARENA_CHEST_TIERS
    from game.daily import mission_status

    st = mission_status(user)
    boxes = [{
        "index": b["index"], "need": b["need"], "tier": b["tier"],
        "name": clean(ARENA_CHEST_TIERS.get(b["tier"], {}).get("name", "")),
        "reached": bool(b["reached"]), "opened": bool(b["opened"]),
    } for b in st["boxes"]]
    return {
        "daily": [mission_dict(m) for m in st["daily"]],
        "weekly": [{**mission_dict(m), "weekly": True} for m in st["weekly"]],
        "points": st["points"], "max_points": st["max_points"], "boxes": boxes,
        "reset_in": st["reset_in"], "day_reset_in": _seconds_until_day_reset(),
        "today_points": st["today_points"], "today_max": st["today_max"],
    }


@endpoint("POST")
@transaction.atomic
def mission_box(request, user, data):
    from game.daily import claim_box

    index = need_int(data, "index", minimum=1)
    contents = claim_box(user, index)
    out = loot_dict(user, contents)
    from telgame_site.mini.mastery import grant
    out["index"] = index
    out["skill_stones"] = grant(user,2)
    return out


# ── story quest ───────────────────────────────────────────────────────────────
@endpoint()
def story_state(request, user):
    from game import story

    story.ensure_ready(user)   # whatever this step needs and the player lacks
    return {"quest": quest_dict(story.get_active_quest(user))}


@endpoint()
def story_path(request, user):
    """«مسیر یادگیری» of the guide (owner 2026-12-11): every story step by chapter — done,
    the current one (with its live progress) or still ahead — so a newcomer sees the whole road."""
    from game import story

    step = getattr(user, "story_step", 0)
    current = story.get_active_quest(user)
    en = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")   # the owner's rule: English digits on screen
    chapters: list[dict] = []
    for i, q in enumerate(story.STORY_QUESTS):
        if not chapters or chapters[-1]["n"] != q["chapter"]:
            name = clean(q["chapter_name"])
            chapters.append({"n": q["chapter"], "name": name.split(":", 1)[-1].strip().translate(en), "steps": []})
        cb = q["cta_callback"]
        row = {"title": clean(q["title"]).translate(en), "desc": clean(q["desc"]).translate(en),
               "state": "done" if i < step else "now" if i == step else "next",
               "cta": cb[5:] if cb.startswith("menu:") else None, "reward": _story_reward(q["reward"])}
        if i == step and current:
            row.update({"cur": min(current["cur"], current["target"]), "target": current["target"], "ready": bool(current["is_done"])})
        chapters[-1]["steps"].append(row)
    return {"chapters": chapters, "step": min(step, len(story.STORY_QUESTS)), "total": len(story.STORY_QUESTS)}


@endpoint("POST")
def story_claim(request, user, data):
    from game import story

    res = story.claim_active_quest(user)
    if not res.get("success"):
        raise GameError(res.get("msg") or "هنوز شرایط این مأموریت کامل نشده.")
    claimed = res["claimed_quest"]
    helpers = claimed.get("helpers") or []   # the first hunt frees two kaijus
    return {"title": clean(claimed["title"]), "reward": _story_reward(claimed["reward"]),
            "items": [item_dict(i) for i in claimed.get("gear") or []],   # given for the next step
            "creatures": creature_list(user, helpers) if helpers else [],
            "chapter_done": _chapter_done(claimed), "next": quest_dict(res.get("next_quest"))}


def _chapter_done(claimed: dict) -> dict | None:
    from game import story

    n = story.ended_chapter([claimed])
    return {"n": n, "name": story.CHAPTERS[n][0], "text": story.CHAPTERS[n][2]} if n else None


# ── wheel ─────────────────────────────────────────────────────────────────────
def _wheel_view(user) -> dict:
    from game import wheel

    keys = ("kind", "label", "off", "big", "amount", "count")   # no odds: nobody is shown them (owner 2026-12-24)
    out = wheel.view(user)
    for w in (out[name] for name in wheel.WHEELS):
        w["slices"] = [{k: s[k] for k in keys if k in s} for s in w["slices"]]
    return {**out, "reset_in": _seconds_until_day_reset()}


@endpoint()
def wheel_state(request, user):
    return _wheel_view(user)


@endpoint("POST")
def wheel_spin(request, user, data):
    from bio_lab.models import Equipment
    from game import wheel

    prize = wheel.spin(user, "gold" if data.get("wheel") == "gold" else "daily")
    kind = prize["kind"]
    out = {"kind": kind, "index": prize["index"], "wheel": prize["wheel"], "big": prize["big_spin"], "label": clean(prize["label"]),
           "coins": 0, "dna": 0, "diamonds": 0, "dust": 0, "skin_shards": 0,
           "creatures": [], "items": [], "missions": missions_list(prize["missions"])}
    if kind in ("coins", "dna", "diamonds", "dust", "skin_shards"):
        out[kind] = int(prize["amount"])
    elif kind == "food":
        out["capsule"] = capsule_dict(prize["tier"], prize["amount"])
    elif kind == "speedup":
        out["speedup"] = speedup_dict(prize["amount"], prize["count"])
    elif kind == "creature":
        creature = Creature.objects.filter(id=prize.get("creature_id"), owner=user).first()
        out["creatures"] = creature_list(user, [creature]) if creature else []
    elif kind == "equipment":
        item = Equipment.objects.filter(id=prize.get("equipment_id"), owner=user).first()
        out["items"] = [item_dict(item)] if item else []
    elif kind == "jackpot":
        out.update({"coins": int(prize["coins"]), "dna": int(prize["dna"]), "diamonds": int(prize["diamonds"]),
                    "speedup": speedup_dict(prize["speedup"])})
    out["state"] = _wheel_view(user)
    return out


routes = [
    ("home/", home),
    ("today/", today_state),
    ("today/collect/", today_collect),
    ("missions/", missions),
    ("missions/box/", mission_box),
    ("story/", story_state),
    ("story/path/", story_path),
    ("story/claim/", story_claim),
    ("wheel/", wheel_state),
    ("wheel/spin/", wheel_spin),
]

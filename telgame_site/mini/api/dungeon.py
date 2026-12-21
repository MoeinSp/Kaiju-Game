"""«سیاه‌چال» (game/dungeon.py) for the Mini App: home, the run, the black-rune shop and the
relic album — the same calls, in the same order, as bot/handlers/dungeon.py.

The run lives in the database (DungeonRun.state), so nothing is carried between requests: every
answer is the full current state. Each action locks the player and the run (game.dungeon), so a
double tap can't act twice; an action that doesn't fit the run's phase any more is a GameError.
Labels are plain text — no emoji in the app.
"""

from __future__ import annotations

import html
import re

from django.db import transaction

from bio_lab.models import Creature, User
from game import constants, dungeon as D, relics
from telgame_site.mini.core import clean, creature_img, endpoint, need_int, need_str, species_img

BOSS_STONES = 3   # «سنگ مهارت» for beating a dungeon boss


_EMOJI = re.compile("[\U0001F000-\U0001FFFF☀-➿⬀-⯿️‍⃣]+")


def _txt(value) -> str:
    """Plain text for the app: unescaped, and without the emoji the bot's lines carry."""
    return _EMOJI.sub("", html.unescape(clean(value))).strip()


def _rune(key: str) -> dict:
    label, desc = D.rune_label(key, plain=True)
    return {"key": key, "label": label, "desc": desc}


def _enemy_img(enemy: dict) -> str | None:
    species = next((n for n, el in constants.SPECIES.items() if el == enemy["element"]), None)
    rarity = "mythic" if enemy["kind"] == "boss" else "legendary" if enemy["kind"] == "elite" else "epic"
    return species_img(species, enemy["element"], rarity, 5 if enemy["kind"] == "boss" else 3) if species else None


def _relic(r: dict) -> dict:
    return {"key": r["key"], "label": r["label"], "desc": _txt(r["desc"]),
            "extended": r.get("extended", False)}


def _state(user: User) -> dict:
    v = D.view(user)
    out = {
        "unlocked": v["unlocked"], "stage": v["stage"], "unlock_stage": v["unlock_stage"],
        "keys": v["keys"], "black_runes": v["black_runes"], "runs": v["runs"], "clears": v["clears"],
        "relics": len(relics.active(user)) if v["unlocked"] else 0,
        "daily_keys": v["daily_keys"], "key_cap": v["key_cap"], "rooms": D.ROOMS, "run": None,
        "shadow_cores": v["shadow_cores"], "difficulties": v["difficulties"],
        "endless_open": v.get("endless_open", False),
        "week_el": v.get("week_el"), "week_favoured": v.get("week_favoured", []),
        "week_boost": round(D.WEEK_BOOST * 100),
    }
    run = v["run"]
    if run is None:
        return out
    st = run["state"]
    rows = {c.id: c for c in Creature.objects.filter(id__in=[m["id"] for m in run["members"]])}
    imgs = {cid: creature_img(c) for cid, c in rows.items()}
    enemy = st.get("enemy")
    # self-heal: a fight phase with no enemy (corrupt / mid-migrate run) used to blank the
    # boss card on endless floors — rebuild it the same way _next_room does
    if st.get("phase") == "fight" and not enemy:
        kind = "boss" if ((st.get("endless") and st["room"] % D.ENDLESS_BOSS_EVERY == 0)
                          or (not st.get("endless") and st["room"] > D.ROOMS)) else "fight"
        enemy = D._enemy(st, kind)
        st["enemy"] = enemy
        run_row = v["run"]
        # persist so the next tap still has the same foe (power/name stay stable for this fight)
        from bio_lab.models import DungeonRun
        DungeonRun.objects.filter(id=run_row["id"]).update(state=st)
        # refresh vs numbers against the rebuilt enemy
        for m in run["members"]:
            if m["hp"] > 0:
                mine, theirs = D.duel(st, m, enemy)
                m.update(vs=mine, enemy_vs=theirs, wins=mine >= theirs)
    out["run"] = {
        "phase": st["phase"], "room": st["room"],
        "endless": bool(st.get("endless")),
        "boss": (st["room"] % D.ENDLESS_BOSS_EVERY == 0) if st.get("endless") else st["room"] > D.ROOMS,
        "difficulty": st.get("difficulty", "normal"),
        "difficulty_label": D._diff(st.get("difficulty"))["label"],
        "members": [{
            "id": m["id"], "name": _txt(m["name"]), "element": m["element"], "rarity": m["rarity"], "star": m["star"],
            "hp": m["hp"], "power": m["now_power"], "img": imgs.get(m["id"]),
            "shadow": rows[m["id"]].shadow_level if m["id"] in rows else 0,
            "vs": m.get("vs"), "enemy_vs": m.get("enemy_vs"), "wins": m.get("wins"),
        } for m in run["members"]],
        "doors": [{"type": d} for d in st["doors"]] if st["phase"] == "doors" else [],
        "enemy": dict(enemy, name=_txt(enemy["name"]), img=_enemy_img(enemy)) if enemy else None,
        "runes": [_rune(r) for r in dict.fromkeys(st["runes"])],
        "rune_offer": [_rune(r) for r in st["rune_offer"]] if st["phase"] == "rune" else [],
        "merchant": [dict(_rune(o["rune"]), price=int(o["price"])) for o in st["merchant"]] if st["phase"] == "merchant" else [],
        "first_strike": bool(st.get("first_strike")),
        "ward": bool(st.get("ward")),
        # the one-shots that are ready, shown with the kept runes
        "ready": [_rune(k) for k in ("first_strike", "ward") if st.get(k)],
        "combat_only": st["phase"] == "doors" and all(d in D.COMBAT_DOORS for d in st["doors"]),
        "loot": st["loot"],
        "log": [_txt(x) for x in (st.get("log") or [])[-3:]],
        "heal_serums": v.get("heal_serums", 0),
    }
    return out


def _finish(fin: dict | None) -> dict | None:
    if not fin:
        return None
    return {"status": fin["status"], "loot": fin["loot"], "room": fin["room"], "share": fin["share"],
            "relic": _relic(fin["relic"]) if fin.get("relic") else None,
            "difficulty": fin.get("difficulty", "normal"),
            "unlocked": _txt(fin["unlocked"]) if fin.get("unlocked") else None,
            "badge": _txt(fin["badge"][1]) if fin.get("badge") else None,
            "endless": bool(fin.get("endless")), "floor": fin.get("floor"), "week_best": fin.get("week_best"),
            "rank": fin.get("rank"), "new_record": bool(fin.get("new_record"))}


@endpoint()
def home(request, user):
    return _state(user)


@endpoint("POST")
def start(request, user, data):
    D.start(user, need_str(data, "difficulty", choices=tuple(D.DIFFICULTIES) + (D.ENDLESS,)) if data.get("difficulty") else "normal")
    return _state(User.objects.get(id=user.id))


def _team(user: User) -> dict:
    """The «تیم حمله» sheet: every creature (team first, then rarest/strongest) and who is in."""
    from game import attack_team
    from telgame_site.mini.core import creature_list

    members = attack_team.member_ids(user)
    rows = creature_list(user)
    for r in rows:
        r["in_team"] = r["id"] in members
    rows.sort(key=lambda r: (not r["in_team"], -r.get("power", 0)))
    return {"members": members, "max": attack_team.MAX_SLOTS, "creatures": rows}


@endpoint()
def team(request, user):
    return _team(user)


@endpoint("POST")
def team_toggle(request, user, data):
    from game import attack_team

    attack_team.toggle(user, need_int(data, "creature_id", 1))
    return _team(user)


@endpoint("POST")
def door(request, user, data):
    ev = D.choose_door(user, need_int(data, "i"))
    out = _state(User.objects.get(id=user.id))
    out["event"] = {"door": ev["door"], "got": ev.get("got"), "mystery": ev.get("mystery")}
    return out


@endpoint("POST")
@transaction.atomic
def fight(request, user, data):
    res = D.fight(user, need_int(data, "creature_id", 1))
    out = _state(User.objects.get(id=user.id))
    out["fight"] = {"won": res["won"], "mine": res["mine"], "theirs": res["theirs"], "member": _txt(res["member"]),
                    "hp_lost": res.get("hp_lost", 0), "got": res.get("got"), "warded": bool(res.get("warded"))}
    from telgame_site.mini.mastery import grant
    out["finish"] = _finish(res.get("finish"))
    # only a boss drops skill stones: one per won fight meant ~40 from a single endless key
    boss = res["won"] and res["enemy"]["kind"] == "boss"
    out["skill_stones"] = grant(user, BOSS_STONES) if boss else 0
    return out


@endpoint("POST")
def rune(request, user, data):
    res = D.pick_rune(user, need_int(data, "i"))
    out = _state(User.objects.get(id=user.id))
    out["picked"] = _rune(res["rune"])
    return out


@endpoint("POST")
def merchant(request, user, data):
    i = data.get("i")
    D.merchant_buy(user, None if i is None else need_int(data, "i"))
    return _state(User.objects.get(id=user.id))


@endpoint("POST")
def quit_run(request, user, data):
    res = D.quit_run(user)
    out = _state(User.objects.get(id=user.id))
    out["finish"] = _finish(res["finish"])
    return out


def _shop_state(user: User) -> dict:
    prof = D.profile(user)
    return {"black_runes": prof.black_runes, "keys": prof.keys, "shadow_cores": prof.shadow_cores,
            "items": D.shop_items(prof)}


@endpoint()
def shop(request, user):
    return _shop_state(user)


@endpoint("POST")
def shop_buy(request, user, data):
    got = D.shop_buy(user, need_str(data, "key", max_len=24))
    res = {"label": got["label"]}
    if got.get("relic"):
        res["relic"] = _relic(got["relic"])
    if got.get("item") is not None:
        res["item"] = {"name": _txt(got["item"].name), "rarity": got["item"].rarity}
    if got.get("chest"):
        from telgame_site.mini.core import creature_dict

        c = got["chest"]
        res["chest"] = {"coins": c.get("coins", 0), "dna": c.get("dna", 0), "diamonds": c.get("diamonds", 0),
                        "creatures": [creature_dict(c["creature"])] if c.get("creature") is not None else [],
                        "item": _txt(c["item"].name) if c.get("item") is not None else None}
    out = _shop_state(User.objects.get(id=user.id))
    out["bought"] = res
    return out


@endpoint()
def relic_album(request, user):
    return {"days": relics.RELIC_DAYS, "max_days": relics.RELIC_MAX_DAYS,
            "relics": [dict(r, desc=_txt(r["desc"])) for r in relics.album(user)]}


# ══════════════════════════ «فرم سیاه» ══════════════════════════
def _shadow_state(user: User) -> dict:
    from game import constants, shadow
    from game.equipment import equipped_items_map

    rows = shadow.candidates(user)
    prof = D.profile(user) if D.unlocked(user) else None
    gear = equipped_items_map([r["creature"] for r in rows])
    out = []
    for r in rows:
        c = r["creature"]
        out.append({
            "id": c.id, "name": _txt(c.name), "element": c.element, "rarity": c.rarity, "star": c.star_level,
            "level": c.level, "power": r["power"], "img": creature_img(c), "shadow": r["level"],
            "ok": r["ok"], "why": _txt(r["why"]), "next": r["next"], "max": r["next"] is None,
            "gear": len(gear.get(c.id, [])),
        })
    return {"creatures": out, "cores": prof.shadow_cores if prof else 0,
            "coins": User.objects.values_list("coins", flat=True).get(id=user.id),
            "max_level": constants.SHADOW_MAX_LEVEL, "per_level": constants.SHADOW_POWER_PER_LEVEL,
            "cap": constants.MAX_KAIJU_POWER}


@endpoint()
def shadow_view(request, user):
    return _shadow_state(user)


@endpoint("POST")
def shadow_ascend(request, user, data):
    from game import shadow

    res = shadow.ascend(user, need_int(data, "creature_id", 1))
    out = _shadow_state(User.objects.get(id=user.id))
    out["done"] = {"name": _txt(res["creature"].name), "level": res["level"], "lord": res["lord"]}
    return out


@endpoint()
def endless_board(request, user):
    """«جدول هفتگی بی‌انتها» (bot: dungeon_board)."""
    from bio_lab.repository import lab_display

    b = D.board(user)
    last = None
    if b["last"]:
        ids = [r["user_id"] for r in b["last"]["results"][:3]]
        names = {u.id: _txt(lab_display(u)) for u in User.objects.filter(id__in=ids)}
        last = {"week": b["last"]["week"],
                "top": [{"rank": r["rank"], "name": names.get(r["user_id"], "—"), "floor": r["floor"]} for r in b["last"]["results"][:3]]}
    return {
        "week": b["week"], "left": b["left"],
        "rows": [{"rank": r["rank"], "name": _txt(lab_display(r["user"])), "floor": r["floor"], "me": r["user"].id == user.id}
                 for r in b["rows"]],
        "mine": b["mine"], "last": last,
        "rewards": [{"rank": rank, "runes": runes, "cores": cores} for rank, runes, cores in b["rewards"]],
    }


routes = [
    ("", home),
    ("start/", start),
    ("team/", team),
    ("team/toggle/", team_toggle),
    ("door/", door),
    ("fight/", fight),
    ("rune/", rune),
    ("merchant/", merchant),
    ("quit/", quit_run),
    ("shop/", shop),
    ("shop/buy/", shop_buy),
    ("relics/", relic_album),
    ("shadow/", shadow_view),
    ("endless/", endless_board),
    ("shadow/ascend/", shadow_ascend),
]

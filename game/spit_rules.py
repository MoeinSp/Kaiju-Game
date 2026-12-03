"""«تف‌بازی»: the rules of its games. No database and no Telegram in here.

Every game is for two players who choose IN SECRET AND AT THE SAME TIME, and the kaiju's power
plays no part. The group message and the Mini App are two fronts of one match (game/spitgame.py),
so every rule lives here only. A match's whole state is one JSON-safe dict:

    {"p": [side0, side1], "pick": [pick0, pick1], "log": [round, …], …}

«قایم‌باشک» (hide) — each side hides in its OWN 4×4 field and has 2 hearts. Every round a player
moves one step or stays (hides anywhere dry at the start and after being hit) and spits at one
cell of the rival's field. A miss says how many steps away the rival is, and the cell stays wet
for 2 rounds: nobody can step on it. Once a game a player can make the rival's answer WRONG by
one. 8 rounds; equal hearts → the smaller total of TRUE distances.

«تف دوربرد» (far) — 7 targets worth 1 to 7 come up in random order, and each side has the spits
1 to 7, each usable once. The stronger spit takes the target. Equal spits collide and the points
wait in the pot. Once a game a player can call the headwind: the WEAKER spit wins that round
(two headwinds cancel out; on equal spits it does nothing and is NOT spent). Most points wins,
then most targets.

«تف شانسی» (luck) — no thinking, only surprises. Every round 6 closed boxes hide 6 different
gadgets out of 10, and each player opens one. Some wet the rival, some the one who opened them,
some protect or dry. The same box bursts over both. 5 points of wet = out. 10 rounds, then the
drier one wins.

A game is a class with the same four calls: new / pick / resolve / view. `view` is the only
thing a front end may show: it never contains the rival's secrets while the game runs.
"""

from __future__ import annotations

import random
from collections import Counter

from game.creature import GameError

MISSES = 2            # a side that lets the clock run out this many times loses


def _side(value) -> int:
    assert value in (0, 1)
    return value


def _cell(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < Hide.CELLS:
        raise GameError("این خونه توی زمین نیست.")
    return value


class Hide:
    key = "hide"
    SIZE, CELLS, HEARTS, ROUNDS, WET, SKIP_DIST = 4, 16, 2, 8, 2, 6

    # ── geometry (cells are 0–15, row by row) ──
    @classmethod
    def dist(cls, a: int, b: int) -> int:
        return abs(a // cls.SIZE - b // cls.SIZE) + abs(a % cls.SIZE - b % cls.SIZE)

    @classmethod
    def new(cls) -> dict:
        def side():
            return {"hp": cls.HEARTS, "pos": None, "fresh": True, "wet": {}, "lie": True, "total": 0, "miss": 0}

        return {"p": [side(), side()], "pick": [None, None], "log": []}

    @classmethod
    def spots(cls, state: dict, i: int) -> list[int]:
        """Where side `i` may hide this round (JSON turns the wet cells' keys into strings)."""
        me = state["p"][_side(i)]
        dry = [c for c in range(cls.CELLS) if str(c) not in me["wet"]]
        if me["fresh"] or me["pos"] is None:
            return dry
        return [c for c in range(cls.CELLS) if c == me["pos"] or (cls.dist(c, me["pos"]) == 1 and c in dry)]

    @classmethod
    def pick(cls, state: dict, i: int, data: dict) -> None:
        """Store side `i`'s choice: {"to": cell, "shot": cell, "lie": bool}. A None clears that
        part; `ready` needs both cells (a player who may stay put starts on their own cell)."""
        me = state["p"][_side(i)]
        now = dict(state["pick"][i] or {"to": None, "shot": None, "lie": False, "ok": False})
        if "to" in data:
            to = data["to"]
            if to is not None and _cell(to) not in cls.spots(state, i):
                raise GameError("نمی‌تونی بری اونجا: فقط یه قدم، اون هم توی خونه‌ی خشک." if not me["fresh"] else "اونجا خیسه! یه خونه‌ی خشک انتخاب کن.")
            now["to"] = to
        if "shot" in data:
            now["shot"] = None if data["shot"] is None else _cell(data["shot"])
        if "lie" in data:
            if data["lie"] and not me["lie"]:
                raise GameError("دروغت رو قبلاً خرج کردی.")
            now["lie"] = bool(data["lie"])
        if data.get("ok"):
            if now["to"] is None and not me["fresh"]:
                now["to"] = me["pos"]
            if now["to"] is None:
                raise GameError("اول بگو کجا قایم می‌شی.")
            if now["shot"] is None:
                raise GameError("اول بگو کجا تف می‌کنی.")
            now["ok"] = True
        state["pick"][i] = now

    @classmethod
    def _answer(cls, shot: int, real: int, lie: bool) -> int:
        if not lie:
            return real
        far = max(cls.dist(shot, c) for c in range(cls.CELLS))
        return random.choice([d for d in (real - 1, real + 1) if 1 <= d <= far])

    @classmethod
    def resolve(cls, state: dict) -> dict | None:
        """Play the round with the stored picks (a half-made pick counts: a chosen hiding place
        is used, and so is a chosen target). Returns {"winner": 0 | 1 | None, "why": …} when
        the game is over, else None."""
        sides, picks = state["p"], [dict(p) if p else {} for p in state["pick"]]
        skipped = [picks[i].get("shot") is None for i in (0, 1)]
        for i in (0, 1):
            me, to = sides[i], picks[i].get("to")
            spots = cls.spots(state, i)
            if to is None or to not in spots:
                to = random.choice(spots) if me["fresh"] or me["pos"] is None else me["pos"]
            me["pos"] = to
            if skipped[i]:
                me["miss"] += 1
        shots, hiding, after = [], [s["pos"] for s in sides], []
        for i in (0, 1):
            foe = sides[1 - i]
            foe["fresh"] = False
            foe["wet"] = {c: k - 1 for c, k in foe["wet"].items() if k > 1}
            if skipped[i]:
                sides[i]["total"] += cls.SKIP_DIST
                shots.append({"shot": None})
                continue
            shot = picks[i]["shot"]
            real = cls.dist(shot, foe["pos"])
            sides[i]["total"] += real
            foe["wet"][str(shot)] = cls.WET
            if real == 0:
                foe["hp"] -= 1
                after.append(1 - i)
                shots.append({"shot": shot, "hit": True})
                continue
            lie = bool(picks[1 - i].get("lie")) and foe["lie"]
            if lie:
                foe["lie"] = False
            shots.append({"shot": shot, "ans": cls._answer(shot, real, lie), "real": real, "lie": lie})
        for i in after:
            sides[i]["fresh"], sides[i]["pos"] = True, None
        state["log"].append({"r": len(state["log"]) + 1, "s": shots, "at": hiding})
        state["pick"] = [None, None]
        return cls._end(state)

    @classmethod
    def _end(cls, state: dict) -> dict | None:
        a, b = state["p"]
        out = timeout_result(state)
        if out is not None:
            return out
        if a["hp"] > 0 and b["hp"] > 0 and len(state["log"]) < cls.ROUNDS:
            return None
        if a["hp"] != b["hp"]:
            return {"winner": 0 if a["hp"] > b["hp"] else 1, "why": "ko" if min(a["hp"], b["hp"]) <= 0 else "hearts"}
        if a["total"] != b["total"]:
            return {"winner": 0 if a["total"] < b["total"] else 1, "why": "closer"}
        return {"winner": None, "why": "draw"}

    @classmethod
    def view(cls, state: dict, me: int | None, over: bool = False) -> dict:
        """What side `me` may see (None = somebody watching). Everything is open once it's over."""
        log = []
        for r in state["log"]:
            row = {"r": r["r"], "s": [dict(s) if over else {k: v for k, v in s.items() if k not in ("real", "lie")}
                                      for s in r["s"]]}
            if over:
                row["at"] = r["at"]
            elif me is not None:
                row["mine"] = r["at"][me]
            log.append(row)
        out = {
            "size": cls.SIZE, "rounds": cls.ROUNDS, "hearts": cls.HEARTS, "log": log,
            "sides": [{"hp": s["hp"], "wet": sorted(int(c) for c in s["wet"]), "fresh": s["fresh"], "miss": s["miss"]}
                      for s in state["p"]],
        }
        if over:
            for i in (0, 1):
                out["sides"][i]["total"] = state["p"][i]["total"]
        elif me is not None:
            mine = state["p"][me]
            out["mine"] = {"pos": mine["pos"], "lie": mine["lie"], "spots": cls.spots(state, me),
                           "pick": state["pick"][me] or {"to": None, "shot": None, "lie": False, "ok": False}}
        return out

    # ── the practice opponent: it only uses what `view(…, i)` shows side `i` ──
    _AI_LIE = 0.2

    @classmethod
    def _steps(cls, cell: int, wet: set[int]) -> list[int]:
        return [c for c in range(cls.CELLS) if c == cell or (cls.dist(c, cell) == 1 and c not in wet)]

    @classmethod
    def belief(cls, view: dict, target: int) -> dict[int, float]:
        """How likely side `target` is to be in each cell THIS round, from the public log."""
        wet: dict[int, int] = {}
        start = {c: 1 / cls.CELLS for c in range(cls.CELLS)}
        odds, fresh = dict(start), True
        for row in view["log"]:
            if fresh:
                dry = [c for c in start if c not in wet]
                odds = {c: 1 / len(dry) for c in dry}
            else:
                odds = cls._spread(odds, set(wet))
            fresh = False
            wet = {c: k - 1 for c, k in wet.items() if k > 1}
            shot = row["s"][1 - target]
            if shot["shot"] is None:
                continue
            wet[shot["shot"]] = cls.WET
            if shot.get("hit"):
                fresh = True
                continue
            seen = {}
            for c, w in odds.items():
                gap = abs(cls.dist(c, shot["shot"]) - shot["ans"])
                if c != shot["shot"] and gap <= 1:
                    seen[c] = w * (1 - cls._AI_LIE if gap == 0 else cls._AI_LIE / 2)
            total = sum(seen.values())
            odds = {c: w / total for c, w in seen.items()} if total else dict(start)
        if fresh:
            dry = [c for c in start if c not in wet]
            return {c: 1 / len(dry) for c in dry}
        return cls._spread(odds, set(wet))

    @classmethod
    def _spread(cls, odds: dict[int, float], wet: set[int]) -> dict[int, float]:
        out: Counter = Counter()
        for c, w in odds.items():
            steps = cls._steps(c, wet)
            for q in steps:
                out[q] += w / len(steps)
        return dict(out)

    @classmethod
    def bot_pick(cls, view: dict, i: int, skill: float = 0.5) -> dict:
        """`skill` = how often it really thinks; otherwise it just spits at a dry cell."""
        target = 1 - i
        if random.random() < skill:
            odds = cls.belief(view, target)
            best = max(odds.values())
            shot = random.choice([c for c, w in odds.items() if w >= best * 0.8])
        else:
            shot = random.choice([c for c in range(cls.CELLS) if c not in view["sides"][target]["wet"]])
        spots = view["mine"]["spots"]
        if random.random() < skill:
            known = cls.belief(view, i)
            top = max(known.values()) or 1
            to = random.choices(spots, [max(0.02, 1.05 - known.get(c, 0) / top) ** 2 for c in spots])[0]
        else:
            to = random.choice(spots)
        return {"to": to, "shot": shot, "lie": view["mine"]["lie"] and random.random() < cls._AI_LIE, "ok": True}


class Far:
    key = "far"
    TOP = 7               # targets worth 1–7, spits of strength 1–7
    ROUNDS = TOP

    @classmethod
    def new(cls) -> dict:
        def side():
            return {"left": list(range(1, cls.TOP + 1)), "pts": 0, "won": 0, "wind": True, "miss": 0}

        order = list(range(1, cls.TOP + 1))
        random.shuffle(order)
        return {"p": [side(), side()], "pick": [None, None], "log": [], "order": order, "pot": 0}

    @classmethod
    def pick(cls, state: dict, i: int, data: dict) -> None:
        """Store side `i`'s choice: {"n": strength, "wind": bool}."""
        me = state["p"][_side(i)]
        now = dict(state["pick"][i] or {"n": None, "wind": False, "ok": False})
        if "n" in data:
            n = data["n"]
            if n is not None and (isinstance(n, bool) or n not in me["left"]):
                raise GameError("این تف رو قبلاً خرج کردی." if n in range(1, cls.TOP + 1) else "همچین تفی نداری.")
            now["n"] = n
        if "wind" in data:
            if data["wind"] and not me["wind"]:
                raise GameError("باد مخالفت رو قبلاً خرج کردی.")
            now["wind"] = bool(data["wind"])
        if data.get("ok"):
            if now["n"] is None:
                raise GameError("اول یه تف انتخاب کن.")
            now["ok"] = True
        state["pick"][i] = now

    @classmethod
    def resolve(cls, state: dict) -> dict | None:
        sides = state["p"]
        value = state["order"][len(state["log"])]
        spits, winds, auto = [], [], []
        for i in (0, 1):
            me, pick = sides[i], state["pick"][i] or {}
            n = pick.get("n")
            auto.append(n is None)
            if n is None:               # the clock ran out: the weakest spit goes, without wind
                n = min(me["left"])
                me["miss"] += 1
            me["left"].remove(n)
            spits.append(n)
            winds.append(bool(pick.get("wind")) and me["wind"] and not auto[i])
            if winds[i]:
                me["wind"] = False
        pot = state["pot"] + value
        turned = winds[0] != winds[1]
        calm = [False, False]
        if spits[0] == spits[1]:
            # equal spits have no weaker one: a headwind called now does nothing, so it isn't spent
            winner = None
            state["pot"] = pot
            for i in (0, 1):
                if winds[i]:
                    sides[i]["wind"], calm[i] = True, True
            winds = [False, False]
        else:
            winner = 0 if (spits[0] > spits[1]) != turned else 1
            sides[winner]["pts"] += pot
            sides[winner]["won"] += 1
            state["pot"] = 0
        state["log"].append({"r": len(state["log"]) + 1, "v": value, "pot": pot, "n": spits, "wind": winds,
                             "calm": calm, "auto": auto, "w": winner})
        state["pick"] = [None, None]
        return cls._end(state)

    @classmethod
    def _end(cls, state: dict) -> dict | None:
        a, b = state["p"]
        out = timeout_result(state)
        if out is not None:
            return out
        left = state["order"][len(state["log"]):]
        if left and abs(a["pts"] - b["pts"]) <= sum(left) + state["pot"]:
            return None
        if a["pts"] != b["pts"]:
            return {"winner": 0 if a["pts"] > b["pts"] else 1, "why": "points"}
        if a["won"] != b["won"]:
            return {"winner": 0 if a["won"] > b["won"] else 1, "why": "targets"}
        return {"winner": None, "why": "draw"}

    @classmethod
    def view(cls, state: dict, me: int | None, over: bool = False) -> dict:
        done = len(state["log"])
        out = {
            "rounds": cls.ROUNDS, "top": cls.TOP, "log": [dict(r) for r in state["log"]], "pot": state["pot"],
            "target": None if over or done >= len(state["order"]) else state["order"][done],
            # which targets are still to come, but not in which order
            "coming": sorted(state["order"][done + 1:]),
            # the headwind is public too: using it shows in the round's result
            "sides": [{k: s[k] for k in ("left", "pts", "won", "wind", "miss")} for s in state["p"]],
        }
        if me is not None and not over:
            out["mine"] = {"left": state["p"][me]["left"], "wind": state["p"][me]["wind"],
                           "pick": state["pick"][me] or {"n": None, "wind": False, "ok": False}}
        return out

    @classmethod
    def bot_pick(cls, view: dict, i: int, skill: float = 0.5) -> dict:
        mine, foe = view["sides"][i], view["sides"][1 - i]
        left = mine["left"]
        if random.random() >= skill:
            return {"n": random.choice(left), "wind": mine["wind"] and random.random() < 0.1, "ok": True}
        # how the pot compares with everything still to win decides how strong a spit it's worth
        worth = view["target"] + view["pot"]
        rest = sorted(view["coming"] + [worth])
        rank = rest.index(worth) / max(1, len(rest) - 1)
        idx = round(rank * (len(left) - 1) + random.choice((-1, 0, 0, 1)))
        n = left[max(0, min(len(left) - 1, idx))]
        wind = False
        if mine["wind"] and worth >= 5 and min(left) <= min(foe["left"]) + 1 and random.random() < 0.3:
            n, wind = min(left), True      # a big pot with the smallest spit and the headwind
        elif not foe["wind"] and worth >= 5 and max(left) > max(foe["left"]):
            n = max(left)                  # nothing can beat it any more
        return {"n": n, "wind": wind, "ok": True}


class Luck:
    key = "luck"
    BOXES = 6             # closed boxes on the table every round, each with a different gadget
    FULL = 5              # this wet = out
    ROUNDS = 10
    DRY = 2
    ATTACKS = ("pistol", "hose", "pepper")       # …which an umbrella stops and a mirror sends back
    GADGETS = ATTACKS + ("boomerang", "soda", "cloud", "umbrella", "mirror", "dryer", "duck")

    @classmethod
    def new(cls) -> dict:
        return {"p": [{"wet": 0, "miss": 0}, {"wet": 0, "miss": 0}], "pick": [None, None], "log": []}

    @classmethod
    def pick(cls, state: dict, i: int, data: dict) -> None:
        """Store side `i`'s choice: {"box": 1–6}. (What's inside is drawn when the round is
        played, so there is no secret to leak.)"""
        now = dict(state["pick"][_side(i)] or {"box": None, "ok": False})
        if "box" in data:
            box = data["box"]
            if box is not None and (not isinstance(box, int) or isinstance(box, bool) or not 1 <= box <= cls.BOXES):
                raise GameError("همچین جعبه‌ای نداریم.")
            now["box"] = box
        if data.get("ok"):
            if now["box"] is None:
                raise GameError("اول یه جعبه انتخاب کن.")
            now["ok"] = True
        state["pick"][i] = now

    @classmethod
    def _effect(cls, gadgets: list[str], wet: list[int], i: int) -> dict:
        """What side `i`'s gadget does: `want` = the sides it's meant to wet, `to` = the sides it
        really wets (by `n` each), `out` = hit / block (an umbrella) / back (a mirror) / dry / none."""
        g, foe = gadgets[i], 1 - i
        out = {"g": g, "n": 0, "want": [], "to": [], "out": "none"}
        if g in cls.ATTACKS:
            out.update(n={"pistol": 1, "hose": 2}.get(g) or random.randint(1, 3), want=[foe], to=[foe], out="hit")
            if gadgets[foe] == "umbrella":
                out.update(to=[], out="block")
            elif gadgets[foe] == "mirror":
                out.update(to=[i], out="back")
        elif g in ("boomerang", "soda", "cloud"):
            low = min(wet)        # the cloud looks for whoever was drier before this round
            want = [i] if g == "boomerang" else [0, 1] if g == "soda" else [s for s in (0, 1) if wet[s] == low]
            to = [s for s in want if gadgets[s] != "umbrella"]
            out.update(n=1, want=want, to=to, out="hit" if to == want else "block")
        elif g == "dryer":
            out.update(n=min(cls.DRY, wet[i]), out="dry")
        return out

    @classmethod
    def resolve(cls, state: dict) -> dict | None:
        sides = state["p"]
        boxes, auto = [], []
        for i in (0, 1):
            box = (state["pick"][i] or {}).get("box")
            auto.append(box is None)
            if box is None:             # the clock ran out: a box opens by itself
                box = random.randint(1, cls.BOXES)
                sides[i]["miss"] += 1
            boxes.append(box)
        inside = random.sample(cls.GADGETS, cls.BOXES)
        row = {"r": len(state["log"]) + 1, "box": boxes, "auto": auto, "inside": inside, "fx": [],
               "same": boxes[0] == boxes[1], "saved": False}
        wet = [s["wet"] for s in sides]
        if row["same"]:                 # both pull at one box until it bursts over them
            after = [w + 1 for w in wet]
        else:
            gadgets = [inside[b - 1] for b in boxes]
            row["fx"] = [cls._effect(gadgets, wet, i) for i in (0, 1)]
            # a hairdryer works before anything lands
            after = [wet[i] - (row["fx"][i]["n"] if row["fx"][i]["out"] == "dry" else 0)
                     + sum(f["n"] for f in row["fx"] if i in f["to"]) for i in (0, 1)]
        last = row["r"] >= cls.ROUNDS
        if after[0] == after[1] >= cls.FULL and not last:
            after, row["saved"] = [cls.FULL - 1] * 2, True       # soaked together: one more chance
        for i in (0, 1):
            sides[i]["wet"] = after[i]
        row["wet"] = [min(w, cls.FULL) for w in after]
        state["log"].append(row)
        state["pick"] = [None, None]
        out = timeout_result(state)
        if out is not None:
            return out
        if max(after) < cls.FULL and not last:
            return None
        if after[0] == after[1]:
            return {"winner": None, "why": "draw"}
        return {"winner": 0 if after[0] < after[1] else 1, "why": "soaked" if max(after) >= cls.FULL else "drier"}

    @classmethod
    def view(cls, state: dict, me: int | None, over: bool = False) -> dict:
        out = {
            "rounds": cls.ROUNDS, "boxes": cls.BOXES, "full": cls.FULL, "log": [dict(r) for r in state["log"]],
            "sides": [{"wet": min(s["wet"], cls.FULL), "miss": s["miss"]} for s in state["p"]],
        }
        if over:        # both can end full: what decided it is how far past full each one went
            for i in (0, 1):
                out["sides"][i]["total"] = state["p"][i]["wet"]
        elif me is not None:
            out["mine"] = {"pick": state["pick"][me] or {"box": None, "ok": False}}
        return out

    @classmethod
    def bot_pick(cls, view: dict, i: int, skill: float = 0.5) -> dict:
        return {"box": random.randint(1, cls.BOXES), "ok": True}


GAMES = {g.key: g for g in (Hide, Far, Luck)}


def timeout_result(state: dict) -> dict | None:
    """A side that slept through MISSES rounds loses; both at once = the game is cancelled."""
    out = [s["miss"] >= MISSES for s in state["p"]]
    if all(out):
        return {"winner": None, "why": "asleep"}
    if any(out):
        return {"winner": 0 if out[1] else 1, "why": "timeout"}
    return None


def both_ready(state: dict) -> bool:
    return all(p and p.get("ok") for p in state["pick"])

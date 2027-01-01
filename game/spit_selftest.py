"""«تف‌بازی»: the rules (game/spit_rules.py), the words (game/spit_texts.py) and the matches
(game/spitgame.py).

Run: python -m game.spit_selftest   (on a throwaway DB: everything runs in one transaction
that is rolled back)
"""

from __future__ import annotations

import datetime
import json
import os
import random
from unittest import mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from bio_lab.models import Creature, DailyActionLog, SpitMatch, User  # noqa: E402
from game import spit_texts as texts, spitgame as sg  # noqa: E402
from game.creature import GameError  # noqa: E402
from game.rewards import Calc  # noqa: E402
from game import constants, spit_rules  # noqa: E402
from game.spit_rules import GAMES, Far, Hide, Luck  # noqa: E402

BASE = 9600000000
_next = [BASE]
NAMES = ("بهرام", "سیمرغ")


def _user(kaiju: str | None = "بهرام", **kw) -> User:
    _next[0] += 1
    user = User.objects.create(id=_next[0], lab_name=f"تف{_next[0]}", energy=5, **kw)
    User.objects.filter(id=user.id).update(created_at=timezone.now() - datetime.timedelta(days=60))
    if kaiju:
        Creature.objects.create(owner=user, name=kaiju, element="fire", rarity="mythic", is_active=True,
                                base_hp=10, base_atk=10, base_def=10, base_spd=10)
    return User.objects.get(id=user.id)


def _refused(fn, *args) -> str:
    try:
        fn(*args)
    except GameError as exc:
        return str(exc)
    raise AssertionError("not refused")


def _db(state: dict) -> dict:
    return json.loads(json.dumps(state))


# ── rules ─────────────────────────────────────────────────────────────────────
def check_hide() -> None:
    assert [Hide.dist(0, 15), Hide.dist(5, 6), Hide.dist(3, 12), Hide.dist(9, 9)] == [6, 1, 6, 0]
    st = Hide.new()
    assert len(Hide.spots(st, 0)) == 16
    _refused(Hide.pick, st, 0, {"ok": True})
    for bad in (-1, 16, "3", True, 2.5):
        _refused(Hide.pick, st, 0, {"to": bad})
        _refused(Hide.pick, st, 0, {"shot": bad})
    Hide.pick(st, 0, {"to": 5, "shot": 0, "ok": True})
    Hide.pick(st, 1, {"to": 10, "shot": 4, "lie": True, "ok": True})
    assert Hide.resolve(st) is None
    st = _db(st)
    a, b = st["log"][0]["s"]
    assert (a["real"], a["lie"], abs(a["ans"] - 4)) == (4, True, 1) and not st["p"][1]["lie"]
    assert (b["real"], b["lie"], b["ans"]) == (1, False, 1) and st["p"][0]["lie"]
    assert (st["p"][0]["total"], st["p"][1]["total"]) == (4, 1)
    # side 0 is on 5 and cell 4 is wet: it may stay or step to 1, 6 or 9 (never diagonally)
    assert Hide.spots(st, 0) == [1, 5, 6, 9]
    for cell in (4, 0, 10, 7):
        _refused(Hide.pick, st, 0, {"to": cell})
    _refused(Hide.pick, st, 1, {"lie": True})            # already used
    # «ready» without a step means staying; being hit doesn't use up a lie
    Hide.pick(st, 0, {"shot": 10, "ok": True})
    Hide.pick(st, 1, {"shot": 5, "ok": True})
    st["pick"][0]["lie"] = True
    assert Hide.resolve(st) is None
    st = _db(st)
    assert all(s.get("hit") for s in st["log"][1]["s"]) and [s["hp"] for s in st["p"]] == [1, 1] and st["p"][0]["lie"]
    assert all(s["fresh"] and s["pos"] is None for s in st["p"])
    assert 4 not in Hide.spots(st, 0) and 5 not in Hide.spots(st, 0) and 1 in Hide.spots(st, 0)   # wet for 2 rounds
    Hide.pick(st, 0, {"to": 1, "shot": 15, "ok": True})
    _refused(Hide.pick, st, 1, {"to": 0})                # spat on in round 1: still wet in round 3
    Hide.pick(st, 1, {"to": 12, "shot": 14, "ok": True})
    Hide.resolve(st)
    assert "4" not in st["p"][0]["wet"] and "5" in st["p"][0]["wet"]                              # …and then dry again
    # a lie is never 0, never farther than the field allows, and always off by exactly one
    for shot in range(16):
        for real in range(1, 7):
            if any(Hide.dist(shot, c) == real for c in range(16)):
                seen = {Hide._answer(shot, real, True) for _ in range(30)}
                far = max(Hide.dist(shot, c) for c in range(16))
                assert seen and all(1 <= s <= far and abs(s - real) == 1 for s in seen), (shot, real, seen)
    # nobody loses the last heart → after 8 rounds the smaller total of true distances wins
    st = Hide.new()
    end = None
    for r in range(8):
        assert end is None
        Hide.pick(st, 0, {"to": 0, "shot": 14, "ok": True} if not r else {"shot": 14 if r % 2 == 0 else 11, "ok": True})
        Hide.pick(st, 1, {"to": 15, "shot": 2, "ok": True} if not r else {"shot": 2 if r % 2 == 0 else 8, "ok": True})
        end = Hide.resolve(st)
    assert end == {"winner": 0, "why": "closer"}, end
    print("ok قایم‌باشک: steps, wet cells, hits, lies, the tie-break")


def check_far() -> None:
    def play(order, *rounds):
        st = Far.new()
        st["order"] = order
        end = None
        for n0, n1, w0, w1 in rounds:
            assert end is None
            Far.pick(st, 0, {"n": n0, "wind": w0, "ok": True})
            Far.pick(st, 1, {"n": n1, "wind": w1, "ok": True})
            end = Far.resolve(st)
            st = _db(st)
        return st, end

    order = [4, 2, 7, 1, 3, 5, 6]
    st, end = play(order, (5, 3, False, False), (1, 1, False, False), (2, 6, True, False))
    assert end is None and [r["w"] for r in st["log"]] == [0, None, 0] and [r["pot"] for r in st["log"]] == [4, 2, 9]
    assert (st["p"][0]["pts"], st["p"][0]["won"], st["p"][0]["wind"], st["p"][0]["left"]) == (13, 2, False, [3, 4, 6, 7])
    _refused(Far.pick, st, 0, {"n": 5})
    _refused(Far.pick, st, 0, {"wind": True})
    for bad in (0, 8, "3", True):
        _refused(Far.pick, st, 1, {"n": bad})
    _refused(Far.pick, st, 1, {"ok": True})
    st, _ = play(order, (2, 6, True, True))           # two headwinds cancel out
    assert st["log"][0]["w"] == 1 and not st["p"][0]["wind"] and not st["p"][1]["wind"]
    st, _ = play(order, (3, 3, True, False))          # a headwind can't break a tie
    assert st["log"][0]["w"] is None and st["pot"] == 4
    # …and it isn't spent on a tie: still there for a later round
    assert st["p"][0]["wind"] and st["log"][0]["calm"] == [True, False] and st["log"][0]["wind"] == [False, False]
    st, _ = play(order, (3, 3, True, False), (2, 6, True, False))
    assert st["log"][1]["w"] == 0 and not st["p"][0]["wind"]
    # a half-made choice (no «ok») still counts when the clock runs out, headwind included
    st = Far.new(); st["order"] = list(order)
    Far.pick(st, 0, {"n": 2, "wind": True}); Far.pick(st, 1, {"n": 6, "ok": True})
    Far.resolve(st)
    assert st["log"][0]["w"] == 0 and st["log"][0]["auto"] == [False, False] and not st["p"][0]["wind"]
    st, end = play(order, *[(n, n, False, False) for n in range(1, 8)])
    assert end == {"winner": None, "why": "draw"} and st["log"][-1]["pot"] == 28
    # over as soon as nobody can catch up: 18 points and 2 targets left of 3 and 1
    st, end = play([7, 6, 5, 4, 3, 2, 1], (7, 1, False, False), (6, 2, False, False), (5, 3, False, False))
    assert end == {"winner": 0, "why": "points"} and st["p"][0]["pts"] == 18
    # what's coming is public, its order isn't
    st = Far.new()
    assert Far.view(st, 0)["coming"] == sorted(st["order"][1:]) and "order" not in Far.view(st, 0)
    print("ok تف دوربرد: strengths, the pot, the headwind, the early end")


def check_luck() -> None:
    def play(wet, g0, g1, sneezes=3, log=0):
        """One round in which side 0 opens gadget `g0` and side 1 `g1`."""
        st = Luck.new()
        st["log"] = [{}] * log
        for i in (0, 1):
            st["p"][i]["wet"] = wet[i]
        rest = [g for g in Luck.GADGETS if g not in (g0, g1)][:Luck.BOXES - 2]
        Luck.pick(st, 0, {"box": 1, "ok": True})
        Luck.pick(st, 1, {"box": 2 if g1 else 1, "ok": True})
        inside = [g0, g1, *rest] if g1 else [g0, *rest, "duck"]
        with mock.patch.object(spit_rules.random, "sample", return_value=inside), \
                mock.patch.object(spit_rules.random, "randint", return_value=sneezes):
            end = Luck.resolve(st)
        row = _db(st)["log"][-1]
        lines, = texts.match_lines("luck", 7, [row], NAMES, Luck.ROUNDS)
        assert lines and all("{" not in line for line in lines)
        return [s["wet"] for s in st["p"]], end, row, lines

    for (wet, g0, g1), want in {
        ((0, 0), "pistol", "duck"): [0, 1], ((0, 0), "hose", "duck"): [0, 2], ((0, 0), "pepper", "duck"): [0, 3],
        ((0, 0), "hose", "umbrella"): [0, 0], ((0, 0), "hose", "mirror"): [2, 0], ((0, 0), "pepper", "mirror"): [3, 0],
        ((1, 1), "boomerang", "mirror"): [2, 1], ((1, 1), "boomerang", "umbrella"): [2, 1],
        ((0, 0), "soda", "duck"): [1, 1], ((0, 0), "soda", "umbrella"): [1, 0], ((0, 0), "soda", "mirror"): [1, 1],
        ((2, 1), "cloud", "duck"): [2, 2], ((1, 2), "cloud", "duck"): [2, 2], ((1, 1), "cloud", "duck"): [2, 2],
        ((2, 1), "cloud", "umbrella"): [2, 1], ((1, 1), "cloud", "umbrella"): [2, 1],
        ((3, 0), "dryer", "duck"): [1, 0], ((1, 0), "dryer", "duck"): [0, 0], ((0, 0), "dryer", "hose"): [2, 0],
        ((4, 0), "dryer", "hose"): [4, 0],          # it dries first, so this isn't the end
        ((1, 2), "duck", None): [2, 3],             # the same box
    }.items():
        got, end, row, lines = play(wet, g0, g1)
        assert got == want and end is None and row["wet"] == want and not row["saved"], (wet, g0, g1, got, end)
    # a shield that was used shares the attacker's sentence; one that wasn't has its own
    assert len(play((0, 0), "hose", "umbrella")[3]) == len(play((0, 0), "hose", "mirror")[3]) == 1
    assert len(play((0, 0), "boomerang", "mirror")[3]) == 2
    # the end: 5 = out, the wetter one loses, the same amount together = one more chance
    assert play((0, 3), "hose", "duck")[1] == {"winner": 0, "why": "soaked"}
    got, end, row, _l = play((4, 3), "pistol", "hose")
    assert end == {"winner": 1, "why": "soaked"} and row["wet"] == [5, 4]
    got, end, row, _l = play((4, 4), "hose", "pepper")
    assert end == {"winner": 1, "why": "soaked"} and got == [7, 6] and row["wet"] == [5, 5]
    got, end, row, lines = play((4, 4), "soda", "duck")
    assert end is None and got == row["wet"] == [4, 4] and row["saved"] and lines[-1] in texts.SAVED
    assert play((4, 4), "soda", "duck", log=Luck.ROUNDS - 1)[1] == {"winner": None, "why": "draw"}
    assert play((1, 2), "mirror", "duck", log=Luck.ROUNDS - 1)[1] == {"winner": 0, "why": "drier"}
    assert play((2, 2), "mirror", "duck", log=Luck.ROUNDS - 1)[1] == {"winner": None, "why": "draw"}
    st = Luck.new()
    for bad in (0, 7, "3", True, 2.0):
        _refused(Luck.pick, st, 0, {"box": bad, "ok": True})
    _refused(Luck.pick, st, 0, {"ok": True})
    # every box holds something else, and every pair of gadgets has its words
    for g0 in Luck.GADGETS:
        for g1 in Luck.GADGETS:
            if g0 != g1:
                for wet in ((0, 0), (2, 0), (0, 2)):
                    play(wet, g0, g1, sneezes=1)
    seen, wins = set(), [0, 0]
    for _ in range(400):
        st, end = Luck.new(), None
        while end is None:
            for i in (0, 1):
                Luck.pick(st, i, Luck.bot_pick(Luck.view(st, i), i))
            end = Luck.resolve(st)
            row = st["log"][-1]
            assert len(set(row["inside"])) == Luck.BOXES and all(0 <= w <= Luck.FULL for w in row["wet"])
            seen.update(f["g"] for f in row["fx"])
        assert len(st["log"]) <= Luck.ROUNDS
        sides = Luck.view(st, 0, True)["sides"]
        assert end["why"] != "soaked" or sides[end["winner"]]["total"] < sides[1 - end["winner"]]["total"] >= Luck.FULL
        assert "total" not in Luck.view(st, 0)["sides"][0]
        if end["winner"] is not None:
            wins[end["winner"]] += 1
    assert seen == set(Luck.GADGETS) == set(texts.GADGETS) and min(wins) > 130, wins
    print("ok تف شانسی: every gadget, shields, the last chance, the end")


def check_clock_rules() -> None:
    for rules in GAMES.values():
        st = rules.new()
        rules.pick(st, 0, {"to": 3, "shot": 3, "n": 4, "box": 1, "ok": True})
        assert rules.resolve(st) is None and st["p"][1]["miss"] == 1
        rules.pick(st, 0, {"shot": 3, "n": 5, "box": 2, "ok": True})
        assert rules.resolve(st) == {"winner": 0, "why": "timeout"}
        st = rules.new()
        assert rules.resolve(st) is None
        assert rules.resolve(st) == {"winner": None, "why": "asleep"}
    # a choice that was made but not confirmed still counts
    st = Hide.new()
    Hide.pick(st, 0, {"to": 7, "shot": 2})
    Hide.resolve(st)
    assert st["p"][0]["miss"] == 0 and st["p"][0]["pos"] == 7 and st["log"][0]["s"][0]["shot"] == 2
    assert st["log"][0]["s"][1] == {"shot": None} and st["p"][1]["total"] == Hide.SKIP_DIST
    print("ok the clock: one miss is forgiven, the second loses, both = cancelled")


def check_secrets() -> None:
    """Random games: the rival's view never depends on this side's secrets, and every state
    survives the database's JSON."""
    for rules in GAMES.values():
        for game in range(60):
            st, end, told_before = rules.new(), None, []
            while end is None:
                for i in (0, 1):
                    before = json.dumps(rules.view(st, 1 - i))
                    rules.pick(st, i, rules.bot_pick(rules.view(st, i), i, random.choice((0, 1))))
                    assert json.dumps(rules.view(st, 1 - i)) == before, "a pick shows to the rival"
                end = rules.resolve(st)
                st = _db(st)
                for viewer in (0, 1, None):
                    shown = json.dumps(rules.view(st, viewer))
                    assert "real" not in shown and '"at"' not in shown and "order" not in shown, shown
                    if viewer is None:
                        assert "mine" not in shown
                if rules is Hide and end is None:
                    for viewer in (0, 1):           # moving the hidden rival changes nothing I can see
                        seen, twin = rules.view(st, viewer), _db(st)
                        twin["p"][1 - viewer].update(pos=11, lie=not twin["p"][1 - viewer]["lie"])
                        twin["log"][-1]["at"][1 - viewer] = 11
                        assert rules.view(twin, viewer) == seen
                log = rules.view(st, None)["log"]
                told = texts.match_lines(rules.key, game, log, NAMES, rules.ROUNDS)
                assert len(told) == len(log)
                for lines in told:
                    assert lines and all(line and "{" not in line for line in lines)
                    assert len(set(lines)) == len(lines)        # never the same sentence twice in a round
                # what was already told stays the same, whoever asks and however long the match gets
                assert told[:-1] == told_before and told == texts.match_lines(rules.key, game, log, NAMES, rules.ROUNDS)
                told_before = told
            points = tuple(s["pts"] for s in st["p"]) if rules is Far else None
            line = texts.end_line(game, end["why"], NAMES, end["winner"], points)
            assert line and "{" not in line and "None" not in line
            if rules is Far:
                assert sum(s["pts"] for s in st["p"]) <= 28
    print("ok no secret reaches the rival or a spectator; every round has its words")


# ── matches ───────────────────────────────────────────────────────────────────
def _late(m: SpitMatch) -> None:
    SpitMatch.objects.filter(id=m.id).update(deadline=timezone.now() - datetime.timedelta(seconds=1))


def _arrive(m: SpitMatch) -> SpitMatch:
    """Both players open the Mini App (group/link matches wait until then)."""
    m = SpitMatch.objects.get(id=m.id)
    if sg.waiting(m):
        m = sg.look(m.id, m.a_id)
        m = sg.look(m.id, m.b_id)
    return m


def _play_out(m: SpitMatch, winner: int) -> SpitMatch:
    """«تف دوربرد» to the end: `winner` always spits one stronger, and dumps the 1."""
    m = _arrive(m)
    while m.status == SpitMatch.LIVE:
        rnd = len(m.state["log"]) + 1
        hi, lo = (m.a_id, m.b_id) if winner == 0 else (m.b_id, m.a_id)
        v = m.state["order"][rnd - 1]
        sg.pick(m.id, hi, rnd, {"n": v % 7 + 1, "ok": True})
        m = sg.pick(m.id, lo, rnd, {"n": v, "ok": True})
    return m


def check_group_invites() -> None:
    a, b, c, d = _user(), _user("سیمرغ"), _user(), _user(None)
    chat = -BASE
    assert "با خودت" in _refused(sg.invite_in_group, a, chat, a.id)
    assert "وارد بازی نشده" in _refused(sg.invite_in_group, a, chat, 12345)
    User.objects.filter(id=b.id).update(friend_invites=False)
    assert "بسته" in _refused(sg.invite_in_group, a, chat, b.id)
    User.objects.filter(id=b.id).update(friend_invites=True, is_banned=True)
    _refused(sg.invite_in_group, a, chat, b.id)
    User.objects.filter(id=b.id).update(is_banned=False)
    m = sg.invite_in_group(a, chat, b.id)
    assert "خودته" in _refused(sg.accept, m.id, a, "far") and "یه نفر دیگه" in _refused(sg.accept, m.id, c, "far")
    _refused(sg.decline, m.id, c.id)
    _refused(sg.accept, m.id, b, "nope")
    m = sg.accept(m.id, b, "far")
    assert m.status == SpitMatch.LIVE and sg.waiting(m) and m.rev == 2
    assert [k["name"] for k in m.state["kaiju"]] == ["بهرام", "سیمرغ"]
    _refused(sg.accept, m.id, b, "far")
    # one match at a time, for both of them, whichever way they try
    for user in (a, b):
        for fn, args in ((sg.invite_in_group, (user, -1, None)), (sg.join_queue, (user, "far")),
                         (sg.start_solo, (user, "far")), (sg.make_link, (user, "far"))):
            assert _refused(fn, *args) == sg.BUSY
    assert "حریفت الان" in _refused(sg.invite_in_group, c, chat, a.id)
    # an invite to anybody; a player without a kaiju may play too
    n = sg.invite_in_group(c, chat, None, "hide")
    assert f"{sg.GROUP_MAX} تا" in _refused(sg.invite_in_group, d, chat, None)
    assert "یه بازی دیگه" in _refused(sg.accept, n.id, d, "far")
    n = sg.accept(n.id, d, "hide")
    assert n.state["kaiju"][1]["name"] == "هیولای مهمان"
    # a stranger can't play, talk or give up; looking is spectate
    e = _user()
    for fn, args in ((sg.pick, (m.id, e.id, 1, {})), (sg.emote, (m.id, e.id, "laugh")),
                     (sg.leave, (m.id, e.id)), (sg.again, (m.id, e))):
        assert "دو نفر دیگه" in _refused(fn, *args)
    sg.look(m.id, e.id)
    m = _arrive(m)
    assert not sg.waiting(m)
    sg.leave(m.id, a.id)
    m.refresh_from_db()
    assert (m.status, m.why, m.winner_id) == (SpitMatch.DONE, "quit", b.id) and "prize" not in m.state
    # a new invite replaces the old one; a lapsed one closes and redraws its message
    p = sg.invite_in_group(a, chat, None)
    r = sg.invite_in_group(a, -BASE - 1, None)
    p.refresh_from_db()
    assert (p.status, p.why, p.rev) == (SpitMatch.OFF, "gone", 2)
    sg.set_message(r.id, 77, r.rev)
    _late(r)
    assert "باز نیست" in _refused(sg.accept, r.id, e, "far")
    assert r.id in sg.tick()
    r.refresh_from_db()
    assert (r.status, r.why) == (SpitMatch.OFF, "late")
    sg.mark_shown(r.id, r.rev)
    assert r.id not in sg.tick()
    print("ok invites: who may answer, one match each, two per group, replaced and lapsed ones")


def check_same_names() -> None:
    a, b = _user(), _user()
    m = sg.accept(sg.invite_in_group(a, -BASE - 2, b.id).id, b, "hide")
    one, two = (k["name"] for k in m.state["kaiju"])
    assert one != two and one.startswith("بهرام «") and two.startswith("بهرام «")
    print("ok two kaiju with the same name can be told apart")


def check_queue_link_solo() -> None:
    SpitMatch.objects.all().delete()
    a, b, c = _user(), _user(), _user()
    m = sg.join_queue(a, "far")
    assert sg.join_queue(a, "far").id == m.id and sg.look(m.id, a.id).status == SpitMatch.QUEUE
    other = sg.join_queue(b, "hide")
    assert other.id != m.id and other.status == SpitMatch.QUEUE
    got = sg.join_queue(b, "far")            # b changes their mind and meets a
    assert got.id == m.id and got.status == SpitMatch.LIVE and got.b_id == b.id
    other.refresh_from_db()
    assert other.status == SpitMatch.OFF
    sg.leave(m.id, b.id)
    # somebody who closed the app is never matched
    gone = sg.join_queue(a, "far")
    _late(gone)
    q = sg.join_queue(b, "far")
    assert q.id != gone.id and q.status == SpitMatch.QUEUE
    sg.leave(q.id, b.id)
    # a banned player isn't either
    User.objects.filter(id=c.id).update(is_banned=True)
    sg.join_queue(c, "far")
    q = sg.join_queue(b, "far")
    assert q.status == SpitMatch.QUEUE
    # a link: made once, opened once, and the first round waits longer
    link = sg.make_link(a, "hide")
    assert sg.make_link(a, "hide").id == link.id and sg.parse_link(f"spit_c{link.code}") == f"c{link.code}"
    assert [sg.parse_link(x) for x in ("spit_how", "spit_m12", "spit_x1", "spit_", "duel_abc", None, "spit_c" + "a" * 30, "spit_m1;2")] \
        == ["how", "m12", None, None, None, None, None, None]
    assert sg.by_code(link.code).id == link.id and sg.by_code("") is None
    live = sg.accept(link.id, b, "hide")     # (b's place in the queue closes by itself)
    q.refresh_from_db()
    assert q.status == SpitMatch.OFF
    # …and it waits for the one who sent it: no clock for the rounds, no choices, leaving costs nothing
    assert sg.waiting(live) and live.state["here"] == [False, True] and sg.snapshot(live, b.id)["wait"]
    assert (live.deadline - timezone.now()).total_seconds() > sg.ARRIVE_SECONDS - 10
    try:
        sg.pick(live.id, b.id, 1, {"to": 0})
        raise AssertionError("a choice before both are here")
    except GameError:
        pass
    sg.leave(live.id, b.id)
    live.refresh_from_db()
    assert live.status == SpitMatch.OFF and live.winner_id is None
    # a second link: the sender's look from the app starts the clock; nobody coming closes it
    live = sg.accept(sg.make_link(a, "hide").id, b, "hide")
    live = sg.look(live.id, a.id)
    assert not sg.waiting(live) and (live.deadline - timezone.now()).total_seconds() <= sg.ROUND_SECONDS
    sg.leave(live.id, a.id)
    gone = sg.accept(sg.make_link(b, "far").id, a, "far")
    SpitMatch.objects.filter(id=gone.id).update(deadline=timezone.now())
    gone = sg.settle(gone.id)
    assert gone.status == SpitMatch.OFF and gone.why == "absent" and gone.winner_id is None
    # practice: no clock, the computer answers at once, nothing is paid, a new one replaces it
    with mock.patch.object(sg, "_daily_prize", side_effect=AssertionError("practice must not pay")):
        for game in GAMES:
            solo = sg.start_solo(a, game)
            assert solo.deadline is None and solo.b_id is None and solo.state["kaiju"][1]["name"] != "بهرام"
            assert sg.snapshot(solo, a.id)["who"][1]["lab"] == "حریف تمرینی"
            rnd = 1
            while solo.status == SpitMatch.LIVE:
                data = GAMES[game].bot_pick(GAMES[game].view(solo.state, 0), 0)
                solo = sg.pick(solo.id, a.id, rnd, data)
                assert len(solo.state["log"]) == rnd
                rnd += 1
            assert solo.status == SpitMatch.DONE
            assert sg.again(solo.id, a).solo
    assert SpitMatch.objects.filter(a=a, status=SpitMatch.LIVE).count() == 1 and sg.live_match(a.id) is None
    for user in (a, b):                      # one quit each; practice doesn't count
        assert sg.record(user.id) == {"wins": 1, "losses": 1}, sg.record(user.id)
    print("ok the queue, links and practice")


def check_play_clock_prize() -> None:
    a, b = _user(), _user("سیمرغ")
    m = _arrive(sg.accept(sg.invite_in_group(a, -BASE - 3, b.id).id, b, "far"))
    sg.pick(m.id, a.id, 1, {"n": 3})
    sg.pick(m.id, a.id, 1, {"n": 4, "ok": True})
    assert "ثبت شده" in _refused(sg.pick, m.id, a.id, 1, {"n": 5})
    assert "این دور تموم" in _refused(sg.pick, m.id, b.id, 2, {"n": 5})
    snap = sg.snapshot(SpitMatch.objects.get(id=m.id), b.id)
    assert snap["ready"] == [True, False] and snap["me"] == 1 and snap["view"]["mine"]["pick"]["n"] is None
    rev = SpitMatch.objects.get(id=m.id).rev
    _late(m)
    assert "این دور تموم" in _refused(sg.pick, m.id, b.id, 1, {"n": 7, "ok": True})   # too late: the round was played
    m = sg.look(m.id, a.id)
    assert len(m.state["log"]) == 1 and m.state["log"][0]["n"] == [4, 1] and m.rev == rev + 1
    assert 0 < sg.snapshot(m, None)["left"] <= sg.ROUND_SECONDS
    assert "mine" not in sg.snapshot(m, None)["view"]
    # what the group's message shows sets the clock
    SpitMatch.objects.filter(id=m.id).update(deadline=timezone.now() + datetime.timedelta(seconds=5))
    sg.mark_shown(m.id, m.rev - 1)           # an older drawing changes nothing
    assert sg.snapshot(SpitMatch.objects.get(id=m.id), None)["left"] <= 5
    sg.mark_shown(m.id, m.rev)
    assert sg.snapshot(SpitMatch.objects.get(id=m.id), None)["left"] > sg.ROUND_SECONDS - 10
    sg.emote(m.id, a.id, "laugh")
    assert "نفس" in _refused(sg.emote, m.id, a.id, "dry")
    _refused(sg.emote, m.id, b.id, "<b>")
    _late(m)
    assert m.id in sg.tick()
    m.refresh_from_db()
    assert (m.status, m.why) == (SpitMatch.DONE, "asleep" if m.winner_id is None else "timeout")
    assert "prize" not in m.state and not DailyActionLog.objects.filter(action=sg.ACTION, user__in=(a, b)).exists()

    # the first real win of the day pays a good prize, never the loser; no diamonds anywhere
    assert "diamonds" not in dict(sg.FIRST_PRIZES) and "diamonds" not in dict(sg.SMALL_PRIZES)
    for kind, _w in sg.FIRST_PRIZES:
        x, y = _user(), _user("سیمرغ")
        before = User.objects.get(id=x.id)
        with mock.patch.object(sg.random, "choices", return_value=[kind]):
            first = _play_out(sg.accept(sg.invite_in_group(x, -BASE - 4, y.id).id, y, "far"), 0)
        prize = first.state.get("prize")
        assert first.winner_id == x.id and prize["kind"] == kind and prize["nth"] == 1, prize
        after, calc = User.objects.get(id=x.id), Calc.for_user(x)
        if kind == "coins":
            assert after.coins == before.coins + prize["n"] and calc.gold("spit_first", 0.6) <= prize["n"] <= calc.gold("spit_first", 1.4)
        elif kind == "dna":
            assert after.dna_fragments == before.dna_fragments + prize["n"] and calc.dna("spit_first", 0.6) <= prize["n"] <= calc.dna("spit_first", 1.4)
        elif kind == "energy":
            assert prize["n"] == min(sg.FIRST_ENERGY * 5, 30 - before.energy) and after.energy == before.energy + prize["n"] <= 30
        else:
            assert prize["min"] == sg.FIRST_SPEEDUP_MINUTES and prize["n"] == 5
        assert sg.prizes_paid(after) == 1 and not sg.prize_taken(after) and sg.prizes_paid(y) == 0
        # the same rival still pays (lifetime cap is RIVAL_PRIZE_MAX, not once a day)
        coins = after.coins
        with mock.patch.object(sg.random, "choices", return_value=["coins"]):
            again = _play_out(sg.accept(sg.invite_in_group(x, -BASE - 4, y.id).id, y, "far"), 0)
        assert again.winner_id == x.id and "prize" in again.state and again.state["prize"]["nth"] == 2
        assert User.objects.get(id=x.id).coins > coins
        assert DailyActionLog.objects.get(action=sg.ACTION, user=x).count == 2
    # the 2nd and 3rd win over new rivals pay a little; the 4th a small extra one (check_extra)
    x = _user()
    small = [Calc.for_user(x).gold("spit_small", s) for s in (0.6, 1.4)]
    for nth in (1, 2, 3, 4):
        y = _user("سیمرغ")
        with mock.patch.object(sg.random, "choices", return_value=["coins"]):
            won = _play_out(sg.accept(sg.invite_in_group(x, -BASE - 4, y.id).id, y, "far"), 0)
        if nth == 1:
            assert won.state["prize"]["n"] >= Calc.for_user(x).gold("spit_first", 0.6)
        elif nth < 4:
            assert won.state["prize"]["nth"] == nth and small[0] <= won.state["prize"]["n"] <= small[1], won.state.get("prize")
        else:
            assert won.state["prize"]["nth"] == 4 and sg.prize_taken(User.objects.get(id=x.id)), won.state.get("prize")
    # energy that doesn't fit becomes gold; no kaiju = nothing yet
    x, y = _user(), _user(None)
    User.objects.filter(id=x.id).update(energy=9999)
    with mock.patch.object(sg.random, "choices", return_value=["energy"]):
        assert _play_out(sg.accept(sg.invite_in_group(x, -BASE - 5, y.id).id, y, "far"), 0).state["prize"]["kind"] == "coins"
    z = _user()
    guest = _play_out(sg.accept(sg.invite_in_group(z, -BASE - 5, y.id).id, y, "far"), 1)
    assert guest.winner_id == y.id and "prize" not in guest.state and not sg.prize_taken(y)
    print("ok the clock, late choices, the day's three prizes")


def check_extra() -> None:
    """The 4th win of the day onwards: 1 diamond (5 a day), 2 energy (10 a day), a little dust, or
    the main hall's level × 1000 gold / × 100 دی‌ان‌ای; one rival pays at most RIVAL_PRIZE_MAX ever."""
    from game import forge_mats

    def win(x, kind, y=None):
        y = y or _user("سیمرغ")
        with mock.patch.object(sg.random, "choices", return_value=[kind]):
            m = _play_out(sg.accept(sg.invite_in_group(x, -BASE - 16, y.id).id, y, "far"), 0)
            return m.state.get("prize"), m.state.get("rival_cap")

    x = _user()
    calc = Calc.for_user(x)
    for _ in range(3):
        win(x, "coins")
    assert sg.prize_taken(User.objects.get(id=x.id))
    before = User.objects.get(id=x.id)
    p, _cap = win(x, "coins")
    assert p == {"kind": "coins", "n": calc.gold("spit_extra"), "nth": 4}, p
    assert User.objects.get(id=x.id).coins == before.coins + p["n"]
    p, _cap = win(x, "dna")
    assert p["n"] == calc.dna("spit_extra") and p["nth"] == 5 and User.objects.get(id=x.id).dna_fragments == before.dna_fragments + p["n"]
    dust = forge_mats.get(x).metal_dust
    p, _cap = win(x, "dust")
    assert p["kind"] == "dust" and sg.EXTRA_DUST[0] <= p["n"] <= sg.EXTRA_DUST[1], p
    assert forge_mats.get(x).metal_dust == dust + p["n"]
    # diamonds: 1 each, 5 a day, then the kind leaves the pool
    gems = User.objects.get(id=x.id).diamonds
    kinds = []
    for _ in range(7):
        y = _user("سیمرغ")
        with mock.patch.object(sg.random, "choices", side_effect=lambda pop, weights: ["diamonds"] if "diamonds" in pop else ["coins"]):
            kinds.append(_play_out(sg.accept(sg.invite_in_group(x, -BASE - 16, y.id).id, y, "far"), 0).state["prize"]["kind"])
    assert kinds[:5] == ["diamonds"] * 5 and "diamonds" not in kinds[5:], kinds
    assert User.objects.get(id=x.id).diamonds == gems + 5
    # energy: 2 each, 10 a day, and never past the bar
    kinds = []
    for _ in range(12):
        User.objects.filter(id=x.id).update(energy=0)   # (a full bar takes energy out of the pool)
        y = _user("سیمرغ")
        with mock.patch.object(sg.random, "choices", side_effect=lambda pop, weights: ["energy"] if "energy" in pop else ["coins"]):
            kinds.append(_play_out(sg.accept(sg.invite_in_group(x, -BASE - 16, y.id).id, y, "far"), 0).state["prize"]["kind"])
    assert kinds.count("energy") == 10 and kinds[:10] == ["energy"] * 10, kinds
    z = _user()
    for _ in range(3):
        win(z, "coins")
    User.objects.filter(id=z.id).update(energy=9999)
    with mock.patch.object(sg.random, "choices", side_effect=lambda pop, weights: ["energy"] if "energy" in pop else ["coins"]):
        y = _user("سیمرغ")
        assert _play_out(sg.accept(sg.invite_in_group(z, -BASE - 16, y.id).id, y, "far"), 0).state["prize"]["kind"] != "energy"
    # one rival: at most RIVAL_PRIZE_MAX prizes a day; then every end that day shows rival_cap
    w, r = _user(), _user("سیمرغ")
    got, caps = [], []
    for _ in range(sg.RIVAL_PRIZE_MAX + 2):
        p, cap = win(w, "coins", r)
        got.append(bool(p))
        caps.append(cap)
    assert got == [True] * sg.RIVAL_PRIZE_MAX + [False, False], got
    assert caps[sg.RIVAL_PRIZE_MAX - 1].get("last") is True and caps[sg.RIVAL_PRIZE_MAX - 1]["n"] == sg.RIVAL_PRIZE_MAX
    assert caps[sg.RIVAL_PRIZE_MAX] == {"n": sg.RIVAL_PRIZE_MAX, "side": 0}
    assert caps[sg.RIVAL_PRIZE_MAX + 1] == {"n": sg.RIVAL_PRIZE_MAX, "side": 0}
    # the cap is per day (owner 2026-12-11): yesterday's wins over the same rival don't count
    SpitMatch.objects.filter(winner=w).update(ended_at=timezone.now() - datetime.timedelta(days=1, hours=1))
    assert sg._rival_prizes(w, r.id) == 0
    # after DAY_WINS real wins in a day, wins pay nothing; losses don't count
    v = _user()
    rival = _user("سیمرغ")
    now = timezone.now()
    SpitMatch.objects.bulk_create([SpitMatch(game="far", a=v, b=rival, status=SpitMatch.DONE, solo=False, ended_at=now, state={}, shown=1,
                                             winner=w_, why="ko")
                                   for w_ in [v] * (sg.DAY_WINS - 1) + [rival] * 20])
    SpitMatch.objects.create(game="far", a=v, b=rival, status=SpitMatch.DONE, solo=False, ended_at=now, state={}, shown=1,
                             winner=v, why="timeout")   # a timeout win doesn't count
    assert sg.wins_today(v) == sg.DAY_WINS - 1
    p, _cap = win(v, "coins")
    assert p                      # the 50th win still pays
    assert sg.wins_today(v) == sg.DAY_WINS
    p, _cap = win(v, "coins")
    assert p is None              # the 51st doesn't
    from django.db.models import F
    SpitMatch.objects.filter(chat_id=-BASE - 16).update(shown=F("rev"))   # drawn: tick()'s 30 are for the next checks
    print("ok the 4th+ win prize: kinds, daily caps, the main hall, rival daily cap, 50 wins a day")


def check_week() -> None:
    from bio_lab.models import SpitWeekPrize
    from game.season import week_key

    SpitMatch.objects.filter(status=SpitMatch.DONE).delete()
    last = timezone.now() - datetime.timedelta(days=7)
    start = sg._week_start(last)
    top, mid, low, farm = _user(), _user(), _user(), _user()
    rivals = [_user("سیمرغ") for _ in range(8)]

    def win(w, r, day, hour=12, why="ko"):
        SpitMatch.objects.create(a=w, b=r, game="far", status=SpitMatch.DONE, winner=w, why=why,
                                 ended_at=start + datetime.timedelta(days=day, hours=hour))
    for i in range(8):
        win(top, rivals[i], i % 7)          # 8 wins over 8 rivals
    for i in range(6):
        win(mid, rivals[i], 1)              # 6
    for i in range(5):
        win(low, rivals[i], 2)              # 5 — exactly the minimum
    for _ in range(10):
        win(farm, rivals[0], 3)             # one rival, one day: only 3 count
    win(farm, rivals[1], 3, why="timeout")  # not a real win
    table = sg.week_table(last)
    assert table[:3] == [(top.id, 8), (mid.id, 6), (low.id, 5)] and (farm.id, 3) in table, table
    SpitWeekPrize.objects.filter(week=week_key(last)).delete()
    before = {u.id: User.objects.get(id=u.id).coins for u in (top, mid, low, farm)}
    paid = sg.settle_due_week()
    assert [(uid, rank) for uid, rank, _w, _p in paid] == [(top.id, 1), (mid.id, 2), (low.id, 3)], paid
    assert User.objects.get(id=top.id).coins == before[top.id] + Calc.for_user(top).gold("spit_week")
    assert User.objects.get(id=farm.id).coins == before[farm.id]
    assert sg.settle_due_week() == []       # once a week
    info = sg.week_info(top.id)
    assert info["rank"] is None and info["wins"] == 0 and len(info["prizes"]) == 3   # this week is empty for them
    print("ok the weekly table and its payout")


def check_newbie() -> None:
    def fresh(kaiju="سیمرغ"):
        u = _user(kaiju)
        User.objects.filter(id=u.id).update(created_at=timezone.now() - datetime.timedelta(hours=5))
        return User.objects.get(id=u.id)

    def match(x, y, winner, k):
        return _play_out(sg.accept(sg.invite_in_group(x, -BASE - 40 - k, y.id).id, y, "far"), winner)

    def gems(u):
        return User.objects.get(id=u.id).diamonds

    vet, new = _user(), fresh()
    before, before_new = gems(vet), gems(new)
    m = match(vet, new, 0, 1)
    assert m.state["newbie"] == {"side": 0, "guest": new.id, "n": sg.NEWBIE_DIAMONDS, "host": True}, m.state.get("newbie")
    assert gems(vet) == before + sg.NEWBIE_DIAMONDS and sg.snapshot(m, vet.id)["newbie"]["side"] == 0
    assert gems(new) == before_new + sg.NEWBIE_DIAMONDS            # the newcomer too
    assert not m.state.get("newbie") or m.state["newbie"]["side"] != 1
    m = match(vet, new, 0, 2)                                  # once per newcomer
    assert "newbie" not in m.state and gems(vet) == before + sg.NEWBIE_DIAMONDS and gems(new) == before_new + sg.NEWBIE_DIAMONDS
    vet2, new2 = _user(), fresh()
    before2 = gems(vet2)
    m = match(new2, vet2, 0, 3)                                # the newcomer won: still pays the other side
    assert m.state["newbie"]["side"] == 1 and gems(vet2) == before2 + sg.NEWBIE_DIAMONDS
    n1, n2 = fresh(), fresh()
    assert "newbie" not in match(n1, n2, 0, 4).state          # two newcomers: nothing
    vet3, bare = _user(), fresh(None)
    before3 = gems(vet3)
    assert "newbie" not in match(vet3, bare, 0, 5).state      # no kaiju yet: not a member
    old = _user()
    assert "newbie" not in match(vet3, old, 0, 6).state       # an old account
    cap = constants.ENERGY_CAPS[sg.NEWBIE]
    for k in range(cap + 1):
        last = fresh()
        b4 = gems(last)
        m = match(vet3, last, 0, 10 + k)
    assert m.state["newbie"]["host"] is False and gems(vet3) == before3 + cap * sg.NEWBIE_DIAMONDS, (gems(vet3), before3)
    assert gems(last) == b4 + sg.NEWBIE_DIAMONDS                   # over the old player's cap the newcomer is still paid
    print("ok 50 الماس for a newcomer's first match")


def check_again_and_prune() -> None:
    a, b = _user(), _user("سیمرغ")
    chat = -BASE - 6
    m = _play_out(sg.accept(sg.invite_in_group(a, chat, b.id).id, b, "far"), 1)
    over = sg.snapshot(m, a.id)
    assert over["end"]["winner"] == 1 and over["can_again"] and over["next"] is None and "mine" not in over["view"]
    assert sg.again(m.id, a).id == m.id and sg.again(m.id, a).id == m.id
    new = sg.again(m.id, b)
    assert new.id != m.id and new.status == SpitMatch.LIVE and (new.a_id, new.b_id) == (a.id, b.id)
    assert (new.chat_id, new.message_id, new.shown) == (chat, None, 0) and new.id in sg.tick()
    assert sg.again(m.id, a).id == new.id and sg.snapshot(SpitMatch.objects.get(id=m.id), a.id)["next"] == new.id
    sg.leave(new.id, a.id)
    SpitMatch.objects.filter(id=new.id).update(ended_at=timezone.now() - datetime.timedelta(minutes=6))
    assert "دیر شده" in _refused(sg.again, new.id, a)
    sg.drop_message(new.id)
    assert new.id not in sg.tick()

    SpitMatch.objects.all().delete()
    old = timezone.now() - datetime.timedelta(days=2)
    keep = SpitMatch.objects.create(a=a, b=b, game="far", status=SpitMatch.DONE)
    practice = SpitMatch.objects.create(a=a, game="far", status=SpitMatch.DONE, solo=True)
    closed = SpitMatch.objects.create(a=a, status=SpitMatch.OFF)
    SpitMatch.objects.all().update(created_at=old)
    fresh = SpitMatch.objects.create(a=a, status=SpitMatch.OFF)
    assert sg.prune() == 2
    assert set(SpitMatch.objects.values_list("id", flat=True)) == {keep.id, fresh.id}, (practice.id, closed.id)
    SpitMatch.objects.filter(id=keep.id).update(created_at=timezone.now() - datetime.timedelta(days=sg.KEEP_DAYS + 1))
    assert sg.prune() == 1
    print("ok rematch and clean-up")


def check_words() -> None:
    assert set(texts.GAMES) == set(GAMES) and len(texts.SPITS) == len(texts.TARGETS) == len(texts.TAKE) == Far.TOP + 1
    piles = [texts.HIT, texts.NEAR, texts.MID, texts.COLD, texts.SLEPT, texts.WIND, texts.WINDS, texts.TIE, texts.TIE_LAST,
             texts.LATE, texts.SAME, texts.SAVED, texts.LATE_BOX, texts.ASK_ONE, texts.ASK_ALL, *texts.TAKE[1:],
             *texts.LUCK.values(), *texts.CLOUD.values(), *texts.END.values(), *texts.TODO.values()]
    words = [line for pile in piles for line in pile]
    assert len(set(words)) == len(words)
    for line in words:
        line.format(a="x", b="y", x="z", y="w", pot=3, n=2)
    assert all(len(pile) > 1 for pile in piles if pile != texts.END["asleep"])
    # a pile is used up before anything comes back, and no line follows itself
    for match_id in range(200):
        for pile in (texts.MID, texts.SLEPT, texts.TIE):
            deck = texts._Deck(match_id)
            got = [deck.deal("x", pile) for _ in range(len(pile) * 3)]
            for lap in range(3):
                assert set(got[lap * len(pile):(lap + 1) * len(pile)]) == set(pile)
            assert all(a != b for a, b in zip(got, got[1:]))
            assert got == [texts.pick_line(match_id, "x", pile, n) for n in range(len(got))]
    assert len({texts._Deck(m).deal("x", texts.MID) for m in range(200)}) == len(texts.MID)
    assert set(texts.TODO) == set(GAMES) and set(texts.GADGET_NOTES) == set(texts.GADGETS)
    assert set(texts.DARES) == set(GAMES)
    assert set(sg.REAL_WINS) - {"record"} < set(texts.END)   # "record": a record contest, it has its own card
    assert {"timeout", "quit", "draw", "asleep"} < set(texts.END)
    from telgame_site.mini.core import clean

    for line in [*texts.EMOTES.values(), *texts.GADGETS.values(), *texts.GADGET_NOTES.values(), *words, *(h for g in texts.GAMES.values() for h in g["how"]), texts.TIMING]:
        assert clean(line) == line.strip(), line       # the app shows no emoji
    print("ok the words")


def main() -> None:
    random.seed(4)
    check_hide()
    check_far()
    check_luck()
    check_clock_rules()
    check_secrets()
    check_words()
    try:
        with transaction.atomic():
            check_group_invites()
            check_same_names()
            check_queue_link_solo()
            check_play_clock_prize()
            check_extra()
            check_again_and_prune()
            check_week()
            check_newbie()
            raise _Rollback
    except _Rollback:
        pass
    print("spit selftest passed")


class _Rollback(Exception):
    pass


if __name__ == "__main__":
    main()

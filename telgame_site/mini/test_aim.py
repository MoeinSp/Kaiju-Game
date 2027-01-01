import json
import math
from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.urls import resolve

from bio_lab.models import AbilityDuel, CombatAcademy, Creature, SkillBook, User
from game.skins import NAMES
from . import abilities, aim, mastery
from .core import GameError


class AimTests(TestCase):
    def setUp(self):
        picker = patch.object(aim, "pick_game", return_value="aim")
        self.pick = picker.start()
        self.addCleanup(picker.stop)
        self.u = User.objects.create(id=574, cup=1450)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", element="fire", level=20)

    def offer(self, won=True, mode="arena"):
        return abilities.offer(self.u, self.c, dict(won=won, loot=1000, dna=100), mode,
                               card={"loot_gold": 450, "loot_dna": 22})

    def elapsed(self, delay=aim.WAVE_MS):
        row = AbilityDuel.objects.get(user=self.u)
        row.state["started"] -= delay
        row.save()

    def finish(self, s, shots=None):
        self.elapsed()
        if shots is None:
            shots = [[500, *map(round, aim.position(t, 500))] for t in s["targets"]]
        return aim.wave(self.u, s["token"], s["wave"]+1, shots)

    def test_payout_and_retry(self):
        initial = self.offer(mode="revenge")
        self.assertEqual(initial["field"]["key"], "gold")
        self.assertEqual(initial["targets"], [])
        self.assertNotIn("gold", initial)
        token = initial["token"]
        first = aim.wave(self.u, token, 0)
        self.assertEqual(first, aim.wave(self.u, token, 0))
        second = self.finish(first)
        self.assertEqual(second["score"], 9)
        self.assertIsNone(second["reward"])
        self.assertEqual(second, aim.wave(self.u, token, 1, [None]*3))
        final = self.finish(second)
        self.assertEqual(final["score"], 18)
        self.assertTrue(final["done"])
        self.assertEqual(final, aim.wave(self.u, token, 2, []))
        coins = self.u.coins
        self.u.refresh_from_db()
        self.assertEqual(self.u.coins - coins, 10 * final["reward"]["percent"])
        self.assertEqual(self.u.cup, 1450)
        self.assertEqual(CombatAcademy.objects.get(user=self.u).stones, 1)

    def test_no_reward_on_misses(self):
        s = aim.wave(self.u, self.offer()["token"], 0)
        final = self.finish(self.finish(s, [None]*3), [[10, 0, 0]]*3)
        self.assertTrue(final["done"])
        self.assertIsNone(final["reward"])
        self.assertFalse(CombatAcademy.objects.filter(user=self.u).exists())

    def test_consolation_and_studies(self):
        CombatAcademy.objects.create(user=self.u, studies=["analysis","focus","survival","stones","energy"])
        s = aim.wave(self.u, self.offer(False)["token"], 0)
        self.assertTrue(s["grace"])
        self.assertGreater(s["core"], 11)
        second = self.finish(s)
        with patch.object(abilities.RNG, "randrange", return_value=45):
            result = self.finish(second)
        self.assertFalse(result["main"])
        self.assertEqual(result["reward"], dict(kind="salvage",coins=450,dna=22,stones=2))

    def test_skill_snapshot(self):
        self.c.level = 140
        self.c.save(update_fields=['level'])
        combat = CombatAcademy.objects.create(user=self.u, stones=100)
        s = self.offer()
        self.assertEqual(len(s["skills"]), 5)
        self.assertEqual(s["skills"][-1]["id"], "nova")
        mastery.update(self.u,self.c.pk,dict(action="deck",deck=["mirror","break","drain","storm","rift"]))
        self.assertEqual(aim.wave(self.u, s["token"], 0)["skills"], s["skills"])
        self.assertLess(self.offer()["speed"], s["speed"])
        self.assertEqual(combat.stones, 100)

    def test_existing_max_rank_book_and_studies_survive_the_switch(self):
        # Keys persisted by the previous duel, including two unselected skills.
        self.c.level = 140
        self.c.save(update_fields=["level"])
        ranks = dict(fire_spark=5, simurgh_mirror=5, fire_break=5, simurgh_drain=5,
                     fire_storm=5, simurgh_nova=5, simurgh_rift=5)
        deck = ["spark", "mirror", "break", "storm", "rift"]
        studies = ["focus", "analysis", "energy", "survival", "awaken", "stones"]
        book = SkillBook.objects.create(user=self.u, creature=self.c, ranks=ranks, deck=deck)
        academy = CombatAcademy.objects.create(user=self.u, stones=83, studies=studies)
        offer = self.offer()
        self.assertEqual([(m["id"], m["rank"]) for m in offer["skills"]], [(k, 5) for k in deck])
        self.assertEqual((offer["radius"], offer["core"], offer["speed"]), (34.44, 16.94, 64))
        first = aim.wave(self.u, offer["token"], 0)
        result = self.finish(self.finish(first))
        self.assertEqual(result["reward"]["stones"], 2)
        book.refresh_from_db()
        academy.refresh_from_db()
        self.assertEqual((book.ranks, book.deck), (ranks, deck))
        self.assertEqual((academy.studies, academy.stones), (studies, 85))
        self.assertTrue(all(m["rank"] == 5 for m in mastery.panel(self.u, self.c)["items"]))

    def test_lost_answer_leaves_time_to_retry(self):
        """The app gives up on an answer after 30 s; the retried wave must still count."""
        token = self.offer()["token"]
        s = aim.wave(self.u, token, 0)
        self.elapsed(35_000)                       # the first answer never arrived
        self.assertEqual(aim.wave(self.u, token, 0), s)
        s = self.finish(s)
        self.assertEqual((s["wave"], s["score"]), (1, 9))

    def test_invalid_requests(self):
        token = self.offer()["token"]
        stranger = User.objects.create(id=575)
        with self.assertRaises(GameError):
            aim.wave(stranger, token, 0)
        for invalid in (False, None, 0.3, -1, 2):
            with self.assertRaises(GameError):
                aim.wave(self.u, token, invalid)
        with self.assertRaises(GameError):
            aim.wave(self.u, token, 1)
        with self.assertRaises(GameError):
            abilities.play(self.u, token, 0, "guard")
        aim.wave(self.u, token, 0)
        with self.assertRaises(GameError):
            aim.wave(self.u, token, 1, [None]*3)
        self.elapsed()
        for bad in ([], 4, [None]*4, [[0, 500, 300]]*3, [[1450, 1, 1]]*3, [[1, True, 2]]*3):
            with self.assertRaises(GameError):
                aim.wave(self.u, token, 1, bad)
        self.elapsed(aim.GRACE_MS + 1000)
        with self.assertRaises(GameError):
            aim.wave(self.u, token, 1, [None]*3)
        self.offer()
        with self.assertRaises(GameError):
            aim.wave(self.u, token, 0)

    def test_api_ignores_client_score(self):
        view = resolve("/app/api/ability/aim/").func
        req = RequestFactory().post("/", dict(token=self.offer()["token"], wave=0, score=99,
                                             reward={"coins": 100000}),content_type="application/json")
        self.assertEqual(view(req).status_code,401)
        with patch("telgame_site.mini.core.player",return_value=self.u):
            r=json.loads(view(req).content)
        self.assertEqual(r["score"],0)
        self.assertEqual(len(r["targets"]),3)
        self.assertIsNone(r["reward"])

    def test_scoring(self):
        t = dict(phase=0,offset=0,direction=1,opens=400, closes=800, ratio=78,rate=15500)
        s = dict(radius=25,core=11,grace=True,targets=[t]*3)
        self.assertEqual(aim.score_shots(s,[[0,191,160],[0,205,160],[0,206,160]]),[3,1,1])
        self.assertEqual(aim.score_shots(s,[[0,206,160]]*3),[0,0,0])


    def test_a_shot_counts_where_the_player_saw_the_target(self):
        """The screen shows the target, and reports the finger, a few frames late (owner 2027-01-01)."""
        for wave in (0, 1):
            s = dict(game="aim", wave=wave, speed=100, energy=False, radius=28, core=11, grace=False)
            s["targets"] = aim.targets(s)
            for late in (0, 30, 60, 90):
                shots = [[700, *map(round, aim.position(t, 700 - late))] for t in s["targets"]]
                self.assertEqual(aim.score_shots(s, shots), [3]*3, late)
            # far behind is still a miss, and nothing counts before the target gets there
            line = dict(phase=-1380, offset=-1076, direction=1, opens=0, closes=800, ratio=78, rate=34_500)   # mid-field at 400
            s["targets"] = [line]*3
            for late in (-150, 250):
                x, y = map(round, aim.position(line, 400 - late))
                self.assertEqual(aim.score_shots(s, [[400, x, y]]*3), [0]*3, late)

    def test_a_faster_target_is_never_easier(self):
        arcs = [aim.seen({"rate": r})*r for r in (24_900, 34_500, 60_000, 200_000, 624_900)]
        self.assertEqual(aim.seen({"rate": 18_000}), 90)
        self.assertLessEqual(max(arcs), 90*34_500)

    def test_focus_slows_one_target(self):
        target = dict(phase=0, offset=0, direction=1, opens=400, closes=800, ratio=78, rate=15500)
        s = dict(radius=25, core=11, grace=False, targets=[target]*3)
        shots = [[1000, *map(round, aim.position(target, 350))]]*3
        self.assertEqual(aim.score_shots(s, shots, [1, 0]), [0, 3, 0])
        for bad in ([3, 1], [1, 1001], [0, -1], [True, 1], [[0, 0], [1, 0]]):
            with self.assertRaises(GameError):
                aim.score_shots(s, shots, bad)

    def test_all_species_at_max_rank(self):
        for name in NAMES.values():
            with self.subTest(name=name):
                c = Creature(name=name, level=140)
                book = SkillBook()
                book.ranks = {m["key"]: 5 for m in mastery.catalog(c, book, [])}
                items = mastery.catalog(c, book, [])
                for ultimate in ("nova", "rift"):
                    deck = mastery.selected(items, ["mirror", "storm", ultimate], c.level)
                    s = dict(moves=[m for m in items if m["id"] in deck],
                             studies=["analysis", "focus", "energy", "survival"])
                    self.assertTrue(aim.prepare(s))
                    self.assertEqual(len(s["skills"]), 5)
                    self.assertLess(s["core"], s["radius"])
                    self.assertGreater(s["speed"], 6)
                    self.assertLess(s["speed"], 100)

    def test_no_skill_no_challenge(self):
        self.c.level = 19
        self.assertIsNone(self.offer())
        self.c.level = 20
        with patch.object(mastery, "catalog", return_value=[]):
            self.assertIsNone(self.offer())
        self.assertFalse(AbilityDuel.objects.exists())

    def test_pulse_boundaries_and_focus(self):
        target = dict(phase=0, offset=0, direction=1, opens=400, closes=800, rate=0, ratio=78)
        s = dict(radius=25, core=11, grace=False, targets=[target]*3)
        shots = [[ms, 200, 160] for ms in (399, 400, 889)]
        self.assertEqual(aim.score_shots(s, shots, [1, 0]), [1, 2, 2])
        self.assertEqual(aim.score_shots(s, [[890, 200, 160]]*3), [1]*3)   # gold a moment ago still counts, not later
        for ms in (0, 400, 800):
            self.assertEqual(aim.score_shots(s, [[ms, 180, 160]]*3), [3]*3)

    def test_wave_difficulty_and_goal(self):
        first = aim.wave(self.u, self.offer()["token"], 0)
        second = self.finish(first)
        self.assertEqual(first["goal"], 12)
        for field, duration in [(first, 440), (second, 320)]:
            for t in field["targets"]:
                self.assertEqual(t["closes"] - t["opens"], duration)
                self.assertLess(t["closes"], field["active"])
        self.assertLess(first["targets"][-1]["rate"], second["targets"][0]["rate"])
        self.assertIsNone(self.finish(second, [None]*3)["reward"])

    def test_games_are_chosen_once_and_use_the_same_payout_rules(self):
        for game in ("orbit", "slash"):
            with self.subTest(game=game):
                self.pick.return_value = game
                self.pick.reset_mock()
                initial = self.offer(mode="revenge")
                self.assertEqual(initial["game"], game)
                token = initial["token"]
                with self.assertRaises(GameError):
                    abilities.play(self.u, token, 0, "guard")
                self.pick.return_value = "aim"
                state = aim.wave(self.u, token, 0)
                for number in (1, 2):
                    self.assertEqual(aim.wave(self.u, token, number-1), state)
                    self.assertEqual(state["game"], game)
                    if game == "orbit":
                        shots = [[t["cross"], 180, 160] for t in state["targets"]]
                    else:
                        shots = []
                        for t in state["targets"]:
                            a = math.radians(t["angle"])
                            shots.append([500, 180+round(math.cos(a)*90), 160+round(math.sin(a)*90), 180, 160])
                    state = self.finish(state, shots)
                    self.assertEqual(state["score"], 9*number)
                self.pick.assert_called_once_with()
                self.assertEqual(state["reward"]["stones"], 1)
                self.assertEqual(aim.wave(self.u, token, 2), state)
        self.assertEqual(CombatAcademy.objects.get(user=self.u).stones, 2)

    def test_orbit_timing_focus_and_perks(self):
        target = dict(angle=90, cross=800, rate=.3, direction=-1)
        s = dict(game="orbit", radius=25, core=11, grace=True, targets=[target]*3)
        taps = [[ms, 170, 170] for ms in (800, 900, 950)]
        self.assertEqual(aim.score_shots(s, taps), [3, 2, 1])
        self.assertEqual(aim.score_shots(s, taps), [3, 2, 0])
        s.update(radius=32, core=17)
        self.assertEqual(aim.score_shots(s, [[870, 1, 1], taps[2], [1144, 20, 10]], [2, 100]), [3, 2, 3])

    def test_swipe_direction_bounds_and_deadline(self):
        target = dict(angle=0, flight=900, speed=100)
        s = dict(game="slash", radius=25, core=11, grace=True, targets=[target]*3)
        correct = [450, 200, 150, 100, 150]
        late = [960, *correct[1:]]
        self.assertEqual(aim.score_shots(s, [correct, late, [500, 50, 150, 100, 150]]), [3, 0, 0])
        self.assertEqual(aim.score_shots(s, [late, [500, 200, 100, 100, 150], [500, 106, 150, 100, 150]], [0, 500]), [3, 2, 0])
        self.assertTrue(s["grace"])
        for bad in ([450, 200, 150], [450, 200, 150, -1, 55], [0, 0, 0, 0, 321]):
            with self.assertRaises(GameError):
                aim.score_shots(s, [bad, None, None])

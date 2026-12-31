from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import resolve
from django.utils import timezone

from bio_lab.models import SkillContest, User
from game.creature import GameError
from . import contests


class ContestTests(TestCase):
    def setUp(self):
        self.a, self.b, self.c = [User.objects.create(id=i, lab_name=str(i)) for i in (741, 742, 743)]

    def invite(self, game="orbit"):
        m = contests.manage(self.a, "create", game=game)["match"]
        self.assertIn("startapp=trial_"+m["code"], m["link"])
        return m["code"]

    def advance(self, code, seat=None, delay=6000):
        m = SkillContest.objects.get(code=code)
        entry = m.entries.get(user=seat or self.a)
        entry.run["started"] -= delay
        entry.save(update_fields=["run"])

    def test_public_lobby_join_and_private_play(self):
        code = self.invite()
        self.assertIsNone(contests.lobby(self.b, code)["match"]["me"])
        with self.assertRaises(GameError):
            contests.step(self.b, code, 0)
        with self.assertRaises(GameError):
            contests.manage(self.a, "join", code)
        joined = contests.manage(self.b, "join", code)
        self.assertEqual(contests.manage(self.b, "join", code), joined)
        self.assertEqual(contests.lobby(self.b, "")["matches"][0]["players"][0]["name"], "741")
        for fn, args in [(contests.manage, (self.c, "join", code)), (contests.lobby, (self.c, code)),
                         (contests.step, (self.c, code, 0)), (contests.manage, (self.a, "cancel", code))]:
            with self.assertRaises(GameError):
                fn(*args)
        for sub in ("", "play/", "change/"):
            self.assertTrue(resolve("/app/api/contest/"+sub).func)

    def test_same_course_winner_and_retried_wave(self):
        code = self.invite()
        a = contests.step(self.a, code, 0)
        self.assertNotIn("seed", a)
        shots = [[t["cross"], 1, 1] for t in a["targets"]]
        for n in (1, 2, -1, True):
            with self.assertRaises(GameError):
                contests.step(self.a, code, n, shots)
        self.advance(code)
        a2 = contests.step(self.a, code, 1, shots)
        self.assertEqual(a2["score"], 10)
        self.assertEqual(contests.step(self.a, code, 1, shots), a2)
        self.advance(code)
        finished = contests.step(self.a, code, 2, [None]*3)
        self.assertTrue(finished["done"])
        self.assertEqual(finished["result"], "")
        contests.manage(self.b, "join", code)
        b = contests.step(self.b, code, 0)
        self.assertEqual(a["targets"], b["targets"])
        self.assertEqual(b["scores"][0], 10)
        self.advance(code, self.b)
        self.assertEqual(contests.step(self.b, code, 1, [None]*3)["result"], "loss")
        self.assertEqual(contests.lobby(self.a, code)["match"]["result"], "win")
        self.a.refresh_from_db()
        self.assertEqual(self.a.cup, 0)

    def test_last_life_stops_scoring(self):
        code = self.invite()
        state = contests.step(self.a, code, 0)
        self.advance(code)
        t = state["targets"][0]
        state = contests.step(self.a, code, 1, [[t["cross"], 1, 1], None, None])
        self.assertEqual(state["lives"], 1)
        self.advance(code, delay=state["slot"])
        shots = [None]+[[t["cross"], 1, 1] for t in state["targets"][1:]]
        state = contests.step(self.a, code, 2, shots)
        self.assertEqual((state["lives"], state["score"], state["last"]), (0, 3, [0]))

    def test_ten_same_course_no_boosts_and_tied_places(self):
        from bio_lab.models import CombatAcademy
        CombatAcademy.objects.create(user=self.a, studies=["analysis", "focus", "energy", "grace"])
        people = [self.a, self.b] + [User.objects.create(id=i, lab_name=str(i)) for i in range(750, 758)]
        code = contests.manage(self.a, "create", game="orbit", capacity=10)["match"]["code"]
        for person in people[1:]:
            contests.manage(person, "join", code)
        with self.assertRaises(GameError):
            contests.manage(self.c, "join", code)
        for i, person in enumerate(people):
            wave = contests.step(person, code, 0)
            if not i:
                first = wave
            for key in ("targets", "radius", "core", "slot", "active", "grace", "energy", "lives"):
                self.assertEqual(wave[key], first[key])
            self.assertFalse(wave["grace"] or wave["energy"])
            self.advance(code, person)
            shots = [[t["cross"], 1, 1] if j < 3-i//2 else None for j, t in enumerate(wave["targets"])]
            with self.assertRaises(GameError):
                contests.step(person, code, 1, shots, [0, 0])
            contests.step(person, code, 1, shots)
            contests.manage(person, "finish", code)
        board = contests.lobby(self.b, code)["match"]
        self.assertEqual([p["rank"] for p in board["players"]], [1, 1, 3, 3, 5, 5, 7, 7, 7, 7])
        self.assertEqual(board["result"], "draw")
        self.assertEqual(contests.lobby(people[-1], code)["match"]["result"], "loss")
        self.assertFalse(board["link"])

    def test_host_can_close_partially_filled_room(self):
        for bad in (True, 1, 11, 3.5, "4"):
            with self.assertRaises(GameError):
                contests.manage(self.a, "create", game="aim", capacity=bad)
        code = contests.manage(self.a, "create", game="aim", capacity=6)["match"]["code"]
        with self.assertRaises(GameError):
            contests.manage(self.a, "seal", code)
        contests.manage(self.b, "join", code)
        with self.assertRaises(GameError):
            contests.manage(self.b, "seal", code)
        for user in (self.a, self.b):
            self.assertFalse(contests.manage(user, "finish", code)["match"]["result"])
        self.assertEqual(contests.manage(self.a, "seal", code)["match"]["result"], "draw")
        with self.assertRaises(GameError):
            contests.manage(self.c, "join", code)

    def test_card_rooms_do_not_use_up_the_hosts_own_invites(self):
        for i in range(5):
            contests.create(self.a, "aim", 10, card_id=f"card{i}")
        for _ in range(3):
            self.invite()
        with self.assertRaisesMessage(GameError, "سه دعوت"):
            self.invite()
        with patch.object(contests, "MAX_CARDS", 5), self.assertRaisesMessage(GameError, "خودت"):
            contests.create(self.a, "aim", 10, card_id="one more")

    def test_newcomer_source_names_the_host(self):
        from game import origin
        self.assertIn("741", origin._from_payload("spit_t"+self.invite()))

    @patch("bot.handlers.miniapp.base_url", return_value="https://example.org")
    def test_photo_picker_guest_group_and_share(self, _):
        from bot.handlers import spit, trials
        from game import keywords, spitgame
        with patch.object(spit, "get_or_create_user", return_value=(self.a, False)):
            results = spit._inline_results_sync(self.a)
            self.assertEqual({r.id for r in results}, {"all", "hide", "far", "luck", "trial_aim", "trial_orbit", "trial_slash"})
            for game, (title, _, _) in trials.GAMES.items():
                self.assertEqual(keywords.match(title), "spit")
                self.assertEqual(trials.game_of("@KaijuLegendbot "+title), game)
                item, = spit._inline_results_sync(self.a, title)
                self.assertIn(f"/trial_{game}.jpg?v=", item.photo_url)
                self.assertIn(f"/trial_{game}_t.jpg?v=", item.thumbnail_url)
                self.assertNotIn("?v=0", item.photo_url)
                guest = spit._guest_result_sync(self.a, game)
                self.assertEqual(guest.photo_url, item.photo_url)
                self.assertEqual(spit._group_card_sync(self.a, game)[0], guest.caption)
            self.assertFalse(SkillContest.objects.exists())
            data = item.reply_markup.inline_keyboard[0][0].callback_data
            self.assertLessEqual(len(data.encode()), 64)
            with self.assertRaises(GameError):
                trials.activate(data.replace(":slash:", ":aim:"), "card", True)
            _, buttons = trials.activate(data, "card", True)
            trials.activate(data, "card", True)
            room = SkillContest.objects.get()
            self.assertEqual(room.capacity, 10)
            link = buttons.inline_keyboard[0][0].url
            self.assertIn("startapp=trial_"+room.code, link)
            card, = spit._inline_results_sync(self.a, "trial_"+room.code)
            self.assertEqual(card.reply_markup.inline_keyboard[0][0].url, link)
            self.assertFalse(trials.shared(self.b, room.code, True))
            self.assertEqual(spitgame.parse_link("spit_t"+room.code), "t"+room.code)

    def test_endless_course_and_difficulty(self):
        for game in contests.aim.GAMES:
            m = SkillContest(seed="sample", game=game)
            first = contests.course(m, 0)
            last = contests.course(m, 100000)
            self.assertLess(last["active"], first["active"])
            self.assertNotEqual(last["targets"], contests.course(m, 100001)["targets"])
            self.assertEqual(last, contests.course(m, 100000))
            for t in last["targets"]:
                if game == "orbit":
                    self.assertLess(t["cross"] + t["lead"]*.65/.35, last["active"])
                if game == "aim":
                    self.assertLess(t["closes"], last["active"])

    def test_every_wave_is_harder_than_the_one_before(self):
        def room_for_error(c, i):   # what a player really has: time and space
            t = c["targets"][i]
            if c["game"] == "orbit":
                return c["radius"]*3/t["rate"], c["core"]*2.5/t["rate"]
            if c["game"] == "slash":
                return t["flight"], c["radius"]*1.5
            return c["radius"]/t["rate"], c["core"]/t["rate"]
        for game in contests.aim.GAMES:
            m = SkillContest(seed="sample", game=game)
            waves = [contests.course(m, w) for w in range(61)]
            for i in range(contests.aim.PER_WAVE):
                for before, after in zip(waves, waves[1:]):
                    self.assertTrue(all(b < a for a, b in zip(room_for_error(before, i), room_for_error(after, i))),
                                    (game, i, room_for_error(before, i), room_for_error(after, i)))
            for c in waves:
                for t in c["targets"]:
                    if game == "slash":
                        self.assertLess(t["flight"], c["active"])
                    if game == "orbit":   # the needle never meets the arc a second time
                        far = max(t["cross"], c["active"]-t["cross"])*t["rate"]
                        self.assertLess(far + c["radius"]*1.5, 360)

    def test_leaving_a_running_wave_costs_a_life(self):
        code = self.invite()
        a = contests.step(self.a, code, 0, visit="one")
        self.assertEqual(contests.step(self.a, code, 0, visit="one"), a)   # a lost answer, same screen
        back = contests.step(self.a, code, 0, visit="two")
        self.assertEqual((back["lives"], back["wave"], back["targets"]), (2, 0, a["targets"]))
        self.advance(code)
        with self.assertRaisesMessage(GameError, "صفحه"):
            contests.step(self.a, code, 1, [None]*3, visit="one")
        shots = [[t["cross"], 1, 1] for t in back["targets"]]
        self.assertEqual(contests.step(self.a, code, 1, shots, visit="two")["score"], 10)
        self.assertEqual(contests.step(self.a, code, 0, visit="three")["lives"], 1)
        end = contests.step(self.a, code, 0, visit="four")
        self.assertEqual((end["lives"], end["done"], end["score"]), (0, True, 10))

    def test_a_quiet_room_gets_its_final_table(self):
        code = contests.manage(self.a, "create", game="orbit", capacity=10)["match"]["code"]
        contests.manage(self.b, "join", code)
        contests.manage(self.a, "finish", code)
        self.assertEqual(contests.lobby(self.a, code)["match"]["result"], "")
        SkillContest.objects.filter(code=code).update(
            expires=timezone.now()+contests.LIFETIME-contests.CLOSE_AFTER-timedelta(seconds=5))
        m = contests.lobby(self.a, code)["match"]
        self.assertTrue(m["result"])
        self.assertFalse(m["waiting"] or m["link"])
        for fn, args in ((contests.manage, (self.c, "join", code)), (contests.step, (self.b, code, 0)),
                         (contests.lobby, (self.c, code))):
            with self.assertRaisesMessage(GameError, "تموم شده"):
                fn(*args)

    def test_long_run_and_combo_cap(self):
        code = self.invite()
        state = contests.step(self.a, code, 0)
        for wave in range(1, 26):
            self.advance(code)
            taps = [[t["cross"], 180, 160] for t in state["targets"]]
            state = contests.step(self.a, code, wave, taps)
        self.assertEqual(state["wave"], 25)
        self.assertEqual(state["combo"], 75)
        self.assertEqual(state["score"], 75*3 + 73 + 70)
        self.assertFalse(state["done"])
        self.assertEqual(state["lives"], 3)
        self.assertEqual(len(state["last"]), 3)

    def test_cancel_expiry_timeout_and_draw(self):
        code = self.invite()
        contests.manage(self.a, "cancel", code)
        with self.assertRaises(GameError):
            contests.lobby(self.b, code)
        code = self.invite("random")
        contests.manage(self.b, "join", code)
        contests.step(self.a, code, 0)
        self.advance(code, delay=125000)
        contests.manage(self.b, "finish", code)
        result = contests.step(self.a, code, 0)
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["result"], "draw")
        SkillContest.objects.filter(code=code).update(expires=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(GameError):
            contests.lobby(self.a, code)

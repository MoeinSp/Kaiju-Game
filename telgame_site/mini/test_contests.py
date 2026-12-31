from datetime import timedelta
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync, sync_to_async
from django.test import TestCase
from django.urls import resolve
from django.utils import timezone

from bio_lab.models import Creature, SkillContest, User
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
                trials.activate(data.replace(":slash:", ":aim:"), "card", self.a)
            trials.activate(data, "card", self.a)
            trials.activate(data, "card", self.a)
            room = SkillContest.objects.get()
            self.assertEqual((room.capacity, room.entries.count()), (2, 1))
            _, buttons = trials.room_card(room)
            self.assertIn("startapp=trial_"+room.code, buttons.inline_keyboard[0][0].url)
            card, = spit._inline_results_sync(self.a, "trial_"+room.code)
            self.assertEqual(card.reply_markup.inline_keyboard[0][0].callback_data, "spit:rj:"+room.code)
            self.assertFalse(trials.shared(self.b, room.code))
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


class CardTests(TestCase):
    """The chat card: two players unless the host changes it, a live table, «تف‌بازی» prizes."""

    def setUp(self):
        from types import SimpleNamespace as N
        self.a, self.b, self.c = [User.objects.create(id=i, lab_name=f"<lab {i}>") for i in (751, 752, 753)]
        for user in (self.a, self.b, self.c):
            Creature.objects.create(owner=user, name="رخش", element="electric")
        self.patches = [patch("bot.handlers.spit.get_or_create_user", side_effect=lambda u: (u, False)),
                        patch("bot.handlers.miniapp.base_url", return_value="https://example.org")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.bot = N(edit_message_caption=AsyncMock(), bot=N(has_main_web_app=True))
        from bot.handlers import spit, trials
        spit._sent_at.clear()
        spit._INLINE_SHOWN.clear()
        trials._drawn_at.clear()

    def tap(self, user, data, card="card"):
        from types import SimpleNamespace as N
        from bot.handlers import trials
        q = N(data=data, inline_message_id=card, message=None, from_user=user, answer=AsyncMock())

        async def direct(fn, *args):
            return await sync_to_async(fn)(*args)
        with patch.object(trials, "run_db", direct):
            async_to_sync(trials.tap)(N(callback_query=q), N(bot=self.bot))
        return q.answer.call_args

    def job(self):
        from types import SimpleNamespace as N
        from bot.handlers import trials

        async def direct(fn, *args):
            return await sync_to_async(fn)(*args)
        with patch.object(trials, "run_db", direct):
            async_to_sync(trials.job)(N(bot=self.bot))

    def shown(self):
        return self.bot.edit_message_caption.call_args.kwargs

    def buttons(self, markup):
        return [b for row in markup.inline_keyboard for b in row]

    def invitation(self, many=False):
        from bot.handlers import trials
        _, markup = trials.invite(self.a, "orbit", many=many)
        return [b.callback_data for b in self.buttons(markup)]

    def play(self, user, code, hits):
        """One wave with `hits` good shots, then the player ends the run."""
        state = contests.step(user, code, 0)
        entry = SkillContest.objects.get(code=code).entries.get(user=user)
        entry.run["started"] -= 9000
        entry.save()
        shots = [[t["cross"], 1, 1] if i < hits else None for i, t in enumerate(state["targets"])]
        contests.step(user, code, 1, shots)
        return contests.manage(user, "finish", code)["match"]

    def test_two_players_by_default_and_only_the_host_changes_it(self):
        accept, more = self.invitation()
        self.assertIn("چندنفره", self.buttons(trials_invite(self.a))[1].text)
        self.assertTrue(self.tap(self.b, more).kwargs["show_alert"])
        self.bot.edit_message_caption.assert_not_called()
        self.tap(self.a, more)
        self.assertIn("تا 10 نفر", self.shown()["caption"])
        many, fewer = [b.callback_data for b in self.buttons(self.shown()["reply_markup"])]
        self.tap(self.a, fewer)
        self.assertIn("دو نفره", self.shown()["caption"])
        self.assertFalse(SkillContest.objects.exists())       # still nothing saved
        self.tap(self.b, many)
        room = SkillContest.objects.get()
        self.assertEqual((room.capacity, room.host_id, room.entries.count()), (10, self.a.pk, 2))
        self.assertTrue(self.tap(self.a, more).kwargs["show_alert"])   # too late for the old button

    def test_a_card_sent_before_the_update_still_opens(self):
        from bot.handlers import spit, trials
        payload = f"spit:rc:{self.a.pk}:orbit:{spit._stamp()}:0"
        self.tap(self.b, payload+":"+trials._signature(payload))
        self.assertEqual(SkillContest.objects.get().capacity, 10)

    def test_second_rival_is_refused_and_the_host_can_open_more_seats(self):
        accept, _ = self.invitation()
        self.tap(self.a, accept)
        room = SkillContest.objects.get()
        more, = [b.callback_data for b in self.buttons(self.shown()["reply_markup"]) if b.callback_data]
        self.assertTrue(self.tap(self.b, more).kwargs["show_alert"])
        self.tap(self.b, accept)
        self.assertIn("ظرفیت", self.tap(self.c, accept).args[0])
        room.refresh_from_db()
        self.assertEqual((room.capacity, room.entries.count()), (2, 2))
        self.assertTrue(self.tap(self.a, more).kwargs["show_alert"])    # full: too late to change
        self.tap(self.a, self.invitation()[0], card="other")
        room = SkillContest.objects.get(card_id="other")
        self.tap(self.a, f"spit:rw:{room.code}", card="other")
        room.refresh_from_db()
        self.assertEqual(room.capacity, 10)
        self.tap(self.b, accept, card="other")
        self.tap(self.a, f"spit:rx:{room.code}", card="other")
        room.refresh_from_db()
        self.assertEqual(room.capacity, 2)

    def test_the_table_follows_the_game_in_the_same_message(self):
        from bot.handlers import trials
        self.tap(self.b, self.invitation()[0])
        code = SkillContest.objects.get().code
        self.assertIn("&lt;lab 752&gt;", self.shown()["caption"])
        contests.step(self.b, code, 0)
        count = self.bot.edit_message_caption.call_count
        self.job()
        self.assertEqual(self.bot.edit_message_caption.call_count, count)     # drawn a moment ago
        trials._drawn_at.clear()
        self.job()
        self.assertIn("موج 1 · 3 جان", self.shown()["caption"])
        self.job()
        self.assertEqual(self.bot.edit_message_caption.call_count, count+1)   # nothing new
        self.play(self.a, code, 3)
        self.play(self.b, code, 1)
        self.job()                                                            # the end doesn't wait
        text = self.shown()["caption"]
        self.assertIn("🏆 <b>&lt;lab 751&gt;</b> برد!", text)
        self.assertIn("اولین برد امروز", text)
        self.assertEqual(self.shown()["inline_message_id"], "card")
        self.assertLess(len(text), 1024)

    def test_a_win_pays_like_spit_and_shares_its_limits(self):
        from game import spitgame
        prizes = []
        for i in range(4):
            code = contests.manage(self.a, "create", game="orbit")["match"]["code"]
            contests.manage(self.b, "join", code)
            self.play(self.a, code, 3)
            self.assertEqual(self.play(self.b, code, 1)["prize"], None)
            mine = contests.lobby(self.a, code)["match"]
            self.assertEqual(mine["result"], "win")
            prizes.append(mine["prize"]["nth"])
            contests.settle(SkillContest.objects.get(code=code).pk)           # never twice
        self.assertEqual(prizes, [1, 2, 3, 4])
        self.assertEqual(spitgame.wins_today(self.a), 4)
        self.assertEqual(spitgame.prizes_paid(self.a), 3)
        self.assertEqual(spitgame.week_table(), [(self.a.pk, 3)])             # 3 a day over one rival
        self.assertEqual(spitgame.wins_today(self.b), 0)
        self.assertEqual(spitgame.tick(), [])

    def test_no_prize_for_a_rival_who_did_not_play_or_a_shared_first_place(self):
        from game import spitgame
        for hits in (None, 3):
            code = contests.manage(self.a, "create", game="orbit")["match"]["code"]
            contests.manage(self.b, "join", code)
            self.play(self.a, code, 3)
            m = self.play(self.b, code, hits) if hits else contests.manage(self.b, "finish", code)["match"]
            self.assertTrue(m["result"])
            self.assertIsNone(contests.lobby(self.a, code)["match"]["prize"])
        self.assertEqual(spitgame.prizes_paid(self.a), 0)

    def test_newcomer_bonus_is_paid_once_for_both(self):
        User.objects.filter(pk=self.a.pk).update(started_at=timezone.now()-timedelta(days=30),
                                                 created_at=timezone.now()-timedelta(days=30))
        before = {u.pk: User.objects.get(pk=u.pk).diamonds for u in (self.a, self.b)}
        for i in range(2):
            code = contests.manage(self.a, "create", game="orbit")["match"]["code"]
            contests.manage(self.b, "join", code)
            self.play(self.a, code, 3)
            m = self.play(self.b, code, 1)
            self.assertEqual(m["newbie"], dict(n=50, guest=True) if not i else None)
        for user in (self.a, self.b):
            self.assertEqual(User.objects.get(pk=user.pk).diamonds, before[user.pk]+50)

    def test_the_clock_ends_a_room_without_anybody_looking(self):
        code = contests.manage(self.a, "create", game="orbit", capacity=10)["match"]["code"]
        contests.manage(self.b, "join", code)
        self.play(self.a, code, 3)
        contests.step(self.b, code, 0)
        room = SkillContest.objects.get(code=code)
        entry = room.entries.get(user=self.b)
        entry.run.update(started=entry.run["started"]-200000, wave=1)
        entry.save()
        SkillContest.objects.filter(pk=room.pk).update(deadline=timezone.now()-timedelta(seconds=1))
        contests.tick()                          # his 2 minutes are over, the table still waits
        room.refresh_from_db()
        self.assertFalse(room.done)
        self.assertTrue(room.entries.get(user=self.b).run["done"])
        self.assertLess(room.deadline, timezone.now()+timedelta(minutes=31))
        SkillContest.objects.filter(pk=room.pk).update(
            deadline=timezone.now(), expires=timezone.now()+contests.LIFETIME-timedelta(minutes=31))
        contests.tick()
        room.refresh_from_db()
        self.assertTrue(room.done)
        self.assertEqual(room.prize["win"], self.a.pk)

    def test_a_cancelled_or_forgotten_card_says_it_is_closed(self):
        self.tap(self.a, self.invitation()[0])
        contests.manage(self.a, "cancel", SkillContest.objects.get().code)
        self.job()
        self.assertIn("بسته شد", self.shown()["caption"])
        self.assertIn("قدیمی", self.tap(self.b, self.invitation()[0]).args[0])

    def test_a_shared_room_gets_its_table_too(self):
        code = contests.manage(self.a, "create", game="orbit")["match"]["code"]
        self.tap(self.b, f"spit:rj:{code}", card="chat")
        room = SkillContest.objects.get()
        self.assertEqual((room.card_id, room.entries.count()), ("chat", 2))
        self.assertIn("همه اومدن", self.shown()["caption"])

    def test_ten_long_names_fit_in_a_caption(self):
        from bot.handlers import trials
        room = contests.create(self.a, "orbit", 10)
        for i in range(9):
            user = User.objects.create(id=900+i, lab_name="آزمایشگاه خیلی خیلی بلند"+str(i)*20)
            room.entries.create(user=user, run=dict(wave=120, lives=3, score=98765, started=contests._now()))
        text, _ = trials.room_card(room)
        import re
        plain = re.sub(r"<[^>]+>", "", text)        # Telegram counts the text without its tags
        self.assertLess(len(plain), 1024)
        self.assertEqual(plain.count("موج 121"), 9)

    def test_a_dead_card_is_left_alone(self):
        from telegram.error import BadRequest
        self.tap(self.a, self.invitation()[0])
        contests.manage(self.b, "join", SkillContest.objects.get().code)
        from bot.handlers import trials
        trials._drawn_at.clear()
        self.bot.edit_message_caption.side_effect = BadRequest("message to edit not found")
        self.job()
        count = self.bot.edit_message_caption.call_count
        trials._drawn_at.clear()
        self.job()
        self.assertEqual(self.bot.edit_message_caption.call_count, count)


def trials_invite(user):
    from bot.handlers import trials
    return trials.invite(user, "orbit")[1]

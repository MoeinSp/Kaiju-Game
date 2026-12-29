"""Live messages, the newcomer's gifts, five-second timers, the first chest and the starter's wheel (owner 2026-12-24)."""

import asyncio
import datetime
import json
import zlib
import re
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

from asgiref.sync import sync_to_async
from django.apps import apps
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bio_lab.models import ArenaChest, Building, Creature, DailyActionLog, Equipment, User
from bot import focus, live, widgets
from bot.handlers import lesson, wheel as bot_wheel
from game import arena_chests, buildings, constants, lessons, story, wheel
from game.creature import GameError


def at(title):
    return [q["title"] for q in story.STORY_QUESTS].index(title)


def kb(*pairs):
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d)] for t, d in pairs])


class Msg:
    """A message that remembers its edits; `on_edit(n)` runs in the middle of the n-th one."""

    chat_id, photo = 5, ()
    chat = SimpleNamespace(type="private")

    def __init__(self, message_id=1, on_edit=None):
        self.message_id, self.texts, self.on_edit = message_id, [], on_edit

    async def edit_text(self, text, **kw):
        if self.on_edit:
            await self.on_edit(len(self.texts))
        self.texts.append(text)


def tapped(message):
    return SimpleNamespace(callback_query=SimpleNamespace(message=message), effective_user=None)


class LiveTests(SimpleTestCase):
    def setUp(self):
        async def quick(_seconds):
            await real(0)
        real = asyncio.sleep
        self.enterContext(patch("bot.live.asyncio.sleep", quick))
        self.enterContext(patch("bot.live.premiumize_html", lambda t: t, create=True))
        self.enterContext(patch("game.emoji._load_glyph_map", return_value={}))
        live._sent.clear()

    def test_the_whole_show_once_then_one_frame(self):
        m, ctx = Msg(), SimpleNamespace(user_data={})
        asyncio.run(live.play(tapped(m), ctx, ["a", "b", "c"], key="hunt"))
        self.assertEqual(m.texts, ["a", "b", "c"])
        asyncio.run(live.play(tapped(m), ctx, ["a", "b", "c"], key="hunt"))
        self.assertEqual(m.texts, ["a", "b", "c", "c"])
        self.assertFalse(live._shows)

    def test_a_tap_ends_the_show_and_waits_for_the_frame_on_its_way(self):
        order = []

        async def slow(n):
            if n == 0:
                task = asyncio.get_running_loop().create_task(live.touched(tapped(m), None))
                task.add_done_callback(lambda _t: order.append("tap goes on"))
                for _ in range(5):
                    await asyncio.sleep(0)
                order.append("frame landed")
        m = Msg(on_edit=slow)

        async def run():
            done = await live.countdown(tapped(m), 60, lambda left: (str(left), None))
            await asyncio.sleep(0)
            return done
        self.assertFalse(asyncio.run(run()))
        self.assertEqual((len(m.texts), order), (1, ["frame landed", "tap goes on"]))

    def test_groups_and_a_busy_bot_get_the_result_at_once(self):
        m, ctx = Msg(), SimpleNamespace(user_data={})
        m.chat = SimpleNamespace(type="supergroup")
        asyncio.run(live.play(tapped(m), ctx, ["a"]))
        self.assertTrue(asyncio.run(live.countdown(tapped(m), 60, lambda left: ("x", None))))
        m.chat = SimpleNamespace(type="private")
        with patch.object(live, "PER_SECOND", 0):
            asyncio.run(live.play(tapped(m), ctx, ["a"]))
        self.assertEqual(m.texts, [])

    def test_the_last_frames_do_not_lie(self):
        frames = live.fight("هما", "ضحاک", 0, 60)
        self.assertEqual(len(frames), 3)
        labels = [f"p{i}" for i in range(12)]
        spin = live.wheel(labels, 4)
        self.assertIn("▫️ p4", spin[-1])   # the prize is the next one under the pointer
        self.assertNotIn("👉 <b>p4", "".join(spin))
        self.assertEqual((live.clock(5), live.clock(65), live.clock(3700)), ("0:05", "1:05", "1:01:40"))
        self.assertIn("<tg-time unix=", live.at(100))

    def test_the_pointer_skips_dead_ends(self):
        focus.turn_on(lessons.LESSONS["اولین جعبه‌ی آرنا"]["point"])
        try:
            out = focus.decorate(kb(("تأیید", "arena_chest_speedup_do:1"), ("انصراف", "arena_chest_detail:1")))
            self.assertNotIn(focus.MARK, str(out))
            focus.turn_on(lessons.LESSONS["اولین تجهیزات"]["point"])
            out = focus.decorate(kb(("سلاح (0)", "inv_cat:weapon:all:0"), ("غلاف (1)", "inv_cat:offhand:all:0")))
            self.assertEqual([r[0].text for r in out.inline_keyboard], ["سلاح (0)", "👈 غلاف (1)", "🏠 منوی اصلی"])
        finally:
            focus.turn_off()

    def test_the_prize_button_goes_on_top_once(self):
        out = lesson._with_prize(kb(("👈 حمله", "hunt_go:x:1"), ("بازگشت به آموزش", "step:card")))
        self.assertEqual([r[0].callback_data for r in out.inline_keyboard], ["step:card", "hunt_go:x:1"])
        self.assertEqual(out.inline_keyboard[1][0].text, "حمله")
        self.assertIsNone(lesson._with_prize(out))
        self.assertIsNone(lesson._with_prize(kb(("بزن بریم", "step:go"))))

    def test_widgets_fit_what_telegram_takes(self):
        for name, html in widgets.HTML.items():
            self.assertLessEqual(len(html.encode()), 32768, name)
            self.assertLessEqual(len(zlib.compress(html.encode(), 9)), 4096, name)
        packed = widgets._pack({"t": 1, "q": [["ساختمان " * 20, 5, 9]] * 5})
        self.assertLessEqual(len(packed.encode()), 1024)
        self.assertTrue(json.loads(packed)["q"])
        self.assertIn("widget_query", widgets.allowed_updates())


class NewcomerTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=9001, coins=50_000, story_step=at("اولین تجهیزات"))
        self.kaiju = Creature.objects.create(owner=self.u, name="هما", element="fire", is_active=True)

    def go(self, title):
        User.objects.filter(id=9001).update(story_step=at(title))
        self.u = User.objects.get(id=9001)
        return self.u

    def test_nobody_is_asked_to_wear_what_they_do_not_have(self):
        self.assertEqual([i.slot for i in story.ensure_gear(self.u)], ["weapon"])
        self.assertEqual(story.ensure_gear(self.u), [])
        self.assertEqual(story.gear_slots(self.u), ["weapon"])
        Equipment.objects.update(equipped_on=self.kaiju)
        res = story.claim_active_quest(self.u)   # the gift for the next step comes with the prize
        self.assertEqual([i.slot for i in res["claimed_quest"]["gear"]], ["armor"])
        self.u = User.objects.get(id=9001)
        self.assertEqual(story.gear_slots(self.u), ["armor"])
        for _ in range(9):   # melting the gifts is no way to make items
            Equipment.objects.all().delete()
            story.ensure_gear(self.u)
        self.assertEqual(DailyActionLog.objects.get(user=self.u, action="story_gear").count, 4)
        self.go("اتحاد")
        Equipment.objects.all().delete()
        self.assertEqual(story.ensure_gear(self.u), [])

    def test_a_twin_for_the_first_fusion_once(self):
        self.go("اولین ادغام")
        spare = Creature.objects.create(owner=self.u, name="تیشتر", element="water", is_active=False)
        twin, = story.ensure_pair(self.u)
        self.assertEqual((twin.name, twin.rarity, twin.star_level), (spare.name, "common", 1))
        self.assertEqual(story.ensure_pair(self.u), [])
        twin.delete()
        self.assertEqual(story.ensure_pair(self.u), [])

    def test_the_research_step_waits_for_the_hall(self):
        self.assertGreater(at("اولین پژوهش"), at("اتحاد"))
        mig = import_module("bio_lab.migrations.0189_story_research_last")
        for i, step in enumerate((22, 23, 24, 28, 29, 30)):
            User.objects.create(id=9100 + i, story_step=step)
        steps = lambda: list(User.objects.filter(id__gte=9100).order_by("id").values_list("story_step", flat=True))   # noqa: E731
        mig.forward(apps, None)
        self.assertEqual(steps(), [22, 23, 23, 27, 28, 30])
        self.assertEqual(at("اولین پژوهش"), mig.NEW)

    def test_the_second_level_stands_in_seconds(self):
        for kind in constants.BUILDING_LABELS:
            b = Building(owner=self.u, building_type=kind, level=1)
            if kind not in constants.BUILDING_UPGRADE_MINUTES_BY_TYPE:
                self.assertEqual(buildings.upgrade_seconds(b), 5, kind)
            b.level = 3 if kind == constants.MAIN_BUILDING else 2   # the hall is quick up to level 3
            self.assertGreater(buildings.upgrade_seconds(b), 600, kind)

    def chest(self, slot, **more):
        return ArenaChest.objects.create(user=self.u, slot=slot, chest_type="golden", cup_at_drop=0, **more)

    def test_the_first_chest_is_quick_and_free_the_second_is_not(self):
        self.go("اولین جعبه‌ی آرنا")
        first, second = self.chest(1), self.chest(2)
        self.assertEqual((arena_chests.seconds_until_ready(first, user=self.u), arena_chests.speedup_diamond_cost(first, user=self.u)), (5, 0))
        diamonds = self.u.diamonds
        arena_chests.speedup_with_diamonds(self.u, first.id)
        arena_chests.open_chest(self.u, first.id)
        self.u = User.objects.get(id=9001)
        self.assertLessEqual(diamonds, self.u.diamonds)
        self.assertGreater(arena_chests.seconds_until_ready(second, user=self.u), 3600)
        self.assertGreater(arena_chests.speedup_diamond_cost(second, user=self.u), 0)
        with self.assertRaises(GameError):
            User.objects.filter(id=9001).update(diamonds=0)
            arena_chests.speedup_with_diamonds(User.objects.get(id=9001), second.id)

    def test_an_old_player_pays_as_before(self):
        self.go("اتحاد")
        self.assertGreater(arena_chests.speedup_diamond_cost(self.chest(1), user=self.u), 0)

    def test_the_starters_wheel_has_only_familiar_things(self):
        self.go("گردونه‌ی روزانه")
        now = timezone.now()
        User.objects.filter(id=9001).update(created_at=now, started_at=now)
        self.u = User.objects.get(id=9001)
        v = wheel.view(self.u)
        kinds = {s["kind"] for s in v["daily"]["slices"]}
        self.assertEqual(kinds, {"coins", "dna", "food", "diamonds", "speedup", "creature", "jackpot"})
        self.assertEqual(sum(s["weight"] for s in v["daily"]["slices"]), 100)
        self.assertLessEqual(max(s["amount"] for s in v["daily"]["slices"] if s["kind"] == "coins"), 10_000)
        self.assertTrue(v["gold_hidden"])
        text, keyboard = bot_wheel._render(v, None)
        self.assertNotIn("%", text)
        self.assertNotIn("طلایی", text + str([b.text for r in keyboard.inline_keyboard for b in r]))
        for i in range(12):
            DailyActionLog.objects.all().delete()
            with patch("game.wheel.random.choices", side_effect=lambda pop, weights=None, k=1, i=i: [pop[i] if len(pop) == 12 else pop[0]]):
                prize = wheel.spin(self.u)
            if prize["kind"] != "creature":   # that one is named after the kaiju it gave
                self.assertEqual(prize["label"], v["daily"]["slices"][i]["label"])
            self.assertEqual(prize["index"], i)
            self.assertIn(prize["label"], bot_wheel._render(wheel.view(self.u), prize)[0])
        User.objects.filter(id=9001).update(created_at=now - datetime.timedelta(days=30), started_at=now - datetime.timedelta(days=30), story_step=30)
        v = wheel.view(User.objects.get(id=9001))
        self.assertFalse(v["gold_hidden"])
        text = bot_wheel._render(v, None)[0]
        self.assertIn("طلایی", text)
        self.assertNotIn("%", text)

    def test_the_mini_app_never_gets_the_odds(self):
        from telgame_site.mini.api import daily
        v = daily._wheel_view(self.u)
        self.assertFalse({"pct", "weight"} & {k for w in ("daily", "gold") for s in v[w]["slices"] for k in s})

    def test_the_live_base_runs_without_asking_again(self):
        state = {"t": 1000, "c": 50, "p": [["g", 90, 100, 3600]], "e": [5, 30, 60, 600], "q": [["تالار <مِهر>", 65, 100]]}
        first, later = widgets.base_text(state, 1000), widgets.base_text(state, 1061)
        self.assertIn("90/100", first)
        self.assertIn("1:05", first)
        self.assertIn("&lt;", first)
        self.assertIn("100/100", later)
        self.assertIn("پر شد", later)
        self.assertIn("6/30", later)
        self.assertIn("آماده‌ست", widgets.base_text(state, 1066))
        self.assertNotIn("base:widget", str(widgets.base_keyboard(state)))   # Telegram has not opened widgets to us yet

    def test_the_live_base_counts_and_collects(self):
        Building.objects.create(owner=self.u, building_type="gold_collector", level=1,
                                last_collected_at=timezone.now() - datetime.timedelta(hours=2))
        tg = SimpleNamespace(id=9001, username="a", first_name="ا")
        state = json.loads(widgets._state_sync(tg))
        (kind, pending, cap, rate), = state["p"]
        self.assertTrue(kind == "g" and 0 < pending <= cap and rate > 0)
        after = json.loads(widgets._state_sync(tg, True))
        self.assertIn(f"+{pending:,}", after["o"])
        self.assertEqual(after["c"], 50_000 + pending)
        self.assertEqual(after["p"][0][1], 0)

    def test_every_lesson_screen_leads_home(self):
        focus.turn_on((r"^bld_pick:",))
        try:
            for keyboard, rows in ((kb(("شکار دوباره", "hunt_next")), 2), (kb(("بازگشت به نبرد", "menu:hub_battle")), 1),
                                   (kb(("بازگشت", "menu:me")), 1)):
                out = focus.decorate(keyboard)
                homes = [b for row in out.inline_keyboard for b in row if b.callback_data == "menu:me"]
                self.assertEqual(len(homes), 1)
                self.assertIn("منوی اصلی", homes[0].text)
                self.assertEqual(len(out.inline_keyboard), rows)
        finally:
            focus.turn_off()

    def test_a_paid_step_shows_the_short_main_menu(self):
        now = timezone.now()
        User.objects.filter(id=9001).update(created_at=now, started_at=now, xp_capsules={"small": 3})
        self.go("اولین غذا")
        DailyActionLog.objects.create(user=self.u, action="feed", day="2026-12-24", count=1)
        state = lesson._advance_sync(SimpleNamespace(id=9001, username="a", first_name="ا"))
        self.assertTrue(state["claimed"])
        _, _, keyboard = lesson.praise(state)
        data = [b.callback_data for row in keyboard.inline_keyboard for b in row if b.callback_data]
        self.assertEqual(data[0], "step:go")
        self.assertIn("menu:guide", data)
        self.assertNotIn("menu:tournament", data)
        self.assertLess(len(data), 10)

    def test_four_chapters_in_a_row(self):
        numbers = [q["chapter"] for q in story.STORY_QUESTS]
        self.assertEqual(numbers, sorted(numbers))
        self.assertEqual(set(numbers), set(story.CHAPTERS))
        self.assertEqual([numbers.count(n) for n in (1, 2, 3, 4)], [9, 8, 6, 7])
        self.assertEqual(numbers.index(3), constants.GUIDED_UNTIL_STEP)   # everything is open after chapter 2
        self.assertEqual(numbers.index(2), lessons.UNLOCK["arena"])        # the main sections after chapter 1

    def _new(self):
        now = timezone.now()
        User.objects.filter(id=9001).update(created_at=now, started_at=now)

    def test_a_chapter_ends_with_a_choice(self):
        self._new()
        self.go("تالار مِهر سطح ۲")
        Building.objects.update_or_create(owner=self.u, building_type=constants.MAIN_BUILDING, defaults={"level": 2})
        state = lesson._advance_sync(SimpleNamespace(id=9001, username="a", first_name="ا"))
        self.assertEqual(state["ended"], 1)
        text, _, keyboard = lesson.praise(state)
        self.assertIn("فصل 1 تموم شد", text)
        self.assertLess(len(re.sub(r"<[^>]+>", "", text)), 1000)   # a photo caption
        self.assertEqual([b.callback_data for row in keyboard.inline_keyboard for b in row], ["step:card", "menu:me"])
        self.assertIn("شروع فصل 2", keyboard.inline_keyboard[0][0].text)

    def test_the_next_chapter_waits_on_top_of_the_main_menu(self):
        from bot.handlers import private

        self._new()
        self.go("گردونه‌ی روزانه")
        quest = story.get_active_quest(self.u)
        self.assertIn("آماده‌ست", private.story_quest_card_text(quest))
        keyboard = private.creature_keyboard(quest)
        self.assertIn("شروع فصل 2", keyboard.inline_keyboard[0][0].text)
        self.assertLessEqual(len(keyboard.inline_keyboard), 8)
        data = str(keyboard)
        for hub in ("hub_battle", "hub_creature", "hub_base", "hub_shop", "hub_city"):
            self.assertIn(f"menu:{hub}", data)
        self.go("اولین اعزام")
        self.assertIn("قدم بعدی", private.creature_keyboard(story.get_active_quest(self.u)).inline_keyboard[0][0].text)

    def test_the_main_menu_says_that_the_chapter_is_over(self):
        from bot.handlers import private

        self._new()
        self.go("تالار مِهر سطح ۲")
        Building.objects.update_or_create(owner=self.u, building_type=constants.MAIN_BUILDING, defaults={"level": 2})
        self.assertIn("فصل 1 تموم شد", private._story_auto_claim(self.u))

    def test_free_players_get_everything_at_lab_seven(self):
        from game import lab

        self._new()
        self.go("گردونه‌ی روزانه")
        self.assertEqual(story.bot_guided_step(self.u), 9)
        self.u.lab_xp = lab.xp_for_level(constants.GUIDED_UNTIL_LAB)
        self.assertIsNone(story.bot_guided_step(self.u))

    def test_whoever_was_in_the_middle_is_told_once_where_they_are(self):
        news = import_module("bio_lab.migrations.0190_story_chapters_news")
        self.assertEqual((news.KEY, news.TOTAL), (story.NEWS_KEY, len(story.STORY_QUESTS)))
        self.go("اولین اعزام")
        User.objects.filter(id=9001).update(coach_seen=["tour_bot"])
        User.objects.create(id=9050, story_step=30)
        news.forward(apps, None)
        news.forward(apps, None)
        self.assertEqual(User.objects.get(id=9050).coach_seen, [])
        u = User.objects.get(id=9001)
        self.assertEqual(u.coach_seen, ["tour_bot", news.KEY])
        self.assertIn("فصل 2: آموزش متوسط</b>، قدم 3 از 8", story.chapters_news(u))
        u = User.objects.get(id=9001)
        self.assertEqual((u.coach_seen, story.chapters_news(u)), (["tour_bot"], ""))

    def test_a_stronger_guardian_leads_to_the_upgrade(self):
        self.go("طبقه‌ی ۵ برج موگن")
        Creature.objects.filter(owner_id=9001).delete()
        c = Creature.objects.create(owner=self.u, name="الف", element="fire", is_active=True)
        User.objects.filter(id=9001).update(mugen_tower_floor=4, coins=50000)
        quest = story.get_active_quest(User.objects.get(id=9001))
        self.assertEqual((quest["blocked"], quest["cta_callback"]), ("power", "menu:upgrade"))
        self.assertIn(r"^lab:up_fangs:", quest["point"])
        User.objects.filter(id=9001).update(coins=0)
        self.assertEqual(story.get_active_quest(User.objects.get(id=9001))["point"], ())
        Creature.objects.filter(id=c.id).update(fangs_lvl=40, level=20)
        self.assertNotIn("blocked", story.get_active_quest(User.objects.get(id=9001)))

    def test_the_twin_is_never_of_a_busy_kaiju(self):
        from bio_lab.models import DispatchMission

        self.go("اولین ادغام")
        Creature.objects.filter(owner_id=9001).delete()
        away = Creature.objects.create(owner=self.u, name="الف", element="fire")
        DispatchMission.objects.create(owner=self.u, creature=away, status=DispatchMission.ACTIVE, offer_day="2026-12-24", offer_idx=0, hours=2,
                                       finishes_at=timezone.now() + datetime.timedelta(hours=2))
        given = story.ensure_pair(self.u)
        self.assertEqual(len(given), 2)
        self.assertNotIn(away.name, [c.name for c in given])

    def test_a_busy_pair_is_explained(self):
        from bio_lab.models import DispatchMission

        self.go("اولین ادغام")
        Creature.objects.filter(owner_id=9001).delete()
        Building.objects.update_or_create(owner=self.u, building_type="fusion_lab", defaults={"level": 2})
        Building.objects.update_or_create(owner=self.u, building_type=constants.MAIN_BUILDING, defaults={"level": 3})
        self.assertEqual(story.get_active_quest(self.u)["cta_callback"], "menu:biocrate")
        a, _ = (Creature.objects.create(owner=self.u, name="الف", element="fire", is_active=False) for _ in range(2))
        self.assertNotIn("blocked", story.get_active_quest(self.u))
        DispatchMission.objects.create(owner=self.u, creature=a, status=DispatchMission.ACTIVE, offer_day="2026-12-24", offer_idx=0, hours=2,
                                       finishes_at=timezone.now() + datetime.timedelta(hours=2))
        self.assertEqual(story.get_active_quest(self.u)["cta_callback"], "menu:dispatch")
        self.assertEqual(len(story.ensure_pair(self.u)), 1)   # their only pair is busy: they get a twin after all
        self.assertNotIn("blocked", story.get_active_quest(self.u))

    def test_the_arrow_leads_to_the_building_of_the_busy_one(self):
        from bio_lab.models import CreatureAssignment

        self.go("اولین ادغام")
        Creature.objects.filter(owner_id=9001).delete()
        Building.objects.update_or_create(owner=self.u, building_type="fusion_lab", defaults={"level": 2})
        Building.objects.update_or_create(owner=self.u, building_type=constants.MAIN_BUILDING, defaults={"level": 3})
        mine, _ = Building.objects.get_or_create(owner=self.u, building_type="gold_collector", defaults={"level": 1})
        a, _ = (Creature.objects.create(owner=self.u, name="الف", element="fire", is_active=False) for _ in range(2))
        CreatureAssignment.objects.create(creature=a, building=mine)
        quest = story.get_active_quest(self.u)
        self.assertEqual(quest["cta_callback"], "menu:buildings")
        label = constants.BUILDING_LABELS["gold_collector"].split(" ", 1)[-1]
        self.assertIn((r"^bld_pick:", f"{label} —"), quest["point"])

    def test_a_high_level_without_food_is_free_play(self):
        self.go("کایجو سطح ۱۰")
        User.objects.filter(id=9001).update(xp_capsules={})
        self.assertTrue(lesson._free_play(story.get_active_quest(User.objects.get(id=9001))["blocked"]))
        self.go("کایجو سطح ۳")
        User.objects.filter(id=9001).update(xp_capsules={})
        self.assertFalse(lesson._free_play(story.get_active_quest(User.objects.get(id=9001))["blocked"]))

    def test_waiting_for_the_lab_is_free_play(self):
        self.go("تالار مِهر سطح ۳")
        Building.objects.create(owner=self.u, building_type=constants.MAIN_BUILDING, level=2)
        self.assertTrue(story.get_active_quest(self.u)["blocked"].startswith("lab:"))

    def test_the_cup_is_hidden_below_lab_ten(self):
        from bot.handlers import private, tournament as screen
        from game import lab, tournament

        with patch("game.tournament.registration_open", return_value=True):
            self.assertFalse(tournament.open_for(self.u))
            with self.assertRaises(GameError):
                tournament.register(self.u)
            text, keyboard = screen._render(tournament.panel_state(self.u))
            self.assertIn("سطح <code>10</code>", text)
            self.assertNotIn("tour:join", str(keyboard))
            self.assertNotIn("menu:tournament", str(private._hub_keyboard("hub_battle", cup=False)[1]))
            self.assertIn("menu:tournament", str(private._hub_keyboard("hub_battle", cup=True)[1]))
            User.objects.filter(id=9001).update(lab_xp=lab.xp_for_level(10))
            self.u = User.objects.get(id=9001)
            tournament.register(self.u)
            User.objects.filter(id=9001).update(lab_xp=0)
            self.assertTrue(tournament.open_for(User.objects.get(id=9001)))   # already in: never locked out

    def test_no_step_leads_to_a_refusal(self):
        self.go("تالار مِهر سطح ۳")
        hall = Building.objects.create(owner=self.u, building_type=constants.MAIN_BUILDING, level=2)
        quest = story.get_active_quest(self.u)
        self.assertEqual(quest["cta_callback"], "menu:hunt")
        self.assertIn("آزمایشگاه سطح 5", quest["desc"])
        self.assertIn("آزاد بازی کن", lesson._how(quest))
        self.go("اولین آهنگری")
        self.assertEqual(story.get_active_quest(self.u)["blocked"], "lab:5")   # the smithy waits for the hall
        self.go("اولین ادغام")
        quest = story.get_active_quest(self.u)
        self.assertEqual((quest["blocked"], quest["cta_callback"]), ("build:fusion_lab", "menu:buildings"))
        Building.objects.create(owner=self.u, building_type="fusion_lab", level=2)
        story.ensure_pair(self.u)
        self.assertNotIn("blocked", story.get_active_quest(self.u))
        self.go("کایجو سطح ۱۰")
        self.assertEqual(story.get_active_quest(self.u)["cta_callback"], "menu:hunt")   # nothing to feed it with
        User.objects.filter(id=9001).update(xp_capsules={"small": 2})
        self.go("کایجو سطح ۱۰")
        self.assertEqual(story.get_active_quest(self.u)["cta_callback"], "menu:upgrade")
        self.go("تالار مِهر سطح ۳")
        with patch("game.lab.lab_level", return_value=7):
            quest = story.get_active_quest(self.u)
            self.assertEqual(quest["cta_callback"], "menu:buildings")
            self.assertNotIn("how", quest)
        self.assertEqual(hall.level, 2)

    async def test_a_widget_query_marks_the_app_and_is_answered(self):
        calls = []

        class Bot:
            async def do_api_request(self, method, api_kwargs=None, return_type=None):
                calls.append((method, api_kwargs))
        ctx = SimpleNamespace(bot=Bot())

        async def direct(fn, *a):
            return await sync_to_async(fn)(*a)
        up = SimpleNamespace(api_kwargs={"widget_query": {"id": "7", "data": "hi", "message_id": 3, "chat": {"id": 9001},
                                                          "from": {"id": 9001, "is_bot": False, "first_name": "ا"}}})
        with patch("bot.widgets.run_db", direct):
            await widgets.on_query(up, ctx)
        self.assertEqual([c[0] for c in calls], ["answerWidgetQuery"])
        self.assertIn('"p":', calls[0][1]["data"])
        player = await User.objects.aget(id=9001)
        self.assertFalse(widgets.supported(player))   # off until Telegram opens them
        with patch.object(widgets, "ENABLED", True):
            self.assertTrue(widgets.supported(player))

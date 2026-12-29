"""«قدم بعدی» as a lesson, the newcomer's growing menu and the complete reset (owner 2026-12-23)."""

import datetime
import json
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bio_lab.models import Alliance, Creature, User
from bot import focus
from bot.handlers import lesson, private
from game import constants, lessons, moderation, story


def buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


def actions(markup):
    return {b.callback_data for b in buttons(markup) if b.callback_data}


class ContentTests(SimpleTestCase):
    def test_every_step_leads_to_a_screen_and_has_a_lesson(self):
        for q in story.STORY_QUESTS:
            kind, _, action = q["cta_callback"].partition(":")
            if kind == "menu":   # «اولین غذا» pointed at a screen that did not exist
                self.assertIn(action, private._MENU_ACTIONS, q["title"])
            self.assertIn(q["title"], lessons.LESSONS)
        self.assertEqual(set(lessons.LESSONS), {q["title"] for q in story.STORY_QUESTS})
        self.assertEqual(lessons.ALL_OPEN, constants.GUIDED_UNTIL_STEP)

    def test_a_mine_is_built_before_it_is_harvested(self):
        titles = [q["title"] for q in story.STORY_QUESTS]
        self.assertLess(titles.index("جمع‌کننده‌ی طلا"), titles.index("اولین برداشت"))

    def test_each_step_finds_its_section_open(self):
        for i, q in enumerate(story.STORY_QUESTS[2:lessons.ALL_OPEN], 2):
            action = q["cta_callback"].partition(":")[2]
            if action != "feed":   # part of «ارتقا»
                self.assertTrue(lessons.is_open(action, i), q["title"])

    def test_teaching_mode_marks_one_button_and_turns_the_hub_back(self):
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("حمله", callback_data="hunt_go:weak:1"), InlineKeyboardButton("نبرد", callback_data="menu:hub_battle")],
            [InlineKeyboardButton("بازگشت به نبرد", callback_data="menu:hub_battle")]])
        self.assertIs(focus.decorate(kb), kb)
        focus.turn_on(lessons.LESSONS["اولین شکار"]["point"])
        try:
            out = buttons(focus.decorate(kb))
        finally:
            focus.turn_off()
        self.assertEqual([b.text for b in out], ["👈 حمله", "نبرد", "بازگشت به آموزش", "🏠 منوی اصلی"])
        self.assertEqual([b.callback_data for b in out], ["hunt_go:weak:1", "menu:hub_battle", "step:card", "menu:me"])


class NewcomerTests(TestCase):
    def setUp(self):
        self.tg = SimpleNamespace(id=5001, username="newbie", first_name="نو")
        self.user = User.objects.create(id=5001, username="newbie", first_name="نو", lab_name="قدیمی", coins=99,
                                        story_step=20, onboarding_completed=True, coach_seen=["tour_bot"])

    def guided(self, step):
        User.objects.filter(id=5001).update(
            story_step=step, created_at=timezone.make_aware(datetime.datetime(*constants.BOT_GUIDED_SINCE)))
        return User.objects.get(id=5001)

    def test_reset_is_a_real_first_start(self):
        ally = Alliance.objects.create(name="ض", leader=self.user)
        heir = User.objects.create(id=5002, alliance=ally)
        User.objects.filter(id=5001).update(alliance=ally)
        moderation.reset_user("5001")
        u = User.objects.get(id=5001)
        self.assertIsNone(u.lab_name)
        self.assertEqual((u.story_step, u.onboarding_completed, u.coach_seen, u.newbie_eligible), (0, False, [], True))
        self.assertFalse(Creature.objects.filter(owner=u).exists())
        ally.refresh_from_db()
        self.assertEqual(ally.leader_id, heir.id)
        self.assertTrue(private.prepare_first_hatch(self.tg))   # /start shows the egg

    def test_menu_grows_with_the_steps(self):
        self.guided(2)
        first = actions(private.creature_keyboard(story.get_active_quest(User.objects.get(id=5001))))
        self.assertIn("step:card", first)
        self.assertIn("menu:hunt", first)
        self.assertFalse(first & {"menu:hub_shop", "menu:hub_city", "menu:hub_base", "menu:today", "menu:buildings"})
        self.guided(9)
        later = actions(private.creature_keyboard(story.get_active_quest(User.objects.get(id=5001))))
        self.assertTrue({"menu:hub_shop", "menu:hub_base", "menu:today"} <= later)

    def test_old_players_and_show_all_keep_the_full_menu(self):
        full = {"menu:hub_battle", "menu:hub_creature", "menu:hub_base", "menu:hub_shop", "menu:hub_city"}
        u = self.guided(3)
        User.objects.filter(id=5001).update(created_at=u.created_at - datetime.timedelta(days=1))
        self.assertTrue(full <= actions(private.creature_keyboard(story.get_active_quest(User.objects.get(id=5001)))))
        self.guided(3)
        lesson._open_all_sync(self.tg)
        u = User.objects.get(id=5001)
        self.assertEqual(u.coach_seen, ["tour_bot", story.SHOW_ALL_KEY])
        self.assertTrue(full <= actions(private.creature_keyboard(story.get_active_quest(u))))

    def test_feeding_pays_once_and_praises(self):
        moderation.reset_user("5001")
        private._onboarding_hatch_sync(self.tg)
        private._onboarding_hunt_sync(self.tg)
        private._onboarding_upgrade_sync(self.tg)   # the button says «بهش غذا بده»: the mice are eaten here
        state = lesson._advance_sync(self.tg)
        self.assertEqual([q["title"] for q in state["claimed"]], ["اولین غذا", "کایجو سطح ۲", "تالار مِهر"])
        self.assertEqual(state["quest"]["title"], "جمع‌کننده‌ی طلا")
        text, _, keyboard = lesson.praise(state)
        self.assertIn("آفرین", text)
        coins = sum(q["reward"].get("coins", 0) for q in state["claimed"])
        self.assertIn(f"{coins:,}", text)   # one sum, not a list
        self.assertEqual(text.count("🎁"), 1)
        self.assertIn("step:go", actions(keyboard))
        json.dumps(keyboard.to_dict())
        self.assertEqual(lesson._advance_sync(self.tg)["claimed"], [])

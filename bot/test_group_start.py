"""Newcomers who start in a group, the raid card, and the story's new order (owner 2026-12-29)."""

import datetime
from importlib import import_module
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from bio_lab.models import Alliance, Building, Creature, DailyActionLog, RaidBoss, User
from bot import gates
from bot.handlers import group, group_start, lesson, private
from game import constants, lab, newbie, story


def data(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


class WordTests(SimpleTestCase):
    def test_only_words_that_need_a_kaiju_show_the_egg(self):
        for word in ("شکار", "شروع", "تسخیر", "محافظ", "ارتقا", "بانک"):
            self.assertTrue(group_start.is_play_word(word), word)
        for word in ("راهنما", "تف‌بازی", "سلام بچه‌ها", "جدول"):
            self.assertFalse(group_start.is_play_word(word), word)

    def test_the_way_back(self):
        url = group_start.private_url(SimpleNamespace(id=-1001234), 77)
        self.assertTrue(url.endswith("?start=g_1234_77"))
        self.assertEqual(group_start.link_from("g_1234_77"), "https://t.me/c/1234/77")
        self.assertEqual(group_start.link_from("g_0_77"), "")   # an ordinary group has no links
        self.assertIsNone(group_start.link_from("ref_55"))

    def test_the_new_buttons_may_be_pressed_in_a_group(self):
        for d in ("gegg:0", "gegg:55", "raidswap:5", "raidswap:5:9", "gseat:take"):
            self.assertTrue(gates.is_shared_callback(d), d)


class GroupStartTests(TestCase):
    def setUp(self):
        self.tg = SimpleNamespace(id=7001, username="gr", first_name="گروهی")
        self.chat = SimpleNamespace(id=-1001234, title="g")
        group_start._HAVE.clear()

    def test_hatch_hunt_feed_then_the_private_chat(self):
        self.assertTrue(group_start.has_no_kaiju(self.tg))
        born = group_start._hatch_sync(self.tg)
        self.assertTrue(born["name"] and born["power"] > 0 and born["prize"])
        self.assertIsNone(group_start._hatch_sync(self.tg))   # one egg each
        self.assertFalse(group_start.has_no_kaiju(self.tg))
        self.assertTrue(group_start.fight_waits(User.objects.get(id=7001)))
        # the first hunt
        from game.daily import record_action
        record_action(User.objects.get(id=7001), "hunt")
        self.assertFalse(group_start.fight_waits(User.objects.get(id=7001)))
        state = lesson._advance_sync(self.tg)
        text, keyboard, over = group_start._step_card(state, "x", self.chat, 5)
        self.assertEqual((len(state["helpers"]), over), (2, False))
        self.assertIn("قدم 2 از 3", text)
        record_action(User.objects.get(id=7001), "feed")
        state = lesson._advance_sync(self.tg)
        text, keyboard, over = group_start._step_card(state, "x", self.chat, 5)
        self.assertTrue(over)
        self.assertIn("قدم 3 از 3", text)
        self.assertEqual(Creature.objects.filter(owner_id=7001).count(), 3)

    def test_the_private_start_gives_the_first_fight_that_waits(self):
        group_start._hatch_sync(self.tg)
        user = private._start_sync(self.tg)[0]
        self.assertTrue(user._first_fight)
        self.assertFalse(User.objects.get(id=7001).onboarding_completed)
        self.assertIsNotNone(private.waiting_fighter(self.tg))
        self.assertEqual(len(private._onboarding_hunt_sync(self.tg)[2]["helpers"]), 2)

    def test_the_egg_that_was_not_broken_is_mentioned_twice_at_most(self):
        private.prepare_first_hatch(self.tg)
        ago = lambda **k: User.objects.filter(id=7001).update(started_gate=True, created_at=timezone.now() - datetime.timedelta(**k))  # noqa: E731
        hours, newbie.REMIND_HOURS = newbie.REMIND_HOURS, (0, 24)
        try:
            ago(minutes=30)
            self.assertEqual(newbie.collect_eggs(), [])
            ago(hours=2)
            self.assertEqual([(r[0], r[2]) for r in newbie.collect_eggs()], [(7001, "egg")])
            self.assertEqual(newbie.collect_eggs(), [])   # not again today
            DailyActionLog.objects.filter(user_id=7001, action="egg_nudge").update(day="2026-01-01")
            self.assertEqual(len(newbie.collect_eggs()), 1)
            DailyActionLog.objects.filter(user_id=7001, action="egg_nudge").exclude(day="2026-01-01").update(day="2026-01-02")
            self.assertEqual(newbie.collect_eggs(), [])
            DailyActionLog.objects.filter(user_id=7001).delete()
            group_start._hatch_sync(self.tg)
            self.assertEqual(newbie.collect_eggs(), [])
        finally:
            newbie.REMIND_HOURS = hours


class RaidCardTests(TestCase):
    def test_the_boss_element_and_the_swap(self):
        tg, chat = SimpleNamespace(id=7101, username="r", first_name="ر"), SimpleNamespace(id=-100777, title="g", type="supergroup")
        user = User.objects.create(id=7101, lab_name="رید")
        alliance = Alliance.objects.create(name="یاران", leader=user)
        User.objects.filter(id=7101).update(alliance=alliance)
        group.get_or_create_group(chat)
        type(alliance).objects.filter(id=alliance.id).update(home_group_id=chat.id)
        weak, best = "fire", next(e for e in constants.ELEMENTS if constants.element_multiplier(e, "fire") > 1)
        mine = Creature.objects.create(owner=user, name="یک", element=weak, rarity="rare", is_active=True, base_hp=100, base_atk=100, base_def=100, base_spd=100)
        other = Creature.objects.create(owner=user, name="دو", element=best, rarity="rare", base_hp=100, base_atk=100, base_def=100, base_spd=100)
        fields = {f.name for f in RaidBoss._meta.fields}
        extra = {"ends_at": timezone.now() + datetime.timedelta(hours=5)} if "ends_at" in fields else {}
        RaidBoss.objects.create(alliance=alliance, name="باس", level=3, element="fire", max_hp=1000, current_hp=600, **extra)
        text, keyboard = group._raid_card(group._raid_card_sync(chat, tg), 7101)
        self.assertIn(constants.element_label("fire"), text)
        self.assertIn(constants.element_label(best), text)   # what would be better
        self.assertEqual(data(keyboard), ["raidatk:7101", "raidswap:7101"])
        _, rows = group._raid_swap_sync(tg)
        self.assertEqual([c.id for c, *_ in rows], [other.id, mine.id])   # the same power: the element decides
        text, _ = group._raid_card(group._raid_card_sync(chat, tg, other.id), 7101)
        self.assertIn("برتری عنصری داری", text)
        self.assertTrue(Creature.objects.get(id=other.id).is_active)


class OrderTests(TestCase):
    def test_nobody_loses_or_repeats_a_step(self):
        mig = import_module("bio_lab.migrations.0195_story_order")
        titles = [q["title"] for q in story.STORY_QUESTS]
        self.assertEqual(titles[mig.FIRST:mig.FIRST + 7], mig.NEW)
        for step in range(mig.FIRST, mig.FIRST + 7):
            user = User.objects.create(id=7200 + step, story_step=step)
            done = set(mig.OLD[:step - mig.FIRST])
            user.story_step, user.coach_seen = mig.moved(step, ["tour_bot"], mig.OLD, mig.NEW)
            self.assertNotIn(titles[user.story_step], done)
            for title in mig.NEW[:user.story_step - mig.FIRST]:
                self.assertIn(title, done)   # nothing is passed over unpaid
            played = []
            while user.story_step < mig.FIRST + 7:   # what claim_active_quest does
                played.append(titles[user.story_step])
                user.story_step += 1
                story._skip_paid(user)
            self.assertEqual(sorted(played), sorted(set(mig.OLD) - done))
            self.assertEqual(user.coach_seen, ["tour_bot"])
            back, seen = mig.moved(*mig.moved(step, [], mig.OLD, mig.NEW), mig.NEW, mig.OLD)
            self.assertEqual((back, seen), (step, []))

    def test_the_hall_reaches_level_3_in_seconds_and_nobody_keeps_waiting(self):
        from django.apps import apps

        from bio_lab.models import BuildingUpgrade
        from game import buildings

        user = User.objects.create(id=7301)
        hall = Building.objects.create(owner=user, building_type=constants.MAIN_BUILDING, level=2)
        mine = Building.objects.create(owner=user, building_type="gold_collector", level=2)
        self.assertEqual(buildings.upgrade_seconds(hall), 5)
        self.assertGreater(buildings.upgrade_seconds(mine), 3600)   # only the hall
        hall.level = 3
        self.assertGreater(buildings.upgrade_seconds(hall), 3600)
        hall.level, later = 2, timezone.now() + datetime.timedelta(hours=9)
        for b in (hall, mine):
            BuildingUpgrade.objects.create(owner=user, building=b, target_level=3, finishes_at=later)
        import_module("bio_lab.migrations.0196_finish_hall3").forward(apps, None)
        buildings.check_and_apply_upgrade(user)
        self.assertEqual((Building.objects.get(id=hall.id).level, Building.objects.get(id=mine.id).level), (3, 2))

    def test_the_hall_may_start_before_its_step(self):
        user = User.objects.create(id=7300, coins=10**9, story_step=story.lessons_open_step(), lab_xp=lab.xp_for_level(5))
        hall = Building.objects.create(owner=user, building_type=constants.MAIN_BUILDING, level=2)
        self.assertEqual(story.hall_tip(user), hall.id)
        user.story_step = 5
        self.assertIsNone(story.hall_tip(user))   # not in the first lessons
        user.story_step, user.lab_xp = 15, 0
        self.assertIsNone(story.hall_tip(user))


class HubTests(TestCase):
    def test_ten_buttons_that_open_for_their_owner(self):
        import re

        from bot.handlers import group_hub
        from game import button_emoji, keywords

        for w in ("پایگاه", "آزمایشگاه", "ازمایشگاه"):
            self.assertEqual(keywords.match(w), "lab")
            self.assertIsNone(keywords.building_type_for_word(keywords.normalize(w)))
        for w in ("آزمایشگاه پژوهش", "آزمایشگاه تحقیقات"):
            self.assertEqual(keywords.building_type_for_word(keywords.normalize(w)), "research_lab")
        tg = SimpleNamespace(id=7401, username="h", first_name="ه")
        with self.assertRaises(group_hub.GameError):
            group_hub._sync(tg)
        group_start._hatch_sync(tg)
        text, keyboard = group_hub.card(group_hub._sync(tg))
        self.assertEqual(len(data(keyboard)), 10)
        for d in data(keyboard):
            self.assertTrue(re.fullmatch(r"ghub:\w+:7401", d) and gates.is_shared_callback(d), d)
        self.assertLessEqual(len(text.splitlines()), 8)
        for _, key, _ in group_hub.BUTTONS.values():
            self.assertIn(key, button_emoji.BUTTON_EMOJI_DEFS)

    def test_the_brand_word_opens_it_and_still_pays_the_reward(self):
        from bot.handlers import group_hub
        from game import keywords

        for w in ("کایجو", "Kaiju"):
            self.assertIn(keywords.normalize(w), keywords.BRAND_WORDS)
            self.assertEqual(keywords.match(w), "reward")
        tg, chat = SimpleNamespace(id=7403, username="k", first_name="ک"), SimpleNamespace(id=-77, title="گ", type="supergroup")
        with self.assertRaises(group_hub.GameError):
            group_hub._claim_sync(tg, chat)
        self.assertIsNone(User.objects.get(id=7403).reward_ready_at)   # nothing paid without a kaiju
        group_start._hatch_sync(tg)
        data_, first = group_hub._claim_sync(tg, chat)
        self.assertIn("🎁", first)
        self.assertNotIn("بعدی", first)
        self.assertIn(first, group_hub.card(data_, first)[0])
        self.assertIn("جایزه‌ی بعدی", group_hub._claim_sync(tg, chat)[1])

    def test_a_section_keeps_the_way_back(self):
        from telegram import InlineKeyboardMarkup

        from bot.utils import _hub_keyboard

        query = SimpleNamespace(message=SimpleNamespace(chat=SimpleNamespace(id=-5), message_id=9))
        self.assertIsNone(_hub_keyboard(query, None))
        gates.remember_hub(-5, 9, 7401)
        try:
            self.assertEqual(data(_hub_keyboard(query, None)), ["ghub:home:7401"])
            self.assertEqual(data(_hub_keyboard(query, InlineKeyboardMarkup([])))[-1], "ghub:home:7401")
        finally:
            gates.forget_hub(-5, 9)
        self.assertIsNone(_hub_keyboard(query, None))

    def test_a_stranger_cannot_use_the_card(self):
        import asyncio
        from unittest.mock import AsyncMock

        from bot.handlers import group_hub

        query = SimpleNamespace(data="ghub:bank:7401", answer=AsyncMock(), message=SimpleNamespace(chat=SimpleNamespace(id=-5), message_id=9))
        update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=7402))
        asyncio.run(group_hub.callback(update, None))
        self.assertTrue(query.answer.call_args.kwargs["show_alert"])
        self.assertIsNone(gates.hub_owner(query.message))


class NoQuotesTests(TestCase):
    """Owner 2026-12-30: quote blocks break the layout and clash with the Premium emoji."""

    def test_no_text_of_the_bot_has_a_quote(self):
        from pathlib import Path

        from django.conf import settings

        root = Path(settings.BASE_DIR)
        found = [str(p) for top in ("bot", "game", "bio_lab") for p in (root / top).rglob("*.py")
                 if "<blockquote" in p.read_text(encoding="utf-8") and p.name not in ("ui.py", "test_group_start.py")]
        self.assertEqual(found, [])

    def test_a_quote_written_in_the_panel_becomes_plain_lines(self):
        from game.ui import unquote

        self.assertEqual(unquote("الف\n<blockquote expandable>ب\nپ</blockquote>\nت"), "الف\nب\nپ\nت")
        self.assertEqual(unquote("الف<blockquote>ب</blockquote>ت"), "الف\nب\nت")
        self.assertEqual(unquote("<blockquote>ب</blockquote>"), "ب")

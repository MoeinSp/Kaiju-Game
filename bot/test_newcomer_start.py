"""The newcomer's first minutes (owner 2026-12-24): no reminders in the first hour, two freed kaijus for the
mine and the expedition, a building list without the confusion, and a start worth staying for."""

import datetime
from pathlib import Path
from types import SimpleNamespace

from django.apps import apps
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from bio_lab.models import Building, Creature, User
from bot import focus
from bot.handlers import buildings, dispatch, first_fight, lesson, private
from game import constants, dispatch as rules, lessons, newbie, notifications, story, workers


def buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


class ShowTests(SimpleTestCase):
    def test_every_button_of_the_show_has_a_handler(self):
        import re
        fight = {"me": "هما", "power": 90, "hp": 100, "rival": "ضحاک", "photo": "", "special": "صاعقه", "element": "x"}
        steps = [first_fight.intro(fight)[1], *(first_fight.round_card(fight, n, m)[2] for n, m in ((1, "s"), (2, "d"), (2, "c")))]
        data = [b.callback_data for kb in steps for b in buttons(kb)]
        self.assertEqual(data[-1], "onboarding:fight")
        for d in data:
            self.assertTrue(d == "onboarding:fight" or re.fullmatch(r"onboarding:round:(?:1:s|2:[dc])", d), d)

    def test_every_kaiju_meets_a_beast_it_beats_with_a_picture(self):
        from game.media import KAIJU_DIR
        for i, (name, element) in enumerate(constants.SPECIES.items()):
            rival, key = first_fight.rival_of(SimpleNamespace(id=i, name=name, element=element))
            self.assertNotEqual(rival, name)
            self.assertTrue(constants.is_strong_against(element, constants.SPECIES[rival]))
            self.assertTrue((KAIJU_DIR / f"{key}.jpg").is_file())

    def test_the_newcomers_buildings_are_real(self):
        titles = {q["title"] for q in story.STORY_QUESTS}
        for title, types in lessons.BUILDINGS.items():
            self.assertIn(title, titles)
            self.assertLessEqual(set(types), set(constants.BUILDING_LABELS))


class StartTests(TestCase):
    def setUp(self):
        self.tg = SimpleNamespace(id=6001, username="nb", first_name="نو")

    def play_tutorial(self):
        private.prepare_first_hatch(self.tg)
        User.objects.filter(id=6001).update(created_at=timezone.make_aware(datetime.datetime(*constants.BOT_GUIDED_SINCE)))
        private._onboarding_hatch_sync(self.tg)
        got = private._onboarding_hunt_sync(self.tg)[2]
        private._onboarding_upgrade_sync(self.tg)
        return got

    def at(self, title, **more):
        step = [q["title"] for q in story.STORY_QUESTS].index(title)
        User.objects.filter(id=6001).update(story_step=step, **more)
        return User.objects.get(id=6001)

    def test_the_first_win_frees_two_different_kaijus_once(self):
        got = self.play_tutorial()
        self.assertEqual(len(got["helpers"]), 2)
        mine = Creature.objects.filter(owner_id=6001)
        self.assertEqual((mine.count(), mine.filter(is_active=True).count()), (3, 1))
        self.assertEqual(mine.values("element").distinct().count(), 3)
        self.assertIsNone(private._onboarding_hunt_sync(self.tg)[2])
        self.assertEqual(story.rescue_helpers(User.objects.get(id=6001)), [])
        self.assertEqual(mine.count(), 3)

    def test_one_goes_to_the_mine_and_the_other_on_the_first_expedition(self):
        self.play_tutorial()
        user = self.at("اولین کارگر")
        rows, newcomer, *_ = buildings._buildings_sync(self.tg)
        self.assertEqual([r[0].building_type for r in rows], ["gold_collector"])
        Building.objects.filter(owner=user, building_type="gold_collector").update(level=1)
        mine = Building.objects.get(owner=user, building_type="gold_collector")
        one, two = workers.free_creatures(user)
        workers.assign(user, mine, one)
        state = lesson._advance_sync(self.tg)
        self.assertEqual(state["claimed"][0]["title"], "اولین کارگر")
        user = self.at("اولین اعزام")
        offer, chunk, _, _, _, total = dispatch._offer_sync(self.tg, 0)
        self.assertEqual((total, chunk[0].id), (1, two.id))
        rules.start(user, 0, two.id)

    def test_nobody_is_stuck_without_an_idle_kaiju(self):
        self.play_tutorial()
        for title in story.NEEDS_IDLE:
            self.at(title)
            for left in (1, 1, 1):
                Creature.objects.filter(owner_id=6001, is_active=False).delete()
                lesson._advance_sync(self.tg)
                if title == "اولین کارگر":
                    self.assertEqual(Creature.objects.filter(owner_id=6001, is_active=False).count(), left)
        self.assertLessEqual(Creature.objects.filter(owner_id=6001).count(), 2)   # never an endless supply
        user = self.at("ورود به آرنا")
        self.assertEqual(story.ensure_helper(user), [])

    def call(self, path, data=None):
        import json
        from unittest.mock import patch
        from django.test import RequestFactory
        from django.urls import resolve
        rf, user = RequestFactory(), User.objects.get(id=6001)
        req = rf.get(path) if data is None else rf.post(path, data, content_type="application/json")
        with patch("telgame_site.mini.core.player", return_value=user):
            resp = resolve(path).func(req)
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        return json.loads(resp.content)

    def test_the_mini_app_frees_them_with_the_first_hunt(self):
        from game.daily import record_action
        private.prepare_first_hatch(self.tg)
        private._onboarding_hatch_sync(self.tg)
        self.assertEqual(self.call("/app/api/daily/story/claim/", {})["creatures"], [])
        record_action(User.objects.get(id=6001), "hunt")
        out = self.call("/app/api/daily/story/claim/", {})
        self.assertEqual(len(out["creatures"]), 2)
        self.assertEqual(Creature.objects.filter(owner_id=6001).count(), 3)

    def test_the_mini_apps_building_list(self):
        self.play_tutorial()
        self.at("جمع‌کننده‌ی طلا")
        states = [b["state"] for b in self.call("/app/api/base/")["buildings"]]
        self.assertNotIn("locked", states)
        self.at("جمع‌کننده‌ی طلا")
        User.objects.filter(id=6001).update(story_step=25)
        rows = self.call("/app/api/base/")["buildings"]
        self.assertTrue(rows[0]["main"])
        locked = [b["state"] == "locked" for b in rows]
        self.assertEqual((len(rows), locked), (len(constants.BUILDING_LABELS), sorted(locked)))
        self.assertTrue(any(locked))

    def test_the_mini_app_opens_its_sections_at_the_same_steps(self):
        import re
        src = (Path(__file__).resolve().parents[1] / "telgame_site/mini/static/core.js").read_text(encoding="utf-8")
        block = src[src.index("K.GUIDE = {"):]
        guide = {k: int(n) for k, n in re.findall(r"(\w+): \[(\d+),", block[:block.index("};")])}
        for app, bot in (("base", "buildings"), ("today", "today"), ("wheel", "wheel"), ("shop", "shop"), ("missions", "missions"),
                         ("modes", "arena"), ("chests", "arena_chests")):
            self.assertEqual(guide[app], lessons.UNLOCK[bot], app)
        self.assertEqual(guide["alliance"], lessons.ALL_OPEN)

    def test_the_building_list(self):
        self.play_tutorial()
        self.at("جمع‌کننده‌ی طلا")
        rows, newcomer, *rest = buildings._buildings_sync(self.tg)
        kb = buildings._buildings_keyboard(rows, newcomer, *[rest[0], *rest[2:5]])
        self.assertEqual([b.callback_data.split(":")[0] for b in buttons(kb)], ["bld_pick", "menu"])
        focus.turn_on(lessons.LESSONS["جمع‌کننده‌ی طلا"]["point"])
        try:
            self.assertTrue(buttons(focus.decorate(kb))[0].text.startswith(focus.MARK))
        finally:
            focus.turn_off()
        self.at("گردونه‌ی روزانه")   # no building in this step: the open ones, no locked one
        rows, newcomer, *_ = buildings._buildings_sync(self.tg)
        self.assertTrue(all(r[2] for r in rows))
        User.objects.filter(id=6001).update(story_step=25)
        rows, newcomer, *rest = buildings._buildings_sync(self.tg)
        self.assertIsNone(newcomer)
        self.assertEqual(len(rows), len(constants.BUILDING_LABELS))
        self.assertEqual([r[2] for r in rows], sorted((r[2] for r in rows), reverse=True))   # locked ones last
        self.assertIn("bld_buy_builder", [b.callback_data for b in buttons(buildings._buildings_keyboard(rows, None, *[rest[0], *rest[2:5]]))])

    def test_no_reminder_in_the_first_hour(self):
        self.play_tutorial()
        now = timezone.now()
        kinds = lambda: [i[2] for i in notifications.collect_due() if i[0] == 6001 and len(i) > 2]   # noqa: E731
        full = {"notifications_on": True, "energy": 9999, "energy_full_notified": False, "newbie_eligible": True,
                "last_active_day": timezone.localdate().isoformat()}
        User.objects.filter(id=6001).update(**full, started_at=now - datetime.timedelta(minutes=59))
        hours, newbie.REMIND_HOURS = newbie.REMIND_HOURS, (0, 24)
        try:
            self.assertFalse({"arena", "newbie"} & set(kinds()))
            User.objects.filter(id=6001).update(started_at=now - datetime.timedelta(minutes=61))
            self.assertLessEqual({"arena", "newbie"}, set(kinds()))
            # an old account without a start date still gets them
            User.objects.filter(id=6001).update(**full, started_at=None, newbie_remind_day="")
            User.objects.filter(id=6001).update(created_at=now - datetime.timedelta(days=9))
            self.assertLessEqual({"arena", "newbie"}, set(kinds()))
        finally:
            newbie.REMIND_HOURS = hours

    def test_the_new_step_moves_only_those_who_were_past_it(self):
        from importlib import import_module
        mig = import_module("bio_lab.migrations.0188_story_first_worker")
        for i, step in enumerate((0, 5, 6, 16, 29)):
            User.objects.create(id=7000 + i, story_step=step)
        steps = lambda: list(User.objects.filter(id__gte=7000).order_by("id").values_list("story_step", flat=True))   # noqa: E731
        mig.forward(apps, None)
        self.assertEqual(steps(), [0, 5, 7, 17, 30])
        mig.backward(apps, None)
        self.assertEqual(steps(), [0, 5, 6, 16, 29])
        self.assertEqual(story.STORY_QUESTS[mig.NEW_STEP]["title"], "اولین کارگر")

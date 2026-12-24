"""The Mini App's guided tutorial (guide.py + 98_guide.js): every step leads somewhere and none is a dead end."""
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import Building, BuildingUpgrade, Creature, Equipment, SpeedupCard, User
from game import buildings, hunt, lab, story
from telgame_site.mini import guide

STATIC = Path(guide.__file__).parent / "static"
SOURCE = "\n".join(p.read_text(encoding="utf-8") for p in [STATIC / "core.js", *sorted((STATIC / "screens").glob("*.js"))]
                   if p.name != "98_guide.js")
SCREENS = set(re.findall(r'K\.screen\("([a-z_]+)"', SOURCE)) | {"sheet"}
TITLES = [q["title"] for q in story.STORY_QUESTS]


def step_of(title: str) -> int:
    return TITLES.index(title)


class MapTests(TestCase):
    def test_every_step_has_a_way(self):
        self.assertEqual(set(guide.APP), set(TITLES))

    def test_screens_and_buttons_exist(self):
        for title, app in guide.APP.items():
            self.assertIn(app["go"], SCREENS, title)
            for row in app["path"]:
                self.assertIn(row[0], SCREENS, title)
                self.assertTrue(row[2].strip(), title)
                for act in re.findall(r'data-act="([\w-]+)"', row[1]):
                    self.assertTrue(re.search(r'data-act="%s"|"?%s"?\s*:\s*function|act\W+%s|"%s"' % ((re.escape(act),) * 4), SOURCE),
                                    f"{title}: no button «{act}»")


class LessonTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=77, energy=30, coins=500_000)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", element="fire", level=3, is_active=True)
        buildings.get_or_create_buildings(self.u)

    def at(self, title: str, **fields) -> dict:
        User.objects.filter(pk=self.u.pk).update(story_step=step_of(title), **fields)
        self.u = User.objects.get(pk=self.u.pk)
        return guide.lesson_out(self.u)

    def hall(self, seconds: int) -> None:
        b = Building.objects.get(owner=self.u, building_type="main_hall")
        BuildingUpgrade.objects.create(owner=self.u, building=b, target_level=b.level + 1,
                                       finishes_at=timezone.now() + timedelta(seconds=seconds))

    def test_every_step_opens(self):
        for title in TITLES:
            out = self.at(title)
            self.assertTrue(out["title"] and out["desc"] and out["how"], title)
            self.assertIn(out["go"], SCREENS, title)
            self.assertTrue(out["done"] or out["path"] or out["free"], f"{title}: nothing to point at")

    def test_over(self):
        User.objects.filter(pk=self.u.pk).update(story_step=len(TITLES))
        self.assertIsNone(guide.lesson_out(User.objects.get(pk=self.u.pk)))

    def test_first_hunt_is_won(self):
        out = self.at(story.FIRST_HUNT_TITLE)
        self.assertEqual(len(out["first"]["caged"]), 2)
        for _ in range(15):
            target = hunt.scout_one(self.u, self.c)
            self.assertNotIn("encounter", {k for k, v in target.items() if v})
            self.assertEqual(target.get("tier"), "weak")

    def test_long_building_offers_cards_then_free_play(self):
        self.at("تالار مِهر سطح ۲", lab_xp=lab.xp_for_level(12))
        self.hall(3 * 86400)
        SpeedupCard.objects.create(owner=self.u, minutes=30, count=2)
        out = self.at("تالار مِهر سطح ۲")
        self.assertEqual((out["blocked"], out["free"]), ("wait:main_hall", False))
        self.assertTrue(out["path"])
        SpeedupCard.objects.all().delete()
        out = self.at("تالار مِهر سطح ۲")
        self.assertTrue(out["free"])
        self.assertIn("روز", out["desc"])

    def test_short_building_is_waited_for(self):
        self.hall(20)
        self.assertEqual(self.at("تالار مِهر سطح ۲")["blocked"], "")

    def test_a_finished_building_counts_at_once(self):
        self.hall(-5)
        self.assertTrue(self.at("تالار مِهر سطح ۲")["done"])

    def test_gear_step_never_lacks_gear(self):
        self.at("اولین تجهیزات")
        self.assertEqual(Equipment.objects.filter(owner=self.u).count(), 1)

    def test_boss_time_is_told(self):
        at = timezone.now() + timedelta(hours=2)
        with patch("game.worldboss.current_boss", return_value=None), patch("game.worldboss.next_spawn_at", return_value=at):
            out = self.at("غول سرگردان")
        self.assertEqual((out["blocked"], out["free"]), ("wait:boss", True))
        self.assertIn(f"{timezone.localtime(at):%H:%M}", out["desc"])
        with patch("game.worldboss.current_boss", return_value=object()):
            self.assertEqual(self.at("غول سرگردان")["blocked"], "")

    def test_food_goes_to_the_strongest(self):
        best = Creature.objects.create(owner=self.u, name="دیو سپید", element="ice", level=7, is_active=False)
        self.assertEqual(self.at("کایجو سطح ۱۰")["params"].get("id", best.id), best.id)

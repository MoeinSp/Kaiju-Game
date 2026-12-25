"""«مقایسه‌ی آموزش» in the web panel, and the time log of the tutorial's steps (owner, 2026-12-25)."""
from datetime import timedelta

from django.contrib.auth.models import User as AuthUser
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bio_lab.models import ActivityHour, AdArrival, AdCampaign, DailyActionLog, StoryStep, User
from game import ads, story
from panel import tutorial


class StepLog(TestCase):
    def test_a_finished_step_is_written_once_with_its_time(self):
        u = User.objects.create(id=1, story_step=4)   # «تالار مِهر» is done by having it
        from game.buildings import get_or_create_buildings

        get_or_create_buildings(u)
        self.assertTrue(story.claim_active_quest(u)["success"])
        self.assertEqual(list(StoryStep.objects.values_list("user_id", "step")), [(1, 5)])
        story.log_steps(u, 5, 6)   # never twice
        self.assertEqual(StoryStep.objects.count(), 2)


class Compare(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.old = AdCampaign.objects.create(kind="banner", code="old", name="old ad")
        self.new = AdCampaign.objects.create(kind="banner", code="new", name="new ad")

    def people(self, ad, first, count, ago, step, **more):
        """`count` players of one ad who joined `ago` days ago and stand at `step`."""
        at = self.now - timedelta(days=ago)
        for i in range(first, first + count):
            u = User.objects.create(id=i, story_step=step, started_at=at, **more)
            AdArrival.objects.create(campaign=ad, user=u, via="link")
        return at

    def test_numbers(self):
        end = tutorial.ENDS
        self.assertEqual(end[4], len(story.STORY_QUESTS))
        self.people(self.old, 100, 30, 10, 3)
        self.people(self.old, 200, 10, 10, end[1])
        at = self.people(self.new, 300, 10, 5, 0)
        self.people(self.new, 400, 30, 5, end[2])
        self.people(self.new, 500, 7, 0, 1)   # joined now: counted as new players, not in the percentages
        User.objects.filter(id=400).update(is_banned=True)
        next_day = (timezone.localtime(at).date() + timedelta(days=1)).isoformat()
        for i in range(401, 421):
            ActivityHour.objects.create(user_id=i, day=next_day, hour=5)
            DailyActionLog.objects.create(user_id=i, action="hunt", day=next_day, count=5)
        StoryStep.objects.create(user_id=100, step=1)
        StoryStep.objects.update(at=at - timedelta(days=1))   # the log starts before the new ad, after the old one
        for i, hours in ((401, 2), (402, 30)):
            row = StoryStep.objects.create(user_id=i, step=end[1])
            StoryStep.objects.filter(pk=row.pk).update(at=at + timedelta(hours=hours))

        got = tutorial.compare({"a": str(self.old.id), "b": str(self.new.id)})
        a, b = (s["m"] for s in got["sides"])
        self.assertEqual((a["total"], a["n"], b["total"], b["n"]), (40, 40, 46, 39))
        self.assertEqual((a["values"]["ch1"], b["values"]["ch1"], b["values"]["ch2"], b["values"]["ch3"]), ((10, 40), (29, 39), (29, 39), (0, 39)))
        self.assertEqual((a["values"]["day1"], b["values"]["day1"], b["values"]["day3"], b["values"]["hunt5"]), ((0, 40), (20, 39), (20, 39), (20, 39)))
        self.assertEqual((a["values"]["fast1"], b["values"]["fast1"]), ((0, 0), (1, 39)))
        self.assertEqual(a["stops"][0], {"step": 4, "title": "کایجو سطح 2", "n": 30, "pct": 75.0})
        self.assertEqual((a["reached"][0], a["reached"][3]), (100.0, 25.0))
        ch1 = next(r for g in got["groups"] for r in g["rows"] if r["label"] == "تموم کردن فصل 1")
        self.assertEqual((ch1["a"], ch1["b"], ch1["diff_text"], ch1["sure"]), (25.0, 74.4, "+49.4", True))
        self.assertTrue(got["small"])

    def test_a_small_difference_may_be_chance(self):
        self.assertFalse(tutorial.sure((10, 40), (12, 40)))
        self.assertFalse(tutorial.sure((0, 5), (5, 5)))
        self.assertFalse(tutorial.sure((0, 40), (0, 40)))
        self.assertTrue(tutorial.sure((200, 1000), (260, 1000)))

    def test_dates(self):
        self.people(self.old, 100, 3, 10, 3)
        day = (timezone.localtime(self.now).date() - timedelta(days=10)).isoformat()
        for q in ({"a_from": day, "a_to": day}, {"a": "x", "a_from": day, "a_to": day}, {"a": "99999", "a_from": day, "a_to": day}):
            self.assertEqual(tutorial.compare(q)["sides"][0]["m"]["total"], 3)
        side = tutorial.read_side({"a_from": "2026-12-20", "a_to": "2026-12-01"}, "a")   # the wrong way round
        self.assertEqual((side["from"], side["to"]), ("2026-12-01", "2026-12-20"))
        self.assertEqual(tutorial.read_side({"a_from": "zzz"}, "a")["from"], "2026-12-16")

    def test_pages(self):
        url = reverse("panel:tutorial")
        self.assertIn("login", self.client.get(url).url)
        self.client.force_login(AuthUser.objects.create_user("boss", password="x", is_staff=True))
        self.assertContains(self.client.get(url), "مقایسه‌ی آموزش")   # nobody at all: no crash
        self.people(self.new, 1, 4, 3, 9)
        self.assertContains(self.client.get(url, {"b": self.new.id}), "new ad")
        page = self.client.get(reverse("panel:ads"))
        self.assertContains(page, "آموزش: فصل 1 تموم")
        self.assertContains(page, f"{url}?b={self.new.id}")
        self.assertEqual(ads.campaign_report(self.new)["arrived"], 4)

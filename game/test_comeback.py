"""«هدیه‌ی برگشت»: one gift per absence, the same message every week until it is taken (owner, 2026-12-25)."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.contrib.auth.models import User as AuthUser
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from telegram.error import Forbidden, RetryAfter

from bio_lab.models import ActivityHour, ComebackGift, Creature, SpeedupCard, User
from bot.handlers import comeback as screen
from game import comeback
from game.creature import GameError

NOON = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)


def player(uid: int, away: int, **more) -> User:
    u = User.objects.create(id=uid, diamonds=0, story_step=more.pop("story_step", 5),
                            last_active_day=(NOON.date() - timedelta(days=away)).isoformat(), **more)
    User.objects.filter(id=uid).update(created_at=NOON - timedelta(days=60))
    Creature.objects.create(owner=u, name="سیمرغ", element="fire", rarity="rare", is_active=True)
    return u


class Cycle(TestCase):
    def due(self, days=0, hour=12):
        return comeback.due(NOON.replace(hour=hour) + timedelta(days=days))

    def test_who_gets_it(self):
        player(1, 7)
        player(2, 6)
        player(3, 40)
        player(4, 9, notifications_on=False)
        player(5, 9, is_banned=True)
        player(6, 9, notify_off="attacks,comeback")
        player(7, 9)   # plays in the Mini App only
        ActivityHour.objects.create(user_id=7, day=(NOON.date() - timedelta(days=2)).isoformat(), hour=3)
        User.objects.create(id=8)   # joined today
        self.assertEqual(self.due(), [1, 3])
        self.assertEqual((self.due(hour=9), self.due(hour=22)), ([], []))
        comeback.switch(False)
        self.assertEqual(self.due(), [])

    def test_the_same_gift_every_week_never_two(self):
        u = player(1, 7)
        with patch.object(timezone, "now", return_value=NOON):
            msg = comeback.open_gift(1)
        self.assertEqual((msg["days"], msg["steps_left"], msg["chapter"]), (7, 4, 1))
        self.assertEqual((self.due(), self.due(6), self.due(7)), ([], [], [1]))
        with patch.object(timezone, "now", return_value=NOON + timedelta(days=7)):
            self.assertEqual(comeback.open_gift(1)["days"], 14)
        row = ComebackGift.objects.get()   # still one
        self.assertEqual((row.sent, row.claimed_at), (2, None))

        child = comeback.claim(u)
        u.refresh_from_db()
        self.assertEqual((u.diamonds, SpeedupCard.objects.get(owner=u).count), (100, 1))
        self.assertIn(child.rarity, comeback.EGG)
        self.assertFalse(child.is_active)
        with self.assertRaises(GameError):
            comeback.claim(u)
        self.assertEqual(Creature.objects.filter(owner=u).count(), 2)

        # away once more after that: a new gift
        now = timezone.now()
        User.objects.filter(id=1).update(last_active_day=timezone.localtime(now).date().isoformat())
        ComebackGift.objects.update(sent_at=now)   # written «next week» above
        base = (timezone.localtime(now).date() - NOON.date()).days
        self.assertEqual(self.due(base + 5), [])
        self.assertEqual(self.due(base + 8), [1])
        comeback.open_gift(1)
        self.assertEqual(ComebackGift.objects.count(), 2)

    def test_came_back_without_taking_it(self):
        u = player(1, 7)
        comeback.open_gift(1)
        self.assertTrue(comeback.waiting(u))
        User.objects.filter(id=1).update(last_active_day=NOON.date().isoformat())
        self.assertEqual(self.due(7 - 1), [])
        self.assertEqual(self.due(8), [1])
        comeback.open_gift(1)
        self.assertEqual(ComebackGift.objects.count(), 1)

    def test_no_kaiju_yet(self):
        u = player(1, 7, story_step=0)
        Creature.objects.all().delete()
        msg = comeback.open_gift(1)
        text, kb = screen.render(msg)
        self.assertIn("تخمت هنوز منتظرته", text)
        self.assertEqual([r[0].callback_data for r in kb.inline_keyboard], ["menu:me", "cbk:off"])
        with self.assertRaises(GameError):
            comeback.claim(u)
        self.assertTrue(comeback.waiting(u))

    def test_mute_and_stats(self):
        u = player(1, 7, notify_off="attacks,events,invites,reminders,timers")
        comeback.open_gift(1)
        comeback.mute(u)
        comeback.mute(u)
        u.refresh_from_db()
        self.assertEqual(u.notify_off, "attacks,comeback,events,invites,reminders,timers")
        self.assertLessEqual(len(u.notify_off), 64)
        comeback.claim(u)
        got = comeback.stats()
        self.assertEqual((got["told"], got["back"], got["taken"], got["taken_pct"]), (1, 1, 1, 100.0))
        self.client.force_login(AuthUser.objects.create_user("boss", password="x", is_staff=True))
        self.assertContains(self.client.get(reverse("panel:stats")), "هدیه‌ی برگشت")
        self.client.post(reverse("panel:comeback_switch"), {"on": "0"})
        self.assertFalse(comeback.enabled())

    def test_who_really_came_back(self):
        from bot.handlers.admin_stats import retention_text
        from game import admin_stats

        now, today = timezone.now(), timezone.localdate()
        ago = lambda n: (today - timedelta(days=n)).isoformat()   # noqa: E731
        # player: (gift taken N days ago or None, days played, by days ago)
        for uid, (taken, days) in {1: (5, [5, 4, 1]), 2: (6, [6, 5, 4]), 3: (5, [5]), 4: (1, [1, 0]), 5: (None, [3]), 6: (None, []), 7: (4, [4, 2])}.items():
            player(uid, 9)
            ComebackGift.objects.create(user_id=uid, sent=1, sent_at=now - timedelta(days=7), claimed_at=None if taken is None else now - timedelta(days=taken))
            ActivityHour.objects.bulk_create(ActivityHour(user_id=uid, day=ago(d), hour=h) for d in days for h in (1, 2))
        got = comeback.stats()
        self.assertEqual([got[k] for k in ("told", "back", "taken", "early", "settled", "playing", "again", "grabbed")], [7, 6, 5, 1, 4, 2, 1, 1])
        self.assertEqual((got["taken_pct"], got["playing_pct"], got["grabbed_pct"]), (71.4, 50.0, 25.0))
        # taken, left, written to again: the first gift did not keep them although they play today
        ComebackGift.objects.create(user_id=1, sent=1, sent_at=now - timedelta(hours=1))
        got = comeback.stats()
        self.assertEqual((got["playing"], got["again"]), (1, 2))
        text = retention_text(admin_stats.retention())
        self.assertIn("هدیه رو گرفتن: <b>5</b>", text)
        self.assertLess(len(text), 4096)

    def test_texts(self):
        player(1, 7)
        text, kb = screen.render(comeback.open_gift(1))
        self.assertIn("اساطیری", text)
        self.assertNotIn("%", text)
        self.assertLess(len(text), 1000)
        self.assertEqual([r[0].callback_data for r in kb.inline_keyboard], ["cbk:claim", "step:card", "cbk:off"])


class Sending(TransactionTestCase):
    def run_job(self, **bot):
        fake = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock(return_value=SimpleNamespace(photo=None), **bot))
        with patch.object(comeback, "HOURS", (0, 24)), patch.object(screen, "PAUSE", 0), patch.object(comeback, "picture", return_value=__file__):
            asyncio.run(screen.comeback_job(SimpleNamespace(bot=fake)))
        return fake

    def test_a_message_that_did_not_go_out_is_not_counted(self):
        player(1, 9)
        self.run_job(side_effect=RetryAfter(30))
        self.assertFalse(ComebackGift.objects.exists())
        self.assertEqual(self.run_job().send_photo.await_count, 1)
        self.assertEqual(self.run_job().send_photo.await_count, 0)
        self.assertEqual(ComebackGift.objects.get().sent, 1)

    def test_blocked(self):
        player(1, 9)
        self.run_job(side_effect=Forbidden("blocked"))
        self.assertFalse(ComebackGift.objects.exists())
        self.assertFalse(User.objects.get(id=1).notifications_on)

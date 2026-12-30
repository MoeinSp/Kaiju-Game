"""The wandering boss shows its exact health everywhere, never a bare percent (owner 2026-12-30)."""

import datetime
import re

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import User, WorldBoss, WorldBossHit
from bot import brief
from bot.handlers import worldboss as screen
from game import worldboss


class BossHealthTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=9_300_000_501, first_name="t", onboarding_completed=True, notifications_on=True)
        self.boss = WorldBoss.objects.create(name="غول", element="fire", max_hp=12_345_678, current_hp=7_654_321,
                                             expires_at=timezone.now() + datetime.timedelta(minutes=20))
        WorldBossHit.objects.create(boss=self.boss, user=self.u, hits=1, damage=4_691_357)

    def test_group_card_and_private_screen(self):
        data = worldboss.panel_state(self.u)
        for short in (True, False):
            tok = brief._ON.set(short)
            try:
                text = screen._render(data, "🗡 ضربه")[0]
            finally:
                brief._ON.reset(tok)
            self.assertIn("جون: <code>7,654,321</code> از <code>12,345,678</code>", text)
            self.assertIn("<code>62٪</code>", text)
            self.assertLess(len(re.sub("<[^>]+>", "", text)), 1000)   # may be a photo caption

    def test_the_message_after_an_escape(self):
        WorldBoss.objects.filter(pk=self.boss.pk).update(expires_at=timezone.now() - datetime.timedelta(minutes=1))
        (_uid, text, _kind, _id), = worldboss._settle(self.boss.id)
        self.assertIn("سرور <code>4,691,357</code> از <code>12,345,678</code> جونش رو زد (<code>38%</code>)", text)
        self.assertIn("<code>6,172,839</code> جونش (<code>50%</code>)", text)

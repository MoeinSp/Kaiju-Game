"""The forge caps, doubled by the owner on 2026-12-24: 20 shards a day, 4 cores a week, 20 mythic melts a day."""
import datetime
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import ForgeMaterials, User
from game import forge_mats
from game.creature import GameError


class CapTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=88)
        forge_mats.add(self.u, metal_dust=50_000, star_shards=500)

    def test_dust_and_shards(self):
        self.assertEqual(forge_mats.convert_dust_to_shard(self.u, 99)["times"], 20)
        self.assertEqual(forge_mats.convert_shard_to_core(self.u, 99)["times"], 4)
        for again in (forge_mats.convert_dust_to_shard, forge_mats.convert_shard_to_core):
            with self.assertRaises(GameError):
                again(self.u, 1)

    def test_who_used_the_old_cap_up_gets_the_rest_at_once(self):
        forge_mats.convert_dust_to_shard(self.u, 10)
        forge_mats.convert_shard_to_core(self.u, 2)
        forge_mats.note_mythic_melts(self.u, 10)
        snap = forge_mats.snapshot(self.u)
        self.assertEqual((snap["dust_converts_left"], snap["shard_converts_left"], snap["mythic_melts_left"]), (10, 2, 10))
        self.assertEqual(ForgeMaterials.objects.get(user=self.u).star_cores, 2)

    def test_the_core_week_starts_on_saturday(self):
        def at(day, hour=12, minute=0):
            now = timezone.make_aware(datetime.datetime(2026, 12, day, hour, minute))
            return patch.object(timezone, "now", return_value=now)

        with at(25, 23, 59):   # Friday night
            self.assertEqual(forge_mats.convert_shard_to_core(self.u, 9)["times"], 4)
            self.assertEqual(forge_mats.resets_in(week=True), "1 دقیقه")
            with self.assertRaisesMessage(GameError, "هر شنبه ساعت 00:00"):
                forge_mats.convert_shard_to_core(self.u, 1)
        with at(26, 0, 1):   # Saturday
            self.assertEqual(forge_mats.snapshot(self.u)["shard_converts_left"], 4)
            self.assertEqual(forge_mats.convert_shard_to_core(self.u, 9)["times"], 4)
        for day in (27, 28, 31):   # Monday opens nothing any more
            with at(day):
                self.assertEqual(forge_mats.snapshot(self.u)["shard_converts_left"], 0)
        with at(27, 19):
            self.assertEqual((forge_mats.resets_in(), forge_mats.resets_in(week=True)), ("5 ساعت", "5 روز و 5 ساعت"))

    def test_the_old_week_label_counts_as_a_past_week(self):
        forge_mats.convert_shard_to_core(self.u, 4)
        ForgeMaterials.objects.filter(user=self.u).update(shard_week="2026-W52")
        self.assertEqual(forge_mats.convert_shard_to_core(self.u, 9)["times"], 4)

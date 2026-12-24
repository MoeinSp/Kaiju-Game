"""The forge caps, doubled by the owner on 2026-12-24: 20 shards a day, 4 cores a week, 20 mythic melts a day."""
from django.test import TestCase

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

"""Arena chests: everything they gave is shown, and no odds are (owner 2026-12-30)."""
import json

from django.test import TestCase

from bio_lab.models import ArenaChest, ForgeMaterials, User
from bot.handlers import arena
from game import arena_chests as AC
from telgame_site.mini.api import arena as api


class ChestTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=911, first_name="x", lab_name="x")

    def test_the_dust_is_paid_and_reported(self):
        for kind in AC.ARENA_CHEST_TIERS:
            before = ForgeMaterials.objects.get_or_create(user=self.u)[0]
            res = AC.open_chest(self.u, ArenaChest.objects.create(user=self.u, slot=1, chest_type=kind, status="ready", cup_at_drop=1000).id)
            after = ForgeMaterials.objects.get(user=self.u)
            self.assertGreater(res["mat_dust"], 0, kind)
            self.assertEqual(after.metal_dust - before.metal_dust, res["mat_dust"], kind)
            self.assertEqual(after.star_shards - before.star_shards, res["mat_shards"], kind)
            self.assertEqual(AC.mat_totals([res, res])["dust"], 2 * res["mat_dust"])

    def test_no_odds_anywhere(self):
        for kind in AC.ARENA_CHEST_TIERS:
            self.assertNotRegex("\n".join(arena._chest_content_lines(AC.contents(kind, 1000))), r"[%٪]|شانس|احتمال")
            self.assertFalse([k for k in AC.contents(kind, 1000) if "chance" in k])

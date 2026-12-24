"""«محافظ کوره», «تبدیل همه» and the dust ledger."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from bio_lab.models import Building, DailyForgeMatGain, Equipment, ForgeMaterials, User
from bot.handlers import inventory
from game import blacksmith, buildings, constants, forge_mats
from game.creature import GameError


class Roll:
    def __init__(self, x): self.x = x
    def random(self): return self.x


class GuardTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=41, coins=10**9)
        Building.objects.create(owner=self.u, building_type="blacksmith", level=6)
        Building.objects.create(owner=self.u, building_type="main_hall", level=6)
        ForgeMaterials.objects.create(user=self.u, metal_dust=5_000, star_shards=100)

    def item(self, level=20, rarity="mythic"):
        return Equipment.objects.create(owner=self.u, slot="weapon", template_key="x", name="x", rarity=rarity, level=level)

    def dust(self): return ForgeMaterials.objects.get(user=self.u).metal_dust

    def buttons(self, kb): return [b.callback_data for row in kb.inline_keyboard for b in row]

    def test_prices(self):
        self.assertEqual([constants.EQUIP_GUARD_DUST[t] for t in (21, 25, 30)], [200, 1_000, 2_000])

    def test_halves_the_risk_and_costs_dust_either_way(self):
        it = self.item()
        p = blacksmith.forge_preview(it, self.u)
        self.assertEqual((p["fail_chance"], p["guard"]), (0.45, {"dust": 200, "fail_chance": 0.225}))
        r = blacksmith.forge(self.u, it.id, guard_target=21, rng=Roll(0.3))   # 30%: fails only without the guard
        self.assertTrue(r["success"]); self.assertEqual((r["dust"], self.dust()), (200, 4_800))
        r = blacksmith.forge(self.u, it.id, guard_target=22, rng=Roll(0.01))
        self.assertFalse(r["success"]); self.assertEqual((r["dust"], self.dust()), (400, 4_400))
        self.assertEqual(ForgeMaterials.objects.get(user=self.u).star_shards, 97)

    def test_plain_forge_is_unchanged(self):
        it = self.item()
        self.assertFalse(blacksmith.forge(self.u, it.id, rng=Roll(0.3))["success"])
        self.assertEqual(self.dust(), 5_000)

    def test_second_tap_never_buys_the_next_level(self):
        it = self.item()
        blacksmith.forge(self.u, it.id, guard_target=21, rng=Roll(0.9))
        coins = User.objects.get(id=41).coins
        with self.assertRaises(GameError):
            blacksmith.forge(self.u, it.id, guard_target=21, rng=Roll(0.9))
        self.assertEqual((self.dust(), User.objects.get(id=41).coins), (4_800, coins))

    def test_short_of_dust_takes_nothing(self):
        it = self.item(29)
        ForgeMaterials.objects.filter(user=self.u).update(metal_dust=1_999)
        with self.assertRaises(GameError):
            blacksmith.forge(self.u, it.id, guard_target=30, rng=Roll(0.9))
        m = ForgeMaterials.objects.get(user=self.u)
        self.assertEqual((m.metal_dust, m.star_shards, User.objects.get(id=41).coins), (1_999, 100, 10**9))

    def test_only_where_it_belongs(self):
        for it in (self.item(10), self.item(30), self.item(3, "titan")):
            self.assertIsNone(blacksmith.forge_preview(it, self.u)["guard"], it.level)
            with self.assertRaises(GameError):
                blacksmith.forge(self.u, it.id, guard_target=it.level + 1, rng=Roll(0.9))
        self.assertEqual(self.dust(), 5_000)

    def test_bot_screen(self):
        tg = SimpleNamespace(id=41, username=None, first_name="x", last_name=None, language_code="fa", is_bot=False)
        it = self.item(21)
        user, item, preview, mats = inventory._forge_detail_sync(tg, it.id)
        text = inventory._forge_detail_text(user, item, preview, mats)
        self.assertIn("22.5٪", text); self.assertIn("400", text)
        self.assertIn(f"forge_guard:{it.id}:22", self.buttons(inventory._forge_detail_keyboard(it.id, preview)))
        with patch("game.blacksmith.random.random", return_value=0.9):
            _u, result, after, mats = inventory._forge_do_sync(tg, it.id, 22)
        self.assertEqual((result["success"], after["target_level"], mats["metal_dust"]), (True, 23, 4_600))
        low = blacksmith.forge_preview(self.item(5), self.u)
        self.assertFalse([c for c in self.buttons(inventory._forge_detail_keyboard(1, low)) if "guard" in c])

    def test_convert_all(self):
        tg = SimpleNamespace(id=41, username=None, first_name="x", last_name=None, language_code="fa", is_bot=False)
        ForgeMaterials.objects.filter(user=self.u).update(metal_dust=12_300, star_shards=0)
        self.assertIn("melt:c2a", self.buttons(inventory._melt_craft_render(forge_mats.snapshot(self.u))[1]))
        res = inventory._melt_convert_sync(tg, "c2a")
        self.assertEqual((res["shards"], res["dust"], self.dust(), res["mats"]["dust_ready"]), (20, 10_000, 2_300, 0))
        self.assertNotIn("melt:c2a", self.buttons(inventory._melt_craft_render(res["mats"])[1]))
        with self.assertRaises(GameError):
            inventory._melt_convert_sync(tg, "c2a")

    def test_convert_all_takes_what_the_dust_allows(self):
        tg = SimpleNamespace(id=41, username=None, first_name="x", last_name=None, language_code="fa", is_bot=False)
        ForgeMaterials.objects.filter(user=self.u).update(metal_dust=1_700, star_shards=0)
        self.assertEqual(forge_mats.snapshot(self.u)["dust_ready"], 3)
        self.assertEqual(inventory._melt_convert_sync(tg, "c2a")["shards"], 3)
        self.assertEqual(self.dust(), 200)

    def test_dust_mine_is_logged_once(self):
        buildings._credit_production(self.u, "metal_dust", 70)
        self.assertEqual(self.dust(), 5_070)
        self.assertEqual(DailyForgeMatGain.objects.get(user=self.u, source="collect").metal_dust, 70)

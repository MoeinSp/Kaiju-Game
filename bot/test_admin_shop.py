"""«مدیریت فروشگاه» in the admin menu opens with items in the shop (it was a dead button, 2026-12-25)."""
import json

from django.test import TestCase

from bio_lab.models import ShopItem
from bot.handlers.owner import _itemshop_list_sync


class AdminShop(TestCase):
    def test_every_item_is_listed_with_price_and_contents(self):
        ShopItem.objects.create(title="a", price_toman=99_000, contents_json=json.dumps([{"type": "coins", "amount": 50_000}]))
        ShopItem.objects.create(title="b", price_diamonds=100, contents_json="[]", is_active=False)
        rows = {r["title"]: r for r in _itemshop_list_sync()}
        self.assertEqual(rows["a"]["price"], "99,000 تومان")
        self.assertIn("50,000", rows["a"]["contents"])
        self.assertEqual((rows["b"]["active"], rows["b"]["price"]), (False, "100 💎"))

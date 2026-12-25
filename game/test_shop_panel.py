"""«فروشگاه و قیمت‌ها»: the web panel and the bot's admin menu edit prices, packs and items (owner, 2026-12-25)."""
import json
from unittest.mock import patch

from django.contrib.auth.models import User as AuthUser
from django.test import TestCase
from django.urls import reverse

from bio_lab.models import PurchasePack, ShopItem, User
from game import botconfig, itemshop, purchase, shop
from game.creature import GameError


class ShopPanel(TestCase):
    def setUp(self):
        self.client.force_login(AuthUser.objects.create_user("boss", password="x", is_staff=True))
        self.url = reverse("panel:shop")
        self.addCleanup(botconfig._cache.clear)

    def post(self, action, **data):
        return self.client.post(self.url, {"action": action, **data}, follow=True)

    def item(self, **over):
        data = {"id": 0, "title": "افر", "emoji": "🎁", "price_toman": "99,000", "offer_period_limit": 1,
                "contents": json.dumps([{"type": "coins", "amount": "۵۰۰٬۰۰۰"}, {"type": "speedup", "minutes": "60", "count": 2}])}
        return self.post("item", **{**data, **over})

    def test_strangers_are_sent_to_login(self):
        self.client.logout()
        self.assertIn("login", self.client.get(self.url).url)

    def test_half_price_gold(self):
        botconfig.set_buy_prices(.1, 5, 500)
        self.assertContains(self.client.get(self.url), 'name="coins" value="1000"')
        self.post("prices", coins="500", dna="5,000", diamonds="500", minimum="50,000")
        self.assertEqual(botconfig.get_buy_prices(), {"coins": .05, "dna": 5, "diamonds": 500})
        self.assertEqual((purchase.price_for(1_000_000, 0, 0), botconfig.get_buy_min()), (50_000, 50_000))
        self.assertContains(self.client.get(self.url), 'name="coins" value="500"')
        self.assertContains(self.post("prices", coins="abc", dna="1", diamonds="1"), "باید عدد باشه")
        self.assertEqual(botconfig.get_buy_prices()["coins"], .05)

    def test_an_order_uses_the_price_saved_by_the_other_process(self):
        from bio_lab.models import BotConfig

        botconfig.set_buy_prices(.1, 5, 500)
        BotConfig.objects.filter(id=1).update(buy_price_per_gold=.05)   # this process still holds .1
        req = purchase.create_pending(User.objects.create(id=5), 2_000_000, 0, 0)
        self.assertEqual(req.price_toman, 100_000)

    def test_packs(self):
        self.post("pack", id=0, title="پک", emoji="💎", coins="1,000,000", diamonds="200", dna="", price_toman="150,000", discount_percent="20")
        p = PurchasePack.objects.get()
        self.assertEqual((p.coins, p.diamonds, p.dna, p.price_toman, p.discount_percent, p.emoji), (1_000_000, 200, 0, 150_000, 20, "💎"))
        self.assertContains(self.client.get(self.url, {"pack": p.id}), "ویرایش پک «پک»")
        self.post("pack", id=p.id, title="پک نو", coins="5", price_toman="9000", sort_order="7")
        p.refresh_from_db()
        self.assertEqual((p.title, p.coins, p.diamonds, p.price_toman, p.sort_order), ("پک نو", 5, 0, 9000, 7))
        self.post("pack_toggle", id=p.id)
        self.assertFalse(PurchasePack.objects.get().active)
        r = self.post("pack", id=p.id, title="خالی", price_toman="9000")   # what was typed stays in the form
        self.assertContains(r, "حداقل یکی از")
        self.assertContains(r, 'value="خالی"')
        self.post("pack_delete", id=p.id)
        self.assertFalse(PurchasePack.objects.exists())

    def test_items(self):
        self.item(offer_cadence="daily", offer_period_limit=2, is_offer=1, offer_ends_at="2027-01-01T12:00", offer_discount=30)
        it = ShopItem.objects.get()
        self.assertEqual(json.loads(it.contents_json), [{"type": "coins", "amount": 500_000}, {"type": "speedup", "minutes": 60, "count": 2}])
        self.assertEqual((it.price_toman, it.offer_cadence, it.offer_period_limit, it.is_offer, it.offer_discount), (99_000, "daily", 2, True, 30))
        page = self.client.get(self.url, {"item": it.id})
        self.assertContains(page, "2027-01-01T12:00")
        self.item(id=it.id, title="دیگه", price_toman="", price_diamonds="40")
        it.refresh_from_db()
        self.assertEqual((it.title, it.price_toman, it.price_diamonds, it.offer_cadence, it.is_offer, it.offer_ends_at), ("دیگه", 0, 40, "", False, None))
        self.post("item_toggle", id=it.id)
        self.assertFalse(ShopItem.objects.get().is_active)
        self.post("item_delete", id=it.id)
        self.assertFalse(ShopItem.objects.exists())

    def test_every_content_the_editor_offers_can_be_given(self):
        from panel import shop as page

        rows = [{"type": k["type"], **{n: (c[0][0] if c and d not in [x[0] for x in c] else d) for n, _l, c, d in k["fields"]}} for k in page.content_kinds()]
        self.item(contents=json.dumps(rows))
        contents = json.loads(ShopItem.objects.get().contents_json)
        self.assertEqual(len(contents), len(rows))
        self.assertNotIn("—", itemshop.content_summary(contents))
        self.assertEqual(len(itemshop.grant_contents(User.objects.create(id=6), contents)), len(rows))

    def test_mistakes_change_nothing(self):
        for bad in ({"title": " "}, {"price_toman": ""}, {"price_coins": "5"}, {"contents": "[]"}, {"contents": "{"}, {"contents": '[{"type":"skin","key":"homa_exclusive"}]'},
                    {"contents": '[{"type":"coins","amount":-5}]'}, {"contents": '[{"type":"chest","tier":"nope","count":1}]'}, {"offer_cadence": "yearly"},
                    {"price_toman": "", "price_diamonds": "5", "offer_cadence": "daily"}):
            self.assertEqual(self.item(**bad).status_code, 200)
            self.assertFalse(ShopItem.objects.exists(), bad)

    def test_a_skin_already_inside_stays(self):
        skin = {"type": "skin", "key": "homa_exclusive"}
        it = ShopItem.objects.create(title="a", price_toman=5, contents_json=json.dumps([skin]))
        self.item(id=it.id, contents=json.dumps([skin]))
        self.assertEqual(json.loads(ShopItem.objects.get().contents_json), [skin])

    def test_the_bots_builder_stores_a_plain_emoji(self):
        """Its draft starts from a premium `<tg-emoji>` tag, longer than the column (PostgreSQL refused it)."""
        tag = '<tg-emoji emoji-id="5395654722612903090">🎁</tg-emoji>'
        draft = {"title": "x", "emoji": tag, "price_diamonds": 5, "contents": [{"type": "coins", "amount": 1}]}
        it = itemshop.create_item_from_draft(draft)
        self.assertEqual(it.emoji, "🎁")
        self.assertEqual(itemshop.update_item_from_draft(it.id, draft).emoji, "🎁")
        self.assertEqual(shop.add_catalog_item("x", tag, draft["contents"], 5, "diamonds").emoji, "🎁")
        self.assertEqual(itemshop.plain_emoji("<tg-emoj"), "🎁")

    def test_a_running_sale_does_not_leak_into_the_edit_line(self):
        from types import SimpleNamespace

        from game import globalsale

        p = purchase.create_pack("x", 5, 0, 0, 100_000, 10)
        with patch.object(globalsale, "active_sync", return_value=SimpleNamespace(percent=50, reason="", ends_at=None)):
            got = purchase.get_pack(p["id"])
        self.assertEqual((got["price"], got["list_price"], got["own_discount"]), (50_000, 100_000, 10))
        with self.assertRaises(GameError):
            purchase.update_pack(p["id"], "x", 0, 0, 0, 5, 0)

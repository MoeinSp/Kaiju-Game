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
        self.url, self.list = reverse("panel:shop"), reverse("panel:offers")
        self.addCleanup(botconfig._cache.clear)

    def post(self, action, **data):
        """`pack` / `item` are the two forms, `prices` the free-amount page, the rest the cards of the list."""
        url = reverse(f"panel:offer_{action}", args=[data.pop("id")]) if action in ("pack", "item") else self.url if action == "prices" else self.list
        return self.client.post(url, {"action": action, **data}, follow=True)

    def item(self, **over):
        data = {"id": 0, "title": "افر", "emoji": "🎁", "price_toman": "99,000", "offer_period_limit": 1,
                "contents": json.dumps([{"type": "coins", "amount": "۵۰۰٬۰۰۰"}, {"type": "speedup", "minutes": "60", "count": 2}])}
        return self.post("item", **{**data, **over})

    def test_strangers_are_sent_to_login(self):
        self.client.logout()
        for url in (self.url, self.list, reverse("panel:offer_item", args=[0]), reverse("panel:offer_pack", args=[0])):
            self.assertIn("login", self.client.get(url).url)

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
        self.assertContains(self.client.get(reverse("panel:offer_pack", args=[p.id])), "ویرایش پک «پک»")
        self.post("pack", id=p.id, title="پک نو", coins="5", price_toman="9000", sort_order="7")
        p.refresh_from_db()
        self.assertEqual((p.title, p.coins, p.diamonds, p.price_toman, p.sort_order), ("پک نو", 5, 0, 9000, 7))
        self.post("toggle_pack", id=p.id)
        self.assertFalse(PurchasePack.objects.get().active)
        r = self.post("pack", id=p.id, title="خالی", price_toman="9000")   # what was typed stays in the form
        self.assertContains(r, "حداقل یکی از")
        self.assertContains(r, 'value="خالی"')
        self.post("delete_pack", id=p.id)
        self.assertFalse(PurchasePack.objects.exists())

    def test_items(self):
        self.item(offer_cadence="daily", offer_period_limit=2, is_offer=1, offer_ends_at="2027-01-01T12:00", offer_discount=30)
        it = ShopItem.objects.get()
        self.assertEqual(json.loads(it.contents_json), [{"type": "coins", "amount": 500_000}, {"type": "speedup", "minutes": 60, "count": 2}])
        self.assertEqual((it.price_toman, it.offer_cadence, it.offer_period_limit, it.is_offer, it.offer_discount), (99_000, "daily", 2, True, 30))
        page = self.client.get(reverse("panel:offer_item", args=[it.id]))
        self.assertContains(page, "2027-01-01T12:00")
        self.item(id=it.id, title="دیگه", price_toman="", price_diamonds="40")
        it.refresh_from_db()
        self.assertEqual((it.title, it.price_toman, it.price_diamonds, it.offer_cadence, it.is_offer, it.offer_ends_at), ("دیگه", 0, 40, "", False, None))
        self.post("toggle_item", id=it.id)
        self.assertFalse(ShopItem.objects.get().is_active)
        self.post("delete_item", id=it.id)
        self.assertFalse(ShopItem.objects.exists())

    def test_every_content_the_editor_offers_can_be_given(self):
        from panel import shop as page

        rows = [{"type": k["type"], **{n: (c[0][0] if c and d not in [x[0] for x in c] else d) for n, _l, c, d in k["fields"]}} for k in page.content_kinds()]
        self.item(contents=json.dumps(rows))
        contents = json.loads(ShopItem.objects.get().contents_json)
        self.assertEqual(len(contents), len(rows))
        self.assertNotIn("—", itemshop.content_summary(contents))
        self.assertEqual(len(itemshop.grant_contents(User.objects.create(id=6), contents)), len(rows))

    def test_the_numbers_of_a_card(self):
        it = ShopItem.objects.create(title="افر", price_toman=90_000, offer_cadence="daily", offer_discount=10, contents_json=json.dumps(
            [{"type": "coins", "amount": 5}, {"type": "energy"}, {"type": "speedup", "minutes": 60, "count": 2}, {"type": "vip", "tier": "vip", "days": 7}]))
        page = self.client.get(self.list)
        self.assertContains(page, "الان توی فروشگاه")
        self.assertContains(page, "کارت سرعت · 1 ساعت")
        typed = {"id": it.id, "t0": "coins", "n0": "2,000,000", "t2": "speedup", "n2": "۳", "t3": "vip", "n3": "30", "price_toman": "120,000"}
        self.assertContains(self.post("quick_item", **typed), "ذخیره شد")
        it.refresh_from_db()
        self.assertEqual([c.get("amount") or c.get("count") or c.get("days") for c in json.loads(it.contents_json)], [2_000_000, None, 3, 30])
        self.assertEqual((it.price_toman, it.price_coins, it.offer_cadence, it.offer_discount), (120_000, 0, "daily", 10))
        before = it.contents_json
        # an old page after the contents were changed elsewhere, and typing mistakes: nothing moves
        for bad in ({"t0": "dna"}, {"t3": ""}, {"t4": "coins", "n4": "5"}, {"n0": "0"}, {"n2": "abc"}, {"price_toman": ""}):
            self.assertContains(self.post("quick_item", **{**typed, **bad}), "msg error")
            it.refresh_from_db()
            self.assertEqual((it.contents_json, it.price_toman), (before, 120_000), bad)

    def test_the_numbers_of_a_pack(self):
        p = purchase.create_pack("پک", 5, 0, 10, 100_000, 15, emoji="💎")
        self.post("quick_pack", id=p["id"], ncoins="7,000", ndiamonds="20", price_toman="80,000")
        row = PurchasePack.objects.get()
        self.assertEqual((row.coins, row.dna, row.diamonds, row.price_toman, row.discount_percent, row.emoji), (7000, 0, 20, 80_000, 15, "💎"))

    def test_a_copy_is_off_until_the_owner_turns_it_on(self):
        self.item(offer_cadence="weekly")
        first = ShopItem.objects.get()
        self.assertContains(self.post("copy_item", id=first.id), "(کپی)")
        new = ShopItem.objects.exclude(id=first.id).get()
        self.assertEqual((new.is_active, new.contents_json, new.price_toman, new.offer_cadence), (False, first.contents_json, 99_000, "weekly"))
        self.item(id=new.id, title="نو", active="1")
        new.refresh_from_db()
        self.assertTrue(new.is_active)
        self.item(id=new.id, title="نو", active="0")
        new.refresh_from_db()
        self.assertFalse(new.is_active)

    def test_sales_and_halls_on_the_pages(self):
        from bio_lab.models import PurchaseRequest

        self.item()
        it = ShopItem.objects.get()
        for uid, status in ((5, "approved"), (6, "approved"), (7, "rejected")):
            PurchaseRequest.objects.create(user=User.objects.create(id=uid), status=status, shop_item=it, price_toman=5)
        self.assertContains(self.client.get(self.list), "2 فروش")
        from game import constants

        with patch.dict(constants.BUILDING_MAX_LEVEL_BY_TYPE, main_hall=7):
            self.assertEqual(self.client.get(reverse("panel:offer_item", args=[it.id])).context["halls"][-1], [7, 1.0])
        self.assertRedirects(self.client.get(reverse("panel:offer_item", args=[999])), self.list)
        self.assertRedirects(self.client.get(reverse("panel:offer_pack", args=[999])), self.list)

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

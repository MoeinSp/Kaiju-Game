"""«فروشگاه» as a short menu of categories, and «پک هفتگی هسته» (owner, 2027-01-01)."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from bio_lab.models import BotConfig, ForgeMaterials, PurchaseRequest, ShopItem, User
from bot import gates
from bot.handlers import private, store
from game import itemshop, paid_offers, purchase
from game.creature import GameError


def data(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def labels(markup):
    return [b.text for row in markup.inline_keyboard for b in row]


class Store(TestCase):
    def setUp(self):
        self.user = User.objects.create(id=71, first_name="ali", coins=5000, diamonds=900)
        self.tg = SimpleNamespace(id=71, first_name="ali", username="ali")
        self.gate = (8, None, None, True)
        self.enterContext(patch.object(private, "_menu_gate_sync", lambda _tg: self.gate))

    def view(self, cat="", group=True):
        return store.view(self.tg, cat, group)


class MenuTests(Store):
    def test_the_first_menu_is_short_and_the_same_in_a_group_and_the_dm(self):
        group, dm = self.view(), self.view(group=False)
        self.assertEqual(data(group["markup"]), ["menu:buy_open", "store:kaiju", "store:food", "store:guard", "menu:skin_wheel"])
        self.assertEqual(data(dm["markup"]), ["menu:buy_open", "store:kaiju", "store:food", "store:guard", "store:skin", "menu:me"])
        for text in (group["text"], dm["text"]):
            self.assertIn("5,000", text)
            self.assertIn("900", text)
            self.assertNotIn("انتخاب", text)

    def test_every_old_section_is_still_reachable(self):
        seen = set(data(self.view(group=False)["markup"]))
        for cat in store.CATEGORIES:
            seen |= set(data(self.view(cat, group=False)["markup"]))
        for spec in private._hub_specs("hub_shop"):
            if spec[1] != "shop":
                self.assertIn(f"menu:{spec[1]}", seen)
        self.assertTrue({"shop_buy:cap_small", "shop_buy:cap_medium", "shop_buy:cap_large"} <= seen)

    def test_every_shelf_goes_back_and_its_labels_fit(self):
        ShopItem.objects.create(title="بسته", price_diamonds=40, contents_json='[{"type": "coins", "amount": 1000}]')
        for cat in store.CATEGORIES:
            markup = self.view(cat)["markup"]
            self.assertEqual(data(markup)[-1], "menu:shop", cat)
            for row in markup.inline_keyboard:
                for b in row:
                    self.assertLessEqual(len(b.text), 30 if len(row) == 1 else 20, b.text)

    def test_prices_are_on_the_buttons(self):
        self.assertTrue(any("400 طلا" in text for text in labels(self.view("food")["markup"])))

    def test_packs_shelf_only_while_something_is_on_it(self):
        self.assertNotIn("store:packs", data(self.view()["markup"]))
        it = ShopItem.objects.create(title="بسته", price_toman=49_000, contents_json='[{"type": "coins", "amount": 1000}]')
        ShopItem.objects.create(title="تموم شده", price_toman=9, is_offer=True, offer_ends_at=timezone.now(), contents_json="[]")
        paid_offers.ensure_core_weekly_offer()   # sold in the buy store, not here
        self.assertIn("store:packs", data(self.view()["markup"]))
        page = self.view("packs")
        self.assertEqual(data(page["markup"]), [f"sitem_buy:{it.id}", "menu:shop"])
        self.assertIn("49,000 ت", labels(page["markup"])[0])
        self.assertIn("1,000 طلا", page["text"])

    def test_locked_sections_say_so_instead_of_opening(self):
        self.gate = (2, None, None, True)
        self.assertIn("store:lock:shield_shop", data(self.view("guard")["markup"]))
        self.gate = (2, "shield_shop", None, True)   # the story sends the player there
        self.assertIn("menu:shield_shop", data(self.view("guard")["markup"]))
        query = SimpleNamespace(data="store:lock:shield_shop", answer=AsyncMock())
        asyncio.run(store.callback(SimpleNamespace(callback_query=query), None))
        self.assertIn("سطح 3", query.answer.await_args.args[0])

    def test_a_newcomer_sees_only_what_is_open(self):
        self.gate = (1, None, 9, True)
        seen = data(self.view(group=False)["markup"])
        self.assertEqual(seen, ["menu:buy_open", "store:kaiju", "store:food", "menu:me"])

    def test_leaving_the_custom_amount_screen_forgets_the_question(self):
        ctx = SimpleNamespace(user_data={"awaiting_player_input": {"action": "shop_buy_qty"}})
        query = SimpleNamespace(data="store:food", answer=AsyncMock())
        with patch.object(store, "home", AsyncMock()) as home:
            asyncio.run(store.callback(SimpleNamespace(callback_query=query), ctx))
        home.assert_awaited_once()
        self.assertEqual(ctx.user_data, {})

    def test_a_strangers_tap_is_refused(self):
        for cat in store.CATEGORIES:
            self.assertTrue(gates.is_personal_callback(f"store:{cat}"))


class CorePackTests(Store):
    def setUp(self):
        super().setUp()
        self.item = paid_offers.ensure_core_weekly_offer()

    def test_price_and_contents(self):
        self.assertEqual(self.item.price_toman, 500_000)
        self.assertEqual(itemshop.content_summary(json.loads(self.item.contents_json)),
                         "10 هسته‌ی ستاره + 5× کارت سرعت 60 دقیقه + 5× 🐱 گربه (غذای هیولا)")
        self.item.price_toman = 400_000
        self.item.save()
        self.assertEqual(paid_offers.ensure_core_weekly_offer().price_toman, 400_000)   # the owner's edit stays
        self.assertEqual(ShopItem.objects.count(), 1)

    def test_stands_every_week_next_to_the_rotating_deal(self):
        others = [ShopItem.objects.create(title=f"w{i}", price_toman=5, offer_cadence="weekly", contents_json="[]") for i in range(3)]
        pool = paid_offers._pool("weekly")
        for week in range(1, 20):
            live = paid_offers._pick(pool, "weekly", f"w:2027-{week}")
            self.assertEqual(len(live), 2)
            self.assertEqual(live[0], self.item)
            self.assertIn(live[1], others)
        self.assertEqual(paid_offers.next_sale_text(self.item), "هفته‌ی بعد")

    def test_bought_once_a_week_and_the_cores_arrive(self):
        self.assertIn("پک هفتگی هسته — <code>500,000</code> تومان", self.view()["text"])
        BotConfig.objects.update_or_create(id=1, defaults={})
        with patch("game.botconfig.get_buy_card", return_value=("6037000000000000", "x")):
            req = purchase.create_item_pending(self.user, self.item.id)
        self.assertEqual(req.price_toman, 500_000)
        PurchaseRequest.objects.filter(pk=req.pk).update(status="pending")
        purchase.approve(req.id)
        self.assertEqual(ForgeMaterials.objects.get(user=self.user).star_cores, 10)
        self.assertNotIn("پک هفتگی هسته", self.view()["text"])
        with self.assertRaises(GameError):
            paid_offers.assert_buyable(self.user, self.item)

    def test_the_owner_can_edit_it_in_the_panel(self):
        from panel import shop as panel_shop

        panel_shop.save_item(self.item.pk, {"title": "پک هفتگی هسته", "price_toman": "600000", "offer_cadence": "weekly", "sort_order": "-1",
                                            "is_offer": "1", "offer_art": "hub_forge", "contents": '[{"type":"star_cores","amount":"12"}]'}, None)
        self.item.refresh_from_db()
        self.assertEqual((self.item.price_toman, self.item.sort_order, json.loads(self.item.contents_json)),
                         (600_000, -1, [{"type": "star_cores", "amount": 12}]))


class GroupRouteTests(TransactionTestCase):
    def test_back_to_the_shop_works_inside_a_group(self):
        from bot.utils import _group_keyboard

        chat = SimpleNamespace(type="supergroup", id=-5)
        markup = store.InlineKeyboardMarkup([[store.back_btn("menu:hub_shop")], [store.back_btn("menu:me")]])
        self.assertEqual(data(_group_keyboard(SimpleNamespace(effective_chat=chat), markup)), ["menu:hub_shop"])
        query = SimpleNamespace(data="menu:hub_shop", answer=AsyncMock(), message=None)
        update = SimpleNamespace(callback_query=query, effective_chat=chat, effective_user=SimpleNamespace(id=71))
        opened = AsyncMock()
        with patch("bot.gates.tap_refusal", return_value=None), patch.dict(private._MENU_ACTIONS, {"shop": opened}):
            asyncio.run(private.menu_callback(update, SimpleNamespace(user_data={})))
        opened.assert_awaited_once()

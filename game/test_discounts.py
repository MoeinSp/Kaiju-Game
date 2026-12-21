"""Discount codes on real-money orders (game/discounts.py)."""

import datetime
from unittest.mock import patch

from django.contrib.auth.models import User as Staff
from django.test import TestCase, override_settings
from django.utils import timezone

from bio_lab.models import BotConfig, Creature, DiscountCode, GlobalSale, PurchasePack, PurchaseRequest, ShopItem, StoreCreditLedger, User
from game import botconfig, discounts as dc, purchase, skin_sales
from game.creature import GameError

HOUR = datetime.timedelta(hours=1)


def raw(view):
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    return view


class CodeTests(TestCase):
    def setUp(self):
        dc._WRONG.clear()
        self.u = User.objects.create(id=701, lab_name="خریدار", username="Buyer")
        self.v = User.objects.create(id=702, lab_name="دومی")
        self.pack = PurchasePack.objects.create(title="پک طلا", coins=1_000, price_toman=200_000)
        self.item = ShopItem.objects.create(title="تخم", price_toman=90_000, contents_json='[{"type": "coins", "amount": 1000}]')

    def code(self, **kw):
        return dc.save({"code": "YALDA", "value": 25, "per_user": 1, **kw})

    def order(self, user=None):
        return purchase.create_pack_pending(user or self.u, self.pack.id)

    def paid(self, req):
        PurchaseRequest.objects.filter(pk=req.pk).update(status="approved")

    # ── the price ──
    def test_a_code_copied_from_a_persian_post_works(self):
        dc.save({"code": "Yalda20", "value": 50})
        for n, raw in enumerate(("\u2068Yalda20\u2069", "\u200fyalda20\u200e", " «Yalda20» ", "\ufeffYALDA۲۰", "\u202aYalda20\u202c")):
            user = User.objects.create(id=800 + n, lab_name="x")
            self.assertEqual(dc.apply(self.order(user).id, user.id, raw).discount_code, "YALDA20", ascii(raw))

    def test_percent_amount_cap_floor(self):
        self.code()
        req = dc.apply(self.order().id, 701, " yalda ")
        self.assertEqual((req.price_toman, req.discount_off, req.discount_code), (150_000, 50_000, "YALDA"))
        self.code(code="CAP", value=50, max_off=30_000)
        self.assertEqual(dc.apply(req.id, 701, "CAP").price_toman, 170_000)   # replaces, doesn't stack
        self.code(code="FIX", kind="amount", value=5_000_000)
        self.assertEqual(dc.apply(req.id, 701, "FIX").price_toman, dc.MIN_PAY)
        req = dc.remove(req.id, 701)
        self.assertEqual((req.price_toman, req.discount_off, req.discount_code, req.discount), (200_000, 0, "", None))

    def test_persian_spelling(self):
        self.code(code="يلدا ۱۴۰۵")
        self.assertEqual(DiscountCode.objects.get().code, "یلدا1405")
        self.assertEqual(dc.apply(self.order().id, 701, "یلدا۱۴۰۵").price_toman, 150_000)

    def test_a_changed_price_drops_the_old_gateway_page(self):
        self.code()
        req = self.order()
        PurchaseRequest.objects.filter(pk=req.pk).update(
            zibal_track_id=5, zibal_expires_at=timezone.now() + HOUR, status="awaiting_payment", payment_method="zibal")
        req = dc.apply(req.id, 701, "YALDA")
        self.assertEqual((req.zibal_track_id, req.status, req.payment_method), (None, "awaiting_receipt", ""))

    # ── who and what ──
    def test_products(self):
        gold = purchase.create_subscription_pending(self.u, "gold")
        self.assertEqual(gold.product, "vip:gold")
        self.code(targets=[f"pack:{self.pack.id}", "vip:silver"])
        with self.assertRaisesMessage(GameError, "پک طلا"):
            dc.apply(gold.id, 701, "YALDA")
        self.assertTrue(dc.apply(self.order().id, 701, "YALDA").discount_off)
        row = DiscountCode.objects.get()
        dc.save({"code": "YALDA", "value": 25, "targets": ["vip"]}, row)
        self.assertTrue(dc.apply(purchase.create_subscription_pending(self.v, "gold").id, 702, "YALDA").discount_off)
        with patch.object(botconfig, "get_buy_prices", return_value={"coins": 1, "dna": 0, "diamonds": 100}), \
                patch.object(botconfig, "get_buy_min", return_value=0):
            self.assertEqual(purchase.create_pending(self.u, 5_000, 0, 0).product, "custom:coins")
            self.assertEqual(purchase.create_pending(self.u, 5_000, 0, 10).product, "custom:mix")
        self.assertEqual(purchase.create_item_pending(self.u, self.item.id).product, f"item:{self.item.id}")

    def test_unknown_targets_are_dropped(self):
        self.assertEqual(self.code(targets=["pack", f"pack:{self.pack.id}", "zzz", "pack:999"]).targets, ["pack"])

    def test_exclusive_skin_only_when_ticked(self):
        c = Creature.objects.create(owner=self.u, name="هما", element="electric", rarity="common", level=3)
        skin_sales.set_open(True)
        req = skin_sales.order(self.u, "homa_exclusive")
        self.code()
        with self.assertRaises(GameError):
            dc.apply(req.id, 701, "YALDA")
        self.code(code="SKIN", value=10, targets=["skin"])
        req = dc.apply(req.id, 701, "SKIN")
        self.assertEqual(req.price_toman, skin_sales.PRICE * 9 // 10)
        self.assertEqual(skin_sales.order(self.u, "homa_exclusive").id, req.id)   # the same order comes back
        self.assertIsNotNone(c)

    def test_conditions(self):
        req = self.order()
        now = timezone.now()
        for kw, text in (({"min_order": 300_000}, "300,000"), ({"starts_at": now + HOUR}, "شروع نشده"), ({"only_user": 702}, "درست نیست")):
            DiscountCode.objects.all().delete()
            self.code(**kw)
            with self.assertRaisesMessage(GameError, text):
                dc.apply(req.id, 701, "YALDA")
        DiscountCode.objects.all().delete()
        row = self.code(ends_at=now + HOUR, only_user="@buyer", first_buy=True)
        self.assertEqual(row.only_user_id, 701)
        self.assertTrue(dc.apply(req.id, 701, "YALDA").discount_off)
        dc.remove(req.id, 701)
        self.paid(purchase.create_item_pending(self.u, self.item.id))
        req = self.order()
        with self.assertRaisesMessage(GameError, "اولین خرید"):
            dc.apply(req.id, 701, "YALDA")
        DiscountCode.objects.update(ends_at=now - HOUR)
        with self.assertRaisesMessage(GameError, "تموم شده"):
            dc.apply(req.id, 701, "YALDA")
        self.assertFalse(dc.any_live())

    def test_running_sale(self):
        GlobalSale.objects.create(percent=20, starts_at=timezone.now() - HOUR, ends_at=timezone.now() + HOUR)
        req = self.order()
        self.assertEqual((req.price_toman, req.sale_percent), (160_000, 20))
        row = self.code()
        with self.assertRaisesMessage(GameError, "جمع نمی‌شه"):
            dc.apply(req.id, 701, "YALDA")
        dc.save({"code": "YALDA", "value": 25, "on_sale": True}, row)
        self.assertEqual(dc.apply(req.id, 701, "YALDA").price_toman, 120_000)

    def test_limits(self):
        self.code(max_uses=1)
        mine = dc.apply(self.order().id, 701, "YALDA")
        theirs = self.order(self.v)
        with self.assertRaisesMessage(GameError, "ظرفیت"):   # held while the first is being paid
            dc.apply(theirs.id, 702, "YALDA")
        PurchaseRequest.objects.filter(pk=mine.pk).update(discount_at=timezone.now() - dc.HOLD * 2)
        self.assertTrue(dc.apply(theirs.id, 702, "YALDA").discount_off)
        self.paid(theirs)
        with self.assertRaisesMessage(GameError, "برداشته شد"):   # the late one is told before paying
            dc.settle(mine.id, 701)
        mine.refresh_from_db()
        self.assertEqual((mine.price_toman, mine.discount_code), (200_000, ""))

    def test_once_per_player(self):
        self.code()
        self.paid(dc.apply(self.order().id, 701, "YALDA"))
        with self.assertRaisesMessage(GameError, "قبلاً"):
            dc.apply(self.order().id, 701, "YALDA")
        DiscountCode.objects.update(per_user=0)
        self.assertTrue(dc.apply(self.order().id, 701, "YALDA").discount_off)

    def test_guessing_is_slowed(self):
        self.code()
        req = self.order()
        for _ in range(dc.WRONG_TRIES):
            with self.assertRaisesMessage(GameError, "درست نیست"):
                dc.apply(req.id, 701, "NOPE")
        with self.assertRaisesMessage(GameError, "چند دقیقه"):
            dc.apply(req.id, 701, "YALDA")

    def test_not_someone_elses_or_a_closed_order(self):
        self.code()
        req = self.order()
        with self.assertRaises(GameError):
            dc.apply(req.id, 702, "YALDA")
        PurchaseRequest.objects.filter(pk=req.pk).update(status="pending")
        with self.assertRaises(GameError):
            dc.apply(req.id, 701, "YALDA")

    # ── paying ──
    def test_settle_keeps_the_price_for_a_while(self):
        self.code(ends_at=timezone.now() + HOUR)
        req = dc.apply(self.order().id, 701, "YALDA")
        DiscountCode.objects.update(ends_at=timezone.now() - HOUR)
        dc.settle(req.id, 701)
        DiscountCode.objects.update(active=False)
        with self.assertRaisesMessage(GameError, "200,000"):
            dc.settle(req.id, 701)

    def test_store_credit_and_sales_numbers(self):
        self.code()
        User.objects.filter(pk=701).update(store_credit_toman=150_000)
        req = dc.apply(self.order().id, 701, "YALDA")
        res = purchase.pay_with_store_credit(req.id, 701)
        self.assertEqual((res["price"], res["code"], res["code_off"]), (150_000, "YALDA", 50_000))
        self.u.refresh_from_db()
        self.assertEqual(self.u.store_credit_toman, 0)
        self.assertEqual(StoreCreditLedger.objects.filter(user=self.u).count(), 1)
        rep = dc.report()[0]
        self.assertEqual((rep["used"], rep["sold"], rep["given"], rep["buyers"]), (1, 150_000, 50_000, 1))
        with self.assertRaises(GameError):
            dc.delete(rep["row"].pk)
        self.assertIn("YALDA", purchase.ops_approved_html(res))

    def test_gateway_gets_the_lowered_price(self):
        self.code()
        req = dc.apply(self.order().id, 701, "YALDA")
        with patch.object(botconfig, "zibal_ready", return_value=True), \
                patch.object(botconfig, "get_zibal_merchant", return_value="zibal"), \
                patch.object(purchase, "public_base_url", return_value="https://x.test"), \
                patch("game.zibal.request_payment", return_value=77) as call:
            purchase.start_zibal(req.id, 701)
        self.assertIn(1_500_000, list(call.call_args.kwargs.values()) + list(call.call_args.args))   # Rial

    # ── making codes ──
    def test_bad_input(self):
        self.code()
        for kw in ({"code": "yalda"}, {"code": "a"}, {"code": "<b>x"}, {"code": "P1", "value": 0}, {"code": "PCT", "value": 99},
                   {"code": "AMT", "kind": "amount", "value": 500}, {"code": "NUM", "value": "abc"}, {"code": "USR", "only_user": "@nobody"},
                   {"code": "OLD", "ends_at": timezone.now() - HOUR}):
            with self.assertRaises(GameError, msg=str(kw)):
                self.code(**kw)
        self.assertEqual(DiscountCode.objects.count(), 1)
        self.assertEqual(len(self.code(code="").code), 8)

    def test_mini_app(self):
        from telgame_site.mini.api import shop

        req = self.order()
        self.assertFalse(shop._pay_info(req, self.u)["codes"])
        self.code()
        self.assertTrue(shop._pay_info(req, self.u)["codes"])
        out = raw(shop.paid_code)(None, self.u, {"id": req.id, "code": "yalda"})
        self.assertEqual((out["price"], out["off"], out["code"]), (150_000, 50_000, "YALDA"))
        out = raw(shop.paid_code)(None, self.u, {"id": req.id, "code": ""})
        self.assertEqual((out["price"], out["off"], out["code"]), (200_000, 0, ""))


@override_settings(ALLOWED_HOSTS=["*"])
class PanelTests(TestCase):
    def setUp(self):
        self.client.force_login(Staff.objects.create_superuser("boss", password="x"))
        User.objects.create(id=701, lab_name="خریدار")
        self.pack = PurchasePack.objects.create(title="پک طلا", coins=1_000, price_toman=200_000)

    def post(self, **kw):
        return self.client.post("/panel/discounts/", {"action": "save", "id": 0, "kind": "percent", "per_user": 1, **kw}, follow=True)

    def test_make_edit_switch_delete(self):
        r = self.post(code="nowruz", value="20", max_off="50,000", targets=[f"pack:{self.pack.id}"], ends_at="2099-01-02T10:30")
        self.assertContains(r, "NOWRUZ")
        self.assertContains(r, "پک طلا")
        row = DiscountCode.objects.get()
        self.assertEqual((row.max_off, timezone.localtime(row.ends_at).hour), (50_000, 10))
        self.assertContains(self.client.get(f"/panel/discounts/?edit={row.id}"), "2099-01-02T10:30")
        self.post(id=row.id, code="NOWRUZ", value="30", ends_at="2099-01-02T10:30")
        row.refresh_from_db()
        self.assertEqual((row.value, row.targets), (30, []))
        for action, on in (("off", False), ("on", True)):
            self.client.post("/panel/discounts/", {"action": action, "id": row.id})
            row.refresh_from_db()
            self.assertEqual(row.active, on)
        self.client.post("/panel/discounts/", {"action": "delete", "id": row.id})
        self.assertFalse(DiscountCode.objects.exists())

    def test_a_mistake_keeps_the_form(self):
        r = self.post(code="KEEPME", value="500")
        self.assertContains(r, "KEEPME")
        self.assertFalse(DiscountCode.objects.exists())

    def test_staff_only(self):
        self.client.logout()
        self.assertEqual(self.client.get("/panel/discounts/").status_code, 302)


class BotScreenTests(TestCase):
    def test_draft_to_code(self):
        from bot.handlers import discount_admin as da

        BotConfig.objects.get_or_create(id=1)
        d = da._new_draft()
        for field, value in (("code", "bot20"), ("value", "۲۰"), ("hours", "24"), ("max_uses", "10")):
            da._set(d, field, value)
        d["targets"] = ["vip"]
        text, _kb = da._draft_screen(d)
        self.assertIn("20٪", text)
        row = da._create_sync(d)
        self.assertEqual((row.code, row.kind, row.value, row.max_uses, row.targets), ("BOT20", "percent", 20, 10, ["vip"]))
        self.assertIn("BOT20", da._view_sync(row.id)[0])
        self.assertIn("کد جدید", str(da._panel_sync()[1]))
        da._set(d, "value", "20000")
        d["code"] = ""
        self.assertEqual(da._create_sync(d).kind, "amount")

    def test_order_screen_buttons(self):
        from bot.handlers import purchase as bp

        u = User.objects.create(id=701, lab_name="x")
        pack = PurchasePack.objects.create(title="پک", coins=1_000, price_toman=200_000)
        req = purchase.create_pack_pending(u, pack.id)
        self.assertEqual(bp._code_rows(req), [])
        dc.save({"code": "ONE", "value": 10})
        self.assertIn("buy_code:", str(bp._code_rows(req)))
        req = dc.apply(req.id, 701, "ONE")
        self.assertIn("buy_codeoff:", str(bp._code_rows(req)))
        self.assertIn("180,000", purchase.payment_choice_html(req))
        self.assertIn("ONE", purchase.receipt_instructions_html(req))

"""Silver → gold: the silver days left come off the price (owner 2026-12-30)."""
import datetime
import json

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import PurchaseRequest, SubscriptionDiscount, User
from bot.handlers import subscription as screen
from game import purchase
from game import subscription as S
from telgame_site.mini.api import shop

DAY = datetime.timedelta(days=1)


class UpgradeTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=901, first_name="x", lab_name="x")

    def give(self, tier, days):
        User.objects.filter(id=901).update(subscription_tier=tier, subscription_until=timezone.now() + days * DAY)
        self.u.refresh_from_db()

    def left(self):
        self.u.refresh_from_db()
        return (self.u.subscription_until - timezone.now()) / DAY

    def pay(self, req):
        PurchaseRequest.objects.filter(id=req.id).update(status="pending")
        return purchase.approve(req.id)

    def test_nothing_to_upgrade(self):
        self.assertIsNone(S.upgrade_quote(self.u))
        self.assertEqual(purchase.create_subscription_pending(self.u, "gold").price_toman, 500_000)
        for tier, days in (("gold", 5), ("silver", -1)):
            self.give(tier, days)
            self.assertIsNone(S.upgrade_quote(self.u))

    def test_the_price_and_the_days(self):
        for days, price, gold in ((30, 400_000, 30), (15, 450_000, 30), (1, 496_000, 30), (90, 400_000, 42)):
            self.give("silver", days)
            req = purchase.create_subscription_pending(self.u, "gold")
            self.assertEqual(req.price_toman, price, days)
            self.assertIn("ارتقا", purchase.request_summary(req))
            res = self.pay(req)
            self.assertAlmostEqual(self.left(), gold, delta=0.01)
            self.assertEqual((self.u.subscription_tier, res["sub_days"]), ("gold", gold))
            self.assertIn("روز طلایی", purchase.player_approved_html(res))

    def test_the_same_worth_as_before(self):
        """Paying the difference is never better or worse than the old «silver days turn into gold days»."""
        for days in (3, 12, 30, 75):
            self.give("silver", days)
            q = S.upgrade_quote(self.u)
            worth_paid = q["price"] / 500_000 * 30 + days * 0.2
            self.assertAlmostEqual(worth_paid, 30 + max(0, days - 30) * 0.2, delta=0.07)

    def test_a_receipt_that_is_approved_late(self):
        self.give("silver", 10)
        req = purchase.create_subscription_pending(self.u, "gold")
        self.give("silver", 8)
        self.pay(req)
        self.assertAlmostEqual(self.left(), 30, delta=0.01)
        self.give("silver", 2)
        req = purchase.create_subscription_pending(self.u, "gold")
        self.give("silver", -1)       # ran out while waiting
        self.pay(req)
        self.assertAlmostEqual(self.left(), 30, delta=0.01)

    def test_gold_came_in_between(self):
        self.give("silver", 30)
        req = purchase.create_subscription_pending(self.u, "gold")
        self.give("gold", 10)
        self.pay(req)
        self.assertAlmostEqual(self.left(), 10 + 24, delta=0.02)   # 400,000 of 500,000

    def test_a_running_discount(self):
        now = timezone.now()
        SubscriptionDiscount.objects.create(tier="gold", percent=50, starts_at=now - DAY, ends_at=now + DAY)
        self.give("silver", 30)
        req = purchase.create_subscription_pending(self.u, "gold")
        self.assertEqual((req.price_toman, req.sale_percent), (200_000, 50))

    def test_a_present_and_a_silver_renewal_stay_as_they_were(self):
        friend = User.objects.create(id=902, first_name="y", lab_name="y")
        self.give("silver", 10)
        req = purchase.create_subscription_pending(self.u, "gold", gift_to=friend)
        self.assertEqual((req.price_toman, req.upgrade_days), (500_000, None))
        self.pay(req)
        friend.refresh_from_db()
        self.assertEqual(friend.subscription_tier, "gold")
        self.pay(purchase.create_subscription_pending(self.u, "silver"))
        self.assertAlmostEqual(self.left(), 40, delta=0.01)

    def test_the_screens(self):
        self.give("silver", 15)
        info = S.get_subscription_info(self.u) | {"prices": screen._prices_sync(), "upgrade": S.upgrade_quote(self.u), "pass_skin": "x" * 150}
        text = screen._render_subscription_text(info)
        self.assertIn("450,000", text)
        self.assertLessEqual(len(__import__("re").sub("<[^>]+>", "", text)), 1024)
        labels = [b.text for r in screen._render_subscription_keyboard(info).inline_keyboard for b in r]
        self.assertTrue(any("ارتقا به طلایی" in x for x in labels) and any("تمدید نقره‌ای" in x for x in labels), labels)
        card, keyboard = screen._upgrade_card(info, "menu:subscription")
        for part in ("500,000", "50,000", "450,000", "30 روز طلایی"):
            self.assertIn(part, card)
        self.assertEqual(keyboard.inline_keyboard[0][0].callback_data, "sub_up")
        self.assertEqual(json.loads(json.dumps(shop._vip_data(self.u)["upgrade"])), {"price": 450_000, "full": 500_000, "off": 50_000, "days": 30})
        self.give("gold", 15)
        self.assertIsNone(shop._vip_data(self.u)["upgrade"])

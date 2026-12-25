"""The owner charges a player's wallet from the bot's user page (2026-12-25)."""
from django.test import TestCase

from bio_lab.models import PurchaseRequest, StoreCreditLedger, User
from game import botconfig, moderation, purchase
from game.creature import GameError


class AdminWallet(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=77, coins=0, diamonds=0)

    def money(self):
        self.u.refresh_from_db()
        return self.u.store_credit_toman

    def test_charge_and_take_back(self):
        user, now = moderation.grant_resource("77", "wallet", 50_000)
        self.assertEqual((now, user.store_credit_toman, self.money()), (50_000,) * 3)
        moderation.deduct_resource("77", "wallet", 20_000)
        for bad in (lambda: moderation.deduct_resource("77", "wallet", 30_001), lambda: moderation.grant_resource("77", "wallet", 0),
                    lambda: moderation.grant_resource("77", "wallet", 2_000_000_000)):
            with self.assertRaises(GameError):
                bad()
        self.assertEqual(self.money(), 30_000)
        self.assertEqual(list(StoreCreditLedger.objects.order_by("id").values_list("amount_toman", "reason")),
                         [(50_000, "admin_adjust"), (-20_000, "admin_adjust")])

    def test_it_pays_an_order_and_is_not_a_sale(self):
        moderation.grant_resource("77", "wallet", 60_000)
        botconfig.set_buy_prices(.05, 5, 500)
        botconfig.set_buy_min(0)
        self.addCleanup(botconfig._cache.clear)
        req = purchase.create_pending(self.u, 0, 0, 100)
        purchase.pay_with_store_credit(req.id, user_id=77)
        self.assertEqual(self.money(), 60_000 - req.price_toman)
        self.assertEqual((req.price_toman, self.u.diamonds), (50_000, 100))
        self.assertFalse(PurchaseRequest.objects.filter(purchase.REAL_SALES, id=req.id).exists())

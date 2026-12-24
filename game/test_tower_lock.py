"""The tower fight and the locks outside a transaction (server, 2026-12-24)."""
from unittest.mock import AsyncMock, patch

from django.db.transaction import TransactionManagementError
from django.test import TransactionTestCase

from bio_lab.models import Creature, PurchaseRequest, User
from game import mugen_tower


class TowerFight(TransactionTestCase):
    def setUp(self):
        self.u = User.objects.create(id=901, energy=30)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", element="fire", level=30, is_active=True)

    def test_local_db_is_as_strict_as_the_server(self):
        with self.assertRaises(TransactionManagementError):
            User.objects.select_for_update().get(id=901)

    def test_fight_runs_and_pays(self):
        res = mugen_tower.fight_mugen_floor(self.u, self.c)
        self.assertTrue(res["won"])
        self.u.refresh_from_db()
        self.assertEqual(self.u.mugen_tower_floor, 2)
        self.assertGreater(self.u.coins, 0)

    def test_a_failure_takes_nothing(self):
        with patch.object(mugen_tower, "add_xp", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            mugen_tower.fight_mugen_floor(self.u, self.c)
        self.u.refresh_from_db()
        self.assertEqual((self.u.energy, self.u.mugen_tower_floor), (30, 1))


class GiftReceipt(TransactionTestCase):
    async def test_receipt_of_a_gift_reaches_the_owner(self):
        from bot.handlers import purchase as handler

        buyer = await User.objects.acreate(id=902, lab_name="خریدار")
        other = await User.objects.acreate(id=903, lab_name="گیرنده")
        made = await PurchaseRequest.objects.acreate(user=buyer, gift_to=other, price_toman=1000, status="pending",
                                                     subscription_tier="gold")
        req = await PurchaseRequest.objects.aget(id=made.id)      # the receiver's row is not loaded yet
        with patch.object(handler, "_forward_receipt_media", new=AsyncMock()) as send, \
                patch("game.ops_hub.send_photo", new=AsyncMock()):
            self.assertTrue(await handler.deliver_receipt_review(AsyncMock(), buyer, req, "file"))
        self.assertIn("گیرنده", send.call_args_list[0].args[4])

"""The bank says where the gold is once today's withdraw limit is used up (player report, 2026-12-25)."""
from django.test import TestCase

from bio_lab.models import Building, User
from bot.handlers.buildings import _bank_nothing_left, _bank_text
from game import bank


class BankText(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=77001, first_name="t", coins=0, bank_gold=766_633)
        Building.objects.update_or_create(owner=self.u, building_type="trade_hall", defaults={"level": 2})

    def test_out_and_back_in_keeps_every_coin_and_explains_the_limit(self):
        self.assertNotIn("🔒", _bank_text(2, bank.snapshot(self.u, 2)))
        bank.withdraw_to_wallet(self.u, 2)
        bank.deposit_from_wallet(self.u, 2, 400_000)
        self.u.refresh_from_db()
        self.assertEqual((self.u.coins, self.u.bank_gold), (0, 766_633))
        info = bank.snapshot(self.u, 2)
        text = _bank_text(2, info)
        self.assertIn("<code>400,000</code> از <code>400,000</code> استفاده شده", text)
        self.assertIn("🔒", text)
        self.assertNotIn("از سقف امروز", text)
        self.assertIn("12 شب", _bank_nothing_left(info, "out"))

    def test_an_empty_bank_shows_no_lock(self):
        User.objects.filter(pk=self.u.pk).update(bank_gold=0)
        self.u.refresh_from_db()
        self.assertNotIn("🔒", _bank_text(2, bank.snapshot(self.u, 2)))

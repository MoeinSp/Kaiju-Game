"""Offers by main hall, the small extras in every offer, and buyers without newcomer limits (owner 2027-01-01)."""
import json
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import Building, PurchaseRequest, ShopItem, User
from game import (account_transfer, bank, constants, fortune, itemshop, offer_gift, paid_offers, purchase, story,
                  transfer)
from game.creature import GameError

GOODS = [{"type": "coins", "amount": 1_000_000}, {"type": "dna", "amount": 20_000}, {"type": "diamonds", "amount": 80}]


class Base(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=5, coins=0, dna_fragments=0, diamonds=0)

    def hall(self, level, user=None):
        Building.objects.update_or_create(owner=user or self.u, building_type=constants.MAIN_BUILDING, defaults={"level": level})

    def offer(self, contents=GOODS, **kw):
        return ShopItem.objects.create(**{**dict(title="افر", price_toman=100_000, contents_json=json.dumps(contents)), **kw})

    def buy(self, item, user=None, gift_to=None):
        req = purchase.create_item_pending(user or self.u, item.id, gift_to=gift_to)
        PurchaseRequest.objects.filter(id=req.id).update(status="pending")
        return purchase.approve(req.id)


class ByHall(Base):
    def test_half_at_the_first_hall_full_at_the_last_even_steps_between(self):
        self.assertEqual([round(constants.offer_hall_scale(n), 6) for n in range(0, 8)], [.5, .5, .6, .7, .8, .9, 1, 1])

    def test_a_seventh_hall_needs_no_other_change(self):
        with patch.dict(constants.BUILDING_MAX_LEVEL_BY_TYPE, main_hall=7):
            scale = [constants.offer_hall_scale(n) for n in range(1, 8)]
            self.assertEqual((scale[0], scale[-1]), (.5, 1))
            self.assertEqual(len({round(b - a, 9) for a, b in zip(scale, scale[1:])}), 1)
            self.assertIn("سطح 7 = 100٪", itemshop.hall_note(6))
            self.assertEqual(itemshop.hall_note(7), "")

    def test_shown_ordered_and_paid_are_the_same_amount(self):
        self.hall(3)
        item = self.offer(offer_cadence="daily")
        deal, = paid_offers.list_for_user(self.u)["daily"]
        self.assertIn("700,000 طلا + 14,000 دی‌ان‌ای + 80", deal["gets"])
        self.assertIn("سطح 3 = 70٪", deal["hall_note"])
        self.buy(item)
        self.u.refresh_from_db()
        self.assertEqual((self.u.coins, self.u.dna_fragments, self.u.diamonds), (700_000, 14_000, 80))

    def test_an_open_order_follows_the_hall_up(self):
        item = self.offer()
        first = purchase.create_item_pending(self.u, item.id)
        self.assertEqual(purchase.item_snapshot(first)["contents"][0]["amount"], 500_000)
        self.hall(6)
        again = purchase.create_item_pending(self.u, item.id)
        self.assertEqual((again.id, purchase.item_snapshot(again)["contents"]), (first.id, GOODS))

    def test_a_gift_is_what_the_buyer_saw(self):
        friend = User.objects.create(id=6, coins=0)
        self.hall(6)
        self.buy(self.offer(), gift_to=friend)
        friend.refresh_from_db()
        self.assertEqual(friend.coins, 1_000_000)

    def test_the_owners_gift_and_diamond_offers_too_but_not_plain_items(self):
        self.hall(1)
        offer_gift.gift(self.u, "item", self.offer().id)
        self.assertEqual(self.u.coins, 500_000)
        itemshop.buy(self.u, self.offer(price_toman=0, is_offer=True).id)
        self.u.refresh_from_db()
        self.assertEqual(self.u.coins, 1_000_000)
        itemshop.buy(self.u, self.offer(price_toman=0).id)
        self.u.refresh_from_db()
        self.assertEqual(self.u.coins, 2_000_000)


class Extras(Base):
    def test_every_offer_gets_a_little_of_both_once(self):
        small, big = self.offer(), self.offer(price_toman=500_000)
        has_cards = self.offer([{"type": "speedup", "minutes": 30, "count": 9}])
        skin = self.offer([{"type": "skin", "key": "x"}])
        plain = self.offer(price_toman=0)
        self.assertEqual(len(paid_offers.add_extras()), 3)
        self.assertEqual(paid_offers.add_extras(), [])
        got = {it.id: [(c["type"], c.get("count")) for c in json.loads(it.contents_json)] for it in ShopItem.objects.all()}
        self.assertEqual(got[small.id][-2:], [("speedup", 2), ("xp_capsule", 2)])
        self.assertEqual(got[big.id][-2:], [("speedup", 5), ("xp_capsule", 5)])
        self.assertEqual(got[has_cards.id], [("speedup", 9), ("xp_capsule", 2)])
        self.assertEqual(len(got[skin.id]), 1)
        self.assertEqual(len(got[plain.id]), 3)
        self.assertIn("گربه (غذای هیولا)", itemshop.content_summary(json.loads(ShopItem.objects.get(id=small.id).contents_json)))

    def test_they_reach_the_player(self):
        item = self.offer()
        paid_offers.add_extras()
        item.refresh_from_db()
        self.buy(item)
        self.u.refresh_from_db()
        self.assertEqual(self.u.xp_capsules.get("large"), 2)

    def test_offers_made_in_code_have_them(self):
        made = [paid_offers.ensure_core_weekly_offer(), *paid_offers.seed_demo_catalog()]
        for it in made:
            self.assertTrue({"speedup", "xp_capsule"} <= {c["type"] for c in json.loads(it.contents_json)}, it.title)


class Buyers(Base):
    def limits(self, user):
        out = {"bank": bank.is_young(user), "fortune": fortune._is_new(user),
               "account": account_transfer._source_blocked_until(user) is not None}
        try:
            transfer._check_account_maturity_gate(user)
            out["transfer"] = False
        except GameError as exc:
            self.assertIn("خرید", str(exc))
            self.assertLessEqual(len(str(exc)), 200)   # a Telegram alert
            out["transfer"] = True
        return out

    def test_the_first_purchase_lifts_every_newcomer_limit(self):
        self.assertEqual(set(self.limits(self.u).values()), {True})
        self.assertIsNotNone(story.guided_step(self.u))
        res = self.buy(self.offer())
        self.u.refresh_from_db()
        self.assertEqual(set(self.limits(self.u).values()), {False})
        self.assertIsNone(story.guided_step(self.u))
        self.assertIn("محدودیت‌های تازه‌واردها", purchase.player_approved_html(res))
        self.assertFalse(self.buy(self.offer())["freed"])   # said once

    def test_a_young_account_with_few_wins_is_still_stopped_without_a_purchase(self):
        User.objects.filter(id=5).update(created_at=timezone.now() - timedelta(days=4))
        self.u.refresh_from_db()
        with self.assertRaisesMessage(GameError, "100 پیروزی"):
            transfer._check_account_maturity_gate(self.u)

    def test_an_unpaid_order_or_a_received_gift_frees_nobody(self):
        purchase.create_item_pending(self.u, self.offer().id)
        rich = User.objects.create(id=7)
        self.buy(self.offer(), user=rich, gift_to=self.u)
        self.assertEqual(set(self.limits(self.u).values()), {True})
        self.assertFalse(bank.is_young(rich))

    def test_the_transfer_cooldown_stays(self):
        self.buy(self.offer())
        self.u.refresh_from_db()
        account_transfer._mark_source_cooldown(self.u)
        self.assertIsNotNone(account_transfer._source_blocked_until(self.u))

    def test_old_account_without_newcomer_limits_reads_nothing_new(self):
        User.objects.filter(id=5).update(created_at=timezone.now() - timedelta(days=90), coach_seen=[story.SHOW_ALL_KEY])
        self.u.refresh_from_db()
        with patch.object(transfer, "maturity_problem", return_value=None):
            self.assertFalse(self.buy(self.offer())["freed"])

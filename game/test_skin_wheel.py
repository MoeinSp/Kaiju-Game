"""«گردونه‌ی اسکین» (game/skin_wheel.py), its wallet, and the bot's screens of it."""
import json
import random
from unittest.mock import patch

from django.test import RequestFactory, TestCase

from bio_lab.models import Creature, PurchaseRequest, RewardChest, SkinAlbum, SkinUnlock, SkinWheel, SpeedupCard, StoreCreditLedger, User
from bot.handlers import skin_wheel as bot_wheel
from game import admin_stats, discounts, purchase, skin_sales, skin_wheel as w, skins
from game.creature import GameError

KEY = "homa_exclusive"


class Fixed:
    """Takes the given places in order."""

    def __init__(self, *cells):
        self.cells = list(cells)

    def choices(self, pool, weights):
        return [self.cells.pop(0)] if isinstance(pool[0], int) else [pool[0]]


class WheelTests(TestCase):
    def setUp(self):
        skin_sales.set_open(True)
        self.u = User.objects.create(id=71, lab_name="چرخنده")
        self.c = Creature.objects.create(owner=self.u, name="هما", element="electric", rarity="common", level=3, is_active=True)

    def wallet(self, amount=None):
        if amount is not None:
            User.objects.filter(pk=self.u.pk).update(store_credit_toman=amount)
        return User.objects.get(pk=self.u.pk).store_credit_toman

    def approve(self, req):
        PurchaseRequest.objects.filter(pk=req.pk).update(status="pending")
        return purchase.approve(req.pk)

    def test_the_eighth_spin_is_always_the_skin(self):
        self.wallet(sum(w.PRICES))
        order = [5, 1, 2, 3, 4, 6, 7]
        for n, cell in enumerate(order):
            got = w.spin(self.u, KEY, n, Fixed(cell))
            self.assertEqual((got["cell"], got["price"], got["skin"]), (cell, w.PRICES[n], False))
        self.assertTrue(w.state(self.u, KEY)["sure"])
        got = w.spin(self.u, KEY, 7)   # real luck: nothing else is left
        self.assertEqual((got["skin"], got["serial"], self.wallet()), (True, 1, 0))
        self.u.refresh_from_db()
        self.assertEqual(self.u.diamonds, User._meta.get_field("diamonds").default + 450)
        self.assertEqual(SkinAlbum.objects.get(user=self.u).shards, 180)
        self.assertEqual(RewardChest.objects.filter(user=self.u, chest_type="mega").count(), 2)
        self.assertEqual(SpeedupCard.objects.get(owner=self.u, minutes=1440).count, 5)
        self.assertEqual(SkinUnlock.objects.filter(user=self.u).count(), 2)   # the exclusive and a regular one
        self.c.refresh_from_db()
        self.assertEqual(skins.active(self.c), KEY)
        row = SkinWheel.objects.get()
        self.assertEqual((row.done, row.paid), (True, sum(w.PRICES)))
        with self.assertRaises(GameError):
            w.spin(self.u, KEY, 8)

    def test_real_odds(self):
        rng, first, spent = random.Random(5), 0, 0
        for _ in range(20_000):
            left = list(range(8))
            for n in range(8):
                cell = rng.choices(left, [w.SKIN_WEIGHT if i == w.SKIN else 1 for i in left])[0]
                spent += w.PRICES[n]
                if cell == w.SKIN:
                    first += n == 0
                    break
                left.remove(cell)
        self.assertAlmostEqual(first / 200, w.chance(0), delta=.6)
        self.assertAlmostEqual(spent / 20_000, 584_000, delta=8_000)
        self.assertEqual([round(w.chance(n), 1) for n in range(8)], [5.4, 6.2, 7.4, 9.1, 11.8, 16.7, 28.6, 100])

    def test_no_money_no_spin_and_an_old_screen_pays_nothing(self):
        self.wallet(38_999)
        with self.assertRaises(GameError):
            w.spin(self.u, KEY, 0)
        self.assertEqual((self.wallet(), SkinWheel.objects.count()), (38_999, 0))
        self.wallet(500_000)
        w.spin(self.u, KEY, 0, Fixed(1))
        with self.assertRaises(GameError):   # the second tap of a double tap
            w.spin(self.u, KEY, 0, Fixed(2))
        self.assertEqual(self.wallet(), 461_000)

    def test_secret_pass_and_owned_skins_cannot_be_spun(self):
        self.wallet(900_000)
        for key in (skin_sales.coming()[0], skin_sales.key_of(skin_sales.PASS_ORDER[0]), "homa_cyber", "nothing", ""):
            with self.assertRaises(GameError):
                w.spin(self.u, key, 0)
            with self.assertRaises(GameError):
                w.state(self.u, key)
        skin_sales.grant(self.u, KEY)
        with self.assertRaises(GameError):
            w.spin(self.u, KEY, 0)
        self.assertEqual(self.wallet(), 900_000)
        self.assertTrue(w.state(self.u, KEY)["owned"])

    def test_a_started_circle_survives_the_closing_of_the_sale(self):
        self.wallet(200_000)
        w.spin(self.u, KEY, 0, Fixed(1))
        skin_sales.set_open(False)
        self.assertEqual(w.started(self.u), [KEY])
        w.spin(self.u, KEY, 1, Fixed(5))
        with self.assertRaises(GameError):
            w.spin(self.u, "simurgh_exclusive", 0)

    def test_filling_the_wallet_once_and_what_is_left_stays(self):
        self.assertEqual([(c["spins"], c["amount"]) for c in w.state(self.u, KEY)["charges"]], [(1, 39_000), (3, 177_000), (8, 872_000)])
        req = w.charge(self.u, KEY, 3)
        self.assertEqual(w.charge(self.u, KEY, 3).pk, req.pk)
        self.assertFalse(discounts.covers([], req.product))
        self.wallet(200_000)
        with self.assertRaises(GameError):   # a wallet can't fill itself
            purchase.pay_with_store_credit(req.pk, self.u.pk)
        self.wallet(0)
        out = self.approve(req)
        self.assertEqual((self.wallet(), out["wheel"]), (177_000, KEY))
        self.assertIn("177,000", " ".join(out["notes"]))
        self.assertIn("شارژ کیف پول", out["summary"])
        with self.assertRaises(GameError):
            purchase.approve(req.pk)
        w.spin(self.u, KEY, 0, Fixed(w.SKIN))
        self.assertEqual(self.wallet(), 138_000)
        self.assertEqual(w.state(self.u, KEY)["charges"], [])
        # the rest is worth its Tomans for the next one
        self.assertEqual(w.state(self.u, "simurgh_exclusive")["charges"], [{"spins": 3, "amount": 39_000}, {"spins": 8, "amount": 734_000}])

    def test_money_is_counted_once(self):
        with patch("game.referral.on_purchase_approved") as commission:
            self.approve(w.charge(self.u, KEY, 8))
            w.spin(self.u, KEY, 0, Fixed(1))
            self.wallet(500_000)
            purchase.pay_with_store_credit(PurchaseRequest.objects.create(user=self.u, diamonds=100, price_toman=300_000, status="awaiting_receipt").pk, self.u.pk)
        self.assertEqual([c.args[1] for c in commission.call_args_list], [872_000])
        self.assertEqual(admin_stats.money(7)["today"]["toman"] if "today" in admin_stats.money(7) else 872_000, 872_000)
        self.assertEqual(PurchaseRequest.objects.filter(purchase.REAL_SALES, status="approved").count(), 1)
        self.assertEqual(sorted(StoreCreditLedger.objects.values_list("reason", flat=True)), ["purchase_spend", "skin_wheel", "topup"])
        self.assertEqual(w.report(), {"n": 1, "done": 0, "paid": 39_000, "players": 1})

    def test_bot_screens(self):
        text, kb, photo = bot_wheel._circle(self.u, KEY)
        for c in w.state(self.u, KEY)["cells"][1:]:   # every prize is written out, no odds (owner)
            self.assertIn(c["text"], text)
        self.assertNotIn("%", text)
        self.assertNotIn("skw:s", str(kb))
        self.wallet(sum(w.PRICES))
        self.assertIn("skw:s:homa:0", str(bot_wheel._circle(self.u, KEY)[1]))
        text, kb, _photo = bot_wheel._result(self.u, KEY, [w.spin(self.u, KEY, 0, Fixed(1))])
        self.assertIn("300 الماس", text)
        self.assertIn("skw:s:homa:1", str(kb))
        text, kb, _photo = bot_wheel._result(self.u, KEY, bot_wheel._spin(self.u, KEY, None))   # on and on until the skin
        self.assertIn("مال تو شد", text)
        self.assertTrue(SkinUnlock.objects.filter(user=self.u, key=KEY, serial=1).exists())
        self.assertEqual(self.wallet(), sum(w.PRICES) - SkinWheel.objects.get().paid)
        import re

        self.assertLess(len(re.sub("<[^>]+>", "", text)), 1_000)   # a photo's caption
        for build in (lambda: bot_wheel._list(self.u), lambda: bot_wheel._fill(self.u, "simurgh_exclusive"), lambda: bot_wheel._ask(self.u, "simurgh_exclusive")):
            _text, kb, _photo = build()
            self.assertTrue(all(len((b.callback_data or "").encode()) <= 64 for row in kb.inline_keyboard for b in row))

    def test_the_chests_are_opened_on_the_spot(self):
        from game import reward_chests
        from game.test_skin_sales import raw
        from telgame_site.mini.api import skins as api

        self.wallet(sum(w.PRICES))
        reward_chests.give(self.u, "silver", "offer", 5)   # a bought pack's box is none of the wheel's business
        with self.assertRaises(GameError):
            w.open_chests(self.u, KEY)
        got = w.spin(self.u, KEY, 0, Fixed(w.CHEST))
        self.assertEqual(w.state(self.u, KEY)["chests"], 2)
        self.assertIn("skw:o:homa", str(bot_wheel._result(self.u, KEY, [got])[1]))
        text, kb, _photo = bot_wheel._chests(self.u, KEY)
        self.assertIn("2 جعبه باز شد", text)
        self.assertIn("skw:h:homa", str(kb))
        self.assertEqual((w.state(self.u, KEY)["chests"], reward_chests.unopened(self.u).count()), (0, 1))
        with self.assertRaises(GameError):   # a second tap
            bot_wheel._chests(self.u, KEY)
        w.spin(self.u, "simurgh_exclusive", 0, Fixed(w.CHEST))
        out = raw(api.wheel_open)(RequestFactory().post("/"), self.u, {"key": "simurgh_exclusive"})
        self.assertEqual((out["count"], out["state"]["chests"]), (2, 0))
        self.assertGreater(out["coins"], 0)
        json.dumps(out)

    def test_the_video_shows_this_very_spin(self):
        self.wallet(sum(w.PRICES))
        w.spin(self.u, KEY, 0, Fixed(1))
        arts, won, cell, name = bot_wheel._video(self.u, KEY, w.spin(self.u, KEY, 1, Fixed(5)))
        self.assertEqual((arts, won, cell, name), (list(w.ART), {1}, 5, "150 الماس"))   # what came out is still bright
        got = w.spin(self.u, KEY, 2, Fixed(w.SKIN))
        self.assertEqual(bot_wheel._video(self.u, KEY, got)[1:3], ({1, 5}, 0))

    def test_summon_is_the_raid_boss_word(self):
        from bot.handlers import private, skins_group
        from game import keywords

        norm = keywords.normalize("احضار")
        self.assertIsNone(skins_group.parse(norm))
        self.assertNotIn(norm, private._REPLY_BUTTON_MAP)
        self.assertEqual(skins_group.parse(keywords.normalize("گردونه اسکین")), "shop")
        self.assertEqual(skins_group.parse(keywords.normalize("گردونه‌ی اسکین")), "shop")
        self.assertIsNone(skins_group.parse(keywords.normalize("گردونه")))   # the daily wheel
        for text in ("گردونه اسکین", "گردونه‌ی اسکین"):
            self.assertEqual(private._REPLY_BUTTON_MAP.get(keywords.normalize(text)), "skin_wheel")

    def test_the_app_learns_that_the_money_came(self):
        from game.test_skin_sales import raw
        from telgame_site.mini.api import shop as api

        req, rf = w.charge(self.u, KEY, 1), RequestFactory()
        ask = lambda user, pk: raw(api.paid_status)(rf.get("/", {"id": pk}), user)["paid"]   # noqa: E731
        self.assertFalse(ask(self.u, req.pk))
        self.approve(req)
        self.assertTrue(ask(self.u, req.pk))
        self.assertFalse(ask(User.objects.create(id=72), req.pk) or ask(self.u, "x"))

    def test_mini_app(self):
        from game.test_skin_sales import raw
        from telgame_site.mini.api import skins as api

        self.wallet(39_000)
        rf = RequestFactory()
        st = raw(api.wheel)(rf.get("/", {"key": KEY}), self.u)
        self.assertEqual((st["price"], st["balance"], len(st["cells"]), len(st["steps"])), (39_000, 39_000, 8, 8))
        with patch.object(w.random.SystemRandom, "choices", side_effect=[[w.REGULAR], ["homa_cyber"]]):
            out = raw(api.wheel_spin)(rf.post("/"), self.u, {"key": KEY, "n": 0})
        self.assertEqual((out["regular"]["key"], out["state"]["n"], out["state"]["balance"]), ("homa_cyber", 1, 0))
        json.dumps(out)
        self.assertEqual(raw(api.gallery)(rf.get("/"), self.u)["going"][0]["key"], KEY)

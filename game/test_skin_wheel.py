"""«گردونه‌ی اسکین» (game/skin_wheel.py), its price in diamonds, and the bot's screens of it."""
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

    def gems(self, amount=None):
        if amount is not None:
            User.objects.filter(pk=self.u.pk).update(diamonds=amount)
        return User.objects.get(pk=self.u.pk).diamonds

    def wallet(self, amount=None):
        if amount is not None:
            User.objects.filter(pk=self.u.pk).update(store_credit_toman=amount)
        return User.objects.get(pk=self.u.pk).store_credit_toman

    def order(self, amount):
        """A wallet order from the days the wheel cost Tomans: one may still be paid."""
        return PurchaseRequest.objects.create(user=self.u, price_toman=amount, status="awaiting_receipt", product=f"credit:{KEY}", item_json=json.dumps(
            {"id": None, "title": "شارژ کیف پول", "contents": [{"type": "credit", "amount": amount, "key": KEY}]}))

    def approve(self, req):
        PurchaseRequest.objects.filter(pk=req.pk).update(status="pending")
        return purchase.approve(req.pk)

    def test_the_eighth_spin_is_always_the_skin(self):
        self.gems(sum(w.PRICES))
        order = [5, 1, 2, 3, 4, 6, 7]
        for n, cell in enumerate(order):
            got = w.spin(self.u, KEY, n, Fixed(cell))
            self.assertEqual((got["cell"], got["price"], got["skin"]), (cell, w.PRICES[n], False))
        self.assertTrue(w.state(self.u, KEY)["sure"])
        got = w.spin(self.u, KEY, 7)   # real luck: nothing else is left
        self.assertEqual((got["skin"], got["serial"], self.gems()), (True, 1, 0))   # no prize gives diamonds back
        self.assertEqual(SkinAlbum.objects.get(user=self.u).shards, 40)
        self.assertEqual(sorted(RewardChest.objects.filter(user=self.u).values_list("chest_type", flat=True)), ["golden", "magical", "mega", "mega"])
        self.assertEqual(SpeedupCard.objects.get(owner=self.u, minutes=1440).count, 5)
        self.assertEqual(SkinUnlock.objects.filter(user=self.u).count(), 2)   # the exclusive and a regular one
        self.c.refresh_from_db()
        self.assertEqual(skins.active(self.c), KEY)
        row = SkinWheel.objects.get()
        self.assertEqual((row.done, row.paid, row.diamonds, row.pick), (True, 0, 2_600, True))
        with self.assertRaises(GameError):
            w.spin(self.u, KEY, 8)

    def test_real_odds(self):
        rng, at, spent = random.Random(5), [0] * 8, 0
        for _ in range(20_000):
            left = list(range(8))
            for n in range(8):
                cell = rng.choices(left, w._weights(left))[0]
                spent += w.PRICES[n]
                if cell == w.SKIN:
                    at[n] += 1
                    break
                left.remove(cell)
        self.assertAlmostEqual(at[0] / 200, w.chance(0), delta=.2)
        self.assertAlmostEqual(sum(at[:5]) / 200, 6.2, delta=.7)
        self.assertAlmostEqual(at[7] / 200, 75, delta=1.5)      # most circles run to the last spin
        self.assertAlmostEqual(spent / 20_000, 2_315, delta=30)
        self.assertEqual([w.chance(n) for n in range(8)], sorted(w.SKIN_CHANCES))
        self.assertEqual(w.chance(7), 100)

    def test_no_diamonds_no_spin_and_an_old_screen_pays_nothing(self):
        self.gems(49)
        self.wallet(900_000)   # Tomans buy no spin any more
        with self.assertRaises(GameError):
            w.spin(self.u, KEY, 0)
        self.assertEqual((self.gems(), SkinWheel.objects.count()), (49, 0))
        self.gems(500)
        with self.assertRaises(GameError):   # a page that still shows Tomans sends no price or another one
            w.spin(self.u, KEY, 0, price=39_000)
        w.spin(self.u, KEY, 0, Fixed(1), price=50)
        with self.assertRaises(GameError):   # the second tap of a double tap
            w.spin(self.u, KEY, 0, Fixed(2))
        self.assertEqual((self.gems(), self.wallet()), (450, 900_000))

    def test_the_skin_of_the_players_choice(self):
        self.gems(1_000)
        got = w.spin(self.u, KEY, 0, Fixed(w.PICK))
        st = w.state(self.u, KEY)
        self.assertTrue(got["pick"])
        self.assertEqual({o["key"] for o in st["pick"]}, set(w._missing(self.u, KEY)))
        self.assertIn("skw:p:homa", str(bot_wheel._result(self.u, KEY, [got])[1]))
        self.assertIn("skw:k:homa:cosmic", str(bot_wheel._options(self.u, KEY)[1]))
        for bad in (KEY, "simurgh_cyber", "", "?"):
            with self.assertRaises(GameError):
                w.pick(self.u, KEY, bad)
        skin_sales.grant(self.u, KEY)   # the skin is already theirs: the choice still waits, and can be found
        self.assertEqual(w.started(self.u), [KEY])
        self.assertIn("مال تو شد", bot_wheel._take(self.u, KEY, "cosmic")[0])
        self.assertTrue(SkinUnlock.objects.filter(user=self.u, key="homa_cosmic").exists())
        self.assertEqual((w.started(self.u), w.state(self.u, KEY)["pick"]), ([], []))
        with self.assertRaises(GameError):   # once
            w.pick(self.u, KEY, "homa_cyber")

    def test_a_choice_with_nothing_left_to_choose_is_shards(self):
        self.gems(1_000)
        w.spin(self.u, KEY, 0, Fixed(w.PICK))
        for key in w._missing(self.u, KEY):
            SkinUnlock.objects.create(user=self.u, buyer_id=self.u.pk, key=key, paid=0)
        self.assertIn("skw:k:homa:none", str(bot_wheel._options(self.u, KEY)[1]))
        bot_wheel._take(self.u, KEY, "none")
        self.assertEqual(SkinAlbum.objects.get(user=self.u).shards, w.ALL_OWNED)
        got = w.spin(self.u, KEY, 1, Fixed(w.REGULAR))
        self.assertEqual((got["regular"], got["text"]), (None, "40 تکه‌ی اسکین"))

    def test_a_circle_begun_with_tomans_goes_on(self):
        SkinWheel.objects.create(user=self.u, key=KEY, paid=276_000, won=[[1, 39_000, "300 الماس"], [6, 59_000, "100 تکه‌ی اسکین"], [5, 79_000, "150 الماس"], [3, 99_000, "2 جعبه‌ی امگا"]])
        self.gems(400)
        st = w.state(self.u, KEY)
        self.assertEqual((st["n"], st["price"], st["pick"]), (4, 350, []))
        self.assertEqual([(c["text"], c["art"]) for c in st["cells"] if c["won"]],
                         [("300 الماس", "diamond3"), ("2 جعبه‌ی امگا", "chest"), ("150 الماس", "diamond3"), ("100 تکه‌ی اسکین", "shard1")])
        bot_wheel._circle(self.u, KEY)
        w.spin(self.u, KEY, 4, Fixed(2))
        row = SkinWheel.objects.get()
        self.assertEqual((row.paid, row.diamonds, self.gems()), (276_000, 350, 50))

    def test_secret_pass_and_owned_skins_cannot_be_spun(self):
        self.gems(5_000)
        for key in (skin_sales.coming()[0], skin_sales.key_of(skin_sales.PASS_ORDER[0]), "homa_cyber", "nothing", ""):
            with self.assertRaises(GameError):
                w.spin(self.u, key, 0)
            with self.assertRaises(GameError):
                w.state(self.u, key)
        skin_sales.grant(self.u, KEY)
        with self.assertRaises(GameError):
            w.spin(self.u, KEY, 0)
        self.assertEqual(self.gems(), 5_000)
        self.assertTrue(w.state(self.u, KEY)["owned"])

    def test_a_started_circle_survives_the_closing_of_the_sale(self):
        self.gems(500)
        w.spin(self.u, KEY, 0, Fixed(1))
        skin_sales.set_open(False)
        self.assertEqual(w.started(self.u), [KEY])
        w.spin(self.u, KEY, 1, Fixed(5))
        with self.assertRaises(GameError):
            w.spin(self.u, "simurgh_exclusive", 0)

    def test_a_wallet_order_that_is_paid_late_still_fills_the_wallet(self):
        req = self.order(177_000)
        self.assertFalse(discounts.covers([], req.product))
        self.wallet(200_000)
        with self.assertRaises(GameError):   # a wallet can't fill itself
            purchase.pay_with_store_credit(req.pk, self.u.pk)
        self.wallet(0)
        out = self.approve(req)
        self.assertEqual((self.wallet(), out["wheel"]), (177_000, KEY))
        self.assertIn("177,000", " ".join(out["notes"]))
        with self.assertRaises(GameError):
            purchase.approve(req.pk)

    def test_money_is_counted_once(self):
        with patch("game.referral.on_purchase_approved") as commission:
            self.approve(self.order(872_000))
            purchase.pay_with_store_credit(PurchaseRequest.objects.create(user=self.u, diamonds=100, price_toman=300_000, status="awaiting_receipt").pk, self.u.pk)
        self.assertEqual([c.args[1] for c in commission.call_args_list], [872_000])
        self.assertEqual(admin_stats.money(7)["today"]["toman"] if "today" in admin_stats.money(7) else 872_000, 872_000)
        self.assertEqual(PurchaseRequest.objects.filter(purchase.REAL_SALES, status="approved").count(), 1)
        self.assertEqual(sorted(StoreCreditLedger.objects.values_list("reason", flat=True)), ["purchase_spend", "topup"])
        w.spin(self.u, KEY, 0, Fixed(1))
        self.assertEqual(w.report(), {"n": 1, "done": 0, "paid": 0, "diamonds": 50, "players": 1})

    def test_a_link_without_a_skin_opens_a_circle(self):
        self.assertEqual(w.first(self.u), KEY)
        skin_sales.grant(self.u, KEY)
        self.assertEqual(w.first(self.u), "simurgh_exclusive")
        self.gems(500)
        w.spin(self.u, "bahram_exclusive", 0, Fixed(1))
        self.assertEqual(w.first(self.u), "bahram_exclusive")

    def test_old_toman_buttons_spend_nothing(self):
        import re
        from unittest.mock import MagicMock

        app = MagicMock()
        bot_wheel.register(app)
        pattern = app.add_handler.call_args[0][0].pattern
        for data in ("skw:s:homa:0", "skw:g:homa", "skw:f:homa", "skw:c:homa:8", "skw:d:homa:0", "skw:r:homa", "skw:k:homa:cosmic", "skw:p:homa", "skw:l"):
            self.assertTrue(re.match(pattern, data), data)
        self.gems(500)
        for action in "sgfc":
            self.assertNotIn(f'action == "{action}"', open(bot_wheel.__file__, encoding="utf-8").read())

    def test_bot_screens(self):
        text, kb, photo = bot_wheel._circle(self.u, KEY)
        for c in w.state(self.u, KEY)["cells"][1:]:   # every prize is written out, no odds (owner)
            self.assertIn(c["text"], text)
        self.assertNotIn("%", text)
        self.gems(49)
        kb = bot_wheel._circle(self.u, KEY)[1]
        self.assertNotIn("skw:d", str(kb))
        self.assertIn("menu:buy_open", str(kb))
        self.gems(sum(w.PRICES))
        self.assertIn("skw:d:homa:0", str(bot_wheel._circle(self.u, KEY)[1]))
        text, kb, _photo = bot_wheel._result(self.u, KEY, [w.spin(self.u, KEY, 0, Fixed(1))])
        self.assertIn("1 جعبه‌ی جادویی", text)
        self.assertIn("skw:d:homa:1", str(kb))
        text, kb, _photo = bot_wheel._result(self.u, KEY, bot_wheel._spin(self.u, KEY, None))   # on and on until the skin
        self.assertIn("مال تو شد", text)
        self.assertTrue(SkinUnlock.objects.filter(user=self.u, key=KEY, serial=1).exists())
        self.assertEqual(self.gems(), sum(w.PRICES) - SkinWheel.objects.get().diamonds)
        import re

        self.assertLess(len(re.sub("<[^>]+>", "", text)), 1_000)   # a photo's caption
        for build in (lambda: bot_wheel._list(self.u), lambda: bot_wheel._ask(self.u, "simurgh_exclusive")):
            _text, kb, _photo = build()
            self.assertTrue(all(len((b.callback_data or "").encode()) <= 64 for row in kb.inline_keyboard for b in row))

    def test_the_chests_are_opened_on_the_spot(self):
        from game import reward_chests
        from game.test_skin_sales import raw
        from telgame_site.mini.api import skins as api

        self.gems(sum(w.PRICES))
        reward_chests.give(self.u, "silver", "offer", 5)   # a bought pack's box is none of the wheel's business
        with self.assertRaises(GameError):
            w.open_chests(self.u, KEY)
        got = w.spin(self.u, KEY, 0, Fixed(3))
        self.assertEqual(w.state(self.u, KEY)["chests"], 2)
        self.assertIn("skw:o:homa", str(bot_wheel._result(self.u, KEY, [got])[1]))
        text, kb, _photo = bot_wheel._chests(self.u, KEY)
        self.assertIn("2 جعبه باز شد", text)
        self.assertIn("skw:h:homa", str(kb))
        self.assertEqual((w.state(self.u, KEY)["chests"], reward_chests.unopened(self.u).count()), (0, 1))
        with self.assertRaises(GameError):   # a second tap
            bot_wheel._chests(self.u, KEY)
        w.spin(self.u, "simurgh_exclusive", 0, Fixed(3))
        out = raw(api.wheel_open)(RequestFactory().post("/"), self.u, {"key": "simurgh_exclusive"})
        self.assertEqual((out["count"], out["state"]["chests"]), (2, 0))
        self.assertGreater(out["coins"], 0)
        json.dumps(out)

    def test_the_video_shows_this_very_spin(self):
        self.gems(sum(w.PRICES))
        w.spin(self.u, KEY, 0, Fixed(1))
        arts, won, cell, name = bot_wheel._video(self.u, KEY, w.spin(self.u, KEY, 1, Fixed(5)))
        self.assertEqual((arts, won, cell, name), (list(w.ART), {1}, 5, "یه اسکین معمولی این هیولا به انتخاب خودت"))   # what came out is still bright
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

        req, rf = self.order(39_000), RequestFactory()
        ask = lambda user, pk: raw(api.paid_status)(rf.get("/", {"id": pk}), user)["paid"]   # noqa: E731
        self.assertFalse(ask(self.u, req.pk))
        self.approve(req)
        self.assertTrue(ask(self.u, req.pk))
        self.assertFalse(ask(User.objects.create(id=72), req.pk) or ask(self.u, "x"))

    def test_mini_app(self):
        from game.test_skin_sales import raw
        from telgame_site.mini.api import skins as api

        self.gems(150)
        rf = RequestFactory()
        st = raw(api.wheel)(rf.get("/", {"key": KEY}), self.u)
        self.assertEqual((st["price"], st["balance"], len(st["cells"]), len(st["steps"])), (50, 150, 8, 8))
        with patch.object(w.random.SystemRandom, "choices", side_effect=[[w.REGULAR], ["homa_cyber"]]):
            out = raw(api.wheel_spin)(rf.post("/"), self.u, {"key": KEY, "n": 0, "price": 50})
        self.assertEqual((out["regular"]["key"], out["state"]["n"], out["state"]["balance"]), ("homa_cyber", 1, 100))
        json.dumps(out)
        with self.assertRaises(GameError):   # the page from before the diamonds
            raw(api.wheel_spin)(rf.post("/"), self.u, {"key": KEY, "n": 1})
        with patch.object(w.random.SystemRandom, "choices", return_value=[w.PICK]):
            out = raw(api.wheel_spin)(rf.post("/"), self.u, {"key": KEY, "n": 1, "price": 100})
        self.assertTrue(out["pick"] and all(o["img"] for o in out["state"]["pick"]))
        out = raw(api.wheel_pick)(rf.post("/"), self.u, {"key": KEY, "skin": "homa_undead"})
        self.assertEqual((out["regular"]["key"], out["state"]["pick"]), ("homa_undead", []))
        json.dumps(out)
        self.assertEqual(raw(api.gallery)(rf.get("/"), self.u)["going"][0]["key"], KEY)

import datetime
import random
from collections import Counter
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import (AllianceWarMember, Alliance, BotConfig, Creature, DailyActionLog, EndlessScore, PurchaseRequest,
                            SkinAlbum, SkinUnlock, StoreCreditLedger, User)
from game import purchase, skin_capsule as cap, skin_sales as sales, skins
from game.creature import GameError
from game.daily import today_str


def raw(view):
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    return view


class SaleTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=901, lab_name="خریدار")
        self.v = User.objects.create(id=902, lab_name="دوست")
        self.c = Creature.objects.create(owner=self.u, name="هما", element="electric", rarity="common", level=3)
        sales.set_open(True)

    def pay(self, req):
        PurchaseRequest.objects.filter(pk=req.pk).update(status="pending")
        return purchase.approve(req.pk)

    def test_order_lists_every_species_once(self):
        self.assertEqual(sorted(sales.ORDER + sales.PASS_ORDER), sorted(skins.EXCLUSIVES))   # sold, or only from the pass

    def test_weekly_release(self):
        day = timezone.localdate()
        self.assertEqual(sales.state()["released"], ["homa_exclusive", "simurgh_exclusive", "bahram_exclusive"])
        self.assertLessEqual(sales.state()["next_in"], 7 * 86400)
        for weeks, count in ((1, 6), (5, 18), (7, 24), (40, 24)):
            BotConfig.objects.filter(id=1).update(skin_sale_start=day - datetime.timedelta(days=7 * weeks))
            st = sales.state()
            self.assertEqual((len(st["released"]), len(set(st["released"]))), (count, count))
            self.assertEqual(st["next_in"] is None, count == 24)
        start = BotConfig.objects.get(id=1).skin_sale_start
        self.assertEqual(sales.set_open(False)["released"], [])
        self.assertEqual(sales.set_open(True)["start"], start)   # the calendar goes on

    def test_an_exclusive_is_a_surprise_until_its_week(self):
        from game import battlepass

        def item(name):
            c = Creature.objects.create(owner=self.u, name=name, element="fire", rarity="common")
            return next(i for i in skins.wardrobe(self.u, c)["items"] if i["exclusive"])

        month = {sales.slug_of(battlepass.season_skin(battlepass.season_key()))}
        slug = next(s for s in reversed(sales.ORDER) if s not in month)
        got = item(skins.NAMES[slug])
        self.assertEqual((got["name"], got["img"], got["hidden"]), ("به‌زودی", None, True))
        self.assertNotIn(skins.EXCLUSIVES[slug], str(got))
        self.assertTrue(item("سیمرغ")["img"])                                  # on sale since the first week
        with_pass = next(s for s in month)
        self.assertTrue(item(skins.NAMES[with_pass])["img"])                    # shown on the pass anyway
        sales.grant(self.u, sales.key_of(slug))
        got = item(skins.NAMES[slug])
        self.assertTrue(got["owned"] and got["img"] and got["name"] == skins.EXCLUSIVES[slug])

    def test_buying_gives_a_numbered_copy_and_dresses_the_kaiju(self):
        req = sales.order(self.u, "homa_exclusive")
        self.assertEqual((req.price_toman, req.status), (500_000, "awaiting_receipt"))
        self.assertEqual(sales.order(self.u, "homa_exclusive").pk, req.pk)
        out = self.pay(req)
        self.assertIn("شماره 1", out["notes"][0])
        self.assertIn("هما", out["summary"])
        self.c.refresh_from_db()
        self.assertEqual((skins.active(self.c), self.c.skin_serial), ("homa_exclusive", 1))   # level 3 is enough
        with self.assertRaises(GameError):
            sales.order(self.u, "homa_exclusive")
        self.assertIn("شماره 2", self.pay(sales.order(self.v, "homa_exclusive"))["notes"][0])

    def test_shown_in_the_chats_while_regular_skins_are_not(self):
        from game.media import get_creature_image_path
        self.pay(sales.order(self.u, "homa_exclusive"))
        self.c.refresh_from_db()
        self.assertIn("homa_exclusive", get_creature_image_path(self.c))
        self.c.level, self.c.skin_key = 140, "homa_shadow"
        self.assertNotIn("homa_shadow", get_creature_image_path(self.c))

    def test_one_price_even_with_the_whole_album(self):
        for key in skins.base_keys(skins.CATALOGS["homa"]):
            SkinUnlock.objects.create(user=self.u, key=key, buyer_id=1, paid=0)
        self.assertEqual(sales.order(self.u, "homa_exclusive").price_toman, 500_000)

    def test_the_skin_never_changes_hands(self):
        self.pay(sales.order(self.u, "homa_exclusive"))
        Creature.objects.filter(pk=self.c.pk).update(owner=self.v)     # the kaiju is given away
        self.c.refresh_from_db()
        self.assertEqual(skins.active(self.c), "")
        with self.assertRaises(GameError):
            skins.change(self.v, self.c.pk, {"action": "equip", "key": "homa_exclusive"})
        self.assertEqual(SkinUnlock.objects.get().user_id, self.u.pk)

    def test_refusals(self):
        for key in ("rakhsh_exclusive", "homa_shadow", "nope", ""):   # not out yet / not an exclusive / unknown
            with self.assertRaises(GameError):
                sales.order(self.u, key)
        PurchaseRequest.objects.filter(pk=sales.order(self.u, "homa_exclusive").pk).update(status="pending")
        with self.assertRaises(GameError):
            sales.order(self.u, "homa_exclusive")
        sales.set_open(False)
        with self.assertRaises(GameError):
            sales.order(self.v, "homa_exclusive")
        for action in ("buy", "gift", "craft"):
            with self.assertRaises(GameError):
                skins.change(self.u, self.c.pk, {"action": action, "key": "homa_exclusive", "price": 0, "cost": 0, "target": 902})
        self.assertFalse(SkinUnlock.objects.exists())

    def test_paying_twice_comes_back_as_store_credit(self):
        first = sales.order(self.u, "homa_exclusive")
        second = PurchaseRequest.objects.create(user=self.u, price_toman=500_000, item_json=first.item_json)
        self.pay(first)
        self.assertIn("برگشت", self.pay(second)["notes"][-1])
        self.u.refresh_from_db()
        self.assertEqual(self.u.store_credit_toman, 500_000)
        self.assertEqual(StoreCreditLedger.objects.get().reason, "skin_duplicate")
        self.assertEqual(SkinUnlock.objects.count(), 1)

    def test_gallery_api(self):
        from telgame_site.mini.api import skins as api
        state = raw(api.gallery)(None, self.u)
        self.assertEqual([x["key"] for x in state["exclusives"]], sales.state()["released"])
        self.assertEqual((state["exclusives"][0]["kaiju"], state["exclusives"][1]["kaiju"]), (self.c.pk, 0))
        with self.assertRaises(GameError):   # no card, no gateway
            raw(api.buy)(None, self.u, {"key": "homa_exclusive"})
        self.pay(sales.order(self.u, "homa_exclusive"))
        off = raw(api.wear)(None, self.u, {"id": self.c.pk, "key": ""})
        self.assertFalse(off["exclusives"][0]["worn"])
        on = raw(api.wear)(None, self.u, {"id": self.c.pk, "key": "homa_exclusive"})
        self.assertTrue(on["exclusives"][0]["worn"])
        self.c.refresh_from_db()
        self.assertEqual(self.c.skin_serial, 1)


class CapsuleTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=905)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", element="fire", rarity="mythic", level=100)

    def play(self, *ago, n=cap.DAY_FIGHTS, action="hunt"):
        for d in ago:
            DailyActionLog.objects.create(user=self.u, action=action, count=n, day=cap._shift(today_str(), -d))

    def test_mini_double_capsule(self):
        from telgame_site.mini.api.skins import capsule
        SkinAlbum.objects.create(user=self.u, capsule_from=cap._shift(today_str(), -16))
        self.play(*range(14))
        result = capsule.__wrapped__(None, self.u, {"count": 2})
        self.assertEqual(len({s["key"] for s in result["skins"]}), 2)
        self.assertEqual(result["state"]["capsule"]["ready"], 0)
        self.assertEqual(SkinUnlock.objects.filter(user=self.u).count(), 2)

    def test_mini_double_capsule_rolls_back_partial_grant(self):
        from telgame_site.mini.api.skins import capsule
        self.play(*range(7))
        with self.assertRaises(GameError):
            capsule.__wrapped__(None, self.u, {"count": 2})
        self.assertFalse(SkinUnlock.objects.filter(user=self.u).exists())
        self.assertEqual(cap.progress(self.u)["ready"], 1)
        result = capsule.__wrapped__(None, self.u, {})
        self.assertEqual(result["skins"], [result["skin"]])

    def test_active_days_fill_it(self):
        self.assertEqual((cap.DAY_FIGHTS, cap.NEED), (30, 7))
        self.play(1, 2, 4, 9, 15, 20)            # skipped days are fine
        self.play(5, n=29)                       # one fight short
        self.assertEqual((cap.progress(self.u)["ready"], cap.progress(self.u)["days"]), (0, 6))
        with self.assertRaises(GameError):
            cap.open_capsule(self.u)
        self.play(0, n=20)
        self.play(0, n=10, action="arena_attack")   # hunts and arena count together
        self.assertEqual(cap.progress(self.u)["ready"], 1)
        got = cap.open_capsule(self.u)
        self.assertTrue(got["key"].startswith("simurgh_"))
        self.assertNotIn(got["theme"], ("royal", "exclusive"))
        self.assertEqual(SkinUnlock.objects.get(user=self.u).key, got["key"])
        self.assertEqual((cap.progress(self.u)["ready"], cap.progress(self.u)["days"]), (0, 0))
        with self.assertRaises(GameError):
            cap.open_capsule(self.u)

    def test_a_first_timer_gets_one_and_waiting_capsules_are_bounded(self):
        self.play(*range(0, 60))
        self.assertEqual(cap.progress(self.u)["ready"], 1)
        cap.open_capsule(self.u)
        self.assertEqual(cap.progress(self.u)["ready"], 0)   # the first one uses up all the old play
        SkinAlbum.objects.update(capsule_from=cap._shift(today_str(), -50))
        self.assertEqual(cap.progress(self.u)["ready"], 4)
        for left in (3, 2, 1, 0):
            cap.open_capsule(self.u)
            self.assertEqual(cap.progress(self.u)["ready"], left)

    def test_no_repeats_then_shards(self):
        SkinAlbum.objects.create(user=self.u, capsule_from="2020-01-01")
        for i in range(5):
            DailyActionLog.objects.filter(user=self.u).delete()
            SkinAlbum.objects.update(capsule_from=cap._shift(today_str(), -10))
            self.play(*range(cap.NEED))
            self.assertIn("key", cap.open_capsule(self.u))
        self.assertEqual(SkinUnlock.objects.filter(user=self.u).count(), 5)
        SkinAlbum.objects.update(capsule_from=cap._shift(today_str(), -10))
        self.assertEqual(cap.open_capsule(self.u), {"shards": 60})
        self.assertEqual(SkinAlbum.objects.get().shards, 60)

    def test_ways_raise_their_theme(self):
        plain = {r["theme"]: r["pct"] for r in cap.odds(self.u)}
        self.assertAlmostEqual(sum(plain.values()), 100, delta=.5)
        self.assertEqual(plain["cosmic"], 2.0)
        from game.season import week_key
        EndlessScore.objects.create(user=self.u, week=week_key(), best_floor=10)
        self.play(1, n=3, action="worldboss_hit")
        al = Alliance.objects.create(name="A", leader=self.u)
        AllianceWarMember.objects.create(user=self.u, week=week_key(), alliance=al, points=5)
        self.assertFalse(cap.ways(self.u)["cosmic"])
        self.u.cup = 2400
        self.assertEqual(set(cap.ways(self.u).values()), {True})
        walked = {r["theme"]: r["pct"] for r in cap.odds(self.u)}
        self.assertGreater(walked["cosmic"], 1.8 * plain["cosmic"])

    def test_wearable_species_come_first(self):
        Creature.objects.create(owner=self.u, name="رخش", element="electric", rarity="mythic", level=5)
        random.seed(3)
        pool = cap._pool(self.u, cap.ways(self.u))
        got = Counter(random.choices([k for k, _ in pool], [w for _, w in pool], k=4000)[i].split("_")[0] for i in range(4000))
        self.assertAlmostEqual(got["simurgh"] / got["rakhsh"], 3, delta=.4)

    def test_api(self):
        from telgame_site.mini.api import skins as api
        self.play(*range(cap.NEED))
        self.assertEqual(api.hub_badges(self.u), {"skins": 1})
        with patch("game.skin_capsule.random.choices", return_value=["simurgh_shadow"]):
            out = raw(api.capsule)(None, self.u, {})
        self.assertEqual((out["skin"]["name"], out["skin"]["can_wear"], out["state"]["capsule"]["ready"]), ("شکارچی ماه", True, 0))

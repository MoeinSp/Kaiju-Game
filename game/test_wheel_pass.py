"""The two wheels (game/wheel.py) and the timed season pass with its skin (game/battlepass.py)."""
import re
import datetime
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import BotConfig, Creature, DailyActionLog, ForgeMaterials, PassProgress, SkinAlbum, SkinUnlock, User
from game import battlepass, constants, skin_sales, skin_wheel, wheel
from game.creature import GameError
from game.daily import today_str
from game.rewards import Calc


def _gold(user):
    user.subscription_tier = "gold"
    user.subscription_until = timezone.now() + datetime.timedelta(days=9)
    user.save()


class WheelTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=11, coins=0)
        Creature.objects.create(owner=self.u, name="سیمرغ", level=50, rarity="mythic", is_active=True)
        self.enterContext(patch("game.wheel.starter", return_value=False))   # the starter's own wheel: bot/test_live.py

    def spun(self, *days_ago):
        today = datetime.date.fromisoformat(today_str())
        for n in days_ago:
            DailyActionLog.objects.create(user=self.u, action="wheel_spin", day=(today - datetime.timedelta(days=n)).isoformat(), count=1)

    def test_every_slice_can_be_paid(self):
        _gold(self.u)
        for which in wheel.WHEELS:
            self.assertEqual(sum(p["weight"] for p in wheel._slices(which, Calc(6_000))), 100)
            for i in range(12):
                DailyActionLog.objects.all().delete()
                shown = wheel.view(self.u)[which]["slices"][i]
                with patch("game.wheel.random.choices", side_effect=lambda pop, weights=None, k=1, i=i: [pop[i] if len(pop) == 12 else pop[0]]):
                    prize = wheel.spin(self.u, which)
                self.assertEqual((prize["index"], prize["kind"]), (i, shown["kind"]))
                if "amount" in shown:   # what was promised is what is paid
                    self.assertEqual(prize["amount"], shown["amount"])
        self.assertEqual(ForgeMaterials.objects.get(user=self.u).metal_dust, sum(Calc.for_user(self.u).mats(n) for n in (250, 600)))
        self.assertEqual(SkinAlbum.objects.get(user=self.u).shards, 10)
        self.assertEqual(self.u.equipment.count(), 2)

    def test_once_a_day_and_gold_only(self):
        self.assertFalse(wheel.available(self.u, "gold"))
        with self.assertRaises(GameError):
            wheel.spin(self.u, "gold")
        wheel.spin(self.u)
        with self.assertRaises(GameError):
            wheel.spin(self.u)
        _gold(self.u)
        wheel.spin(self.u, "gold")
        with self.assertRaises(GameError):
            wheel.spin(self.u, "gold")
        with self.assertRaises(GameError):
            wheel.spin(self.u, "nope")

    def test_seventh_day_is_big(self):
        self.spun(1, 2, 3, 4, 5)
        self.assertEqual((wheel.view(self.u)["daily"]["streak"], wheel.view(self.u)["daily"]["big"]), (5, False))
        self.spun(6)
        v = wheel.view(self.u)["daily"]
        self.assertEqual((v["streak"], v["big"]), (6, True))
        self.assertTrue(all(s["off"] != s["big"] for s in v["slices"]))
        prize = wheel.spin(self.u)
        self.assertTrue(prize["big_spin"] and prize["big"])
        v = wheel.view(self.u)["daily"]
        self.assertEqual((v["streak"], v["big"], v["available"]), (7, False, False))

    def test_maxed_daily_wheel_averages_about_half_a_million_gold_and_ten_diamonds(self):
        cap = constants.real_kaiju_power_cap()
        self.assertGreater(cap, constants.PREMIUM_MAX_POWER)
        with patch("game.wheel.Calc.for_user", return_value=Calc(cap + 5_000)):
            self.assertEqual(wheel.prize_calc(self.u).power, cap)
        rows = wheel._slices("daily", Calc(cap))
        self.assertEqual(sum(p["weight"] for p in rows), 100)
        gold = sum(p["weight"] * (p.get("coins") or (p["amount"] if p["kind"] == "coins" else 0)) for p in rows) / 100
        diamonds = sum(
            p["weight"] * (p["diamonds"] if p["kind"] == "jackpot" else p["amount"] if p["kind"] == "diamonds" else 0)
            for p in rows
        ) / 100
        self.assertAlmostEqual(gold, 500_000, delta=15_000)
        self.assertAlmostEqual(diamonds, 10, delta=0.6)
        self.assertTrue(any(p["kind"] == "coins" and p["amount"] >= 3_000_000 and p["weight"] <= 2 for p in rows))
        diamond_hits = [p for p in rows if p["kind"] in ("diamonds", "jackpot")]
        self.assertTrue(diamond_hits and all((p.get("diamonds") or p.get("amount")) >= 100 for p in diamond_hits))
        self.assertLessEqual(sum(p["weight"] for p in diamond_hits), 12)
        half = wheel._slices("daily", Calc(cap // 2))
        self.assertLess(half[0]["amount"], rows[0]["amount"])

    def test_newcomers_get_more_and_nobody_else(self):
        def avg(rows, kind, jack):
            return sum(p["weight"] * (p[jack] if p["kind"] == "jackpot" else p["amount"] if p["kind"] == kind else 0) for p in rows) / 100
        low = Calc(3_000)
        plain, new = wheel._slices("daily", low), wheel._slices("daily", low, True)
        self.assertLess(avg(plain, "diamonds", "diamonds"), 2)
        self.assertGreaterEqual(avg(new, "diamonds", "diamonds"), 5.9)
        self.assertEqual(avg(plain, "coins", "coins"), avg(new, "coins", "coins"))
        gold = wheel._slices("gold", low, True)
        self.assertGreater(avg(gold, "coins", "coins"), 195_000)
        self.assertGreaterEqual(avg(gold, "diamonds", "diamonds"), 9.8)
        for which in wheel.WHEELS:   # a strong newcomer loses nothing
            strong = Calc(17_000)
            self.assertEqual(sum(p["weight"] for p in wheel._slices(which, low, True)), 100)
            for a, b in zip(wheel._slices(which, strong), wheel._slices(which, strong, True)):
                self.assertGreaterEqual(b.get("amount", 0), a.get("amount", 0))

    def test_newcomer_window(self):
        def shown():
            v = wheel.view(self.u)
            return v["newcomer_days"], next(s["amount"] for s in v["daily"]["slices"] if s["kind"] == "diamonds")
        self.assertEqual(shown(), (14, 60))
        with patch("game.wheel.random.choices", side_effect=lambda pop, weights=None, k=1: [pop[3] if len(pop) == 12 else pop[0]]):
            self.assertEqual(wheel.spin(self.u)["amount"], 60)
        self.u.created_at = timezone.now() - datetime.timedelta(days=13, hours=23)
        self.assertEqual(shown()[0], 1)
        self.u.created_at = timezone.now() - datetime.timedelta(days=14, minutes=1)
        self.assertEqual(shown()[0], 0)
        self.assertLess(shown()[1], 60)
        self.u.started_at = timezone.now()   # known from a group long ago, started playing today
        self.assertEqual(shown(), (14, 60))

    def test_missed_day_restarts(self):
        self.spun(2, 3, 4, 5, 6, 7)
        self.assertEqual(wheel.view(self.u)["daily"]["streak"], 0)

    def test_collect_all_spins_both(self):
        from game import today
        _gold(self.u)
        self.assertEqual((today.state(self.u)["wheel"], today.state(self.u)["wheel_gold"]), (True, True))
        today.collect_all(self.u)
        self.assertFalse(wheel.available(self.u) or wheel.available(self.u, "gold"))


class TimedPassTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=12)
        self.p = PassProgress.objects.create(user=self.u, season_key=battlepass.season_key(), points=30 * battlepass.POINTS_PER_TIER)

    def day(self, day):
        real = battlepass.gregorian_to_jalali
        return patch("game.battlepass.gregorian_to_jalali", side_effect=lambda *a: (*real(*a)[:2], day))

    def test_opens_day_by_day(self):
        self.assertEqual([battlepass.open_tier(d) for d in (1, 2, 10, 19, 20, 31)], [1, 3, 15, 28, 30, 30])
        for tier in range(1, 31):
            d = battlepass.opens_on(tier)
            self.assertTrue(battlepass.open_tier(d) >= tier > battlepass.open_tier(d - 1))
        with self.day(1):
            self.assertEqual(battlepass.status(self.u)["can_take"], 1)
            self.assertEqual(battlepass.claim(self.u)["tiers"], 1)
            self.assertFalse(battlepass.status(self.u)["has_claimable"])
        with self.day(20):
            self.assertEqual(battlepass.claim(self.u)["tiers"], 29)

    def test_running_pass_keeps_its_rules(self):
        BotConfig.objects.update_or_create(id=1, defaults={"pass_timed_from": battlepass.next_season_key()})
        PassProgress.objects.update(premium=True)
        with self.day(1):
            st = battlepass.status(self.u)
            self.assertEqual((st["can_take"], st["timed"], st["skin"]), (30, False, None))
        with self.day(25), self.assertRaises(GameError):
            battlepass.pick_skin(self.u, battlepass.season_skin(battlepass.season_key()))

    def test_a_different_skin_every_month_and_never_for_sale(self):
        key, seen = "sh_1405_10", []
        for _ in skin_sales.PASS_ORDER:
            seen.append(battlepass.season_skin(key))
            key = battlepass.next_season_key(key)
        self.assertEqual((len(set(seen)), key), (6, "sh_1406_04"))
        self.assertEqual(seen[0], "derakhshandeh_exclusive")
        skin_sales.set_open(True)
        BotConfig.objects.filter(id=1).update(skin_sale_start=timezone.localdate() - datetime.timedelta(days=700))
        self.assertFalse(set(seen) & set(skin_sales.state()["released"]))
        with self.assertRaises(GameError):
            skin_wheel.state(self.u, seen[0])

    def test_an_old_choice_of_three_is_ignored(self):
        BotConfig.objects.update_or_create(id=1, defaults={"pass_skins": {"sh_1405_10": ["homa_exclusive", "simurgh_exclusive", "vayu_exclusive"], "sh_1405_11": ["homa_exclusive"]}})
        self.assertEqual([battlepass.season_skin(k) for k in ("sh_1405_10", "sh_1405_11")], ["derakhshandeh_exclusive", "azarakhshtan_exclusive"])

    def test_pick(self):
        a = battlepass.season_skin(battlepass.season_key())
        PassProgress.objects.update(premium=True)
        with self.day(20), self.assertRaises(GameError):      # the premium pass is not enough
            battlepass.pick_skin(self.u, a)
        _gold(self.u)
        with self.day(19), self.assertRaises(GameError):      # too early
            battlepass.pick_skin(self.u, a)
        with self.day(20):
            with self.assertRaises(GameError):
                battlepass.pick_skin(self.u, "homa_exclusive")
            self.assertTrue(battlepass.status(self.u)["skin"]["ready"])
            self.assertEqual(battlepass.pick_skin(self.u, a)["serial"], 1)
            with self.assertRaises(GameError):
                battlepass.pick_skin(self.u, a)
        self.assertEqual(list(SkinUnlock.objects.filter(user=self.u).values_list("key", flat=True)), [a])
        self.assertEqual(skin_sales.from_pass(), {a: 1})

    def test_gold_plan_page_names_the_skin(self):
        from bot.handlers import subscription as page
        from telgame_site.mini.api.shop import _vip_data

        def texts():
            info = {**page.get_subscription_info(self.u), "prices": page._prices_sync(), "pass_skin": battlepass.gold_skin_perk()}
            return page._render_subscription_text(info), {t["key"]: " ".join(t["perks"]) for t in _vip_data(self.u)["tiers"]}

        bot, mini = texts()
        self.assertEqual((bot.count("اسکین انحصاری"), "اسکین انحصاری" in mini["gold"], "اسکین انحصاری" in mini["silver"]), (1, True, False))
        # the longest state still fits a photo caption, so the price at the end is never cut
        BotConfig.objects.update_or_create(id=1, defaults={"pass_timed_from": battlepass.next_season_key()})
        info = {**page.get_subscription_info(self.u), "pass_skin": battlepass.gold_skin_perk(),
                "prices": dict.fromkeys(("silver", "gold"), (250_000, 500_000, 50, 600_000))}
        for active in (True, False):
            plain = re.sub("<[^>]+>", "", page._render_subscription_text({**info, "is_active": active}))
            self.assertLess(len(plain.encode("utf-16-le")) // 2, 1_000)
        battlepass.set_skin_for("all")
        bot, mini = texts()
        self.assertNotIn("اسکین انحصاری", bot + mini["gold"])

    def test_owner_of_the_skin_gets_shards(self):
        _gold(self.u)
        skin_sales.grant(self.u, battlepass.season_skin(battlepass.season_key()))
        with self.day(22):
            self.assertEqual(battlepass.pick_skin(self.u, ""), {"shards": 300})
        self.assertEqual(SkinAlbum.objects.get(user=self.u).shards, 300)

    def test_admin_changes_the_months_skin(self):
        from bot.handlers.skins_admin import _pass_sync
        season = battlepass.next_season_key()
        n = next(i for i, s in enumerate(skin_sales.PASS_ORDER) if skin_sales.key_of(s) != battlepass.season_skin(season))
        _pass_sync(["set", season, str(n)])
        self.assertEqual(battlepass.season_skin(season), skin_sales.key_of(skin_sales.PASS_ORDER[n]))
        with self.assertRaises(GameError):                    # a month nobody may set
            _pass_sync(["set", "sh_1400_01", "0"])
        with self.assertRaises(GameError):                    # a skin that is sold
            battlepass.set_season_skin(season, "homa_exclusive")
        for expected in ("all", "premium", "gold"):
            _pass_sync(["who"])
            self.assertEqual(BotConfig.objects.get(id=1).pass_skin_for, expected)
        for parts in (["pass"], ["slot", season]):
            _text, kb = _pass_sync(parts)
            self.assertTrue(all(len(b.callback_data.encode()) <= 64 for row in kb.inline_keyboard for b in row))

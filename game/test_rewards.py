"""The reward engine (game/rewards.py): one size for everybody in hunts, shown = paid, the owner's numbers."""
from unittest.mock import patch

from django.contrib.auth.models import User as Staff
from django.test import TestCase
from django.urls import reverse

from bio_lab.models import BotConfig, Creature, User
from game import achievements, alliance, battlepass, dispatch, events, guardian, rewards, spitgame, word_reward, worldboss
from game.groupdrops import reward_for
from game.login_calendar import calendar_preview, grant_day
from game.rewards import FLOOR, RULES, Calc


class RewardTests(TestCase):
    def setUp(self):
        rewards.clear_cache()
        self.addCleanup(rewards.clear_cache)
        self.u = User.objects.create(id=21, coins=0, dna_fragments=0)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", level=60, rarity="mythic", is_active=True,
                                         base_hp=2_000, base_atk=700, base_def=500, base_spd=500)

    def coins(self):
        return User.objects.get(id=self.u.id).coins

    def test_every_prize_is_the_same_number_of_hunts_for_everybody(self):
        for key, rule in RULES.items():
            for power in (1_000, 3_000, 6_000, 11_000, 16_000):
                unit = rewards.hunt_value(max(FLOOR, power) if rule.floor else power)
                calc = Calc(power)
                self.assertAlmostEqual(calc.gold(key) / unit[0] / rule.gold, 1, delta=0.01, msg=(key, power))
                if rule.dna:
                    self.assertAlmostEqual(calc.dna(key) / unit[1] / rule.dna, 1, delta=0.05, msg=(key, power))

    def test_more_power_never_pays_less(self):
        for key in RULES:
            amounts = [Calc(p).gold(key) for p in range(0, 18_000, 500)]
            self.assertEqual(amounts, sorted(amounts), key)
        self.assertEqual(Calc(0).gold("login"), Calc(FLOOR).gold("login"))
        self.assertLess(Calc(1_000).gold("dispatch"), Calc(FLOOR).gold("dispatch"))   # the kaiju that works

    def test_the_strongest_kaiju_counts_wherever_it_is(self):
        weak = Creature.objects.create(owner=self.u, name="گرگ", rarity="common")
        Creature.objects.filter(id=self.c.id).update(is_active=False)
        Creature.objects.filter(id=weak.id).update(is_active=True)
        from game.creature import creature_power

        self.assertEqual(Calc.for_user(self.u).power, creature_power(self.c, []))
        self.assertGreater(Calc.for_user(self.u).power, FLOOR)

    def test_owner_numbers(self):
        base, other = Calc(6_000).gold("login"), Calc(6_000).gold("wheel_daily")
        rewards.save_config(100, {"login": RULES["login"].gold * 2, "wheel_daily": RULES["wheel_daily"].gold})
        self.assertAlmostEqual(Calc(6_000).gold("login") / base, 2, delta=0.02)
        self.assertEqual(Calc(6_000).gold("wheel_daily"), other)
        self.assertEqual(BotConfig.objects.get(id=1).reward_rates["rates"], {"login": 64})   # only what differs
        rewards.save_config(50, {})
        self.assertAlmostEqual(Calc(6_000).gold("login") / base, 0.5, delta=0.02)
        rewards.save_config(100, {"spit_extra": 0})
        self.assertEqual((Calc(6_000).gold("spit_extra"), Calc(6_000).dna("spit_extra")), (0, 0))
        for bad in ((0, {}), (100, {"login": -1}), (100, {"login": 1e9}), (100, {"login": float("nan")}), (float("inf"), {})):
            with self.assertRaises(ValueError):
                rewards.save_config(*bad)

    def test_shown_is_paid(self):
        shown = calendar_preview(self.u)["days"][3]
        got = grant_day(self.u, 4)
        self.assertEqual((got["coins"], got["dna"]), (shown["gold"], shown["dna"]))

        st, before = events.status(self.u), self.coins()
        events.claim_daily(self.u)
        self.assertEqual(self.coins() - before, st["today_reward"].get("coins", 0))

        with patch.object(battlepass, "tier_for_points", return_value=8), patch.object(battlepass, "open_tier", return_value=30):   # any day of the month
            st = battlepass.status(self.u)
            promised = sum(battlepass.free_reward(t, st["calc"]).get("coins", 0) for t in range(1, 9))
            self.assertEqual(battlepass.claim(self.u)["reward"]["coins"], promised)

    def test_the_whole_pass_adds_up_to_its_rule(self):
        calc = Calc(6_000)
        for track in ("free", "premium", "royal"):
            total = sum(getattr(battlepass, f"{track}_reward")(t, calc).get("coins", 0) for t in range(1, battlepass.MAX_TIER + 1))
            self.assertAlmostEqual(total / calc.gold(f"pass_{track}"), 1, delta=0.01, msg=track)

    def test_group_prizes_and_workers(self):
        for kind in ("chest", "ambush", "egg", "capsule", "jackpot"):
            self.assertGreater(reward_for(self.u, kind)["coins"], 1_000, kind)
        self.assertNotIn("coins", reward_for(self.u, "vein"))
        with patch.object(word_reward.random, "choices", return_value=["jackpot"]):
            kind, amount, *_ = word_reward._roll_prize(self.u)
        self.assertEqual((kind, self.coins()), ("jackpot", amount))
        self.assertEqual(worldboss.hit_reward(6_000), (Calc(6_000).gold("worldboss"), Calc(6_000).dna("worldboss")))
        self.assertGreaterEqual(guardian.salary_for(Creature(name="گرگ", rarity="common"))[0], 1_000)
        self.assertEqual(alliance.war_member_gold(self.u), Calc.for_user(self.u).gold("war"))
        self.assertEqual(sorted(dispatch.HOURS_SHARE), [2, 6, 12, 24])
        self.assertEqual([p["rank"] for p in spitgame.week_info(self.u.id)["prizes"]], [1, 2, 3])

    def test_achievements_pay_what_they_show(self):
        items = [i for i in achievements.evaluate(self.u)["items"] if i["earned"] and not i["claimed"]]
        self.assertTrue(items)
        want = sum(i["reward"].get("coins", 0) for i in items)
        before = self.coins()
        self.assertEqual(achievements.claim_all(self.u)["reward"].get("coins", 0), want)
        self.assertEqual(self.coins() - before, want)

    def test_panel(self):
        self.client.force_login(Staff.objects.create_superuser("boss", password="x"))
        url = reverse("panel:rewards")
        page = self.client.get(url).content.decode()
        for rule in RULES.values():
            self.assertIn(rule.title, page)
        self.client.post(url, {"action": "save", "all": "120", "rate_login": "40", "rate_fortune": ""})
        self.assertEqual(rewards.config(), {"all": 120.0, "rates": {"login": 40.0}})
        self.client.post(url, {"action": "save", "all": "abc"})
        self.assertEqual(rewards.config()["all"], 120.0)
        self.client.post(url, {"action": "reset"})
        self.assertEqual(rewards.config(), {"all": 100, "rates": {}})


class BoxPriceTests(TestCase):
    def test_legendary_box_is_full_price_from_hall_5(self):
        from unittest.mock import patch
        from bot.handlers.lootbox import _biocrate_detail_text
        from game.lootbox import priced_biocrate_cfg

        got = {}
        for hall in range(1, 7):
            with patch("game.buildings.main_hall_level", return_value=hall):
                got[hall] = [priced_biocrate_cfg(None, t) for t in ("epic", "legendary")]
        self.assertEqual([got[h][1]["gold"] for h in got], [10_000, 20_000, 30_000, 40_000, 50_000, 50_000])
        self.assertEqual([got[h][1]["dna"] for h in got], [1_100, 2_200, 3_300, 4_400, 5_500, 5_500])
        self.assertEqual((got[5][0]["gold"], got[6][0]["gold"]), (8_333, 10_000))    # the others follow the cap
        self.assertIn("لیست کامل", _biocrate_detail_text("legendary", got[4][1]))
        self.assertNotIn("لیست کامل", _biocrate_detail_text("legendary", got[5][1]))

import random
from collections import Counter
from unittest.mock import patch

from django.test import TestCase

from bio_lab.models import Creature, CreaturePickTicket, DailyActionLog, Equipment, Team, User
from game import alchemy as al
from game.creature import GameError


class AlchemyTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=700, dna_fragments=10**7, alchemy_ticket_2=40, alchemy_ticket_4=20, alchemy_ticket_6=12)

    def gear(self, rarity, n=1, level=1):
        return [Equipment.objects.create(owner=self.u, slot="weapon", template_key="t", name="x", rarity=rarity, level=level)
                for _ in range(n)]

    def kaiju(self, rarity="common", element="fire", **kw):
        kw.setdefault("is_active", False)
        return Creature.objects.create(owner=self.u, name="سیمرغ", element=element, rarity=rarity,
                                       base_hp=100, base_atk=40, base_def=30, base_spd=20, **kw)

    def picks(self, *objs):
        return [{"kind": "creature" if isinstance(o, Creature) else "equipment", "id": o.id} for o in objs]

    def test_the_app_points_at_the_furnace(self):
        """Seals in hand show on the «پایگاه» tile; the lobby speaks only when something is being missed."""
        from telgame_site.mini.api import market
        from telgame_site.mini.core import resources

        self.assertEqual(resources(self.u)["seals"], 72)
        self.assertEqual(market.hub_badges(self.u), {"market": 72})
        self.assertEqual(market.home_line(self.u, 4), {"full": "مُهر سیمرغ"})
        self.assertIsNone(market.home_line(self.u, 3))   # alchemy still locked
        self.u.alchemy_ticket_6, self.u.alchemy_ticket_4, self.u.alchemy_ticket_2 = 11, 19, 39
        self.assertIsNone(market.home_line(self.u, 4))
        self.u.dna_fragments = al.dna_cost_for(4)        # enough for the two cheaper rites only
        self.assertEqual(market.hub_badges(self.u), {"market": 58})
        CreaturePickTicket.objects.create(user=self.u, rarity="mythic")
        self.assertEqual(market.home_line(self.u, 4), {"picks": 1})

    def test_the_bot_box_result_links_to_the_furnace(self):
        from bot.handlers.lootbox import _seal_row

        self.assertEqual(_seal_row({"seal_ok": True, "prizes": {"alchemy_t2": 2, "alchemy_t6": 1}})[0].callback_data, "menu:blackmarket")
        self.assertIsNone(_seal_row({"seal_ok": False, "prizes": {"alchemy_t2": 2}}))
        self.assertIsNone(_seal_row({"seal_ok": True, "prizes": {"dna": 5}}))

    def test_points_as_the_owner_set_them(self):
        order = ("common", "rare", "epic", "legendary", "mythic")
        gear = [al.score_equipment(self.gear(r)[0]).raw_score for r in order]
        kaiju = [round(al.score_creature(self.kaiju(r)).raw_score, 2) for r in order]
        self.assertEqual((gear, kaiju), ([1.3, 1.6, 2, 2.5, 5], [2, 3, 4.4, 5.5, 11]))
        full = al.preview(self.u, 6, self.picks(*self.gear("mythic", 6)))
        self.assertEqual((full["score"], full["fill"], full["score_cap"]), (30, .3, 100))
        self.assertEqual((full["loot"]["unit_chance_pct"], full["loot"]["weak_chance_pct"]), (16, 31))   # the mythic row is only mythics
        # the ratio holds at every level, and strong victims fill the furnace but never overflow it
        self.assertAlmostEqual(al._equip_raw(self.gear("mythic", level=30)[0]), 2 * al._equip_raw(self.gear("legendary", level=30)[0]))
        strong = [self.kaiju("mythic", star_level=5, level=140) for _ in range(6)]
        self.assertEqual(al.preview(self.u, 6, self.picks(*strong))["fill"], 1)

    def test_always_one_star_level_one_and_never_above_mythic(self):
        random.seed(5)
        seen = Counter()
        for size in al.TICKET_SIZES:
            for kind in ("unit_mythic", "unit_legend", "unit_epic", "unit_weak"):
                for fill in (0.0, .5, 1.0):
                    seen.update(al._unit_rarity(kind, size, fill)[1] for _ in range(2000))
        self.assertEqual(set(seen), {"common", "rare", "epic", "legendary", "mythic"})
        for slot in ("creature", "equip"):
            for rarity in ("rare", "legendary", "mythic"):
                with patch.object(al, "_blend_tables", return_value=[("unit_mythic", 100.0)]), \
                        patch.object(al, "_unit_rarity", return_value=(slot, rarity)):
                    out = al.perform(self.u, 6, self.picks(*self.gear("mythic", 6)))["reward"]
                if slot == "creature":
                    self.assertEqual((out["creature"].star_level, out["creature"].level, out["creature"].rarity), (1, 1, rarity))
                else:
                    self.assertEqual((out["equipment"].level, out["equipment"].rarity), (1, rarity))

    def test_ascended_gear_never_burns(self):
        for rarity in ("titan", "cosmic"):
            piece = self.gear(rarity)[0]
            with self.assertRaises(GameError):
                al.preview(self.u, 2, self.picks(piece, *self.gear("rare")))
            self.assertNotIn(piece.id, {i.obj_id for i in al.candidates_equipment(self.u)})

    def test_diamonds_once_a_day_then_their_share_spreads(self):
        real, had = al._pick_weighted, self.u.diamonds
        with patch.object(al, "_pick_weighted", side_effect=lambda rows: "diamonds" if "diamonds" in dict(rows) else real(rows)):
            first = al.perform(self.u, 6, self.picks(*self.gear("mythic", 6)))["reward"]
            self.assertTrue(12 <= first["diamonds"] <= 28)
            self.u.refresh_from_db()
            self.assertEqual(self.u.diamonds - had, first["diamonds"])
            for size in al.TICKET_SIZES:
                self.assertNotIn("diamonds", al.perform(self.u, size, self.picks(*self.gear("mythic", size)))["reward"])
        loot = al.loot_preview(6, 100, diamonds=al.diamonds_left(self.u))
        self.assertEqual((loot["diamonds_today"], loot["diamonds_chance_pct"], loot["unit_chance_pct"]), (True, 0, 74))
        self.assertAlmostEqual(sum(loot["table_pct"].values()), 100, delta=.2)
        DailyActionLog.objects.filter(user=self.u, action=al.DIAMOND_ACTION).update(day="2020-01-01")   # a new day
        self.assertTrue(al.diamonds_left(self.u))

    def test_a_cheap_furnace_does_not_touch_patience(self):
        User.objects.filter(pk=self.u.pk).update(alchemy_pity=4)
        for rarity in ("rare", "mythic"):
            with patch.object(al, "_unit_rarity", return_value=("equip", rarity)), \
                    patch.object(al, "_blend_tables", return_value=[("unit_weak", 100.0)]):
                out = al.perform(self.u, 6, self.picks(*self.gear("mythic", 6)))
            self.u.refresh_from_db()
            self.assertEqual((out["pity_counts"], self.u.alchemy_pity), (False, 4))
        self.assertEqual([al.pity_counts(6, .69), al.pity_counts(6, .7), al.pity_counts(4, 1)], [False, True, False])

    def strong(self, n):
        """A furnace over 70% whose victims are not all mythic kaiju."""
        return [self.kaiju("mythic", star_level=3) for _ in range(n - 1)] + self.gear("mythic")

    def test_six_mythic_kaiju_bring_a_mythic_kaiju(self):
        """Owner 2026-12-25, the 6-seal only: never a lower rarity, gear or materials; one star, by luck two."""
        from bot.handlers.alchemy import _prize_lines, _prize_list

        random.seed(3)
        User.objects.filter(pk=self.u.pk).update(alchemy_pity=3, alchemy_ticket_6=400, dna_fragments=10**9)
        stars = Counter()
        for _ in range(150):
            out = al.perform(self.u, 6, self.picks(*[self.kaiju("mythic") for _ in range(6)]))
            got = out["reward"]["creature"]
            self.assertEqual((got.rarity, got.level, out["pity_counts"]), ("mythic", 1, False))
            self.assertIn(f"{got.star_level} ستاره", "\n".join(_prize_lines(out["reward"])))
            stars[got.star_level] += 1
        self.assertEqual(set(stars), {1, 2})
        self.assertAlmostEqual(stars[2] / 1.5, al.SURE_TWO_STARS, delta=12)
        self.u.refresh_from_db()
        self.assertEqual(self.u.alchemy_pity, 3)
        loot = al.preview(self.u, 6, self.picks(*[self.kaiju("mythic") for _ in range(6)]))["loot"]
        self.assertEqual(al.prize_rows(loot), [["unit", "حتماً یه هیولای اساطیری، 1 یا 2 ستاره"]])
        self.assertNotIn("خرده", "".join(_prize_list(loot)))

    def test_no_screen_shows_a_chance(self):
        from bot.handlers.alchemy import _prize_list
        from game import guide

        for size in al.TICKET_SIZES:
            for fill in (.2, .6, 1.0):
                for diamonds in (True, False):
                    loot = al.loot_preview(size, 10, fill, diamonds)
                    self.assertNotRegex("".join(_prize_list(loot)), "[%٪]")
                    self.assertEqual("diamonds" in [k for k, _ in al.prize_rows(loot)], diamonds and loot["diamonds_chance_pct"] > 0)
        rows = dict(next(v for v in vars(guide).values() if isinstance(v, dict) and "blackmarket" in v)["blackmarket"][3])
        self.assertNotRegex(rows["🎁 جایزه‌ها"] + rows["👑 شش هیولای اساطیری"], "[%٪]")

    def test_other_seals_and_victims_keep_the_old_tables(self):
        for victims in ([self.kaiju("mythic") for _ in range(2)], [self.kaiju("mythic") for _ in range(4)], self.gear("mythic", 6),
                        [self.kaiju("mythic") for _ in range(5)] + self.gear("mythic"), [self.kaiju("mythic") for _ in range(5)] + [self.kaiju("legendary")]):
            prev = al.preview(self.u, len(victims), self.picks(*victims))
            self.assertFalse(prev["sure"] or "sure" in prev["loot"])
        slots = set()
        for _ in range(60):   # mythic gear may still bring either
            with patch.object(al, "_blend_tables", return_value=[("unit_mythic", 100.0)]):
                out = al.grant_alchemy_rewards(self.u, 6, 30, al.resolve_inputs(self.u, self.picks(*self.gear("mythic", 6))), "C")
            slots.add("creature" if out.get("creature") else "equip")
            if out.get("creature"):
                self.assertEqual(out["creature"].star_level, 1)
        self.assertEqual(slots, {"creature", "equip"})

    def test_golden_patience_counts_the_top_seal_only(self):
        with patch.object(al, "_blend_tables", return_value=[("unit_weak", 100.0)]), \
                patch.object(al, "_unit_rarity", return_value=("equip", "rare")):
            for size in (2, 4):
                al.perform(self.u, size, self.picks(*self.gear("common", size)))
                self.u.refresh_from_db()
                self.assertEqual(self.u.alchemy_pity, 0)
            for turn in range(1, 6):
                out = al.perform(self.u, 6, self.picks(*self.strong(6)))
                self.u.refresh_from_db()
                self.assertEqual(self.u.alchemy_pity, turn % 5)
                self.assertEqual(bool(out["reward"].get("pity")), turn == 5)
        ticket = CreaturePickTicket.objects.get(user=self.u)
        self.assertEqual((ticket.rarity, ticket.star_level), ("mythic", 1))

    def test_a_mythic_resets_patience(self):
        User.objects.filter(pk=self.u.pk).update(alchemy_pity=4)
        self.u.refresh_from_db()
        with patch.object(al, "_blend_tables", return_value=[("unit_mythic", 100.0)]), \
                patch.object(al, "_unit_rarity", return_value=("creature", "mythic")):
            al.perform(self.u, 2, self.picks(*self.gear("common", 2)))
            self.u.refresh_from_db()
            self.assertEqual(self.u.alchemy_pity, 4)     # a small seal does not reset it either
            al.perform(self.u, 6, self.picks(*self.strong(6)))
        self.u.refresh_from_db()
        self.assertEqual(self.u.alchemy_pity, 0)
        self.assertFalse(CreaturePickTicket.objects.exists())

    def test_which_boxes_hold_seals(self):
        from game.constants import BIOCRATE_TIERS
        def share(tier):
            row = BIOCRATE_TIERS[tier]["side_prizes"]
            return [round(100 * row.get(f"alchemy_t{n}", 0) / sum(row.values()), 2) for n in (2, 4, 6)]
        self.assertEqual((share("basic"), share("rare")), ([0, 0, 0], [0, 0, 0]))
        self.assertEqual(share("epic"), [1.4, 1.86, .93])            # 13.95 / 18.6 / 9.3 before
        self.assertEqual(share("legendary"), [3.75, 8.75, 10.0])     # 7.5 / 17.5 / 20 before

    def test_shared_element_passes_on_but_premium_does_not(self):
        with patch.object(al, "_blend_tables", return_value=[("unit_mythic", 100.0)]), \
                patch.object(al, "_unit_rarity", return_value=("creature", "mythic")):
            for _ in range(5):
                out = al.perform(self.u, 2, self.picks(self.kaiju(element="water"), self.kaiju(element="water")))
                self.assertEqual(out["reward"]["creature"].element, "water")
        score = al.score_creature
        self.assertIsNone(al.shared_element([score(self.kaiju(element="crystal")), score(self.kaiju(element="crystal"))]))
        self.assertIsNone(al.shared_element([score(self.kaiju()), al.score_equipment(self.gear("rare")[0])]))

    def test_suggest_never_offers_what_matters(self):
        keep = [self.kaiju("legendary", star_level=3), self.kaiju("legendary", custom_name="رعد"),
                self.kaiju("mythic"), self.kaiju("legendary", is_active=True)]
        mate = self.kaiju("legendary")
        Team.objects.create(owner=self.u, slot1=mate)
        spare = [self.kaiju("epic"), *self.gear("legendary"), *self.gear("mythic")]
        got = {(i.kind, i.obj_id) for i in al.suggest(self.u, 4)}
        self.assertEqual(got, {("creature", spare[0].id), ("equipment", spare[1].id)})
        guarded = {i.obj_id: i.guarded for i in al.candidates_creatures(self.u)}
        self.assertEqual((guarded[keep[0].id], guarded[keep[1].id], guarded[mate.id]), ("3 ستاره", "نام‌دار", "توی تیم"))

    def test_rite_burns_and_pays_once(self):
        gone = self.gear("epic", 2)
        before = self.u.dna_fragments
        al.perform(self.u, 2, self.picks(*gone))
        self.u.refresh_from_db()
        self.assertEqual((self.u.alchemy_ticket_2, self.u.dna_fragments), (39, before - 1500))
        with self.assertRaises(GameError):
            al.perform(self.u, 2, self.picks(*gone))

    def test_a_seal_that_does_not_fit_becomes_gold(self):
        User.objects.filter(pk=self.u.pk).update(alchemy_ticket_6=11, alchemy_ticket_4=20, coins=100)
        self.u.refresh_from_db()
        top, mid = al.give(self.u, 6, 3), al.give(self.u, 4, 2)
        self.u.refresh_from_db()
        self.assertEqual((self.u.alchemy_ticket_6, self.u.alchemy_ticket_4), (12, 20))
        self.assertEqual((top["added"], top["over"], top["gold"]), (1, 2, 50_000))
        self.assertEqual(self.u.coins, 100 + 50_000 + 10_000)
        self.assertEqual(al.seal_notes([top, mid]), ["1× مُهر سیمرغ", "مُهر سیمرغ پر بود؛ 2 تا شد 50,000 طلا",
                                                     "مُهر آذر پر بود؛ 2 تا شد 10,000 طلا"])
        self.assertLess(al.OVERFLOW_GOLD[2], al.OVERFLOW_GOLD[4])
        self.assertLess(al.OVERFLOW_GOLD[4], al.OVERFLOW_GOLD[6])

    def test_full_seals_from_boxes_and_chests_are_paid_and_said(self):
        from bot.loot_text import box_reveal, boxes_text, chest_card, chests_text
        from game import lootbox
        from game.arena_chests import grant_chest_contents
        rolls = [{"kind": "prize", "prize": "alchemy_t2", "amount": 3, "rarity": "common", "tier": "common"} for _ in range(2)]
        before = self.u.coins
        lootbox._grant_side_prizes(self.u, rolls)      # 40/40 already
        self.u.refresh_from_db()
        self.assertEqual((self.u.alchemy_ticket_2, self.u.coins - before), (40, 3_000))
        tot = lootbox.prize_totals(rolls)
        self.assertEqual((tot["alchemy_t2"], tot["over_alchemy_t2"], tot["gold_alchemy_t2"]), (6, 6, 3_000))
        for text in (box_reveal("باکس", rolls[0]), boxes_text("باکس", {"opened": 2, "prizes": tot})):
            self.assertIn("6 تا شد 3,000 طلا", text)
        res = grant_chest_contents(self.u, "mega", 0)
        self.assertGreater(res["seals"][0]["gold"], 0)
        for text in (chest_card(res), chests_text([res, res])):
            self.assertIn("مُهر سیمرغ پر بود", text)

    def test_boxes_do_not_mint_gold_through_full_seals(self):
        """Even with every seal full, a box pays back far less gold than it costs."""
        from game.constants import BIOCRATE_TIERS
        random.seed(8)
        from game import lootbox
        for tier, cfg in BIOCRATE_TIERS.items():
            side = max(0.0, 1 - cfg["creature_chance"]) * (1 - cfg["equip_chance"])
            total = sum(cfg["side_prizes"].values())
            rolls = [lootbox._side_prize(cfg, tier) for _ in range(4000)]
            back = sum(r["amount"] if r["prize"] == "coins" else r["amount"] * al.OVERFLOW_GOLD.get(
                lootbox._ALCHEMY_PRIZE_KEYS.get(r["prize"]), 0) for r in rolls) / len(rolls)
            self.assertGreater(total, 0)
            self.assertLess(back * side, .6 * cfg["gold"], tier)

    def test_mini_app(self):
        from telgame_site.mini.api import market

        def raw(view):
            while hasattr(view, "__wrapped__"):
                view = view.__wrapped__
            return view
        from types import SimpleNamespace as NS
        a, b = self.kaiju(element="earth"), self.kaiju(element="earth")
        with patch.object(market, "hall_gate"):
            panel = raw(market.panel)(None, self.u)
            self.assertEqual((panel["pity"], panel["pity_goal"], panel["score_caps"][6]), (0, 5, 100.0))
            tiles = raw(market.candidates)(NS(GET={"tab": "creature"}), self.u)["items"]
            self.assertEqual({t["card"]["id"] for t in tiles}, {a.id, b.id})
            self.assertEqual(len(raw(market.suggest)(NS(GET={"size": "2"}), self.u)["items"]), 2)
            body = {"size": 2, "picks": self.picks(a, b)}
            self.assertTrue(raw(market.preview)(None, self.u, body)["element"])
            out = raw(market.perform)(None, self.u, body)
            self.assertEqual(out["tickets"][2], 39)
            for bad in ({"size": 3, "picks": []}, {"size": 2, "picks": "x"}, {"size": 2, "picks": [{}]},
                        {"size": 2, "picks": [{"kind": "creature", "id": "a"}] * 2}):
                with self.assertRaises(GameError):
                    raw(market.perform)(None, self.u, bad)

    def test_the_result_names_the_exact_prize(self):
        """Owner 2026-12-21: «هیولای اساطیری» alone did not say which kaiju came out."""
        from bot.handlers.alchemy import _prize_lines, _prize_photo

        seen = set()
        for row in ("unit_mythic", "unit_weak", "mats", "buff", "diamonds"):
            for _ in range(12):
                with patch.object(al, "_pick_weighted", return_value=row):
                    reward = al.grant_alchemy_rewards(self.u, 6, 90.0, [], "S")
                text = "\n".join(_prize_lines(reward))
                got = reward.get("creature") or reward.get("equipment")
                if got is not None:
                    seen.add(type(got).__name__)
                    self.assertIn(f"«{got.name}»", text)
                    self.assertIn(f"«{got.name}»", reward["text"])
                    self.assertTrue(_prize_photo(reward))
                elif row == "mats":
                    self.assertIn(f"{reward['mats']['dust']:,}", text)
                    self.assertIn("خرده‌ی ستاره", text)
                elif row == "buff":
                    self.assertIn(reward["buff"]["label"], text)
                else:
                    self.assertIn(f"+{reward['diamonds']:,}", text)
        self.assertEqual(seen, {"Creature", "Equipment"})

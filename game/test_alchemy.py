import random
from collections import Counter
from unittest.mock import patch

from django.test import TestCase

from bio_lab.models import Creature, CreaturePickTicket, Equipment, Team, User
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

    def test_three_junk_mythics_do_not_fill_the_top_seal(self):
        three = al.preview(self.u, 6, self.picks(*self.gear("mythic", 3), *self.gear("common", 3)))
        self.assertLess(three["fill"], 0.85)
        five = al.preview(self.u, 6, self.picks(*self.gear("mythic", 5), *self.gear("common", 1)))
        self.assertGreaterEqual(five["score"], 99)

    def test_star_odds(self):
        random.seed(5)
        n = 40_000
        got = Counter(al._star_for("mythic", 1.0, 6) for _ in range(n))
        self.assertEqual(set(got), {1, 2, 3})
        for star, share in ((1, .70), (2, .25), (3, .05)):
            self.assertAlmostEqual(got[star] / n, share, delta=.01)
        self.assertLessEqual(max(al._star_for("mythic", 1.0, 2) for _ in range(5000)), 2)
        self.assertLessEqual(max(al._star_for("legendary", 1.0) for _ in range(5000)), 3)

    def test_never_cosmic(self):
        random.seed(6)
        got = {al._unit_rarity("unit_mythic", 6, 1.0)[1] for _ in range(20_000)}
        self.assertEqual(got, {"mythic", "titan"})

    def test_golden_patience(self):
        common = {"unit_weak": 100.0}
        with patch.object(al, "_blend_tables", return_value=list(common.items())), \
                patch.object(al, "_unit_rarity", return_value=("equip", "rare")):
            for turn in range(1, 11):
                out = al.perform(self.u, 4, self.picks(*self.gear("common", 4)))
                self.u.refresh_from_db()
                self.assertEqual(self.u.alchemy_pity, turn * 2 % 20)
                self.assertEqual(bool(out["reward"].get("pity")), turn == 10)
        ticket = CreaturePickTicket.objects.get(user=self.u)
        self.assertEqual((ticket.rarity, ticket.star_level), ("mythic", 1))

    def test_a_mythic_resets_patience(self):
        User.objects.filter(pk=self.u.pk).update(alchemy_pity=18)
        self.u.refresh_from_db()
        with patch.object(al, "_blend_tables", return_value=[("unit_mythic", 100.0)]), \
                patch.object(al, "_unit_rarity", return_value=("creature", "mythic")):
            al.perform(self.u, 6, self.picks(*self.gear("common", 6)))
        self.u.refresh_from_db()
        self.assertEqual(self.u.alchemy_pity, 0)
        self.assertFalse(CreaturePickTicket.objects.exists())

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
            self.assertEqual((panel["pity"], panel["pity_goal"], panel["soft"][6]), (0, 20, 48.0))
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

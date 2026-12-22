"""«بلعیدن هیولا»: which kaiju count as valuable, the bot's filters, and the Mini App's guard."""
import json
from unittest.mock import patch

from django.test import TestCase

from bio_lab.models import Creature, DefenseTeam, Equipment, SkillBook, Team, User
from bot.handlers import private
from game import valuable


def _view(**kw):
    return {"rarity": "all", "element": "all", "hide": False, "armed": None, "okayed": set(), "shown": set(), **kw}


class DevourTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=31, coins=0)
        self.target = self.kaiju("سیمرغ", rarity="mythic", is_active=True, base_hp=5_000, base_atk=900)
        self.junk = [self.kaiju("گرگ", element="water") for _ in range(3)]
        self.gold = self.kaiju("بهرام", rarity="mythic")

    def kaiju(self, name, **kw):
        kw = {"element": "fire", "rarity": "common", "is_active": False, **kw}
        return Creature.objects.create(owner=self.u, name=name, **kw)

    def judge(self):
        return valuable.judge(self.u, list(Creature.objects.filter(owner=self.u)))

    def test_who_is_valuable(self):
        a, b, c, d, e = (self.kaiju("گرگ") for _ in range(5))
        Team.objects.create(owner=self.u, slot2=a)
        DefenseTeam.objects.create(owner=self.u, slot1=b)
        Equipment.objects.create(owner=self.u, slot="weapon", template_key="x", name="x", equipped_on=c)
        SkillBook.objects.create(user=self.u, creature=d, ranks={"x": 1})
        SkillBook.objects.create(user=self.u, creature=e)   # opened, nothing learned
        starred, high, named = self.kaiju("گرگ", star_level=3), self.kaiju("گرگ", level=30), self.kaiju("گرگ", custom_name="رکس")
        worth = self.judge()
        self.assertEqual(worth[a.id].hard, ("توی تیم نبرد",))
        self.assertEqual(worth[b.id].hard, ("توی تیم دفاع",))
        for k in (c, d, starred, high, named):
            self.assertTrue(worth[k.id].hard, k.id)
        self.assertIn("قوی‌ترین هیولات", worth[self.target.id].hard)
        self.assertEqual((worth[self.gold.id].hard, worth[self.gold.id].soft), ((), ("اساطیری",)))
        for k in (e, *self.junk):
            self.assertNotIn(k.id, worth)

    def test_only_mythic_counts_by_itself(self):
        """The players' complaint of 2026-12-22: a page of fresh 1★ crystal kaiju was all «مهم»."""
        from telgame_site.mini.api import creature as api

        fresh = [self.kaiju("یشم‌تن", element=el, rarity=r)
                 for el in ("crystal", "plasma", "fire") for r in ("common", "rare", "epic", "legendary")]
        geared = self.kaiju("یشم‌تن", element="crystal", rarity="epic")
        Equipment.objects.create(owner=self.u, slot="weapon", template_key="x", name="x", equipped_on=geared)
        worth = self.judge()
        self.assertEqual([c.id for c in fresh if c.id in worth], [])
        self.assertEqual(worth[geared.id].reasons, ("1 تجهیز پوشیده",))
        self.assertTrue(all(private._devour_autopick_ok(c, _view(), worth) for c in fresh))
        self.assertFalse(private._devour_autopick_ok(geared, _view(rarity="epic"), worth))
        marked = {r["id"] for r in api._devour_view(self.u, self.target, [])["candidates"] if "why" in r}
        self.assertEqual(marked, {geared.id, self.gold.id})

    def test_same_number_of_queries_for_a_big_roster(self):
        few = list(Creature.objects.filter(owner=self.u))
        with self.assertNumQueries(9):
            valuable.judge(self.u, few)
        many = few + [self.kaiju("گرگ") for _ in range(40)]
        with self.assertNumQueries(9):
            valuable.judge(self.u, many)

    def test_bot_filters(self):
        class Tg:
            id, username, first_name, last_name, language_code, is_bot = 31, None, "x", None, "fa", False

        with patch.object(private, "get_or_create_user", return_value=(self.u, False)):
            target, scored, need, worth = private._devour_list_sync(Tg, self.target.id)
        self.assertEqual(scored[-1][0].id, self.gold.id)   # the valuable ones are last
        ids = lambda **kw: {c.id for c, _xp in private._devour_filtered(scored, _view(**kw), worth)}
        self.assertEqual(ids(rarity="mythic"), {self.gold.id})
        self.assertEqual(ids(element="water"), {c.id for c in self.junk})
        self.assertNotIn(self.gold.id, ids(hide=True))
        self.assertFalse(private._devour_autopick_ok(self.gold, _view(), worth))
        self.assertTrue(private._devour_autopick_ok(self.gold, _view(rarity="mythic"), worth))
        text, kb = private._devour_list_render(target, scored, {self.junk[0].id}, 0, need, worth, _view())
        data = [b.callback_data for row in kb.inline_keyboard for b in row]
        for want in ("devour_tab:%d:mythic", "devour_el:%d", "devour_hide:%d", "devour_all:%d", "devour_none:%d", "devour_multi:%d"):
            self.assertIn(want % target.id, data)
        self.assertLess(len(text), 1_000)
        # a filter whose kaiju are all gone falls back to «همه»
        stale = _view(rarity="epic", element="earth")
        private._devour_list_render(target, scored, set(), 0, need, worth, stale)
        self.assertEqual((stale["rarity"], stale["element"]), ("all", "all"))

    def test_bot_stops_when_one_became_valuable_after_the_question(self):
        with patch.object(private, "get_or_create_user", return_value=(self.u, False)):
            self.assertIsNone(private._devour_multi_sync(None, self.target.id, [self.gold.id], set()))
            self.assertTrue(Creature.objects.filter(id=self.gold.id).exists())
            got = private._devour_multi_sync(None, self.target.id, [self.gold.id, self.junk[0].id], {self.gold.id})
        self.assertEqual(got["count"], 2)

    def test_mini_app(self):
        from telgame_site.mini.api import creature as api
        from game.creature import GameError

        rows = {r["id"]: r for r in api._devour_view(self.u, self.target, [])["candidates"]}
        self.assertEqual((rows[self.gold.id]["why"], rows[self.gold.id]["own"]), (["اساطیری"], False))
        self.assertNotIn("why", rows[self.junk[0].id])

        def eat(**data):
            view = api.devour
            while hasattr(view, "__wrapped__"):
                view = view.__wrapped__
            return view(None, self.u, {"id": self.target.id, **data})

        with self.assertRaises(GameError):
            eat(sacrifices=[self.junk[0].id, self.gold.id])
        self.assertEqual(Creature.objects.filter(owner=self.u).count(), 5)
        self.assertEqual(eat(sacrifices=[self.junk[0].id, self.gold.id], sure=[self.gold.id])["done"]["count"], 2)
        json.dumps(rows)

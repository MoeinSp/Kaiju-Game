"""Showing skins off in a group (game/skin_show.py, bot/handlers/skin_show.py)."""
import datetime

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from bio_lab.models import Creature, Group, GroupMembership, SkinShow, SkinUnlock, User
from bot.handlers import skin_show as cards
from game import keywords, skin_sales, skin_show, skins
from game.creature import GameError


class WordTests(SimpleTestCase):
    def test_words(self):
        for text, want in (("رونمایی", "brag"), ("رونمایی هما", "brag:s:homa"), ("رونمایی اسکین", "brag"), ("پز", None), ("پز هما", None), ("نبرد اسکین", "duel"), ("تالار اسکین", "hall"), ("اسکینش", "his"),
                           ("رونمایی محصول", None), ("رونمایی سیمرغ خوبه", None), ("اسکین", None), ("سلام", None)):
            self.assertEqual(cards.parse(keywords.normalize(text)), want, text)


class ShowTests(TestCase):
    CHAT = -900

    def _player(self, uid, slug, *themes):
        user = User.objects.create(id=uid, lab_name=f"lab{uid}")
        c = Creature.objects.create(owner=user, name=skins.NAMES[slug], element="fire", rarity="mythic", level=90, star_level=5, is_active=True)
        for i, theme in enumerate(themes):
            SkinUnlock.objects.create(user=user, key=f"{slug}_{theme}", paid=0, buyer_id=uid, serial=uid if theme == "exclusive" else None)
        return user, c

    def setUp(self):
        skin_sales.set_open(True)
        self.a, self.ca = self._player(1, "homa", "cyber", "exclusive")
        self.b, _ = self._player(2, "simurgh", "royal")
        self.none, _ = self._player(3, "rakhsh")

    def test_what_is_worn_comes_first_then_an_exclusive(self):
        self.assertEqual(skin_show.best_look(self.a)[1], "homa_exclusive")
        skins.change(self.a, self.ca.pk, {"action": "equip", "key": "homa_cyber"})
        self.assertEqual(skin_show.best_look(self.a)[1], "homa_cyber")
        self.assertEqual(skin_show.best_look(self.a, "homa_exclusive")[1], "homa_exclusive")
        self.assertIsNone(skin_show.best_look(self.a, "simurgh"))
        self.assertIsNone(skin_show.best_look(self.none))

    def test_one_vote_each_taken_back_by_a_second_press_and_never_for_oneself(self):
        pk, look = skin_show.brag(self.a, self.CHAT)
        self.assertEqual((look["holders"], look["serial"]), (1, 1))
        self.assertEqual(skin_show.vote(pk, 50, 0), {"result": "on", "votes": [1, 0]})   # 50 never played
        self.assertEqual(skin_show.vote(pk, 51, 0)["votes"], [2, 0])
        self.assertEqual(skin_show.vote(pk, 50, 0), {"result": "off", "votes": [1, 0]})
        with self.assertRaises(GameError):
            skin_show.vote(pk, self.a.pk, 0)

    def test_duel(self):
        with self.assertRaises(GameError):
            skin_show.duel(self.a, self.none, self.CHAT)
        with self.assertRaises(GameError):
            skin_show.duel(self.a, self.a, self.CHAT)
        pk, sides = skin_show.duel(self.a, self.b, self.CHAT)
        self.assertEqual([s["key"] for s in sides], ["homa_exclusive", "simurgh_royal"])
        with self.assertRaises(GameError):   # one at a time
            skin_show.duel(self.b, self.a, self.CHAT)
        skin_show.vote(pk, 50, 0)
        self.assertEqual(skin_show.vote(pk, 50, 1), {"result": "moved", "votes": [0, 1]})
        with self.assertRaises(GameError):
            skin_show.vote(pk, self.b.pk, 1)
        SkinShow.objects.filter(pk=pk).update(ends_at=timezone.now() - datetime.timedelta(seconds=1))
        self.assertEqual(skin_show.vote(pk, 51, 0), {"result": "over"})
        self.assertEqual(skin_show.close(pk)["winner"], 1)
        self.assertIsNone(skin_show.close(pk))   # announced once

    def test_hall_shows_this_groups_members_and_no_secret(self):
        group = Group.objects.create(id=self.CHAT, title="g")
        for user in (self.a, self.b, self.none):
            GroupMembership.objects.create(group=group, user=user)
        stranger, _ = self._player(4, "bahram", "exclusive")
        secret = skins.slug_of(skin_sales.coming()[0])
        hidden, _ = self._player(5, secret, "exclusive")
        GroupMembership.objects.create(group=group, user=hidden)
        wall = skin_show.hall(self.CHAT)
        self.assertEqual([c["key"] for c in wall["cells"]], ["homa_exclusive"])
        self.assertIsNone(wall["star"])
        skin_show.vote(skin_show.brag(self.b, self.CHAT)[0], 50, 0)
        self.assertEqual(skin_show.hall(self.CHAT)["star"]["votes"], 1)
        GroupMembership.objects.filter(user=self.a).update(left_at=timezone.now())
        self.assertEqual(skin_show.hall(self.CHAT)["cells"], [])

    def test_a_secret_name_gets_no_answer(self):
        self.assertIsNone(cards._want("x:" + skin_sales.coming()[0], self.b))

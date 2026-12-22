"""«جاش بده توی تیم»: the question after «انتخاب» when the attack team is full (2026-12-22)."""

import json
from types import SimpleNamespace

from django.test import TestCase

from bio_lab.models import Creature, DefenseTeam, Team, User
from game import attack_team, defense, team_place
from game.creature import GameError, set_active_creature


class TeamPlace(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=931, lab_name="x")
        self.a, self.b, self.c, self.new = [
            Creature.objects.create(owner=self.u, name=n, rarity="epic", element="fire", level=1,
                                    base_hp=p, base_atk=p, base_def=p, base_spd=p)
            for n, p in (("الف", 300), ("ب", 200), ("پ", 100), ("تازه", 250))]

    def fill(self, defenders=()):
        Team.objects.create(owner=self.u, slot1=self.a, slot2=self.b, slot3=self.c)
        d = list(defenders) + [None, None]
        DefenseTeam.objects.create(owner=self.u, slot1=d[0], slot2=d[1])

    def test_room_means_no_question(self):
        Team.objects.create(owner=self.u, slot1=self.a)
        note, offer = team_place.after_select(self.u, self.new)
        self.assertEqual((note, offer), (None, None))
        self.assertIn(self.new.id, attack_team.member_ids(self.u))

    def test_full_team_asks_and_changes_nothing_by_itself(self):
        self.fill([self.a])
        note, offer = team_place.after_select(self.u, self.new)
        self.assertIsNone(note)
        self.assertEqual([c.id for c, _ in offer["attack"]], [self.a.id, self.b.id, self.c.id])
        self.assertEqual(([c.id for c, _ in offer["defense"]], offer["defense_free"]), ([self.a.id], 1))
        self.assertEqual(attack_team.member_ids(self.u), [self.a.id, self.b.id, self.c.id])

    def test_already_defending_is_not_offered_defense(self):
        self.fill([self.new])
        offer = team_place.after_select(self.u, self.new)[1]
        self.assertEqual((offer["defense"], offer["defense_free"]), (None, 0))

    def test_put_keeps_the_seat_and_the_arena_really_uses_it(self):
        self.fill()
        set_active_creature(self.u, self.new.id)
        note = team_place.put(self.u, self.new.id, "a", self.c.id)
        self.assertIn("جای «پ»", note)
        self.assertNotIn("آرنا", note)
        self.assertEqual(attack_team.member_ids(self.u), [self.a.id, self.b.id, self.new.id])
        self.assertEqual(defense.ensure_attack_fighter(self.u).id, self.new.id)
        # a second tap (or another button of the old message) takes nobody else out
        team_place.put(self.u, self.new.id, "a", self.a.id)
        self.assertEqual(attack_team.member_ids(self.u), [self.a.id, self.b.id, self.new.id])

    def test_third_strongest_is_told_about_the_arena(self):
        Creature.objects.filter(id=self.new.id).update(base_hp=10, base_atk=10, base_def=10, base_spd=10)
        self.fill()
        self.assertIn("آرنا", team_place.put(self.u, self.new.id, "a", self.a.id))

    def test_defense(self):
        self.fill([self.a])
        team_place.put(self.u, self.new.id, "d", 0)
        self.assertEqual(defense.member_ids(self.u), [self.a.id, self.new.id])
        team_place.put(self.u, self.b.id, "d", self.a.id)
        self.assertEqual(defense.member_ids(self.u), [self.b.id, self.new.id])
        self.assertEqual(attack_team.member_ids(self.u), [self.a.id, self.b.id, self.c.id])

    def test_refusals_change_nothing(self):
        self.fill([self.a, self.b])
        stranger = Creature.objects.create(owner=User.objects.create(id=932), name="ی", rarity="epic", element="fire")
        for args in ((self.new.id, "a", 0), (self.new.id, "d", 0), (self.new.id, "a", self.new.id),
                     (self.new.id, "x", self.a.id), (stranger.id, "a", self.a.id), (self.new.id, "a", stranger.id)):
            with self.subTest(args=args), self.assertRaises(GameError):
                team_place.put(self.u, *args)
        self.assertEqual(attack_team.member_ids(self.u), [self.a.id, self.b.id, self.c.id])
        self.assertEqual(defense.member_ids(self.u), [self.a.id, self.b.id])

    def test_mini_app_answers(self):
        from telgame_site.mini.api import creature as api

        def call(view, data):
            while hasattr(view, "__wrapped__"):
                view = view.__wrapped__
            return view(SimpleNamespace(), self.u, data)
        self.fill([self.a])
        out = call(api.activate, {"id": self.new.id})
        json.dumps(out["offer"])
        self.assertEqual([c["id"] for c in out["offer"]["attack"]], [self.a.id, self.b.id, self.c.id])
        self.assertIn("پ", call(api.team_put, {"id": self.new.id, "kind": "a", "out": self.c.id})["note"])
        self.assertIsNone(call(api.activate, {"id": self.new.id})["offer"])

    def test_weakest_only_when_one_is(self):
        self.assertEqual(team_place.weakest_id([(self.a, 5), (self.b, 3)]), self.b.id)
        self.assertIsNone(team_place.weakest_id([(self.a, 5), (self.b, 5)]))
        self.assertIsNone(team_place.weakest_id([(self.a, 5)]))

    def test_bot_buttons(self):
        from bot.handlers.team_place import offer_keyboard, offer_text

        self.fill([self.a])
        offer = team_place.after_select(self.u, self.new)[1]
        data = [b.callback_data for row in offer_keyboard(offer, "u").inline_keyboard for b in row]
        self.assertEqual(data, [f"tm_put:a:{c.id}:{self.new.id}:u" for c in (self.a, self.b, self.c)]
                         + [f"tm_put:d:{self.a.id}:{self.new.id}:u", f"tm_put:d:0:{self.new.id}:u", f"upg_pick:{self.new.id}"])
        self.assertLess(len(offer_text(offer)), 1024)   # it is a photo caption

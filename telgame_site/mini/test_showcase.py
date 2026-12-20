from django.test import TestCase
from bio_lab.models import AttackLog, Creature, User
from .showcase import evolution, history_art, star_evolution


class ShowcaseTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=908)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", level=101,
                                         rarity="mythic", element="fire", is_active=True)

    def test_boundaries(self):
        for i in range(1, 6):
            level = 20 * i
            self.assertIsNone(evolution(self.c, level-1, level))
            x = evolution(self.c, level, level+1)
            self.assertEqual((x["start"], x["end"]), (i, i+1))
            self.assertNotEqual(x["old"], x["new"])
        self.assertIsNone(evolution(self.c, 101, 140))
        self.assertEqual(evolution(self.c, 1, 101)["end"], 6)

    def test_star(self):
        self.c.name = "آذرخش‌تن"
        self.c.star_level = 5
        e = star_evolution(self.c, 4)
        self.assertTrue(e["star"])
        self.assertNotEqual(e["old"], e["new"])

    def test_history(self):
        self.c.skin_key = "simurgh_exclusive"
        self.c.skin_owner_id = self.u.id
        self.c.save()
        logs = [AttackLog(attacker=self.u, from_group=g, attacker_won=w)
                for g in (True, False) for w in (True, False)]
        with self.assertNumQueries(1):
            own, attackers = history_art(logs, None)
        self.assertIsNone(own)
        self.assertIn("simurgh_exclusive", attackers[self.u.pk]["art"])

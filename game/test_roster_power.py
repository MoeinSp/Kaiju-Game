"""The roster scan must match creature_power, kaiju by kaiju, including gear and research."""
from django.test import TestCase

from bio_lab.models import Creature, DefenseTeam, Equipment, Research, User
from game.creature import creature_power
from game.defense import group_fight_defender
from game.equipment import get_equipped_items
from game.fairplay import strongest
from game.research import attach_research
from game.roster_power import best_power, roster_powers, strongest_id
from game.serums import brew_cost, power_basis, state


class RosterPowerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(id=88001, coins=0, dna_fragments=0)
        self.weak = Creature.objects.create(
            owner=self.user, name="گرگ", element="earth", rarity="common", is_active=True,
            base_hp=80, base_atk=20, base_def=20, base_spd=20,
        )
        self.strong = Creature.objects.create(
            owner=self.user, name="سیمرغ", element="fire", rarity="mythic", is_active=False,
            star_level=3, level=40, shadow_level=2,
            base_hp=900, base_atk=220, base_def=180, base_spd=160,
            wings_lvl=4, armor_lvl=3, fangs_lvl=5, poison_lvl=2,
        )
        Equipment.objects.create(
            owner=self.user, slot="weapon", template_key="x", name="x", rarity="legendary",
            level=8, equipped_on=self.strong, perks=[{"key": "crit", "lvl": 2}],
        )
        Research.objects.create(owner=self.user, key="elem_fire", level=3)
        Research.objects.create(owner=self.user, key="might", level=2)

    def _live(self, creature):
        attach_research(self.user, creature)
        return creature_power(creature, get_equipped_items(creature))

    def test_scan_matches_each_card(self):
        powers = roster_powers(self.user)
        self.assertEqual(powers[self.weak.id], self._live(self.weak))
        self.assertEqual(powers[self.strong.id], self._live(self.strong))
        self.assertGreater(powers[self.strong.id], powers[self.weak.id])

    def test_strongest_and_prices_use_the_same_number(self):
        found = strongest(self.user)
        self.assertEqual(found[0].id, self.strong.id)
        self.assertEqual(found[1], self._live(self.strong))
        self.assertEqual(strongest_id(self.user), (self.strong.id, found[1]))
        self.assertEqual(best_power(self.user), found[1])
        self.assertEqual(power_basis(self.user), found[1])
        self.assertEqual(brew_cost(self.user, serum_level=1, basis=found[1]), brew_cost(self.user, serum_level=1))

    def test_tie_keeps_the_lower_id(self):
        twin = Creature.objects.create(
            owner=self.user, name="سیمرغ", element="fire", rarity="mythic", is_active=False,
            star_level=3, level=40, shadow_level=2,
            base_hp=900, base_atk=220, base_def=180, base_spd=160,
            wings_lvl=4, armor_lvl=3, fangs_lvl=5, poison_lvl=2,
        )
        # same naked stats, but the geared kaiju stays ahead; strip the gear so they tie
        Equipment.objects.filter(owner=self.user).delete()
        Research.objects.filter(owner=self.user).delete()
        self.strong.refresh_from_db()
        self.assertEqual(self._live(self.strong), self._live(twin))
        self.assertEqual(strongest(self.user)[0].id, min(self.strong.id, twin.id))

    def test_lab_screen_prices_every_serum_from_one_basis(self):
        from bio_lab.models import Building

        Building.objects.create(owner=self.user, building_type="serum_lab", level=1)
        shown = state(self.user)
        basis = power_basis(self.user)
        self.assertEqual(shown["brew_cost"], brew_cost(self.user, serum_level=1, basis=basis))
        for kind in shown["kinds"]:
            self.assertEqual(kind["brew_cost"], brew_cost(self.user, serum_level=kind["level"], basis=basis))

    def test_sandbagged_defense_still_sends_the_strong_kaiju(self):
        DefenseTeam.objects.create(owner=self.user, slot1=self.weak)
        attacker = Creature.objects.create(
            owner=self.user, name="مهاجم", element="earth", rarity="common", is_active=False,
            base_atk=20, base_hp=50,
        )
        chosen = group_fight_defender(self.user, attacker, 20)
        self.assertEqual(chosen.id, self.strong.id)

from unittest.mock import patch

from django.test import SimpleTestCase

from game import constants


class GroupAttackCapTests(SimpleTestCase):
    def test_gold_cap_is_fifty_thousand_per_main_hall_and_dna_keeps_the_ratio(self):
        self.assertEqual(constants.group_attack_loot_caps(1), (50_000, 2_500))
        self.assertEqual(constants.group_attack_loot_caps(2), (100_000, 5_000))
        self.assertEqual(constants.group_attack_loot_caps(6), (300_000, 15_000))
        self.assertEqual(constants.group_attack_loot_caps(0), (50_000, 2_500))
        self.assertEqual(constants.group_attack_loot_caps(9), (300_000, 15_000))


class ArenaLootCupCutTests(SimpleTestCase):
    def test_cup_cut_is_almost_zero_for_new_players_and_ten_percent_at_the_ref(self):
        self.assertEqual(constants.arena_cup_loot_mult(0), 1.0)
        self.assertAlmostEqual(constants.arena_cup_loot_mult(2000), 0.95)
        self.assertAlmostEqual(constants.arena_cup_loot_mult(4000), 0.90)
        self.assertAlmostEqual(constants.arena_cup_loot_mult(9000), 0.90)

    def test_real_wallet_loot_follows_the_same_cup_curve(self):
        self.assertEqual(constants.arena_real_loot(0, 10_000, 2_000), (1_000, 200))
        self.assertEqual(constants.arena_real_loot(2000, 10_000, 2_000), (950, 190))
        self.assertEqual(constants.arena_real_loot(4000, 10_000, 2_000), (900, 180))

    def test_bot_roll_at_max_cup_is_about_ten_percent_below_the_old_band(self):
        with patch("game.constants.random.randint", side_effect=lambda lo, hi: hi), \
             patch("game.constants.random.uniform", return_value=1.0):
            gold, dna = constants.arena_loot_roll(4000)
        old_hi = round(
            constants.ARENA_LOOT_GOLD_AT_REF[1]
            * constants.ARENA_LOOT_BONUS
            * constants.arena_bot_loot_mult(4000)
        )
        self.assertEqual(gold, round(old_hi * 0.90))
        self.assertEqual(dna, max(1, round(gold / 20)))

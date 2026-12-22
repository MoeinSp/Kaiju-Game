from django.test import SimpleTestCase

from telgame_site.mini.api.profile import merge_coach


class MergeCoachTests(SimpleTestCase):
    def test_lessons_are_added_once_and_kept(self):
        self.assertEqual(merge_coach(["a"], ["a", "b", "b"], 100), ["a", "b"])
        full = [f"k{i}" for i in range(100)]
        self.assertEqual(merge_coach(full, ["late"], 100), full)

    def test_a_put_off_window_keeps_its_newest_day_only(self):
        self.assertEqual(merge_coach(["a", "p_quality__103"], ["p_quality__90100"], 100), ["a", "p_quality__90100"])
        self.assertEqual(merge_coach(["a", "p_quality__90100"], ["p_quality__0"], 100), ["a"])

    def test_passed_days_are_dropped_and_do_not_fill_the_list(self):
        seen = ["a", "p_offer1__99", "p_offer2__150", "p_need_energy__90100"]
        self.assertEqual(merge_coach(seen, ["b"], 100), ["a", "b", "p_offer2__150", "p_need_energy__90100"])
        many = [f"p_offer{i}__200" for i in range(40)]
        self.assertEqual(len(merge_coach([], many, 100)), 30)
        full = [f"k{i}" for i in range(100)]
        self.assertIn("p_quality__103", merge_coach(full, ["p_quality__103"], 100))

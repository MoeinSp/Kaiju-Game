"""The limit of the engraved powers (40%, owner 2026-12-30) and the warnings around it."""

import asyncio
from unittest.mock import AsyncMock, patch

from django.test import TransactionTestCase

from bio_lab.models import Creature, Equipment, User
from game import constants, gear_note, perks
from game.creature import creature_power

SLOTS = ("weapon", "armor", "rune")


class PerkLimitTests(TransactionTestCase):
    def setUp(self):
        self.u = User.objects.create(id=9_300_000_401, first_name="t", onboarding_completed=True)
        self.c = Creature.objects.create(owner=self.u, name="k", element="crystal", rarity="mythic", level=100,
                                         base_hp=20_000, base_atk=5_000, base_def=5_000, base_spd=2_000)

    def wear(self, *sets):
        out = []
        for slot, keys in zip(SLOTS, sets):
            row = [{"key": k, "lvl": 3} if isinstance(k, str) else k for k in keys]
            out.append(Equipment.objects.create(owner=self.u, slot=slot, template_key="t", name=slot, rarity="cosmic", level=1,
                                                perks=row + [None] * (3 - len(row)), equipped_on=self.c))
        return out

    def test_forty_percent_counts_and_no_more(self):
        full = self.wear(("berserk_exec", "undying", "thorn_venom"), ("berserk_exec", "phoenix"))   # 26 + 15 = 41%
        self.assertEqual(perks.perk_power_pct(full), 0.40)
        bare = constants.power_cap(self.c, full)
        self.assertEqual(creature_power(self.c, full), round(bare * 1.4))

    def test_the_wheel_measure_did_not_move(self):
        self.assertEqual(constants.real_kaiju_power_cap(), 18_720)

    def test_full_starts_at_the_limit_itself(self):
        a, b = self.wear(("berserk_exec", "berserk_exec"), ("berserk_exec", "berserk_exec"))
        self.assertTrue(gear_note.perk_screen(self.u, a)["full"])
        Equipment.objects.filter(pk=b.pk).update(perks=[{"key": "berserk_exec", "lvl": 3}, {"key": "undying", "lvl": 3}, None])
        a.refresh_from_db()
        self.assertFalse(gear_note.perk_screen(self.u, a)["full"])   # 39%

    def test_the_part_that_counts_is_told(self):
        a, _b = self.wear(("berserk_exec", "undying", "stun"), ("berserk_exec", "berserk_exec"))   # 42.5%, 39% before «stun»
        note = gear_note.gain_note(gear_note.perk_screen(self.u, a), "stun", 3)
        self.assertIn("از 3.5٪ فقط 1٪", note)
        a.perks = [{"key": "stun", "lvl": 1}, None, None]
        a.save()
        self.assertEqual(gear_note.gain_note(gear_note.perk_screen(self.u, a), "stun", 1), "")
        self.assertEqual(gear_note.gain_note({}, "stun", 1), "")

    def test_the_guides_say_forty(self):
        from game import guide

        self.assertIn("+40٪", perks.guide_text())
        self.assertIn("+40٪", str(vars(guide)))

    def tap(self, handler, data):
        from bot.handlers import inventory as inv

        q = type("Q", (), {"data": data, "answer": AsyncMock()})()
        tg = type("T", (), {"id": self.u.id, "username": None, "first_name": "t", "last_name": None, "language_code": "fa", "is_bot": False})()
        up = type("U", (), {"callback_query": q, "effective_user": tg})()
        with patch.object(inv, "safe_edit_message_text", new=AsyncMock()) as edit:
            asyncio.run(getattr(inv, handler)(up, None))
        kb = edit.call_args.kwargs["reply_markup"].inline_keyboard
        return edit.call_args.args[1], [b.callback_data for r in kb for b in r]

    def test_the_bot_asks_before_it_spends_for_nothing(self):
        a, b = self.wear(("berserk_exec",) * 3, ("berserk_exec", "berserk_exec"))
        for handler, data, fn in (("perk_eng_callback", f"perk:eng:{a.id}", "engrave"), ("perk_lvl_callback", f"perk:lvl:{a.id}:0", "level_up_perk"),
                                  ("perk_mergedo_callback", f"perk:mergedo:{a.id}:{b.id}:rage", "merge_perk_level")):
            with patch(f"game.perks.{fn}", return_value={"key": "rage", "lvl": 2, "donor_name": "x"}) as spend:
                text, taps = self.tap(handler, data)
                self.assertIn("مواد خرج بشه؟", text)
                self.assertEqual(taps, [data + ":go", f"perk:item:{a.id}"])
                spend.assert_not_called()
                text, _ = self.tap(handler, data + ":go")
                spend.assert_called_once()
                self.assertIn("حساب نمی‌شه", text)
        text, _ = self.tap("perk_refask_callback", f"perk:refask:{a.id}:0")
        self.assertIn("سقف 40٪", text)

    def test_below_the_limit_nothing_is_asked(self):
        a, = self.wear(("rage",))
        with patch("game.perks.engrave", return_value={"key": "rage", "lvl": 1}) as spend:
            text, _ = self.tap("perk_eng_callback", f"perk:eng:{a.id}")
        spend.assert_called_once()
        self.assertNotIn("⚠️", text)

    def test_the_app_gets_the_question_and_the_note(self):
        from telgame_site.mini.api import workshop

        a, _b = self.wear(("berserk_exec",) * 3, ("berserk_exec", "berserk_exec"))
        v = workshop._perk_item_view(self.u, a)
        self.assertEqual((v["cap_pct"], v["worn"]["full"]), (40, True))
        self.assertIn("40٪", v["full_ask"])
        self.assertIn("حساب نمی‌شه", workshop._gain_note(self.u, a, "berserk_exec", 3))
        Equipment.objects.filter(pk=a.pk).update(equipped_on=None)
        a.refresh_from_db()
        self.assertEqual(workshop._perk_item_view(self.u, a)["full_ask"], "")

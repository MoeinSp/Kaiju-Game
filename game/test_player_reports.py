"""The five player reports of 2026-12-21: exchange direction, raid prizes, dungeon keys, gear power."""

import datetime

from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import Creature, DungeonProfile, Equipment, User
from game import constants, dungeon, gear_note, perks, raid
from game.creature import creature_power
from game.equipment import equip_item


class Reports(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=801, lab_name="x", coins=0, dna_fragments=100_000, campaign_stage=60)

    def test_exchange_asks_for_what_is_given(self):
        from telgame_site.mini.api import shop

        view = shop.exchange_preview
        while hasattr(view, "__wrapped__"):
            view = view.__wrapped__

        class Req:
            GET = {"direction": "buy_gold", "amount": "60000", "unit": "dna"}
        with patch.object(shop, "hall_gate"):
            out = view(Req, self.u)
        self.assertEqual((out["dna"], out["enough"]), (60_000, True))
        self.assertGreater(out["gold"], 60_000)

    def test_raid_pays_15_without_shrinking_a_share(self):
        self.assertEqual(raid.RAID_WEEKLY_MEMBERS_REWARDED, 15)
        for rank, pot in list(raid.RAID_WEEKLY_REWARD_BY_RANK.items())[:raid.RAID_WEEKLY_TOP_ALLIANCES]:
            for n in (1, 5, 10):
                self.assertEqual(raid.weekly_raid_share(rank, n), {k: v // n for k, v in pot.items()})
            self.assertEqual(raid.weekly_raid_share(rank, 15), raid.weekly_raid_share(rank, 10))

    def test_dungeon_keys_of_missed_days(self):
        dungeon.profile(self.u)
        day = timezone.localdate()
        for ago, had, want in ((1, 1, 3), (2, 0, 4), (9, 0, 4), (1, 4, 4), (3, 7, 7)):
            DungeonProfile.objects.filter(user=self.u).update(keys=had, keys_extra=0, keys_day=(day - datetime.timedelta(days=ago)).isoformat())
            self.assertEqual(dungeon.profile(self.u).keys, want, (ago, had))
            self.assertEqual(dungeon.profile(self.u).keys, want)   # once a day
        self.assertEqual(dungeon.key_cap(2), 8)

    # ── gear ──
    def gear(self, slot, rarity, level=0, perks=()):
        return Equipment.objects.create(owner=self.u, slot=slot, rarity=rarity, level=level, name=f"{slot}-{rarity}",
                                        perks=[{"key": k, "lvl": 1} for k in perks])

    def kaiju(self, **kw):
        return Creature.objects.create(owner=self.u, name="k", element="fire", rarity="mythic", star_level=5, **{
            "level": 100, **kw})

    def test_ceiling_is_explained(self):
        c = self.kaiju(base_hp=20_000, base_atk=5_000, base_def=5_000, base_spd=2_000)
        first, second = self.gear("weapon", "epic"), self.gear("weapon", "mythic", 10)
        equip_item(self.u, c, first.id)
        _item, note = gear_note.swap(self.u, c, lambda: equip_item(self.u, c, second.id))
        self.assertEqual(note["before"], note["after"])
        self.assertIn("سقف", note["notes"][0])
        self.assertIn("قدرت عوض نشد", gear_note.lines(note))

    def test_losing_a_titan_lowers_the_ceiling(self):
        c = self.kaiju(base_hp=20_000, base_atk=5_000, base_def=5_000, base_spd=2_000)
        equip_item(self.u, c, self.gear("weapon", "titan").id)
        _i, note = gear_note.swap(self.u, c, lambda: equip_item(self.u, c, self.gear("weapon", "mythic", 10).id))
        self.assertLess(note["after"], note["before"])
        self.assertIn("اومد پایین", note["notes"][0])

    def test_normal_gain_has_no_note(self):
        c = self.kaiju(level=5)
        _item, note = gear_note.swap(self.u, c, lambda: equip_item(self.u, c, self.gear("weapon", "epic").id))
        self.assertGreater(note["after"], note["before"])
        self.assertEqual(note["notes"], [])

    def test_lost_and_twin_powers(self):
        c = self.kaiju(level=5)
        a, b = self.gear("weapon", "titan", perks=["rage"]), self.gear("armor", "titan", perks=["rage"])
        equip_item(self.u, c, a.id)
        _i, note = gear_note.swap(self.u, c, lambda: equip_item(self.u, c, b.id))
        self.assertGreater(note["after"], note["before"])   # a second «خشم» counts like the first (owner 2026-12-29)
        a.refresh_from_db()
        one = perks.PERK_POWER_PCT["rage"][0] * 100
        self.assertEqual(gear_note.perk_screen(self.u, a)["pct"], round(2 * one, 1))
        self.assertEqual(perks.format_creature_perk_summary([a, b]), "⚡ خشم I ×2")
        self.assertEqual(perks.aggregate_creature_perks([a, b]), {"rage": 1})   # a fight's effects are not doubled
        from game.equipment import unequip_item
        unequip_item(self.u, b.id)
        _i, note = gear_note.swap(self.u, c, lambda: equip_item(self.u, c, self.gear("weapon", "mythic").id))
        self.assertTrue(any("حکاکی" in n for n in note["notes"]), note)

    def test_app_list_counts_engraved_powers(self):
        from telgame_site.mini.api import creature as api

        c = self.kaiju(level=5)
        plain, engraved = self.gear("weapon", "titan"), self.gear("weapon", "titan", perks=["rage"])
        rows, total = api._slot_page(c, [], "weapon", "", 0)
        shown = {piece.id: power for power, piece in rows}
        self.assertEqual((total, rows[0][1].id), (2, engraved.id))
        for it in (plain, engraved):
            equip_item(self.u, c, it.id)
            it.refresh_from_db()
            c2 = Creature.objects.get(pk=c.pk)
            self.assertEqual(creature_power(c2, [it]), shown[it.id])
            Equipment.objects.filter(pk=it.id).update(equipped_on=None)
        self.assertIn("titan", constants.EQUIP_PERK_SLOTS)

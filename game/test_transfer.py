from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from bio_lab.models import AttackLog, Building, Creature, Equipment, User
from game import constants
from game.buildings import get_or_create_buildings
from game.creature import GameError
from game.transfer import preview_creature_transfer, transfer_creature, transfer_equipment


class TransferRulesTests(TestCase):
    def test_mythic_kaiju_fee_is_fifty_percent_higher(self):
        self.assertEqual(
            [constants.creature_transfer_cost(star, "mythic") for star in (1, 2, 3)],
            [150, 300, 600],
        )
        self.assertEqual(constants.creature_transfer_cost(1, "legendary"), 70)
        self.assertEqual(constants.creature_transfer_cost(1, "common"), 12)

    def test_kaiju_receiver_waits_one_day_per_star_and_sender_never_waits(self):
        self.assertEqual(
            [constants.transfer_receiver_cooldown_hours("mythic", star) for star in (1, 2, 3, 5)],
            [24, 48, 72, 120],
        )
        self.assertEqual(constants.transfer_sender_cooldown_hours("mythic"), 0)
        self.assertEqual(constants.transfer_sender_cooldown_hours("common"), 0)
        self.assertEqual(constants.transfer_receiver_cooldown_hours("mythic"), 12)


class TransferFlowTests(TestCase):
    def setUp(self):
        aged = timezone.now() - timedelta(days=10)
        self.sender = User.objects.create(id=801, diamonds=0, coins=0, lab_name="فرستنده")
        self.receiver = User.objects.create(id=802, diamonds=10_000, coins=5_000_000, lab_name="گیرنده")
        User.objects.filter(id__in=[801, 802]).update(created_at=aged)
        self.sender.refresh_from_db()
        self.receiver.refresh_from_db()
        for user, hall in ((self.sender, 3), (self.receiver, 3)):
            get_or_create_buildings(user)
            Building.objects.filter(owner=user, building_type="main_hall").update(level=hall)
            Building.objects.filter(owner=user, building_type="trade_hall").update(level=3)
            Building.objects.filter(owner=user, building_type="fusion_lab").update(level=1)
            Building.objects.filter(owner=user, building_type="blacksmith").update(level=1)
        AttackLog.objects.bulk_create([
            AttackLog(attacker=self.sender, defender=None, defender_label="ربات", attacker_won=True)
            for _ in range(100)
        ])

    def kaiju(self, star=1, rarity="mythic"):
        return Creature.objects.create(
            owner=self.sender, name="سیمرغ", element="fire", rarity=rarity, star_level=star,
            base_hp=80, base_atk=20, base_def=16, base_spd=14, is_active=False,
        )

    def test_sender_can_give_again_at_once_but_receiver_waits_by_star(self):
        first, second = self.kaiju(star=2), self.kaiju(star=1)
        price = constants.creature_transfer_price_bounds("mythic", 2)[0]
        preview = preview_creature_transfer(self.sender, self.receiver, first.id)
        self.assertEqual((preview["cost"], preview["sender_cd"], preview["receiver_cd"]), (300, 0, 48))

        out = transfer_creature(self.sender, self.receiver, first.id, price=price)
        self.assertEqual(out["cost"], 300)
        self.sender.refresh_from_db()
        self.receiver.refresh_from_db()
        self.assertIsNone(self.sender.kaiju_transfer_ready_at)
        wait = self.receiver.kaiju_transfer_ready_at - timezone.now()
        self.assertGreater(wait, timedelta(hours=47))
        self.assertLess(wait, timedelta(hours=49))

        with self.assertRaises(GameError):
            preview_creature_transfer(self.sender, self.receiver, second.id)

        leftover = timezone.now() + timedelta(hours=10)
        User.objects.filter(pk=self.sender.pk).update(kaiju_transfer_ready_at=leftover, equip_transfer_ready_at=leftover)
        self.sender.refresh_from_db()
        other = User.objects.create(id=803, diamonds=10_000, coins=5_000_000, lab_name="سوم")
        User.objects.filter(pk=803).update(created_at=timezone.now() - timedelta(days=10))
        get_or_create_buildings(other)
        Building.objects.filter(owner=other, building_type="main_hall").update(level=3)
        Building.objects.filter(owner=other, building_type="trade_hall").update(level=3)
        Building.objects.filter(owner=other, building_type="fusion_lab").update(level=1)
        Building.objects.filter(owner=other, building_type="blacksmith").update(level=1)
        transfer_creature(self.sender, other, second.id, price=constants.creature_transfer_price_bounds("mythic", 1)[0])

        gear = Equipment.objects.create(owner=self.sender, slot="weapon", template_key="t", name="تیغ", rarity="rare", level=1)
        transfer_equipment(self.sender, other, gear.id, price=0)
        self.sender.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(self.sender.kaiju_transfer_ready_at, leftover)
        self.assertEqual(self.sender.equip_transfer_ready_at, leftover)
        self.assertIsNotNone(other.kaiju_transfer_ready_at)
        self.assertIsNotNone(other.equip_transfer_ready_at)

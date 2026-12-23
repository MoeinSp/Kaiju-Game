"""Group skin words (bot/handlers/skins_group.py)."""
from django.test import SimpleTestCase, TestCase

from bio_lab.models import Creature, SkinUnlock, User
from bot.handlers import skins_group
from game import keywords, skins
from game.creature import GameError


class SkinWordTests(SimpleTestCase):
    def test_words(self):
        self.assertEqual(skins_group.parse(keywords.normalize("اسکین")), "show")
        self.assertEqual(skins_group.parse(keywords.normalize("اسکین‌ها")), "show")
        self.assertEqual(skins_group.parse(keywords.normalize("اسکین هام")), "show")
        self.assertEqual(skins_group.parse(keywords.normalize("اسکین بردار")), "off")
        self.assertIsNone(skins_group.parse(keywords.normalize("اسکین سیمرغ")))
        self.assertEqual(keywords.match("اسکین"), "skins")
        self.assertEqual(keywords.SECTION_OF["skins"], "grow")


class SkinCardTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=501, lab_name="اسکینی")
        self.c = Creature.objects.create(
            owner=self.u, name="الماس‌گون", element="crystal", rarity="mythic",
            level=40, star_level=5, is_active=True,
        )
        SkinUnlock.objects.create(user=self.u, buyer_id=self.u.pk, key="almasgoon_exclusive", paid=0, serial=1)

    def test_card_offers_the_owned_exclusive_and_wearing_sticks(self):
        text, keyboard, _photo = skins_group._card(self.u, self.c)
        self.assertIn("سلطانِ سکوت", text)
        data = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        wear = f"grps:w:{self.u.id}:{self.c.id}:almasgoon_exclusive"
        self.assertIn(wear, data)
        self.assertTrue(all(len(item.encode()) <= 64 for item in data))
        skins.change(self.u, self.c.id, {"action": "equip", "key": "almasgoon_exclusive"})
        self.c.refresh_from_db()
        self.assertEqual(skins.active(self.c), "almasgoon_exclusive")
        text, keyboard, _photo = skins_group._card(self.u, self.c)
        self.assertIn("الان: <b>سلطانِ سکوت</b>", text)
        self.assertIn(f"grps:x:{self.u.id}:{self.c.id}", [b.callback_data for row in keyboard.inline_keyboard for b in row])

    def test_cannot_wear_a_skin_you_do_not_own(self):
        with self.assertRaises(GameError):
            skins.change(self.u, self.c.id, {"action": "equip", "key": "almasgoon_royal"})

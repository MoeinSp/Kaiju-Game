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
        self.assertEqual(skins_group.parse(keywords.normalize("اسکین سیمرغ")), "s:simurgh")
        self.assertEqual(skins_group.parse(keywords.normalize("ویترین اسکین")), "shop")
        self.assertIsNone(skins_group.parse(keywords.normalize("اسکین قشنگیه")))   # ordinary talk stays unanswered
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

    def test_an_exclusive_on_the_wheel_can_be_looked_at(self):
        from game import skin_sales

        skin_sales.set_open(True)
        homa = Creature.objects.create(owner=self.u, name="هما", element="electric", rarity="common", level=3)
        text = skins_group._card(self.u, homa, "homa_exclusive")[0]
        self.assertIn("<code>50</code> الماس", text)
        self.assertNotIn("تومان", text)

    def test_card_offers_the_owned_exclusive_and_wearing_sticks(self):
        text, keyboard, _photo = skins_group._card(self.u, self.c)
        self.assertIn("سلطانِ سکوت", text)
        data = [b.callback_data for row in keyboard.inline_keyboard for b in row if b.callback_data]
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

    def test_the_light_table_is_the_same_in_the_bot_and_the_app(self):
        import re
        from pathlib import Path

        from django.conf import settings
        from game.skin_card import GLOW

        js = (Path(settings.BASE_DIR) / "telgame_site/mini/static/screens/06_skinfx.js").read_text(encoding="utf-8")
        table = js[js.index("var GLOW = {"):]
        self.assertEqual(dict(re.findall(r'(\w+): "(#[0-9a-f]{6})"', table[:table.index("};")])), GLOW)


class SkinSecretTests(TestCase):
    """An exclusive that has not had its week yet is a surprise: no name, no key, nowhere."""

    def setUp(self):
        from types import SimpleNamespace

        from game import skin_sales
        from telgame_site.mini.api import skins as api

        self.api, self.sales = api, skin_sales
        skin_sales.set_open(True)
        self.user = User.objects.create(id=502, lab_name="کنجکاو")
        self.tg = SimpleNamespace(id=502, username=None, first_name="k", last_name=None, language_code="fa", is_bot=False)
        self.secret = skin_sales.coming()
        self.slug = skins.slug_of(self.secret[0])
        self.c = Creature.objects.create(owner=self.user, name=skins.NAMES[self.slug], element="fire", rarity="mythic", level=10, is_active=True)

    def _clean(self, payload):
        import json

        text = json.dumps(payload, ensure_ascii=False)
        for key in self.secret:
            self.assertNotIn(key, text)
            self.assertNotIn(skins.EXCLUSIVES[skins.slug_of(key)], text)

    def test_gallery_and_fitting_room_do_not_leak(self):
        state = self.api._state(self.user)
        self.assertEqual(len(state["soon"]), self.sales.PER_WEEK)
        self._clean(state)
        self._clean(skins.wardrobe(self.user, self.c))
        self._clean(skins.wardrobe(self.user, None, self.slug))

    def test_the_group_does_not_answer_its_name(self):
        self.assertIsNone(skins_group._named_sync(self.tg, "x:" + self.secret[0]))


class SkinShareTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=503, lab_name="نمایشی")
        self.c = Creature.objects.create(owner=self.u, name="الماس‌گون", element="crystal", rarity="mythic", level=40, star_level=5, is_active=True)
        SkinUnlock.objects.create(user=self.u, buyer_id=self.u.pk, key="almasgoon_exclusive", paid=0, serial=7)

    def test_picture_needs_a_signature_and_an_owned_skin(self):
        from telgame_site.mini.core import skin_share_img

        good = skin_share_img(self.u, self.c, "almasgoon_exclusive")
        answer = self.client.get(good)
        self.assertEqual((answer.status_code, answer["Content-Type"]), (200, "image/jpeg"))
        answer.close()
        self.assertEqual(self.client.get(good.replace("k=", "k=0")).status_code, 404)
        self.assertEqual(self.client.get(skin_share_img(self.u, self.c, "almasgoon_royal")).status_code, 404)

    def test_the_player_picks_from_their_own_skins(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        tg = SimpleNamespace(id=503, username=None, first_name="p", last_name=None, language_code="fa", is_bot=False)
        with patch("bot.handlers.miniapp.base_url", return_value="https://example.test"):
            found = skins_group._inline_sync(tg, "اسکین", False)
            self.assertEqual([r.id for r in found], [f"skin:{self.c.id}:almasgoon_exclusive"])
            self.assertIn("<code>7</code>", found[0].caption)
            self.assertEqual(skins_group._inline_sync(tg, "اسکین سیمرغ", False), [])


class BarePictureTests(SimpleTestCase):
    def test_the_bare_picture_is_another_file(self):
        from types import SimpleNamespace

        from game.media import get_creature_image_path

        c = SimpleNamespace(name="الماس‌گون", species="الماس‌گون", element="crystal", rarity="mythic", star_level=1, level=1)
        self.assertNotEqual(str(get_creature_image_path(c)), str(get_creature_image_path(c, bare=True)))

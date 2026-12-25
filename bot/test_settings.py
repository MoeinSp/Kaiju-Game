"""«تنظیمات»: a switch for every animation, in the bot, in groups and in the Mini App (owner 2026-12-25)."""
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync, sync_to_async
from django.test import TestCase

from bio_lab.models import User
from bot import gates, live
from bot.handlers import group_words, private, settings
from game import fx
from game.creature import GameError
from telgame_site.mini.api import profile, social

ROOT = Path(fx.__file__).parent.parent


def source(folder: str, pattern: str) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / folder).glob(pattern) if not p.name.startswith("test_"))


class SwitchTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=7, first_name="x")
        self.tg = SimpleNamespace(id=7, username=None, first_name="x", last_name=None, language_code="fa", is_bot=False)

    def test_everything_is_on_until_the_player_says_so(self):
        self.assertEqual([(p["on"], p["of"]) for p in fx.view(self.u)], [(11, 11), (10, 10)])
        fx.change(self.u, "hunt")
        self.assertTrue(fx.is_off(7, "hunt"))
        self.assertFalse(fx.is_off(7, "a_hunt"))     # the app has its own switch
        fx.change(self.u, "hunt")
        self.assertFalse(fx.is_off(7, "hunt"))

    def test_all_at_once_leaves_the_other_place_alone(self):
        fx.change(self.u, "a_box", False)
        fx.change(self.u, "bot", False)
        self.assertEqual(fx.off_set(self.u), {"a_box", *fx.keys("bot")})
        fx.change(self.u, "bot")
        self.assertEqual(fx.off_set(self.u), {"a_box"})
        with self.assertRaises(GameError):
            fx.change(self.u, "nope")

    def test_every_switch_is_wired(self):
        bot, app = source("bot", "**/*.py"), source("telgame_site/mini/static/screens", "*.js")
        for key in fx.keys("bot"):
            old = {v: k for k, v in live._FX.items()}.get(key, key)
            self.assertRegex(bot, rf'(?:key|fx)="(?:{key}|{old})"|(?:off|_off_for)\([^)]*"{key}"\)', key)
        for key in fx.keys("app"):
            self.assertRegex(app, rf'fxOff\("{key}"\)|fx: [^,]*"{key}"', key)

    def test_the_panel_and_its_buttons(self):
        pattern = re.compile(r"^fx:(?:h|p:(?:bot|app)|t:[a-z_]{3,12})$")
        for args in (("h",), ("p", "bot"), ("p", "app"), ("t", "a_ability"), ("t", "app")):
            text, keyboard = settings._screen_sync(self.tg, False, *args)
            self.assertLess(len(text), 3500)
            for button in (b for row in keyboard.inline_keyboard for b in row):
                self.assertRegex(button.callback_data, pattern)
        self.assertIn("notif:menu", [b.callback_data for r in settings._screen_sync(self.tg, True)[1].inline_keyboard for b in r])
        self.assertTrue(gates.is_personal_callback("fx:t:hunt"))   # locked to its owner in a group

    def test_the_app_changes_the_same_list(self):
        from telgame_site.mini.api.social import _settings_dict

        fx.change(self.u, "a_wheel", False)
        self.assertEqual(_settings_dict(self.u)["fx_off"], ["a_wheel"])
        self.assertIn("settings/fx/", [r[0] for r in social.routes])
        self.assertIn('"fx_off"', Path(profile.__file__).read_text(encoding="utf-8"))

    def test_a_show_that_is_off_is_not_played(self):
        message = SimpleNamespace(chat=SimpleNamespace(type="private"), chat_id=7, message_id=1, photo=(), edit_text=AsyncMock())
        update = SimpleNamespace(callback_query=SimpleNamespace(message=message), effective_user=self.tg)
        context = SimpleNamespace(user_data={})

        async def play(key):
            message.edit_text.reset_mock()
            with (patch("bot.live.asyncio.sleep", AsyncMock()), patch("bot.live.ENABLED", True),
                  patch("bot.utils.run_db", lambda f, *a: sync_to_async(f)(*a))):   # the test's own database thread
                await live.play(update, context, ["a", "b"], key=key)
            return message.edit_text.await_count

        live._sent.clear()
        self.assertEqual(async_to_sync(play)("mugen"), 2)
        fx.change(self.u, "tower", False)
        self.assertEqual(async_to_sync(play)("mugen"), 0)

    def test_the_word_works_in_both_chats(self):
        self.assertIn("تنظیمات", settings.WORDS)
        for module in (private, group_words):
            self.assertIn("settings.WORDS", Path(module.__file__).read_text(encoding="utf-8"))

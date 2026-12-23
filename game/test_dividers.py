"""The «6-2» divider must reach the player as itself on every road a message can take."""
import re
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from bio_lab.models import ButtonEmojiOverride, EmojiOverride
from bot import group_card
from game import dividers, emoji, ui

WRONG = "4956337889593000947"   # «بدون مزیت عنصری», what the line's pieces turned into


def outgoing(text: str) -> str:
    """What bot/main.py's send hook does to every message."""
    return ui.polish(dividers.emojify(emoji.premiumize_html(text)))


class DividerTests(TestCase):
    def setUp(self):
        emoji.set_emoji("no_advantage", WRONG, "➖")
        emoji.set_glyph("➖", WRONG)
        emoji.set_glyph("⚔️", "111")
        self.addCleanup(emoji.refresh_cache)

    def lines(self, text):
        return outgoing(text).count(dividers.LINE)

    def test_a_line_that_lost_its_tags_is_drawn_again(self):
        bare = re.sub("<[^>]+>", "", dividers.line())
        for rule in (dividers.line(), bare, bare.strip(dividers.RLM), "━" * 20, "➖\ufe0f" * 11, "➖" * 6):
            out = outgoing(f"⚔️ بالا\n{rule}\nپایین")
            self.assertEqual(out.count(dividers.LINE), 1, rule)
            self.assertNotIn(WRONG, out)

    def test_a_single_minus_keeps_its_own_emoji(self):
        self.assertIn(WRONG, outgoing("➖ بدون مزیت عنصری"))

    def test_the_group_report_keeps_its_look_and_its_lines(self):
        div = dividers.line()
        report = "\n".join(["⚔️ <b>خلاصه نبرد</b>", "👤 حریف: <b>سایه</b>", div, "❤️ <code>12/40</code>" * 6, div, "💰 طلا: <code>+1,000</code>"])
        self.assertEqual(group_card.pages(report), [report])   # short for Telegram, however long its tags are
        self.assertEqual(self.lines(report), 2)
        long = "\n".join([f"<b>ضربه‌ی {i}</b> خیلی محکم بود" for i in range(40)] + [div] + [f"<b>ضربه‌ی {i}</b>" for i in range(40)])
        parts = group_card.pages(long)
        self.assertGreater(len(parts), 1)
        self.assertEqual(sum(self.lines(p) for p in parts), 1)
        for part in parts:
            self.assertLessEqual(ui.visible_len(outgoing(part)), 1024)
            self.assertNotIn(WRONG, outgoing(part))

    def test_both_battle_texts_through_the_group_card(self):
        from bio_lab.models import Creature, User
        from game.combat import resolve_battle

        a, b = (Creature.objects.create(owner=User.objects.create(id=i), name="هما", element="fire", rarity="mythic", level=60)
                for i in (81, 82))
        got = resolve_battle(a, b, seed=3)
        texts = [v for v in got.values() if isinstance(v, str) and dividers.LINE in v]
        self.assertTrue(texts)
        for text in texts:
            for part in group_card.pages(text):
                self.assertNotIn(WRONG, outgoing(part))

    def test_nobody_writes_the_line_by_hand(self):
        root = Path(__file__).resolve().parent.parent
        for folder in ("bot", "game"):
            for path in (root / folder).rglob("*.py"):
                if path.name not in ("dividers.py", "test_dividers.py"):
                    self.assertNotIn("➖➖", path.read_text(encoding="utf-8"), path)


class CommandTests(TestCase):
    def test_running_it_again_changes_no_emoji_the_players_know(self):
        ButtonEmojiOverride.objects.create(key="btn_attack", custom_emoji_id="1", placeholder="🗡")
        emoji.set_glyph("🐍", "500")
        self.addCleanup(emoji.refresh_cache)

        def api(_self, method, payload):
            if method == "getCustomEmojiStickers":
                return {"ok": True, "result": [{"set_name": "s"}]}
            return {"ok": True, "result": {"stickers": [{"emoji": "🐍", "custom_emoji_id": "999"}, {"emoji": "🦑", "custom_emoji_id": "777"}]}}

        run = "bio_lab.management.commands.assign_premium_button_emojis.Command._api"
        with patch(run, api):
            call_command("assign_premium_button_emojis", verbosity=0)
            get = lambda g: EmojiOverride.objects.get(key="g:" + g).custom_emoji_id   # noqa: E731
            self.assertEqual((get("🐍"), get("🦑")), ("500", "777"))
            call_command("assign_premium_button_emojis", force=True, verbosity=0)
            self.assertEqual(get("🐍"), "999")

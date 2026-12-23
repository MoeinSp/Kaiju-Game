from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.test import SimpleTestCase
from bot.group_card import navigate, pages, publish


class GroupCardTests(SimpleTestCase):
    def test_result_art_preserves_sides_and_highlights_winner(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory
        from pathlib import Path

        from PIL import Image
        from bot.group_card import render

        with TemporaryDirectory() as folder, patch("game.media.KAIJU_DIR", Path(folder)):
            for name, color in (("left", "blue"), ("right", "red")):
                Image.new("RGB", (640, 480), color).save(Path(folder) / (name + ".jpg"))
            for won in (True, False):
                with Image.open(BytesIO(render(("left", "right"), won))) as card:
                    self.assertEqual(card.size, (1200, 480))
                    self.assertGreater(card.getpixel((310, 240))[2], 220)
                    self.assertGreater(card.getpixel((890, 240))[0], 220)
                    # The gold crown must follow the winning side.
                    winner, loser = (910, 290) if won else (290, 910)
                    self.assertGreater(card.getpixel((winner, 388))[1], 160)
                    self.assertLess(card.getpixel((loser, 388))[1], 50)

    def test_group_report_uses_actual_transfer_and_power(self):
        from PIL import ImageDraw
        from bot.group_card import render

        report = {"players": (("مدافع", None, 1234567), ("مهاجم", "اتحاد", 54000)),
                  "gold": 48000, "dna": 625}
        with patch.object(ImageDraw.ImageDraw, "text", autospec=True) as text:
            render(("yashmtan_star5", "zebarjad_star5"), True, report)
            values = {call.args[2]: call.args[1][0] for call in text.call_args_list}
            for value in ("−48,000", "−625", "1,234,567"):
                self.assertLess(values[value], 600)
            for value in ("+48,000", "+625", "54,000"):
                self.assertGreater(values[value], 600)
            text.reset_mock()
            render(("yashmtan_star5", "zebarjad_star5"), False, dict(report, gold=0, dna=0))
            self.assertEqual(sum(call.args[2] == "0" for call in text.call_args_list), 4)

    def test_kept_layers_do_not_leak_between_cards(self):
        """Portraits and glows are reused, so a card must look the same however many came before it."""
        from bot.group_card import render

        keys = ("yashmtan_star5", "zebarjad_star5")
        report = {"players": (("مدافع", None, 1000), ("مهاجم", "اتحاد", 2000)), "gold": 10, "dna": 5}
        first = {won: render(keys, won, report) for won in (True, False)}
        render(keys[::-1], True, dict(report, gold=999_999))
        render(keys, False)
        for won in (True, False):
            self.assertEqual(render(keys, won, report), first[won])
        self.assertNotEqual(first[True], first[False])

    def test_a_replaced_picture_is_picked_up(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from PIL import Image
        from bot.group_card import _portrait

        with TemporaryDirectory() as folder, patch("game.media.KAIJU_DIR", Path(folder)):
            path = Path(folder) / "one.jpg"
            Image.new("RGB", (640, 480), "blue").save(path)
            self.assertGreater(_portrait("one", False).getpixel((300, 200))[2], 200)
            Image.new("RGB", (640, 480), "red").save(path)
            os.utime(path, ns=(1, 1))
            self.assertGreater(_portrait("one", False).getpixel((300, 200))[0], 200)

    def test_warm_up_never_raises(self):
        from bot import group_card

        group_card.warm(None, object())
        group_card._warm(("no_such_picture", None))

    async def test_buttons_keep_original_photo_and_report(self):
        ctx = SimpleNamespace(user_data={})
        q = SimpleNamespace(message=SimpleNamespace(chat_id=-5, message_id=1),
                            edit_message_media=AsyncMock(), edit_message_caption=AsyncMock(),
                            answer=AsyncMock())
        user = SimpleNamespace(id=7)
        update = SimpleNamespace(callback_query=q, effective_user=user)
        with patch("bot.group_card.render", return_value=b"photo"):
            for i in [1, 2]:
                q.message.message_id = i
                self.assertTrue(await publish(q, ctx, 7, str(i), str(i)*1300, ("a", "b", i==1)))
        q.message.message_id = 1
        q.data = "gatk_detail:7:1"
        await navigate(update, ctx)
        self.assertEqual(q.edit_message_caption.await_args.kwargs["caption"], "1"*450)
        q.data = "gatk_sum:7:0"
        await navigate(update, ctx)
        self.assertEqual(q.edit_message_caption.await_args.kwargs["caption"], "1")
        user.id = 8
        await navigate(update, ctx)
        self.assertEqual(q.edit_message_caption.await_count, 2)
        self.assertEqual(q.edit_message_media.await_count, 2)
        self.assertFalse(await publish(q, ctx, 7, "summary", "", (None, "b", False)))

    def test_long_caption(self):
        parts = pages("<b>" + "🐉"*1300 + "</b>")
        self.assertEqual("".join(parts), "🐉"*1300)
        self.assertTrue(all(len(p.encode("utf-16-le")) <= 2048 for p in parts))


class RichNoteTests(SimpleTestCase):
    def test_a_note_can_be_put_before_a_rich_card(self):
        from bot.utils import RichHtml

        card = "🧩 <b>بال‌ها</b>\n\n" + RichHtml("<p>کارت</p>")
        self.assertIsInstance(card, RichHtml)
        self.assertEqual(card.html, "<p>🧩 <b>بال‌ها</b></p>\n<p>کارت</p>")

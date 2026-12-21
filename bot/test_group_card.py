from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.test import SimpleTestCase
from bot.group_card import navigate, pages, publish


class GroupCardTests(SimpleTestCase):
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

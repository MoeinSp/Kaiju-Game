"""The group's «پایگاه» card: one message, one picture, its own keyboard and lock (owner 2026-12-30)."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync
from django.test import SimpleTestCase, TestCase
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, RetryAfter

from bio_lab.models import User
from bot import gates, utils
from bot.handlers import group_hub
from bot.utils import RichHtml, safe_edit_message_text, send_screen

GROUP = -100777


def keyboard(*data):
    return InlineKeyboardMarkup([[InlineKeyboardButton("x", callback_data=d)] for d in data])


def tapped(markup=None, message_id=5, photo=True, chat="supergroup"):
    chat = SimpleNamespace(id=GROUP, type=chat, send_photo=AsyncMock(), send_message=AsyncMock())
    message = SimpleNamespace(message_id=message_id, chat=chat, chat_id=GROUP, photo=["p"] if photo else None,
                              reply_markup=markup, delete=AsyncMock(), text=None if photo else "x")
    user = SimpleNamespace(id=7)
    return SimpleNamespace(message=message, from_user=user, data="menu:x", answer=AsyncMock(), edit_message_caption=AsyncMock(),
                           edit_message_text=AsyncMock(), edit_message_media=AsyncMock(), edit_message_reply_markup=AsyncMock())


class OneMessageTests(SimpleTestCase):
    def setUp(self):
        gates._HUBS.clear()
        self.q = tapped(keyboard("ghub:creature:7"))
        self.update = SimpleNamespace(callback_query=self.q, effective_chat=self.q.message.chat, effective_user=self.q.from_user, effective_message=self.q.message)

    def nothing_new(self):
        for call in (self.q.message.chat.send_photo, self.q.message.chat.send_message, self.q.message.delete,
                     self.q.edit_message_media, self.q.edit_message_text):
            call.assert_not_called()

    def test_another_picture_changes_only_the_words(self):
        async_to_sync(send_screen)(self.update, "<b>شکار</b>", photo="C:/hunt.jpg", reply_markup=keyboard("grpa:hunt:7"))
        self.nothing_new()
        kw = self.q.edit_message_caption.await_args.kwargs
        self.assertIn("شکار", kw["caption"])
        self.assertEqual([r[0].callback_data for r in kw["reply_markup"].inline_keyboard], ["grpa:hunt:7", "ghub:home:7"])

    def test_a_table_becomes_lines(self):
        table = RichHtml("<h3>جدول</h3><table><tr><th>رتبه</th><th>اسم</th></tr><tr><td>1</td><td>علی</td></tr><tr><td>2</td><td>رضا</td></tr></table>")
        async_to_sync(safe_edit_message_text)(self.q, table, reply_markup=None)
        self.nothing_new()
        self.assertEqual(self.q.edit_message_caption.await_args.kwargs["caption"].splitlines(), ["جدول", "1 · علی", "2 · رضا"])

    def test_a_long_text_still_fits_and_a_refused_one_goes_plain(self):
        self.q.edit_message_caption.side_effect = [BadRequest("can't parse"), BadRequest("can't parse"), True]
        async_to_sync(safe_edit_message_text)(self.q, "<b>" + "ا" * 3000 + "</b>")
        self.nothing_new()
        last = self.q.edit_message_caption.await_args.kwargs
        self.assertIsNone(last["parse_mode"])
        self.assertLessEqual(len(last["caption"]), 1024)

    def test_flood_never_becomes_a_new_message(self):
        self.q.edit_message_caption.side_effect = RetryAfter(40)
        with self.assertRaises(RetryAfter):
            async_to_sync(send_screen)(self.update, "x", photo="C:/hunt.jpg")
        self.nothing_new()

    def test_flood_on_an_ordinary_card_never_becomes_a_new_message(self):
        q = tapped(keyboard("grpa:x:7"), message_id=6)
        update = SimpleNamespace(callback_query=q, effective_chat=q.message.chat, effective_user=q.from_user, effective_message=q.message)
        q.edit_message_media.side_effect = q.edit_message_caption.side_effect = q.edit_message_text.side_effect = RetryAfter(40)
        with patch.object(utils, "get_cached_file_id", return_value="cached", create=True), self.assertRaises(RetryAfter):
            async_to_sync(send_screen)(update, "x", photo=__file__)
        q.message.chat.send_photo.assert_not_called()
        q.message.chat.send_message.assert_not_called()
        q.message.delete.assert_not_called()


class PatienceTests(SimpleTestCase):
    def run_it(self, results, patient=True, newer=False):
        calls = []

        async def edit():
            calls.append(1)
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        async def nap(_seconds):
            if newer:
                utils._edits["k"] += 1

        async def go():
            token = utils.PATIENT.set(patient)
            try:
                return await utils.patiently(edit, "k")
            finally:
                utils.PATIENT.reset(token)

        utils._edits.clear()
        with patch.object(utils.asyncio, "sleep", nap):
            return async_to_sync(go)(), len(calls)

    def test_waits_once(self):
        self.assertEqual(self.run_it([RetryAfter(3), "ok"]), ("ok", 2))
        self.assertEqual(utils._edits, {})

    def test_a_newer_edit_wins(self):
        with self.assertRaisesRegex(BadRequest, "not modified"):
            self.run_it([RetryAfter(3), "ok"], newer=True)

    def test_a_long_ban_or_a_background_edit_is_not_waited_for(self):
        for kw, wait in (({}, 90), ({"patient": False}, 3)):
            with self.assertRaises(RetryAfter):
                self.run_it([RetryAfter(wait), "ok"], **kw)


class CardTests(TestCase):
    def setUp(self):
        gates._HUBS.clear()

    def test_ten_buttons_in_even_colours(self):
        rows = [[group_hub.BUTTONS[k][2] for k in list(group_hub.BUTTONS)[i:i + 2]] for i in range(0, 10, 2)]
        self.assertEqual(len(group_hub.BUTTONS), 10)
        self.assertTrue(all(a == b for a, b in rows), rows)
        self.assertEqual([r[0] for r in rows], [group_hub.NAV, group_hub.BATTLE, group_hub.BUILD, group_hub.SHOP, group_hub.NAV])

    def test_the_card_knows_its_owner_after_a_restart(self):
        self.assertEqual(gates.hub_owner(tapped(keyboard("grpa:x:7", "ghub:home:7")).message), 7)
        self.assertIsNone(gates.hub_owner(tapped(keyboard("grpa:x:7")).message))
        self.assertIsNone(gates.hub_owner(tapped(None).message))

    def test_only_the_owner_opens_it(self):
        for uid in (7, 8):
            User.objects.create(id=uid, first_name="x")
        stranger = tapped(keyboard("ghub:hunt:7"))
        stranger.from_user = SimpleNamespace(id=8, username=None, first_name="y", last_name=None, language_code="fa", is_bot=False)
        for key in ("home", *group_hub.BUTTONS):
            stranger.data = f"ghub:{key}:7"
            update = SimpleNamespace(callback_query=stranger, effective_chat=stranger.message.chat, effective_user=stranger.from_user, effective_message=stranger.message)
            async_to_sync(group_hub.callback)(update, SimpleNamespace(user_data={}, bot=None))
            self.assertTrue(stranger.answer.await_args.kwargs.get("show_alert"), key)
        stranger.edit_message_caption.assert_not_called()


class LabelTests(SimpleTestCase):
    def test_short_numbers_never_promise_more(self):
        from game import ui

        for n, want in ((0, "0"), (22_500, "22,500"), (99_999, "99,999"), (100_000, "100K"), (799_999, "799K"), (800_000, "800K"),
                        (4_500_000, "4.5M"), (9_000_000, "9M"), (11_347_840, "11.3M"), (250_999_999, "250M")):
            self.assertEqual(ui.tiny(n), want)
        self.assertEqual([ui.box_name(x) for x in ("👑 باکس ژنتیکی افسانه‌ای", "🟣 باکس حماسی", "جعبه‌ی امگا", "جعبه طلایی")],
                         ["👑 افسانه‌ای", "🟣 حماسی", "امگا", "طلایی"])

    def test_an_empty_tab_is_never_pointed_at(self):
        from bot.focus import _NEVER

        self.assertTrue(_NEVER.search("نایاب 0") and _NEVER.search("نایاب (0)"))
        self.assertFalse(_NEVER.search("نایاب 10"))

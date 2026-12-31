from unittest.mock import AsyncMock, Mock, patch

import httpx
from asgiref.sync import async_to_sync
from django.test import SimpleTestCase
from telegram.error import BadRequest, NetworkError, RetryAfter, TimedOut
from telegram.request import HTTPXRequest

from bot import net, utils


class ConnectRetryTests(SimpleTestCase):
    def run_it(self, *results):
        calls = Mock(side_effect=results)

        async def original(self_, *a, **k):
            return calls()

        with patch.object(HTTPXRequest, "do_request", original), patch.object(net.asyncio, "sleep", AsyncMock()):
            net.install_connect_retry()
            try:
                return async_to_sync(HTTPXRequest.do_request)(None), calls.call_count
            except NetworkError as exc:
                return exc, calls.call_count

    def lost(self, cause):
        exc = NetworkError("x")
        exc.__cause__ = cause
        return exc

    def test_only_a_failed_connection_is_tried_again(self):
        gone = self.lost(httpx.ConnectError(""))
        self.assertEqual(self.run_it(gone, gone, (200, b"")), ((200, b""), 3))
        self.assertEqual(self.run_it(*[gone]*9)[1], 4)
        for other in (self.lost(httpx.ReadError("")), TimedOut()):
            self.assertEqual(self.run_it(other, (200, b"")), (other, 1))


class ScreenTests(SimpleTestCase):
    def test_a_table_is_not_sent_again_when_nothing_changed_or_telegram_is_busy(self):
        message = Mock(chat_id=1, message_id=2)
        for error, sends in ((BadRequest("Message is not modified"), 0), (RetryAfter(99), 0), (BadRequest("no"), 1)):
            with patch.object(utils, "bot_edit_rich", AsyncMock(side_effect=error)), \
                    patch.object(utils, "bot_send_rich", AsyncMock(return_value="new")) as send:
                try:
                    async_to_sync(utils._rich_over)(None, message, utils.RichHtml("x"), None)
                except RetryAfter:
                    pass
                self.assertEqual(send.await_count, sends)

    def test_list_opened_from_a_video_is_a_new_message(self):
        q = Mock()
        q.message.photo = None
        q.edit_message_text = AsyncMock(side_effect=BadRequest("There is no text in the message to edit"))
        q.message.chat.send_message = AsyncMock(return_value="new")
        self.assertEqual(async_to_sync(utils._safe_edit_message_text_impl)(q, "x"), "new")

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.test import SimpleTestCase
from telegram.ext import ApplicationHandlerStop

from bot import middleware
from bot.handlers import private


class FirstHatchTests(SimpleTestCase):
    async def test_no_webapp_has_one_working_button(self):
        with patch("bot.handlers.tour.app_button", return_value=None), patch.object(
            private, "send_screen", new_callable=AsyncMock
        ) as send:
            await private.first_hatch_card(None)
        card = send.await_args.kwargs
        self.assertTrue(Path(card["photo"]).is_file())
        keyboard = card["reply_markup"].inline_keyboard
        self.assertEqual(len(keyboard), 1)
        self.assertEqual(keyboard[0][0].callback_data, "onboarding:egg:1")

    async def test_recheck_resumes_banner_once_and_keeps_special_invites(self):
        channel = SimpleNamespace(id=5, chat_id=-5, kind="channel")
        for pending in (None, "pending_duel", "pending_spit", "pending_axfer"):
            ctx = SimpleNamespace(user_data={}, bot=SimpleNamespace(get_chat_member=AsyncMock()))
            msg = SimpleNamespace(text="/start bn_72219bac", reply_text=AsyncMock())
            update = SimpleNamespace(effective_user=SimpleNamespace(id=12345678),
                                     effective_message=msg, effective_chat=SimpleNamespace(type="private"),
                                     callback_query=None)
            async def db(fn, *args):
                if fn is middleware._cached_active_channels:
                    return [channel]
                if fn is middleware.get_or_create_user:
                    return object(), False
                return fn is private.prepare_first_hatch

            with patch.object(middleware, "_ACTIVE_CHANNELS_CACHE", ([], 0)), patch.object(
                middleware, "run_db", side_effect=db
            ), patch.object(middleware, "_join_gate_text", return_value="join"), patch.object(
                middleware, "_join_gate_keyboard", return_value=None
            ), patch.object(middleware, "safe_edit_message_text", new_callable=AsyncMock), patch.object(
                private, "first_hatch_card", new_callable=AsyncMock
            ) as card:
                ctx.bot.get_chat_member.return_value = SimpleNamespace(status="left")
                with self.assertRaises(ApplicationHandlerStop):
                    await middleware.enforce_force_join(update, ctx)
                self.assertTrue(ctx.user_data["resume_hatch"])
                if pending:
                    ctx.user_data[pending] = "code"
                ctx.bot.get_chat_member.return_value = SimpleNamespace(status="member")
                update.callback_query = SimpleNamespace(data=middleware.FORCE_JOIN_CHECK_CALLBACK, answer=AsyncMock())
                for _ in range(2):
                    with self.assertRaises(ApplicationHandlerStop):
                        await middleware.enforce_force_join(update, ctx)
                self.assertEqual(card.await_count, 0 if pending else 1)
                if pending:
                    self.assertEqual(ctx.user_data[pending], "code")
                else:
                    self.assertNotIn("/start", card.await_args.args[1])

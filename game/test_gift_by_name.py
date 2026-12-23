"""«هدیه برای کی؟» → a lab found by its name, whole or in part, however the player types it."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync
from django.test import TestCase

from bio_lab.models import User
from bio_lab.repository import find_by_lab_name
from bot.handlers import purchase
from bot.handlers.private import AWAITING_PLAYER_KEY
from game.creature import GameError


class GiftByNameTests(TestCase):
    def setUp(self):
        for uid, name in ((1, "خریدار شب"), (2, "شب"), (3, "شب\u200cنشین"), (4, "نیمه شب"), (5, "كيان"), (6, "Dark Lab"), (7, None)):
            User.objects.create(id=uid, first_name="x", lab_name=name)
        User.objects.create(id=8, first_name="x", lab_name="شب سیاه", is_banned=True)
        self.tg = NS(id=1, username=None, first_name="x", last_name=None, full_name="x", is_bot=False, language_code="fa")

    def ids(self, q):
        return [u.id for u in find_by_lab_name(q, exclude_user_id=1)[0]]

    def test_exact_then_start_then_the_rest(self):
        self.assertEqual(self.ids("شب"), [2])
        self.assertEqual(self.ids("شبن"), [3])        # typed without the half-space
        self.assertEqual(self.ids("ش"), [2, 3, 4])    # never the buyer, never a banned player
        self.assertEqual(self.ids("کیان"), [5])       # Arabic letters in the stored name
        self.assertEqual(self.ids("dark"), [6])
        self.assertEqual(self.ids("  "), [])
        self.assertEqual(find_by_lab_name("ش", limit=2, exclude_user_id=1)[1], 3)

    def test_too_short_unknown_and_own_name(self):
        for text in ("ش", "", "ناشناس", "خریدار شب"):
            with self.assertRaises(GameError):
                purchase._gift_name_sync(self.tg, text)

    def send(self, text, context):
        msg = NS(text=text, reply_text=AsyncMock())
        update = NS(effective_message=msg, effective_user=self.tg)

        async def here(func, *args, **kw):
            from asgiref.sync import sync_to_async
            return await sync_to_async(func)(*args, **kw)

        with patch.object(purchase, "run_db", here):
            async_to_sync(purchase.handle_purchase_gift_text)(update, context, {"action": "purchase_gift_lookup", "mode": "name"})
        kw = msg.reply_text.await_args
        return kw.args[0], [b.callback_data for row in kw.kwargs["reply_markup"].inline_keyboard for b in row]

    def test_the_chat_flow(self):
        context = NS(user_data={purchase.GIFT_PENDING_KEY: {"kind": "sub", "tier": "silver", "label": "اشتراک نقره‌ای", "price": 1000}})
        text, buttons = self.send("dark lab", context)
        self.assertIn("تأیید هدیه", text)
        self.assertIn("gift_ok:6", buttons)
        self.assertNotIn(AWAITING_PLAYER_KEY, context.user_data)
        User.objects.create(id=9, first_name="x", lab_name="<b>Dark")
        text, buttons = self.send("dar", context)
        self.assertEqual({"gift_ally:6", "gift_ally:9", "gift_other"}, set(buttons))
        self.assertIn(AWAITING_PLAYER_KEY, context.user_data)   # a longer piece of the name can follow
        text, buttons = self.send("هیچکس", context)
        self.assertIn("پیدا نشد", text)
        self.assertIn(AWAITING_PLAYER_KEY, context.user_data)

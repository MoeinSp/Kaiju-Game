"""«پیام به خریدارها»: who gets it, what the text may hold, and that nobody gets it twice (owner, 2027-01-01)."""
import asyncio
import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.contrib.auth.models import User as AuthUser
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from telegram.error import Forbidden

from bio_lab.models import Mailing, PurchasePack, PurchaseRequest, ShopItem, User
from game import mailing, paid_offers
from game.creature import GameError


def people():
    """1 paid today, 2 paid 40 days ago (and twice), 3 only has an open order, 4 got something free, 5 paid and is banned, 6 nothing."""
    for uid in range(1, 7):
        User.objects.create(id=uid, is_banned=uid == 5)
    for uid, status, price, ago in ((1, "approved", 5, 0), (2, "approved", 5, 40), (2, "approved", 5, 50), (3, "pending", 5, 0), (4, "approved", 0, 0), (5, "approved", 5, 0)):
        req = PurchaseRequest.objects.create(user_id=uid, status=status, price_toman=price)
        PurchaseRequest.objects.filter(pk=req.pk).update(created_at=timezone.now() - datetime.timedelta(days=ago))


class Panel(TestCase):
    def setUp(self):
        people()
        self.pack = paid_offers.ensure_core_weekly_offer()
        self.deal = f"deal:{self.pack.pk}"
        self.client.force_login(AuthUser.objects.create_user("boss", password="x", is_staff=True))
        self.url = reverse("panel:mailing")

    def post(self, action, **data):
        return self.client.post(self.url, {"action": action, **data}, follow=True)

    def write(self, **over):
        return self.post("save", **{"id": 0, "text": "سلام <b>خریدار</b>", "who": "0", "button": self.deal, "label": "", **over})

    def test_strangers_are_sent_to_login(self):
        self.client.logout()
        self.assertIn("login", self.client.get(self.url).url)

    def test_who_gets_it(self):
        self.assertEqual(set(mailing.buyers().values_list("id", flat=True)), {1, 2})
        self.assertEqual(set(mailing.buyers(30).values_list("id", flat=True)), {1})
        self.assertEqual(mailing.buyers(45).count(), 2)

    def test_preview_first_then_one_press_sends(self):
        r = self.write()
        mail = Mailing.objects.get()
        self.assertEqual((mail.status, mail.label, mail.days), ("draft", "خرید پک هفتگی هسته", 0))
        self.assertContains(r, "سلام <b>خریدار</b>", html=False)
        self.assertContains(r, "ارسال به 2 نفر")
        self.assertIsNone(mailing.current())
        self.write(id=mail.pk, who="custom", days="۳۰", label="بخر")
        mail.refresh_from_db()
        self.assertEqual((Mailing.objects.count(), mail.days, mail.label), (1, 30, "بخر"))
        self.assertContains(self.post("start", id=mail.pk), "ارسال به 1 نفر شروع شد")
        self.assertContains(self.post("start", id=mail.pk), "قبلاً فرستاده شده")
        self.assertContains(self.write(id=mail.pk), "دیگه پیش‌نویس نیست")
        self.post("delete", id=mail.pk)
        self.assertEqual(Mailing.objects.get().status, "sending")
        self.assertContains(self.post("stop", id=mail.pk), "متوقف شد")
        self.assertIsNone(mailing.take_next(mail.pk))

    def test_what_was_typed_stays_after_a_mistake(self):
        for over, says in (({"text": " "}, "خالیه"), ({"text": "<b>نیمه"}, "بسته نشده"), ({"text": "<b>الف<i>ب</b></i>"}, "درست بسته نشده"),
                           ({"button": "deal:999"}, "دیگه توی فروش نیست"), ({"who": "custom", "days": "0"}, "تعداد روز")):
            self.assertContains(self.write(**{"label": "نوشته‌ی من", **over}), says)
        self.assertContains(self.write(label="نوشته‌ی من", button="x"), "نوشته‌ی من")
        self.assertFalse(Mailing.objects.exists())

    def test_text_is_safe_for_telegram(self):
        self.assertEqual(mailing.clean_text("5 < 6 & <a href='x'>y</a> <b>z</b>"), "5 &lt; 6 &amp; &lt;a href='x'&gt;y&lt;/a&gt; <b>z</b>")
        again = mailing.clean_text("a & b < c")
        self.assertEqual(mailing.clean_text(again), again)   # an edited draft comes back already escaped

    def test_an_offer_that_was_switched_off_is_not_sent(self):
        self.write()
        ShopItem.objects.update(is_active=False)
        mail = Mailing.objects.get()
        self.assertContains(self.client.get(f"{self.url}?draft={mail.pk}"), "دیگه توی فروش نیست")
        with self.assertRaises(GameError):
            mailing.start(mail.pk)

    def test_odd_addresses(self):
        for q in ("abc", "99", "9" * 30, "²"):
            self.assertEqual(self.client.get(f"{self.url}?draft={q}").status_code, 200)


class Sending(TransactionTestCase):
    def setUp(self):
        people()
        self.bot = SimpleNamespace(send_message=AsyncMock())
        for target in ("bot.handlers.mailing.PAUSE",):
            self.enterContext(patch(target, 0))
        self.ops = self.enterContext(patch("bot.handlers.owner._broadcast_report_to_ops", AsyncMock()))

    def run_job(self):
        from bot.handlers.mailing import mailing_job

        asyncio.run(mailing_job(SimpleNamespace(bot=self.bot)))

    def to(self):
        return [c.kwargs["chat_id"] for c in self.bot.send_message.await_args_list]

    def draft(self, button="store"):
        return mailing.save(0, text="سلام", days=0, button=button, label="")

    def test_every_buyer_gets_it_once(self):
        mail = self.draft()
        self.run_job()
        self.assertEqual(self.to(), [])   # a draft never goes out by itself
        mailing.start(mail.pk)
        self.run_job()
        self.run_job()
        mail.refresh_from_db()
        self.assertEqual(self.to(), [1, 2])
        self.assertEqual((mail.status, mail.total, mail.sent, mail.failed), ("done", 2, 2, 0))
        self.ops.assert_awaited_once()

    def test_goes_on_after_a_restart(self):
        mail = self.draft()
        mailing.start(mail.pk)
        self.assertEqual(mailing.take_next(mail.pk), 1)   # …and the process died here
        self.run_job()
        self.assertEqual(self.to(), [2])

    def test_a_slow_run_leaves_the_rest_for_the_next(self):
        mail = self.draft()
        mailing.start(mail.pk)
        with patch("bot.handlers.mailing.BUDGET", 0):
            self.run_job()
        self.assertEqual((self.to(), mailing.current().pk), ([], mail.pk))

    def test_blocked_and_broken(self):
        self.bot.send_message.side_effect = [Forbidden("blocked"), ValueError("x")]
        mail = self.draft()
        mailing.start(mail.pk)
        self.run_job()
        mail.refresh_from_db()
        self.assertEqual((mail.status, mail.sent, mail.blocked, mail.failed), ("done", 0, 1, 1))

    def test_the_test_copy_goes_to_the_owner_alone(self):
        from config import OWNER_TELEGRAM_ID

        mail = self.draft()
        mailing.ask_test(mail.pk)
        self.run_job()
        self.run_job()
        mail.refresh_from_db()
        self.assertEqual((self.to(), mail.status, mail.sent), ([OWNER_TELEGRAM_ID], "draft", 0))

    def test_every_button_opens_something_the_bot_answers(self):
        from bot.handlers.mailing import keyboard
        from telegram.ext import Application

        from bot.handlers import purchase as purchase_handlers, shop as shop_handlers, subscription

        paid_offers.ensure_core_weekly_offer()
        ShopItem.objects.create(title="بسته", price_toman=5000, contents_json='[{"type": "coins", "amount": 1}]')
        PurchasePack.objects.create(title="پک", coins=1, price_toman=5000)
        app = Application.builder().token("1:x").job_queue(None).build()
        for mod in (purchase_handlers, shop_handlers, subscription):
            mod.register(app)
        patterns = [h.pattern for hs in app.handlers.values() for h in hs if getattr(h, "pattern", None)]
        seen = set()
        for b in mailing.buttons():
            kb = keyboard(b["key"], b["label"])
            if kb is None:
                continue
            button = kb.inline_keyboard[0][0]
            data = button.callback_data
            seen.add(b["key"].split(":")[0])
            if data and not data.startswith("menu:"):
                self.assertTrue(any(p.match(data) for p in patterns), data)
        self.assertLessEqual({"deal", "item", "pack", "store", "vip"}, seen)

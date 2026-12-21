"""«از کجا اومده» in the owner's purchase reports (game/origin.py)."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync
from django.test import TestCase, TransactionTestCase

from bio_lab.models import AdArrival, AdOpen, Alliance, Group, GroupMembership, PurchaseRequest, User
from bio_lab.repository import get_or_create_user
from game import ads, origin, purchase, referral


def tg(uid, name="n"):
    return NS(id=uid, username=name, first_name=name)


class OriginTests(TestCase):
    def setUp(self):
        origin._NOW.set(None)
        self.boss = User.objects.create(id=1, username="inviter", lab_name="آزمایشگاه")

    def come(self, uid, text="/start", chat=("private", None, None)):
        origin.note_update(uid, *chat, text)
        return get_or_create_user(tg(uid, f"u{uid}"))[0]

    def told(self, user):
        return "\n".join(origin.describe(User.objects.get(pk=user.pk)))

    def test_referral(self):
        u = self.come(10, "/start ref_1")
        referral.register_referral(u, True, 1)
        self.assertEqual(self.told(u), "رفرال @inviter (<code>1</code>)")

    def test_ad_link_and_note(self):
        c = ads.create_campaign("banner", "کانال <الف>", note="از رضا خریدم")
        payload = ads.start_link(c).split("start=")[-1] or f"bn_{c.code}"
        u = self.come(11, f"/start {payload}")
        ads.bind_link(u, True, f"bn_{c.code}")
        text = self.told(u)
        for part in ("لینک بنر", "کانال &lt;الف&gt;", "از رضا خریدم"):
            self.assertIn(part, text)
        self.assertEqual(text.count("\n"), 0)

    def test_api(self):
        c = ads.create_campaign("api_personal", "ربات فلانی")
        u = self.come(12)
        AdArrival.objects.create(campaign=c, user=u, via="api")
        self.assertIn("API شخصی «<b>ربات فلانی</b>»", self.told(u))

    def test_group_then_invite(self):
        u = self.come(13, "شکار", ("supergroup", -5, "گروه ما"))
        self.assertIn("گروه «گروه ما»", self.told(u))
        referral.register_referral(u, False, 1)
        text = self.told(u)
        self.assertTrue(text.startswith("رفرال"))
        self.assertIn("گروه ما", text)

    def test_other_links(self):
        Alliance.objects.create(name="شیران", leader=self.boss, invite_code="abc12")
        for n, (payload, want) in enumerate((("ally_abc12", "شیران"), ("sub_gold", "اشتراک طلایی"), ("what_is", "what_is"),
                                             ("bn_deadbeef", "پاک شده"), ("spit_m99", "تف‌بازی"), ("duel_zzzz", "دوئل"))):
            self.assertIn(want, self.told(self.come(20 + n, f"/start {payload}")), payload)
        self.assertIn("مستقیم", self.told(self.come(40)))

    def test_someone_elses_link_is_not_theirs(self):
        origin.note_update(1, "private", None, None, "/start sub_gold")
        self.assertEqual(get_or_create_user(tg(50))[0].came_from, "")
        origin.note_update(1, "group", -5, "گ", "هدیه")
        self.assertEqual(get_or_create_user(tg(51))[0].came_from, "group:-5:گ")

    def test_an_old_player_with_hints(self):
        u = User.objects.create(id=60)
        GroupMembership.objects.create(group=Group.objects.create(id=-7, title="گروه تیم"), user=u)
        c = ads.create_campaign("banner", "دیر رسید")
        AdOpen.objects.create(campaign=c, user_id=60)
        text = self.told(u)
        for part in ("نداره", "گروه تیم", "دیر رسید"):
            self.assertIn(part, text)

    def test_purchase_reports(self):
        from bot.handlers.purchase import _review_caption

        u = self.come(70, "/start ref_1")
        referral.register_referral(u, True, 1)
        req = PurchaseRequest.objects.create(user=u, coins=1_000, price_toman=50_000, status="pending", product="custom:coins")
        self.assertIn("رفرال @inviter", _review_caption(u, req, origin.report_html(u.id)))
        self.assertIn("رفرال @inviter", purchase.ops_approved_html(purchase.approve(req.id)))
        with patch("game.origin.describe", side_effect=RuntimeError), self.assertLogs("kaiju.origin"):
            self.assertEqual(origin.report_html(u.id), "")   # a report goes out anyway


class LiveUpdateTests(TransactionTestCase):
    def test_from_the_update_to_the_row(self):
        from bot.middleware import note_origin
        from bot.utils import run_db

        user = tg(80, "zed")
        chat = NS(id=-9, type="supergroup", title="گروه زنده")
        update = NS(effective_user=user, effective_chat=chat, message=NS(text="شکار"))

        # the value has to reach the DB thread of run_db
        async def peek():
            await note_origin(update, AsyncMock())
            return await run_db(origin.first_seen, 80)

        self.assertEqual(async_to_sync(peek)(), "group:-9:گروه زنده")

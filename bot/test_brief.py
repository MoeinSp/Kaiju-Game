"""Short cards in groups (bot/brief.py): the states the player rarely sees, and the private chat stays as it was."""

import datetime
from types import SimpleNamespace

from asgiref.sync import async_to_sync
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from bio_lab.models import Building, BuildingUpgrade, User
from bot import brief, gates
from bot.handlers import (achievements, battlepass, buildings, dispatch, festival, shop, subscription, today,
                          tournament, worldboss)
from bot.utils import run_db
from game import constants


def data(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


class Brief(SimpleTestCase):
    """Every test inside draws a group's card."""

    def setUp(self):
        token = brief._ON.set(True)
        self.addCleanup(brief._ON.reset, token)

    def small(self, text: str, lines: int = 14):
        self.assertNotIn("━━", text)
        self.assertLessEqual(len(text.splitlines()), lines, text)
        self.assertLess(len(text), 1024)   # a photo's caption
        return text


class SwitchTests(SimpleTestCase):
    def test_a_group_is_short_and_a_private_chat_is_not(self):
        async def ask(kind):
            brief.set_for(SimpleNamespace(type=kind) if kind else None)
            return brief.on(), await run_db(brief.on)   # the DB thread sees the same

        for kind, want in (("supergroup", True), ("group", True), ("private", False), (None, False)):
            self.assertEqual(async_to_sync(ask)(kind), (want, want), kind)

    def test_full_is_only_for_its_block(self):
        token = brief._ON.set(True)
        with brief.full():
            self.assertFalse(brief.on())
        self.assertTrue(brief.on())
        brief._ON.reset(token)

    def test_the_answers_fit_an_alert_and_anybody_may_ask(self):
        for key, text in brief.HELP.items():
            self.assertLessEqual(len(text), 200, key)
            self.assertNotIn("<", text)
            self.assertTrue(gates.is_shared_callback(brief.help_button(key).callback_data))
        self.assertTrue(gates.is_shared_callback("raidgo"))

    def test_span(self):
        plain = lambda s, **k: brief.span(s, **k).replace("<code>", "").replace("</code>", "")
        self.assertEqual(plain(5 * 86400), "5 روز")
        self.assertEqual(plain(19 * 3600 + 700), "19 ساعت")
        self.assertEqual(plain(3 * 3600 + 720, exact=True), "3 ساعت و 12 دقیقه")
        self.assertEqual(plain(90, exact=True), "1 دقیقه")
        self.assertEqual(plain(0), "0 ثانیه")


class BuildingTests(TestCase):
    def setUp(self):
        token = brief._ON.set(True)
        self.addCleanup(brief._ON.reset, token)
        self.user = User.objects.create(id=91, first_name="b", coins=10 ** 7)

    def view(self, btype, level, hall=6):
        from game.buildings import get_or_create_buildings

        get_or_create_buildings(self.user)
        Building.objects.filter(owner=self.user, building_type="main_hall").update(level=hall)
        Building.objects.filter(owner=self.user, building_type=btype).update(level=level)
        return buildings._detail_view_by_type(self.user, btype)

    def test_every_building_at_every_level(self):
        for btype in constants.BUILDING_LABELS:
            for level in range(0, constants.building_max_level(btype) + 1):
                view = self.view(btype, level, hall=level if btype == "main_hall" else 6)
                text = buildings._building_detail_text(view)
                self.assertLessEqual(len(text.splitlines()), 10, text)
                self.assertNotIn("━━", text)
                if level == constants.building_max_level(btype):
                    self.assertIn("آخرین سطحه", text)
                buildings.group_building_keyboard(view, self.user.id)

    def test_locked_capped_busy_and_running(self):
        self.assertIn("باز می‌شه", buildings._building_detail_text(self.view("blacksmith", 0, hall=1)))
        self.assertIn("رو ارتقا بده", buildings._building_detail_text(self.view("gold_collector", 2, hall=2)))
        view = self.view("gold_collector", 1, hall=5)
        self.assertIn("سطح <code>2</code>", buildings._building_detail_text(view))
        BuildingUpgrade.objects.create(owner=self.user, building=view["building"], target_level=2,
                                       finishes_at=timezone.now() + datetime.timedelta(hours=3, minutes=12, seconds=30))
        text = buildings._building_detail_text(buildings._detail_view_by_type(self.user, "gold_collector"))
        self.assertIn("⏳ تا سطح <code>2</code>: <code>3</code> ساعت و <code>12</code> دقیقه", text)
        self.assertIn("00:09", buildings._building_detail_text(buildings._detail_view_by_type(self.user, "gold_collector"), "00:09"))
        self.assertIn("مشغولن", buildings._building_detail_text(self.view("dna_lab", 1, hall=5)))

    def test_the_bank_has_its_rules_behind_a_button(self):
        for level in (1, constants.building_max_level("trade_hall")):
            view = self.view("trade_hall", level)
            self.assertIn("ghelp:bank", data(buildings.group_building_keyboard(view, self.user.id)))
            self.assertIn("سود", buildings._building_detail_text(view))
        info = view["bank"]
        self.assertIn("واریز به بانک", buildings._bank_pick_text(info, "in"))
        self.assertIn("بانک طلا", buildings._bank_text(1, info))


class EventTests(Brief):
    def test_world_boss_here_and_away(self):
        boss = SimpleNamespace(name="غولی", element="fire", current_hp=40, max_hp=100)
        base = {"times": "11:00", "energy": 5, "max_energy": 30, "has_creature": True, "unopened": 2}
        text, keyboard = worldboss._render({**base, "boss": boss, "hits_left": 2, "my_damage": 1234, "fighters": 7, "seconds_left": 900,
                                            "advantage": True, "top": [{"rank": 1, "name": "x", "damage": 9}]})
        self.small(text)
        self.assertIn("40٪", text)
        self.assertEqual([d for d in data(keyboard) if d in ("wboss:hit", "wboss:open:all", "ghelp:boss")],
                         ["wboss:hit", "wboss:open:all", "ghelp:boss"])
        text, _ = worldboss._render({**base, "boss": None, "last": None, "next_spawn_at": timezone.now() + datetime.timedelta(hours=2)})
        self.assertIn("غول بعدی", self.small(text))

    def test_cup_states(self):
        me = {"name": "من", "element": "fire", "power": 10}
        base = {"open_for_me": True, "entered": True, "my": me, "draw_in": 5000, "next_reg_in": 9000, "registration_open": False,
                "players": 9, "place": None, "group": 2, "alive": True, "status": None, "unopened": 1}
        states = {
            "running": {"status": "running", "match_round": 1, "round_in": 600, "foe": {"name": "او", "creature": "c", "element": "water", "power": 5}},
            "no foe": {"status": "running", "match_round": 1, "round_in": 600, "foe": None},
            "waiting": {"status": "running"},
            "out": {"status": "running", "alive": False, "place": 5},
            "finished": {"status": "finished", "place": 1, "champion": "من"},
            "registered": {"registration_open": True},
            "open": {"registration_open": True, "entered": False},
            "closed": {"entered": False},
        }
        for name, state in states.items():
            text, keyboard = tournament._render({**base, **state}, note="یادداشت")
            self.assertIn("یادداشت", self.small(text), name)
            self.assertIn("tour:open", data(keyboard), name)
        self.assertIn("tour:join", data(tournament._render({**base, **states["open"]})[1]))

    def test_festival_running(self):
        from game.festival import theme

        st = {"active": True, "theme": theme("2027-01"), "vip": False, "seconds_left": 5000, "seconds_until_next": 0, "coins": 12, "earned": 20,
              "rank": 3, "top": [], "today": {"earned": 4, "left": 60}}
        text, keyboard = festival._home_render(st, "یادداشت")
        self.assertIn("12", self.small(text))
        self.assertIn("یادداشت", text)
        self.assertTrue({"fest:shop", "ghelp:festival", "menu:subscription"} <= set(data(keyboard)))

    def test_dispatch_with_kaijus_out(self):
        offer = {"idx": 0, "emoji": "🌲", "title": "جنگل", "hours": 2, "focus": "gold", "element": "fire", "min_rarity": "epic",
                 "taken": False, "special": True}
        out = {"id": 3, "emoji": "🦴", "title": "فسیل", "creature": "ضحاک", "ready": True, "left": 0, "reward": {}, "hours": 6}
        text, keyboard = dispatch._panel_render({"missions": [out], "offers": [offer], "slots": 1, "hq": 1}, "یادداشت")
        self.small(text)
        for part in ("یادداشت", "ضحاک", "جایزه آماده‌ست", "🟣+", "×2", "پره"):
            self.assertIn(part, text)
        self.assertIn("dsp:collect:3", data(keyboard))
        text, _ = dispatch._panel_render({"missions": [], "offers": [{**offer, "taken": True}], "slots": 1, "hq": 1})
        self.assertIn("فردا", text)

    def test_collect_all_shows_no_second_list(self):
        res = {"totals": {"coins": 100}, "sections": [("ساختمان‌ها", ["معدن"]), ("گردونه", ["🎡 الماس", "   جزئیات", "   🍀 شگفتی"])],
               "missions": [{"label": "x"}]}
        text, _keyboard = today._after_card({"can_dispatch": True}, today._result_note(res))
        self.assertIn("🎡 الماس", self.small(text))
        self.assertIn("🍀", text)
        for gone in ("جزئیات", "معدن", "پاداش امروز"):
            self.assertNotIn(gone, text)


class ShopTests(Brief):
    def test_prices_are_on_the_buttons(self):
        kaiju = {"claimed": False, "maxed": False, "name": "بلورزاد", "rarity": "mythic", "element": "fire", "price": 750}
        pack = SimpleNamespace(id=4, emoji="🎁", title="بسته", price_toman=49000, price_coins=0, price_diamonds=0)
        offers = [{"key": "cap_small", "emoji": "🐭", "title": "موش (غذای هیولا)", "price": 400, "currency": "coins"},
                  {"key": "speedup720", "emoji": "⏱", "title": "کارت سرعت 12 ساعت", "price": 30, "currency": "diamonds"},
                  {"key": "energy", "emoji": "⚡", "title": "شارژ کامل انرژی", "price": 20, "currency": "diamonds"}]
        text, keyboard = shop._render(offers, 5, 6, [pack], kaiju, {**kaiju, "claimed": True}, is_group=True)
        self.assertIn("750", self.small(text))
        self.assertIn("خریدیش", text)
        labels = " | ".join(b.text for row in keyboard.inline_keyboard for b in row)
        for part in ("موش · 400", "49,000 تومان", "12 ساعت · 30 الماس", "20 الماس", "750 الماس"):
            self.assertIn(part, labels)
        self.assertEqual(data(keyboard), ["gemk_buy", "sitem_buy:4", "shop_buy:cap_small", "shop_buy:speedup720", "shop_buy:energy"])
        self.assertIn("نیست", shop._render([], 5, 6)[0])

    def test_subscription_with_a_discount(self):
        info = {"is_active": True, "tier": "gold", "tier_name": "طلایی", "badge": "x", "days_left": 3, "hours_left": 4,
                "prices": {"silver": (100000, 100000, 0, 0), "gold": (250000, 500000, 50, 7300)}}
        text = self.small(subscription._render_subscription_text(info))
        for part in ("3 روز", "50٪", "250,000", "<s>500,000</s>", "2 ساعت"):
            self.assertIn(part, text)
        self.assertIn("sub_all", data(subscription._render_subscription_keyboard(info, is_group=True)))


class ProgressTests(TestCase):
    def test_pass_and_achievements_keep_the_long_view_one_tap_away(self):
        from game import achievements as ach, battlepass as bp

        user = User.objects.create(id=92, first_name="p")
        st, view = bp.status(user), ach.evaluate(user)
        long_pass, long_ach = battlepass._render(user, st)[0], achievements._render(user, view)[0]
        token = brief._ON.set(True)
        try:
            text, keyboard = battlepass._render(user, st, is_group=True)
            self.assertLess(len(text) * 1.5, len(long_pass))
            self.assertIn("pass_more", data(keyboard))
            done = {**st, "tier": st["max_tier"]}
            self.assertIn("آخر پاس", battlepass._render(user, done, is_group=True)[0])
            text, keyboard = achievements._render(user, view, is_group=True)
            self.assertLess(len(text) * 3, len(long_ach))
            self.assertIn("ach_all", data(keyboard))
        finally:
            brief._ON.reset(token)

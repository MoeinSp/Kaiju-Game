from django.test import TestCase
from bio_lab.models import User, Creature, SkinUnlock, SkinAlbum
from game.skins import active, change, species, wardrobe, GameError
from game.media import get_creature_image_path
from telgame_site.mini.core import creature_img


class SkinTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=111, diamonds=1100)
        self.v = User.objects.create(id=222)
        self.c = Creature.objects.create(owner=self.u, name="آذرگشسب", level=81, rarity="mythic", element="fire")

    def do(self, action="buy", **kw):
        if action == "chest":
            self.fight()
        return change(self.u, self.c.pk, dict({"action": action, "key": "az_shadow", "price": 1000}, **kw))

    def fight(self, n=30):
        from bio_lab.models import DailyActionLog
        from game.daily import today_str
        DailyActionLog.objects.update_or_create(user=self.u, action="hunt", day=today_str(), defaults={"count": n})

    def finish(self, **kw):
        """A finished kaiju: 5★, last level, every part at its cap."""
        from game import constants as k
        cap = k.part_upgrade_cap(self.c.rarity, 5, self.c.element)
        fields = dict(star_level=5, level=k.creature_max_level(self.c.rarity, 5), **{f"{p}_lvl": cap for p in k.BODY_PARTS})
        for name, value in {**fields, **kw}.items():
            setattr(self.c, name, value)
        self.c.save()

    def test_prices(self):
        prices = [i["price"] for i in wardrobe(self.u, self.c)["items"] if not i["exclusive"]]
        self.assertEqual(prices, [0, 1000, 1400, 1400, 1900, 2500])

    def test_the_free_skin_is_for_a_finished_kaiju(self):
        self.finish()
        full = {f: getattr(self.c, f) for f in ("level", "star_level", "fangs_lvl", "wings_lvl", "armor_lvl", "poison_lvl")}
        for field, value in full.items():   # one step short anywhere keeps it locked
            self.finish(**{field: value - 1})
            self.assertFalse(wardrobe(self.u, self.c)["free"]["ready"], field)
            with self.assertRaisesMessage(GameError, f"{value - 1} از {value}"):
                self.do(key="az_royal", price=0)
        self.finish()
        self.assertEqual(self.do(key="az_royal", price=0)["current"], "az_royal")
        self.finish(fangs_lvl=1)   # once got, it stays
        self.assertEqual(self.do("equip", key="az_royal")["current"], "az_royal")

    def test_chest_needs_an_active_day(self):
        self.fight(29)
        self.assertEqual((wardrobe(self.u, self.c)["fights"], wardrobe(self.u, self.c)["fights_need"]), (29, 30))
        with self.assertRaises(GameError):
            change(self.u, self.c.pk, {"action": "chest"})
        self.assertEqual(self.do("chest")["shards"], 5)

    def test_tier_prices(self):
        album = SkinAlbum.objects.create(user=self.u, shards=820)
        items = wardrobe(self.u, self.c)["items"]
        self.assertEqual([x["craft"] for x in items[:6]], [0,80,120,120,200,300])
        for item in items[1:6]:
            with self.assertRaises(GameError):
                self.do("craft", key=item["key"], cost=50)
            self.do("craft", key=item["key"], cost=item["craft"])
            row = SkinUnlock.objects.get(user=self.u, key=item["key"])
            self.assertEqual(row.spent_shards, item["craft"])
        album.refresh_from_db()
        self.assertEqual(album.shards, 0)
        self.assertEqual(self.u.diamonds, 1100)

    def test_purchase(self):
        url = creature_img(self.c)
        self.assertTrue(all(i["img"] for i in wardrobe(self.u, self.c)["items"] if not i.get("hidden")))
        self.do()
        self.do()
        self.c.refresh_from_db()
        self.assertNotEqual(url, creature_img(self.c))
        self.assertNotIn("az_shadow", get_creature_image_path(self.c))
        self.assertIn("az_shadow", get_creature_image_path(self.c, mini_skin=True))
        self.assertEqual(self.u.diamonds, 100)
        self.c.owner = self.v
        self.assertEqual(active(self.c), "")
        self.assertEqual(self.do("reset")["current"], "")
        self.assertEqual(self.do("equip")["current"], "az_shadow")

    def test_no_gifts(self):
        with self.assertRaises(GameError):
            self.do("gift", target=222)
        self.do(target=222)     # a stray target changes nothing: the buyer owns it
        self.assertEqual(SkinUnlock.objects.get().user_id, self.u.pk)

    def test_rules(self):
        for args in [dict(price=0), dict(action="equip"), dict(key="bad"),
                     dict(key="az_cosmic", price=200), dict(action="gift", target=111)]:
            with self.assertRaises(GameError):
                self.do(**args)
        with self.assertRaises(GameError):
            change(self.v, self.c.pk, dict(action="reset"))
        self.c.level = 80
        self.c.save()
        with self.assertRaises(GameError):
            self.do()
        self.u.refresh_from_db()
        self.assertEqual(self.u.diamonds, 1100)
        self.assertFalse(SkinUnlock.objects.exists())

    def test_daily_and_craft(self):
        from game.skins import DAILY, craft_cost
        cost = craft_cost("az_shadow")
        from unittest.mock import patch
        from datetime import date, timedelta
        with self.assertRaises(GameError):
            self.do("craft", cost=cost)
        for day in range(cost // DAILY):
            with patch("game.skins.timezone.localdate", return_value=date(2026, 1, 1)+timedelta(days=day)):
                state = self.do("chest")
                self.assertEqual(state["shards"], (day+1)*DAILY)
                with self.assertRaises(GameError):
                    self.do("chest")
        with self.assertRaises(GameError):
            self.do("craft", cost=0)
        state = self.do("craft", cost=cost)
        self.assertEqual((state["balance"], state["shards"], state["current"]), (1100, 0, "az_shadow"))
        with self.assertRaises(GameError):
            self.do("craft", cost=cost)

    def test_album(self):
        from game.skins import CATALOGS, REWARD
        with self.assertRaises(GameError):
            self.do("reward")
        self.finish()
        self.u.diamonds = 9000
        self.u.save()
        for key, (_, price) in CATALOGS["azargashasp"].items():
            if key.endswith("_exclusive"):   # paid with money only (game/test_skin_sales.py)
                continue
            state = self.do(key=key, price=price)
            self.c.refresh_from_db()
            self.assertIn(key, get_creature_image_path(self.c, mini_skin=True))
        self.assertTrue(state["complete"])
        self.assertEqual(self.do("reward")["balance"], state["balance"] + REWARD)
        with self.assertRaises(GameError):
            self.do("reward")

    def test_routes(self):
        from django.urls import resolve
        for path in ["skins", "skin"]:
            self.assertTrue(resolve("/app/api/creature/" + path + "/").func)

    def test_api(self):
        from unittest.mock import patch
        from django.test import RequestFactory
        from telgame_site.mini.api.creature import skins, skin
        import json
        factory = RequestFactory()
        req = factory.get("/app/api/creature/skins/", {"id": self.c.pk})
        self.assertEqual(skins(req).status_code, 401)
        with patch("telgame_site.mini.core.player", return_value=self.u):
            resp = skins(req)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(len(json.loads(resp.content)["items"]), 7)
            req = factory.post("/app/api/creature/skin/", {
                "action":"buy", "id":self.c.pk, "key":"az_shadow", "price":1000
            }, content_type="application/json")
            resp = skin(req)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(json.loads(resp.content)["balance"], 100)

    def test_all_species(self):
        from game.constants import SPECIES
        from game.skins import CATALOGS
        from game.media import KAIJU_DIR
        from PIL import Image
        keys = set()
        for name in SPECIES:
            self.c.name = name
            self.c.save()
            state = wardrobe(self.u, self.c)
            self.assertEqual(len(state["items"]), 7)
            self.assertEqual(state["species"], name)
            for k, item in zip(CATALOGS[species(self.c)], state["items"], strict=True):
                self.assertEqual(item["key"], "hidden" if item.get("hidden") else k)   # a secret one keeps even its key
                self.assertNotIn(k, keys)
                self.assertLessEqual(len(k), 32)
                keys.add(k)
                self.assertTrue(item["img"] or item.get("hidden"), k)
                with Image.open(KAIJU_DIR / (k + ".jpg")) as im:
                    self.assertGreater(min(im.size), 300)
                    im.verify()
                self.c.skin_key, self.c.skin_owner_id = k, self.u.pk
                self.assertEqual(active(self.c), k)
                self.assertIn(k, get_creature_image_path(self.c, mini_skin=True))
        self.assertEqual(len(keys), len(SPECIES)*7)
        self.assertEqual(len(CATALOGS), len(SPECIES))

    def test_species_boundary(self):
        from bio_lab.models import SkinAlbum
        self.do("chest")
        self.do()
        self.c.name = "سیمرغ"
        self.c.save()
        self.c.refresh_from_db()
        self.assertFalse(active(self.c))
        with self.assertRaises(GameError):
            self.do("equip")
        with self.assertRaises(GameError):
            self.do("chest")
        self.finish()
        state = self.do(key="simurgh_royal", price=0)
        self.assertEqual(state["current"], "simurgh_royal")
        self.assertEqual(sum(i["owned"] for i in state["items"]), 1)
        SkinAlbum.objects.filter(user=self.u).update(rewarded=True)
        self.assertFalse(wardrobe(self.u, self.c)["rewarded"])
        self.c.name = "آذرگشسب"
        self.assertTrue(wardrobe(self.u, self.c)["rewarded"])

    def test_chest_opens_at_20_but_skins_do_not(self):
        self.c.level = 19
        self.c.save()
        self.assertFalse(wardrobe(self.u, self.c)["chest_open"])
        with self.assertRaises(GameError):
            self.do("chest")
        self.c.level = 20
        self.c.save()
        state = self.do("chest")
        self.assertEqual((state["shards"], state["chest_open"], state["unlocked"]), (5, True, False))
        SkinAlbum.objects.filter(user=self.u).update(shards=500)
        for args in (dict(), dict(key="az_royal", price=0), dict(action="craft", cost=80), dict(action="reward"),
                     dict(action="gift", target=self.v.pk)):
            with self.assertRaises(GameError):
                self.do(**args)

    def test_reachable_levels(self):
        for rarity, minimum in [("common",60), ("rare",80), ("epic",81), ("legendary",81), ("mythic",81)]:
            self.c.rarity = rarity
            self.c.level = minimum-1
            self.c.save()
            with self.assertRaises(GameError):
                self.do()
            self.c.level = minimum
            self.c.save()
            self.assertTrue(self.do()["unlocked"])

    def test_exclusives(self):
        from game.skins import CATALOGS, EXCLUSIVES, REWARD
        self.assertEqual(len(set(EXCLUSIVES.values())), 30)
        self.u.diamonds = 300_000
        self.u.save()
        for slug in EXCLUSIVES:
            self.c.name = slug
            self.finish()
            special = slug + "_exclusive"
            with self.assertRaises(GameError):
                self.do(key=special, price=0)
            for key, (_, price) in CATALOGS[slug].items():
                if key != special:
                    state = self.do(key=key, price=price)
            self.assertTrue(state["complete"])
            before = state["balance"]
            if slug == "zebarjad":
                self.do("reward")
            for action in ("gift", "craft"):
                with self.assertRaises(GameError):
                    self.do(action, key=special, price=0, target=self.v.pk, cost=50)
            with self.assertRaises(GameError):   # sold for money only, whatever the album
                self.do(key=special, price=0)
            if slug != "zebarjad":
                self.do("reward")
            self.assertEqual(self.u.diamonds, before + REWARD)
            with self.assertRaises(GameError):
                self.do("reward")

from collections import Counter
from unittest.mock import patch, Mock

from django.test import TestCase
from django.utils import timezone
from bio_lab.models import AbilityDuel, Creature, User, ForgeMaterials, SpeedupCard
from telgame_site.mini import abilities as ab
from telgame_site.mini.api import arena, hunt
from telgame_site.mini.core import GameError, pack


def old_duel(user, creature, won=True):
    """Simulate an outstanding 10-minute offer from a client opened before the update."""
    import uuid
    from datetime import timedelta
    plan = ["strike", "charge", "shield", "strike", "shield", "charge"]
    state = dict(field=ab.battlefield("arena", user.cup), level=creature.level, main=won,
                 mode="arena", power=500, gold=1000 if won else 450, dna=100 if won else 22,
                 plan=plan, hints=ab.clues(plan), turn=0, goal=ab.goal(creature.level),
                 lives=3, boost=True, score=0, focus=1, last=None, reward=None)
    ab.mastery.snapshot(user, creature, state)
    row, _ = AbilityDuel.objects.update_or_create(user=user, defaults=dict(
        token=uuid.uuid4(), expires=timezone.now()+timedelta(minutes=10), state=state))
    return ab.public(row)


class DuelTests(TestCase):
    def setUp(self):
        self.u = User.objects.create(id=123, energy=12)
        self.c = Creature.objects.create(owner=self.u, name="سیمرغ", element="fire", level=20)

    def start(self, won=True):
        return old_duel(self.u, self.c, won)

    def test_levels(self):
        for level in range(1,141):
            self.assertEqual(len(ab.choices(level))-2, level//20)
        self.c.level = 19
        self.assertIsNone(ab.offer(self.u, self.c, {"won": True}, "arena"))
        self.assertFalse(AbilityDuel.objects.exists())

    def test_weights(self):
        rng = Mock()
        rng.randint.side_effect = lambda a,b: a
        for win, expected in [(True, {10:70,20:20,30:10}),
                              (False, dict(dust=40,retry=5,salvage=10,gold=15,dna=15,speed=15))]:
            counts = Counter()
            for roll in range(100):
                rng.randrange.return_value = roll
                r = ab.prize(dict(main=win, power=500, gold=200, dna=50),rng)
                counts[r.get("percent", r["kind"])] += 1
            self.assertEqual(counts, expected)

    def test_order_and_payment(self):
        t = self.start()["token"]
        for turn, move in [(1,"guard"),(0,"nova"),(0,"fake")]:
            with self.assertRaises(GameError):
                ab.play(self.u,t,turn,move)
        other = User.objects.create(pk=444)
        with self.assertRaises(GameError):
            ab.play(other,t,0,"guard")
        for i, move in enumerate(["guard","spark","bait","guard","bait","spark"]):
            r = ab.play(self.u,t,i,move,boost=i==1)
            self.assertEqual(ab.play(self.u,t,i,move),r)
        self.assertEqual(r["score"],12)
        before = self.u.coins, self.u.cup
        self.u.refresh_from_db()
        self.assertEqual(self.u.coins,before[0]+r["reward"]["percent"]*10)
        self.assertEqual(self.u.cup,before[1])

    def test_loss_no_reward(self):
        for main in (True,False):
            t=self.start(main)["token"]
            for i in range(4):
                r=ab.play(self.u,t,i,"guard")
            self.assertIsNone(r["reward"])
            self.assertEqual(User.objects.get(pk=self.u.pk).coins,self.u.coins)

    def test_consolation(self):
        for roll in [0,40,45,55,70,85]:
            t=self.start(False)["token"]
            with patch.object(ab.RNG,"randrange",side_effect=lambda *args: roll if args == (100,) else args[0]):
                for i,m in enumerate(["guard","spark","bait","guard","bait","spark"]):
                    r=ab.play(self.u,t,i,m,boost=i==1)
            self.assertFalse(r["main"])
            if roll==45:
                self.assertEqual(r["reward"],dict(kind="salvage",coins=450,dna=22,stones=1))
        self.u.refresh_from_db()
        self.assertEqual(self.u.energy,13)
        self.assertGreater(ForgeMaterials.objects.get(user=self.u).metal_dust,0)
        self.assertEqual(SpeedupCard.objects.get(owner=self.u,minutes=5).count,1)

    def test_salvage_is_full_three_times_a_day_then_capped(self):
        from bio_lab.models import DailyActionLog
        rich = dict(kind="salvage", coins=1_000_000, dna=40_000)
        got = [ab.limit_salvage(self.u, dict(rich)) for _ in range(5)]
        self.assertEqual([r["coins"] for r in got], [1_000_000]*3 + [25_000]*2)
        self.assertEqual([r["dna"] for r in got], [40_000]*3 + [1_500]*2)
        small = ab.limit_salvage(self.u, dict(kind="salvage", coins=450, dna=22))
        self.assertEqual((small["coins"], small["dna"]), (450, 22))
        # other prizes neither count nor change
        self.assertEqual(ab.limit_salvage(self.u, dict(kind="bonus", coins=90_000, dna=9_000))["coins"], 90_000)
        self.assertEqual(DailyActionLog.objects.get(user=self.u, action="duel_salvage").count, 6)
        # a new day starts over; another player has their own count
        DailyActionLog.objects.filter(user=self.u).update(day="2026-01-01")
        self.assertEqual(ab.limit_salvage(self.u, dict(rich))["coins"], 1_000_000)
        other = User.objects.create(id=124)
        self.assertEqual(ab.limit_salvage(other, dict(rich))["coins"], 1_000_000)

    def test_expiry(self):
        t = self.start()["token"]
        self.start()
        with self.assertRaises(GameError):
            ab.play(self.u,t,0,"guard")
        t = self.start()["token"]
        AbilityDuel.objects.update(expires=timezone.now())
        with self.assertRaises(GameError):
            ab.play(self.u,t,0,"guard")

    def test_hunt(self):
        card = dict(n=hunt._nonce(self.u),k="t",tier="normal",seed=100)
        token = pack(self.u,hunt.TOKEN_KIND,card)
        r = hunt.attack.__wrapped__(None,self.u,{"token":token})
        self.assertEqual(r["ability"]["main"],r["won"])
        self.assertIn(r["ability"]["game"], ab.aim.GAMES)
        with self.assertRaises(GameError):
            hunt.attack.__wrapped__(None,self.u,{"token":token})

    def test_arena(self):
        card=dict(n=arena._last_attack_id(self.u),c=self.c.pk,is_fake=True, label="test",
                  creature_name="سیمرغ",power=200,cup=10,element="fire",loot_gold=100,loot_dna=20)
        result, missions = arena._attack_tx(self.u,card)
        r=arena._result(result, missions)
        self.assertEqual(r["ability"]["main"],r["won"])
        self.assertIn(r["ability"]["game"], ab.aim.GAMES)
        self.assertEqual(r["ability"]["level"],20)


    def test_api(self):
        import json
        from django.test import RequestFactory
        from django.urls import resolve
        path = "/app/api/ability/move/"
        view = resolve(path).func
        t = self.start()["token"]
        req = RequestFactory().post(path,dict(token=t,turn=0,move="guard",score=100,coins=99999),content_type="application/json")
        self.assertEqual(view(req).status_code,401)
        with patch("telgame_site.mini.core.player",return_value=self.u):
            r=json.loads(view(req).content)
            self.assertEqual(r["score"],1)
            self.assertIsNone(r["reward"])
            self.assertNotIn("plan",r)

    def test_pre_fight_level(self):
        self.c.level = 19
        self.c.xp = 100000
        self.c.save()
        card = dict(n=hunt._nonce(self.u),k="t",tier="normal",seed=100)
        token = pack(self.u,hunt.TOKEN_KIND,card)
        r = hunt.attack.__wrapped__(None,self.u,{"token":token})
        self.assertIsNone(r["ability"])

    def test_field_boundaries(self):
        from pathlib import Path
        root = Path(__file__).parent / "static" / "img"
        seen = set()
        for mode, thresholds in [
            ("arena", [0,650,1450,2400,3100,3850,4300,4750]),
            ("hunt", [0,800,2000,4000,7000])]:
            for i, t in enumerate(thresholds):
                field = ab.battlefield(mode,t)
                self.assertEqual(field["next"],thresholds[i+1] if i+1<len(thresholds) else None)
                if i:
                    self.assertNotEqual(ab.battlefield(mode,t-1)["key"],field["key"])
                if mode=="arena":
                    self.assertEqual(ab.battlefield("revenge",t),field)
                seen.add(field["key"])
                self.assertTrue((root / ("duel-"+field["key"]+".jpg")).is_file())
        self.assertEqual(len(seen),13)

    def test_fixed_field(self):
        self.u.cup=3100
        state=self.start()
        self.assertEqual(state["field"]["key"],"diamond")
        self.u.cup=100
        self.u.save()
        self.assertEqual(ab.play(self.u,state["token"],0,"guard")["field"],state["field"])
        r=ab.offer(self.u,self.c,dict(won=True,coins=50,dna=2),"hunt",field_value=7000)
        self.assertEqual(r["field"]["key"],"lava")

    def test_puzzle(self):
        from itertools import permutations
        for _ in range(100):
            plan=ab.pattern()
            hints=ab.clues(plan)
            self.assertNotEqual(plan[2],plan[3])
            for i in [0,3]:
                valid=[p for p in permutations(ab.INTENTS) if all(x in h for x,h in zip(p,hints[i:i+3]))]
                self.assertEqual(valid,[tuple(plan[i:i+3])])

    def test_blind_and_boost(self):
        state=self.start()
        self.assertFalse(state["incoming"])
        t=state["token"]
        state=ab.play(self.u,t,0,"guard",boost=True)
        self.assertEqual(state["score"],2)
        with self.assertRaises(GameError):
            ab.play(self.u,t,1,"spark",boost=True)
        state=ab.play(self.u,t,1,"guard")
        self.assertTrue(state["last"]["repeated"])
        self.assertEqual(state["lives"],2)
        state=ab.play(self.u,t,2,"bait")
        self.assertTrue(state["boost"])
        state=ab.play(self.u,t,3,"bait",boost=True)
        self.assertTrue(state["done"])
        self.assertIsNone(state["reward"])

    def test_all_waves_winnable(self):
        from itertools import permutations, product
        from functools import lru_cache
        for level in range(20,141,20):
            moves=ab.choices(level)
            for a,b in product(permutations(ab.INTENTS),repeat=2):
                if a[-1]==b[0]:
                    continue
                plan=a+b
                @lru_cache(None)
                def best(turn,focus,boost):
                    if turn==6:
                        return 0
                    return max((m["points"]*(1+use)+best(turn+1,min(3,focus-m["cost"]),
                               turn==2 or (boost and not use))
                               for m in moves if plan[turn] in m["vs"] and m["cost"]<=focus
                               for use in range(int(boost)+1)), default=-999)
                self.assertGreaterEqual(best(0,1,True),ab.goal(level),(level,plan))

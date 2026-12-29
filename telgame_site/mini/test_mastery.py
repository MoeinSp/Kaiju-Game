from unittest.mock import patch
from django.test import TestCase
from django.urls import resolve
from bio_lab.models import Creature, User, CombatAcademy, SkillBook
from game.creature import GameError
from game.skins import NAMES
from . import mastery as m, abilities as ab


class AcademyTests(TestCase):
    def setUp(self):
        self.u=User.objects.create(id=883, coins=5000000,dna_fragments=200000)
        self.c=Creature.objects.create(owner=self.u,name="سیمرغ",element="fire",level=140)
        self.a=CombatAcademy.objects.create(user=self.u,stones=500)

    def test_catalog(self):
        names=set()
        keys=set()
        for slug,name in NAMES.items():
            self.c.name=name
            items=m.catalog(self.c,SkillBook(),[])
            self.assertEqual(len(items),7)
            for x in items:
                names.add(x["name"])
                keys.add(x["key"])
                s=dict(plan=["charge","strike","shield"]*2,turn=0,hints=[[]]*6,focus=2,cap=3,
                       lives=2,focus_before=2,last=None,score=0,boost=True)
                s["plan"][0]=x["vs"][0]
                ab.resolve_turn(s,x,False)
                self.assertGreater(s["score"],0)
        self.assertEqual(len(names),138)
        self.assertEqual(len(keys),138)

    def upgrade(self,row,action):
        return m.update(self.u,self.c.pk,dict(action=action,price=row["price"],rank=row.get("rank"),
                                               key=row.get("key",row["id"])))

    def test_progress(self):
        d=m.panel(self.u,self.c)
        first=d["items"][0]
        d=self.upgrade(first,"rank")
        self.assertEqual(d["items"][0]["rank"],2)
        with self.assertRaises(GameError):
            self.upgrade(first,"rank")
        for _ in range(2):
            d=self.upgrade(d["items"][0],"rank")
        with self.assertRaises(GameError):
            self.upgrade(d["items"][0],"rank")
        with self.assertRaises(GameError):
            self.upgrade(d["studies"][-1],"study")
        with patch.object(m.research,"research_cap",return_value=3):
            for study in d["studies"]:
                d=self.upgrade(study,"study")
        d=self.upgrade(d["items"][0],"rank")
        self.assertEqual(d["items"][0]["rank"],5)
        r=ab.offer(self.u,self.c,dict(won=True,loot=10,dna=2),"arena")
        self.assertGreater(r["radius"],25)
        self.assertEqual(r["skills"][0]["rank"],5)
        other=Creature.objects.create(owner=self.u,name="سیمرغ",element="fire",level=80)
        self.assertEqual(m.panel(self.u,other)["items"][0]["rank"],1)
        self.assertTrue(m.panel(self.u,other)["studies"][0]["owned"])

    def test_prices_rise_with_the_skill_level(self):
        def full(discount=False):
            return [[sum(m.skill_cost(r,discount,i)[k] for r in range(1,5)) for k in range(3)] for i in range(7)]
        gold=[row[0] for row in full()]
        self.assertEqual(gold,[45000,180000,450000,900000,1800000,3600000,6300000])
        self.assertEqual([row[1] for row in full()],[450,1800,4500,9000,18000,36000,63000])
        self.assertTrue(all(row[2]==30 for row in full()))
        self.assertTrue(all(a[0]<b[0] for a,b in zip(full(True),full())))
        prices=[x["price"] for x in m.panel(self.u,self.c)["studies"]]
        self.assertEqual(prices,sorted(prices))
        self.assertEqual(len(m.STUDY_PRICE),len(prices))

    def test_only_a_dungeon_boss_drops_stones(self):
        from .api import dungeon as api
        for won,kind,stones in ((True,"boss",3),(False,"boss",0),(True,"elite",0),(True,"normal",0)):
            res=dict(won=won,mine=2,theirs=1,member="x",enemy=dict(kind=kind))
            before=m.CombatAcademy.objects.get(pk=self.u.pk).stones
            with patch.object(api.D,"fight",return_value=res),patch.object(api,"_state",return_value={}),\
                    patch.object(api,"_finish",return_value=None):
                view=api.fight
                while hasattr(view,"__wrapped__"):
                    view=view.__wrapped__
                out=view(None,self.u,dict(creature_id=self.c.pk))
            self.assertEqual(out["skill_stones"],stones)
            self.assertEqual(m.CombatAcademy.objects.get(pk=self.u.pk).stones,before+stones)

    def test_deck(self):
        deck=["spark","break","drain","storm","rift"]
        m.update(self.u,self.c.pk,dict(action="deck",deck=deck))
        state=ab.offer(self.u,self.c,dict(won=True,loot=10,dna=2),"arena")
        self.assertEqual([x["id"] for x in state["skills"]],deck)
        with self.assertRaises(GameError):
            ab.play(self.u,state["token"],0,"mirror")
        for bad in [[],deck+["nova"],["bad"]*5,["spark"]*5]:
            with self.assertRaises(GameError):
                m.update(self.u,self.c.pk,dict(action="deck",deck=bad))
        with self.assertRaises(GameError):
            m.update(User.objects.create(pk=888),self.c.pk,dict(action="deck",deck=deck))
        self.assertTrue(resolve("/app/api/ability/change/").func)

    def test_not_enough(self):
        self.a.stones=0
        self.a.save()
        with self.assertRaises(GameError):
            self.upgrade(m.panel(self.u,self.c)["items"][0],"rank")
        self.assertFalse(SkillBook.objects.exists())
        self.u.refresh_from_db()
        self.assertEqual(self.u.coins,5000000)


    def test_snapshot_and_ultimate(self):
        from .test_abilities import old_duel
        state=old_duel(self.u,self.c)
        d=m.panel(self.u,self.c)
        self.upgrade(d["items"][0],"rank")
        m.update(self.u,self.c.pk,dict(action="deck",deck=["spark","break","drain","storm","rift"]))
        result=ab.play(self.u,state["token"],0,"guard")
        self.assertEqual(result["moves"][2]["rank"],1)
        self.assertEqual(result["moves"][-1]["id"],"nova")
        result=ab.play(self.u,state["token"],1,"nova")
        self.assertTrue(result["used"])
        with self.assertRaises(GameError):
            ab.play(self.u,state["token"],2,"nova")

    def test_all_unlock_boundaries(self):
        for slug,name in NAMES.items():
            items=m.catalog(Creature(name=name),SkillBook(),[])
            for i in range(8):
                ids=m.selected(items,[],20*i+19)
                self.assertEqual(len(ids),min(i,4)+int(i>=6))
                self.assertTrue(all(x["level"]<=20*i for x in items if x["id"] in ids))

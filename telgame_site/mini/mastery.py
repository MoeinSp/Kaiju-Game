from django.db import transaction
from django.db.models import F

from bio_lab.models import CombatAcademy, Creature, SkillBook, User
from game import research
from game.creature import GameError
from game.skins import active, species
from game.constants import SPECIES
from game.skins import NAMES
from .arts import ELEMENTS, SPECIES_ARTS, RESEARCH, EFFECTS, TRIGGERS


def grant(user, amount):
    row, _ = CombatAcademy.objects.get_or_create(user=user)
    CombatAcademy.objects.filter(pk=row.pk).update(stones=F("stones")+amount)
    return amount


# Price multiplier per skill, in unlock order (Lv 20, 40, 60, 80, 100, then the ultimates 120, 140).
# Owner, 2026-12-21: early skills cheaper, the special high-level ones far dearer. Rank 1 -> 5 costs
# 30K gold x this: 45K for the first skill, 6.3M for the last one (13.3M for all seven).
SKILL_PRICE = (1.5, 6, 15, 30, 60, 120, 210)
# Account-wide studies, in RESEARCH order: gold, DNA.
STUDY_PRICE = ((5_000, 100), (15_000, 300), (40_000, 800), (80_000, 1_600),
               (150_000, 3_000), (250_000, 5_000), (400_000, 8_000))


def skill_cost(rank, discount, tier):
    scale = SKILL_PRICE[tier] * (0.85 if discount else 1)
    return [round(rank*rank*1000*scale), round(rank*30*scale), rank*3]


def catalog(c, book, studies):
    from .abilities import choices
    slug = species(c)
    if slug not in SPECIES_ARTS:
        return []
    element = SPECIES[NAMES[slug]]
    e1,e2,e3,trait = ELEMENTS[element]
    a,b,u,w,perk,trigger,ultimate = SPECIES_ARTS[slug]
    names = [e1,a,e2,b,e3,u,w]
    effects = [trait,perk,trait,perk,trait,ultimate,ultimate]
    out = choices(140)[2:]
    for i,m in enumerate(out):
        key = (element if i in (0,2,4) else slug) + "_" + m["id"]
        rank = book.ranks.get(key,1)
        condition = (["combo","always","full","always","late","always","always"][i]
                     if i not in (1,3) else trigger)
        if i >= 5:
            m.update(vs=["strike","shield","charge"], cost=2 if i==5 else 3, points=2 if i==5 else 3)
        m.update(name=names[i], key=key, rank=rank, icon=i+2, ultimate=i>=5,
                 trait=effects[i], trigger=condition, desc=TRIGGERS[condition]+" · "+EFFECTS[effects[i]],
                 price=skill_cost(rank,"discount" in studies,i) if rank<5 else None,
                 blocked=rank==4 and "awaken" not in studies)
        if rank>=2:
            m["points"]+=1
        if rank>=4:
            m["cost"]=max(-3,m["cost"]-1)
        if rank==5:
            m["points"]+=1
    return out


def selected(items, saved, level):
    available = [m for m in items if m["level"] <= level]
    order = [m for m in available if m["id"] in saved] + [m for m in available if m["id"] not in saved]
    return [m["id"] for m in order if not m["ultimate"]][:4]+[m["id"] for m in order if m["ultimate"]][:1]


def get_book(user,c):
    a=CombatAcademy.objects.filter(user=user).first() or CombatAcademy(user=user)
    b=SkillBook.objects.filter(user=user,creature=c).first() or SkillBook(user=user,creature=c)
    return a,b


def panel(user,c):
    a,b=get_book(user,c)
    items=catalog(c,b,a.studies)
    return dict(id=c.pk, name=c.name, level=c.level, stones=a.stones, coins=user.coins, dna=user.dna_fragments,
                items=items, deck=selected(items,b.deck,c.level), lab=research.research_cap(user),
                studies=[dict(id=k,name=name,desc=desc,owned=k in a.studies,need=1+i//3,
                              price=[*STUDY_PRICE[i],4+i]) for i,(k,(name,desc)) in enumerate(RESEARCH.items())])


@transaction.atomic
def update(user,cid,data):
    user=User.objects.select_for_update().get(pk=user.pk)
    c=Creature.objects.select_for_update().filter(owner=user,pk=cid).first()
    if not c:
        raise GameError("این کایجو مال تو نیست.")
    a,b=get_book(user,c)
    d=panel(user,c)
    action=data.get("action")
    if action=="deck":
        keys=data.get("deck")
        available=[m for m in d["items"] if m["level"]<=c.level]
        if (not isinstance(keys,list) or not all(isinstance(k,str) for k in keys)
                or len(keys)!=len(d["deck"]) or set(keys)!=set(selected(available,keys,c.level))
                or (available and "spark" not in keys and "drain" not in keys)):
            raise GameError("ترکیب باید ضدشارژ داشته باشه و همهٔ جایگاه‌ها پر بشن.")
        b.deck=keys
        b.save()
    elif action in ("study","rank"):
        study=action=="study"
        item=next((x for x in d["studies" if study else "items"] if x.get("key",x["id"])==data.get("key")),None)
        if not item or not item["price"] or data.get("price")!=item["price"]:
            raise GameError("هزینه تغییر کرده یا ارتقا در دسترس نیست.")
        if study:
            if item["owned"] or d["lab"]<item["need"]:
                raise GameError("سطح آزمایشگاه یا وضعیت پژوهش رو بررسی کن.")
            a.studies.append(item["id"])
        else:
            if item["level"]>c.level or item["blocked"] or item["rank"]!=data.get("rank"):
                raise GameError("سطح یا پیش‌نیاز مهارت کافی نیست.")
            b.ranks[item["key"]]=item["rank"]+1
        gold,dna,stones=item["price"]
        if user.coins<gold or user.dna_fragments<dna or a.stones<stones:
            raise GameError("طلا، DNA یا سنگ مهارت کافی نداری.")
        user.coins-=gold
        user.dna_fragments-=dna
        a.stones-=stones
        user.save(update_fields=["coins","dna_fragments"])
        a.save()
        if not study:
            b.save()
    else:
        raise GameError("عملیات نامعتبره.")
    return panel(user,c)


def snapshot(user,c,s):
    from .abilities import choices
    a,b=get_book(user,c)
    items=catalog(c,b,a.studies)
    if not items:
        return
    deck=selected(items,b.deck,s["level"])
    key=active(c)
    s.update(moves=choices(0)+[m for m in items if m["id"] in deck], studies=a.studies,
             skin=key, cap=4 if "focus" in a.studies else 3, used=False)
    if key:   # what the entrance of a dressed kaiju shows
        from game.skins import CATALOGS
        from .core import asset_img
        s.update(skin_name=CATALOGS[species(c)][key][0], serial=c.skin_serial or 0, skin_art=asset_img(f"kaijus/{key}.jpg"))
    if "analysis" in a.studies:
        reveal(s,0,3)


def reveal(s,start,end):
    for i in range(start,min(6,end)):
        if len(s["hints"][i])>1:
            s["hints"][i]=[s["plan"][i]]
            break


def effect(s,m,points,boost):
    turn=s["turn"]
    intent=s["plan"][turn]
    studies=s.get("studies",[])
    s["note"]=""
    if m.get("ultimate"):
        s["used"]=True
    if not points:
        if s.pop("ward",False) or s.get("fort",0)>turn:
            s["note"]="سپر جلوی آسیب رو گرفت"
            return 0,True
        if s.pop("curse",False):
            s["note"]="نفرین حریف فعال شد"
            return 1,True
        return 0,False
    if m.get("rank",0)>=3:
        s["focus"]=min(s["cap"],s["focus"]+1)
    ready={"open":turn<3,"late":turn>=3,"full":s["focus_before"]>=2,
           "hurt":s["lives"]<3,"combo":bool(s["last"] and s["last"]["points"]),"always":True}
    if not ready.get(m.get("trigger")):
        return points,False
    k=m["trait"]
    if k=="burn" or (k=="echo" and turn%3==2) or (k=="surge" and boost):
        points+=1
    elif k=="flow":
        s["focus"]=min(s["cap"],s["focus"]+1)
    elif k=="ward":
        s["ward"]=True
    elif k=="sight":
        reveal(s,turn+1,6)
    elif k in ("revive","heal"):
        s["lives"]=min(3,s["lives"]+(2 if k=="revive" else 1))
    elif k=="fort":
        s["fort"]=turn+3
    elif k=="swap":
        if turn%3==0:
            s["plan"][turn+1],s["plan"][turn+2]=s["plan"][turn+2],s["plan"][turn+1]
            for i in (turn+1,turn+2):
                s["hints"][i]=[s["plan"][i]]
        else:
            reveal(s,turn+1,6)
    elif k=="vision":
        s["hints"]=[[v] for v in s["plan"]]
    elif k=="curse":
        s["curse"]=True
    elif k=="double" or (k=="reflect" and intent=="strike"):
        points+=2
    elif k=="risk":
        points+=3
        s["lives"]=max(1,s["lives"]-1)
    else:
        return points,False
    s["note"]=EFFECTS[k]
    return points,False

"""Mini-app-only optional reward duel. The main fight has already resolved."""
import logging
import secrets
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from bio_lab.models import AbilityDuel, ForgeMaterials, User
from game.creature import GameError
from game.ledger import record_gain, record_mat_gain
from . import aim, mastery

# id, name, effective against, focus spent (negative regenerates), score
MOVES = [
    ("guard", "دفع", "strike", -1, 1),
    ("bait", "فریب", "shield", -1, 1),
    ("spark", "قطع شارژ", "charge", 1, 2),
    ("mirror", "بازتاب", "strike", 1, 2),
    ("break", "زره‌شکن", "shield", 1, 2),
    ("drain", "مکش نیرو", "charge", -2, 1),
    ("storm", "توفان", "strike shield", 2, 3),
    ("nova", "انفجار هسته", "charge", 3, 4),
    ("rift", "شکاف زمان", "strike shield charge", 3, 3),
]
RNG = secrets.SystemRandom()


ARENAS = {
    "bronze": "گودال برنز", "silver": "دژ سپید", "gold": "کاخ آفتاب",
    "plat": "تخت یشم", "diamond": "تالار الماس", "master": "دروازهٔ خسوف",
    "legend": "معبد ققنوس", "champion": "تخت قهرمان",
}
HUNT_FIELDS = [
    (0, "forest", "آبشار کهن"), (800, "night", "جنگل شب‌تاب"),
    (2000, "bones", "درهٔ استخوان"), (4000, "crystal", "غار ارغوان"),
    (7000, "lava", "دهانهٔ آتشفشان"),
]


def battlefield(mode, value):
    from game.constants import LEAGUES
    hunt = mode == "hunt"
    value = max(0, int(value))
    stages = HUNT_FIELDS if hunt else [
        (lg["min_cup"], key, ARENAS[key]) for lg in LEAGUES
        if (key := lg["key"].split("_")[0]) in ARENAS and not lg["key"].endswith(("_2", "_3"))
    ]
    index = max(i for i, stage in enumerate(stages) if value >= stage[0])
    _, key, name = stages[index]
    return dict(key=key, name=name, value=value, unit="قدرت" if hunt else "کاپ",
                next=stages[index+1][0] if index+1 < len(stages) else None)


def choices(level):
    return [dict(id=k, name=n, vs=v.split(), cost=c, points=p, level=max(0, i-1)*20)
            for i, (k, n, v, c, p) in enumerate(MOVES[:2 + level//20])]


INTENTS = ("strike", "shield", "charge")


def pattern():
    # Each wave is a permutation. Never force a repeat across the wave boundary.
    first = RNG.sample(INTENTS, 3)
    second = RNG.sample(INTENTS, 3)
    if second[0] == first[-1]:
        second.reverse()
    return first + second


def clues(plan):
    # A singleton, a pair with that singleton, then a pair with the second answer.
    # Sorting avoids leaking the order. The three clues have one unique solution.
    out = []
    for offset in range(0, 6, 3):
        a,b,c = RNG.sample(plan[offset:offset+3], 3)
        options = {a:[a], b:sorted([b,a]), c:sorted([c,b])}
        out.extend(options[x] for x in plan[offset:offset+3])
    return out


def goal(level):
    return 10 if level < 60 else 12 if level < 100 else 14


def public(row):
    s = row.state
    t = s["turn"]
    result = {k: s[k] for k in ("turn", "score", "focus", "main", "level", "last", "reward")}
    result["field"] = s.get("field")
    start = min(t, len(s["plan"])-1)//3*3
    hints = s.get("hints", [])
    result.update(cap=s.get("cap",3), used=s.get("used",False), skin=s.get("skin",""), note=s.get("note",""),
                  skin_name=s.get("skin_name",""), serial=s.get("serial",0), skin_art=s.get("skin_art",""),
                  token=str(row.token), moves=s.get("moves") or choices(s["level"]), goal=s.get("goal", 5),
                  rounds=len(s["plan"]), incoming=s["plan"][t:t+2] if not hints else [],
                  clues=[[s["plan"][i]] if i<t else hints[i] for i in range(start,start+3)] if hints else [],
                  lives=s.get("lives",3), boost=s.get("boost",False),
                  done=t == len(s["plan"]) or s.get("lives",3)<=0)
    return result


def resolve_turn(s, item, boost):
    turn=s["turn"]
    if boost and not s.get("boost"):
        raise GameError("این موج از ضربهٔ دوبرابر استفاده کردی.")
    repeated = bool(s.get("hints") and s["last"] and s["last"]["move"] == item["id"])
    intent = s["plan"][turn]
    points = item["points"] * (2 if boost else 1) if not repeated and intent in item["vs"] else 0
    s["focus_before"]=s["focus"]
    s["focus"] = min(s.get("cap",3), s["focus"]-item["cost"])
    protected=False
    if "moves" in s:
        points,protected=mastery.effect(s,item,points,boost)
    s["score"] += points
    s["last"] = dict(move=item["id"], points=points, intent=intent, repeated=repeated, boosted=boost)
    s["turn"] += 1
    if "lives" in s:
        if not points and not protected:
            s["lives"] = max(0, s["lives"]-(2 if boost else 1))
        if not s["lives"] and "survival" in s.get("studies",[]) and not s.get("saved"):
            s.update(lives=1,saved=True,note="استقامت تو رو نجات داد")
        if s["turn"]==3 and "energy" in s.get("studies",[]):
            s["focus"]=min(s["cap"],s["focus"]+1)
        s["boost"] = s["turn"] == 3 or (s["boost"] and not boost)


def offer(user, creature, result, mode, *, card=None, level=None, field_value=None):
    """Keep side-game failures inside a savepoint, independent of the original reward."""
    level = creature.level if level is None else level
    if level < 20:
        return None
    try:
        with transaction.atomic():
            from game.hunt import _player_power, hunt_reward_roll
            power = _player_power(creature)
            if result["won"]:
                gold = result.get("loot", result.get("coins", 0))
                dna = result["dna"]
            elif mode == "hunt":
                from game import events, serums
                mult = events.hunt_loot_mult(creature.element) * serums.peek(user, "tracker")
                gold, dna = hunt_reward_roll(power, card["tier"], card["seed"], mult)
            else:
                gold, dna = card["loot_gold"], card["loot_dna"]
            if field_value is None:
                field_value = power if mode == "hunt" else user.cup
            state = dict(field=battlefield(mode, field_value), level=level, main=result["won"], mode=mode,
                         power=power, gold=max(0, gold), dna=max(0, dna), reward=None)
            mastery.snapshot(user, creature, state)
            if not aim.prepare(state):
                return None
            row, _ = AbilityDuel.objects.update_or_create(user=user, defaults=dict(
                token=uuid.uuid4(), expires=timezone.now()+timedelta(minutes=10), state=state))
            return aim.public(row)
    except Exception:
        logging.getLogger(__name__).exception("Bonus duel unavailable for %s", user.pk)
        return None


def prize(s, rng=RNG):
    roll = rng.randrange(100)
    if s["main"]:
        low, high = (10, 19) if roll < 70 else (20, 29) if roll < 90 else (30, 40)
        pct = rng.randint(low, high)
        return dict(kind="bonus", percent=pct, coins=(s["gold"]*pct+50)//100,
                    dna=(s["dna"]*pct+50)//100)
    if roll < 40:
        return dict(kind="dust", dust=rng.randint(1, 3))
    if roll < 45:
        return dict(kind="retry", energy=1)
    if roll < 55:
        return dict(kind="salvage", coins=s["gold"], dna=s["dna"])
    if roll < 70:
        return dict(kind="gold", coins=rng.randint(5, 10) + min(490, s["power"]//20))
    if roll < 85:
        return dict(kind="dna", dna=1 + min(19, s["power"]//500))
    return dict(kind="speed", minutes=5)


# «salvage» pays the lost fight's loot out of nothing (10% of a rich target's gold can be a
# million): in full for the first few a day, capped after that (owner, 2026-12-21).
SALVAGE_FULL_PER_DAY = 3
SALVAGE_CAP = {"coins": 25_000, "dna": 1_500}


def limit_salvage(user, reward):
    """Count today's salvage prizes (the caller holds the player's row) and cap the later ones."""
    if reward.get("kind") != "salvage":
        return reward
    from game.daily import record_action

    if record_action(user, "duel_salvage") > SALVAGE_FULL_PER_DAY:
        for key, top in SALVAGE_CAP.items():
            reward[key] = min(reward.get(key, 0), top)
    return reward


def pay(user, reward):
    gold, dna = reward.get("coins", 0), reward.get("dna", 0)
    if gold or dna:
        User.objects.filter(pk=user.pk).update(coins=F("coins")+gold, dna_fragments=F("dna_fragments")+dna)
        record_gain(user, "ability", coins=gold, dna=dna)
    if "dust" in reward:
        row, _ = ForgeMaterials.objects.get_or_create(user=user)
        ForgeMaterials.objects.filter(pk=row.pk).update(metal_dust=F("metal_dust")+reward["dust"])
        record_mat_gain(user, "ability", metal_dust=reward["dust"])
    if "energy" in reward:
        from game.energy import sync_energy, get_max_energy
        sync_energy(user)
        reward["energy"] = min(1, max(0, get_max_energy(user)-user.energy))
        user.energy += reward["energy"]
        user.save(update_fields=["energy", "energy_updated_at"])
    if "minutes" in reward:
        from game.buildings import grant_speedup_card
        grant_speedup_card(user, reward["minutes"])


@transaction.atomic
def play(user, token, turn, move, boost=False):
    user = User.objects.select_for_update().get(pk=user.pk)
    row = AbilityDuel.objects.select_for_update().filter(user=user, expires__gt=timezone.now()).first()
    if not row or str(row.token) != token:
        raise GameError("فرصت چالش مهارتی تموم شده.")
    s = row.state
    if s.get("game") in aim.GAMES:
        raise GameError("مینی‌اپ رو دوباره باز کن تا چالش مهارتی فعال بشه.")
    if turn < s["turn"] or s["turn"] == len(s["plan"]) or s.get("lives",3)<=0:
        return public(row)  # safe retry after lost network response
    item = next((m for m in (s.get("moves") or choices(s["level"])) if m["id"] == move), None)
    if turn != s["turn"] or not item or item["cost"] > s["focus"] or (item.get("ultimate") and s["used"]):
        raise GameError("حرکت در دسترس نیست.")
    resolve_turn(s, item, boost)
    if s["turn"] == len(s["plan"]) and s.get("lives",3)>0 and s["score"] >= s.get("goal",5):
        award(user, s)
    row.save(update_fields=["state"])
    return public(row)


def award(user, s):
    """Called under both player and duel row locks."""
    s["reward"] = limit_salvage(user, prize(s))
    pay(user, s["reward"])
    s["reward"]["stones"] = mastery.grant(user, 1 + int("stones" in s.get("studies", [])))

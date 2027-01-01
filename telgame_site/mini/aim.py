"""Three timed Mini App challenges. Only the server chooses the game and pays."""
import math
import secrets

from django.db import transaction
from django.utils import timezone

from bio_lab.models import AbilityDuel, User
from game.creature import GameError

SLOT_MS = 1630
ACTIVE_MS = 1300
PER_WAVE = 3
WAVE_MS = SLOT_MS * PER_WAVE
# How late a finished wave may arrive. The app waits 30 s for an answer (POST_TIMEOUT) and then
# offers a retry of the same wave, so one lost answer must still leave time to play and send it.
GRACE_MS = 120_000
GOAL = 12
# A phone shows the target a few frames late and reports the finger later still, so a shot exactly on
# the target a player SEES used to land behind it: on a usual phone a third of them missed (owner
# 2027-01-01). A shot therefore counts against every place the target had in the last SEEN_MS.
# Past the speed of the last solo shot the window shrinks with speed: a faster target is never easier.
SEEN_MS = 90
SEEN_RATE = 34_500
GAMES = ("aim", "orbit", "slash")
# Percentage points, applied to the base radii or speed. The loadout is frozen at offer time.
PERKS = {
    "spark": ("radius", 9), "mirror": ("speed", 6), "break": ("core", 18),
    "drain": ("radius", 8), "storm": ("speed", 7),
    "nova": ("core", 30), "rift": ("speed", 11),
}
LABELS = {"radius": "هدف بزرگ‌تر", "core": "مرکز بزرگ‌تر", "speed": "حرکت آهسته‌تر"}
TRAITS = {
    "radius": {"ward", "heal", "revive", "fort", "reflect"},
    "core": {"burn", "echo", "surge", "double", "risk"},
}


def pick_game():
    return secrets.choice(GAMES)


def perk(move, game="aim"):
    key, base = PERKS[move["id"]]
    rank = move["rank"]
    trait = next((k for k, traits in TRAITS.items() if move["trait"] in traits), "speed")
    values = {key: base + (rank - 1) * (3 if key == "core" else 1)}
    values[trait] = values.get(trait, 0) + (4 if trait == "core" else 2)
    labels = LABELS
    if game == "orbit":
        labels = dict(radius="قوس آبی پهن‌تر", core="قوس طلایی پهن‌تر", speed="عقربه آهسته‌تر")
    elif game == "slash":
        labels = dict(radius="خطای زاویه‌ای مجاز بیشتر", core="زاویهٔ برش دقیق بازتر", speed="سقوط آهسته‌تر")
    return values, " · ".join(f"{n}٪ {labels[k]}" for k, n in values.items())


def prepare(state):
    deck = [m for m in state.get("moves", []) if m.get("rank")]
    if not deck:
        return False
    game = pick_game()  # Persisted with the offer. A retry never draws again.
    studies = state["studies"]
    stats = dict(radius=6 if "focus" in studies else 0, core=12 if "analysis" in studies else 0, speed=0)
    skills = []
    for move in deck:
        bonuses, desc = perk(move, game)
        for key, amount in bonuses.items():
            stats[key] += amount
        skills.append(dict(id=move["id"], name=move["name"], rank=move["rank"], icon=move["icon"], desc=desc))
    state.update(game=game, wave=0, score=0, reward=None, skills=skills, goal=GOAL,
                 # the cap keeps the drawn rings inside their texture (49_ability.js paint)
                 radius=min(37, round((28 if game == "aim" else 25) * (1 + stats["radius"]/100), 2)),
                 core=round(11 * (1 + stats["core"]/100), 2),
                 speed=100 - stats["speed"], grace="survival" in studies,
                 energy="energy" in studies)
    state.pop("moves")
    return True


def public(row):
    s = row.state
    data = {k: s[k] for k in ("game", "wave", "score", "goal", "main", "level", "field",
                               "skills", "radius", "core", "speed", "grace", "energy", "reward")}
    data.update(token=str(row.token), done=s["wave"] == 2, slot=SLOT_MS, active=ACTIVE_MS,
                targets=s.get("targets", []), last=s.get("last", []))
    return data


def targets(s):
    speed = s["speed"] - (6 if s["energy"] and s["wave"] else 0)
    width = 320 if s["wave"] else 440
    result = []
    for i in range(PER_WAVE):
        index = PER_WAVE*s["wave"] + i
        if s["game"] == "orbit":
            result.append(dict(angle=secrets.randbelow(360), cross=520 + secrets.randbelow(291),
                               rate=(265 + 28*index)*speed/100000, direction=secrets.choice([-1, 1])))
            continue
        if s["game"] == "slash":
            # Cardinal directions first, then include diagonal cuts.
            angles = range(0, 360, 45 if s["wave"] else 90)
            choices = [a for a in angles if not result or a != result[-1]["angle"]]
            result.append(dict(angle=secrets.choice(choices), speed=speed, flight=1140 - 57*index))
            continue
        start = 380 + secrets.randbelow(340)
        result.append(dict(phase=secrets.randbelow(6283), offset=secrets.randbelow(6283),
                           rate=(180 + 33 * (PER_WAVE*s["wave"] + i)) * speed,
                           ratio=117 if s["wave"] else 78, direction=secrets.choice([-1, 1]),
                           opens=start, closes=start + width))
    return result


def position(target, ms):
    # Same 360 x 320 coordinate space as 49_ability.js.
    a = ms * target["rate"] / 10_000_000
    return (180 + 121 * math.sin(target["phase"]/1000 + a * target["direction"]),
            160 + 91 * math.sin(target["offset"]/1000 + a * target["ratio"]/100))


def seen(target):
    """How far back (ms) a shot at this target still counts."""
    return int(min(SEEN_MS, SEEN_MS * SEEN_RATE / max(1, target["rate"])))


def _grade(s, target, shot, focus_ms):
    """Return points and whether this was close enough for the one-time save."""
    ms, x, y = shot[:3]
    if focus_ms is not None and ms < focus_ms:
        raise GameError("تمرکز بعد از حرکت معتبر نیست.")

    def moved(at):
        if focus_ms is None:
            return at
        # Delay braking until the needle approaches the arc so it can still reach it.
        onset = max(focus_ms, target.get("cross", 0) - target.get("lead", 185))
        return at - max(0, at - onset) * .65

    elapsed = moved(ms)
    game = s.get("game", "aim")
    if game == "aim":
        back = seen(target)
        d = min(math.dist(position(target, moved(max(0, ms - k))), (x, y)) for k in range(0, back + 1, 10))
        golden = target["opens"] <= ms and ms - back < target["closes"]
        if d <= s["core"]:
            return 3, False
        if d <= s["radius"]:
            return (2 if golden else 1), False
        return 0, d <= s["radius"] + 12
    if game == "orbit":
        delta = (elapsed - target["cross"]) * target["rate"]
    else:
        dx, dy = x - shot[3], y - shot[4]
        if math.hypot(dx, dy) < 28 or elapsed * target["speed"] >= target["flight"] * 100:
            return 0, False
        delta = math.degrees(math.atan2(dy, dx)) - target["angle"]
    distance = abs((delta + 180) % 360 - 180)
    if distance <= s["core"] * 1.25:
        return 3, False
    if distance <= s["radius"] * 1.5:
        return 2, False
    return 0, distance <= s["radius"] * 1.5 + 12


def score_shots(s, shots, focus=None):
    active = s.get("active", ACTIVE_MS)
    if not isinstance(shots, list) or len(shots) != PER_WAVE:
        raise GameError("اطلاعات موج ناقصه.")
    if focus is not None and not (
        isinstance(focus, list) and len(focus) == 2 and all(type(v) is int for v in focus)
        and 0 <= focus[0] < PER_WAVE and 0 <= focus[1] < active
    ):
        raise GameError("زمان تمرکز نامعتبره.")
    result = []
    for i, (target, shot) in enumerate(zip(s["targets"], shots)):
        if shot is None:
            result.append(0)
            continue
        size = 5 if s.get("game") == "slash" else 3
        if not isinstance(shot, list) or len(shot) != size or any(type(v) is not int for v in shot):
            raise GameError("حرکت نامعتبره.")
        if not 0 <= shot[0] < active or any(
                not (0 <= x <= 360 and 0 <= y <= 320) for x, y in zip(shot[1::2], shot[2::2])):
            raise GameError("زمان یا جای حرکت نامعتبره.")
        points, near = _grade(s, target, shot, focus[1] if focus and focus[0] == i else None)
        if not points and s["grace"] and near:
            s["grace"] = False
            points = 1
        result.append(points)
    return result


@transaction.atomic
def wave(user, token, number, shots=None, focus=None):
    """Begin with number 0. Each submission closes one wave and unlocks the next."""
    from .abilities import award
    user = User.objects.select_for_update().get(pk=user.pk)
    row = AbilityDuel.objects.select_for_update().filter(user=user, expires__gt=timezone.now()).first()
    if not row or str(row.token) != token or row.state.get("game") not in GAMES:
        raise GameError("فرصت چالش مهارتی تموم شده.")
    s = row.state
    now = int(timezone.now().timestamp() * 1000)
    if type(number) is not int or number < 0 or number > 2 or number > s["wave"] + 1:
        raise GameError("ترتیب موج‌ها درست نیست.")
    if number < s["wave"] or (number == s["wave"] and ("started" in s or number == 2)):
        return public(row)  # Retries never reroll targets or pay twice.
    if number:
        if "started" not in s or not WAVE_MS <= now - s["started"] <= WAVE_MS + GRACE_MS:
            raise GameError("زمان موج معتبر نیست. نتیجهٔ اصلی محفوظ است.")
        s["last"] = score_shots(s, shots, focus)
        s["score"] += sum(s["last"])
        s["wave"] = number
    if number < 2:
        s.update(targets=targets(s), started=now)
    else:
        s.pop("targets")
        s.pop("started")
        if s["score"] >= s["goal"]:
            award(user, s)
    row.save(update_fields=["state"])
    return public(row)

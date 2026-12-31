"""Private record contests. No stake, loot, equipment, or writes to arena progression."""
import math
import random
import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, F, Prefetch
from django.utils import timezone

from bio_lab.models import SkillContest, SkillContestEntry, User
from config import BOT_USERNAME
from game.creature import GameError
from . import aim

LIFETIME = timedelta(days=1)
CLOSE_AFTER = timedelta(hours=6)   # a quiet room with a finished run gets its final table by itself
LIVES = 3


def course(match, wave):
    """All seats can advance independently without storing an unlimited target history.

    Every wave is harder than the one before, with no plateau (owner 2026-12-31): `ease` goes
    1 → 0, the pace rises with it and the target shrinks. In «orbit» the time a tap may be off
    is exactly in proportion to `ease`; a finger is less exact than a clock, so the other two
    shrink by the square root and get the rest from speed."""
    rng = random.Random(f"{match.seed}:{wave}")
    ease = 10 / (10 + wave)
    pace = 1 + .75*(1 - ease)
    size = ease*pace if match.game == "orbit" else math.sqrt(ease*pace)
    least = {"aim": (7, 3), "orbit": (3, 1.2), "slash": (6, 2.5)}[match.game]   # still drawable
    active = round(700 + 480*ease)
    slot = active + 330
    targets = []
    for i in range(aim.PER_WAVE):
        if match.game == "aim":
            opens = rng.randrange(active//4, active//2)
            targets.append(dict(phase=rng.randrange(6283), offset=rng.randrange(6283),
                                rate=24900 + 1500*min(wave, 400) + 1800*i, ratio=rng.choice([93, 117, 129]),
                                direction=rng.choice([-1, 1]), opens=opens, closes=opens + round(90 + 255*ease)))
        elif match.game == "orbit":
            targets.append(dict(angle=rng.randrange(360), cross=rng.randrange(int(active*.39), int(active*.64)),
                                lead=active//7, rate=round(.335*pace + .012*i, 4), direction=rng.choice([-1, 1])))
        else:
            angles = [a for a in range(0, 360, 45) if not targets or a != targets[-1]["angle"]]
            targets.append(dict(angle=rng.choice(angles), speed=100, flight=round(280 + 740*ease - 30*i*ease)))
    return dict(game=match.game, radius=max(least[0], round(24*size, 2)), core=max(least[1], round(10*size, 2)),
                grace=False, energy=False, slot=slot, active=active, targets=targets)


def _run(data, now):
    run = dict(wave=0, lives=LIVES, score=0, combo=0, best=0, done=False, last=[])
    run.update(data)
    if run.get("started") and now - run["started"] > aim.GRACE_MS:
        run.update(done=True, timed_out=True, lives=0)
    return run


MAX_PLAYERS = 10
MAX_CARDS = 20   # open rooms of one host made from chat cards


def _now():
    return int(timezone.now().timestamp()*1000)


def _over(m, runs, now):
    """Nobody played for a while: the table is final, even with empty seats or a player who never came."""
    quiet = now - int((m.expires - LIFETIME).timestamp()*1000) > CLOSE_AFTER.total_seconds()*1000
    return quiet and len(runs) >= 2 and any(run["done"] for run in runs)


def _is_over(m):
    now = _now()
    return _over(m, [_run(run, now) for run in m.entries.values_list("run", flat=True)], now)


def _members():
    return SkillContestEntry.objects.select_related("user").only(
        "contest_id", "user_id", "user__lab_name", "run").order_by("pk")


def summary(m, user):
    now = _now()
    players = []
    me = None
    for entry in m.entries.all():
        run = _run(entry.run, now)
        player = dict(name=entry.user.lab_name or "بازیکن", host=entry.user_id == m.host_id,
                      mine=entry.user_id == user.pk, started="started" in run or run["done"],
                      **{k: run[k] for k in ("score", "lives", "wave", "done", "best")})
        if player["mine"]:
            me = player
        players.append(player)
    players.sort(key=lambda p: -p["score"])
    for i, player in enumerate(players):
        player["rank"] = players[i-1]["rank"] if i and player["score"] == players[i-1]["score"] else i+1
    over = _over(m, players, now)
    waiting = len(players) < m.capacity and not over
    if not me and not waiting:
        raise GameError("این رقابت تموم شده." if over else "ظرفیت این اتاق پر شده.")
    result = ""
    if over or not waiting and all(p["done"] for p in players):
        result = "loss" if me["rank"] > 1 else ("draw" if players[1]["rank"] == 1 else "win")
    return dict(code=m.code, game=m.game, field=aim_field(m.game), me=me, players=players,
                waiting=waiting, capacity=m.capacity, result=result, expires=int(m.expires.timestamp()),
                link=f"https://t.me/{BOT_USERNAME}?startapp=trial_{m.code}" if me and waiting else "")


def _get(code, lock=False):
    if not isinstance(code, str) or len(code) != 12:
        raise GameError("کد دعوت معتبر نیست.")
    qs = SkillContest.objects.filter(code=code.lower(), expires__gt=timezone.now())
    match = (qs.select_for_update() if lock else qs.prefetch_related(Prefetch("entries", queryset=_members()))).first()
    if not match:
        raise GameError("مسابقه پیدا نشد یا دعوت منقضی شده.")
    return match


def _view(m, user):
    # Also used after writes, so a new seat and the current score must be visible.
    return summary(_get(m.code), user)


def lobby(user, code):
    if code:
        return dict(match=summary(_get(code), user), res=None)
    rows = (SkillContest.objects.filter(entries__user=user, expires__gt=timezone.now())
            .prefetch_related(Prefetch("entries", queryset=_members())).order_by("-expires")[:40])
    return dict(matches=[summary(m, user) for m in rows], res=None)


@transaction.atomic
def create(user, game, capacity, *, card_id=None):
    if game not in aim.GAMES + ("random",) or type(capacity) is not int or not 2 <= capacity <= MAX_PLAYERS:
        raise GameError("بازی و تعداد بازیکن‌ها رو بررسی کن.")
    User.objects.select_for_update().get(pk=user.pk)
    now = timezone.now()
    # Inline results are only previews. The first tap on a specific message creates its room.
    if card_id:
        existing = SkillContest.objects.filter(card_id=card_id).first()
        if existing:
            if existing.host_id != user.pk or existing.expires <= now:
                raise GameError("این دعوت قدیمی شده.")
            return existing
    # A chat card is opened by whoever taps it first, often not the host, and never fills up by
    # itself: it has its own, wider limit and an answer that makes sense to a guest.
    waiting = (SkillContest.objects.filter(host=user, expires__gt=now+LIFETIME-CLOSE_AFTER, card_id__isnull=not card_id)
               .annotate(size=Count("entries")).filter(size__lt=F("capacity")).count())
    if card_id and waiting >= MAX_CARDS:
        raise GameError("این بازیکن الان دعوت باز زیادی داره. خودت یه دعوت تازه بفرست.")
    if not card_id and waiting >= 3:
        raise GameError("اول یکی از سه دعوت بازت رو ببند.")
    stale = list(SkillContest.objects.filter(expires__lte=now).order_by("expires").values_list("pk", flat=True)[:12])
    if stale:
        SkillContest.objects.filter(pk__in=stale, expires__lte=now).delete()
    m = SkillContest.objects.create(host=user, game=aim.pick_game() if game == "random" else game,
                                    capacity=capacity, card_id=card_id, seed=secrets.token_hex(16),
                                    code=secrets.token_hex(6), expires=now+LIFETIME)
    m.entries.create(user=user)
    return m


@transaction.atomic
def manage(user, action, code=None, game=None, capacity=2):
    if action == "create":
        m = create(user, game, capacity)
    else:
        m = _get(code, True)
        entry = m.entries.filter(user=user).first()
        count = m.entries.count()
        host = m.host_id == user.pk
        if action == "join" and not host:
            if not entry:
                if count >= m.capacity:
                    raise GameError("ظرفیت این اتاق پر شده.")
                if _is_over(m):
                    raise GameError("این رقابت تموم شده.")
                m.entries.create(user=user)
                m.expires = timezone.now()+LIFETIME
                m.save(update_fields=["expires"])
        elif action == "cancel" and host and count == 1:
            m.delete()
            return dict(cancelled=True, res=None)
        elif action == "seal" and host and 2 <= count < m.capacity:
            m.capacity = count
            m.save(update_fields=["capacity"])
        elif action == "finish" and entry:
            run = _run(entry.run, _now())
            run.update(done=True, lives=0)
            run.pop("started", None)
            entry.run = run
            entry.save(update_fields=["run"])
        else:
            raise GameError("این کار ممکن نیست.")
    return dict(match=_view(m, user), res=None)


def _record(run, points):
    run["last"] = []
    for value in points:
        run["last"].append(value)
        if not value:
            run["lives"] -= 1
        run["combo"] = run["combo"]+1 if value >= 2 else 0
        run["best"] = max(run["best"], run["combo"])
        run["score"] += value + min(2, run["combo"]//3)
        if run["lives"] == 0:
            run["done"] = True
            break
    run["wave"] += 1


@transaction.atomic
def step(user, code, number, shots=None, focus=None, visit=None):
    """`visit` names one opening of the game screen. Coming back to a wave that was already
    running costs a life; else leaving after every miss would make it free. A retry of a lost
    answer comes from the same screen and costs nothing."""
    m = _get(code, True)
    if focus is not None:
        raise GameError("تمرکز توی رقابت چندنفره غیرفعاله.")
    entry = m.entries.filter(user=user).first()
    if not entry:
        raise GameError("اول باید دعوت رو بپذیری.")
    now = _now()
    run = _run(entry.run, now)
    index = run["wave"]
    if type(number) is not int or number < 0 or number > index+1:
        raise GameError("ترتیب موج‌ها درست نیست.")
    if not run["done"] and _is_over(m):
        raise GameError("این رقابت تموم شده.")
    if not run["done"]:
        other = "started" in run and visit != run.get("visit")
        if number == 0:
            if other:
                run.update(lives=run["lives"]-1, combo=0, last=[])
                run.pop("started")
                run["done"] = run["lives"] <= 0
            run["visit"] = visit
        elif other:
            raise GameError("این مسابقه توی یه صفحهٔ دیگه باز شده.")
        if number == index+1:
            if "started" not in run:
                raise GameError("هنوز شروع نکردی.")
            current = course(m, index)
            points = aim.score_shots(current, shots)
            # Finish immediately after the last life. No extra actions can score.
            count = 0
            remaining = run["lives"]
            for val in points:
                count += 1
                remaining -= int(not val)
                if not remaining:
                    break
            if now-run["started"] < count*current["slot"]:
                raise GameError("موج هنوز تمام نشده.")
            _record(run, points)
            run.pop("started")
        # A dropped response or a second window receives the same course and score.
        if not run["done"] and "started" not in run:
            run["started"] = now
        if entry.run != run:
            entry.run = run
            entry.save(update_fields=["run"])
            m.expires = timezone.now()+LIFETIME
            m.save(update_fields=["expires"])
    view = _view(m, user)
    return dict(**course(m, run["wave"]), **run, versus=True, token=m.code, scores=[p["score"] for p in view["players"] if not p["mine"]],
                result=view["result"], res=None, field=aim_field(m.game))


def aim_field(game):
    return {"aim": dict(key="master", name="دروازهٔ خسوف"),
            "orbit": dict(key="crystal", name="غار ارغوان"),
            "slash": dict(key="lava", name="دهانهٔ آتشفشان")}[game]

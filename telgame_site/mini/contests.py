"""Record contests: two players by default, up to ten when the host says so. No stake, equipment or
arena progression; the winner is paid exactly like a «تف‌بازی» win (game/spitgame.record_result).

Every change goes through `_after`, with the room's row locked: it closes runs whose time is up,
decides and pays the final result once, and bumps `rev` so the bot redraws the card's live table
(bot/handlers/trials.py). Lock order: room, then users; never a room while holding a user."""
import logging
import math
import random
import secrets
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Count, F, Prefetch, Q
from django.utils import timezone

from bio_lab.models import SkillContest, SkillContestEntry, User
from config import BOT_USERNAME
from game import spitgame
from game.creature import GameError
from . import aim

logger = logging.getLogger(__name__)

LIFETIME = timedelta(days=1)
CLOSE_AFTER = timedelta(hours=6)   # a quiet room with a finished run gets its final table by itself
ALL_DONE_AFTER = timedelta(minutes=30)   # the same when everyone who came has finished and seats are free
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
    return dict(game=match.game, radius=max(least[0], round((27 if match.game == "aim" else 24)*size, 2)), core=max(least[1], round(10*size, 2)),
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


def _ms(delta):
    return int(delta.total_seconds()*1000)


def _quiet_limit(runs):
    """How long nobody may play before the table is final, or None when it can't be."""
    if len(runs) < 2 or not any(run["done"] for run in runs):
        return None
    return _ms(ALL_DONE_AFTER if all(run["done"] for run in runs) else CLOSE_AFTER)


def _last_play(m):
    return int((m.expires - LIFETIME).timestamp()*1000)


def _over(m, runs, now):
    """The table is final: everyone played, or nobody did for a while (free seats, a player who never came)."""
    if m.done or len(runs) >= m.capacity and all(run["done"] for run in runs):
        return True
    limit = _quiet_limit(runs)
    return limit is not None and now - _last_play(m) > limit


def _is_over(m):
    now = _now()
    return _over(m, [_run(run, now) for run in m.entries.values_list("run", flat=True)], now)


def _pay(m, seats):
    """The prize of a finished contest: [(user, run)] → what `m.prize` keeps. Both the winner and the
    next one must have really played (a wave each); a shared first place pays no win."""
    played = sorted((s for s in seats if s[1]["wave"]), key=lambda s: -s[1]["score"])
    if len(played) < 2:
        return {}
    (first, top), (second, next_) = played[:2]
    draw = top["score"] == next_["score"]
    got = spitgame.record_result(first, second, m.game, draw)
    if not draw:
        got["win"] = first.pk
    if got.get("newbie"):
        bonus = got["newbie"]
        host = first if bonus["side"] == 0 else second
        got["newbie"] = dict(n=bonus["n"], guest=bonus["guest"], host=host.pk if bonus["host"] else None)
    return got


def _after(m):
    """Call after every change, with the room's row locked: see the module docstring."""
    now = _now()
    seats = []
    for entry in m.entries.select_related("user").order_by("pk"):
        run = _run(entry.run, now)
        if run.get("timed_out") and "started" in run:
            run.pop("started")
            entry.run = run
            entry.save(update_fields=["run"])
        seats.append((entry.user, run))
    runs = [run for _, run in seats]
    if not m.done:
        if _over(m, runs, now):
            m.done, m.prize = True, _pay(m, seats)
        elif m.expires <= timezone.now():      # a day passed and there is nothing to compare
            m.done = True
    ends = [int(m.expires.timestamp()*1000)] + [run["started"]+aim.GRACE_MS for run in runs if "started" in run and not run["done"]]
    limit = _quiet_limit(runs)
    if limit is not None:
        ends.append(_last_play(m) + limit)
    m.deadline = None if m.done else datetime.fromtimestamp(min(ends)/1000 + 1, tz=timezone.get_current_timezone())
    m.rev += 1
    m.save(update_fields=["done", "prize", "deadline", "rev"])


@transaction.atomic
def settle(pk):
    """Something ended by the clock alone: a player's 2 minutes, a quiet room, the day itself."""
    m = SkillContest.objects.select_for_update().filter(pk=pk, done=False).first()
    if m and (m.deadline is None or m.deadline <= timezone.now()):
        _after(m)


def tick():
    """The bot's job: settle what is due, then name the rooms whose card is out of date."""
    due = Q(deadline__lte=timezone.now()) | Q(deadline__isnull=True)
    for pk in list(SkillContest.objects.filter(due, done=False).order_by("pk").values_list("pk", flat=True)[:50]):
        try:
            settle(pk)
        except Exception:  # noqa: BLE001 — one broken room must not stop the others
            logger.exception("record contest %s could not be settled", pk)
    return list(SkillContest.objects.filter(card_id__isnull=False, shown__lt=F("rev"))
                .order_by("pk").values_list("pk", flat=True)[:30])


def _members():
    return SkillContestEntry.objects.select_related("user").only(
        "contest_id", "user_id", "user__lab_name", "user__first_name", "run").order_by("pk")


def board(m, uid=None):
    """The ranked players, whether seats are open and whether the result is final."""
    now = _now()
    players = []
    for entry in m.entries.all():
        run = _run(entry.run, now)
        players.append(dict(name=entry.user.lab_name or entry.user.first_name or "بازیکن", host=entry.user_id == m.host_id, id=entry.user_id,
                            mine=entry.user_id == uid, started="started" in run or run["done"],
                            **{k: run[k] for k in ("score", "lives", "wave", "done", "best")}))
    players.sort(key=lambda p: -p["score"])
    for i, player in enumerate(players):
        player["rank"] = players[i-1]["rank"] if i and player["score"] == players[i-1]["score"] else i+1
    over = _over(m, players, now)
    return players, len(players) < m.capacity and not over, over


def _won(m, uid):
    """What this player got from the finished contest."""
    got = m.prize or {}
    bonus = got.get("newbie") or {}
    mine = got.get("win") == uid
    return dict(prize=got.get("prize") if mine else None, rival_cap=got.get("rival_cap") if mine else None,
                newbie=dict(n=bonus["n"], guest=bonus["guest"] == uid) if bonus and uid in (bonus["guest"], bonus["host"]) else None)


def summary(m, user):
    players, waiting, over = board(m, user.pk)
    for player in players:
        player.pop("id")
    me = next((p for p in players if p["mine"]), None)
    if not me and not waiting:
        raise GameError("این رقابت تموم شده." if over else "ظرفیت این اتاق پر شده.")
    result = ""
    if over and len(players) > 1:
        result = "loss" if me["rank"] > 1 else ("draw" if players[1]["rank"] == 1 else "win")
    return dict(code=m.code, game=m.game, field=aim_field(m.game), me=me, players=players,
                waiting=waiting, capacity=m.capacity, result=result, expires=int(m.expires.timestamp()), **_won(m, user.pk),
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
        m = _get(code)
        if not m.done and (m.deadline is None or m.deadline <= timezone.now()):
            settle(m.pk)
            m = _get(code)
        return dict(match=summary(m, user), res=None)
    rows = (SkillContest.objects.filter(entries__user=user, expires__gt=timezone.now())
            .prefetch_related(Prefetch("entries", queryset=_members())).order_by("-expires")[:40])
    return dict(matches=[summary(m, user) for m in rows], res=None)


@transaction.atomic
def create(user, game, capacity, *, card_id=None, rich=False):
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
    old = now-timedelta(hours=1)   # (its card is closed by then)
    stale = list(SkillContest.objects.filter(expires__lte=old).order_by("expires").values_list("pk", flat=True)[:12])
    if stale:
        SkillContest.objects.filter(pk__in=stale, expires__lte=old).delete()
    m = SkillContest.objects.create(host=user, game=aim.pick_game() if game == "random" else game,
                                    capacity=capacity, card_id=card_id, rich=rich, seed=secrets.token_hex(16),
                                    code=secrets.token_hex(6), expires=now+LIFETIME)
    m.entries.create(user=user)
    _after(m)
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
                _after(m)
        elif action == "cancel" and host and count == 1:
            if m.card_id:   # its card still has to say so (nobody can open an expired room)
                m.expires = timezone.now()
                m.save(update_fields=["expires"])
                _after(m)
            else:
                m.delete()
            return dict(cancelled=True, res=None)
        elif action == "seal" and host and 2 <= count < m.capacity:
            m.capacity = count
            m.save(update_fields=["capacity"])
            _after(m)
        elif action == "resize" and host and count < m.capacity and not _is_over(m):
            # «تبدیل به چندنفره» and back, while a seat is still free
            if type(capacity) is not int or not max(2, count) <= capacity <= MAX_PLAYERS:
                raise GameError("تعداد بازیکن‌ها درست نیست.")
            if capacity != m.capacity:
                m.capacity = capacity
                m.save(update_fields=["capacity"])
                _after(m)
        elif action == "finish" and entry:
            run = _run(entry.run, _now())
            run.update(done=True, lives=0)
            run.pop("started", None)
            entry.run = run
            entry.save(update_fields=["run"])
            _after(m)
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
            _after(m)
    view = _view(m, user)
    return dict(**course(m, run["wave"]), **run, versus=True, token=m.code, scores=[p["score"] for p in view["players"] if not p["mine"]],
                result=view["result"], res=None, **{k: view[k] for k in ("prize", "rival_cap", "newbie")}, field=aim_field(m.game))


def aim_field(game):
    return {"aim": dict(key="master", name="دروازهٔ خسوف"),
            "orbit": dict(key="crystal", name="غار ارغوان"),
            "slash": dict(key="lava", name="دهانهٔ آتشفشان")}[game]

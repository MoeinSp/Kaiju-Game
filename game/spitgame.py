"""«تف‌بازی» matches: invites, the random queue, practice, the clock, the result and its prize.

The rules are in game/spit_rules.py and the words in game/spit_texts.py. Two front ends play on
the same rows: bot/handlers/spit.py (groups) and telgame_site/mini/api/spit.py (the Mini App).

Locks. Everything that STARTS a match runs inside `_lobby()` (one advisory lock), which is what
keeps a player in one match at a time and a queue place from being taken twice. Everything that
PLAYS a match locks only its row, and the end of a match then locks the winner (match → user).
Code inside `_lobby()` must therefore never lock a user row, and no caller may come here while
holding one.
"""

from __future__ import annotations

import datetime
import random
import secrets
from contextlib import contextmanager

from django.db import connection, transaction
from django.db.models import F, Q, Value
from django.db.models.functions import Concat
from django.utils import timezone

from bio_lab.models import SpitMatch, User
from bio_lab.repository import creature_name, get_active_creature, lab_plain, lock_row
from game import constants, spit_texts
from game.creature import GameError
from game.spit_rules import GAMES, both_ready

ROUND_SECONDS = 30            # one move (owner 2026-12-04: 60 felt slow)
LINK_FIRST_SECONDS = 120      # the inviter of a link match may have to come back first
INVITE_SECONDS = 5 * 60
LINK_SECONDS = 15 * 60
QUEUE_SECONDS = 20            # a place in the queue lives this long after the app's last look
AGAIN_SECONDS = 5 * 60
ARRIVE_SECONDS = 3 * 60       # a match started from a chat / link waits this long for both to open it
INLINE_SECONDS = 6 * 3600     # an invite sent from any chat («@bot») can be accepted this long
GROUP_MAX = 2                 # invites + running matches in one group
EMOTE_GAP = 3
CHEER_GAP = 2                 # seconds between one person's cheers on the group card
CHEER_KEEP = 5                # last cheers shown on the group message
WATCH_MAX = 200               # soft cap so a viral card doesn't bloat state forever
KEEP_DAYS = 30
BOT_SKILL = 0.6

ACTION = "spit_win"           # DailyActionLog key (its cap lives in ENERGY_CAPS) and ledger source
EXTRA = "spit_extra"          # DailyActionLog key: today's paid 4th+ wins (no cap, just counted)
REAL_WINS = ("ko", "hearts", "closer", "points", "targets", "soaked", "drier", "record")   # a win by timeout / leaving pays nothing
# Prizes (owner 2026-12-04: bigger, the 2nd and 3rd win pay too, a weekly top 3, never diamonds).
# Power plays no part in who wins; the gold / دی‌ان‌ای of a prize follow the winner's strongest kaiju
# (game/rewards.py: spit_first, spit_small, spit_extra, spit_week).
FIRST_PRIZES = (("coins", 50), ("dna", 30), ("energy", 12), ("speedup", 8))   # the day's first win
SMALL_PRIZES = (("coins", 60), ("dna", 40))                                   # its 2nd and 3rd
FIRST_SPEEDUP_MINUTES = 60
# owner 2026-12-06: the day's three prizes ×5 (gold/دی‌ان‌ای ranges, 5 speed-up cards). Energy never
# goes past the bar, so its ×5 (50) is "up to a full bar": at least FIRST_ENERGY must fit, else gold.
PRIZE_X = 5
FIRST_ENERGY = 10
# The 4th win of the day onwards (owner 2026-12-05): a small random prize, no daily limit except
# per kind: 1 diamond (5 a day), 2 energy (10 a day), a little metal dust, gold or دی‌ان‌ای. One rival pays at most RIVAL_PRIZE_MAX prizes a day (resets at
# midnight); after that every end screen that day tells the winner to find someone else.
EXTRA_PRIZES = (("diamonds", 10), ("energy", 20), ("dust", 20), ("coins", 25), ("dna", 25))
EXTRA_DIAMOND, EXTRA_ENERGY = "spit_extra_diamond", "spit_extra_energy"   # DailyActionLog keys (caps in ENERGY_CAPS)
EXTRA_DIAMONDS, EXTRA_ENERGY_N = 1, 2
EXTRA_DUST = (200, 500)
RIVAL_PRIZE_MAX = 10          # prize-paying wins vs one rival per DAY (owner 2026-12-11; was lifetime since 2026-12-07)
DAY_WINS = 50                 # owner 2026-12-05: after this many real wins in a day, wins pay no prize (the newcomer bonus has its own cap)
WEEK_MIN_WINS = 5             # fewer real wins than this in a week can't take a weekly place
WEEK_RIVAL_DAY_WINS = 3       # wins over one rival in one day that count for the week (two friends farming)
# (rank, share of the engine's «spit_week» prize, speed-up cards (minutes, count))
WEEK_PRIZES = ((1, 1.0, (60, 2)), (2, 0.6, (60, 1)), (3, 0.3, (30, 1)))

# Bringing someone in (owner 2026-12-04/05): a newcomer's first real match pays BOTH players
# 50 الماس, once per newcomer. Newcomer = an account that started at most NEWBIE_DAYS ago and has
# never paid this before. Two newcomers playing each other pay nothing (fresh accounts farming).
NEWBIE = "spit_newbie"        # DailyActionLog key (its cap lives in ENERGY_CAPS) and ledger source
NEWBIE_DIAMONDS = 50
NEWBIE_DAYS = 3
NEWBIE_ENDS = REAL_WINS + ("draw",)   # played to the end: leaving or sleeping through it pays nothing

PRACTICE = (("سنگ‌دیو", "earth"), ("سیمرغ", "fire"), ("آناهیتا", "water"), ("رخش", "electric"), ("زبرجد", "crystal"))
_LOBBY_LOCK = 72600148

BUSY = "الان وسط یه تف‌بازی هستی. اول اون رو تموم کن."
GONE = "این بازی دیگه باز نیست."


@contextmanager
def _lobby():
    with transaction.atomic():
        if connection.vendor == "postgresql":   # (SQLite: one writer at a time anyway)
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [_LOBBY_LOCK])
        yield


def _in(seconds: int):
    return timezone.now() + datetime.timedelta(seconds=seconds)


def _game(key: str):
    if key not in GAMES:
        raise GameError("این بازی رو نمی‌شناسم.")
    return GAMES[key]


def side_of(m: SpitMatch, user_id: int | None) -> int | None:
    if user_id is None:
        return None
    return 0 if m.a_id == user_id else 1 if m.b_id == user_id and not m.solo else None


def live_match(user_id: int) -> SpitMatch | None:
    """The match against a person this player is in right now."""
    return (SpitMatch.objects.filter(status=SpitMatch.LIVE, solo=False)
            .filter(Q(a_id=user_id) | Q(b_id=user_id)).order_by("-id").first())


# ── starting a match (inside _lobby) ──────────────────────────────────────────
def _close(m: SpitMatch, why: str = "") -> None:
    m.status, m.why, m.deadline, m.ended_at = SpitMatch.OFF, why, None, timezone.now()
    m.rev += 1
    m.save(update_fields=["status", "why", "deadline", "ended_at", "rev"])


def _clear_own(user_id: int, keep: int | None = None) -> None:
    """Refuse a player who is already playing somebody; drop whatever else they had open."""
    if live_match(user_id) is not None:
        raise GameError(BUSY)
    mine = SpitMatch.objects.select_for_update().filter(a_id=user_id).filter(
        Q(status__in=(SpitMatch.INVITE, SpitMatch.QUEUE)) | Q(status=SpitMatch.LIVE, solo=True))
    for m in mine.exclude(id=keep).order_by("id"):
        _close(m, "gone")


def _kaiju(user: User) -> dict:
    """Who stands on the field: the player's active kaiju. Only its looks count; `pic` is what
    its card picture depends on (telgame_site/mini/core.py: creature_img)."""
    creature = get_active_creature(user)
    if creature is None:
        return {"name": "هیولای مهمان", "el": random.choice(list(constants.ELEMENT_WORDS))}
    pic = {"id": creature.id, "level": creature.level, "star_level": creature.star_level, "rarity": creature.rarity,
           "shadow_level": creature.shadow_level, "species": creature.name}
    return {"name": creature_name(creature, mark=False), "el": creature.element, "pic": pic}


def waiting(m: SpitMatch) -> bool:
    """A match started from a chat or a link that not both players have opened yet: no clock
    runs and nobody can choose (owner 2026-12-04: a tap on the link alone started the game)."""
    here = m.state.get("here")
    return m.status == SpitMatch.LIVE and here is not None and not all(here)


def _start(m: SpitMatch, first: int = ROUND_SECONDS, here: list | None = None) -> SpitMatch:
    state = _game(m.game).new()
    if m.solo:
        me = _kaiju(m.a)
        name, el = random.choice([p for p in PRACTICE if p[0] != me["name"]])
        kaiju = [me, {"name": name, "el": el}]
    else:
        kaiju = [_kaiju(m.a), _kaiju(m.b)]
        if kaiju[0]["name"] == kaiju[1]["name"]:   # «بهرام زد به بهرام» tells nobody anything
            for k, user in zip(kaiju, (m.a, m.b)):
                k["name"] = f"{k['name']} «{lab_plain(user)[:16]}»"
            if kaiju[0]["name"] == kaiju[1]["name"]:
                kaiju[1]["name"] += " 2"
    state["kaiju"] = kaiju
    m.state, m.status = state, SpitMatch.LIVE
    m.deadline = None if m.solo else _in(first)
    if here is not None and not all(here):
        state["here"] = here
        m.deadline = _in(ARRIVE_SECONDS)
    m.rev += 1
    m.save()
    return m


def _room_in_group(chat_id: int) -> None:
    # (an invite whose time is up but that the job hasn't closed yet doesn't count)
    if (SpitMatch.objects.filter(chat_id=chat_id)
            .filter(Q(status=SpitMatch.LIVE) | Q(status=SpitMatch.INVITE, deadline__gt=timezone.now()))
            .count() >= GROUP_MAX):
        raise GameError(f"الان {GROUP_MAX} تا تف‌بازی توی این گروه بازه. بذار یکیش تموم بشه.")


def invite_in_group(user: User, chat_id: int, target_id: int | None, game: str = "") -> SpitMatch:
    """An invite in a group: to one player, or to anybody who wants to play (target None)."""
    if game:
        _game(game)
    if target_id == user.id:
        raise GameError("با خودت که نمی‌شه! روی پیام یکی دیگه ریپلای کن.")
    with _lobby():
        _clear_own(user.id)
        _room_in_group(chat_id)
        if target_id is not None:
            target = User.objects.filter(id=target_id).first()
            if target is None:
                raise GameError("این بازیکن هنوز وارد بازی نشده. بگو یه بار یکی از کلمه‌های ربات رو بفرسته.")
            if target.is_banned or not target.friend_invites:
                raise GameError("این بازیکن دعوت به تف رو بسته.")
            if live_match(target_id) is not None:
                raise GameError("حریفت الان وسط یه تف‌بازی دیگه‌ست.")
        return SpitMatch.objects.create(a=user, b_id=target_id, chat_id=chat_id, game=game,
                                        deadline=_in(INVITE_SECONDS))


def set_message(match_id: int, message_id: int, rev: int) -> None:
    SpitMatch.objects.filter(id=match_id).update(message_id=message_id, shown=rev)


def cancel_unsent(match_id: int) -> None:
    """The invite's message couldn't be sent: the row must not block the player or the group."""
    SpitMatch.objects.filter(id=match_id, status=SpitMatch.INVITE).delete()


def accept(match_id: int, user: User, game: str) -> SpitMatch:
    with _lobby():
        m = SpitMatch.objects.select_for_update(of=("self",)).select_related("a", "b").filter(id=match_id).first()
        if m is None or m.status != SpitMatch.INVITE or (m.deadline and m.deadline < timezone.now()):
            raise GameError("این دعوت دیگه باز نیست.")
        if m.a_id == user.id:
            raise GameError("این دعوت مال خودته؛ منتظر حریف بمون.")
        if m.b_id is not None and m.b_id != user.id:
            raise GameError("این دعوت برای یه نفر دیگه‌ست.")
        if m.game and game and game != m.game:
            raise GameError("این دعوت برای یه بازی دیگه‌ست.")
        if m.a.is_banned:
            raise GameError("این دعوت دیگه باز نیست.")
        if live_match(m.a_id) is not None:
            raise GameError("حریفت الان وسط یه تف‌بازی دیگه‌ست.")
        _clear_own(user.id)
        m.game = m.game or game
        _game(m.game)
        m.b = user
        # play is only in the Mini App — both must open it before the clock starts
        # (link accept: guest already tapped from their chat → here=[False, True])
        if m.chat_id is None:
            return _start(m, here=[False, True])
        return _start(m, here=[False, False])


def accept_inline(inviter_id: int, user: User, game: str, inline_id: str, rich: bool = False) -> SpitMatch:
    """Somebody tapped a game on an invite sent from any chat through inline mode. Nothing was
    saved when it was sent (Telegram doesn't say where it went), so the match is born here and
    the message's id makes sure only the first tap starts one."""
    _game(game)
    if inviter_id == user.id:
        raise GameError("این دعوت مال خودته؛ منتظر بمون یکی قبولش کنه.")
    with _lobby():
        if SpitMatch.objects.filter(inline_id=inline_id).exists():
            raise GameError("یکی زودتر از تو قبولش کرد!")
        inviter = User.objects.filter(id=inviter_id).first()
        if inviter is None or inviter.is_banned:
            raise GameError(GONE)
        if live_match(inviter_id) is not None:
            raise GameError("حریفت الان وسط یه تف‌بازی دیگه‌ست.")
        _clear_own(user.id)
        _clear_own(inviter_id)
        # both go from the chat to the Mini App first: the game starts when both are there
        m = _start(SpitMatch(a=inviter, b=user, game=game, inline_id=inline_id), here=[False, False])
        if rich:   # the card was sent by the bot itself (guest mode): it keeps the Premium look
            m.state["rich"] = True
            m.save(update_fields=["state"])
        return m


def decline(match_id: int, user_id: int) -> SpitMatch:
    with _lobby():
        m = SpitMatch.objects.select_for_update().filter(id=match_id).first()
        if m is None or m.status != SpitMatch.INVITE:
            raise GameError("این دعوت دیگه باز نیست.")
        if user_id != m.a_id and user_id != m.b_id:
            raise GameError("این دعوت مال تو نیست.")
        _close(m, "cancel" if user_id == m.a_id else "no")
        return m


def make_link(user: User, game: str) -> SpitMatch:
    """An invite a player sends to a friend as a link (the Mini App's «دعوت رفیق»)."""
    _game(game)
    with _lobby():
        old = SpitMatch.objects.filter(a=user, status=SpitMatch.INVITE, game=game, code__isnull=False,
                                       deadline__gt=_in(LINK_SECONDS // 2)).first()
        if old is not None:
            _clear_own(user.id, keep=old.id)
            return old
        _clear_own(user.id)
        return SpitMatch.objects.create(a=user, game=game, code=secrets.token_hex(5), deadline=_in(LINK_SECONDS))


def parse_link(payload: str | None) -> str | None:
    """`/start spit_<param>` → how | m<match id> | c<invite code> | t<record contest>."""
    param = payload[5:] if payload and payload.startswith("spit_") else ""
    if param.startswith("t") and len(param) == 13 and all(c in "0123456789abcdef" for c in param[1:]):
        return param
    if param == "how" or (param[:1] in ("m", "c") and 1 < len(param) <= 16 and param.isalnum()):
        return param
    return None


def by_code(code: str) -> SpitMatch | None:
    return SpitMatch.objects.select_related("a").filter(code=code).first() if code else None


def join_queue(user: User, game: str) -> SpitMatch:
    """Play whoever is waiting for this game, or wait for the next one."""
    _game(game)
    with _lobby():
        mine = SpitMatch.objects.select_for_update().filter(a=user, status=SpitMatch.QUEUE, game=game).first()
        _clear_own(user.id, keep=mine.id if mine else None)
        waiting = (SpitMatch.objects.select_for_update(of=("self",)).select_related("a")
                   .filter(status=SpitMatch.QUEUE, game=game, deadline__gt=timezone.now(), a__is_banned=False)
                   .exclude(a=user).order_by("id").first())
        if waiting is not None:
            if mine is not None:
                _close(mine, "gone")
            waiting.b = user
            return _start(waiting)
        if mine is not None:
            mine.deadline = _in(QUEUE_SECONDS)
            mine.save(update_fields=["deadline"])
            return mine
        return SpitMatch.objects.create(a=user, game=game, status=SpitMatch.QUEUE, deadline=_in(QUEUE_SECONDS))


def start_solo(user: User, game: str) -> SpitMatch:
    _game(game)
    with _lobby():
        _clear_own(user.id)
        return _start(SpitMatch(a=user, game=game, solo=True))


def leave(match_id: int, user_id: int) -> SpitMatch:
    """Stop waiting, or give up a running match (the rival wins, without a prize)."""
    with _lobby():
        m = _locked(match_id, user_id)
        if m.status in (SpitMatch.QUEUE, SpitMatch.INVITE) and m.a_id == user_id:
            _close(m, "cancel")
        elif m.status == SpitMatch.LIVE:
            if m.solo:
                _close(m, "gone")
            elif waiting(m):
                _close(m, "cancel")
            else:
                _finish(m, {"winner": 1 - side_of(m, user_id), "why": "quit"})
                m.rev += 1
                m.save()
        return m


def again(match_id: int, user: User) -> SpitMatch:
    """«دوباره»: when both players want it, the same two start the same game again."""
    with _lobby():
        m = _locked(match_id, user.id)
        if m.solo:
            _clear_own(user.id)
            return _start(SpitMatch(a=m.a, game=m.game, solo=True))
        if m.state.get("next"):
            return SpitMatch.objects.select_related("a", "b").get(id=m.state["next"])
        if m.status != SpitMatch.DONE or m.ended_at < _in(-AGAIN_SECONDS):
            raise GameError("برای دوباره بازی کردن با همین حریف دیر شده.")
        want = m.state.setdefault("again", [False, False])
        want[side_of(m, user.id)] = True
        if not all(want):
            if live_match(user.id) is not None:
                raise GameError(BUSY)
            m.save(update_fields=["state"])
            return m
        if live_match(m.a_id) is not None or live_match(m.b_id) is not None:
            raise GameError("یکی از شما الان وسط یه بازی دیگه‌ست.")
        if m.chat_id is not None:
            _room_in_group(m.chat_id)
        for uid in (m.a_id, m.b_id):
            _clear_own(uid)
        inline_id = m.inline_id if m.inline_id and not m.inline_id.startswith("~") else None
        if inline_id:
            m.inline_id = None
            m.save(update_fields=["inline_id"])
        # rematch also waits in Mini App (same as a fresh invite), solo starts at once
        new = _start(SpitMatch(a=m.a, b=m.b, game=m.game, chat_id=m.chat_id, inline_id=inline_id),
                     here=[False, False])
        m.state["next"] = new.id
        m.save(update_fields=["state"])
        return new


# ── playing ───────────────────────────────────────────────────────────────────
def _locked(match_id: int, user_id: int | None = None) -> SpitMatch:
    m = SpitMatch.objects.select_for_update(of=("self",)).select_related("a", "b").filter(id=match_id).first()
    if m is None:
        raise GameError(GONE)
    if user_id is not None and side_of(m, user_id) is None:
        raise GameError("این بازی مال دو نفر دیگه‌ست.")
    return m


def _finish(m: SpitMatch, end: dict) -> None:
    """Close a match whose row is locked; the caller saves it. Pays the day's first real win."""
    m.status, m.why, m.deadline, m.ended_at = SpitMatch.DONE, end["why"], None, timezone.now()
    m.state["win"] = end["winner"]
    if not m.solo and m.b_id and end["why"] in NEWBIE_ENDS:
        bonus = _newbie_bonus(m)
        if bonus:
            m.state["newbie"] = bonus
    if end["winner"] is None:
        return
    winner = m.a if end["winner"] == 0 else None if m.solo else m.b
    m.winner = winner
    if winner is not None and not m.solo and end["why"] in REAL_WINS:
        rival_id = m.b_id if winner.id == m.a_id else m.a_id
        paid = _rival_prizes(winner, rival_id)
        if paid >= RIVAL_PRIZE_MAX:
            # already used up this rival: every later end tells them to find someone else
            m.state["rival_cap"] = {"n": RIVAL_PRIZE_MAX, "side": end["winner"]}
        else:
            prize = _daily_prize(winner, rival_id)
            if prize:
                m.state["prize"] = prize
                if paid + 1 >= RIVAL_PRIZE_MAX:
                    m.state["rival_cap"] = {"n": RIVAL_PRIZE_MAX, "side": end["winner"], "last": True}


def record_result(first: User, second: User, game: str, draw: bool = False) -> dict:
    """The end of a record contest (telgame_site/mini/contests.py), inside its transaction. It is
    kept as one finished match, so its prize, the day's and the rival's limits, the newcomer bonus
    and the weekly table are the very same ones as in «تف‌بازی» (owner 2026-12-31).
    `second` is the best of the others. Returns {"prize", "rival_cap", "newbie"}, whichever apply."""
    m = SpitMatch(a=first, b=second, game=game, state={})
    _finish(m, {"winner": None if draw else 0, "why": "draw" if draw else "record"})
    m.save()
    return {k: m.state[k] for k in ("prize", "rival_cap", "newbie") if m.state.get(k)}


def _resolve(m: SpitMatch) -> None:
    """Play one round of a locked LIVE match and save it."""
    end = GAMES[m.game].resolve(m.state)
    m.rev += 1
    if end is None:
        m.deadline = None if m.solo else _in(ROUND_SECONDS)
    else:
        _finish(m, end)
    m.save()


@transaction.atomic
def settle(match_id: int) -> SpitMatch | None:
    """Play the round if its clock ran out, and close an invite / queue place that lapsed."""
    m = SpitMatch.objects.select_for_update(of=("self",)).select_related("a", "b").filter(id=match_id).first()
    if m is None or m.deadline is None or m.deadline > timezone.now():
        return m
    if waiting(m):
        _close(m, "absent")
    elif m.status == SpitMatch.LIVE:
        _resolve(m)
    elif m.status in (SpitMatch.INVITE, SpitMatch.QUEUE):
        _close(m, "late")
    return m


def look(match_id: int, user_id: int) -> SpitMatch:
    """The match as it is NOW. Players keep their queue place; anyone else may spectate a
    LIVE/DONE match (and is counted as a watcher)."""
    m = SpitMatch.objects.select_related("a", "b").filter(id=match_id).first()
    if m is None:
        raise GameError(GONE)
    if side_of(m, user_id) is None:
        if m.status not in (SpitMatch.LIVE, SpitMatch.DONE):
            raise GameError("این بازی مال دو نفر دیگه‌ست.")
        if m.deadline is not None and m.deadline <= timezone.now():
            m = settle(match_id) or m
        user = User.objects.filter(id=user_id).first()
        if user is not None:
            try:
                watch(match_id, user)
            except GameError:
                pass
            m = SpitMatch.objects.select_related("a", "b").filter(id=match_id).first() or m
        return m
    if m.status == SpitMatch.QUEUE:
        # only while it still waits: never a write over a match that has just started
        if SpitMatch.objects.filter(id=m.id, status=SpitMatch.QUEUE).update(deadline=_in(QUEUE_SECONDS)):
            return m
        m.refresh_from_db()
    if m.deadline is not None and m.deadline <= timezone.now():
        m = settle(match_id) or m
    if waiting(m) and not m.state["here"][side_of(m, user_id)]:
        m = _arrive(match_id, user_id)
    return m


@transaction.atomic
def _arrive(match_id: int, user_id: int) -> SpitMatch:
    m = _locked(match_id, user_id)
    if waiting(m):
        m.state["here"][side_of(m, user_id)] = True
        if all(m.state["here"]):          # both are here: the first round's clock starts now
            m.deadline = _in(ROUND_SECONDS)
        m.rev += 1
        m.save(update_fields=["state", "deadline", "rev"])
    return m


def pick(match_id: int, user_id: int, rnd: int, data) -> SpitMatch:
    """Store a choice for round `rnd` (1-based) and play the round once both are ready. `data`
    is a dict for the rules, or a function (game, state, side) → dict that reads the stored choice
    under the same lock (the group's one keyboard needs that)."""
    settle(match_id)      # its own transaction: a refusal below must not undo the round it played
    with transaction.atomic():
        m = _locked(match_id, user_id)
        if m.status != SpitMatch.LIVE:
            raise GameError("این بازی تموم شده." if m.status == SpitMatch.DONE else GONE)
        if waiting(m):
            raise GameError("هنوز حریفت نیومده. وقتی بیاد بازی شروع می‌شه.")
        side = side_of(m, user_id)
        if rnd != len(m.state["log"]) + 1:
            raise GameError("این دور تموم شده. صفحه‌ی بازی رو نگاه کن.")
        if (m.state["pick"][side] or {}).get("ok"):
            raise GameError("انتخابت ثبت شده. منتظر حریفتیم.")
        rules = GAMES[m.game]
        rules.pick(m.state, side, data(m.game, m.state, side) if callable(data) else data)
        if m.solo and m.state["pick"][0].get("ok"):
            rules.pick(m.state, 1, rules.bot_pick(rules.view(m.state, 1), 1, BOT_SKILL))
        if both_ready(m.state):
            _resolve(m)
        else:
            m.save(update_fields=["state"])
        return m


@transaction.atomic
def emote(match_id: int, user_id: int, key: str) -> SpitMatch:
    if key not in spit_texts.EMOTES:
        raise GameError("این پیام رو نداریم.")
    m = _locked(match_id, user_id)
    if m.status not in (SpitMatch.LIVE, SpitMatch.DONE):
        raise GameError(GONE)
    said, side, now = m.state.setdefault("emotes", [None, None]), side_of(m, user_id), timezone.now().timestamp()
    if side is None:
        raise GameError("فقط بازیکن‌ها می‌تونن این پیام رو بفرستن — از دکمه‌های تشویق تماشاگر استفاده کن.")
    if said[side] and now - said[side][1] < EMOTE_GAP:
        raise GameError("یه نفس بگیر، بعد دوباره بگو.")
    said[side] = [key, round(now, 1)]
    m.save(update_fields=["state"])
    return m


def _watchers(state: dict) -> dict:
    raw = state.get("watch")
    return raw if isinstance(raw, dict) else {}


def watcher_count(m: SpitMatch) -> int:
    return len(_watchers(m.state or {}))


@transaction.atomic
def watch(match_id: int, user: User) -> dict:
    """Join the group-card audience. Players are already on the board — they can't «watch»."""
    m = _locked(match_id)
    if m.status not in (SpitMatch.LIVE, SpitMatch.DONE):
        raise GameError("الان بازی‌ای برای تماشا نیست.")
    if user.id in (m.a_id, m.b_id):
        raise GameError("تو خودت بازیکنی — داری بازی می‌کنی!")
    watchers = m.state.setdefault("watch", {})
    if not isinstance(watchers, dict):
        watchers = {}
        m.state["watch"] = watchers
    uid = str(user.id)
    now = round(timezone.now().timestamp(), 1)
    if uid in watchers:
        return {"match": m, "joined": False, "count": len(watchers)}
    if len(watchers) >= WATCH_MAX and uid not in watchers:
        raise GameError("سالن پره — بعداً دوباره بیا.")
    watchers[uid] = {"n": lab_plain(user)[:24], "t": now}
    m.rev += 1
    m.save(update_fields=["state", "rev"])
    return {"match": m, "joined": True, "count": len(watchers)}


@transaction.atomic
def cheer(match_id: int, user: User, key: str, side: int | None = None) -> dict:
    """Spectator emoji react aimed at one side (0/1)."""
    if key not in spit_texts.CHEERS:
        raise GameError("این ایموجی رو نداریم.")
    if side not in (0, 1):
        raise GameError("بگو برای کدوم طرفه.")
    m = _locked(match_id)
    if m.status not in (SpitMatch.LIVE, SpitMatch.DONE):
        raise GameError("الان بازی‌ای برای واکنش نیست.")
    if m.solo and side == 1:
        raise GameError("روی حریف تمرینی ول کن!")
    now = timezone.now().timestamp()
    last = (m.state.get("cheer_at") or {}) if isinstance(m.state.get("cheer_at"), dict) else {}
    prev = last.get(str(user.id))
    if prev and now - float(prev) < CHEER_GAP:
        raise GameError("یه نفس بگیر، بعد دوباره بزن.")
    watchers = m.state.setdefault("watch", {})
    if not isinstance(watchers, dict):
        watchers = {}
        m.state["watch"] = watchers
    uid = str(user.id)
    joined = False
    if uid not in watchers and user.id not in (m.a_id, m.b_id):
        if len(watchers) < WATCH_MAX:
            watchers[uid] = {"n": lab_plain(user)[:24], "t": round(now, 1)}
            joined = True
    last[uid] = round(now, 1)
    cut = now - 600
    m.state["cheer_at"] = {k: v for k, v in last.items() if float(v) >= cut}
    cheers = m.state.setdefault("cheers", [])
    if not isinstance(cheers, list):
        cheers = []
        m.state["cheers"] = cheers
    cheers.append({
        "u": user.id, "n": lab_plain(user)[:18], "e": key, "t": round(now, 1), "s": side,
    })
    m.state["cheers"] = cheers[-CHEER_KEEP:]
    m.rev += 1
    m.save(update_fields=["state", "rev"])
    return {
        "match": m,
        "joined": joined,
        "count": len(watchers),
        "glyph": spit_texts.CHEERS[key],
        "side": side,
    }


# ── the day's paid wins ───────────────────────────────────────────────────────
def prizes_paid(user: User) -> int:
    """How many of today's wins have paid (0..ENERGY_CAPS[ACTION])."""
    from game.daily import get_daily_count

    return get_daily_count(user, ACTION)


def prize_taken(user: User) -> bool:
    """Every paid win of the day is used up."""
    return prizes_paid(user) >= constants.ENERGY_CAPS[ACTION]


def _day_start() -> datetime.datetime:
    return timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)


def _rival_prizes(user: User, rival_id: int | None) -> int:
    """How many prize-paying wins `user` already took from this rival today."""
    if rival_id is None:
        return 0
    rows = (SpitMatch.objects.filter(status=SpitMatch.DONE, solo=False, winner=user, ended_at__gte=_day_start())
            .filter(Q(a_id=rival_id) | Q(b_id=rival_id)).values_list("state", flat=True))
    return sum(1 for s in rows if isinstance(s, dict) and s.get("prize"))


def wins_today(user: User) -> int:
    """Today's real wins (not practice, not by timeout or leaving)."""
    return SpitMatch.objects.filter(status=SpitMatch.DONE, solo=False, winner=user, why__in=REAL_WINS,
                                    ended_at__gte=_day_start()).count()


def _extra_prize(user: User, rival_id: int | None) -> dict | None:
    """A 4th+ win of the day: one small random prize (EXTRA_PRIZES). `user` is locked.
    The rival's daily cap is checked in `_finish` before this runs."""
    from game.daily import consume_daily, get_daily_count
    from game.energy import get_max_energy, sync_energy
    from game.ledger import record_gain
    from game.rewards import Calc

    nth = constants.ENERGY_CAPS[ACTION] + 1 + extra_paid(user)
    pool = dict(EXTRA_PRIZES)
    if get_daily_count(user, EXTRA_DIAMOND) >= constants.ENERGY_CAPS[EXTRA_DIAMOND]:
        pool.pop("diamonds")
    if (get_daily_count(user, EXTRA_ENERGY) >= constants.ENERGY_CAPS[EXTRA_ENERGY]
            or sync_energy(user) + EXTRA_ENERGY_N > get_max_energy(user)):
        pool.pop("energy")
    kind = random.choices(list(pool), weights=list(pool.values()))[0]
    consume_daily(user, EXTRA)
    if kind == "diamonds":
        consume_daily(user, EXTRA_DIAMOND)
        user.diamonds += EXTRA_DIAMONDS
        user.save(update_fields=["diamonds"])
        record_gain(user, ACTION, diamonds=EXTRA_DIAMONDS)
        return {"kind": kind, "n": EXTRA_DIAMONDS, "nth": nth}
    if kind == "energy":
        consume_daily(user, EXTRA_ENERGY)
        user.energy += EXTRA_ENERGY_N
        if user.energy >= get_max_energy(user):
            user.energy_updated_at = timezone.now()
        user.save(update_fields=["energy", "energy_updated_at"])
        return {"kind": kind, "n": EXTRA_ENERGY_N, "nth": nth}
    if kind == "dust":
        from game import forge_mats

        amount = random.randrange(EXTRA_DUST[0], EXTRA_DUST[1] + 1, 50)
        forge_mats.add(user, metal_dust=amount, source=ACTION)
        return {"kind": kind, "n": amount, "nth": nth}
    calc = Calc.for_user(user)
    amount = calc.gold("spit_extra") if kind == "coins" else calc.dna("spit_extra")
    field = {"coins": "coins", "dna": "dna_fragments"}[kind]
    setattr(user, field, getattr(user, field) + amount)
    user.save(update_fields=[field])
    record_gain(user, ACTION, **{kind: amount})
    return {"kind": kind, "n": amount, "nth": nth}


def extra_paid(user: User) -> int:
    """How many 4th+ wins paid today."""
    from game.daily import get_daily_count

    return get_daily_count(user, EXTRA)


def _daily_prize(user: User, rival_id: int | None = None) -> dict | None:
    """Every real win pays: the day's first three (good / small / small), then a small random
    extra. The rival's daily cap is gated in `_finish`. Never diamonds on the first three
    (owner 2026-12-04)."""
    from game.daily import consume_daily
    from game.energy import get_max_energy, sync_energy
    from game.ledger import record_gain
    from game.rewards import Calc

    if get_active_creature(user) is None:   # a guest without a kaiju can still win it later today
        return None
    lock_row(user)
    if wins_today(user) >= DAY_WINS:        # (this match isn't saved yet: the 51st win and later pay nothing)
        return None
    nth = prizes_paid(user) + 1
    if nth > constants.ENERGY_CAPS[ACTION]:
        return _extra_prize(user, rival_id)
    consume_daily(user, ACTION)
    table = FIRST_PRIZES if nth == 1 else SMALL_PRIZES
    kind = random.choices([k for k, _ in table], weights=[w for _, w in table])[0]
    if kind == "energy" and sync_energy(user) + FIRST_ENERGY > get_max_energy(user):
        kind = "coins"
    if kind == "speedup":
        from game.buildings import grant_speedup_card

        grant_speedup_card(user, FIRST_SPEEDUP_MINUTES, PRIZE_X)
        return {"kind": kind, "n": PRIZE_X, "min": FIRST_SPEEDUP_MINUTES, "nth": nth}
    if kind == "energy":
        gain = min(FIRST_ENERGY * PRIZE_X, get_max_energy(user) - user.energy)   # synced just above
        user.energy += gain
        if user.energy >= get_max_energy(user):
            user.energy_updated_at = timezone.now()
        user.save(update_fields=["energy", "energy_updated_at"])
        return {"kind": kind, "n": gain, "nth": nth}
    calc, key = Calc.for_user(user), "spit_first" if nth == 1 else "spit_small"
    amount = calc.roll_gold(key) if kind == "coins" else calc.roll_dna(key)
    field = {"coins": "coins", "dna": "dna_fragments"}[kind]
    setattr(user, field, getattr(user, field) + amount)
    user.save(update_fields=[field])
    record_gain(user, ACTION, **{kind: amount})
    return {"kind": kind, "n": amount, "nth": nth}


def is_newbie(user: User) -> bool:
    """A newcomer whose first real match hasn't paid anyone yet."""
    start = user.started_at or user.created_at
    if start is None or start < timezone.now() - datetime.timedelta(days=NEWBIE_DAYS):
        return False
    return not SpitMatch.objects.filter(status=SpitMatch.DONE, solo=False, state__newbie__guest=user.id).exists()


def _newbie_bonus(m: SpitMatch) -> dict | None:
    """50 الماس each for a newcomer's first real match: {"side" (the old player's), "guest", "n",
    "host" (False when the old player had used up the day's newcomers: only the newcomer is paid)}."""
    from game.daily import consume_daily, get_daily_count
    from game.ledger import record_gain

    new_a, new_b = is_newbie(m.a), is_newbie(m.b)
    if new_a == new_b:                      # nobody new, or two newcomers
        return None
    host, guest = (m.b, m.a) if new_a else (m.a, m.b)
    if get_active_creature(guest) is None:  # a guest without a kaiju hasn't really joined yet
        return None
    lock_row(host)
    lock_row(guest)
    paid = [guest]
    if get_daily_count(host, NEWBIE) < constants.ENERGY_CAPS[NEWBIE]:
        consume_daily(host, NEWBIE)
        paid.append(host)
    for user in paid:
        user.diamonds += NEWBIE_DIAMONDS
        user.save(update_fields=["diamonds"])
        record_gain(user, NEWBIE, diamonds=NEWBIE_DIAMONDS)
    return {"side": 0 if host.id == m.a_id else 1, "guest": guest.id, "n": NEWBIE_DIAMONDS, "host": host in paid}


# ── the weekly table: most real wins Monday → Sunday ──────────────────────────
def _week_start(when=None) -> datetime.datetime:
    local = timezone.localtime(when) if when is not None else timezone.localtime()
    return (local - datetime.timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def week_table(when=None) -> list[tuple[int, int]]:
    """[(user_id, wins)] best first for the week that holds `when`. Only real wins over people
    count, and at most WEEK_RIVAL_DAY_WINS over the same rival in one day. A tie goes to whoever
    got there first."""
    start = _week_start(when)
    rows = (SpitMatch.objects.filter(status=SpitMatch.DONE, solo=False, winner__isnull=False, why__in=REAL_WINS,
                                     ended_at__gte=start, ended_at__lt=start + datetime.timedelta(days=7))
            .order_by("ended_at").values_list("winner_id", "a_id", "b_id", "ended_at"))
    per_day: dict[tuple, int] = {}
    wins: dict[int, int] = {}
    reached: dict[int, datetime.datetime] = {}
    for winner, a, b, at in rows:
        key = (winner, b if winner == a else a, timezone.localtime(at).date())
        per_day[key] = per_day.get(key, 0) + 1
        if per_day[key] > WEEK_RIVAL_DAY_WINS:
            continue
        wins[winner] = wins.get(winner, 0) + 1
        reached[winner] = at
    return sorted(wins.items(), key=lambda kv: (-kv[1], reached[kv[0]]))


def _week_prizes(user: User | None) -> list[dict]:
    """The three weekly prizes as THIS player would be paid them."""
    from game.rewards import Calc

    calc = Calc.for_user(user) if user else Calc(0)
    return [{"rank": rank, "coins": calc.gold("spit_week", share), "dna": calc.dna("spit_week", share), "cards": n, "min": mins}
            for rank, share, (mins, n) in WEEK_PRIZES]


def week_info(user_id: int) -> dict:
    """The weekly table for a front end: the top 5, this player's place and wins, time left."""
    table = week_table()
    names = {u.id: lab_plain(u) for u in User.objects.filter(id__in=[uid for uid, _ in table[:5]])}
    mine = next(((i + 1, w) for i, (uid, w) in enumerate(table) if uid == user_id), (None, 0))
    prizes = _week_prizes(User.objects.filter(id=user_id).first())
    left = (_week_start() + datetime.timedelta(days=7) - timezone.localtime()).total_seconds()
    return {
        "top": [{"rank": i + 1, "name": names.get(uid, "?"), "wins": w, "me": uid == user_id} for i, (uid, w) in enumerate(table[:5])],
        "rank": mine[0], "wins": mine[1], "left": max(0, int(left)), "min": WEEK_MIN_WINS,
        "prizes": prizes,
    }


def settle_due_week() -> list[tuple[int, int, int, dict]]:
    """Pay last week's top 3 once the week has turned (SpitWeekPrize.week is unique).
    Returns [(user_id, rank, wins, prize)] for the messages."""
    from django.db import IntegrityError

    from bio_lab.models import SpitWeekPrize
    from game.buildings import grant_speedup_card
    from game.ledger import record_gain
    from game.season import week_key

    last = timezone.now() - datetime.timedelta(days=7)
    week = week_key(last)
    if SpitWeekPrize.objects.filter(week=week).exists():
        return []
    table = [(uid, w) for uid, w in week_table(last) if w >= WEEK_MIN_WINS][:len(WEEK_PRIZES)]
    paid = []
    try:
        with transaction.atomic():
            SpitWeekPrize.objects.create(week=week, winners=[{"user_id": u, "wins": w} for u, w in table])
            for place, (uid, wins) in enumerate(table):
                user = User.objects.select_for_update().filter(id=uid).first()
                if user is None:
                    continue
                prize = _week_prizes(user)[place]
                rank, coins, dna, mins, cards = (prize[k] for k in ("rank", "coins", "dna", "min", "cards"))
                user.coins += coins
                user.dna_fragments += dna
                user.save(update_fields=["coins", "dna_fragments"])
                grant_speedup_card(user, mins, count=cards)
                record_gain(user, "spit_week", coins=coins, dna=dna)
                paid.append((uid, rank, wins, {"coins": coins, "dna": dna, "cards": cards, "min": mins}))
    except IntegrityError:   # another process paid it a moment ago
        return []
    return paid


# ── what the fronts show ──────────────────────────────────────────────────────
def record(user_id: int) -> dict:
    """Wins and losses against people over the last KEEP_DAYS days."""
    rows = SpitMatch.objects.filter(status=SpitMatch.DONE, solo=False, winner__isnull=False)
    wins = rows.filter(winner_id=user_id).count()
    played = rows.filter(Q(a_id=user_id) | Q(b_id=user_id)).count()
    return {"wins": wins, "losses": played - wins}


def snapshot(m: SpitMatch, user_id: int | None) -> dict:
    """Everything a front end may know about this match for this viewer (None = a spectator)."""
    out = {
        "id": m.id, "game": m.game, "status": m.status, "solo": m.solo, "why": m.why, "rev": m.rev,
        "code": m.code if m.a_id == user_id else None, "me": side_of(m, user_id),
        "left": max(0, round((m.deadline - timezone.now()).total_seconds())) if m.deadline else None,
        "secs": ROUND_SECONDS,   # a full round, for the clock ring
        "wait": waiting(m),      # started from a chat / link: waiting for both to open it
    }
    if m.status not in (SpitMatch.LIVE, SpitMatch.DONE) or not m.state.get("kaiju"):
        return out
    rules, over, me = GAMES[m.game], m.status == SpitMatch.DONE, out["me"]
    # Display name everywhere = lab (not the kaiju species). Art still uses el/pic from kaiju.
    labs = [lab_plain(m.a), "حریف تمرینی" if m.solo else lab_plain(m.b)]
    names = labs
    view = rules.view(m.state, me, over)
    for row, say in zip(view["log"], spit_texts.match_lines(m.game, m.id, view["log"], names, view["rounds"])):
        row["say"] = say
    cheers = m.state.get("cheers") if isinstance(m.state.get("cheers"), list) else []
    out.update({
        "round": min(len(view["log"]) + 1, view["rounds"]), "view": view,
        "who": [{"name": lab, "el": k["el"], "lab": lab, "pic": k.get("pic")} for k, lab in zip(m.state["kaiju"], labs)],
        "ready": [bool(p and p.get("ok")) for p in m.state["pick"]],
        "emotes": m.state.get("emotes") or [None, None],
        "watchers": len(_watchers(m.state)),
        "cheers": [
            {
                "name": c.get("n") or "؟",
                "glyph": spit_texts.CHEERS.get(c.get("e"), "👏"),
                "key": c.get("e"),
                "side": c.get("s") if c.get("s") in (0, 1) else None,
                "t": c.get("t") or 0,
                "roast": c.get("e") in spit_texts.CHEER_ROAST,
            }
            for c in cheers if isinstance(c, dict)
        ],
        "watching": bool(user_id and str(user_id) in _watchers(m.state)),
    })
    if over:
        winner = m.state.get("win")
        points = (tuple(s["pts"] for s in m.state["p"]) if m.game == "far" else None)
        out["end"] = {"winner": winner, "why": m.why, "say": spit_texts.end_line(m.id, m.why, names, winner, points),
                      "lies": spit_texts.lie_lines(view["log"], names) if m.game == "hide" else []}
        out["again"] = m.state.get("again") or [False, False]
        out["next"] = m.state.get("next")
        out["can_again"] = m.solo or bool(m.ended_at and m.ended_at > _in(-AGAIN_SECONDS))
        out["prize"] = m.state.get("prize")   # the winner's; the group message shows it too
        out["newbie"] = m.state.get("newbie")  # {"side", "n", "host"}: the other side was a newcomer
        out["rival_cap"] = m.state.get("rival_cap")  # {"n", "side", "last"?}: this rival's prize pool is done
    return out


# ── the bot's job ─────────────────────────────────────────────────────────────
def tick() -> list[int]:
    """Play every round whose time is up and close what lapsed. Returns the matches whose group
    message is out of date, oldest first."""
    due = list(SpitMatch.objects.filter(
        status__in=(SpitMatch.LIVE, SpitMatch.INVITE, SpitMatch.QUEUE), deadline__lte=timezone.now(),
    ).order_by("deadline").values_list("id", flat=True)[:100])
    for match_id in due:
        try:
            settle(match_id)
        except Exception:  # noqa: BLE001 — one broken match must not stop the others
            import logging

            logging.getLogger(__name__).exception("spit match %s could not be settled", match_id)
    recent = Q(status__in=(SpitMatch.LIVE, SpitMatch.INVITE)) | Q(ended_at__gt=_in(-10 * 60))
    drawn = Q(chat_id__isnull=False) | (Q(inline_id__isnull=False) & ~Q(inline_id__startswith="~"))
    return list(SpitMatch.objects.filter(recent, drawn, shown__lt=F("rev"))
                # an invite is sent by the handler that made it; only a match may still need its message
                .exclude(message_id__isnull=True, status__in=(SpitMatch.INVITE, SpitMatch.OFF))
                .order_by("id").values_list("id", flat=True)[:30])


def mark_shown(match_id: int, rev: int) -> None:
    """The group message now shows `rev`. The players could only choose from here on, so a round
    still waiting for them gets its whole minute."""
    if SpitMatch.objects.filter(id=match_id, rev=rev).update(shown=rev):
        SpitMatch.objects.filter(id=match_id, rev=rev, status=SpitMatch.LIVE, solo=False).update(
            deadline=_in(ROUND_SECONDS))
    else:
        SpitMatch.objects.filter(id=match_id, shown__lt=rev).update(shown=rev)


def mark_seen(match_id: int, rev: int) -> None:
    """An inline card is up to date. Unlike a group message nobody plays on it, so the round's
    clock is left alone."""
    SpitMatch.objects.filter(id=match_id, shown__lt=rev).update(shown=rev)


def hold(match_id: int, seconds: float) -> None:
    """Telegram won't let us draw the new round for a while: that wait must not cost the players."""
    SpitMatch.objects.filter(id=match_id, status=SpitMatch.LIVE, solo=False, shown__lt=F("rev")).update(
        deadline=_in(min(seconds, 120) + ROUND_SECONDS))


def drop_message(match_id: int) -> None:
    """The group message is gone: the match goes on in the Mini App only."""
    SpitMatch.objects.filter(id=match_id).update(chat_id=None, message_id=None)
    SpitMatch.objects.filter(id=match_id, inline_id__isnull=False).exclude(inline_id__startswith="~").update(
        inline_id=Concat(Value("~"), F("inline_id")))


def prune() -> int:
    """Delete what nobody needs any more: waiting rows and practice after a day, matches after KEEP_DAYS."""
    now = timezone.now()
    day, old = now - datetime.timedelta(days=1), now - datetime.timedelta(days=KEEP_DAYS)
    gone, _ = SpitMatch.objects.filter(
        Q(created_at__lt=old) | Q(created_at__lt=day, status=SpitMatch.OFF) | Q(created_at__lt=day, solo=True)
    ).delete()
    return gone

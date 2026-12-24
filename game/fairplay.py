"""Fair arena matchmaking (owner, 2026-12-01): who may raid whom, and when a loss is free.

  * 60% rule — the target ACCOUNT's strongest kaiju must have at least ARENA_FAIR_RATIO of the
    attacker account's strongest one (card power, gear included). Both sides are measured by
    their strongest kaiju, so fighting with a weak one opens no weaker targets. Attacking
    someone stronger is always fine; a revenge, and an account nobody has played for more than
    ARENA_FAIR_IDLE_DAYS, are exempt.
  * Weak loss — losing with a kaiju below that share of your own strongest moves nobody's cup:
    dropping cups on purpose no longer works.
  * Newcomer shield — ARENA_NEWCOMER_DAYS from the first kaiju. In the arena nobody raids them
    and their own opponents are bots, so playing never costs the shield. In groups it is a
    plain group shield of the same length, given with the first kaiju (`start_game`): their
    own «اتک» spends it like any other.

The power lives nowhere in the DB, and counting it needs the whole collection. `User.best_power`
keeps the last count, only to narrow the search query; whoever is about to be shown or raided is
always re-counted. `refresh_some` keeps the copies fresh in the background.
"""

from __future__ import annotations

import datetime
import math
import time

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from bio_lab.models import ActivityHour, Creature, User
from game import constants

REFRESH_AFTER = datetime.timedelta(hours=6)   # how old an active account's saved power may get


# ── the strongest kaiju ──────────────────────────────────────────────────────
def strongest(user: User) -> tuple[Creature, int] | None:
    """(the player's strongest kaiju, its card power). The whole roster is scored in one
    scan; only the winner is loaded as a model. Ties keep the lower id."""
    from game.roster_power import strongest_id

    found = strongest_id(user)
    if found is None:
        return None
    creature_id, power = found
    creature = Creature.objects.filter(id=creature_id, owner=user).first()
    if creature is None:
        return None
    return creature, power


def account_power(user: User, *, save: bool = True) -> int:
    """The power of the account's strongest kaiju, counted now. Puts it on `user` and refreshes
    the saved copy (an UPDATE only when it changed or grew old)."""
    found = strongest(user)
    power = found[1] if found else 0
    now = timezone.now()
    stale = user.best_power != power or user.best_power_at is None or user.best_power_at < now - REFRESH_AFTER / 2
    user.best_power = power
    if save and stale:
        user.best_power_at = now
        User.objects.filter(id=user.id).update(best_power=power, best_power_at=now)
    return power


def min_power(best: int) -> int:
    """The lowest power that still counts as fair next to `best`."""
    # the exact ratio in whole numbers: 0.60 × 5,000 must be 3,000, not 3,000.0000000000005
    return math.ceil(best * round(constants.ARENA_FAIR_RATIO * 100) / 100)


def is_weak_fighter(user: User, fight_power: int) -> bool:
    """Is this fighter below the fair share of the player's own strongest kaiju? Reads the
    number `account_power` left on `user`: no query, so the cards can ask it anywhere."""
    best = user.best_power or 0
    return fight_power < min_power(best)


# ── who is still playing ─────────────────────────────────────────────────────
def _idle_cut() -> tuple[str, datetime.datetime]:
    now = timezone.now()
    days = datetime.timedelta(days=constants.ARENA_FAIR_IDLE_DAYS)
    return (timezone.localtime(now) - days).date().isoformat(), now - days


def idle_q() -> Q:
    """Accounts nobody has played for more than ARENA_FAIR_IDLE_DAYS. `last_active_day` only
    knows the bot, so the Mini App's own activity (ActivityHour) has to be old too."""
    day, at = _idle_cut()
    recent = ActivityHour.objects.filter(user_id=OuterRef("pk"), day__gte=day)
    return (Q(last_active_day__lt=day) & Q(created_at__lt=at)
            & (Q(started_at__isnull=True) | Q(started_at__lt=at)) & ~Q(Exists(recent)))


def is_idle(user: User) -> bool:
    """`idle_q` for one loaded player."""
    day, at = _idle_cut()
    if user.last_active_day >= day or user.created_at >= at or (user.started_at and user.started_at >= at):
        return False
    return not ActivityHour.objects.filter(user_id=user.id, day__gte=day).exists()


# ── the newcomer shield ──────────────────────────────────────────────────────
def newcomer_until(user: User) -> datetime.datetime:
    return (user.started_at or user.created_at) + datetime.timedelta(days=constants.ARENA_NEWCOMER_DAYS)


def newcomer_left(user: User) -> int:
    """Seconds left on the newcomer shield (0 = over). No query."""
    return max(0, int((newcomer_until(user) - timezone.now()).total_seconds()))


def settled_q() -> Q:
    """Players whose newcomer shield is over. (Said the positive way round: NOT over a null
    started_at is NULL in SQL and would silently drop every older account.)"""
    cut = timezone.now() - datetime.timedelta(days=constants.ARENA_NEWCOMER_DAYS)
    return Q(started_at__lte=cut) | Q(started_at__isnull=True, created_at__lte=cut)


QUIET_START = datetime.timedelta(hours=1)


def just_started_q() -> Q:
    """Players in their first hour (owner 2026-12-24): «انرژیت پره» or «هدیه‌ت منتظرته» in the middle of
    the tutorial only confused them. They come later, when they call somebody back."""
    since = timezone.now() - QUIET_START
    return Q(started_at__gt=since) | Q(started_at__isnull=True, created_at__gt=since)


def start_game(user: User) -> None:
    """The player just got their first kaiju: both newcomer shields run from this moment."""
    user.started_at = timezone.now()
    user.group_shield_until = max(newcomer_until(user), user.group_shield_until or user.started_at)
    user.save(update_fields=["started_at", "group_shield_until"])


# ── the rule ─────────────────────────────────────────────────────────────────
def target_q(best: int) -> Q:
    """The players a search may look at for an attacker whose strongest kaiju has `best`.
    Best effort (saved powers): `fair_target` has the last word on the one that is picked."""
    return (Q(best_power__isnull=True) | Q(best_power__gte=min_power(best)) | idle_q()) & settled_q()


def fair_target(best: int, target: User, *, save: bool = True) -> bool:
    """May an attacker whose strongest kaiju has `best` raid `target`? Counted live.
    `save=False` when the caller holds other rows' locks but not the target's."""
    if newcomer_left(target):
        return False
    return account_power(target, save=save) >= min_power(best) or is_idle(target)


# ── background refresh ───────────────────────────────────────────────────────
def refresh_some(seconds: float = 1.0, limit: int = 60) -> int:
    """Re-count the saved power of a few arena targets for at most `seconds`: first the ones
    never counted, then the oldest counts of the players seen in the last days. Returns how
    many were done. Idle accounts are skipped (the rule doesn't look at their power)."""
    started = time.monotonic()
    day, _ = _idle_cut()
    recent = ActivityHour.objects.filter(user_id=OuterRef("pk"), day__gte=day)
    base = (User.objects.filter(is_banned=False)
            .filter(Q(last_active_day__gte=day) | Exists(recent))
            .filter(Exists(Creature.objects.filter(owner_id=OuterRef("pk"), is_active=True))))
    todo = list(base.filter(best_power__isnull=True).order_by("id")[:limit])
    if len(todo) < limit:
        todo += list(base.filter(best_power_at__lt=timezone.now() - REFRESH_AFTER)
                     .order_by("best_power_at", "id")[:limit - len(todo)])
    done = 0
    for user in todo:
        account_power(user)
        done += 1
        if time.monotonic() - started > seconds:
            break
    return done

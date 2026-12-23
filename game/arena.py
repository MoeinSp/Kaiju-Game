import datetime
import random
import threading
import time

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from bio_lab.models import AttackLog, Creature, User
from bio_lab.repository import creature_name, lab_display
from game import constants, fairplay, lab
from game.combat import resolve_battle, resolve_duel, resolve_duel_detailed
from game.creature import GameError, base_share_for_rating, creature_power
from game.equipment import get_equipped_items

# creature_power is the canonical strength score (game.creature) — re-exported here
# so the many `from game.arena import creature_power` call sites keep working.
__all__ = ["creature_power"]

# ── short-lived opponent reservations ────────────────────────────────────────
# When a player is shown a real opponent, that opponent is "held" for them for a
# few seconds so nobody else's search can grab (and shield) them first — the
# "همه سپر دارن چون سریع اتک می‌خورن" complaint. In-memory (single webhook process),
# guarded by a lock because run_db uses a thread pool. Each searcher holds at most
# one reservation at a time (finding a new opponent releases the previous one).
ARENA_RESERVE_SECONDS = 20
_RESERVATIONS: dict[int, tuple[int, float]] = {}  # opponent_id -> (reserver_id, expires_at)
_RES_LOCK = threading.Lock()


def _reserved_by_others(attacker_id: int) -> set[int]:
    now = time.time()
    with _RES_LOCK:
        return {oid for oid, (rid, exp) in _RESERVATIONS.items() if exp > now and rid != attacker_id}


def _reserve_opponent(attacker_id: int, opponent_id: int) -> None:
    now = time.time()
    with _RES_LOCK:
        # this searcher holds only one reservation; drop their old one and any expired
        stale = [oid for oid, (rid, exp) in _RESERVATIONS.items() if rid == attacker_id or exp <= now]
        for oid in stale:
            _RESERVATIONS.pop(oid, None)
        _RESERVATIONS[opponent_id] = (attacker_id, now + ARENA_RESERVE_SECONDS)


def _release_opponent(opponent_id: int) -> None:
    with _RES_LOCK:
        _RESERVATIONS.pop(opponent_id, None)


class OpponentUnavailableError(GameError):
    """The specific matched opponent can't be attacked right now — they got shielded
    (someone raided them first), lost their active creature, vanished, or turned out to
    be a same-alliance member. The caller should AUTO-REMATCH to a fresh opponent rather
    than dead-ending, so a found opponent never leaves the player stuck."""


def attack_power(user: User, vs_cup=None) -> int:
    """The attacker's power as every arena card shows it: the active creature with an armed
    «سرم خشم» counted (attack() spends it on the fight). Pass `vs_cup` so a 4000+ target
    does not inflate the preview with rage that will not apply."""
    from game import serums

    return round(active_power(user) * serums.peek(user, "rage", vs_cup=vs_cup))


def active_power(user: User) -> int:
    creature = Creature.objects.filter(owner=user, is_active=True).first()
    if creature is None:
        return 0
    return creature_power(creature, get_equipped_items(creature))


def deserved_cup(power: int) -> int:
    """The cup ceiling a player's actual creature power justifies. Winning past it
    is heavily damped (see cup_delta) — otherwise a weak player could ride a lucky
    streak up into a bracket that then farms them forever, which is exactly the
    "کاپ ضعیف نباید بالا بره" failure mode."""
    return round(power * constants.ARENA_CUP_PER_POWER)


def is_shielded(user: User) -> bool:
    """True only while the MAIN arena shield is still running (not the activity guard)."""
    return user.shield_until is not None and user.shield_until > timezone.now()


def shield_remaining_seconds(user: User) -> int:
    if not is_shielded(user):
        return 0
    return int((user.shield_until - timezone.now()).total_seconds())


def _guard_window_end(user: User):
    """Moment the post-shield activity guard ceiling expires, or None if no anchor."""
    if user.shield_until is None:
        return None
    return user.shield_until + datetime.timedelta(minutes=constants.ARENA_GUARD_MAX_MINUTES)


def is_arena_guarded(user: User) -> bool:
    """Clash-style short protection after the main shield ends: only while the player
    had arena activity in the last ARENA_GUARD_ACTIVITY_SECONDS, and only until
    ARENA_GUARD_MAX_MINUTES past shield_until. Past that ceiling they are fully
    matchable even if still active."""
    now = timezone.now()
    if user.shield_until is None or user.shield_until > now:
        return False
    guard_end = _guard_window_end(user)
    if guard_end is None or now > guard_end:
        return False
    active_at = getattr(user, "last_arena_active_at", None)
    if active_at is None:
        return False
    return active_at >= now - datetime.timedelta(seconds=constants.ARENA_GUARD_ACTIVITY_SECONDS)


def arena_guard_remaining_seconds(user: User) -> int:
    if not is_arena_guarded(user):
        return 0
    now = timezone.now()
    guard_end = _guard_window_end(user)
    activity_end = user.last_arena_active_at + datetime.timedelta(
        seconds=constants.ARENA_GUARD_ACTIVITY_SECONDS
    )
    return max(0, int((min(guard_end, activity_end) - now).total_seconds()))


def is_arena_protected(user: User) -> bool:
    """Unmatchable / unraidable in arena: main shield, active activity guard or newcomer shield."""
    return is_shielded(user) or is_arena_guarded(user) or fairplay.newcomer_left(user) > 0


def touch_arena_activity(user: User, *, save: bool = False) -> None:
    """Stamp arena find/attack so the post-shield activity guard can stay alive."""
    user.last_arena_active_at = timezone.now()
    if save:
        user.save(update_fields=["last_arena_active_at"])


def is_group_shielded(user: User) -> bool:
    return user.group_shield_until is not None and user.group_shield_until > timezone.now()


def group_shield_remaining_seconds(user: User) -> int:
    if not is_group_shielded(user):
        return 0
    return int((user.group_shield_until - timezone.now()).total_seconds())


def _fmt_shield_remaining(seconds: int) -> str:
    hours, rem = divmod(max(0, seconds), 3600)
    minutes = rem // 60
    if hours >= 24:
        days, hours = divmod(hours, 24)
        return f"{days} روز و {hours} ساعت" if hours else f"{days} روز"
    if hours:
        return f"{hours} ساعت و {minutes} دقیقه"
    return f"{minutes} دقیقه"


def arena_shield_status_text(user: User, *, html: bool = True) -> str:
    """One short status for the arena shield (main, newcomer, activity guard or off)."""
    arena_secs = max(shield_remaining_seconds(user), fairplay.newcomer_left(user))
    if arena_secs > 0:
        left = _fmt_shield_remaining(arena_secs)
        return f"<b>{left}</b> باقی‌مونده" if html else left
    guard_secs = arena_guard_remaining_seconds(user)
    if guard_secs > 0:
        left = _fmt_shield_remaining(guard_secs)
        note = f"موقت {left}"
        return f"<b>{note}</b>" if html else note
    return "خاموش"


def group_shield_status_text(user: User, *, html: bool = True) -> str:
    group_secs = group_shield_remaining_seconds(user)
    if group_secs > 0:
        left = _fmt_shield_remaining(group_secs)
        return f"<b>{left}</b> باقی‌مونده" if html else left
    return "خاموش"


def shield_status_lines(user: User) -> list[str]:
    """Always both timers — never just one — so arena/group stop looking like one shield."""
    return [
        f"{constants.ARENA_SHIELD_EMOJI} {constants.ARENA_SHIELD_LABEL}: {arena_shield_status_text(user)}",
        f"{constants.GROUP_SHIELD_EMOJI} {constants.GROUP_SHIELD_LABEL}: {group_shield_status_text(user)}",
    ]


def apply_group_shield(user: User) -> None:
    """Give `user` a fresh group shield — separate from the arena shield."""
    user.group_shield_until = timezone.now() + datetime.timedelta(hours=constants.GROUP_SHIELD_HOURS)
    user.save(update_fields=["group_shield_until"])


def spend_group_shield_on_attack(user: User) -> int:
    """Called when `user` launches a group «اتک»: burns GROUP_SHIELD_ATTACK_COST_HOURS
    off their GROUP shield (no activity guard — free 12h is cleared by one attack).
    Returns the seconds left after the deduction (0 if unshielded).
    The caller must include 'group_shield_until' in its own save()."""
    if not is_group_shielded(user):
        user.group_shield_until = None
        return 0
    new_until = user.group_shield_until - datetime.timedelta(
        hours=constants.GROUP_SHIELD_ATTACK_COST_HOURS
    )
    now = timezone.now()
    user.group_shield_until = new_until if new_until > now else None
    return max(0, int((user.group_shield_until - now).total_seconds())) if user.group_shield_until else 0


def _refuse_shield_in_debt(user: User) -> None:
    """A negative diamond balance (diamonds taken back after an exploit): no bought shields —
    only the natural shield a player gets after being raided."""
    if user.diamonds < 0:
        raise GameError(
            f"⛔️ خرید {constants.ARENA_SHIELD_LABEL} / {constants.GROUP_SHIELD_LABEL} برات قفله!\n\n"
            f"موجودی الماست منفیه ({user.diamonds:,} 💎). تا وقتی این بدهی صاف نشه نمی‌تونی حفاظ بخری؛ "
            "فقط حفاظ خودکاری که بعد از غارت‌شدن بهت می‌رسه فعال می‌شه."
        )


@transaction.atomic
def buy_shield(user: User, tier: str) -> dict:
    """Buy an arena shield with diamonds. Stacks onto any time already left, so a
    player can top up before a long break."""
    cfg = constants.SHIELD_SHOP_TIERS.get(tier)
    if cfg is None:
        raise GameError("این نوع سپر وجود نداره.")
    user = User.objects.select_for_update().get(id=user.id)
    _refuse_shield_in_debt(user)
    if user.diamonds < cfg["diamonds"]:
        raise GameError(f"الماس کافی نداری! این سپر {cfg['diamonds']} الماس هزینه داره.")
    # bought time starts after a newcomer shield, it doesn't run out underneath it
    base = max(timezone.now() + datetime.timedelta(seconds=fairplay.newcomer_left(user)),
               user.shield_until or timezone.now())
    user.shield_until = base + datetime.timedelta(hours=cfg["hours"])
    user.diamonds -= cfg["diamonds"]
    user.save(update_fields=["shield_until", "diamonds"])
    return {"tier": tier, "shield_until": user.shield_until, "remaining": shield_remaining_seconds(user)}


@transaction.atomic
def buy_group_shield(user: User, tier: str) -> dict:
    """Buy a GROUP shield (against «اتک») with diamonds — cheaper than the arena one.
    Stacks onto any group-shield time already left."""
    cfg = constants.GROUP_SHIELD_SHOP_TIERS.get(tier)
    if cfg is None:
        raise GameError("این نوع سپر وجود نداره.")
    user = User.objects.select_for_update().get(id=user.id)
    _refuse_shield_in_debt(user)
    if user.diamonds < cfg["diamonds"]:
        raise GameError(f"الماس کافی نداری! این سپر {cfg['diamonds']} الماس هزینه داره.")
    now = timezone.now()
    base = user.group_shield_until if (user.group_shield_until and user.group_shield_until > now) else now
    user.group_shield_until = base + datetime.timedelta(hours=cfg["hours"])
    user.diamonds -= cfg["diamonds"]
    user.save(update_fields=["group_shield_until", "diamonds"])
    return {"tier": tier, "remaining": group_shield_remaining_seconds(user)}


def spend_shield_on_attack(user: User) -> int:
    """Called when `user` launches an attack: burns SHIELD_ATTACK_COST_HOURS off their
    MAIN arena shield. Returns the seconds left on the main shield after the
    deduction. No-op / 0 when they weren't main-shielded (activity guard is not
    spent — attacking during it only refreshes last_arena_active_at via the caller).

    When the burn ends the main shield, `shield_until` is set to *now* (not None)
    so the 30-minute activity-guard window still has an anchor. The caller must
    include 'shield_until' in its own save() when this changes anything."""
    if not is_shielded(user):
        return 0
    from game import alchemy_buffs

    if alchemy_buffs.consume_charge(user, "arena_no_shield_cost"):
        return int((user.shield_until - timezone.now()).total_seconds()) if user.shield_until > timezone.now() else 0
    reduced = user.shield_until - datetime.timedelta(hours=constants.SHIELD_ATTACK_COST_HOURS)
    now = timezone.now()
    # Keep a past-or-equal timestamp so is_arena_guarded can see the window start.
    user.shield_until = reduced if reduced > now else now
    if user.shield_until > now:
        return int((user.shield_until - now).total_seconds())
    return 0


def cup_delta(attacker: User, defender_cup: int, won: bool, attacker_power: int) -> int:
    """Cup swing for one raid. Beating someone rated above you pays more than
    beating someone below; losing to someone below you costs more than losing to
    someone above. Gains are damped once the attacker is already above the cup
    their power deserves. Losses always move cups (no weak-fighter exemption) —
    otherwise a lucky climb stuck players above the bracket they can hold."""
    gap = defender_cup - attacker.cup
    softcap = constants.ARENA_CUP_SOFTCAP

    div = constants.ARENA_CUP_GAP_DIVISOR
    if won:
        # beating someone rated ABOVE you pays a lot more; beating someone far below
        # pays near the floor — so a low-cup attacker who beats a high-cup defender
        # gains big (and that defender loses big).
        raw = constants.ARENA_CUP_WIN_BASE + gap / div
        # GLOBAL diminishing returns: every extra cup you already hold shrinks the
        # next win, no matter how strong you are. This is what actually stops the
        # 10k-cup runaway — the deserved-cup damping below only bites players who
        # over-climb their power.
        raw *= softcap / (softcap + max(0, attacker.cup))
        if attacker.cup > deserved_cup(attacker_power):
            raw *= constants.ARENA_OVERCAP_DAMPING
        delta = max(constants.ARENA_CUP_MIN_DELTA, min(constants.ARENA_CUP_MAX_DELTA, round(raw)))
        return delta

    # losing to someone ABOVE you barely dents your cup; losing to someone far below
    # costs a lot
    raw = constants.ARENA_CUP_LOSS_BASE - gap / div
    # the further you sit ABOVE the softcap, the harder you fall — this pulls the top
    # of the ladder back toward the pack so competition stays close.
    raw *= 1 + max(0, attacker.cup - softcap) / softcap
    delta = max(constants.ARENA_CUP_LOSS_MIN, min(constants.ARENA_CUP_LOSS_MAX, round(raw)))
    return -delta


def _attacker_level(attacker: User) -> int:
    creature = Creature.objects.filter(owner=attacker, is_active=True).first()
    return creature.level if creature is not None else 1


def power_for_cup(cup: int) -> int:
    """The power a lab at this cup rating is expected to have.
    Walls out around 4000 cup where bots reach 11,800+ power (surpassing the 9822 player max),
    so players cannot defeat system bots at ~4000+ cup."""
    if cup >= constants.ARENA_BOT_MAX_CUP:
        overflow = cup - constants.ARENA_BOT_MAX_CUP
        return round(constants.ARENA_BOT_MAX_POWER + overflow * 6)
    frac = max(0, cup) / constants.ARENA_BOT_MAX_CUP
    return max(15, round(constants.ARENA_BOT_MAX_POWER * (frac ** constants.ARENA_BOT_POWER_EXP)))


def _bot_display_tier(cup: int) -> tuple[str, int]:
    """Cosmetic rarity + star for a bot, scaled by cup — so a high-cup bot reads as a
    maxed mythic 5★ lab (matching its real, scaled power). Combat still runs off the
    power number; this is only what the player sees on the card."""
    frac = min(1.0, max(0, cup) / constants.ARENA_BOT_MAX_CUP)
    idx = min(len(constants.RARITY_ORDER) - 1, int(frac * len(constants.RARITY_ORDER)))
    rarity = constants.RARITY_ORDER[idx]
    star = max(1, min(5, 1 + round(frac * 4)))
    return rarity, star


def _fake_opponent(attacker: User) -> dict:
    """A bot defender, used when no real player sits in the attacker's cup band.
    Built from the attacker's CUP, not their power, so it enforces the ladder.
    Guarantees that bots never have elemental weakness against the player, and
    walls out players around 4000 cup."""
    # symmetric around the attacker's cup and ±6% around the curve (2026-10-17): it used to
    # lean upward (−40…+90 cup, ±200 flat), so almost every bot looked a bit stronger
    bot_cup = max(0, attacker.cup + random.randint(-60, 60))
    expected = power_for_cup(bot_cup)
    if bot_cup >= 3850 or attacker.cup >= 3850:
        # Near and above the 4000 ceiling, bots strictly overpower any player (max player power is 9822)
        power = max(10800, expected + random.randint(200, 600))
    else:
        power = max(1, round(expected * random.uniform(0.94, 1.06)))
    rarity, star = _bot_display_tier(bot_cup)

    # Bot element selection:
    # In high cups (>= 3700), bots counter the player's element to protect the top ladder.
    # Otherwise (< 3700), elements are completely random (fire, water, earth, electric).
    creature = Creature.objects.filter(owner=attacker, is_active=True).first()
    attacker_element = creature.element if creature else None
    if attacker_element and (attacker.cup >= 3700 or bot_cup >= 3700):
        counters = [e for e in constants.ELEMENTS if constants.is_strong_against(e, attacker_element)]
        _bot_element = random.choice(counters) if counters else constants.random_element()
    elif attacker_element:
        # a bot is never element-WEAK to the attacker: with the deterministic rule that
        # would be a guaranteed win over a bot 20% stronger than you, and free re-rolls
        # would let everyone climb a fifth above the cup their power deserves
        safe = [e for e in constants.ELEMENTS if not constants.is_strong_against(attacker_element, e)]
        _bot_element = random.choice(safe or constants.ELEMENTS)
    else:
        _bot_element = constants.random_element()

    return {
        "is_fake": True,
        "user": None,
        "label": constants.random_lab_name(),
        "creature_name": constants.random_species_name(_bot_element),
        "cup": bot_cup,
        "power": power,
        "element": _bot_element,
        "loot_pool": random.randint(*constants.arena_fake_loot_range(_attacker_level(attacker))),
        "bot_rarity": rarity,
        "bot_star": star,
    }


MAX_POWER_CHECKS = 10   # real powers counted per search, before it settles for a bot


def _pick_target(attacker: User, pool_qs, best: int) -> User | None:
    """A random player among the 8 of `pool_qs` nearest in cup (the nearer, the likelier), or
    None (→ a system bot; NEVER a player outside the band). `pool_qs` filters on saved powers,
    so the one drawn is counted for real; a player who turns out too weak is dropped (the
    count is saved: the next searches skip them) and another is drawn."""
    checks = 0
    dropped: set[int] = set()
    # inside someone's transaction this search holds other locks: don't add the targets' rows
    save = not connection.in_atomic_block
    while checks < MAX_POWER_CHECKS:
        # walk outward from the attacker's cup in both directions (each an index range scan
        # on (cup, id)) and keep the nearest 8 (ties broken by id so the order is stable)
        qs = pool_qs.exclude(id__in=dropped)
        near = list(qs.filter(cup__gte=attacker.cup).order_by("cup", "id")[:8])
        near += qs.filter(cup__lt=attacker.cup).order_by("-cup", "id")[:8]
        pool = sorted(near, key=lambda u: (abs(u.cup - attacker.cup), u.id))[:8]
        if not pool:
            return None
        while pool and checks < MAX_POWER_CHECKS:
            weights = [1.0 / (1 + abs(u.cup - attacker.cup) * 0.05) for u in pool]
            target = random.choices(pool, weights=weights, k=1)[0]
            checks += 1
            if fairplay.fair_target(best, target, save=save):
                return target
            pool.remove(target)
            dropped.add(target.id)
    return None


def find_opponent(attacker: User, exclude_ids=None) -> dict:
    """Picks a raid target: strongly prefers real, unshielded players with high variety.
    Only falls back to a bot if literally no real unshielded player exists.
    The pool is built by one filtered query walking outward from the attacker's cup."""
    from django.db.models import Exists, OuterRef, Q

    from game.defense import ensure_attack_fighter

    ensure_attack_fighter(attacker)   # only the attack team's strongest two fight here (game/defense.py)
    if active_power(attacker) <= 0:
        raise GameError("اول یه موجود فعال انتخاب کن.")

    touch_arena_activity(attacker, save=True)
    best = fairplay.account_power(attacker)
    if fairplay.newcomer_left(attacker):
        return _fake_opponent(attacker)   # behind the newcomer shield: only bots, both ways

    now = timezone.now()
    band = constants.ARENA_MATCH_CUP_BAND
    exclude_set = set(exclude_ids or [])
    reserved = _reserved_by_others(attacker.id)
    # never the attacker, anyone another searcher is currently looking at, or anyone this
    # player was just shown ("حریف بعدی" must bring a fresh face)
    skip_ids = {attacker.id} | reserved | exclude_set

    # The eligible pool, expressed as ONE filtered query instead of the old three-step
    # version (pull every active owner id in the game into Python → send them all back as
    # an 11k-element IN list → filter the band in Python), which cost ~300ms per search.
    # Unmatchable = main shield still running, OR inside the 30-min post-shield window
    # with arena activity in the last 5 minutes (activity guard).
    activity_cut = now - datetime.timedelta(seconds=constants.ARENA_GUARD_ACTIVITY_SECONDS)
    guard_floor = now - datetime.timedelta(minutes=constants.ARENA_GUARD_MAX_MINUTES)
    pool_qs = (
        User.objects.filter(is_banned=False)
        .filter(Q(shield_until__isnull=True) | Q(shield_until__lte=now))
        .exclude(
            shield_until__isnull=False,
            shield_until__gt=guard_floor,
            shield_until__lte=now,
            last_arena_active_at__gt=activity_cut,
        )
        .filter(cup__gte=attacker.cup - band, cup__lte=attacker.cup + band)
        .filter(Exists(Creature.objects.filter(owner_id=OuterRef("pk"), is_active=True)))
        .filter(fairplay.target_q(best))   # the 60% rule and the newcomer shield
        .exclude(id__in=skip_ids)
        .select_related("alliance")
    )
    if attacker.alliance_id:
        pool_qs = pool_qs.exclude(alliance_id=attacker.alliance_id)
    if attacker.cup >= 2000:
        pool_qs = pool_qs.filter(cup__gte=1000)
    if attacker.cup < 1000:
        pool_qs = pool_qs.filter(cup__lt=2000)

    target = _pick_target(attacker, pool_qs, best)
    if target is None:
        return _fake_opponent(attacker)
    _reserve_opponent(attacker.id, target.id)
    from game.defense import pick_defender

    # the defender: from the target's «تیم دفاع», the best answer to the attacker's creature
    my_creature = Creature.objects.filter(owner=attacker, is_active=True).first()
    target_creature, target_power = pick_defender(target, my_creature, active_power(attacker))   # «سرم پوسته» included
    return {
        "is_fake": False,
        "user": target,
        "label": lab_display(target),
        "alliance": target.alliance.name if target.alliance_id else None,
        # the 🌑 mark tells the attacker they face a «فرم سیاه» kaiju (the Mini App strips emoji)
        "creature_name": creature_name(target_creature) if target_creature else "موجود ناشناس",   # carries the 🌑 itself
        "defender_creature_id": target_creature.id if target_creature else None,
        "cup": target.cup,
        "power": target_power,
        "element": target_creature.element if target_creature else constants.random_element(),
        "loot_pool": target.coins,
    }


def expected_loot(opponent: dict, attacker_level: int = 1) -> int:
    """Gold from one raid.

    * REAL opponent → 10% of their gold, then the attacker's cup-scaled trim
      (see constants.arena_real_loot). Farming the same rich player is already
      prevented by the post-raid shield + the ±500 cup matchmaking, so no
      per-hit cap is applied.
    * BOT opponent → a cup-scaled amount (grows with the raider's cup), the reward
      for climbing when no real target is in range.
    """
    if opponent.get("is_fake"):
        return constants.arena_fake_loot(int(opponent.get("cup", 0)))
    raw = int(opponent["loot_pool"]) // 10  # 10% of the real defender's gold
    return max(constants.ARENA_LOOT_MIN, raw)


def attack(attacker: User, opponent: dict, award_cup: bool = True, revenge: bool = False) -> dict:
    """Resolves one arena raid. Attacking always drops the attacker's own shield —
    you can't camp behind protection while farming other people. `revenge` is free of the
    60% rule (game/fairplay.py); a newcomer stays protected from it too."""
    from django.db import OperationalError

    last = None
    for attempt in range(3):
        try:
            return _attack_locked(attacker, opponent, award_cup=award_cup, revenge=revenge)
        except OperationalError as exc:
            last = exc
            if "deadlock detected" not in str(exc).lower() or attempt == 2:
                raise
            time.sleep(0.05 * (attempt + 1))
    raise last


@transaction.atomic
def _attack_locked(attacker: User, opponent: dict, award_cup: bool = True, revenge: bool = False) -> dict:
    # Lock both players in id order. Locking the attacker first and then the defender
    # deadlocks when those two raid each other at the same moment.
    defender_id = None if opponent.get("is_fake") else int(opponent["user"].id)
    lock_ids = [int(attacker.id)] if defender_id is None else sorted({int(attacker.id), defender_id})
    locked_users = {
        u.id: u
        for u in User.objects.select_for_update().filter(id__in=lock_ids).order_by("id")
    }
    attacker = locked_users.get(int(attacker.id))
    if attacker is None:
        raise GameError("بازیکن پیدا نشد.")
    from game.defense import ensure_attack_fighter

    ensure_attack_fighter(attacker)   # an active creature set from the collection since the card can't fight
    attacker_creature = Creature.objects.filter(owner=attacker, is_active=True).first()
    if attacker_creature is None:
        raise GameError("اول یه موجود فعال انتخاب کن.")
    best = fairplay.account_power(attacker)   # matchmaking / 60% fair-target checks

    defense_note = ""
    if opponent["is_fake"]:
        # bot defenders have no Creature row, so build an unsaved stand-in scaled to
        # the rolled power (never saved — same trick as hunt.py's wild creatures)
        defender_creature = _bot_creature(opponent["power"], opponent.get("element"))
        defender_user = None
    else:
        # LOCK the defender's row and re-check the shield UNDER the lock. Without this,
        # several attackers who all found this player a moment ago each read
        # shield_until=None at the same instant and every one loots + re-shields —
        # the "توی یه ثانیه ۵ تا اتک خوردم" bug. The lock serialises them: the first
        # raid sets the shield and commits; the rest then see it and bounce.
        defender_user = locked_users.get(defender_id)
        if defender_user is None:
            raise OpponentUnavailableError("این حریف دیگه در دسترس نیست.")
        if attacker.alliance_id and defender_user.alliance_id == attacker.alliance_id:
            raise OpponentUnavailableError("🤝 این بازیکن هم‌اتحادی شماست! امکان حمله به اعضای اتحاد خودت وجود نداره.")
        from game.defense import pick_defender

        # «تیم دفاع»: always the team's best answer to the creature that really attacks
        # (game/defense.py) — even when the card showed another member
        defender_creature, _ = pick_defender(
            defender_user, attacker_creature,
            creature_power(attacker_creature, get_equipped_items(attacker_creature)),
        )
        if defender_creature is None:
            raise OpponentUnavailableError("این حریف دیگه موجود فعالی نداره.")
        shown_id = opponent.get("defender_creature_id")
        if shown_id and shown_id != defender_creature.id:
            from game.defense import swap_note

            defense_note = swap_note(opponent.get("creature_name") or "مدافع قبلی", creature_name(defender_creature),
                                     defender_creature.element)
        if is_arena_protected(defender_user):
            raise OpponentUnavailableError(
                f"این حریف الان {constants.ARENA_SHIELD_LABEL} داره، یکی دیگه رو امتحان کن."
            )
        # a held or rebuilt card obeys the same rules as a fresh search
        if not revenge and (fairplay.newcomer_left(attacker) or not fairplay.fair_target(best, defender_user)):
            raise OpponentUnavailableError("این حریف دیگه هم‌سطح تو نیست، یکی دیگه پیدا کن.")

    # «سرم خشم» (attacker) and «سرم پوسته» (a real defender) are spent by this fight
    from game import serums

    touch_arena_activity(attacker)  # saved with attacker_fields below
    rage = serums.take(attacker, "rage", vs_cup=opponent.get("cup"))
    shell = serums.take(defender_user, "shell") if defender_user is not None else 1.0
    power_a = round(creature_power(attacker_creature, get_equipped_items(attacker_creature)) * rage) if rage > 1 else None
    # a bot fights with exactly the power its card showed (the stand-in creature built
    # from that number can be off by a few points of rounding)
    if opponent["is_fake"]:
        power_b = opponent["power"]
    else:
        power_b = round(creature_power(defender_creature, get_equipped_items(defender_creature)) * shell) if shell > 1 else None
    battle_res = resolve_battle(attacker_creature, defender_creature, power_a=power_a, power_b=power_b)
    winner = battle_res["winner"]
    log_text = battle_res["compact"]
    detail_log = battle_res["detail"]
    sa = battle_res["a"]
    sb = battle_res["b"]
    won = winner is attacker_creature

    attacker_power = creature_power(attacker_creature, get_equipped_items(attacker_creature))
    # in a group, this fight is cup-neutral (award_cup=False): no cup change, and the
    # arena shield is left untouched — group aggression uses its own group shield.
    # (a lost fight is judged by the power it was really fought with, «سرم خشم» included)
    fight_power = attacker_power if won else (power_a or attacker_power)
    delta = cup_delta(attacker, opponent["cup"], won, fight_power) if award_cup else 0

    # Only the ATTACKER loots, and only on a WIN: a winning attacker takes gold (and a
    # little دی‌ان‌ای) from the loser; a LOSING attacker loses nothing but cup. Cup always
    # moves (per award_cup) — that part is separate from the gold loot.
    loot = 0
    taken_from_defender = 0
    dna_win = 0
    taken_dna_from_defender = 0
    league_coins = 0
    league_dna = 0
    plundered_collector_gold = 0
    plundered_collector_dna = 0
    league = constants.league_for_cup(attacker.cup)
    if won:
        if defender_user is not None:
            # REAL defender -> 10% of current gold and دی‌ان‌ای, then the cup-scaled trim
            loot, dna_win = constants.arena_real_loot(
                attacker.cup, defender_user.coins, defender_user.dna_fragments,
            )

            taken_from_defender = loot
            taken_dna_from_defender = dna_win

            defender_user.coins -= taken_from_defender
            defender_user.dna_fragments -= taken_dna_from_defender

            # 50% plunder of uncollected resources in gold_collector and dna_lab (separate from the 10% main loot)
            from bio_lab.models import Building
            from game.buildings import lock_pending

            gold_bld = Building.objects.filter(owner=defender_user, building_type="gold_collector").first()
            if gold_bld and gold_bld.level > 0:
                lock_pending(gold_bld)
                p_gold = int(gold_bld.banked_pending or 0)
                if p_gold > 0:
                    plundered_collector_gold = p_gold // 2
                    gold_bld.banked_pending = float(p_gold - plundered_collector_gold)
                    gold_bld.save(update_fields=["banked_pending"])

            dna_bld = Building.objects.filter(owner=defender_user, building_type="dna_lab").first()
            if dna_bld and dna_bld.level > 0:
                lock_pending(dna_bld)
                p_dna = int(dna_bld.banked_pending or 0)
                if p_dna > 0:
                    plundered_collector_dna = p_dna // 2
                    dna_bld.banked_pending = float(p_dna - plundered_collector_dna)
                    dna_bld.save(update_fields=["banked_pending"])

            if plundered_collector_gold > 0 or plundered_collector_dna > 0:
                defender_user.plundered_alert_gold = (defender_user.plundered_alert_gold or 0) + plundered_collector_gold
                defender_user.plundered_alert_dna = (defender_user.plundered_alert_dna or 0) + plundered_collector_dna
        else:
            # BOT defender -> cup-scaled loot roll
            pre_gold = opponent.get("loot_gold")
            pre_dna = opponent.get("loot_dna")
            if pre_gold is not None and pre_dna is not None:
                loot, dna_win = int(pre_gold), int(pre_dna)
            else:
                loot, dna_win = constants.arena_loot_roll(attacker.cup)

        # «پرچم جنگ» (dungeon relic) + بوست اتحاد «غنیمت»: +10% each on top for the
        # attacker — the defender still loses only what was taken from them
        from game import alliance_boosts, relics

        banner = relics.mult(attacker, "war_banner") * alliance_boosts.mult(attacker, "loot")
        if banner > 1:
            loot, dna_win = round(loot * banner), round(dna_win * banner)
        attacker.coins += (loot + plundered_collector_gold)
        attacker.dna_fragments += (dna_win + plundered_collector_dna)
        # flat league bonus per WINNING raid (only in the real ranked arena)
        if award_cup:
            league_coins = league["coins"]
            league_dna = league["dna"]
            attacker.coins += league_coins
            attacker.dna_fragments += league_dna

    attacker_fields = ["coins", "dna_fragments", "last_arena_active_at"]
    if award_cup:
        attacker.cup = max(0, attacker.cup + delta)
        spend_shield_on_attack(attacker)
        attacker_fields += ["cup", "shield_until"]
    else:
        if is_shielded(attacker):
            spend_shield_on_attack(attacker)
            attacker_fields.append("shield_until")
    attacker.save(update_fields=attacker_fields)
    awarded_chest = None
    if won and award_cup:
        from game.arena_chests import award_chest_on_win
        awarded_chest = award_chest_on_win(attacker)

    if won:
        from game.ledger import record_gain

        gained_coins = loot + (league["coins"] if award_cup else 0)
        gained_dna = dna_win + (league["dna"] if award_cup else 0)
        record_gain(attacker, "arena", coins=gained_coins, dna=gained_dna)

    if defender_user is not None:
        defender_fields = ["coins", "dna_fragments", "plundered_alert_gold", "plundered_alert_dna"]
        if award_cup:
            defender_user.cup = max(0, defender_user.cup + (-delta if won else abs(delta)))
            defender_fields += ["cup"]
            # A lost defense gets the full grace. A successful one gets half, so the
            # winner is not queued for another raid in the same minute.
            shield_hours = constants.ARENA_SHIELD_HOURS if won else constants.ARENA_SHIELD_HOURS // 2
            defender_user.shield_until = timezone.now() + datetime.timedelta(hours=shield_hours)
            defender_fields.append("shield_until")
        defender_user.save(update_fields=defender_fields)
        _release_opponent(defender_user.id)

    # For a REAL defender we DM them the moment this returns (see the handler), so the
    # log is pre-marked notified here — the periodic catch-up job then leaves it alone.
    log = AttackLog.objects.create(
        attacker=attacker,
        attacker_label=lab_display(attacker)[:255],
        attacker_power=attacker_power,
        defender=defender_user,
        defender_label=(opponent["label"] or "")[:255],
        is_fake_defender=opponent["is_fake"],
        attacker_won=won,
        loot_gold=taken_from_defender if defender_user is not None else loot,
        loot_dna=taken_dna_from_defender if defender_user is not None else dna_win,
        cup_delta=delta,
        defender_notified=defender_user is not None,
    )

    lab_up = lab.award(attacker, "arena_win" if won else "arena_loss")

    return {
        "won": won,
        "lab_up": lab_up,
        "log_text": log_text,
        "detail_log": detail_log,
        "loot": loot,
        "dna": dna_win,
        "plundered_collector_gold": plundered_collector_gold,
        "plundered_collector_dna": plundered_collector_dna,
        "league_coins": league_coins,
        "league_dna": league_dna,
        "league_name": league["name"],
        "league_emoji": league["emoji"],
        "cup_delta": delta,
        "weak_loss": False,  # kept for API compat; cup losses are never skipped now
        "sa": sa,
        "sb": sb,
        "attacker_creature_name": sa["name"],
        "defender_creature_name": sb["name"],
        "attacker_element": sa["element"],
        "defender_element": sb["element"],
        "opponent_label": opponent["label"],
        "defense_note": defense_note,   # the defender changed since the card (game/defense.swap_note)
        "opponent_alliance": (defender_user.alliance.name if (defender_user and defender_user.alliance_id) else None),
        "new_cup": attacker.cup,
        "new_coins": attacker.coins,
        "new_dna": attacker.dna_fragments,
        "awarded_chest": awarded_chest,
        "slots_full": bool(won and award_cup and awarded_chest is None),
        # payload for the INSTANT defense DM (None defender_id = bot, no DM)
        "defense": None if defender_user is None else {
            "defender_id": defender_user.id,
            "notifications_on": (defender_user.notifications_on
                                 and "attacks" not in (defender_user.notify_off or "").split(",")),
            "log_id": log.id,
            "attacker_id": attacker.id,
            "attacker_name": lab_display(attacker),
            "attacker_alliance": attacker.alliance.name if attacker.alliance_id else None,
            "attacker_power": attacker_power,
            "attacker_won": won,
            "loot": taken_from_defender if defender_user is not None else loot,
            "loot_dna": taken_dna_from_defender if defender_user is not None else dna_win,
            "plundered_collector_gold": plundered_collector_gold,
            "plundered_collector_dna": plundered_collector_dna,
            "attacker_cup": attacker.cup,
            "defender_cup": defender_user.cup,
            "cup_change": (-delta if won else abs(delta)) if award_cup else 0,
            "defender_creature": sb["name"],
        },
    }


def _bot_creature(power: int, element: str | None = None) -> Creature:
    """Unsaved stand-in for a bot defender — `id` stays None, so it only ever feeds
    the combat math (game.equipment.get_equipped_items() short-circuits on pk=None)."""
    element = element or constants.random_element()
    share = base_share_for_rating(power)
    return Creature(
        name=constants.random_species_name(element),
        element=element,
        rarity="common",
        level=1,
        base_hp=share,
        base_atk=share,
        base_def=share,
        base_spd=share,
    )


def recent_attacks_received(user: User, limit: int = 5) -> list[AttackLog]:
    return list(
        AttackLog.objects.filter(defender=user)
        .select_related("attacker")
        .order_by("-created_at")[:limit]
    )


# Revenge (2026-10-31): only for an arena attack that BEAT your defence (a held defence cost you
# nothing, and «feeder» accounts attacked on purpose to be revenged for cups), never for a group
# «اتک», and at most REVENGE_DAILY_PER_ATTACKER times a day on the same player.
REVENGE_DAILY_PER_ATTACKER = 2


def _game_day_start() -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(timezone.localdate(), datetime.time.min))


def revenges_today(user: User, attacker_id: int) -> int:
    return AttackLog.objects.filter(defender=user, attacker_id=attacker_id, revenged_at__gte=_game_day_start()).count()


def assert_can_revenge(user: User, attacker_id: int) -> None:
    if revenges_today(user, attacker_id) >= REVENGE_DAILY_PER_ATTACKER:
        raise GameError(f"امروز {REVENGE_DAILY_PER_ATTACKER} بار از این بازیکن انتقام گرفتی؛ فردا دوباره می‌تونی.")


def revengeable_attacks(user: User, limit: int = 10) -> list[AttackLog]:
    """Arena attacks that beat the user's defence, not yet revenged, < 3 days old, from players
    the user hasn't already revenged on REVENGE_DAILY_PER_ATTACKER times today."""
    from django.db.models import Count

    deadline = timezone.now() - datetime.timedelta(days=3)
    capped = list(
        AttackLog.objects.filter(defender=user, revenged_at__gte=_game_day_start())
        .values("attacker_id").annotate(n=Count("id")).filter(n__gte=REVENGE_DAILY_PER_ATTACKER)
        .values_list("attacker_id", flat=True)
    )
    return list(
        AttackLog.objects.filter(
            defender=user,
            is_fake_defender=False,
            attacker__isnull=False,
            attacker_won=True,
            revenge_taken=False,
            from_group=False,
            created_at__gte=deadline,
        )
        .exclude(attacker_id__in=capped)
        .select_related("attacker")
        .order_by("-created_at")[:limit]
    )


def mark_revenge_taken(log_id: int, defender: User) -> AttackLog | None:
    """Atomically marks an AttackLog as revenged. Returns it if still open, None if already done
    (or not revengeable). GameError once the daily cap on that attacker is reached."""
    attacker_id = AttackLog.objects.filter(id=log_id, defender=defender).values_list("attacker_id", flat=True).first()
    if attacker_id:
        assert_can_revenge(defender, attacker_id)
    updated = AttackLog.objects.filter(
        id=log_id, defender=defender, revenge_taken=False, from_group=False, attacker_won=True
    ).update(revenge_taken=True, revenged_at=timezone.now())
    if not updated:
        return None
    return AttackLog.objects.select_related("attacker").get(id=log_id)


def top_by_cup(limit: int = 10) -> list[User]:
    return list(User.objects.filter(is_banned=False).order_by("-cup")[:limit])

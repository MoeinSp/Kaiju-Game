"""The group guardian («محافظ»).

A player guards ONE group at a time (owner, 2026-12-01: 27 players held 66 seats on prod).
Winning another group's seat moves them there and passes the old seat on; a seat that is
handed out automatically (an empty one, a resignation) skips everybody who guards another
group. A seat only stores the creature, so its owner is the guardian.

Every change of a seat goes through `_seat_change()`: one lock for all groups, taken before
any row, so two groups can't hand a seat to the same player at once. It must never run inside
a transaction that already holds user rows: the payout locks the group, then the user.
"""

from contextlib import contextmanager

from django.db import connection, transaction
from django.db.models import Count, Q

from bio_lab.models import Creature, Group, GroupEventLog, GroupMembership, User
from game import constants
from game.combat import resolve_duel_report
from game.creature import GameError


def _power(c: Creature, items: list | None = None) -> int:
    """The card's power: with its gear (fetched when not passed — sync code only)."""
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    return creature_power(c, get_equipped_items(c) if items is None else items)


def _power_key(members: list[Creature]):
    """A max() key ranking members by card power, with ONE gear query for all of them."""
    from game.equipment import equipped_items_map

    gear = equipped_items_map(members)
    return lambda c: _power(c, gear.get(c.id, []))


def salary_for(creature: Creature) -> tuple[int, int]:
    """The guardian's daily salary (coins, دی‌ان‌ای) for a creature of this power.

    Scales linearly with the creature's combat power against the game's ceiling
    (ARENA_BOT_MAX_POWER, a maxed mythic 5★): a maxed guardian earns the full
    100,000🪙 / 4,000🧬, a weaker one earns proportionally less down to a floor so
    the claim is always worth making."""
    power = _power(creature)
    frac = min(1.0, max(0.0, power / constants.ARENA_BOT_MAX_POWER))
    coins = max(constants.GUARDIAN_SALARY_MIN_COINS, round(constants.GUARDIAN_SALARY_MAX_COINS * frac))
    dna = max(constants.GUARDIAN_SALARY_MIN_DNA, round(constants.GUARDIAN_SALARY_MAX_DNA * frac))
    return coins, dna


_SEAT_LOCK = 72600118
ALREADY_GUARDIAN = "تو همین الان محافظ این گروهی!"


@contextmanager
def _seat_change():
    with transaction.atomic():
        if connection.vendor == "postgresql":   # (SQLite: one writer at a time anyway)
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [_SEAT_LOCK])
        yield


def _pass_seat(group: Group, members: list[Creature] | None = None, skip: set[int] = frozenset()) -> Creature | None:
    """Hand `group`'s seat to its strongest member who guards no other group (and isn't in
    `skip`), or empty it. Only inside `_seat_change()`."""
    from bio_lab.repository import group_member_creatures

    if members is None:
        members = group_member_creatures(group)
    pool = [c for c in members if c.owner_id not in skip]
    busy = set(
        Group.objects.filter(guardian_creature__owner_id__in={c.owner_id for c in pool})
        .exclude(id=group.id).values_list("guardian_creature__owner_id", flat=True)
    )
    pool = [c for c in pool if c.owner_id not in busy]
    group.guardian_creature = max(pool, key=_power_key(pool), default=None)
    group.save(update_fields=["guardian_creature"])
    return group.guardian_creature


def resign_guardian(group: Group, user: User, members: list[Creature]) -> bool:
    """The current guardian steps down. The seat passes to the strongest other member who
    guards no other group; if nobody qualifies, the seat empties.
    Returns True if the user was the guardian and has now stepped down."""
    with _seat_change():
        fresh = Group.objects.select_for_update().get(id=group.id)
        current = fresh.guardian_creature
        if current is None or current.owner_id != user.id:
            return False
        group.guardian_creature = _pass_seat(fresh, members, {user.id})
    return True


def get_guardian(group: Group) -> Creature | None:
    return group.guardian_creature


def ensure_guardian(group: Group, members: list[Creature]) -> Creature | None:
    """The group's guardian. An empty seat goes to the strongest active member who guards no
    other group; None when there is no such member."""
    current = get_guardian(group)
    if current is not None or not members:
        return current
    with _seat_change():
        fresh = Group.objects.select_for_update().get(id=group.id)
        group.guardian_creature = fresh.guardian_creature or _pass_seat(fresh, members)
    return group.guardian_creature


def _take_seat(group: Group, user: User, creature: Creature, seen_id: int | None) -> bool | None:
    """Seat `creature` if the seat is still as it was (`seen_id`: the creature just fought, None
    = empty). → whether the player left another group's seat, or None: the seat changed."""
    with _seat_change():
        fresh = Group.objects.select_for_update().get(id=group.id)
        if fresh.guardian_creature_id != seen_id:
            return None
        if not Creature.objects.filter(id=creature.id, owner_id=user.id).exists():
            raise GameError("این هیولا دیگه مال تو نیست.")
        fresh.guardian_creature = creature
        fresh.save(update_fields=["guardian_creature"])
        group.guardian_creature = creature
        old = list(Group.objects.select_for_update().filter(guardian_creature__owner_id=user.id)
                   .exclude(id=group.id).order_by("id"))
        for other in old:
            _pass_seat(other, skip={user.id})
    return bool(old)


def challenge_guardian(group: Group, challenger_user: User, challenger_creature: Creature) -> tuple[bool, dict | None, bool]:
    """→ (won, the duel's report, whether the winner left another group's seat). An empty seat
    is taken without a fight: the report is None."""
    for _ in range(3):   # somebody else took the seat during the duel: fight them instead
        guardian = Group.objects.select_related("guardian_creature").get(id=group.id).guardian_creature
        report = None
        if guardian is not None:
            if guardian.owner_id == challenger_user.id:
                raise GameError(ALREADY_GUARDIAN)
            report = resolve_duel_report(challenger_creature, guardian)
            if report["winner"].id != challenger_creature.id:
                return False, report, False
        moved = _take_seat(group, challenger_user, challenger_creature, guardian.id if guardian else None)
        if moved is not None:
            return True, report, moved
    raise GameError("محافظ گروه همین الان عوض شد. یه بار دیگه «تسخیر» بفرست.")


def release_seats_of(creature_id: int) -> None:
    """The creature is changing owner: its seats are passed on once that is saved, so nobody
    becomes a guardian by receiving a kaiju. Runs after the commit: the caller holds user rows."""
    def _release():
        with _seat_change():
            for group in (Group.objects.select_for_update().filter(guardian_creature_id=creature_id)
                          .order_by("id")):
                _pass_seat(group)

    transaction.on_commit(_release, robust=True)


def settle_extra_seats() -> int:
    """Leave every player one seat: the group they are still in (then the biggest one) stays,
    the others are passed on. Returns how many were. The old rule let a player hold several;
    under the new one this finds nothing."""
    with _seat_change():
        owners = list(
            Group.objects.filter(guardian_creature__isnull=False).values("guardian_creature__owner_id")
            .annotate(n=Count("id")).filter(n__gt=1).values_list("guardian_creature__owner_id", flat=True)
        )
        seats: dict[int, list[Group]] = {}
        for group in (Group.objects.select_for_update().filter(guardian_creature__owner_id__in=owners)
                      .order_by("id")):
            seats.setdefault(group.guardian_creature.owner_id, []).append(group)
        here = set(GroupMembership.objects.filter(user_id__in=owners, left_at__isnull=True)
                   .values_list("group_id", "user_id"))
        size = dict(
            Group.objects.filter(id__in=[g.id for gs in seats.values() for g in gs])
            .annotate(n=Count("groupmembership", filter=Q(groupmembership__left_at__isnull=True)))
            .values_list("id", "n")
        )
        extra = []
        for owner_id, groups in seats.items():
            groups.sort(key=lambda g: ((g.id, owner_id) in here, size.get(g.id, 0)), reverse=True)
            extra += [(owner_id, g) for g in groups[1:]]
        for owner_id, group in extra:
            _pass_seat(group, skip={owner_id})
    return len(extra)


@transaction.atomic
def _payout_single_group(group_id: int, today: str) -> dict | None:
    group = Group.objects.select_for_update().filter(id=group_id).first()
    if group is None:
        return None

    # Check if this group already got guardian_payout today
    if GroupEventLog.objects.filter(group=group, event_key="guardian_payout", day=today).exists():
        return None

    guardian = group.guardian_creature
    if guardian is None:
        GroupEventLog.objects.create(group=group, event_key="guardian_payout", day=today)
        return None

    owner = User.objects.select_for_update().filter(id=guardian.owner_id).first()
    if owner is None:
        GroupEventLog.objects.create(group=group, event_key="guardian_payout", day=today)
        return None

    from game.daily import consume_daily
    coins, dna = salary_for(guardian)
    paid = False
    try:
        consume_daily(owner, "guardian_stipend")
        owner.coins += coins
        owner.dna_fragments += dna
        owner.save(update_fields=["coins", "dna_fragments"])
        from game.ledger import record_gain
        record_gain(owner, "salary", coins=coins, dna=dna)
        paid = True
    except GameError:
        paid = False
        coins, dna = 0, 0

    GroupEventLog.objects.create(group=group, event_key="guardian_payout", day=today)
    return {
        "group_id": group.id,
        "group_title": group.title,
        "user": owner,
        "creature": guardian,
        "coins": coins,
        "dna": dna,
        "paid": paid,
    }


def process_daily_guardian_payouts() -> list[dict]:
    """Process daily 18:00 payouts for all active groups' guardians.

    Each group pays out once per day (tracked via GroupEventLog).
    Each user can only receive guardian salary once per day globally across all groups (tracked via DailyActionLog / guardian_stipend).
    """
    from game.daily import today_str

    today = today_str()
    settle_extra_seats()
    group_ids = list(
        Group.objects.filter(guardian_creature__isnull=False).values_list("id", flat=True)
    )
    results = []
    for gid in group_ids:
        try:
            res = _payout_single_group(gid, today)
            if res:
                results.append(res)
        except Exception:
            continue
    return results

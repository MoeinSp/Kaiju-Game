"""The group guardian («محافظ»).

There is ONE way to become the guardian: «تسخیر» (owner 2026-12-29: «روند انتخابش مشخص نیست»). An empty
seat goes to the first who sends it, without a fight; a taken one to whoever beats the guardian. Until then
the strongest member was seated silently whenever somebody merely looked, while the texts promised the
empty seat to the first «تسخیر».

A player guards ONE group at a time (owner, 2026-12-01: 27 players held 66 seats on prod). The seat
empties when its guardian resigns, takes another group's seat, leaves the group or gives the kaiju away.
A seat only stores the creature, so its owner is the guardian.

Every change of a seat goes through `_seat_change()`: one lock for all groups, taken before
any row, so two groups can't hand a seat to the same player at once. It must never run inside
a transaction that already holds user rows: the payout locks the group, then the user.
"""

from contextlib import contextmanager

from django.db import connection, transaction
from django.db.models import Count, F, Q

from bio_lab.models import Creature, Group, GroupEventLog, GroupMembership, User
from game import constants
from game.combat import resolve_duel_report
from game.creature import GameError


def _power(c: Creature, items: list | None = None) -> int:
    """The card's power: with its gear (fetched when not passed — sync code only)."""
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    return creature_power(c, get_equipped_items(c) if items is None else items)


def salary_for(creature: Creature) -> tuple[int, int]:
    """The guardian's daily salary (coins, دی‌ان‌ای) for a creature of this power.

    Follows the guardian's own power (game/rewards.py, «guardian») down to a floor, so the seat is
    always worth holding."""
    from game.rewards import Calc

    calc = Calc(_power(creature))
    return (max(constants.GUARDIAN_SALARY_MIN_COINS, calc.gold("guardian")),
            max(constants.GUARDIAN_SALARY_MIN_DNA, calc.dna("guardian")))


_SEAT_LOCK = 72600118
ALREADY_GUARDIAN = "تو همین الان محافظ این گروهی!"


@contextmanager
def _seat_change():
    with transaction.atomic():
        if connection.vendor == "postgresql":   # (SQLite: one writer at a time anyway)
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [_SEAT_LOCK])
        yield


def _empty(group: Group) -> None:
    """Nobody guards `group` any more. Only inside `_seat_change()`."""
    group.guardian_creature = None
    group.save(update_fields=["guardian_creature"])


def leave_seat(group_id: int, user_id: int) -> bool:
    """The guardian resigns or left the group: the seat empties. → whether they were the guardian."""
    with _seat_change():
        group = Group.objects.select_for_update().filter(id=group_id, guardian_creature__owner_id=user_id).first()
        if group is None:
            return False
        _empty(group)
    return True


def get_guardian(group: Group) -> Creature | None:
    return group.guardian_creature


def _take_seat(group: Group, user: User, creature: Creature, seen_id: int | None) -> list[int] | None:
    """Seat `creature` if the seat is still as it was (`seen_id`: the creature just fought, None
    = empty). → the groups whose seat the player left for this one, or None: the seat changed."""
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
            _empty(other)
    return [other.id for other in old]


def challenge_guardian(group: Group, challenger_user: User, challenger_creature: Creature) -> tuple[bool, dict | None, list[int]]:
    """→ (won, the duel's report, the groups whose seat the winner left). An empty seat
    is taken without a fight: the report is None."""
    for _ in range(3):   # somebody else took the seat during the duel: fight them instead
        guardian = Group.objects.select_related("guardian_creature").get(id=group.id).guardian_creature
        report = None
        if guardian is not None:
            if guardian.owner_id == challenger_user.id:
                raise GameError(ALREADY_GUARDIAN)
            report = resolve_duel_report(challenger_creature, guardian)
            if report["winner"].id != challenger_creature.id:
                return False, report, []
        moved = _take_seat(group, challenger_user, challenger_creature, guardian.id if guardian else None)
        if moved is not None:
            return True, report, moved
    raise GameError("محافظ گروه همین الان عوض شد. یه بار دیگه «تسخیر» بفرست.")


def release_seats_of(creature_id: int) -> None:
    """The creature is changing owner: its seats empty once that is saved, so nobody
    becomes a guardian by receiving a kaiju. Runs after the commit: the caller holds user rows."""
    def _release():
        with _seat_change():
            for group in (Group.objects.select_for_update().filter(guardian_creature_id=creature_id)
                          .order_by("id")):
                _empty(group)

    transaction.on_commit(_release, robust=True)


def settle_extra_seats() -> int:
    """Leave every player one seat: the group they are still in (then the biggest one) stays,
    the others empty. Returns how many did. The old rule let a player hold several;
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
            extra += groups[1:]
        for group in extra:
            _empty(group)
    return len(extra)


def settle_departed_seats() -> int:
    """Empty the seats whose guardian is known to have left the group (on prod 42 of 162 on 2026-12-29).
    Returns how many."""
    gone = set(GroupMembership.objects.filter(left_at__isnull=False, group__guardian_creature__owner_id=F("user_id"))
               .values_list("group_id", "user_id"))
    return sum(leave_seat(group_id, user_id) for group_id, user_id in sorted(gone))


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
    settle_departed_seats()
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

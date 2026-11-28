from django.db import transaction

from bio_lab.models import Creature, Group, GroupEventLog, User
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


def resign_guardian(group: Group, user: User, members: list[Creature]) -> bool:
    """The current guardian steps down. The seat passes to the strongest member
    creature NOT owned by the resigning player (so they actually leave rather than
    instantly re-crowning themselves); if nobody else qualifies, the seat empties.
    Returns True if the user was the guardian and has now stepped down."""
    current = get_guardian(group)
    if current is None or current.owner_id != user.id:
        return False
    others = [c for c in members if c.owner_id != user.id]
    successor = max(others, key=_power_key(others), default=None)
    group.guardian_creature = successor
    group.save(update_fields=["guardian_creature"])
    return True


def get_guardian(group: Group) -> Creature | None:
    return group.guardian_creature


def ensure_guardian(group: Group, members: list[Creature]) -> Creature | None:
    """Returns the group's guardian, auto-crowning the strongest active member if none is set yet."""
    current = get_guardian(group)
    if current is not None:
        return current
    if not members:
        return None
    top = max(members, key=_power_key(members))
    group.guardian_creature = top
    group.save(update_fields=["guardian_creature"])
    return top


def challenge_guardian(group: Group, challenger_user: User, challenger_creature: Creature) -> tuple[bool, str]:
    guardian = get_guardian(group)
    if guardian is None:
        raise GameError("این گروه هنوز محافظی نداره. اول «محافظ» رو بفرست.")
    if guardian.owner_id == challenger_user.id:
        raise GameError("تو خودت همین الان محافظ گروهی!")

    report = resolve_duel_report(challenger_creature, guardian)
    won = report["winner"].id == challenger_creature.id
    if won:
        group.guardian_creature = challenger_creature
        group.save(update_fields=["guardian_creature"])
    return won, report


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

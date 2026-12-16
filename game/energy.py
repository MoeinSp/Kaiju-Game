import datetime

from django.utils import timezone

from bio_lab.models import User
from game import constants
from game.creature import GameError


class EnergyError(GameError):
    """Raised specifically when an action can't run for lack of energy, so callers can
    tell it apart from other GameErrors and offer the diamond-refill button."""


def get_max_energy(user: User) -> int:
    """Subscribers get MAX_ENERGY_SUBSCRIBER; everyone else MAX_ENERGY."""
    from game import alliance_boosts, relics
    from game.subscription import is_subscription_active

    base = constants.MAX_ENERGY_SUBSCRIBER if is_subscription_active(user) else constants.MAX_ENERGY
    # «سنگ قلب» (dungeon relic) + «سقف انرژی» alliance boost
    return base + relics.bonus(user, "heart_stone") + alliance_boosts.bonus(user, "energy_cap")


def get_energy_regen_interval_seconds(user: User) -> float:
    """Computes seconds per energy point tick.
    Normal: base (constants.ENERGY_REGEN_MINUTES * 60)
    Silver: +10% faster regen (interval / 1.10)
    Gold: +20% faster regen (interval / 1.20)
    Alliance boost «بازیابی انرژی»: another /1.10 on top.
    """
    from game import alliance_boosts
    from game.subscription import get_subscription_tier

    base_sec = float(constants.ENERGY_REGEN_MINUTES * 60)
    tier = get_subscription_tier(user)
    if tier == "gold":
        interval = base_sec / 1.20  # 20% faster regen rate
    elif tier == "silver":
        interval = base_sec / 1.10  # 10% faster regen rate
    else:
        interval = base_sec
    return interval / alliance_boosts.regen_divisor(user)


def refill_cost_for_amount(needed: int) -> int:
    """Base diamonds to top up `needed` missing energy points (before daily escalate).

    Uses the *real* fill amount (max − current), so gold-sub / relic / alliance
    caps that raise the bar also raise the price when the gap crosses 40.
    ≤40 → 30💎, >40 → 50💎.
    """
    if needed > constants.ENERGY_REFILL_HIGH_THRESHOLD:
        return constants.ENERGY_REFILL_COST_HIGH
    return constants.ENERGY_REFILL_COST_MID


# Dedicated daily counter for progressive diamond pricing — NOT `energy_refill`.
# `energy_refill` has been logged for anti-cheat reports for a long time; reusing it
# made anyone who had already topped up today jump to ×2^N the moment escalate shipped.
REFILL_ESCALATE_ACTION = "enr_escalate"
# Absolute diamond ceiling after doubling (30 → 60 → 120 → 200 → 200 …).
REFILL_ESCALATE_COST_CAP = 200


def energy_refills_today(user: User) -> int:
    """How many diamond energy refills this player already did today (pricing counter)."""
    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    row = DailyActionLog.objects.filter(
        user_id=user.id, action=REFILL_ESCALATE_ACTION, day=today_str(),
    ).only("count").first()
    return max(0, int(row.count)) if row is not None else 0


def refill_escalate_mult(user: User) -> int:
    """Each successful refill today doubles the next quote for THIS user: 1, 2, 4, …"""
    n = energy_refills_today(user)
    return 1 << min(n, 10)


def apply_refill_escalate(base_cost: int, mult: int) -> int:
    raw = max(0, int(base_cost)) * max(1, int(mult))
    return min(REFILL_ESCALATE_COST_CAP, raw)


def refill_escalate_hint(mult: int) -> str:
    """Empty on the first buy of the day; explanation only once the price has doubled.

    Plain text (no HTML) — bot/mini wrap it themselves. Keep this off group-public
    cards so other players don't think *their* price moved.
    """
    if int(mult) <= 1:
        return ""
    return (
        f"هزینه شارژ الماس فقط برای خودت هر بار تو امروز دوبرابر می‌شه "
        f"(الان ×{int(mult)}، سقف {REFILL_ESCALATE_COST_CAP} الماس)."
    )


def refill_quote(user: User) -> dict:
    """Sync energy and quote a refill using the player's real max (sub/boost/relic).

    Also quotes a «half tank» option (gold sub only): fill up to half of max_energy
    (capped by what's missing). Full and half share the same daily escalate counter.
    """
    from game.subscription import get_subscription_tier

    sync_energy(user)
    max_en = get_max_energy(user)
    needed = max(0, max_en - user.energy)
    half_chunk = max(1, (max_en + 1) // 2)
    half_amount = min(needed, half_chunk) if needed else 0
    gold = get_subscription_tier(user) == "gold"
    mult = refill_escalate_mult(user)
    base_full = refill_cost_for_amount(needed) if needed else 0
    base_half = refill_cost_for_amount(half_amount) if (gold and half_amount) else 0
    return {
        "energy": user.energy,
        "max_energy": max_en,
        "needed": needed,
        "cost": apply_refill_escalate(base_full, mult) if needed else 0,
        "base_cost": base_full,
        "half_amount": half_amount if gold else 0,
        "half_cost": apply_refill_escalate(base_half, mult) if (gold and half_amount) else 0,
        "base_half_cost": base_half,
        "gold": gold,
        "escalate_mult": mult,
        "show_escalate": mult > 1,
        "escalate_hint": refill_escalate_hint(mult),
    }


def _synced_energy_and_anchor(user: User) -> tuple[int, datetime.datetime]:
    """Computes energy regenerated since energy_updated_at without mutating `user`."""
    max_en = get_max_energy(user)
    if user.energy >= max_en:
        return max_en, user.energy_updated_at

    elapsed_seconds = (timezone.now() - user.energy_updated_at).total_seconds()
    interval_sec = get_energy_regen_interval_seconds(user)
    ticks = int(elapsed_seconds // interval_sec)
    if ticks <= 0:
        return user.energy, user.energy_updated_at

    new_energy = min(max_en, user.energy + ticks)
    if new_energy >= max_en:
        return max_en, timezone.now()

    # advance the anchor by exactly the ticks consumed, so partial progress toward
    # the next point isn't lost
    new_anchor = user.energy_updated_at + datetime.timedelta(
        seconds=ticks * interval_sec
    )
    return new_energy, new_anchor


def sync_energy(user: User) -> int:
    """Applies any regenerated energy onto `user` in place. Caller must still .save() it
    if the caller doesn't otherwise save `user` afterward. Returns the current energy."""
    current, anchor = _synced_energy_and_anchor(user)
    if current != user.energy:
        user.energy = current
        user.energy_updated_at = anchor
    return current


def minutes_until_next_point(user: User) -> int:
    sec = seconds_until_next_point(user)
    return max(1, round(sec / 60))


def seconds_until_next_point(user: User) -> int:
    """Seconds until the next energy point regenerates (0 when full) — like
    minutes_until_next_point but precise, for a MM:SS countdown."""
    max_en = get_max_energy(user)
    if user.energy >= max_en:
        return 0
    elapsed_seconds = (timezone.now() - user.energy_updated_at).total_seconds()
    interval_sec = get_energy_regen_interval_seconds(user)
    remaining = interval_sec - (elapsed_seconds % interval_sec)
    return max(1, int(remaining))


def spend_energy(user: User, amount: int, action_label: str) -> None:
    """Raises GameError if not enough energy. Otherwise deducts it. Caller must .save() `user`."""
    sync_energy(user)
    max_en = get_max_energy(user)
    if user.energy < amount:
        raise EnergyError(
            f"⚡ انرژیت برای {action_label} کافی نیست ({user.energy}/{max_en}). "
            f"تا انرژی بعدی حدود {minutes_until_next_point(user)} دقیقه مونده."
        )
    # When spending from a FULL bar, restart the regen clock NOW. At max, sync leaves
    # energy_updated_at on its old (possibly hours-stale) value; without this reset the
    # next read would regenerate the point we're about to spend — the "اولین اتک/شکار
    # انرژی کم نمی‌کنه" bug (the first action from full looked free).
    if user.energy >= max_en:
        user.energy_updated_at = timezone.now()
    user.energy -= amount


def refill_energy(user: User, *, half: bool = False) -> dict:
    """Pay diamonds to restore energy. ``half=True`` (gold sub only) fills up to
    half of max_energy (capped by the deficit). Returns cost/energy/needed/filled."""
    from django.db import transaction
    from game.subscription import get_subscription_tier

    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        sync_energy(user)
        max_en = get_max_energy(user)
        needed = max_en - user.energy
        if needed <= 0:
            raise GameError("انرژیت پره، نیازی به شارژ نیست.")
        if half:
            if get_subscription_tier(user) != "gold":
                raise GameError("شارژ نصف انرژی فقط برای اشتراک طلایی فعاله.")
            filled = min(needed, max(1, (max_en + 1) // 2))
        else:
            filled = needed
        mult = refill_escalate_mult(user)
        base = refill_cost_for_amount(filled)
        cost = apply_refill_escalate(base, mult)
        if user.diamonds < cost:
            raise GameError(
                f"الماس کافی نداری! شارژ {filled} انرژی {cost} الماس می‌خواد."
            )
        user.diamonds -= cost
        user.energy = min(max_en, user.energy + filled)
        user.energy_updated_at = timezone.now()
        user.save(update_fields=["diamonds", "energy", "energy_updated_at"])
        from game.daily import record_action

        record_action(user, "energy_refill")   # anti-cheat / report metric (legacy key)
        record_action(user, REFILL_ESCALATE_ACTION)  # per-player progressive price counter
    return {
        "cost": cost,
        "base_cost": base,
        "escalate_mult": mult,
        "energy": user.energy,
        "needed": needed,
        "filled": filled,
        "half": half,
    }


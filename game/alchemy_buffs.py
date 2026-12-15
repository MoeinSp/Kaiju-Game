"""Short personal buffs granted by «کیمیاگری» (game/alchemy.py).

Timed buffs expire lazily (no cron). Charge buffs decrement on consume.
Keys are stable strings used by callers (hunt/arena/fusion/buildings).
"""

from __future__ import annotations

import datetime

from django.db import transaction
from django.utils import timezone

from bio_lab.models import AlchemyBuff, User

# key → (label, default_hours, default_charges). hours=0 → charge-only; charges=0 → timed-only.
BUFF_DEFS = {
    "mine_prod": ("تولید معدن ×۱٫۵", 12, 0),
    "hunt_loot": ("لوت شکار ×۱٫۲۵", 8, 0),
    "free_hunt": ("یک شکار رایگان (بدون انرژی)", 0, 1),
    "arena_no_shield_cost": ("یک حمله آرنا بدون هزینهٔ سپر", 0, 1),
    "fusion_free": ("یک فیوژن رایگان (بدون طلا)", 0, 1),
}


def grant(user: User, key: str, *, hours: int | None = None, charges: int | None = None) -> AlchemyBuff:
    if key not in BUFF_DEFS:
        raise ValueError(f"unknown alchemy buff: {key}")
    label, def_h, def_c = BUFF_DEFS[key]
    h = def_h if hours is None else int(hours)
    c = def_c if charges is None else int(charges)
    now = timezone.now()
    expires = now + datetime.timedelta(hours=h) if h > 0 else None
    row, created = AlchemyBuff.objects.get_or_create(
        user=user, key=key,
        defaults={"expires_at": expires, "charges": max(0, c)},
    )
    if not created:
        if expires is not None:
            base = row.expires_at if row.expires_at and row.expires_at > now else now
            row.expires_at = base + datetime.timedelta(hours=h)
        if c > 0:
            row.charges = max(0, int(row.charges or 0)) + c
        row.save(update_fields=["expires_at", "charges"])
    return row


def active(user: User, key: str) -> AlchemyBuff | None:
    row = AlchemyBuff.objects.filter(user=user, key=key).first()
    if row is None:
        return None
    now = timezone.now()
    timed_ok = row.expires_at is not None and row.expires_at > now
    charge_ok = int(row.charges or 0) > 0
    if timed_ok or charge_ok:
        return row
    return None


def mult(user: User, key: str, default: float = 1.0) -> float:
    """Production / loot multipliers for timed buffs."""
    if active(user, key) is None:
        return default
    if key == "mine_prod":
        return 1.5
    if key == "hunt_loot":
        return 1.25
    return default


@transaction.atomic
def consume_charge(user: User, key: str) -> bool:
    """Spend one charge if available. Returns True when a charge was used."""
    row = AlchemyBuff.objects.select_for_update().filter(user_id=user.id, key=key).first()
    if row is None or int(row.charges or 0) <= 0:
        return False
    row.charges -= 1
    if row.charges <= 0 and (row.expires_at is None or row.expires_at <= timezone.now()):
        row.delete()
    else:
        row.save(update_fields=["charges"])
    return True


def label(key: str) -> str:
    return BUFF_DEFS.get(key, (key, 0, 0))[0]


def snapshot(user: User) -> list[dict]:
    now = timezone.now()
    out = []
    for row in AlchemyBuff.objects.filter(user=user):
        timed_ok = row.expires_at is not None and row.expires_at > now
        charges = int(row.charges or 0)
        if not timed_ok and charges <= 0:
            continue
        out.append({
            "key": row.key,
            "label": label(row.key),
            "expires_at": row.expires_at if timed_ok else None,
            "charges": charges,
        })
    return out

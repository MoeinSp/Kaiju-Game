"""Real-money store credit (toman) — not in-game gold.

Filled by the player for «احضار انحصاری» (game/skin_wheel.py), or when a Zibal payment verifies but
cannot fulfill the open order (track mismatch after a second checkout, amount mismatch, …).
Spendable only on in-bot purchases; no cash-out.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import F

from bio_lab.models import StoreCreditLedger, User
from game.creature import GameError

MAX_BALANCE = 1_000_000_000   # a typing guard for the owner's own charges


def balance(user: User) -> int:
    return max(0, int(getattr(user, "store_credit_toman", 0) or 0))


@transaction.atomic
def credit_from_zibal(
    user: User | int,
    amount_toman: int,
    *,
    track_id: int,
    req_id: int | None = None,
) -> dict:
    """Credit orphan/mismatched Zibal payment. Idempotent on ``track_id``.

    Returns ``{"ok": True, "credited": bool, "balance": int, "amount": int}``.
    ``credited=False`` means this track was already ledgered (safe no-op).
    """
    amount = int(amount_toman)
    if amount <= 0:
        raise GameError("مبلغ اعتبار نامعتبر است.")
    tid = int(track_id)
    uid = int(user.id if isinstance(user, User) else user)
    locked = User.objects.select_for_update().filter(id=uid).first()
    if locked is None:
        raise GameError("کاربر پیدا نشد.")
    # Unique track_id: use a savepoint so a duplicate does not poison the outer txn
    # (SQLite/Postgres both need this after IntegrityError).
    try:
        with transaction.atomic():
            StoreCreditLedger.objects.create(
                user_id=uid,
                amount_toman=amount,
                reason="zibal_orphan",
                zibal_track_id=tid,
                purchase_request_id=req_id,
            )
    except IntegrityError:
        locked.refresh_from_db(fields=["store_credit_toman"])
        return {
            "ok": True,
            "credited": False,
            "balance": balance(locked),
            "amount": amount,
        }
    User.objects.filter(id=uid).update(store_credit_toman=F("store_credit_toman") + amount)
    locked.refresh_from_db(fields=["store_credit_toman"])
    return {
        "ok": True,
        "credited": True,
        "balance": balance(locked),
        "amount": amount,
    }


@transaction.atomic
def spend_credit(user: User | int, amount_toman: int, *, req_id: int | None = None, reason: str = "purchase_spend") -> int:
    """Debit store credit. Raises GameError if balance is insufficient.
    Returns the new balance.
    """
    amount = int(amount_toman)
    if amount <= 0:
        raise GameError("مبلغ کسر اعتبار نامعتبر است.")
    uid = int(user.id if isinstance(user, User) else user)
    locked = User.objects.select_for_update().filter(id=uid).first()
    if locked is None:
        raise GameError("کاربر پیدا نشد.")
    have = balance(locked)
    if have < amount:
        raise GameError(
            f"کیف پولت کافی نیست (موجودی {have:,} تومان، نیاز {amount:,})."
        )
    StoreCreditLedger.objects.create(
        user_id=uid,
        amount_toman=-amount,
        reason=reason,
        zibal_track_id=None,
        purchase_request_id=req_id,
    )
    User.objects.filter(id=uid).update(store_credit_toman=F("store_credit_toman") - amount)
    locked.refresh_from_db(fields=["store_credit_toman"])
    return balance(locked)


@transaction.atomic
def admin_adjust(user: User, delta_toman: int) -> int:
    """The owner adds to (or, negative, takes from) a player's wallet. Returns the new balance."""
    locked = User.objects.select_for_update().get(id=user.id)
    have, delta = balance(locked), int(delta_toman)
    if have + delta < 0:
        raise GameError(f"موجودی کیف پولش فقط {have:,} تومانه.")
    if have + delta > MAX_BALANCE:
        raise GameError(f"موجودی کیف پول نمی‌تونه از {MAX_BALANCE:,} تومان بیشتر بشه.")
    StoreCreditLedger.objects.create(user_id=user.id, amount_toman=delta, reason="admin_adjust")
    User.objects.filter(id=user.id).update(store_credit_toman=have + delta)
    user.store_credit_toman = have + delta
    return have + delta


@transaction.atomic
def topup(user_id: int, amount_toman: int, req_id: int) -> None:
    """A paid «شارژ کیف پول» order (called once, inside purchase.approve)."""
    StoreCreditLedger.objects.create(user_id=user_id, amount_toman=amount_toman, reason="topup", purchase_request_id=req_id)
    User.objects.filter(id=user_id).update(store_credit_toman=F("store_credit_toman") + amount_toman)

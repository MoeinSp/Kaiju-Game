"""Move a whole game account from one Telegram id to another.

Two paths:
1. Admin direct rebind (``transfer_account``) — rare, when both ids are known.
2. One-shot transfer token (``create_token`` / ``redeem_token``) — the sell /
   delete-Telegram flow: admin mints a code with an expiry, buyer opens
   ``t.me/<bot>?start=axfer_<code>`` and claims it onto their new Telegram id.

The Telegram user id IS the primary key of ``bio_lab.User``, so a transfer is a
copy + FK-repoint + delete — not an in-place PK rename (Postgres FKs are
NO ACTION on UPDATE of the referenced key).
"""

from __future__ import annotations

import logging
import re
import secrets
import string
from datetime import timedelta

from django.apps import apps
from django.db import IntegrityError, transaction
from django.db.models import ForeignKey, OneToOneField, Q
from django.utils import timezone

from bio_lab.models import (
    AccountTransferToken,
    Building,
    Creature,
    Equipment,
    ForgeMaterials,
    User,
)
from game.creature import GameError

log = logging.getLogger(__name__)

# Plain integer columns that store a telegram id without a Django FK.
# Dest leftovers survive User.delete() (no CASCADE) — always clear to_id first.
_RAW_USER_ID_MODELS = (
    ("bio_lab", "ActivityHour", "user_id"),
    ("bio_lab", "MiniAppError", "user_id"),
    ("bio_lab", "MiniAppProbe", "user_id"),
)

# Admin-facing TTL presets (hours). Labels are Persian for the button UI.
TOKEN_TTL_CHOICES: tuple[tuple[int, str], ...] = (
    (1, "۱ ساعت"),
    (6, "۶ ساعت"),
    (24, "۲۴ ساعت"),
    (48, "۴۸ ساعت"),
    (168, "۷ روز"),
)
TOKEN_CODE_LEN = 12
TOKEN_ALPHABET = string.ascii_uppercase + string.digits
# Deep-link /start payload prefix (Telegram start param ≤ 64 chars).
TOKEN_PAYLOAD_PREFIX = "axfer_"
# Source may mint / move at most once per this window; new accounts wait the same.
ACCOUNT_TRANSFER_COOLDOWN = timedelta(days=7)


def _fmt_remain(seconds: int) -> str:
    s = max(0, int(seconds))
    days, rem = divmod(s, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f"{days} روز")
    if hours:
        parts.append(f"{hours} ساعت")
    if minutes or not parts:
        parts.append(f"{minutes} دقیقه")
    return " و ".join(parts)


def _source_blocked_until(src: User, *, now=None):
    """When this account may next be a transfer source, or None if allowed now.

    Combines the new-account age gate and the post-transfer / post-mint cooldown.
    Does not explain *why* — callers only show the remaining timer.
    """
    now = now or timezone.now()
    ready = src.account_transfer_ready_at
    created = src.created_at or now
    until = created + ACCOUNT_TRANSFER_COOLDOWN
    if until > now:
        from game.purchase import is_buyer

        if is_buyer(src):   # the age gate is for throwaway accounts; the cooldown below stays
            until = now
    if ready is not None and ready > until:
        until = ready
    if until <= now:
        return None
    return until


def _raise_transfer_wait(until) -> None:
    remain = _fmt_remain(int((until - timezone.now()).total_seconds()))
    raise GameError(
        f"⏳ الان نمی‌تونی اکانت رو جابه‌جا کنی.\n"
        f"⏱ <b>{remain}</b> دیگه دوباره امتحان کن."
    )


def _assert_source_ready(src: User) -> None:
    """Raise GameError with remaining time only — never advertise the weekly rule."""
    until = _source_blocked_until(src)
    if until is not None:
        _raise_transfer_wait(until)


def _assert_can_mint(src: User) -> None:
    """At most one token mint per week per account (after age/cooldown already passed)."""
    now = timezone.now()
    last = (
        AccountTransferToken.objects
        .filter(source_id_snapshot=int(src.id))
        .order_by("-created_at")
        .first()
    )
    if last is None:
        return
    mint_until = last.created_at + ACCOUNT_TRANSFER_COOLDOWN
    if mint_until > now:
        _raise_transfer_wait(mint_until)


def _mark_source_cooldown(user: User, *, now=None) -> None:
    now = now or timezone.now()
    user.account_transfer_ready_at = now + ACCOUNT_TRANSFER_COOLDOWN
    user.save(update_fields=["account_transfer_ready_at"])


def _copy_user_row(src: User, new_id: int) -> User:
    """Insert a clone of ``src`` under ``new_id`` (all scalar fields).

    Never copies ``is_admin`` — panel privilege is not transferable by sale.
    ``created_at`` / ``started_at`` are restored after insert because Django's
    ``auto_now_add`` would otherwise stamp "now" and fake a brand-new account.
    """
    data = {}
    for field in src._meta.concrete_fields:
        if field.name == "id" or field.primary_key:
            continue
        data[field.attname] = getattr(src, field.attname)
    data["is_admin"] = False
    created_at = data.get("created_at")
    started_at = data.get("started_at")
    dst = User(id=int(new_id), **data)
    dst.save(force_insert=True)
    stamp = {}
    if created_at is not None:
        stamp["created_at"] = created_at
    if started_at is not None:
        stamp["started_at"] = started_at
    if stamp:
        User.objects.filter(id=int(new_id)).update(**stamp)
        for key, val in stamp.items():
            setattr(dst, key, val)
    return dst


def _assert_transfer_allowed(from_id: int, to_id: int, src: User, dst: User | None) -> None:
    """Hard blocks that no typed confirm can override.

    The owner's *game account* may be the source (sell / new Telegram) — blocking
    ``from_id == owner`` broke the continue button on real handoffs. What we never
    allow is wiping the owner's Telegram id as the *destination*, or moving a
    panel-admin bit onto a buyer (``is_admin`` is stripped on copy too).
    """
    from config import OWNER_TELEGRAM_ID

    owner = int(OWNER_TELEGRAM_ID) if OWNER_TELEGRAM_ID else 0
    # to_id<=0 is used by create_token (source-only check — no destination yet).
    if owner and to_id > 0 and to_id == owner:
        raise GameError("تلگرام سازنده به‌عنوان مقصد قبول نمی‌شه.")
    if src.is_banned:
        raise GameError("اکانت مبدأ بن شده — اول بن رو بردار، بعد انتقال بده.")
    # Owner telegram may carry is_admin for convenience — still transferable as source.
    if src.is_admin and (not owner or from_id != owner):
        raise GameError("اکانت ادمین قابل انتقال نیست.")
    if dst is not None and dst.is_banned:
        raise GameError(
            "تلگرام مقصد بن شده. انتقال روش بن رو پاک می‌کرد — اول آنبن کن."
        )
    if dst is not None and dst.is_admin:
        raise GameError("مقصد ادمین پنله — انتقال روش اجازه نداره.")
    # Age + post-transfer cooldown. Mint cadence is checked only in create_token
    # so an already-issued token can still be redeemed this week.
    _assert_source_ready(src)


def _user_fk_targets() -> list[tuple[type, str]]:
    """Every (model, attname) whose column references bio_lab.User.

    ``AccountTransferToken.source`` is skipped on purpose: the audit row must
    keep ``source_id_snapshot`` and drop the live FK (SET_NULL), not follow the
    buyer after a redeem.
    """
    out: list[tuple[type, str]] = []
    for model in apps.get_models():
        if model is User or model is AccountTransferToken:
            continue
        for field in model._meta.local_fields:
            if not isinstance(field, (ForeignKey, OneToOneField)):
                continue
            if field.related_model is not User:
                continue
            out.append((model, field.attname))
    return out


# Typed confirm for overwriting a destination that already has progress.
# Includes the destination telegram id so a mis-click can't wipe the wrong account.
# No ZWNJ — «پاک‌کن» looks identical to «پاککن» on screen, but typed keyboards
# almost never insert the half-space, so exact-match against ZWNJ silently failed.
OVERWRITE_CONFIRM_PREFIX = "پاککن-"

_CONFIRM_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CONFIRM_JUNK = re.compile(r"[\s\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00a0]+")
# Hyphen / dash / underscore / tatweel variants people paste or type instead of ASCII "-".
_CONFIRM_DASHES = re.compile(r"[\-–—―−‐‑‒﹣－_ـ]+")
_CONFIRM_PAKKON = re.compile(r"پاککن(\d+)")


def overwrite_confirm_phrase(to_id: int) -> str:
    return f"{OVERWRITE_CONFIRM_PREFIX}{int(to_id)}"


def normalize_confirm_phrase(text: str | None) -> str:
    """Fold typed overwrite confirms so ZWNJ / Arabic digits / yeh-kaf / dash variants match."""
    s = (text or "").strip()
    for src, dst in (("ي", "ی"), ("ى", "ی"), ("ك", "ک")):
        s = s.replace(src, dst)
    s = _CONFIRM_JUNK.sub("", s)
    s = _CONFIRM_DASHES.sub("-", s)
    return s.translate(_CONFIRM_DIGITS)


def looks_like_overwrite_confirm(text: str | None) -> bool:
    """True when the message is trying to be a پاککن-<id> confirm (even if id is wrong)."""
    n = normalize_confirm_phrase(text)
    return bool(n) and ("پاککن" in n)


def confirm_phrases_match(typed: str | None, expected: str | None) -> bool:
    exp = normalize_confirm_phrase(expected)
    if not exp:
        return False
    got = normalize_confirm_phrase(typed)
    if got == exp:
        return True
    # Soft path: «پاککن» + destination digits anywhere (extra words / missing dash / etc.).
    exp_m = _CONFIRM_PAKKON.search(exp.replace("-", ""))
    got_m = _CONFIRM_PAKKON.search(got.replace("-", ""))
    return bool(exp_m and got_m and exp_m.group(1) == got_m.group(1))


def set_pending_overwrite(to_id: int, code: str, phrase: str) -> None:
    """Persist phrase-confirm state so a bot restart does not strand the buyer."""
    User.objects.filter(id=int(to_id)).update(
        axfer_pending={
            "code": (code or "").strip().upper(),
            "phrase": phrase or "",
            "to_id": int(to_id),
            "at": timezone.now().isoformat(),
        }
    )


def clear_pending_overwrite(to_id: int) -> None:
    User.objects.filter(id=int(to_id)).update(axfer_pending={})


def get_pending_overwrite(to_id: int) -> dict | None:
    raw = (
        User.objects.filter(id=int(to_id))
        .values_list("axfer_pending", flat=True)
        .first()
    )
    if not isinstance(raw, dict):
        return None
    code = (raw.get("code") or "").strip().upper()
    phrase = raw.get("phrase") or ""
    if not code or not phrase:
        return None
    return {
        "code": code,
        "phrase": phrase,
        "to_id": int(raw.get("to_id") or to_id),
    }


def is_empty_shell(user: User) -> bool:
    """True when the destination can be wiped without a typed confirm.

    A shell is someone who only tapped /start (or barely played): no real
    progress, so overwriting them for an account sale isn't destroying value.

    Wallet-only mules (bank gold, gear, buildings, forge mats, VIP) must NOT
    count as empty — otherwise a buyer can silently erase a rich alt.
    """
    if Creature.objects.filter(owner=user).exists():
        return False
    if Equipment.objects.filter(owner=user).exists():
        return False
    if (user.lab_xp or 0) > 0 or (user.cup or 0) > 0:
        return False
    if (user.login_streak or 0) > 1:
        return False
    if (user.bank_gold or 0) > 0:
        return False
    if (user.biocrate_tickets or 0) > 0:
        return False
    if (
        (user.alchemy_ticket_2 or 0) > 0
        or (user.alchemy_ticket_4 or 0) > 0
        or (user.alchemy_ticket_6 or 0) > 0
    ):
        return False
    if user.alliance_id:
        return False
    if (user.subscription_tier or "") and user.subscription_until and user.subscription_until > timezone.now():
        return False
    if (user.mugen_tower_floor or 1) > 1 or (user.campaign_stage or 0) > 0:
        return False
    if (user.story_step or 0) > 0:
        return False
    # anything clearly above a fresh starter wallet (STARTING_* + a little slack)
    if (user.coins or 0) > 20_000 or (user.diamonds or 0) > 500 or (user.dna_fragments or 0) > 500:
        return False
    # buildings: only untouched main_hall L≤1 (or nothing) is a shell
    built = Building.objects.filter(owner=user).exclude(
        Q(building_type="main_hall", level__lte=1) | Q(level=0)
    )
    if built.exists():
        return False
    if Building.objects.filter(owner=user, building_type="main_hall", level__gte=2).exists():
        return False
    mats = ForgeMaterials.objects.filter(user=user).first()
    if mats is not None and (
        (mats.metal_dust or 0) > 0
        or (mats.star_shards or 0) > 0
        or (mats.star_cores or 0) > 0
        or (mats.cosmic_fragments or 0) > 0
    ):
        return False
    return True


def preview_transfer(from_id: int, to_id: int) -> dict:
    """Validate and describe a transfer without mutating. Raises GameError.

    Occupied destinations are allowed: ``overwrite_dest`` is True and the caller
    must collect ``confirm_phrase`` before calling ``transfer_account``.
    """
    from_id, to_id = int(from_id), int(to_id)
    if from_id <= 0 or to_id <= 0:
        raise GameError("آیدی تلگرام نامعتبره.")
    if from_id == to_id:
        raise GameError("مبدأ و مقصد یکی‌ان.")
    src = User.objects.filter(id=from_id).first()
    if src is None:
        raise GameError(f"اکانت مبدأ (<code>{from_id}</code>) پیدا نشد.")
    dst = User.objects.filter(id=to_id).first()
    _assert_transfer_allowed(from_id, to_id, src, dst)
    wipe_dest = False
    overwrite_dest = False
    dest_creatures = 0
    dest_lab_name = ""
    dest_lab_xp = 0
    dest_cup = 0
    if dst is not None:
        wipe_dest = True
        dest_creatures = Creature.objects.filter(owner=dst).count()
        dest_lab_name = dst.lab_name or ""
        dest_lab_xp = dst.lab_xp or 0
        dest_cup = dst.cup or 0
        if not is_empty_shell(dst):
            overwrite_dest = True
    return {
        "from_id": from_id,
        "to_id": to_id,
        "src": src,
        "dst": dst,
        "wipe_dest": wipe_dest,
        "overwrite_dest": overwrite_dest,
        "confirm_phrase": overwrite_confirm_phrase(to_id) if overwrite_dest else "",
        "creatures": Creature.objects.filter(owner=src).count(),
        "lab_name": src.lab_name or "",
        "lab_xp": src.lab_xp or 0,
        "cup": src.cup or 0,
        "coins": src.coins or 0,
        "dna": src.dna_fragments or 0,
        "diamonds": src.diamonds or 0,
        "dest_creatures": dest_creatures,
        "dest_lab_name": dest_lab_name,
        "dest_lab_xp": dest_lab_xp,
        "dest_cup": dest_cup,
    }


def _wipe_destination(user: User) -> None:
    """Delete the destination user row so the new id is free. Cascades related rows.

    Used for both empty shells and hard-confirmed overwrites of progressed accounts.
    """
    User.objects.filter(id=user.id).delete()


def _repoint_raw_user_ids(from_id: int, to_id: int) -> int:
    """Move plain-integer telegram-id columns. Dest leftovers are deleted first
    so unique(user_id[, day, hour]) can't blow up the surrounding transaction.
    """
    touched = 0
    for app_label, model_name, col in _RAW_USER_ID_MODELS:
        model = apps.get_model(app_label, model_name)
        model.objects.filter(**{col: to_id}).delete()
        n = model.objects.filter(**{col: from_id}).update(**{col: to_id})
        touched += n
    # referral pointers (plain BigInteger on User, not a FK)
    touched += User.objects.filter(referred_by=from_id).update(referred_by=to_id)
    # FriendLink.asked_by_id is a plain int (who sent the request)
    FriendLink = apps.get_model("bio_lab", "FriendLink")
    touched += FriendLink.objects.filter(asked_by_id=from_id).update(asked_by_id=to_id)
    return touched


def _repoint_fks(from_id: int, to_id: int) -> int:
    """Move every Django FK/O2O that points at User.

    Dest user was already deleted (CASCADE cleared dest-owned rows). Remaining
    collisions are rare (e.g. leftover SET_NULL edges); use a savepoint so a
    Postgres IntegrityError doesn't abort the whole transfer transaction.
    """
    touched = 0
    for model, col in _user_fk_targets():
        sid = transaction.savepoint()
        try:
            n = model.objects.filter(**{col: from_id}).update(**{col: to_id})
            transaction.savepoint_commit(sid)
            touched += n
        except IntegrityError:
            transaction.savepoint_rollback(sid)
            log.warning(
                "account_transfer FK collision %s.%s %s→%s — dropping source rows",
                model.__name__, col, from_id, to_id,
            )
            model.objects.filter(**{col: from_id}).delete()
    return touched


@transaction.atomic
def transfer_account(from_id: int, to_id: int, *, confirm: str | None = None) -> dict:
    """Rebind the whole account. Returns a summary dict. Raises GameError.

    If the destination already has real progress, ``confirm`` must match
    ``overwrite_confirm_phrase(to_id)`` (e.g. ``پاککن-123456``; ZWNJ/digits folded).
    """
    info = preview_transfer(from_id, to_id)
    from_id, to_id = info["from_id"], info["to_id"]
    if info["overwrite_dest"]:
        expected = info["confirm_phrase"]
        if not confirm_phrases_match(confirm, expected):
            raise GameError(
                f"مقصد اکانت فعال داره و بدون تأیید تایپی پاک نمی‌شه.\n"
                f"برای ادامه دقیقاً این رو بفرست:\n<code>{expected}</code>"
            )

    src = User.objects.select_for_update().get(id=from_id)
    # Re-assert under lock (ban/admin could flip between preview and here).
    dst_locked = User.objects.select_for_update().filter(id=to_id).first() if info["wipe_dest"] else None
    _assert_transfer_allowed(from_id, to_id, src, dst_locked)

    if info["wipe_dest"]:
        if dst_locked is not None:
            # Re-check under lock: a shell may have become progressed between preview
            # and now — still allow if confirm matched the phrase for this to_id.
            if not is_empty_shell(dst_locked) and not confirm_phrases_match(
                confirm, overwrite_confirm_phrase(to_id)
            ):
                raise GameError(
                    f"مقصد بین پیش‌نمایش و اجرا پر شد.\n"
                    f"برای ادامه دقیقاً بنویس: <code>{overwrite_confirm_phrase(to_id)}</code>"
                )
            _wipe_destination(dst_locked)

    if User.objects.filter(id=to_id).exists():
        raise GameError("آیدی مقصد هنوز در دیتابیس هست؛ انتقال متوقف شد.")

    # Kill any unused handoff codes for this account (a direct transfer or a
    # redeem of *this* token both make siblings invalid). The caller that holds
    # a specific token marks it redeemed after we return.
    AccountTransferToken.objects.filter(
        source_id=from_id,
        redeemed_at__isnull=True,
        revoked_at__isnull=True,
    ).update(revoked_at=timezone.now())

    # Dest leftovers on raw-id tables (no FK CASCADE) must go before insert/update.
    for app_label, model_name, col in _RAW_USER_ID_MODELS:
        apps.get_model(app_label, model_name).objects.filter(**{col: to_id}).delete()

    _copy_user_row(src, to_id)
    fk_n = _repoint_fks(from_id, to_id)
    raw_n = _repoint_raw_user_ids(from_id, to_id)

    # Old user row should now be orphaned (no remaining FKs pointing at it).
    # AccountTransferToken.source is SET_NULL so audit rows survive.
    deleted, _ = User.objects.filter(id=from_id).delete()
    if deleted < 1:
        raise GameError("حذف اکانت مبدأ شکست خورد — هیچی جابه‌جا نشد؟ تراکنش برگشت.")

    # Transferred account cannot move again until the cooldown elapses.
    moved = User.objects.select_for_update().filter(id=to_id).first()
    if moved is not None:
        _mark_source_cooldown(moved)

    log.warning(
        "account_transfer ok %s → %s (creatures=%s fk=%s raw=%s wipe=%s overwrite=%s)",
        from_id, to_id, info["creatures"], fk_n, raw_n, info["wipe_dest"], info["overwrite_dest"],
    )
    return {
        **{k: info[k] for k in ("from_id", "to_id", "creatures", "lab_name", "lab_xp", "cup",
                                "coins", "dna", "diamonds", "wipe_dest", "overwrite_dest")},
        "fk_rows": fk_n,
        "raw_rows": raw_n,
    }


# ── transfer tokens ───────────────────────────────────────────────────────────

def _new_code() -> str:
    for _ in range(20):
        code = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(TOKEN_CODE_LEN))
        if not AccountTransferToken.objects.filter(code=code).exists():
            return code
    raise GameError("نتونستم توکن یکتا بسازم — دوباره تلاش کن.")


def parse_payload(raw: str | None) -> str | None:
    """Extract the token code from a ``/start axfer_XXXX`` payload, or None."""
    if not raw:
        return None
    text = raw.strip()
    if not text.startswith(TOKEN_PAYLOAD_PREFIX):
        return None
    code = text[len(TOKEN_PAYLOAD_PREFIX):].strip().upper()
    if not code or len(code) > TOKEN_CODE_LEN + 4:
        return None
    # allow only alphabet we issue (ignore junk)
    if any(c not in TOKEN_ALPHABET for c in code):
        return None
    return code


def deep_link(code: str) -> str:
    from config import BOT_USERNAME

    return f"https://t.me/{BOT_USERNAME}?start={TOKEN_PAYLOAD_PREFIX}{code}"


def format_expires(dt) -> str:
    local = timezone.localtime(dt)
    return local.strftime("%Y-%m-%d %H:%M")


def _token_status(tok: AccountTransferToken, now=None) -> str:
    now = now or timezone.now()
    if tok.redeemed_at is not None:
        return "redeemed"
    if tok.revoked_at is not None:
        return "revoked"
    if tok.expires_at <= now:
        return "expired"
    return "active"


def _token_public(tok: AccountTransferToken) -> dict:
    src = tok.source
    creatures = Creature.objects.filter(owner_id=tok.source_id_snapshot).count() if src else 0
    return {
        "code": tok.code,
        "payload": f"{TOKEN_PAYLOAD_PREFIX}{tok.code}",
        "link": deep_link(tok.code),
        "from_id": tok.source_id_snapshot,
        "lab_name": (src.lab_name if src else "") or "",
        "lab_xp": (src.lab_xp if src else 0) or 0,
        "cup": (src.cup if src else 0) or 0,
        "coins": (src.coins if src else 0) or 0,
        "dna": (src.dna_fragments if src else 0) or 0,
        "diamonds": (src.diamonds if src else 0) or 0,
        "creatures": creatures,
        "expires_at": tok.expires_at,
        "expires_label": format_expires(tok.expires_at),
        "status": _token_status(tok),
        "created_at": tok.created_at,
        "redeemed_at": tok.redeemed_at,
        "redeemed_by_id": tok.redeemed_by_id,
    }


def active_token_for(from_id: int) -> AccountTransferToken | None:
    now = timezone.now()
    return (
        AccountTransferToken.objects
        .filter(
            source_id=int(from_id),
            redeemed_at__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=now,
        )
        .order_by("-id")
        .first()
    )


@transaction.atomic
def create_token(from_id: int, ttl_hours: int, created_by_id: int | None = None) -> dict:
    """Mint a fresh one-shot token; revoke any previous unused ones for this source."""
    from_id = int(from_id)
    ttl_hours = int(ttl_hours)
    allowed = {h for h, _ in TOKEN_TTL_CHOICES}
    if ttl_hours not in allowed:
        raise GameError("مدت اعتبار نامعتبره.")
    src = User.objects.filter(id=from_id).first()
    if src is None:
        raise GameError(f"اکانت مبدأ (<code>{from_id}</code>) پیدا نشد.")
    _assert_transfer_allowed(from_id, 0, src, None)
    _assert_can_mint(src)

    now = timezone.now()
    # One live token per account — older unused ones are revoked so a sale can't
    # accidentally hand out two working codes.
    AccountTransferToken.objects.filter(
        source_id=from_id,
        redeemed_at__isnull=True,
        revoked_at__isnull=True,
    ).update(revoked_at=now)

    tok = AccountTransferToken.objects.create(
        code=_new_code(),
        source=src,
        source_id_snapshot=from_id,
        created_by_id=int(created_by_id) if created_by_id else None,
        expires_at=now + timedelta(hours=ttl_hours),
    )
    log.warning(
        "account_transfer token created code=%s src=%s ttl=%sh by=%s",
        tok.code, from_id, ttl_hours, created_by_id,
    )
    info = _token_public(tok)
    info["ttl_hours"] = ttl_hours
    return info


@transaction.atomic
def revoke_token(code: str) -> dict:
    code = (code or "").strip().upper()
    tok = AccountTransferToken.objects.select_for_update().filter(code=code).first()
    if tok is None:
        raise GameError("توکن پیدا نشد.")
    status = _token_status(tok)
    if status == "redeemed":
        raise GameError("این توکن قبلاً مصرف شده.")
    if status == "revoked":
        raise GameError("قبلاً باطل شده.")
    tok.revoked_at = timezone.now()
    tok.save(update_fields=["revoked_at"])
    return _token_public(tok)


@transaction.atomic
def revoke_active_for(from_id: int) -> dict:
    """Revoke the live handoff token for ``from_id``, if any."""
    tok = active_token_for(int(from_id))
    if tok is None:
        raise GameError("توکن فعالی نداری.")
    return revoke_token(tok.code)


def parse_code_arg(raw: str | None) -> str | None:
    """Accept bare ``CODE``, ``axfer_CODE``, or a full ``t.me/…?start=axfer_…`` link."""
    if not raw:
        return None
    text = raw.strip()
    for ch in ("\u200b", "\u200c", "\u200d", "\ufeff", "\u2060", "\u00a0"):
        text = text.replace(ch, "")
    text = text.translate(_CONFIRM_DIGITS)

    # Deep link / pasted start payload buried in a longer message.
    embedded = re.search(
        r"(?:[?&]start=|/start(?:@\w+)?\s+)(axfer_[A-Za-z0-9]+)",
        text,
        flags=re.IGNORECASE,
    )
    if embedded:
        via = parse_payload(embedded.group(1))
        if via:
            return via
    bare_payload = re.search(r"\b(axfer_[A-Za-z0-9]+)\b", text, flags=re.IGNORECASE)
    if bare_payload:
        via = parse_payload(bare_payload.group(1))
        if via:
            return via

    via_payload = parse_payload(text)
    if via_payload:
        return via_payload

    code = text.upper()
    if len(code) == TOKEN_CODE_LEN and all(c in TOKEN_ALPHABET for c in code):
        return code
    # Code alone somewhere in the paste (no axfer_ prefix).
    found = re.search(rf"\b([{re.escape(TOKEN_ALPHABET)}]{{{TOKEN_CODE_LEN}}})\b", code)
    if found:
        return found.group(1)
    return None


def preview_token(code: str) -> dict:
    """Describe a token for confirm screens. Raises GameError if unusable."""
    code = (code or "").strip().upper()
    tok = AccountTransferToken.objects.filter(code=code).select_related("source").first()
    if tok is None:
        raise GameError("توکن نامعتبره یا پیدا نشد.")
    status = _token_status(tok)
    if status == "redeemed":
        raise GameError("این توکن قبلاً مصرف شده.")
    if status == "revoked":
        raise GameError("این توکن باطل شده.")
    if status == "expired":
        raise GameError(
            f"اعتبار این توکن تموم شده "
            f"(تا <code>{format_expires(tok.expires_at)}</code> معتبر بود)."
        )
    if tok.source_id is None or tok.source is None:
        raise GameError("اکانت مبدأ این توکن دیگه وجود نداره.")
    info = _token_public(tok)
    return info


@transaction.atomic
def redeem_token(code: str, to_id: int, *, confirm: str | None = None) -> dict:
    """Buyer claims the account onto ``to_id``. Marks the token used.

    Same overwrite rules as ``transfer_account``: a progressed destination needs
    the typed ``پاککن-<to_id>`` phrase via ``confirm``.
    """
    code = (code or "").strip().upper()
    to_id = int(to_id)
    # source is SET_NULL, so select_related makes a LEFT OUTER JOIN. Postgres
    # refuses FOR UPDATE on the nullable side of that join; lock only the token row.
    tok = (
        AccountTransferToken.objects
        .select_for_update(of=("self",))
        .select_related("source")
        .filter(code=code)
        .first()
    )
    if tok is None:
        raise GameError("توکن نامعتبره یا پیدا نشد.")
    status = _token_status(tok)
    if status == "redeemed":
        raise GameError("این توکن قبلاً مصرف شده.")
    if status == "revoked":
        raise GameError("این توکن باطل شده.")
    if status == "expired":
        raise GameError("اعتبار این توکن تموم شده.")
    if tok.source_id is None:
        raise GameError("اکانت مبدأ این توکن دیگه وجود نداره.")
    if int(tok.source_id) == to_id:
        raise GameError("نمی‌تونی توکن رو روی همون اکانت مبدأ مصرف کنی.")

    res = transfer_account(int(tok.source_id_snapshot), to_id, confirm=confirm)

    # source FK already SET_NULL'd by the User delete; keep the audit row.
    tok.source = None
    tok.redeemed_at = timezone.now()
    tok.redeemed_by_id = to_id
    tok.save(update_fields=["source", "redeemed_at", "redeemed_by_id"])

    log.warning(
        "account_transfer token redeemed code=%s %s→%s",
        code, res["from_id"], to_id,
    )
    return {**res, "code": code, "expires_label": format_expires(tok.expires_at)}

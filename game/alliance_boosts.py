"""«بوست‌های اتحاد» — temporary alliance-wide buffs bought from the treasury.

Five keys, +24h each. The price follows the alliance's member count (COST_TIERS: 200K for
1–5 members up to 1M for 21–30). Buying while active extends the timer (stackable up
to BOOST_MAX_DAYS of remaining time).

No cheap boosts by shrinking first: every row remembers the price its remaining time was
paid at (`rate`). When members join and the alliance reaches a dearer tier, reprice() cuts
the remaining time by the same ratio (bought 10 days at 200K, now 400K → 5 days left) and
tells the leader and deputy. The reverse never happens: members leaving don't add time.

Leader or deputy buys; every eligible member
gets the effect. Join mid-day → active after Tehran midnight. Expiry is checked live,
so a boost that ends mid-day stops for everyone on the next read.
"""

from __future__ import annotations

import datetime
import time

from django.db import transaction
from django.utils import timezone

from game.creature import GameError

BOOST_COST = 1_000_000   # the dearest tier (kept for old callers / texts)
# (up to this many members, price of +24h in treasury gold)
COST_TIERS = ((5, 200_000), (10, 400_000), (15, 600_000), (20, 800_000), (30, 1_000_000))
BOOST_HOURS = 24
BOOST_MAX_DAYS = 365  # remaining-time cap: 365 × +24h buys ≈ one year
CACHE_SECONDS = 15

# key → (emoji, title, short description). Effects live where each system reads them.
BOOSTS: dict[str, dict] = {
    "energy_cap": {
        "emoji": "⚡",
        "title": "سقف انرژی", "short": "سقف انرژی",
        "desc": "+۵ سقف انرژی",
        "kind": "flat",
        "value": 5,
    },
    "energy_regen": {
        "emoji": "🔋",
        "title": "بازیابی انرژی", "short": "شارژ انرژی",
        "desc": "۱۰٪ بازیابی انرژی سریع‌تر",
        "kind": "regen",
        "value": 1.10,
    },
    "loot": {
        "emoji": "💰",
        "title": "غنیمت شکار و آرنا", "short": "غنیمت",
        "desc": "+۱۰٪ طلا و دی‌ان‌ای شکار و آرنا",
        "kind": "mult",
        "value": 1.10,
    },
    "cave": {
        "emoji": "🦇",
        "title": "غار سریع‌تر", "short": "غار",
        "desc": "۱۰٪ زمان غار کمتر",
        "kind": "time",
        "value": 0.90,
    },
    "bank": {
        "emoji": "🏦",
        "title": "بانک بزرگ‌تر", "short": "بانک",
        "desc": "+۱۰٪ سقف واریز و برداشت بانک",
        "kind": "mult",
        "value": 1.10,
    },
}

_CACHE: dict[int, tuple[float, dict[str, datetime.datetime]]] = {}


def cost_for(members: int) -> int:
    for top, cost in COST_TIERS:
        if members <= top:
            return cost
    return COST_TIERS[-1][1]


def member_count(alliance_id: int) -> int:
    from bio_lab.models import User

    return User.objects.filter(alliance_id=alliance_id).count()


def _fmt_left(seconds: float) -> str:
    seconds = max(0, int(round(seconds / 60.0)) * 60)   # whole minutes: 23h59m58s reads as 24h
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d} روز و {h} ساعت" if h else f"{d} روز"
    if h:
        return f"{h} ساعت و {m} دقیقه" if m else f"{h} ساعت"
    return f"{m} دقیقه" if m else "کمتر از یک دقیقه"


@transaction.atomic
def reprice(alliance_id: int, notify: bool = True) -> list[dict]:
    """The alliance may have grown into a dearer tier since its boosts were bought: shrink each
    active boost's remaining time by rate / current price, so the gold paid buys the same
    member-hours. Never lengthens anything. Returns what changed (and DMs the managers)."""
    from bio_lab.models import Alliance, AllianceBoost

    now = timezone.now()
    members = member_count(alliance_id)
    price = cost_for(members)
    rows = list(AllianceBoost.objects.select_for_update()
                .filter(alliance_id=alliance_id, expires_at__gt=now, rate__lt=price))
    changed = []
    for row in rows:
        left = (row.expires_at - now).total_seconds()
        new_left = left * row.rate / price
        changed.append({"key": row.key, "title": BOOSTS.get(row.key, {}).get("title", row.key),
                        "before": left, "after": new_left, "old_rate": row.rate})
        row.expires_at = now + datetime.timedelta(seconds=new_left)
        row.rate = price
        row.save(update_fields=["expires_at", "rate"])
    if changed:
        invalidate(alliance_id)
        if notify:
            al = Alliance.objects.filter(id=alliance_id).only("id", "name", "leader_id").first()
            if al is not None:
                _notify_repriced(al, members, price, changed)
    return changed


def _notify_repriced(al, members: int, price: int, changed: list[dict]) -> None:
    from game import alliance as alliance_mod
    from game import alliance_recruit

    lines = [f"اعضای اتحاد «{al.name}» به {members} نفر رسید و قیمت هر بوست شد {price:,} طلا.",
             "بوست‌هایی که با قیمت کمتر خریده شده بودن، به همون نسبت زمانشون کم شد:"]
    for c in changed:
        lines.append(f"• {c['title']}: {_fmt_left(c['before'])} ← {_fmt_left(c['after'])}")
    lines.append("کم شدن اعضا زمانی اضافه نمی‌کنه.")
    for uid in alliance_mod._manager_ids(al):
        try:
            alliance_recruit.send_mail(uid, "ally_note", "زمان بوست‌های اتحاد کم شد", "\n".join(lines))
        except Exception:  # noqa: BLE001 — the repricing itself already happened
            pass


def on_member_joined(alliance_id: int | None) -> None:
    """Called from alliance._join_stamp (every way into an alliance passes there)."""
    if not alliance_id:
        return
    try:
        reprice(int(alliance_id))
    except Exception:  # noqa: BLE001 — a join must never fail because of boosts
        import logging

        logging.getLogger(__name__).exception("boost reprice failed for alliance %s", alliance_id)


def _today_start() -> datetime.datetime:
    """Tehran midnight of the current local day (timezone-aware)."""
    return timezone.make_aware(
        datetime.datetime.combine(timezone.localdate(), datetime.time.min)
    )


def member_eligible(user) -> bool:
    """True if this member has been in the alliance since before today's midnight.

    Join mid-day → boosts wait until tomorrow after 00:00 Tehran. Legacy rows with
    no `alliance_joined_at` are treated as eligible (they were already members).
    """
    if not getattr(user, "alliance_id", None):
        return False
    joined = getattr(user, "alliance_joined_at", None)
    if joined is None:
        return True
    return joined < _today_start()


def _load(alliance_id: int) -> dict[str, datetime.datetime]:
    from bio_lab.models import AllianceBoost

    now = timezone.now()
    held = dict(
        AllianceBoost.objects.filter(alliance_id=alliance_id, expires_at__gt=now)
        .values_list("key", "expires_at")
    )
    if len(_CACHE) >= 5_000:
        for key in list(_CACHE)[:1_000]:
            _CACHE.pop(key, None)
    _CACHE[alliance_id] = (time.monotonic() + CACHE_SECONDS, held)
    return held


def invalidate(alliance_id: int | None) -> None:
    if alliance_id is not None:
        _CACHE.pop(int(alliance_id), None)


def active_for_alliance(alliance_id: int | None) -> dict[str, datetime.datetime]:
    """{key: expires_at} of boosts still running on this alliance (no member filter)."""
    if not alliance_id:
        return {}
    aid = int(alliance_id)
    hit = _CACHE.get(aid)
    if hit and hit[0] > time.monotonic():
        # drop anything that expired since the cache filled
        now = timezone.now()
        return {k: exp for k, exp in hit[1].items() if exp > now}
    try:
        return _load(aid)
    except Exception:  # noqa: BLE001 — async handlers call get_max_energy → bonus without run_db
        # serve stale cache if any; otherwise "no boost" beats crashing the card
        if hit:
            now = timezone.now()
            return {k: exp for k, exp in hit[1].items() if exp > now}
        return {}


def active_for_user(user) -> dict[str, datetime.datetime]:
    """Boosts this player actually receives right now (membership + join-day gate)."""
    try:
        if not member_eligible(user):
            return {}
        return active_for_alliance(getattr(user, "alliance_id", None))
    except Exception:  # noqa: BLE001 — same as relics.has: never break the screen that asked
        return {}


def has(user, key: str) -> bool:
    try:
        return key in active_for_user(user)
    except Exception:  # noqa: BLE001
        return False


def bonus(user, key: str) -> int:
    """Flat bonus (energy_cap → +5, else 0)."""
    if not has(user, key):
        return 0
    return int(BOOSTS.get(key, {}).get("value", 0) or 0) if BOOSTS.get(key, {}).get("kind") == "flat" else 0


def mult(user, key: str) -> float:
    """Multiplier for loot/bank (1.0 when inactive). Cave uses time_mult()."""
    if not has(user, key):
        return 1.0
    defn = BOOSTS.get(key) or {}
    if defn.get("kind") not in ("mult", "regen"):
        return 1.0
    return float(defn["value"])


def time_mult(user, key: str = "cave") -> float:
    """Duration scale for cave timers (0.90 when active, else 1.0)."""
    if not has(user, key):
        return 1.0
    defn = BOOSTS.get(key) or {}
    if defn.get("kind") != "time":
        return 1.0
    return float(defn["value"])


def regen_divisor(user) -> float:
    """Divide the energy regen interval by this (1.10 when energy_regen is on)."""
    return mult(user, "energy_regen") if has(user, "energy_regen") else 1.0


@transaction.atomic
def buy(user, key: str) -> dict:
    """Leader/deputy spends treasury gold to activate or extend a boost by +24h."""
    from bio_lab.models import Alliance, AllianceBoost
    from game import alliance as alliance_mod

    if key not in BOOSTS:
        raise GameError("این بوست وجود نداره.")
    if user.alliance_id is None:
        raise GameError("اول باید عضو یه اتحاد باشی.")
    al = Alliance.objects.select_for_update().get(id=user.alliance_id)
    if not alliance_mod._is_manager(user, al):
        raise GameError("فقط رهبر یا قائم‌مقام اتحاد می‌تونه بوست بخره.")
    reprice(al.id)            # time bought before the alliance grew is brought to today's price first
    members = member_count(al.id)
    cost = cost_for(members)
    if al.treasury_gold < cost:
        raise GameError(
            f"خزانه کافی نیست. با {members} عضو، این بوست {cost:,} طلا می‌خواد و "
            f"الان {al.treasury_gold:,} طلا توی خزانه‌ست."
        )
    now = timezone.now()
    row = (
        AllianceBoost.objects.select_for_update()
        .filter(alliance=al, key=key)
        .first()
    )
    base = row.expires_at if (row is not None and row.expires_at > now) else now
    extended = base + datetime.timedelta(hours=BOOST_HOURS)
    max_expires = now + datetime.timedelta(days=BOOST_MAX_DAYS)
    if extended > max_expires:
        raise GameError(
            f"سقف تمدید این بوست {BOOST_MAX_DAYS} روزه. "
            "اول صبر کن کمی از زمانش کم بشه، بعد دوباره بخر."
        )
    al.treasury_gold -= cost
    al.save(update_fields=["treasury_gold"])
    if row is None:
        AllianceBoost.objects.create(
            alliance=al, key=key, expires_at=extended, bought_by=user, rate=cost,
        )
    else:
        # the remaining time keeps its own price: the new rate is the time-weighted blend
        left = max(0.0, (base - now).total_seconds())
        add = BOOST_HOURS * 3600.0
        old_rate = row.rate if left else cost
        row.rate = round((left * old_rate + add * cost) / (left + add))
        row.expires_at = extended
        row.bought_by = user
        row.bought_at = now
        row.save(update_fields=["expires_at", "bought_by", "bought_at", "rate"])
    invalidate(al.id)
    defn = BOOSTS[key]
    return {
        "key": key,
        "title": defn["title"],
        "desc": defn["desc"],
        "emoji": defn["emoji"],
        "cost": cost,
        "members": members,
        "expires_at": extended,
        "treasury": al.treasury_gold,
        "hours": BOOST_HOURS,
        "extended": base > now,
        "seconds_left": max(0, int((extended - now).total_seconds())),
    }


def panel(user) -> dict | None:
    """Payload for the boost screen (bot + mini-app). None if the player has no alliance."""
    from bio_lab.models import Alliance
    from game import alliance as alliance_mod

    if user.alliance_id is None:
        return None
    al = Alliance.objects.filter(id=user.alliance_id).first()
    if al is None:
        return None
    try:
        reprice(al.id)        # normally done on join; this catches any other way members grew
    except Exception:  # noqa: BLE001
        pass
    members = member_count(al.id)
    cost = cost_for(members)
    now = timezone.now()
    active = active_for_alliance(al.id)
    eligible = member_eligible(user)
    items = []
    for key, defn in BOOSTS.items():
        exp = active.get(key)
        on = exp is not None and exp > now
        items.append({
            "key": key,
            "emoji": defn["emoji"],
            "title": defn["title"],
            "desc": defn["desc"],
            "cost": cost,
            "active": on,
            "seconds_left": max(0, int((exp - now).total_seconds())) if on else 0,
            # for this viewer: alliance has it, but join-day gate blocks them
            "active_for_me": on and eligible,
        })
    return {
        "name": al.name,
        "treasury": al.treasury_gold,
        "cost": cost,
        "members": members,
        "tiers": [{"upto": top, "cost": c} for top, c in COST_TIERS],
        "hours": BOOST_HOURS,
        "max_days": BOOST_MAX_DAYS,
        "is_manager": alliance_mod._is_manager(user, al),
        "eligible": eligible,
        "joined_today": not eligible,
        "boosts": items,
    }

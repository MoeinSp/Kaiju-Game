"""Battle Pass (پاس ماهانه) — a 1-month reward track aligned with the Persian (Shamsi / Jalali)
calendar from the 1st of each month to the end of the month (29 to 31 days).

Why it retains: every session moves a bar toward the next tier, and there's always
a "just one more tier" reward in sight. The premium track adds a paid goal (buy it
with diamonds) whose value only pays off if you keep playing the season — so it
buys commitment, not power.

Design mirrors the rest of the codebase: no cron, no season table. The active
season is derived from the date; points accrue as a side effect of the existing
XP awards (game/lab.award hooks in here); and rewards are *claimed* on demand,
granting everything between the last-claimed tier and the current one.
"""

from __future__ import annotations

import datetime

from django.db import transaction
from django.utils import timezone

from bio_lab.models import PassProgress, User
from bio_lab.repository import lock_row
from game.rewards import Calc

# ── Shamsi / Jalali Calendar Conversion Helpers ───────────────────────────────

SHAMSI_MONTH_NAMES = [
    "", "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 - 80 + gd + g_d_m[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    if jy > 979:
        gy = 1600
        jy -= 979
    else:
        gy = 621
    days = (
        365 * jy
        + (jy // 33) * 8
        + (jy % 33 + 3) // 4
        + 78
        + jd
        + ((jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186)
    )
    gy += 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    sal_a = [
        0, 31, 28 + (1 if (gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0) else 0),
        31, 30, 31, 30, 31, 31, 30, 31, 30, 31
    ]
    gm = 0
    while gm < 13 and days >= sal_a[gm]:
        days -= sal_a[gm]
        gm += 1
    gd = days + 1
    return gy, gm, gd


def _period_end_date(d: datetime.date) -> datetime.date:
    """The Gregorian date of 1st day of NEXT Shamsi month (end boundary of current Shamsi month)."""
    jy, jm, jd = gregorian_to_jalali(d.year, d.month, d.day)
    next_jy, next_jm = (jy + 1, 1) if jm == 12 else (jy, jm + 1)
    end_gy, end_gm, end_gd = jalali_to_gregorian(next_jy, next_jm, 1)
    return datetime.date(end_gy, end_gm, end_gd)


def period_end():
    """Aware datetime (local) when the current monthly pass period ends — 1st of next Shamsi month at 00:00 local."""
    now = timezone.localtime(timezone.now())
    end_date = _period_end_date(now.date())
    naive_end = datetime.datetime.combine(end_date, datetime.time())
    return timezone.make_aware(naive_end, now.tzinfo)


def seconds_until_period_end() -> int:
    return max(0, int((period_end() - timezone.localtime(timezone.now())).total_seconds()))

# Deliberately steep: each tier costs far more points than before (was 150), so the
# pass is a season-long grind rather than something cleared in a few days. Tier
# REWARDS are unchanged — only the effort to reach them went up.
# ×4 again (owner 2026-12-04: at 400 an active player filled the pass in about a week).
POINTS_PER_TIER = 1600
MAX_TIER = 30
PREMIUM_COST_DIAMONDS = 150


def season_key(d: datetime.date | None = None) -> str:
    """The current season id — one per Shamsi month.
    Keeps 'bw69' for Shahrivar 1405 so existing players keep their current pass progress."""
    if d is None:
        d = timezone.localtime(timezone.now()).date()
    jy, jm, jd = gregorian_to_jalali(d.year, d.month, d.day)
    if jy == 1405 and jm == 6:
        return "bw69"
    return f"sh_{jy}_{jm:02d}"


# ── opening day by day, and the skin at the end (owner, 2026-12-21; from the first season that starts
# after the release: BotConfig.pass_timed_from) ──────────────────────────────────────────────────────
OPEN_DAYS = 20             # the last tier opens on this day of the month, however fast the points came
SKIN_FOR = {"all": "همه", "premium": "پاس ویژه", "gold": "اشتراک طلایی"}
SKIN_SHARDS = 300          # for a player who already owns the skin of the month


def next_season_key(key: str | None = None) -> str:
    if key is None:
        return season_key(_period_end_date(timezone.localdate()))
    year, month = int(key[3:7]), int(key[8:10])
    return f"sh_{year + month // 12}_{month % 12 + 1:02d}"


def _config() -> dict:
    from bio_lab.models import BotConfig

    return (BotConfig.objects.filter(id=1).values("pass_timed_from", "pass_skins", "pass_skin_for").first()
            or {"pass_timed_from": "", "pass_skins": {}, "pass_skin_for": "gold"})


def is_timed(key: str, cfg: dict | None = None) -> bool:
    cfg = cfg or _config()
    return key.startswith("sh_") and key >= cfg["pass_timed_from"]


def open_tier(day: int | None = None) -> int:
    """The highest tier that may be claimed on this day of the (timed) month: 1.5 tiers a day."""
    if day is None:
        today = timezone.localdate()
        day = gregorian_to_jalali(today.year, today.month, today.day)[2]
    return min(MAX_TIER, day * MAX_TIER // OPEN_DAYS)


def opens_on(tier: int) -> int:
    """The day of the month a tier opens on."""
    return -(-tier * OPEN_DAYS // MAX_TIER)


def season_skin(key: str, cfg: dict | None = None) -> str:
    """The one exclusive of a season, never sold (owner, 2026-12-23): the owner's choice, else the next
    of skin_sales.PASS_ORDER."""
    from game import skin_sales

    chosen = ((cfg or _config())["pass_skins"] or {}).get(key) or []
    if len(chosen) == 1 and skin_sales.slug_of(chosen[0]) in skin_sales.PASS_ORDER:
        return chosen[0]
    months = (int(key[3:7]) - 1405) * 12 + int(key[8:10]) - 10
    return skin_sales.key_of(skin_sales.PASS_ORDER[months % len(skin_sales.PASS_ORDER)])


def pass_months() -> dict[str, str]:
    """{pass skin: «دی 1405»} of every season so far, the running one included."""
    cfg, now = _config(), season_key()
    key, out = max(cfg["pass_timed_from"] or now, "sh_1405_10"), {}
    while is_timed(now, cfg) and key <= now:
        out.setdefault(season_skin(key, cfg), f"{SHAMSI_MONTH_NAMES[int(key[8:10])]} {key[3:7]}")
        key = next_season_key(key)
    return out


@transaction.atomic
def set_season_skin(key: str, skin: str) -> None:
    from bio_lab.models import BotConfig
    from game import skin_sales
    from game.creature import GameError

    if skin_sales.slug_of(skin) not in skin_sales.PASS_ORDER:
        raise GameError("فقط اسکین‌های مخصوص پاس؛ بقیه فروخته می‌شن.")
    BotConfig.objects.get_or_create(id=1)
    row = BotConfig.objects.select_for_update().get(id=1)
    # only this season and later ones matter
    row.pass_skins = {**{k: v for k, v in (row.pass_skins or {}).items() if k >= season_key()}, key: [skin]}
    row.save(update_fields=["pass_skins"])


def set_skin_for(who: str) -> None:
    from bio_lab.models import BotConfig

    if who in SKIN_FOR:
        BotConfig.objects.get_or_create(id=1)
        BotConfig.objects.filter(id=1).update(pass_skin_for=who)


def gold_skin_perk() -> str:
    """The skin as a perk of the gold plan, for the plan's page; "" while the panel gives it to others."""
    cfg = _config()
    if cfg["pass_skin_for"] != "gold":
        return ""
    start = cfg["pass_timed_from"]
    since = "" if is_timed(season_key(), cfg) else f" (از پاس {SHAMSI_MONTH_NAMES[int(start[8:10])]})"
    return f"🎭 جایزه‌ی آخر پاس ماهانه{since}: اسکین انحصاری همون ماه که هیچ‌وقت فروخته نمی‌شه (سطح {MAX_TIER} پاس، از روز {OPEN_DAYS} ماه)"


def _skin_state(user: User, progress: PassProgress, cfg: dict, tier: int, royal: bool) -> dict:
    """The last tier's prize: the exclusive of the month. `tier` = the highest open one."""
    from bio_lab.models import SkinUnlock
    from game import skin_sales, skins

    keys, who = [season_skin(progress.season_key, cfg)], cfg["pass_skin_for"]
    owned = set(SkinUnlock.objects.filter(user=user, key__in=keys).values_list("key", flat=True))
    allowed = {"all": True, "premium": progress.premium, "gold": royal}.get(who, royal)
    slugs = [skin_sales.slug_of(k) for k in keys]
    return {
        "who": who, "who_label": SKIN_FOR.get(who, SKIN_FOR["gold"]), "allowed": allowed, "picked": progress.skin_key,
        "ready": bool(allowed and tier >= MAX_TIER and not progress.skin_key), "all_owned": len(owned) == len(keys),
        "options": [{"key": k, "slug": s, "name": skins.EXCLUSIVES[s], "species": skins.NAMES[s], "owned": k in owned}
                    for k, s in zip(keys, slugs)],
    }


@transaction.atomic
def pick_skin(user: User, key: str) -> dict:
    """Take the last tier's skin → {"key", "serial"}, or {"shards"} when it is owned already."""
    from bio_lab.models import SkinAlbum
    from game import skin_sales
    from game.creature import GameError

    lock_row(user)
    _get_progress(user)
    progress = PassProgress.objects.select_for_update().get(user=user, season_key=season_key())
    cfg = _config()
    if not is_timed(progress.season_key, cfg):
        raise GameError("پاس این ماه اسکین نداره.")
    st = _skin_state(user, progress, cfg, min(tier_for_points(progress.points), open_tier()), has_royal(user))
    if st["picked"]:
        raise GameError("اسکین پاس این ماه رو گرفتی.")
    if not st["allowed"]:
        raise GameError(f"اسکین پایان پاس برای «{st['who_label']}» ـه.")
    if not st["ready"]:
        raise GameError(f"اسکین با سطح {MAX_TIER} پاس و از روز {OPEN_DAYS} ماه باز می‌شه.")
    if st["all_owned"]:
        SkinAlbum.objects.get_or_create(user=user)
        album = SkinAlbum.objects.select_for_update().get(user=user)
        album.shards += SKIN_SHARDS
        album.save(update_fields=["shards"])
        out = {"shards": SKIN_SHARDS}
        progress.skin_key = "shards"
    else:
        option = next((o for o in st["options"] if o["key"] == key), None)
        if option is None:
            raise GameError("این اسکین جایزه‌ی پاس این ماه نیست.")
        row = skin_sales.grant(user, key)
        if row is None:
            raise GameError("این اسکین رو داری.")
        out = {"key": key, "serial": row.serial, "name": option["name"], "species": option["species"]}
        progress.skin_key = key
    progress.save(update_fields=["skin_key", "updated_at"])
    return out


def tier_for_points(points: int) -> int:
    return min(MAX_TIER, max(0, points) // POINTS_PER_TIER)


def points_into_tier(points: int) -> tuple[int, int]:
    """(points into the current tier, points a tier costs) — for the progress bar.
    At max tier returns (POINTS_PER_TIER, POINTS_PER_TIER) so the bar reads full."""
    if tier_for_points(points) >= MAX_TIER:
        return POINTS_PER_TIER, POINTS_PER_TIER
    return points % POINTS_PER_TIER, POINTS_PER_TIER


# Gold and DNA on the free and premium tracks are this many times the original amounts
# (owner, 2026-12-03); diamonds and speed-up cards are unchanged.
RESOURCE_MULT = 50


def _pays_free_coins(tier: int) -> bool:
    return bool(tier % 5 and tier % 3)


# How the engine's whole-track prizes (game/rewards.py: pass_free, pass_premium, pass_royal) are cut into
# tiers: each tier weighs a little more than the one before it.
_FREE_WEIGHTS = {t: 120 + t * 25 for t in range(1, MAX_TIER + 1) if _pays_free_coins(t)}
_FREE_DNA_TIERS = [t for t in range(1, MAX_TIER + 1) if t % 3 == 0 and t % 5]
_PREMIUM_WEIGHTS = {t: 250 + t * 35 for t in range(1, MAX_TIER + 1) if t % 5}
_ROYAL_WEIGHTS = {t: 10 + t for t in range(1, MAX_TIER + 1)}


def _share(weights: dict[int, int], tier: int) -> float:
    return weights[tier] / sum(weights.values())


def free_reward(tier: int, calc) -> dict:
    """Free-track reward for a tier (1..MAX_TIER) for the player `calc` (rewards.Calc) was made for."""
    if tier % 10 == 0:
        return {"diamonds": 15}
    if tier % 5 == 0:
        return {"speedup": 30}
    if tier % 3 == 0:
        return {"dna": calc.dna("pass_free", 1 / len(_FREE_DNA_TIERS))}
    return {"coins": calc.gold("pass_free", _share(_FREE_WEIGHTS, tier))}


def premium_reward(tier: int, calc) -> dict:
    """Premium-track reward — diamonds every tier, so it's clearly the better track."""
    if tier % 10 == 0:
        return {"diamonds": 60}
    if tier % 5 == 0:
        return {"diamonds": 25, "speedup": 60}
    return {"diamonds": 6, "coins": calc.gold("pass_premium", _share(_PREMIUM_WEIGHTS, tier))}


# ── «مسیر سلطنتی»: the third track, only for players with a GOLD subscription ──────
# No diamonds: a lot of gold and DNA plus a chest on every tier — silver, then golden
# from tier 10 and magical from tier 20 — and an Omega chest on every ROYAL_MEGA_EVERY-th
# tier. The chests wait unopened in the backpack (game.reward_chests, source "pass").
ROYAL_NAME = "مسیر سلطنتی"
ROYAL_MEGA_EVERY = 5
ROYAL_CHEST_SOURCE = "pass"


def royal_chest(tier: int) -> str:
    if tier % ROYAL_MEGA_EVERY == 0:
        return "mega"
    if tier >= 20:
        return "magical"
    if tier >= 10:
        return "golden"
    return "silver"


def royal_reward(tier: int, calc) -> dict:
    share = _share(_ROYAL_WEIGHTS, tier)
    return {"coins": calc.gold("pass_royal", share), "dna": calc.dna("pass_royal", share), "chest": royal_chest(tier)}


def has_royal(user: User) -> bool:
    from game.subscription import get_subscription_tier

    return get_subscription_tier(user) == "gold"


def chest_name(chest_type: str) -> str:
    from game.arena_chests import ARENA_CHEST_TIERS

    return ARENA_CHEST_TIERS.get(chest_type, ARENA_CHEST_TIERS["silver"])["name"]


def _grant(user: User, reward: dict) -> None:
    fields = []
    if reward.get("coins"):
        user.coins += reward["coins"]; fields.append("coins")
    if reward.get("dna"):
        user.dna_fragments += reward["dna"]; fields.append("dna_fragments")
    if reward.get("diamonds"):
        user.diamonds += reward["diamonds"]; fields.append("diamonds")
    if fields:
        user.save(update_fields=fields)
    if reward.get("speedup"):
        from game.buildings import grant_speedup_card

        grant_speedup_card(user, reward["speedup"], count=1)


def _get_progress(user: User) -> PassProgress:
    progress, _ = PassProgress.objects.get_or_create(user=user, season_key=season_key())
    return progress


def award(user: User, points: int) -> None:
    """Add pass points for the current season. Called as a side effect of the
    normal XP awards, so any activity that grants lab XP also moves the pass."""
    points = int(points)
    if points <= 0:
        return
    # a limited-time event may double pass points ("Double-Pass week")
    try:
        from game import events

        points = int(points * events.pass_multiplier())
    except Exception:  # pragma: no cover
        pass
    # alliance Pass perk stacks on top
    try:
        from game import alliance

        points = int(points * alliance.pass_perk_multiplier(user))
    except Exception:  # pragma: no cover
        pass
    progress = _get_progress(user)
    progress.points += points
    progress.save(update_fields=["points", "updated_at"])


def status(user: User, prizes: bool = True) -> dict:
    """Everything the panel needs.
    `prizes=False` leaves out "calc" (what the tiers are worth to this player): the lobby doesn't need it."""
    progress = _get_progress(user)
    tier = tier_for_points(progress.points)
    into, span = points_into_tier(progress.points)
    cfg = _config()
    timed = is_timed(progress.season_key, cfg)
    can_take = min(tier, open_tier()) if timed else tier   # reached AND already open
    free_claimable = can_take > progress.free_claimed
    premium_claimable = progress.premium and can_take > progress.premium_claimed
    royal = has_royal(user)
    royal_claimable = royal and can_take > progress.royal_claimed
    from game import reward_chests

    return {
        "royal": royal,
        "royal_claimed": progress.royal_claimed,
        "royal_name": ROYAL_NAME,
        "royal_chests": reward_chests.unopened(user, ROYAL_CHEST_SOURCE).count(),
        "season": progress.season_key,
        "points": progress.points,
        "tier": tier,
        "can_take": can_take,
        "open_tier": open_tier() if timed else MAX_TIER,
        "timed": timed,
        "skin": _skin_state(user, progress, cfg, can_take, royal) if timed else None,
        "max_tier": MAX_TIER,
        "calc": Calc.for_user(user) if prizes else None,
        "into": into,
        "span": span,
        "premium": progress.premium,
        "free_claimed": progress.free_claimed,
        "premium_claimed": progress.premium_claimed,
        "has_claimable": free_claimable or premium_claimable or royal_claimable,
        "premium_cost": PREMIUM_COST_DIAMONDS,
    }


def reward_text(reward: dict) -> str:
    parts = []
    if reward.get("coins"):
        parts.append(f"{reward['coins']:,} طلا")
    if reward.get("dna"):
        parts.append(f"{reward['dna']:,} دی‌ان‌ای")
    if reward.get("diamonds"):
        parts.append(f"{reward['diamonds']} 💎")
    if reward.get("speedup"):
        parts.append(f"کارت {reward['speedup']}د")
    if reward.get("chest"):
        parts.append(chest_name(reward["chest"]))
    for kind, n in (reward.get("chests") or {}).items():
        parts.append(f"{n}× {chest_name(kind)}")
    return " + ".join(parts) or "—"


@transaction.atomic
def claim(user: User) -> dict:
    """Claim every reached-but-unclaimed tier on both tracks the player owns.
    Returns {'tiers': int, 'reward': {...totals...}}.

    The progress row is locked (select_for_update) and re-read inside the lock, so a
    rapid double-tap can't claim the same tiers — and their rewards — twice."""
    _get_progress(user)  # ensure the row exists before locking it
    progress = PassProgress.objects.select_for_update().get(user=user, season_key=season_key())
    lock_row(user)
    tier = tier_for_points(progress.points)
    if is_timed(progress.season_key):
        tier = min(tier, open_tier())
    calc = Calc.for_user(user)
    totals: dict = {}
    chests: dict[str, int] = {}
    claimed_tiers = 0

    def add(reward: dict) -> None:
        nonlocal claimed_tiers
        _grant(user, reward)
        for k, v in reward.items():
            if k == "chest":
                chests[v] = chests.get(v, 0) + 1
            else:
                totals[k] = totals.get(k, 0) + v

    for t in range(progress.free_claimed + 1, tier + 1):
        add(free_reward(t, calc))
        claimed_tiers += 1
    if progress.premium:
        for t in range(progress.premium_claimed + 1, tier + 1):
            add(premium_reward(t, calc))
            claimed_tiers += 1
    royal = has_royal(user)
    if royal:
        from game import reward_chests

        for t in range(progress.royal_claimed + 1, tier + 1):
            reward = royal_reward(t, calc)
            add(reward)
            reward_chests.give(user, reward["chest"], ROYAL_CHEST_SOURCE, ref=t)
            claimed_tiers += 1

    progress.free_claimed = max(progress.free_claimed, tier)
    if progress.premium:
        progress.premium_claimed = max(progress.premium_claimed, tier)
    if royal:
        progress.royal_claimed = max(progress.royal_claimed, tier)
    progress.save(update_fields=["free_claimed", "premium_claimed", "royal_claimed", "updated_at"])
    if chests:
        totals["chests"] = chests
    return {"tiers": claimed_tiers, "reward": totals, "chests": sum(chests.values())}


@transaction.atomic
def buy_premium(user: User) -> None:
    """Unlock the premium track for the current season. Retroactive — you can then
    claim premium rewards for every tier you've already reached."""
    from game.creature import GameError

    _get_progress(user)  # ensure the row exists before locking it
    progress = PassProgress.objects.select_for_update().get(user=user, season_key=season_key())
    lock_row(user)
    if progress.premium:
        raise GameError("پاس ویژه‌ی این ماه رو قبلاً گرفتی.")
    if user.diamonds < PREMIUM_COST_DIAMONDS:
        raise GameError(f"الماس کافی نداری! پاس ویژه {PREMIUM_COST_DIAMONDS} الماس می‌خواد.")
    user.diamonds -= PREMIUM_COST_DIAMONDS
    user.save(update_fields=["diamonds"])
    progress.premium = True
    progress.save(update_fields=["premium", "updated_at"])

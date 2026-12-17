"""30-day login calendar (separate from User.login_streak).

Progress lives on ``User.login_calendar_day`` (0…30). The old consecutive
``login_streak`` is achievements-only and must never drive calendar rewards.

Miss a Tehran day → calendar resets to day 1.
After day 30, the next consecutive login starts a fresh cycle at day 1.

Gold / DNA: table totals 50k / 5k; ``GOLD_DNA_TABLE_MULT`` lifts the table,
then power factor 1.0 (power 400) → 40.0 (power 6000+) scales further.
Effective weak ≈ 100k gold / 10k DNA; max ≈ 4M gold / 400k DNA.

Dust / shards: mild curve (×0.7…×2.2). Diamonds and mythic picks are flat.
"""

from __future__ import annotations

import math

from bio_lab.models import User

LOGIN_CALENDAR_DAYS = 30
MILESTONE_DAYS = (7, 14, 21, 30)

# Table units (sum of DAY_REWARDS gold/dna). Display/weak totals multiply by TABLE_MULT.
GOLD_TABLE_TOTAL = 50_000
DNA_TABLE_TOTAL = 5_000
GOLD_DNA_TABLE_MULT = 2.0
GOLD_TOTAL_WEAK = int(GOLD_TABLE_TOTAL * GOLD_DNA_TABLE_MULT)  # 100_000
DNA_TOTAL_WEAK = int(DNA_TABLE_TOTAL * GOLD_DNA_TABLE_MULT)  # 10_000
GOLD_DNA_FACTOR_MIN = 1.0
GOLD_DNA_FACTOR_MAX = 40.0
POWER_FLOOR = 400
POWER_CEIL = 6_000

MAT_FACTOR_MIN = 0.7
MAT_FACTOR_MAX = 2.2

# Base amounts before scaling. Flat: diamonds, pick=(rarity, star_level).
DAY_REWARDS: dict[int, dict] = {
    1: {"gold": 490, "dust": 80},
    2: {"gold": 588, "dna": 92},
    3: {"gold": 688, "dust": 100, "diamonds": 5},
    4: {"gold": 785, "dna": 122, "shards": 1},
    5: {"gold": 980, "dna": 152, "dust": 120},
    6: {"gold": 882, "diamonds": 8},
    7: {"gold": 1225, "dna": 228, "dust": 150, "shards": 2, "diamonds": 20, "pick": ("mythic", 1)},
    8: {"gold": 980, "dust": 100},
    9: {"gold": 1078, "dna": 152},
    10: {"gold": 1372, "dna": 182, "dust": 150, "shards": 2, "diamonds": 12},
    11: {"gold": 1178},
    12: {"gold": 1275, "dna": 182, "dust": 120, "diamonds": 10},
    13: {"gold": 1372, "shards": 2},
    14: {"gold": 1715, "dna": 305, "dust": 200, "shards": 3, "diamonds": 30, "pick": ("mythic", 1)},
    15: {"gold": 1470, "dust": 150},
    16: {"gold": 1568, "dna": 228, "diamonds": 12},
    17: {"gold": 1668, "dust": 160, "shards": 2},
    18: {"gold": 1765, "dna": 275},
    19: {"gold": 1862, "dust": 180, "diamonds": 15},
    20: {"gold": 2205, "dna": 380, "dust": 220, "shards": 4, "diamonds": 18},
    21: {"gold": 2450, "dna": 458, "dust": 250, "shards": 4, "diamonds": 40, "pick": ("mythic", 1)},
    22: {"gold": 1960, "dust": 180},
    23: {"gold": 2060, "dna": 305, "shards": 3, "diamonds": 12},
    24: {"gold": 2158, "dust": 200},
    25: {"gold": 2450, "dna": 380, "dust": 250, "shards": 4, "diamonds": 18},
    26: {"gold": 2255, "diamonds": 15},
    27: {"gold": 2352, "dna": 335, "dust": 220, "shards": 3},
    28: {"gold": 2550, "dust": 250, "diamonds": 18},
    29: {"gold": 2695, "dna": 458, "dust": 280, "shards": 5, "diamonds": 25},
    30: {"gold": 3924, "dna": 766, "dust": 400, "shards": 8, "diamonds": 80, "pick": ("mythic", 2)},
}


def _user_power(user: User) -> int:
    from game.hunt import strongest_power

    try:
        best = int(strongest_power(user) or 0)
    except Exception:  # noqa: BLE001
        best = 0
    return max(POWER_FLOOR, best)


def gold_dna_factor_for_power(power: int) -> float:
    """1.0 at power 400 → 40.0 at power 6000+ (log interpolation)."""
    p = max(POWER_FLOOR, int(power or POWER_FLOOR))
    if p >= POWER_CEIL:
        return GOLD_DNA_FACTOR_MAX
    t = (math.log(p) - math.log(POWER_FLOOR)) / (math.log(POWER_CEIL) - math.log(POWER_FLOOR))
    return GOLD_DNA_FACTOR_MIN + t * (GOLD_DNA_FACTOR_MAX - GOLD_DNA_FACTOR_MIN)


def mat_factor_for_power(power: int) -> float:
    p = max(POWER_FLOOR, int(power or POWER_FLOOR))
    return max(MAT_FACTOR_MIN, min(MAT_FACTOR_MAX, (p / 1000.0) ** 0.55))


def power_factor(user: User) -> float:
    return gold_dna_factor_for_power(_user_power(user))


def factors_for_user(user: User) -> tuple[float, float]:
    power = _user_power(user)
    return gold_dna_factor_for_power(power), mat_factor_for_power(power)


def _scale(amount: int, factor: float) -> int:
    return max(0, int(round(int(amount or 0) * factor)))


def preview_day(
    day: int,
    gold_factor: float = 1.0,
    mat_factor: float | None = None,
) -> dict:
    """Resolved reward dict for UI (already scaled)."""
    if mat_factor is None:
        mat_factor = max(MAT_FACTOR_MIN, min(MAT_FACTOR_MAX, float(gold_factor)))
    day = max(1, min(LOGIN_CALENDAR_DAYS, int(day)))
    base = DAY_REWARDS.get(day) or {"gold": 490}
    gd = float(gold_factor) * GOLD_DNA_TABLE_MULT
    out: dict = {
        "day": day,
        "gold": _scale(base.get("gold", 0), gd),
        "dna": _scale(base.get("dna", 0), gd),
        "dust": _scale(base.get("dust", 0), mat_factor),
        "shards": _scale(base.get("shards", 0), mat_factor),
        "diamonds": int(base.get("diamonds", 0) or 0),
        "pick": None,
    }
    pick = base.get("pick")
    if pick:
        rarity, stars = pick
        out["pick"] = {"rarity": rarity, "star_level": int(stars)}
    return out


def calendar_day(user: User) -> int:
    """Last claimed day in the current 30-day cycle (0 = not started)."""
    return max(0, min(LOGIN_CALENDAR_DAYS, int(getattr(user, "login_calendar_day", 0) or 0)))


def calendar_preview(user: User) -> dict:
    """Full cycle state for the panel (does not read login_streak)."""
    gf, mf = factors_for_user(user)
    days = [preview_day(d, gf, mf) for d in range(1, LOGIN_CALENDAR_DAYS + 1)]
    progress = calendar_day(user)
    return {
        "day": progress,
        "streak": progress,  # alias for older call sites
        "last_login_day": user.last_login_day or "",
        "factor": round(gf, 2),
        "mat_factor": round(mf, 2),
        "days": days,
    }


WEEKS = 5  # 30 days → five pages of up to 7 days


def _num(n: int) -> str:
    return f"{int(n):,}"


def reward_short(day: dict) -> str:
    """One-line reward, Persian labels only (Western digits OK)."""
    gold = int(day.get("gold") or 0)
    dna = int(day.get("dna") or 0)
    bits: list[str] = []
    if gold:
        bits.append(f"{_num(gold)} طلا")
    if dna:
        bits.append(f"{_num(dna)} دی‌ان‌ای")
    if day.get("diamonds"):
        bits.append(f"{_num(int(day['diamonds']))} الماس")
    if day.get("dust"):
        bits.append(f"{_num(int(day['dust']))} خاکه")
    if day.get("shards"):
        bits.append(f"{_num(int(day['shards']))} خرده ستاره")
    pick = day.get("pick")
    if pick:
        stars = "⭐" * int(pick["star_level"])
        bits.append(f"بلیت اساطیری دلخواه {stars}")
    return " · ".join(bits) if bits else "—"


def focus_day(progress: int) -> int:
    """Next claimable day number (1…30)."""
    progress = max(0, min(LOGIN_CALENDAR_DAYS, int(progress or 0)))
    if progress >= LOGIN_CALENDAR_DAYS:
        return 1
    return progress + 1 if progress > 0 else 1


def week_index_for_day(day: int) -> int:
    day = max(1, min(LOGIN_CALENDAR_DAYS, int(day)))
    return (day - 1) // 7


def week_day_range(week: int) -> tuple[int, int]:
    week = max(0, min(WEEKS - 1, int(week)))
    start = week * 7 + 1
    end = min(start + 6, LOGIN_CALENDAR_DAYS)
    return start, end


def _day_status(day_n: int, progress: int, nxt: int) -> str:
    if 0 < day_n <= progress:
        return "✓"
    if day_n == nxt:
        return "▸"
    if day_n in MILESTONE_DAYS:
        return "🎁"
    return "·"


def format_calendar_html(
    preview: dict,
    *,
    intro: str | None = None,
    week: int | None = None,
) -> str:
    """Week-paged calendar card — Persian copy, clear sections, no slash commands."""
    from game.constants import render_bar

    progress = int(preview.get("day") if preview.get("day") is not None else preview.get("streak") or 0)
    progress = max(0, min(LOGIN_CALENDAR_DAYS, progress))
    factor = float(preview.get("factor") or 1)
    days_by_n = {int(d["day"]): d for d in (preview.get("days") or [])}
    nxt = focus_day(progress)

    if week is None:
        week = week_index_for_day(nxt if progress < LOGIN_CALENDAR_DAYS else LOGIN_CALENDAR_DAYS)
    week = max(0, min(WEEKS - 1, int(week)))
    start, end = week_day_range(week)

    lines: list[str] = [
        "📅 <b>تقویم ورود</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if intro:
        lines += [intro, ""]

    lines += [
        "<blockquote>"
        "هر روز که بیای، جایزهٔ همون روز مال توئه.\n"
        "یه روز نیای، از <b>روز ۱</b> شروع می‌شه.\n"
        "بعد از روز ۳۰، دوره از نو شروع می‌شه."
        "</blockquote>",
        "",
        f"پیشرفت: <b>{progress}</b> از <b>{LOGIN_CALENDAR_DAYS}</b>",
        f"<code>{render_bar(progress, LOGIN_CALENDAR_DAYS, 12)}</code>",
    ]
    if progress >= LOGIN_CALENDAR_DAYS:
        lines.append("دوره تموم شد — ورود بعدی دوباره از <b>روز ۱</b>")
    else:
        lines.append(f"ورود بعدی: <b>روز {nxt}</b>")

    lines += [
        "",
        f"<b>هفته {week + 1} از {WEEKS}</b>  ·  روزهای {start} تا {end}",
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄",
    ]
    for day_n in range(start, end + 1):
        d = days_by_n.get(day_n) or preview_day(day_n, factor)
        mark = _day_status(day_n, progress, nxt)
        # Don't double the gift emoji when the status mark is already 🎁.
        gift = " 🎁" if day_n in MILESTONE_DAYS and mark != "🎁" else ""
        if 0 < day_n <= progress:
            lines.append(f"{mark} روز {day_n}{gift} — گرفته شد")
        elif day_n == nxt and progress < LOGIN_CALENDAR_DAYS:
            lines.append(f"{mark} <b>روز {day_n}{gift}</b> — {reward_short(d)}")
        else:
            lines.append(f"{mark} روز {day_n}{gift} — {reward_short(d)}")

    lines += ["", "<b>روزهای ویژهٔ کل دوره</b>"]
    for n in MILESTONE_DAYS:
        d = days_by_n.get(n) or preview_day(n, factor)
        mark = "✓" if 0 < n <= progress else ("▸" if n == nxt else "🎁")
        lines.append(f"{mark} روز {n} — {reward_short(d)}")

    weak_k = GOLD_TOTAL_WEAK // 1000
    max_k = int(GOLD_TOTAL_WEAK * GOLD_DNA_FACTOR_MAX) // 1000
    lines += [
        "",
        f"ضریب قدرت تو: <code>×{factor:g}</code>",
        f"<i>طلا و دی‌ان‌ای با قدرت هیولات بیشتر می‌شه "
        f"(حدود {_num(weak_k)} هزار تا {_num(max_k // 1000)} میلیون طلا در کل دوره). "
        f"الماس و بلیت اساطیری برای همه یکسانه.</i>",
    ]
    return "\n".join(lines)


def grant_day(user: User, day: int) -> dict:
    """Apply one calendar day's rewards. Caller owns calendar day / streak / save."""
    gf, mf = factors_for_user(user)
    reward = preview_day(day, gf, mf)
    coins = int(reward["gold"] or 0)
    dna = int(reward["dna"] or 0)
    diamonds = int(reward["diamonds"] or 0)
    dust = int(reward["dust"] or 0)
    shards = int(reward["shards"] or 0)

    if coins:
        user.coins = (user.coins or 0) + coins
    if dna:
        user.dna_fragments = (user.dna_fragments or 0) + dna
    if diamonds:
        user.diamonds = (user.diamonds or 0) + diamonds

    money_fields = [f for f, n in (("coins", coins), ("dna_fragments", dna), ("diamonds", diamonds)) if n]
    if money_fields:
        user.save(update_fields=money_fields)
        from game.ledger import record_gain

        record_gain(user, "login", coins=coins, dna=dna, diamonds=diamonds)

    if dust or shards:
        from game import forge_mats

        forge_mats.add(user, metal_dust=dust, star_shards=shards, source="login")

    pick_note = None
    pick = reward.get("pick")
    if pick:
        from game import creature_pick

        creature_pick.grant_tickets(
            user,
            rarity=pick["rarity"],
            count=1,
            star_level=pick["star_level"],
        )
        pick_note = pick

    return {
        "day": day,
        "streak": day,  # alias
        "coins": coins,
        "dna": dna,
        "diamonds": diamonds,
        "mat_dust": dust,
        "star_shards": shards,
        "pick": pick_note,
        "factor": round(gf, 2),
    }

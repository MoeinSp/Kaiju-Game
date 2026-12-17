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


def reward_short(day: dict) -> str:
    """Uniform one-line reward: always طلا · DNA · extras (— when zero)."""
    gold = int(day.get("gold") or 0)
    dna = int(day.get("dna") or 0)
    bits = [f"{gold:,} طلا", f"{dna:,} DNA" if dna else "— DNA"]
    if day.get("diamonds"):
        bits.append(f"{day['diamonds']}💎")
    if day.get("dust"):
        bits.append(f"{day['dust']:,} خاکه")
    if day.get("shards"):
        bits.append(f"{day['shards']} خرده")
    pick = day.get("pick")
    if pick:
        bits.append(f"اساطیری {'⭐' * int(pick['star_level'])}")
    return " · ".join(bits)


def _day_cell(day_n: int, progress: int) -> str:
    if 0 < day_n <= progress:
        mark = "✓"
    elif day_n == progress + 1 or (progress == 0 and day_n == 1):
        mark = "▸"
    else:
        mark = "·"
    gift = "🎁" if day_n in MILESTONE_DAYS else ""
    return f"{mark}{day_n}{gift}"


def format_calendar_html(preview: dict, *, intro: str | None = None) -> str:
    """Compact cycle view — week rows + focus + milestones (not a 30-line wall)."""
    progress = int(preview.get("day") if preview.get("day") is not None else preview.get("streak") or 0)
    progress = max(0, min(LOGIN_CALENDAR_DAYS, progress))
    factor = preview.get("factor", 1)
    days_by_n = {int(d["day"]): d for d in (preview.get("days") or [])}

    lines = ["📅 <b>تقویم ورود · ۳۰ روز</b>", ""]
    if intro:
        lines.append(intro)
        lines.append("")
    lines += [
        "هر روز با /start جایزهٔ همان روز می‌آید.",
        "یه روز جا بمانی از <b>روز ۱</b> شروع می‌شود. بعد از ۳۰، دوره از نو.",
        f"ضریب طلا/DNA: <code>×{factor}</code>  "
        f"(ضعیف ≈ {GOLD_TOTAL_WEAK // 1000}هزار · "
        f"مکس ≈ {int(GOLD_TOTAL_WEAK * GOLD_DNA_FACTOR_MAX) // 1000}هزار طلا)",
        "",
        f"پیشرفت این دوره: <b>{progress}/۳۰</b>",
    ]
    if progress == 0:
        lines.append("ورود بعدی ← <b>روز ۱</b>")
    elif progress >= LOGIN_CALENDAR_DAYS:
        lines.append("دوره کامل شد — ورود بعدی از <b>روز ۱</b>")
    else:
        lines.append(f"ورود بعدی ← <b>روز {progress + 1}</b>")

    lines.append("")
    for week in range(5):
        start = week * 7 + 1
        if start > LOGIN_CALENDAR_DAYS:
            break
        end = min(start + 6, LOGIN_CALENDAR_DAYS)
        cells = [_day_cell(d, progress) for d in range(start, end + 1)]
        lines.append(" ".join(cells))

    focus_n = 1 if progress == 0 else (
        1 if progress >= LOGIN_CALENDAR_DAYS else progress + 1
    )
    focus = days_by_n.get(focus_n) or preview_day(focus_n, float(factor))
    lines += [
        "",
        f"<b>روز {focus_n}</b> — {reward_short(focus)}",
        "",
        "<b>روزهای ویژه</b>",
    ]
    for n in MILESTONE_DAYS:
        d = days_by_n.get(n) or preview_day(n, float(factor))
        lines.append(f"🎁 {n}: {reward_short(d)}")
    lines.append("")
    lines.append(
        "<i>الماس و بلیت اساطیری برای همه یکسان است؛ طلا/DNA با قدرت اسکیل می‌شود.</i>"
    )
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

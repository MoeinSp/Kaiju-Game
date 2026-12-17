"""30-day consecutive login calendar.

Miss a Tehran calendar day → streak resets to day 1.

Gold / DNA: base amounts = weak-power totals (20k gold / 2k DNA over 30 days).
Factor runs 1.0 (power 400) → 10.0 (power 5000+), so max earns 200k gold / 20k DNA.

Dust / star-shards: milder legacy curve (×0.7…×2.2) on the same day bases as before.
Diamonds and mythic creature-pick tickets are flat (same for everyone).

After day 30, the next consecutive login starts a fresh cycle at day 1.
"""

from __future__ import annotations

import math

from bio_lab.models import User

LOGIN_CALENDAR_DAYS = 30

# 30-day gold/DNA totals at factor 1.0 (weakest). Max factor 10 → 200k / 20k.
GOLD_TOTAL_WEAK = 20_000
DNA_TOTAL_WEAK = 2_000
GOLD_DNA_FACTOR_MIN = 1.0
GOLD_DNA_FACTOR_MAX = 10.0
POWER_FLOOR = 400
POWER_CEIL = 5_000

# Dust/shards keep the old mild curve so mid-game mats stay in the prior band.
MAT_FACTOR_MIN = 0.7
MAT_FACTOR_MAX = 2.2

# Base amounts before scaling. Flat: diamonds, pick=(rarity, star_level).
# gold/dna scaled by gold_dna_factor; dust/shards by mat_factor.
DAY_REWARDS: dict[int, dict] = {
    1: {"gold": 196, "dust": 80},
    2: {"gold": 235, "dna": 37},
    3: {"gold": 275, "dust": 100, "diamonds": 5},
    4: {"gold": 314, "dna": 49, "shards": 1},
    5: {"gold": 392, "dna": 61, "dust": 120},
    6: {"gold": 353, "diamonds": 8},
    7: {"gold": 490, "dna": 91, "dust": 150, "shards": 2, "diamonds": 15, "pick": ("mythic", 1)},
    8: {"gold": 392, "dust": 100},
    9: {"gold": 431, "dna": 61},
    10: {"gold": 549, "dna": 73, "dust": 150, "shards": 2, "diamonds": 10},
    11: {"gold": 471},
    12: {"gold": 510, "dna": 73, "dust": 120, "diamonds": 8},
    13: {"gold": 549, "shards": 2},
    14: {"gold": 686, "dna": 122, "dust": 200, "shards": 3, "diamonds": 20, "pick": ("mythic", 1)},
    15: {"gold": 588, "dust": 150},
    16: {"gold": 627, "dna": 91, "diamonds": 10},
    17: {"gold": 667, "dust": 160, "shards": 2},
    18: {"gold": 706, "dna": 110},
    19: {"gold": 745, "dust": 180, "diamonds": 12},
    20: {"gold": 882, "dna": 152, "dust": 220, "shards": 4, "diamonds": 15},
    21: {"gold": 980, "dna": 183, "dust": 250, "shards": 4, "diamonds": 25, "pick": ("mythic", 1)},
    22: {"gold": 784, "dust": 180},
    23: {"gold": 824, "dna": 122, "shards": 3, "diamonds": 10},
    24: {"gold": 863, "dust": 200},
    25: {"gold": 980, "dna": 152, "dust": 250, "shards": 4, "diamonds": 15},
    26: {"gold": 902, "diamonds": 12},
    27: {"gold": 941, "dna": 134, "dust": 220, "shards": 3},
    28: {"gold": 1020, "dust": 250, "diamonds": 15},
    29: {"gold": 1078, "dna": 183, "dust": 280, "shards": 5, "diamonds": 20},
    30: {"gold": 1570, "dna": 306, "dust": 400, "shards": 8, "diamonds": 50, "pick": ("mythic", 2)},
}


def _user_power(user: User) -> int:
    from game.hunt import strongest_power

    try:
        best = int(strongest_power(user) or 0)
    except Exception:  # noqa: BLE001
        best = 0
    return max(POWER_FLOOR, best)


def gold_dna_factor_for_power(power: int) -> float:
    """1.0 at power 400 → 10.0 at power 5000+ (log interpolation)."""
    p = max(POWER_FLOOR, int(power or POWER_FLOOR))
    if p >= POWER_CEIL:
        return GOLD_DNA_FACTOR_MAX
    t = (math.log(p) - math.log(POWER_FLOOR)) / (math.log(POWER_CEIL) - math.log(POWER_FLOOR))
    return GOLD_DNA_FACTOR_MIN + t * (GOLD_DNA_FACTOR_MAX - GOLD_DNA_FACTOR_MIN)


def mat_factor_for_power(power: int) -> float:
    """Legacy mild curve for dust/shards (×0.7…×2.2)."""
    p = max(POWER_FLOOR, int(power or POWER_FLOOR))
    return max(MAT_FACTOR_MIN, min(MAT_FACTOR_MAX, (p / 1000.0) ** 0.55))


def power_factor(user: User) -> float:
    """Primary factor shown in UI (gold/DNA)."""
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
    base = DAY_REWARDS.get(day) or {"gold": 196}
    out: dict = {
        "day": day,
        "gold": _scale(base.get("gold", 0), gold_factor),
        "dna": _scale(base.get("dna", 0), gold_factor),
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


def calendar_preview(user: User) -> dict:
    """Full 30-day table + streak state for the panel."""
    gf, mf = factors_for_user(user)
    days = [preview_day(d, gf, mf) for d in range(1, LOGIN_CALENDAR_DAYS + 1)]
    return {
        "streak": int(user.login_streak or 0),
        "last_login_day": user.last_login_day or "",
        "factor": round(gf, 2),
        "mat_factor": round(mf, 2),
        "days": days,
    }


def reward_short(day: dict) -> str:
    """One-line reward summary for calendar UIs."""
    bits = []
    if day.get("gold"):
        bits.append(f"{day['gold']:,} طلا")
    if day.get("dna"):
        bits.append(f"{day['dna']:,} DNA")
    if day.get("diamonds"):
        bits.append(f"{day['diamonds']}💎")
    if day.get("dust"):
        bits.append(f"{day['dust']:,} خاکه")
    if day.get("shards"):
        bits.append(f"{day['shards']} خرده")
    pick = day.get("pick")
    if pick:
        bits.append(f"اساطیری {'⭐' * int(pick['star_level'])}")
    return " · ".join(bits) if bits else "—"


def format_calendar_html(preview: dict, *, intro: str | None = None) -> str:
    """Full 30-day calendar body (HTML). Shared by DM and group cards."""
    streak = int(preview.get("streak") or 0)
    lines = [
        "📅 <b>تقویم ورود ۳۰ روزه</b>",
        "",
    ]
    if intro:
        lines.append(intro)
        lines.append("")
    else:
        lines.append("هر روز با /start جایزهٔ همون روز می‌آد.")
        lines.append("یه روز جا بمونی از <b>روز ۱</b> شروع می‌شه.")
    lines += [
        f"ضریب طلا/DNA: <code>×{preview.get('factor', 1)}</code> "
        "(ضعیف ×۱ ≈ ۲۰هزار طلا · مکس ×۱۰ ≈ ۲۰۰هزار)",
        "",
        f"🔥 پیشرفت: <b>روز {streak}/۳۰</b>",
        "",
    ]
    for d in preview.get("days") or []:
        day_n = int(d["day"])
        mark = "✅" if 0 < day_n <= streak else ("👉" if day_n == streak + 1 else "⬜")
        if streak == 0 and day_n == 1:
            mark = "👉"
        lines.append(f"{mark} <b>روز {day_n}</b> — {reward_short(d)}")
    lines.append("")
    lines.append(
        "<i>الماس و بلیت اساطیری برای همه یکسانه؛ بقیه با قدرت هیولات اسکیل می‌شه.</i>"
    )
    return "\n".join(lines)


def grant_day(user: User, day: int) -> dict:
    """Apply one calendar day's rewards. Caller owns streak / last_login_day / save."""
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
        "streak": day,
        "coins": coins,
        "dna": dna,
        "diamonds": diamonds,
        "mat_dust": dust,
        "star_shards": shards,
        "pick": pick_note,
        "factor": round(gf, 2),
    }

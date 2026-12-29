"""30-day login calendar (separate from User.login_streak).

Progress lives on ``User.login_calendar_day`` (0…30). The old consecutive
``login_streak`` is achievements-only and must never drive calendar rewards.

Miss a Tehran day → calendar resets to day 1.
After day 30, the next consecutive login starts a fresh cycle at day 1.

Gold / DNA: ``DAY_REWARDS`` only holds each day's SHARE; the size is the reward engine's
(game/rewards.py, key «login» = an average day). Dust / shards follow the power softly.
Diamonds and mythic picks are the same for everybody.
"""

from __future__ import annotations

from bio_lab.models import User
from game import rewards

LOGIN_CALENDAR_DAYS = 30
MILESTONE_DAYS = (7, 14, 21, 30)

# What DAY_REWARDS adds up to: a day's gold / this × 30 = its share of an average day
GOLD_TABLE_TOTAL = 50_000
DNA_TABLE_TOTAL = 5_000
MAT_MULT = 2.2   # the table's dust / shards × this at the engine's PIVOT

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


def preview_day(day: int, calc: rewards.Calc) -> dict:
    """What this day pays the player `calc` was made for."""
    day = max(1, min(LOGIN_CALENDAR_DAYS, int(day)))
    base = DAY_REWARDS[day]
    out: dict = {
        "day": day,
        "gold": calc.gold("login", base.get("gold", 0) * LOGIN_CALENDAR_DAYS / GOLD_TABLE_TOTAL),
        "dna": calc.dna("login", base.get("dna", 0) * LOGIN_CALENDAR_DAYS / DNA_TABLE_TOTAL),
        "dust": calc.mats(base.get("dust", 0) * MAT_MULT),
        "shards": calc.mats(base.get("shards", 0) * MAT_MULT),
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
    calc = rewards.Calc.for_user(user)
    days = [preview_day(d, calc) for d in range(1, LOGIN_CALENDAR_DAYS + 1)]
    progress = calendar_day(user)
    return {
        "day": progress,
        "streak": progress,  # alias for older call sites
        "last_login_day": user.last_login_day or "",
        "power": calc.power,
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
    short: bool = False,
) -> str:
    """Week-paged calendar card — Persian copy, clear sections, no slash commands."""
    from game.constants import render_bar

    progress = int(preview.get("day") if preview.get("day") is not None else preview.get("streak") or 0)
    progress = max(0, min(LOGIN_CALENDAR_DAYS, progress))
    days_by_n = {int(d["day"]): d for d in (preview.get("days") or [])}
    nxt = focus_day(progress)

    if week is None:
        week = week_index_for_day(nxt if progress < LOGIN_CALENDAR_DAYS else LOGIN_CALENDAR_DAYS)
    week = max(0, min(WEEKS - 1, int(week)))
    start, end = week_day_range(week)

    if short:   # a group's card: the week's days, nothing else
        lines = [f"📅 <b>تقویم ورود</b> · روز <code>{progress}</code> از <code>{LOGIN_CALENDAR_DAYS}</code>",
                 f"هفته <code>{week + 1}</code>/<code>{WEEKS}</code>", ""]
        for day_n in range(start, end + 1):
            text = "گرفته شد" if day_n <= progress else reward_short(days_by_n[day_n])
            gift = "🎁 " if day_n in MILESTONE_DAYS and day_n > progress else ""
            if day_n <= progress:
                lines.append(f"✓ {day_n}: {text}")
            elif day_n == nxt and progress < LOGIN_CALENDAR_DAYS:
                lines.append(f"▸ {gift}<b>{day_n}: {text}</b>")
            else:
                lines.append(f"{gift}{day_n}: {text}")
        return "\n".join(lines + ["", "<i>یه روز نیای، از روز 1 شروع می‌شه.</i>"])

    lines: list[str] = [
        "📅 <b>تقویم ورود</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if intro:
        lines += [intro, ""]

    lines += [
        "هر روز که بیای، جایزهٔ همون روز مال توئه.\n"
        "یه روز نیای، از <b>روز ۱</b> شروع می‌شه.\n"
        "بعد از روز ۳۰، دوره از نو شروع می‌شه.",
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
        d = days_by_n[day_n]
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
        d = days_by_n[n]
        mark = "✓" if 0 < n <= progress else ("▸" if n == nxt else "🎁")
        lines.append(f"{mark} روز {n} — {reward_short(d)}")

    lines += [
        "",
        f"💪 قدرت قوی‌ترین هیولات: <code>{preview['power']:,}</code>",
        "<i>هرچی هیولات قوی‌تر بشه، طلا، دی‌ان‌ای، خاکه و خرده‌ی این تقویم بیشتر می‌شه. "
        "الماس و بلیت اساطیری برای همه یکسانه.</i>",
    ]
    return "\n".join(lines)


def grant_day(user: User, day: int) -> dict:
    """Apply one calendar day's rewards. Caller owns calendar day / streak / save."""
    reward = preview_day(day, rewards.Calc.for_user(user))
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
    }

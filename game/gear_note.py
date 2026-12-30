"""Why a kaiju's power did (not) move when its gear changed.

The formula (game/creature.py: creature_power) is min(ceiling, rating) × (1 + engraved powers %),
so a stronger piece can add nothing for reasons no screen used to tell the player («تجهیز قوی‌تر
گذاشتم ولی قدرتم زیاد نشد», reported 2026-12-21). Nothing here changes a number; it only explains.
"""

from __future__ import annotations

from game import constants, perks
from game.creature import combat_rating, creature_power, effective_stats


def _rating(creature, worn: list) -> int:
    return combat_rating(effective_stats(creature, worn)) + constants.shadow_bonus(creature)


def at_cap(creature, worn: list) -> int:
    """The ceiling this kaiju has reached with this gear, or 0 while it can still grow."""
    cap = constants.power_cap(creature, worn)
    return cap if _rating(creature, worn) >= cap else 0


def cap_text(cap: int) -> str:
    return (f"قدرت این هیولا به سقفش ({cap:,}) رسیده، برای همین تجهیزات قوی‌تر عددش رو بالا نمی‌بره. "
            "سقف با تایتان، کیهانی و فرم سیاه بالا می‌ره و قدرت‌های حکاکی هم روی سقف اضافه می‌شن.")


def explain(creature, before: list, after: list) -> dict:
    """{"before", "after", "notes"} for a gear change (`before` / `after` = all worn pieces)."""
    notes = []
    old, new = creature_power(creature, before), creature_power(creature, after)
    cap, was = at_cap(creature, after), constants.power_cap(creature, before)
    if cap and cap < was and new < old:
        notes.append(f"سقف قدرت این هیولا از {was:,} به {cap:,} اومد پایین؛ تایتان و کیهانی سقف رو بالا می‌برن و یکیش رو درآوردی.")
    elif cap and new <= old and _rating(creature, after) >= _rating(creature, before):
        notes.append(cap_text(cap))
    lost = perks.perk_power_pct(before) - perks.perk_power_pct(after)
    if lost > 0.0001:
        notes.append(f"تجهیز قبلی قدرت حکاکی‌شده داشت؛ با درآوردنش {lost * 100:g}٪ قدرت کم شد.")
    if perks.perk_power_sum(after) > perks.PERK_POWER_PCT_CAP + 0.0001:
        notes.append(f"مجموع قدرت‌های حکاکی حداکثر {perks.PERK_POWER_PCT_CAP * 100:g}٪ حساب می‌شه و از اون رد شدی.")
    return {"before": old, "after": new, "notes": notes}


def swap(user, creature, change):
    """Run `change()` (equip / unequip) and explain it → (its result, explain(...)). Sync only."""
    from game import research
    from game.equipment import get_equipped_items

    research.attach_research(user, creature)
    before = get_equipped_items(creature)
    result = change()
    return result, explain(creature, before, get_equipped_items(creature))


def lines(note: dict) -> str:
    """The bot's lines under an equip result."""
    a, b = note["before"], note["after"]
    head = "💪 قدرت عوض نشد" if a == b else f"💪 قدرت: <code>{a:,}</code> ← <code>{b:,}</code>"
    return "\n".join([head] + [f"ℹ️ <i>{n}</i>" for n in note["notes"]])


def perk_screen(user, item) -> dict:
    """For the engraving screen of a WORN piece: {"power", "pct", "cap_pct", "full", "sum"}, else {}.
    `full`: one more power adds nothing; `sum` is the share before the limit."""
    if not item.equipped_on_id:
        return {}
    from game import research
    from game.equipment import get_equipped_items

    creature = item.equipped_on
    research.attach_research(user, creature)
    worn = get_equipped_items(creature)
    total = perks.perk_power_sum(worn)
    return {"power": creature_power(creature, worn), "pct": round(perks.perk_power_pct(worn) * 100, 1),
            "cap_pct": round(perks.PERK_POWER_PCT_CAP * 100), "full": total > perks.PERK_POWER_PCT_CAP - 0.0001, "sum": total}


FULL_ASK = "قدرت‌های حکاکی این هیولا به سقف {cap}٪ رسیده و این کار الان قدرتی بهش اضافه نمی‌کنه."


def gain_note(screen: dict, key: str, lvl: int, old_lvl: int = 0) -> str:
    """After a power was added or raised: how much of it the limit let through, "" when all of it counts.
    `screen` = perk_screen AFTER the change."""
    if not screen:
        return ""
    add, cap = perks.perk_power(key, lvl) - perks.perk_power(key, old_lvl), perks.PERK_POWER_PCT_CAP
    got = max(0.0, min(cap, screen["sum"]) - min(cap, screen["sum"] - add))
    if got > add - 0.0001:
        return ""
    if got < 0.0005:
        return f"سقف {cap * 100:g}٪ پره؛ این {round(add * 100, 1):g}٪ فعلاً حساب نمی‌شه."
    return f"از {round(add * 100, 1):g}٪ فقط {round(got * 100, 1):g}٪ حساب می‌شه، چون به سقف {cap * 100:g}٪ رسیدی."

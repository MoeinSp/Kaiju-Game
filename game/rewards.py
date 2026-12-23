"""The reward engine: how much gold and دی‌ان‌ای a prize is worth to THIS player.

Every prize in RULES is written in «شکار»: what one won «هم‌سطح» hunt pays at the player's power.
A prize of 10 hunts is 10 hunts for everybody; only the amount follows the power. The power is the
account's STRONGEST kaiju, wherever it is (mine, cave, team); dispatch, the world boss and the
guardian's salary use the kaiju that does the job.

* gold / دی‌ان‌ای  follow the power fully (Calc.gold, Calc.dna, Calc.roll_gold, Calc.roll_dna)
* dust / shards   follow it softly (Calc.mats)
* diamonds, skin shards, alchemy seals, cards and energy are the same for everybody
  (wheel diamonds are the exception: they scale with power up to the real kaiju cap)

The base is PIVOT: at that power every prize pays what it paid before the engine (2026-12-21). A
player under FLOOR is paid as if they had FLOOR, so a newcomer's prizes don't fall to nothing.

The owner tunes the numbers in the web panel («جایزه‌ها»): BotConfig.reward_rates holds only what
differs from RULES. Outside the engine on purpose: hunts, arena and every chest (cups), buildings,
duel loot, dungeon and tower (their own difficulty), shops, starter and invite prizes.
"""

from __future__ import annotations

import random
import time
from typing import NamedTuple

from bio_lab.models import User

PIVOT = 6_000
FLOOR = 3_000
SAMPLE_POWERS = (1_000, 3_000, 6_000, 10_000, 15_000)   # the panel's preview columns
MATS_EXPONENT = 0.55
MAX_RATE = 100_000


class Rule(NamedTuple):
    group: str
    title: str
    gold: float          # hunts
    dna: float           # the same in the hunt's دی‌ان‌ای; it moves with `gold` when the owner changes that
    note: str = ""       # what the number stands for, when the prize has several sizes
    floor: bool = True   # paid as FLOOR below it (False: paid by the kaiju that works)


RULES: dict[str, Rule] = {
    "login": Rule("هر روز", "ورود روزانه", 32, 104, "میانگین یک روز از 30 روز"),
    "wheel_daily": Rule("هر روز", "گردونه‌ی روزانه", 22, 3.1, "طلای گردونه جدا با قدرت تا سقف واقعی بازی مقیاس می‌شه؛ میانگین قدرت مکس حدود ۵۰۰ هزار"),
    "wheel_gold": Rule("هر روز", "گردونه‌ی طلایی", 122, 20, "ضریب طلای گردونه‌ی طلایی؛ خود مبلغ‌ها روی گردونه نوشته شدن"),
    "fortune": Rule("هر روز", "فال هیولا", 17, 29, "میانگین طلا؛ فال طلایی 6 برابر"),
    "mission": Rule("هر روز", "مأموریت‌ها", 0.6, 0.6, "واحد هر مأموریت؛ جایزه‌ش چند تا از این واحده", floor=False),
    "event": Rule("هر روز", "جایزه‌ی روزانه‌ی رویداد", 3, 3, "روزهای اول هفته؛ وسط هفته 1.5 برابر"),
    "dispatch": Rule("هیولا به کار", "مأموریت اعزامی", 4.36, 4.2, "6 ساعته‌ی طلا؛ بقیه به همین نسبت", floor=False),
    "worldboss": Rule("هیولا به کار", "ضربه به غول سرگردان", 2.18, 2.1, "هر ضربه", floor=False),
    "guardian": Rule("هیولا به کار", "حقوق محافظ گروه", 12.6, 16, "هر روز", floor=False),
    "word": Rule("گروه", "کلمه‌ی «جایزه»", 0.77, 1.34, "میانگین؛ جک‌پاتش حدود 3 برابر"),
    "drop": Rule("گروه", "هدیه‌های گروه", 3.3, 7, "صندوقچه؛ بقیه به همین نسبت"),
    "drop_jackpot": Rule("گروه", "جک‌پات گروه", 7.2, 9.2),
    "war": Rule("گروه", "برد جنگ اتحاد", 6, 0, "برای هر عضو فعال"),
    "spit_first": Rule("تف‌بازی", "برد اول روز", 42, 41, "میانگین"),
    "spit_small": Rule("تف‌بازی", "برد دوم و سوم", 10, 11, "میانگین"),
    "spit_extra": Rule("تف‌بازی", "بردهای بعدی", 3.2, 10),
    "spit_week": Rule("تف‌بازی", "نفر اول هفته", 121, 78, "نفر دوم 60 و سوم 30 درصدش"),
    "pass_free": Rule("پاس", "مسیر رایگان", 96, 37, "کل 30 سطح"),
    "pass_premium": Rule("پاس", "مسیر ویژه", 225, 0, "کل 30 سطح"),
    "pass_royal": Rule("پاس", "مسیر سلطنتی", 560, 890, "کل 30 سطح"),
    "achievement": Rule("پاس", "دستاوردها", 1, 1, "کوچیک‌ترین دستاورد؛ بقیه 2 تا 6 برابر"),
}


# ── the owner's numbers ──────────────────────────────────────────────────────
_CACHE: tuple[float, dict] | None = None
_TTL = 30   # seconds another process may still pay the old number


def config() -> dict:
    """{"all": percent, "rates": {key: hunts}} as saved (only what differs from RULES)."""
    global _CACHE
    now = time.monotonic()
    if _CACHE is None or now - _CACHE[0] > _TTL:
        from bio_lab.models import BotConfig

        saved = BotConfig.objects.filter(id=1).values_list("reward_rates", flat=True).first() or {}
        _CACHE = (now, {"all": saved.get("all", 100), "rates": dict(saved.get("rates") or {})})
    return _CACHE[1]


def clear_cache() -> None:
    global _CACHE
    _CACHE = None


def _whole(n: float) -> float:
    return int(n) if n == int(n) else n


def save_config(percent: float, rates: dict[str, float]) -> None:
    """Keep the owner's numbers; a rate equal to its default is not stored."""
    from bio_lab.models import BotConfig

    if not 1 <= percent <= 1_000:
        raise ValueError("ضریب کلی باید بین 1 تا 1000 درصد باشه.")
    keep = {}
    for key, rate in rates.items():
        if key not in RULES:
            continue
        if not 0 <= rate <= MAX_RATE:
            raise ValueError(f"عدد «{RULES[key].title}» درست نیست.")
        if abs(rate - RULES[key].gold) > 1e-9:
            keep[key] = _whole(rate)
    BotConfig.objects.update_or_create(id=1, defaults={"reward_rates": {"all": _whole(percent), "rates": keep}})
    clear_cache()


# ── the unit ─────────────────────────────────────────────────────────────────
def hunt_value(power: int) -> tuple[float, float]:
    """(gold, دی‌ان‌ای) of one won «هم‌سطح» hunt at this power, on average."""
    from game import hunt

    return sum(hunt.hunt_coin_range(power, "normal")) / 2, sum(hunt.hunt_dna_range(power, "normal")) / 2


def nice(amount: float) -> int:
    """A number that reads well: 175,000 instead of 174,983. Never rounds a prize down to nothing."""
    if amount <= 0:
        return 0
    step = 1_000 if amount >= 100_000 else 100 if amount >= 10_000 else 10 if amount >= 1_000 else 1
    return max(1, round(amount / step) * step)


class Calc:
    """The amounts for one power. Reads the config once, then is plain arithmetic (safe in async code)."""

    def __init__(self, power: int):
        self.power = max(0, int(power or 0))
        cfg = config()
        self._all, self._rates = cfg["all"] / 100, cfg["rates"]
        self._units = {True: hunt_value(max(FLOOR, self.power)), False: hunt_value(self.power)}

    @classmethod
    def for_user(cls, user: User) -> "Calc":
        from game.fairplay import account_power

        return cls(account_power(user))

    def rate(self, key: str) -> float:
        return self._rates.get(key, RULES[key].gold) * self._all

    def _amount(self, key: str, index: int, share: float) -> float:
        rule = RULES[key]
        base = rule.gold if index == 0 else rule.dna
        return self._units[rule.floor][index] * base * (self.rate(key) / rule.gold) * share

    def gold(self, key: str, share: float = 1.0) -> int:
        return nice(self._amount(key, 0, share))

    def dna(self, key: str, share: float = 1.0) -> int:
        return nice(self._amount(key, 1, share))

    def roll_gold(self, key: str, share: float = 1.0, spread: float = 0.4) -> int:
        return self.gold(key, share * random.uniform(1 - spread, 1 + spread))

    def roll_dna(self, key: str, share: float = 1.0, spread: float = 0.4) -> int:
        return self.dna(key, share * random.uniform(1 - spread, 1 + spread))

    def mats(self, amount: float) -> int:
        """Dust / shards: `amount` at PIVOT, softly more or less elsewhere (×0.68 at FLOOR, ×1.65 at 15,000)."""
        return nice(amount * (max(FLOOR, self.power) / PIVOT) ** MATS_EXPONENT) if amount else 0


def _wheel_average(which: str, power: int) -> tuple[int, int]:
    """Average gold and DNA of one spin at this power, on the default rates."""
    from game import wheel

    calc = Calc(wheel.prize_power_value(power))
    calc._all, calc._rates = 1.0, {}
    rows = wheel._slices(which, calc)
    gold = sum(p["weight"] * (p["coins"] if p["kind"] == "jackpot" else p["amount"] if p["kind"] == "coins" else 0) for p in rows) / 100
    dna = sum(p["weight"] * (p["dna"] if p["kind"] == "jackpot" else p["amount"] if p["kind"] == "dna" else 0) for p in rows) / 100
    return round(gold), round(dna)


def _wheel_cells(key: str) -> list[dict]:
    """Panel preview for a wheel: the spin's average, not one hunt of the old rate."""
    which = "daily" if key == "wheel_daily" else "gold"
    rule = RULES[key]
    cells = []
    for power in SAMPLE_POWERS:
        gold, dna = _wheel_average(which, power)
        cells.append({
            "gold": gold, "dna": dna,
            "per_gold": round(gold / rule.gold, 3),
            "per_dna": round(dna / rule.gold, 4),
        })
    return cells


def table() -> list[dict]:
    """The panel's page: every rule, its number and what it pays at SAMPLE_POWERS."""
    calcs = [Calc(p) for p in SAMPLE_POWERS]
    rates = config()["rates"]
    rows = []
    for key, rule in RULES.items():
        rows.append({
            "key": key, "group": rule.group, "title": rule.title, "note": rule.note, "default": rule.gold,
            "rate": rates.get(key, rule.gold), "changed": key in rates,
            # gold / dna: what it pays now; per_*: what ONE hunt of rate pays, for the live preview
            "cells": _wheel_cells(key) if key in ("wheel_daily", "wheel_gold") else [
                {"gold": c.gold(key), "dna": c.dna(key), "per_gold": round(c._units[rule.floor][0], 3),
                 "per_dna": round(c._units[rule.floor][1] * rule.dna / rule.gold, 4)} for c in calcs
            ],
        })
    return rows

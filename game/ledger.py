"""Daily resource-gain ledger — records how much gold / دی‌ان‌ای / diamonds each player
GAINED per day, per source, so the owner's player-search can surface a suspicious
jump (e.g. a diamond balloon) at a glance.

Also tracks forge-material income (dust / shards / cores) via record_mat_gain —
melt used to call record_gain(coins=0) which wrote nothing.

Deliberately best-effort and side-effect-free for the game itself: record_gain only
writes the ledger, it never touches balances (the caller already credited them). A
failure here must never break the action that earned the reward, so every write is
guarded. Positive amounts only — spending is not tracked."""

from __future__ import annotations

from django.db.models import F

from bio_lab.models import DailyForgeMatGain, DailyResourceGain, User
from game.daily import today_str


def exchange_net_coins(coins: int = 0, dna: int = 0) -> int:
    """Gold report for «مبادله»: DNA→gold gained minus gold spent on gold→DNA.

    The ledger only stores positive gains. buy_gold writes coins; buy_dna writes dna.
    Gold spent buying DNA is reconstructed from the DNA gained at GOLD_PER_DNA_BUY."""
    from game.exchange import GOLD_PER_DNA_BUY

    return int(coins or 0) - int(dna or 0) * GOLD_PER_DNA_BUY


def split_exchange(
    coins: int = 0, dna: int = 0, diamonds: int = 0, *, keep_zero: bool = False,
) -> list[tuple[str, int, int, int]]:
    """Turn one ledger exchange row into display rows: DNA→gold (+) and gold→DNA (−).

    Returns (source_key, coins, dna, diamonds) pairs. With `keep_zero`, both sides are
    always returned (zeros included) so a report can pin them at the end of the list.

    DNA→gold only stores gold gained in the ledger; DNA spent is reconstructed as
    coins // GOLD_PER_DNA_SELL (and shown negative) so the panel row is readable."""
    from game.exchange import GOLD_PER_DNA_BUY, GOLD_PER_DNA_SELL

    coins, dna, diamonds = int(coins or 0), int(dna or 0), int(diamonds or 0)
    out: list[tuple[str, int, int, int]] = []
    if coins or keep_zero:
        dna_spent = (coins // GOLD_PER_DNA_SELL) if coins and GOLD_PER_DNA_SELL else 0
        out.append(("exchange_in", coins, -dna_spent, 0))
    if dna or keep_zero:
        out.append(("exchange_out", -dna * GOLD_PER_DNA_BUY, dna, 0))
    if diamonds and not out:
        out.append(("exchange", 0, 0, diamonds))
    return out


def record_gain(user: User, source: str, *, coins: int = 0, dna: int = 0, diamonds: int = 0) -> None:
    coins, dna, diamonds = max(0, int(coins)), max(0, int(dna)), max(0, int(diamonds))
    if not (coins or dna or diamonds):
        return
    try:
        row, _ = DailyResourceGain.objects.get_or_create(user_id=user.id, day=today_str(), source=source)
        DailyResourceGain.objects.filter(pk=row.pk).update(
            coins=F("coins") + coins, dna=F("dna") + dna, diamonds=F("diamonds") + diamonds
        )
    except Exception:  # noqa: BLE001 — the ledger is diagnostic; never block a reward
        pass


def record_mat_gain(
    user: User,
    source: str,
    *,
    metal_dust: int = 0,
    star_shards: int = 0,
    star_cores: int = 0,
) -> None:
    metal_dust = max(0, int(metal_dust))
    star_shards = max(0, int(star_shards))
    star_cores = max(0, int(star_cores))
    if not (metal_dust or star_shards or star_cores):
        return
    try:
        row, _ = DailyForgeMatGain.objects.get_or_create(
            user_id=user.id, day=today_str(), source=source,
        )
        DailyForgeMatGain.objects.filter(pk=row.pk).update(
            metal_dust=F("metal_dust") + metal_dust,
            star_shards=F("star_shards") + star_shards,
            star_cores=F("star_cores") + star_cores,
        )
    except Exception:  # noqa: BLE001 — diagnostics must never block a reward
        pass


# Persian labels for the per-source breakdown line in the owner's report.
SOURCE_LABELS = {
    "hunt": "شکار",
    "dispatch": "مأموریت اعزامی",
    "league": "جایزه‌ی لیگ هفتگی",
    "worldboss": "غول سرگردان",
    "festival": "جشنواره",
    "tournament": "جام آخر هفته",
    "arena": "آرنا",
    "raid": "باس رید",
    "duel": "اتک گروهی",
    "mission": "مأموریت",
    "drop": "جایزه‌های گروه",
    "wheel": "گردونه",
    "early_play": "جایزه‌ی ۳ بازی اول",
    "fortune": "فال هیولا",
    "spit_win": "تف‌بازی",
    "spit_week": "جدول هفتگی تف‌بازی",
    "spit_newbie": "تف‌بازی با عضو جدید",
    "casino": "کازینو",
    "login": "ورود روزانه",
    "salary": "حقوق محافظ",
    "collect": "برداشت ساختمون",
    "shop": "فروشگاه",
    "exchange": "مبادله",
    "exchange_in": "مبادله دی‌ان‌ای→طلا",
    "exchange_out": "مبادله طلا→دی‌ان‌ای",
    "referral": "دعوت دوستان",
    "comeback": "هدیه‌ی برگشت",
    "battlepass": "پاس ماهانه",
    "achievement": "دستاورد",
    "admin": "اعطای ادمین",
    "purchase": "خرید درون‌بازی",
    "skin_wheel": "گردونه‌ی اسکین",
    "transfer": "انتقال از بازیکن",
    "other": "سایر",
}

MAT_SOURCE_LABELS = {
    "melt": "ذوب تجهیزات",
    "dungeon": "سیاه‌چال",
    "worldboss": "غول سرگردان",
    "arena_chest": "جعبه آرنا",
    "alliance_war": "جعبه جنگ اتحاد",
    "daily": "جایزه‌ی روزانه",
    "fortune": "فال هیولا",
    "cave": "پوسته‌ی تخم غار",
    "collect": "معدن خاکه",
    "mission": "مأموریت",
    "biocrate": "باکس ژنتیکی",
    "festival": "جشنواره",
    "tournament": "جام",
    "pass": "بتل‌پاس",
    "merchant": "تاجر",
    "spit_win": "تف‌بازی",
    "offer": "افر خرید",
    "blackmarket": "بازار سیاه",
    "alchemy": "کیمیاگری",
    "other": "سایر",
}


def recent_gains(user: User, days: int = 3) -> dict:
    """Gains for the last `days` game-days: a per-day breakdown (with per-source rows)
    plus the grand totals across the window. Newest day first."""
    import datetime

    from django.utils import timezone

    day_keys = [
        (timezone.localdate() - datetime.timedelta(days=i)).isoformat() for i in range(days)
    ]
    rows = DailyResourceGain.objects.filter(user_id=user.id, day__in=day_keys)
    per_day: dict[str, dict] = {d: {"coins": 0, "dna": 0, "diamonds": 0, "sources": []} for d in day_keys}
    tot = {"coins": 0, "dna": 0, "diamonds": 0}
    for r in rows:
        bucket = per_day[r.day]
        bucket["coins"] += r.coins
        bucket["dna"] += r.dna
        bucket["diamonds"] += r.diamonds
        bucket["sources"].append((r.source, r.coins, r.dna, r.diamonds))
        tot["coins"] += r.coins
        tot["dna"] += r.dna
        tot["diamonds"] += r.diamonds
    return {"days": day_keys, "per_day": per_day, "totals": tot}


def recent_mat_gains(user: User, days: int = 3) -> dict:
    """Forge-material gains for the last `days` game-days. Newest day first."""
    import datetime

    from django.utils import timezone

    day_keys = [
        (timezone.localdate() - datetime.timedelta(days=i)).isoformat() for i in range(days)
    ]
    rows = DailyForgeMatGain.objects.filter(user_id=user.id, day__in=day_keys)
    per_day: dict[str, dict] = {
        d: {"metal_dust": 0, "star_shards": 0, "star_cores": 0, "sources": []} for d in day_keys
    }
    tot = {"metal_dust": 0, "star_shards": 0, "star_cores": 0}
    for r in rows:
        bucket = per_day[r.day]
        bucket["metal_dust"] += r.metal_dust
        bucket["star_shards"] += r.star_shards
        bucket["star_cores"] += r.star_cores
        bucket["sources"].append((r.source, r.metal_dust, r.star_shards, r.star_cores))
        tot["metal_dust"] += r.metal_dust
        tot["star_shards"] += r.star_shards
        tot["star_cores"] += r.star_cores
    return {"days": day_keys, "per_day": per_day, "totals": tot}


def resource_log(user: User, field: str, days: int = 7) -> dict:
    """A focused, longer history for ONE resource ('coins' | 'dna' | 'diamonds') —
    per day, broken down by source, newest first. Powers the owner's «لاگ الماس» /
    «لاگ طلا» views.

    For gold, «مبادله» splits into DNA→gold (+) and gold→DNA (−) so both sides show."""
    import datetime

    from django.utils import timezone

    day_keys = [(timezone.localdate() - datetime.timedelta(days=i)).isoformat() for i in range(days)]
    rows = DailyResourceGain.objects.filter(user_id=user.id, day__in=day_keys)
    per_day: dict[str, list] = {d: [] for d in day_keys}
    total = 0
    for r in rows:
        if field == "coins" and r.source == "exchange":
            for src, c, _d, _g in split_exchange(r.coins, r.dna, r.diamonds):
                if c == 0:
                    continue
                per_day[r.day].append((src, c))
                total += c
            continue
        amount = getattr(r, field, 0) or 0
        if amount <= 0:
            continue
        per_day[r.day].append((r.source, amount))
        total += amount
    for d in per_day:
        per_day[d].sort(key=lambda x: -abs(x[1]))
    return {"days": day_keys, "per_day": per_day, "total": total, "field": field}

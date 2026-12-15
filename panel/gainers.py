"""«بیشترین درآمد»: who gained the most gold / DNA / diamonds lately, and from what.

Everything comes from DailyResourceGain (game/ledger.py), which already keeps one row per
player, day and source. The table is indexed on (user, day), so:

* the top list is one GROUP BY over a few days of rows, plus one query for those 100
  players' per-source split, plus one for their names; cached for two minutes;
* a single player's breakdown is an indexed lookup of at most 7 days of their own rows.

The ledger is per game DAY, not per hour, so "1 day" means today since midnight.
A picked calendar day (`d=YYYY-MM-DD`) is that one game day only — yesterday
stays yesterday, it is not "the last 24 hours" and it is not rolled into today.

Gold «مبادله» is net: DNA→gold gained minus gold spent on gold→DNA (dna × GOLD_PER_DNA_BUY).
`?src=exchange` filters the board to that source and lists every player who swapped.
"""

from __future__ import annotations

import datetime

from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone

from game.ledger import exchange_net_coins, split_exchange

FIELDS = {
    "coins": "طلا",
    "dna": "دی‌ان‌ای",
    "diamonds": "الماس",
    "metal_dust": "خاکه",
    "star_shards": "خرده ستاره",
}
FORGE_FIELDS = frozenset({"metal_dust", "star_shards"})
PERIODS = (1, 2, 3, 7)
LIMIT = 100
CACHE_SECONDS = 120
# Ledger days before the game existed are rejected so a typo can't query nonsense.
EARLIEST = datetime.date(2024, 1, 1)
PALETTE = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
SPIKE_FORGE = {"metal_dust": 15_000, "star_shards": 200}


def plain_name(u) -> str:
    """A display name for HTML templates (they escape it): no Telegram markup, no badges."""
    if u is None:
        return "(حذف‌شده)"
    if u.username:
        return f"@{u.username}"
    return u.first_name or u.lab_name or f"بازیکن {u.id}"


def day_keys(n: int) -> list[str]:
    today = timezone.localdate()
    return [(today - datetime.timedelta(days=i)).isoformat() for i in range(n)]


def parse_day(raw) -> datetime.date | None:
    """One game-calendar day from `?d=YYYY-MM-DD`, or None when it isn't usable.

    Future days and anything before EARLIEST are dropped so the page falls back
    to the period chips instead of showing an empty future."""
    if raw is None:
        return None
    text = str(raw).strip()[:10]
    if not text:
        return None
    try:
        day = datetime.date.fromisoformat(text)
    except ValueError:
        return None
    today = timezone.localdate()
    if day < EARLIEST or day > today:
        return None
    return day


def window_keys(n: int, day: datetime.date | None = None) -> list[str]:
    """The ledger days to read: one picked day, or the last n days ending today."""
    if day is not None:
        return [day.isoformat()]
    return day_keys(n)


def day_label(day: datetime.date) -> str:
    """Shamsi label for the date chip, same digits the rest of the panel uses."""
    from game.battlepass import gregorian_to_jalali
    from panel.stats import WEEKDAYS

    y, m, d = gregorian_to_jalali(day.year, day.month, day.day)
    return f"{WEEKDAYS[day.weekday()]} {y}/{m:02d}/{d:02d}"


def clean(field: str | None, n) -> tuple[str, int]:
    field = field if field in FIELDS else "coins"
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 1
    return field, (n if n in PERIODS else 1)


def parse_source(raw, field: str | None = None) -> str | None:
    """Optional `?src=` filter — only known ledger sources for the active field."""
    text = (raw or "").strip()
    if not text:
        return None
    labels = _labels(field)
    if text not in labels:
        return None
    return text


def _labels(field: str | None = None) -> dict:
    if field in FORGE_FIELDS:
        from game.ledger import MAT_SOURCE_LABELS

        return dict(MAT_SOURCE_LABELS)
    from panel.stats import _source_labels

    return _source_labels()


def _source_value(field: str, source: str, coins: int, dna: int, diamonds: int) -> int:
    """Amount that should count for `field` from one ledger row."""
    if field == "coins" and source == "exchange":
        return exchange_net_coins(coins, dna)
    return {"coins": coins, "dna": dna, "diamonds": diamonds}[field] or 0


def _split_for_users(ids: list[int], keys: list[str], field: str) -> tuple[dict[int, dict[str, int]], dict[int, int]]:
    """Per-user source totals (with net exchange on gold) and the per-day peak used for spikes."""
    from bio_lab.models import DailyForgeMatGain, DailyResourceGain

    split: dict[int, dict[str, int]] = {}
    peak: dict[int, int] = {}
    if not ids:
        return split, peak
    if field in FORGE_FIELDS:
        for r in DailyForgeMatGain.objects.filter(user_id__in=ids, day__in=keys).values(
            "user_id", "source", "day", "metal_dust", "star_shards"
        ):
            v = int(r.get(field) or 0)
            if v == 0:
                continue
            split.setdefault(r["user_id"], {})
            split[r["user_id"]][r["source"]] = split[r["user_id"]].get(r["source"], 0) + v
            peak[r["user_id"]] = max(peak.get(r["user_id"], 0), abs(v))
        return split, peak
    for r in DailyResourceGain.objects.filter(user_id__in=ids, day__in=keys).values(
        "user_id", "source", "day", "coins", "dna", "diamonds"
    ):
        v = _source_value(field, r["source"], r["coins"] or 0, r["dna"] or 0, r["diamonds"] or 0)
        if v == 0:
            continue
        split.setdefault(r["user_id"], {})
        split[r["user_id"]][r["source"]] = split[r["user_id"]].get(r["source"], 0) + v
        peak[r["user_id"]] = max(peak.get(r["user_id"], 0), abs(v))
    return split, peak


def _balances(ids: list[int], field: str) -> dict[int, int]:
    if field in FORGE_FIELDS:
        from bio_lab.models import ForgeMaterials

        return {
            r["user_id"]: int(r.get(field) or 0)
            for r in ForgeMaterials.objects.filter(user_id__in=ids).values("user_id", field)
        }
    from bio_lab.models import User

    col = {"coins": "coins", "dna": "dna_fragments", "diamonds": "diamonds"}[field]
    return {u.id: int(getattr(u, col) or 0) for u in User.objects.filter(id__in=ids).only("id", col)}


def top(field: str, n: int, day: datetime.date | None = None, source: str | None = None) -> dict:
    """The LIMIT players who gained the most of `field` over the window.

    `day` replaces the rolling window with that single game day.
    `source` keeps only that ledger source (e.g. exchange) and ranks by its amount.
    Forge fields (metal_dust / star_shards) read DailyForgeMatGain instead.
    """
    from bio_lab.models import DailyForgeMatGain, DailyResourceGain, User
    from panel.stats import SPIKE

    keys = window_keys(n, day)
    src_key = source or "-"
    key = f"panel_gainers:v4:{field}:{src_key}:{'d:' + keys[0] if day else 'n:' + str(n)}"
    hit = cache.get(key)
    if hit is not None:
        return hit

    labels = _labels(field)
    spike_limit = SPIKE_FORGE.get(field, SPIKE.get(field, 10**18))

    if field in FORGE_FIELDS:
        base_qs = DailyForgeMatGain.objects.filter(day__in=keys)
        if source:
            base_qs = base_qs.filter(source=source)
        by_user: dict[int, int] = {}
        for r in base_qs.values("user_id", field):
            v = int(r.get(field) or 0)
            if v <= 0:
                continue
            by_user[r["user_id"]] = by_user.get(r["user_id"], 0) + v
        ranked = sorted(by_user.items(), key=lambda kv: (-kv[1], kv[0]))[:LIMIT]
        rows = [{"user_id": uid, "t": tot} for uid, tot in ranked]
        total = sum(by_user.values())
        players = len(by_user)
    elif source:
        # Need coins+dna for exchange-net; otherwise the single field is enough.
        rows_qs = DailyResourceGain.objects.filter(day__in=keys, source=source)
        by_user = {}
        for r in rows_qs.values("user_id", "coins", "dna", "diamonds"):
            v = _source_value(field, source, r["coins"] or 0, r["dna"] or 0, r["diamonds"] or 0)
            if v == 0:
                continue
            by_user[r["user_id"]] = by_user.get(r["user_id"], 0) + v
        ranked = sorted(by_user.items(), key=lambda kv: (-abs(kv[1]), -kv[1], kv[0]))[:LIMIT]
        rows = [{"user_id": uid, "t": tot} for uid, tot in ranked]
        total = sum(by_user.values())
        players = len(by_user)
    else:
        # Gold totals must fold net exchange in, so we can't Sum(coins) alone.
        if field == "coins":
            by_user = {}
            for r in DailyResourceGain.objects.filter(day__in=keys).values(
                "user_id", "source", "coins", "dna", "diamonds"
            ):
                v = _source_value("coins", r["source"], r["coins"] or 0, r["dna"] or 0, r["diamonds"] or 0)
                if v == 0:
                    continue
                by_user[r["user_id"]] = by_user.get(r["user_id"], 0) + v
            ranked = sorted(by_user.items(), key=lambda kv: (-kv[1], kv[0]))[:LIMIT]
            # Keep players with positive net gold inflow for the main board.
            ranked = [(uid, tot) for uid, tot in ranked if tot > 0][:LIMIT]
            rows = [{"user_id": uid, "t": tot} for uid, tot in ranked]
            total = sum(v for v in by_user.values() if v > 0)
            players = sum(1 for v in by_user.values() if v > 0)
        else:
            base = DailyResourceGain.objects.filter(day__in=keys, **{f"{field}__gt": 0})
            total = base.aggregate(t=Sum(field))["t"] or 0
            players = base.values("user_id").distinct().count()
            rows = list(base.values("user_id").annotate(t=Sum(field)).order_by("-t")[:LIMIT])

    ids = [r["user_id"] for r in rows]
    split, peak = _split_for_users(ids, keys, field)
    if source:
        # When filtering one source, only that part is shown.
        split = {uid: {source: split.get(uid, {}).get(source, r["t"])} for uid, r in zip(ids, rows)}
    users = {u.id: u for u in User.objects.filter(id__in=ids).only(
        "id", "username", "first_name", "lab_name", "is_banned")}
    balances = _balances(ids, field)
    order: dict[str, int] = {}
    for parts in split.values():
        for src, v in parts.items():
            order[src] = order.get(src, 0) + abs(v)
    colours = {src: PALETTE[i] if i < len(PALETTE) else "#64748b"
               for i, (src, _) in enumerate(sorted(order.items(), key=lambda kv: -kv[1]))}
    out = []
    for rank, r in enumerate(rows, 1):
        u = users.get(r["user_id"])
        parts = sorted(split.get(r["user_id"], {}).items(), key=lambda kv: -abs(kv[1]))
        t = r["t"] or 0
        out.append({
            "rank": rank, "id": r["user_id"], "name": plain_name(u), "lab": (u.lab_name if u else "") or "",
            "banned": bool(u and u.is_banned), "total": t,
            "share": (100.0 * abs(t) / abs(total)) if total else 0,
            "balance": balances.get(r["user_id"], 0),
            "spike": peak.get(r["user_id"], 0) >= spike_limit,
            "parts": [{"src": s, "label": labels.get(s, s), "v": v, "av": abs(v),
                       "pct": 100.0 * abs(v) / abs(t) if t else 0,
                       "color": colours.get(s, "#64748b")} for s, v in parts if v],
        })
    data = {
        "rows": out, "total": total, "players": players, "days": keys,
        "legend": [{"src": s, "label": labels.get(s, s), "color": c} for s, c in colours.items()][:9],
        "source": source, "source_label": labels.get(source, source) if source else "",
        "generated": timezone.localtime().strftime("%H:%M"),
    }
    cache.set(key, data, CACHE_SECONDS)
    return data


def player_gains(user_id: int, n: int, day: datetime.date | None = None) -> dict:
    """One player's gains over the window, by source and by day.

    `day` is that single game day — the same filter the income table uses.
    «مبادله» splits into DNA→gold (+) and gold→DNA (−) so both sides are visible;
    the day/total gold sums still net correctly."""
    from bio_lab.models import DailyResourceGain
    from game.battlepass import gregorian_to_jalali

    keys = window_keys(n, day)
    labels = _labels()
    labels = {
        **labels,
        "exchange_in": "مبادله دی‌ان‌ای→طلا",
        "exchange_out": "مبادله طلا→دی‌ان‌ای",
    }
    rows = list(DailyResourceGain.objects.filter(user_id=user_id, day__in=keys)
                .values("day", "source", "coins", "dna", "diamonds"))
    by_src: dict[str, dict] = {}
    by_day = {d: {"day": d, "coins": 0, "dna": 0, "diamonds": 0, "rows": []} for d in keys}
    tot = {"coins": 0, "dna": 0, "diamonds": 0}
    saw_exchange = False

    def _add(day: str, src: str, coins: int, dna: int, diamonds: int, *, force: bool = False) -> None:
        if not force and not (coins or dna or diamonds):
            return
        s = by_src.setdefault(src, {"src": src, "label": labels.get(src, src),
                                    "coins": 0, "dna": 0, "diamonds": 0})
        for f, v in (("coins", coins), ("dna", dna), ("diamonds", diamonds)):
            s[f] += v
            by_day[day][f] += v
            tot[f] += v
        by_day[day]["rows"].append({
            "label": labels.get(src, src),
            "coins": coins, "dna": dna, "diamonds": diamonds,
        })

    for r in rows:
        coins = r["coins"] or 0
        dna = r["dna"] or 0
        diamonds = r["diamonds"] or 0
        if r["source"] == "exchange":
            saw_exchange = True
            for src, c, d, g in split_exchange(coins, dna, diamonds, keep_zero=True):
                _add(r["day"], src, c, d, g, force=True)
            continue
        _add(r["day"], r["source"], coins, dna, diamonds)
    if saw_exchange:
        for src in ("exchange_in", "exchange_out"):
            by_src.setdefault(src, {"src": src, "label": labels.get(src, src),
                                    "coins": 0, "dna": 0, "diamonds": 0})
    _EXCHANGE_TAIL = {"exchange_in", "exchange_out"}

    def _src_key(s: dict):
        # Exchange rows always sit at the end (zeros included), ordered in then out.
        if s["src"] in _EXCHANGE_TAIL:
            return (1, 0 if s["src"] == "exchange_in" else 1)
        return (0, -abs(s["coins"]), -s["diamonds"], -s["dna"])

    sources = sorted(by_src.values(), key=_src_key)
    for s in sources:
        for f in tot:
            denom = abs(tot[f]) if tot[f] else 0
            s[f"{f}_pct"] = (100.0 * abs(s[f]) / denom) if denom else 0
    in_l, out_l = labels["exchange_in"], labels["exchange_out"]
    days = []
    for d in keys:
        b = by_day[d]
        merged: dict[str, dict] = {}
        for row in b["rows"]:
            m = merged.setdefault(row["label"], {"label": row["label"], "coins": 0, "dna": 0, "diamonds": 0})
            m["coins"] += row["coins"] or 0
            m["dna"] += row["dna"] or 0
            m["diamonds"] += row["diamonds"] or 0
        day_ex = in_l in merged or out_l in merged
        if day_ex:
            merged.setdefault(in_l, {"label": in_l, "coins": 0, "dna": 0, "diamonds": 0})
            merged.setdefault(out_l, {"label": out_l, "coins": 0, "dna": 0, "diamonds": 0})
        others = [
            v for k, v in merged.items()
            if k not in (in_l, out_l) and (v["coins"] or v["dna"] or v["diamonds"])
        ]
        others.sort(key=lambda x: (-abs(x["coins"] or 0), -(x["diamonds"] or 0)))
        b["rows"] = others + ([merged[in_l], merged[out_l]] if day_ex else [])
        y, m, dd = gregorian_to_jalali(*map(int, d.split("-")))
        b["label"] = f"{y}/{m:02d}/{dd:02d}"
        days.append(b)
    return {"sources": sources, "days": days, "totals": tot, "n": n}

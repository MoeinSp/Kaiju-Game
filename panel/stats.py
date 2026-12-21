"""Data for the panel's «آمار» page: every progress metric as plain JSON-ready series.

The heavy lifting reuses game/admin_stats.py (the same numbers the bot's «📊 آمار» shows),
plus a few things only a chart can show well: the economy over time and where each
resource is minted, actions per day, button clicks, battles and Mini App errors.

``build(n)`` is cached per period for a few minutes: the page is a read-only report and
the web container is small, so a refresh storm must not turn into a query storm.
"""

from __future__ import annotations

import datetime

from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from game import admin_stats as A

PERIODS = (14, 30, 60, 90)
# one player gaining this much of a resource from one source in one day is not gameplay:
# a bug, a hack or a big manual grant. Those rows are listed on their own and kept out of
# the economy charts (one 3.5B row would flatten every normal day to zero).
SPIKE = {"diamonds": 50_000, "coins": 300_000_000, "dna": 20_000_000}
CACHE_SECONDS = 300
WEEKDAYS = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")

ACTION_LABELS = {
    "hunt": "شکار", "arena_attack": "حمله آرنا", "raid_attack": "حمله رید", "feed": "تغذیه",
    "train": "تمرین", "collect": "برداشت ساختمون", "dispatch": "اعزام", "dispatch_done": "پایان اعزام",
    "worldboss_hit": "ضربه به غول", "duel_win": "برد نبرد گروهی", "duel_loss": "باخت نبرد گروهی",
    "fusion": "ادغام", "word_reward": "جایزه‌ی کلمه", "group_jackpot": "جک‌پات گروه",
    "energy_capsule": "کپسول انرژی", "energy_spring": "چشمه‌ی انرژی", "energy_refill": "پر کردن انرژی",
    "diamond_vein": "رگه‌ی الماس", "guardian_challenge": "چالش محافظ", "guardian_stipend": "حقوق محافظ",
    "heist": "شبیخون", "wheel_spin": "گردونه", "wheel_gold": "گردونه‌ی طلایی", "story_food": "غذای داستان", "bank_withdrawn": "برداشت بانک",
    "bank_received": "واریز بانک", "gold_transfer_received": "انتقال طلا", "live_battle_win": "برد نبرد زنده",
    "free_silver_box": "باکس رایگان حماسی", "free_bronze_box": "باکس رایگان نایاب",
}


def _source_labels() -> dict:
    from game.ledger import SOURCE_LABELS

    extra = {
        "dungeon": "سیاه‌چال", "merchant": "تاجر", "blackmarket": "بازار سیاه", "melt": "ذوب",
        "arena_chest": "صندوق آرنا", "alliance_war": "جنگ اتحاد", "alliance_bonus": "پاداش اتحاد",
        "recycle": "بازیافت", "newbie": "تقویم تازه‌وارد", "hunt_encounter": "رویداد شکار",
        "daily": "جایزه‌ی روزانه", "worldboss": "غول سرگردان", "pass": "پاس", "mugen_tower": "برج موگن",
    }
    return {**extra, **SOURCE_LABELS}


# ── small helpers ─────────────────────────────────────────────────────────────
def _jalali(d: datetime.date) -> tuple[int, int, int]:
    from game.battlepass import gregorian_to_jalali

    return gregorian_to_jalali(d.year, d.month, d.day)


def _label(d: datetime.date) -> str:
    _, m, dd = _jalali(d)
    return f"{m}/{dd}"


def _full(d: datetime.date) -> str:
    y, m, dd = _jalali(d)
    return f"{WEEKDAYS[d.weekday()]} {y}/{m:02d}/{dd:02d}"


def _r(x, nd=1):
    return None if x is None else round(float(x), nd)


def _pct_change(now, before):
    if before in (None, 0) or now is None:
        return None
    return round(100.0 * (now - before) / before, 1)


def _rolling(vals: list, k: int = 7) -> list:
    out = []
    for i in range(len(vals)):
        win = [v for v in vals[max(0, i - k + 1): i + 1] if v is not None]
        out.append(round(sum(win) / len(win), 1) if len(win) >= min(k, i + 1) and win else None)
    return out


def _top_series(rows: dict[str, dict[str, float]], isos: list[str], keep: int, labels: dict) -> list[dict]:
    """{key: {iso: value}} → the `keep` biggest keys as series, the rest folded into «سایر».

    Totals may be negative (gold «مبادله» net); ranking uses absolute size so a large
    sink still shows up instead of disappearing behind positive sources."""
    totals = sorted(((sum(v.values()), k) for k, v in rows.items()), key=lambda x: -abs(x[0]))
    totals = [(t, k) for t, k in totals if t != 0]
    out = [{"key": k, "name": labels.get(k, k), "total": t, "data": [rows[k].get(i, 0) for i in isos]}
           for t, k in totals[:keep]]
    rest = [k for _, k in totals[keep:]]
    if rest:
        out.append({"key": "_other", "name": f"سایر ({len(rest)})", "total": sum(t for t, _ in totals[keep:]),
                    "data": [sum(rows[k].get(i, 0) for k in rest) for i in isos]})
    return out


# ── sections ──────────────────────────────────────────────────────────────────
def _activity(days: list[datetime.date]) -> dict:
    from bio_lab.models import ActivityHour

    ext = A._days(len(days) + 6, days[-1])
    dau_map, approx = A._dau(ext)
    dau_ext = [dau_map[d.isoformat()] for d in ext]
    roll = _rolling(dau_ext)[6:]
    isos = [d.isoformat() for d in days]
    depth = {r["day"]: r for r in ActivityHour.objects.filter(day__in=isos).values("day")
             .annotate(rows=Count("id"), users=Count("user_id", distinct=True))}
    pv = dict(ActivityHour.objects.filter(day__in=isos, private=True).values_list("day")
              .annotate(n=Count("user_id", distinct=True)))
    return {
        "dau": [dau_map[i] for i in isos],
        "avg7": roll,
        "approx": [i in approx for i in isos],
        "hours": [_r(depth[i]["rows"] / depth[i]["users"], 2) if i in depth and depth[i]["users"] else None
                  for i in isos],
        "private": [pv.get(i, 0) for i in isos],
    }


def _new_players(days: list[datetime.date], today: datetime.date) -> dict:
    invited = A._new_by_day(days, referred_by__isnull=False)
    all_new = A._new_by_day(days)
    d1 = []
    for d in days:
        if d + datetime.timedelta(days=1) < today:
            ids = A._cohort_ids(d)
            d1.append(_r(A._pct(A._returned(ids, d + datetime.timedelta(days=1)), len(ids))))
        else:
            d1.append(None)
    isos = [d.isoformat() for d in days]
    return {
        "invited": [invited[i] for i in isos],
        "organic": [all_new[i] - invited[i] for i in isos],
        "total": [all_new[i] for i in isos],
        "d1": d1,
    }


def _retention() -> dict:
    r = A.retention(14)
    return {
        "cohorts": [{"label": _label(c["day"]), "full": _full(c["day"]), "new": c["new"],
                     "d1": _r(c["d1"]), "d3": _r(c["d3"]), "d7": _r(c["d7"])} for c in r["cohorts"]],
        "d1": _r(r["d1"]), "d3": _r(r["d3"]), "d7": _r(r["d7"]),
        "funnel": [{"name": n, "value": v} for n, v in r["funnel"]],
        "recent": r["recent"],
        "buckets": [{"name": f"سطح {n}", "value": v} for n, v in r["buckets"]],
        "churn": {"prev7": r["prev7"], "kept": r["kept"], "lost": r["lost"], "came": r["came"]},
    }


def _money(n: int, days: list[datetime.date]) -> dict:
    from bio_lab.models import PurchaseRequest

    m = A.money(n)
    since = A._start_of(days[0])
    split = (PurchaseRequest.objects.filter(status="approved", reviewed_at__gte=since)
             .aggregate(sub=Sum("price_toman", filter=~Q(subscription_tier="")),
                        sub_n=Count("id", filter=~Q(subscription_tier="")),
                        pack=Sum("price_toman", filter=Q(subscription_tier="")),
                        pack_n=Count("id", filter=Q(subscription_tier=""))))
    tz = timezone.get_current_timezone()
    sub_by = {r["d"].isoformat(): r["t"] or 0 for r in
              PurchaseRequest.objects.filter(status="approved", reviewed_at__gte=since).exclude(subscription_tier="")
              .annotate(d=TruncDate("reviewed_at", tzinfo=tz)).values("d").annotate(t=Sum("price_toman"))
              if r["d"]}
    isos = [d.isoformat() for d in days]
    toman = [s["toman"] for s in m["series"]]
    sub = [sub_by.get(i, 0) for i in isos]
    return {
        "toman": toman, "count": [s["n"] for s in m["series"]],
        "sub": sub, "pack": [t - s for t, s in zip(toman, sub)],
        "today": m["today"], "yday": m["yday"], "w7": m["w7"], "wp7": m["wp7"], "w30": m["w30"],
        "arppu30": round(m["arppu30"]), "conv30": _r(m["conv30"], 2), "mau": m["mau"],
        "ever_buyers": m["ever_buyers"], "pending": m["pending"], "subs": m["subs"],
        "split": {k: v or 0 for k, v in split.items()},
        "totals": m["totals"], "week_ago": m["week_ago"], "active7": m["active7"],
        "avg": {k: round(v) for k, v in m["avg"].items()}, "median": m["median"],
    }


def _economy(days: list[datetime.date]) -> dict:
    from bio_lab.models import DailyResourceGain, StatSnapshot

    isos = [d.isoformat() for d in days]
    prev_iso = (days[0] - datetime.timedelta(days=1)).isoformat()
    snaps = {s.day: s for s in StatSnapshot.objects.filter(day__gte=prev_iso)}

    def series(field):
        return [getattr(snaps[i], field) if i in snaps else None for i in isos]

    def delta(field):
        out, prev = [], getattr(snaps[prev_iso], field) if prev_iso in snaps else None
        for i in isos:
            cur = getattr(snaps[i], field) if i in snaps else None
            out.append(cur - prev if (cur is not None and prev is not None) else None)
            prev = cur
        return out

    labels = _source_labels()
    spike_q = Q(diamonds__gte=SPIKE["diamonds"]) | Q(coins__gte=SPIKE["coins"]) | Q(dna__gte=SPIKE["dna"])
    spikes = list(DailyResourceGain.objects.filter(spike_q, day__in=isos)
                  .order_by("-day", "-diamonds").values("user_id", "day", "source", "coins", "dna", "diamonds")[:40])
    if spikes:
        from bio_lab.models import User
        from panel.gainers import plain_name

        names = {u.id: (plain_name(u), u.is_banned) for u in User.objects.filter(id__in={r["user_id"] for r in spikes})}
        for r in spikes:
            r["name"], r["banned"] = names.get(r["user_id"], ("(حذف‌شده)", False))
            r["source_label"] = labels.get(r["source"], r["source"])
    from game.ledger import exchange_net_coins

    rows = (DailyResourceGain.objects.filter(day__in=isos).exclude(spike_q).values("day", "source")
            .annotate(c=Sum("coins"), d=Sum("dna"), g=Sum("diamonds")))
    by = {"coins": {}, "dna": {}, "diamonds": {}}
    for r in rows:
        for field, key in (("coins", "c"), ("dna", "d"), ("diamonds", "g")):
            v = r[key] or 0
            if field == "coins" and r["source"] == "exchange":
                v = exchange_net_coins(r["c"] or 0, r["d"] or 0)
            if v != 0:
                by[field].setdefault(r["source"], {})[r["day"]] = v
    minted = {f: [sum(src.get(i, 0) for src in by[f].values()) for i in isos] for f in by}
    net = {f: delta(f2) for f, f2 in (("coins", "coins"), ("dna", "dna"), ("diamonds", "diamonds"))}
    spent = {f: [(m - d) if d is not None else None for m, d in zip(minted[f], net[f])] for f in by}
    return {
        "coins": series("coins"), "dna": series("dna"), "diamonds": series("diamonds"),
        "users": series("users"), "creatures": series("creatures"),
        "net": net, "minted": minted, "spent": spent,
        "sources": {f: _top_series(by[f], isos, 7, labels) for f in by},
        "spikes": spikes, "spike_limits": SPIKE,
    }


def _actions(days: list[datetime.date], dau: list[int]) -> dict:
    from bio_lab.models import ActionHour, DailyActionLog

    isos = [d.isoformat() for d in days]
    rows: dict[str, dict[str, int]] = {}
    seen = set()
    for r in ActionHour.objects.filter(day__in=isos).values("day", "action").annotate(n=Sum("count")):
        rows.setdefault(r["action"], {})[r["day"]] = r["n"] or 0
        seen.add(r["day"])
    missing = [i for i in isos if i not in seen]
    if missing:   # before the hourly table existed: the per-player daily counters
        for r in DailyActionLog.objects.filter(day__in=missing).values("day", "action").annotate(n=Sum("count")):
            rows.setdefault(r["action"], {})[r["day"]] = r["n"] or 0
    total = [sum(a.get(i, 0) for a in rows.values()) for i in isos]
    return {
        "series": _top_series(rows, isos, 7, ACTION_LABELS),
        "total": total,
        "per_player": [_r(t / u, 1) if u else None for t, u in zip(total, dau)],
        "table": sorted(({"name": ACTION_LABELS.get(k, k), "key": k,
                          "week": sum(v.get(i, 0) for i in isos[-7:]),
                          "prev": sum(v.get(i, 0) for i in isos[-14:-7])} for k, v in rows.items()),
                        key=lambda x: -x["week"]),
    }


def _buttons(days: list[datetime.date]) -> dict:
    from bio_lab.models import ButtonClick

    isos = [d.isoformat() for d in days]
    per_day = dict(ButtonClick.objects.filter(day__in=isos).values_list("day").annotate(n=Sum("count")))
    week = isos[-7:]
    agg = list(ButtonClick.objects.filter(day__in=week).values("key").annotate(n=Sum("count")).order_by("-n"))
    menus = [r for r in agg if r["key"].startswith("menu:")]
    return {
        "per_day": [per_day.get(i, 0) for i in isos],
        "top": [{"name": r["key"], "value": r["n"]} for r in agg[:15]],
        "low_menus": [{"name": r["key"][5:], "value": r["n"]} for r in sorted(menus, key=lambda r: r["n"])[:10]],
        "week_total": sum(r["n"] for r in agg),
    }


def _battles(days: list[datetime.date]) -> dict:
    from bio_lab.models import AttackLog

    tz = timezone.get_current_timezone()
    rows = {r["d"].isoformat(): r for r in AttackLog.objects.filter(created_at__gte=A._start_of(days[0]))
            .annotate(d=TruncDate("created_at", tzinfo=tz)).values("d")
            .annotate(n=Count("id"), won=Count("id", filter=Q(attacker_won=True)),
                      fake=Count("id", filter=Q(is_fake_defender=True)),
                      players=Count("attacker_id", distinct=True), loot=Sum("loot_gold")) if r["d"]}
    isos = [d.isoformat() for d in days]
    g = lambda i, k: (rows.get(i) or {}).get(k) or 0  # noqa: E731
    return {
        "count": [g(i, "n") for i in isos],
        "players": [g(i, "players") for i in isos],
        "win": [_r(A._pct(g(i, "won"), g(i, "n"))) for i in isos],
        "fake": [_r(A._pct(g(i, "fake"), g(i, "n"))) for i in isos],
        "loot": [g(i, "loot") for i in isos],
    }


def _health(days: list[datetime.date]) -> dict:
    from bio_lab.models import MiniAppError, User

    tz = timezone.get_current_timezone()
    since = A._start_of(days[0])
    rows = {}
    for r in (MiniAppError.objects.filter(created_at__gte=since).annotate(d=TruncDate("created_at", tzinfo=tz))
              .values("d", "kind").annotate(n=Count("id"))):
        if r["d"]:
            rows.setdefault(r["kind"], {})[r["d"].isoformat()] = r["n"]
    isos = [d.isoformat() for d in days]
    week = timezone.now() - datetime.timedelta(days=7)
    common = list(MiniAppError.objects.filter(created_at__gte=week).values("kind", "where", "message")
                  .annotate(n=Count("id")).order_by("-n")[:8])
    return {
        "server": [rows.get("server", {}).get(i, 0) for i in isos],
        "client": [rows.get("client", {}).get(i, 0) for i in isos],
        "bot": [rows.get("bot", {}).get(i, 0) for i in isos],
        "common": common,
        "banned": User.objects.filter(is_banned=True).count(),
    }


def _growth() -> dict:
    g = A.growth(14)
    return {k: g[k] for k in ("referral", "groups", "alliances", "newbie", "wars", "duels")}


# ── the verdict: what moved and what is wrong ─────────────────────────────────
def _more_less(ch: float) -> str:
    """«12% بیشتر» — a signed number reads backwards inside RTL text, so the sign is a word."""
    return f"{abs(ch):.0f}% {'بیشتر' if ch >= 0 else 'کمتر'}"


def _verdict(d: dict) -> list[dict]:
    out = []

    def add(level, title, text):
        out.append({"level": level, "title": title, "text": text})

    act, new, money, ret, eco, health = d["activity"], d["new"], d["money"], d["retention"], d["economy"], d["health"]
    avg = [v for v in act["avg7"] if v is not None]
    if len(avg) >= 8:
        now, before = avg[-2], avg[-9] if len(avg) >= 9 else avg[0]   # whole days only
        ch = _pct_change(now, before)
        if ch is not None:
            if ch <= -10:
                add("bad", "فعال‌ها دارن کم می‌شن", f"میانگین 7 روزه‌ی بازیکن فعال {abs(ch):.0f}% پایین‌تر از هفته‌ی قبله ({before:,.0f} ← {now:,.0f}).")
            elif ch >= 10:
                add("good", "فعال‌ها رشد کردن", f"میانگین 7 روزه‌ی بازیکن فعال {ch:.0f}% بالاتر از هفته‌ی قبله ({before:,.0f} ← {now:,.0f}).")
            else:
                add("flat", "تعداد فعال‌ها ثابته", f"میانگین 7 روزه {now:,.0f} نفره — {_more_less(ch)} از هفته‌ی قبل.")
    nw, np_ = sum(new["total"][-8:-1]), sum(new["total"][-15:-8])
    ch = _pct_change(nw, np_)
    if ch is not None and abs(ch) >= 15:
        add("good" if ch > 0 else "bad", "ورودی تازه‌واردها " + ("بیشتر شده" if ch > 0 else "کم شده"),
            f"7 روز اخیر {nw:,} تازه‌وارد، هفته‌ی قبلش {np_:,} — {_more_less(ch)}.")
    if ret["d1"] is not None:
        if ret["d1"] < 25:
            add("bad", "برگشت روز اول پایینه", f"فقط {ret['d1']:.0f}% تازه‌واردها فردا برمی‌گردن — آموزش و اولین دقیقه‌های بازی رو باید ساده‌تر و جذاب‌تر کرد.")
        elif ret["d1"] >= 40:
            add("good", "برگشت روز اول خوبه", f"{ret['d1']:.0f}% تازه‌واردها فرداش برمی‌گردن.")
    if ret["d7"] is not None and ret["d7"] < 8:
        add("warn", "ماندگاری هفته‌ی اول ضعیفه", f"فقط {ret['d7']:.0f}% تازه‌واردها روز هفتم هنوز بازی می‌کنن.")
    funnel = {f["name"]: f["value"] for f in ret["funnel"]}
    if funnel.get("ثبت‌نام") and funnel.get("آموزش") is not None:
        p = 100.0 * funnel["آموزش"] / funnel["ثبت‌نام"]
        if p < 60:
            add("warn", "خیلی‌ها آموزش رو تموم نمی‌کنن", f"فقط {p:.0f}% ثبت‌نامی‌ها آموزش رو کامل کردن.")
    w7, wp7 = money["w7"]["toman"], money["wp7"]["toman"]
    ch = _pct_change(w7, wp7)
    if ch is not None and abs(ch) >= 15:
        add("good" if ch > 0 else "bad", "فروش " + ("بالا رفته" if ch > 0 else "پایین اومده"),
            f"7 روز اخیر {w7:,} تومان، هفته‌ی قبلش {wp7:,} — {_more_less(ch)}.")
    elif w7 == 0 and wp7 == 0:
        add("warn", "فروشی ثبت نشده", "دو هفته‌ی اخیر هیچ خرید تأییدشده‌ای نبوده.")
    if money["pending"]:
        add("warn", "رسید منتظر بررسی", f"{money['pending']} رسید خرید منتظر تأیید توئه.")
    if money["conv30"] is not None and money["conv30"] < 1:
        add("warn", "نرخ خرید پایینه", f"از فعال‌های 30 روز فقط {money['conv30']:.2f}% خرید کردن.")
    dia = [v for v in eco["net"]["diamonds"] if v is not None]
    if len(dia) >= 3:
        tot = eco["diamonds"][-1] or next((v for v in reversed(eco["diamonds"]) if v), 0)
        grow = sum(dia[-7:])
        if tot and grow > 0.25 * tot:
            add("bad", "تورم الماس", f"کل الماس بازی توی 7 روز {grow:,} زیاد شده (بیش از 25% کل). منبع‌ها رو در نمودار «الماس از کجا میاد» ببین.")
    if eco["spikes"]:
        users = {r["user_id"] for r in eco["spikes"]}
        dia = sum(r["diamonds"] for r in eco["spikes"])
        add("bad", "جهش مشکوک منابع", f"{len(eco['spikes'])} مورد دریافت غیرعادی از {len(users)} بازیکن"
            + (f" (جمعاً {dia:,} الماس)" if dia else "") + " — لیستش پایین بخش اقتصاده؛ از نمودارها کنار گذاشته شدن.")
    src = eco["sources"]["diamonds"]
    if src:
        admin = next((s for s in src if s["key"] == "admin"), None)
        total = sum(s["total"] for s in src)
        if admin and total and admin["total"] > 0.3 * total:
            add("warn", "بیشتر الماس از اعطای ادمین اومده", f"{100 * admin['total'] / total:.0f}% الماس این بازه از شارژ ادمین بوده.")
    bot_errs = health.get("bot") or [0]
    errs = health["server"][-1] + health["client"][-1] + bot_errs[-1]
    week_avg = (sum(health["server"][-8:-1]) + sum(health["client"][-8:-1]) + sum(bot_errs[-8:-1])) / 7
    if errs >= 20 and errs > 2 * max(week_avg, 1):
        add("bad", "خطاهای مینی‌اپ زیاد شده", f"امروز {errs} خطا، میانگین هفته {week_avg:.0f}.")
    ch = d["retention"]["churn"]
    if ch["prev7"]:
        lost = 100.0 * ch["lost"] / ch["prev7"]
        if lost > 60:
            add("warn", "ریزش هفتگی بالاست", f"{lost:.0f}% فعال‌های هفته‌ی قبل این هفته نیومدن ({ch['lost']:,} نفر).")
    order = {"bad": 0, "warn": 1, "flat": 2, "good": 3}
    return sorted(out, key=lambda x: order[x["level"]])


# ── entry point ───────────────────────────────────────────────────────────────
def build(n: int = 30, fresh: bool = False) -> dict:
    n = n if n in PERIODS else 30
    key = f"panel_stats:v3:{n}"
    if not fresh:
        hit = cache.get(key)
        if hit is not None:
            return hit
    today = A._today()
    days = A._days(n)
    activity = _activity(days)
    trend = A.trend(7)
    data = {
        "n": n,
        "generated": timezone.localtime().strftime("%H:%M"),
        "today_full": _full(today),
        "labels": [_label(d) for d in days],
        "full": [_full(d) for d in days],
        "activity": activity,
        "kpi": {"wau": trend["wau"], "mau": trend["mau"], "stickiness": _r(trend["stickiness"])},
        "new": _new_players(days, today),
        "hourly": A.hourly(today),
        "retention": _retention(),
        "money": _money(n, days),
        "economy": _economy(days),
        "actions": _actions(days, activity["dau"]),
        "buttons": _buttons(days),
        "battles": _battles(days),
        "health": _health(days),
        "growth": _growth(),
    }
    data["hourly"]["day"] = data["hourly"]["day"].isoformat()
    data["verdict"] = _verdict(data)
    cache.set(key, data, CACHE_SECONDS)
    return data

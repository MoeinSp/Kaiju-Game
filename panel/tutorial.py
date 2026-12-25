"""«مقایسه‌ی آموزش»: two groups of newcomers side by side (owner, 2026-12-25): did the new tutorial, or the new
ad, bring players further? A group is one ad campaign or everybody who joined between two days.

`User.story_step` says how far a player got, but until 2026-12-23 only one finished step was counted per visit to the
menu, and an older group had more time. So the page also shows real deeds of the first days (hunts, coming back),
which were always written down, and, from the first `StoryStep` row on, what was reached within 24 hours / 3 days.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
from math import sqrt

from django.db.models import Count, Min
from django.db.models.functions import Coalesce
from django.utils import timezone

from bio_lab.models import ActivityHour, AdCampaign, AttackLog, Building, DailyActionLog, StoryStep, User
from game.story import CHAPTERS, STORY_QUESTS

NEW_TUTORIAL = date(2026, 12, 24)   # the first whole day of the step-by-step tutorial
OLD_WEEK = (date(2026, 12, 16), date(2026, 12, 22))
TITLES = [q["title"].translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")) for q in STORY_QUESTS]
SMALL = 100   # fewer players than this: the page says so
GONE_DAYS = 2   # not seen for this long = stopped there
ENDS = {c: sum(q["chapter"] <= c for q in STORY_QUESTS) for c in CHAPTERS}   # steps done at the end of each chapter


def _start(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min))


def _day(raw, default: date) -> date:
    try:
        return date.fromisoformat((raw or "").strip())
    except ValueError:
        return default


def read_side(get, side: str) -> dict:
    """What the form asked for: {"campaign": row or None, "from", "to"}. Nothing asked = before / after the new tutorial."""
    today = timezone.localdate()
    first, last = OLD_WEEK if side == "a" else (NEW_TUTORIAL, today)
    raw = (get.get(side) or "").strip()
    row = AdCampaign.objects.filter(id=int(raw)).first() if raw.isascii() and raw.isdigit() else None
    first, last = _day(get.get(f"{side}_from"), first), _day(get.get(f"{side}_to"), last)
    if first > last:
        first, last = last, first
    return {"side": side, "campaign": row, "from": first.isoformat(), "to": last.isoformat(),
            "label": row.name if row else f"{first:%Y/%m/%d} تا {last:%Y/%m/%d}"}


def _players(side: dict) -> list[dict]:
    qs = User.objects.filter(is_banned=False).annotate(joined=Coalesce("started_at", "created_at"))
    if side["campaign"]:
        qs = qs.filter(ad_arrival__campaign=side["campaign"])
    else:
        qs = qs.filter(joined__gte=_start(date.fromisoformat(side["from"])),
                       joined__lt=_start(date.fromisoformat(side["to"]) + timedelta(days=1)))
    return list(qs.values("id", "joined", "story_step", "last_active_day"))


def measure(side: dict, now=None) -> dict:
    """{"total", "n", "values": {key: (how many, out of)}, "reached": [% per step], "stops": [...]}"""
    now = now or timezone.now()
    today = timezone.localtime(now).date()
    everyone = _players(side)
    people = [p for p in everyone if now - p["joined"] >= timedelta(days=1)]   # the others are still at it
    ids = [p["id"] for p in people]
    for p in people:
        p["day"] = timezone.localtime(p["joined"]).date()

    days: dict[int, set[str]] = {}
    for uid, day in ActivityHour.objects.filter(user_id__in=ids).values_list("user_id", "day").distinct():
        days.setdefault(uid, set()).add(day)
    hunts: dict[int, dict[str, int]] = {}
    for uid, day, n in DailyActionLog.objects.filter(user_id__in=ids, action="hunt").values_list("user_id", "day", "count"):
        hunts.setdefault(uid, {})[day] = n
    mine = set(Building.objects.filter(owner_id__in=ids, building_type="gold_collector", level__gte=1).values_list("owner_id", flat=True))
    arena = set(AttackLog.objects.filter(attacker_id__in=ids).values_list("attacker_id", flat=True).distinct())

    def seen(p, *after) -> bool:
        got = days.get(p["id"], set()) | {p["last_active_day"]}
        return any((p["day"] + timedelta(days=k)).isoformat() in got for k in after)

    def early_hunts(p) -> int:
        got = hunts.get(p["id"], {})
        return sum(got.get((p["day"] + timedelta(days=k)).isoformat(), 0) for k in (0, 1))

    def share(rows, test) -> tuple[int, int]:
        rows = list(rows)
        return sum(1 for p in rows if test(p)), len(rows)

    values = {"start": share(people, lambda p: p["story_step"] >= 1)}
    for c, end in ENDS.items():
        values[f"ch{c}"] = share(people, lambda p, end=end: p["story_step"] >= end)
    # whole days only: the day after joining must be over
    values["day1"] = share((p for p in people if p["day"] + timedelta(days=1) < today), lambda p: seen(p, 1))
    values["day3"] = share((p for p in people if p["day"] + timedelta(days=3) < today), lambda p: seen(p, 1, 2, 3))
    values["hunt5"] = share((p for p in people if p["day"] + timedelta(days=1) < today), lambda p: early_hunts(p) >= 5)
    values["mine"] = share(people, lambda p: p["id"] in mine)
    values["arena"] = share(people, lambda p: p["id"] in arena)

    since = StoryStep.objects.aggregate(at=Min("at"))["at"]
    times: dict[tuple[int, int], datetime] = {}
    if since:
        times = {(u, s): at for u, s, at in StoryStep.objects.filter(user_id__in=ids, step__in=(ENDS[1], ENDS[2])).values_list("user_id", "step", "at")}
    for key, step, span in (("fast1", ENDS[1], timedelta(days=1)), ("fast2", ENDS[2], timedelta(days=3))):
        rows = [p for p in people if since and p["joined"] >= since and now - p["joined"] >= span]
        values[key] = share(rows, lambda p, step=step, span=span: (at := times.get((p["id"], step))) is not None and at - p["joined"] <= span)

    n = len(people)
    left_from = (today - timedelta(days=GONE_DAYS)).isoformat()
    gone = Counter(p["story_step"] for p in people if p["story_step"] < len(STORY_QUESTS) and (p["last_active_day"] or "") < left_from)
    return {
        "total": len(everyone), "n": n, "values": values,
        "reached": [round(100 * sum(1 for p in people if p["story_step"] >= s) / n, 1) if n else 0 for s in range(1, len(STORY_QUESTS) + 1)],
        "stops": [{"step": s + 1, "title": TITLES[s], "n": k, "pct": round(100 * k / n, 1)} for s, k in gone.most_common(5)] if n else [],
    }


ROWS = [
    ("پیشروی در آموزش", "", [
        ("start", "شکستن اولین تخم", ""),
        *((f"ch{c}", f"تموم کردن فصل {c}", CHAPTERS[c][0]) for c in CHAPTERS),
    ]),
    ("کارهای واقعی توی بازی", "برای همه، چه قبل از آموزش جدید چه بعدش، یکسان ثبت شده؛ برای مقایسه مطمئن‌تره.", [
        ("day1", "برگشتن روز بعد", ""),
        ("day3", "برگشتن تا 3 روز", ""),
        ("hunt5", "5 شکار توی دو روز اول", ""),
        ("mine", "ساختن جمع‌کننده‌ی طلا", ""),
        ("arena", "حداقل یه جنگ آرنا", ""),
    ]),
    ("سرعت پیشروی", "زمان مرحله‌ها از 25 دسامبر 2026 به بعد ثبت می‌شه؛ برای بازیکن‌های قدیمی‌تر خالیه.", [
        ("fast1", "فصل 1 توی 24 ساعت", ""),
        ("fast2", "فصل 2 توی 3 روز", ""),
    ]),
]


def _pct(got: tuple[int, int]) -> float | None:
    return round(100 * got[0] / got[1], 1) if got[1] else None


def sure(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Is the difference bigger than chance (95%, two proportions)?"""
    if min(a[1], b[1]) < 20:
        return False
    both = (a[0] + b[0]) / (a[1] + b[1])
    err = sqrt(both * (1 - both) * (1 / a[1] + 1 / b[1]))
    return err > 0 and abs(a[0] / a[1] - b[0] / b[1]) > 1.96 * err


def compare(get) -> dict:
    a, b = read_side(get, "a"), read_side(get, "b")
    a["m"], b["m"] = measure(a), measure(b)
    groups = []
    for title, note, rows in ROWS:
        out = []
        for key, label, sub in rows:
            va, vb = a["m"]["values"][key], b["m"]["values"][key]
            pa, pb = _pct(va), _pct(vb)
            diff = round(pb - pa, 1) if pa is not None and pb is not None else None
            out.append({"label": label, "sub": sub, "a": pa, "b": pb, "a_n": va[1], "b_n": vb[1], "diff": diff,
                        "diff_text": "" if diff is None else f"{diff:+g}", "sure": sure(va, vb)})
        groups.append({"title": title, "note": note, "rows": out})
    return {
        "sides": [a, b], "groups": groups, "small": min(a["m"]["n"], b["m"]["n"]) < SMALL, "small_n": SMALL,
        "steps": [{"n": i + 1, "title": TITLES[i], "chapter": q["chapter"], "a": a["m"]["reached"][i], "b": b["m"]["reached"][i]}
                  for i, q in enumerate(STORY_QUESTS)],
        "campaigns": AdCampaign.objects.annotate(people=Count("arrivals")).order_by("-created_at", "-id"),
        "gone_days": GONE_DAYS,
    }


def chapters_of(users) -> list[dict]:
    """[{chapter, n, pct}] for one campaign's card on the ads page."""
    users = list(users)
    out = []
    for c, end in ENDS.items():
        k = sum(1 for u in users if u.story_step >= end)
        out.append({"chapter": c, "n": k, "pct": round(100 * k / len(users), 1) if users else 0})
    return out

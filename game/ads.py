"""Paid acquisition: force-join API keys, force-join links, and banner links.

The public /api/started/ key stays valid. The panel can also mint a personal key
for one partner, plus start links for a force-join deal that does not call the
API and for a banner. Each source keeps its own arrivals, play quality, and
three scores — after 1 day, 3 days, and 7 days — and, once a price is set,
a cost comparison against the other priced campaigns.
"""

from __future__ import annotations

import hmac
import os
import secrets
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db import IntegrityError
from django.db.models import Sum
from django.utils import timezone

from bio_lab.models import ActivityHour, AdArrival, AdCampaign, AdOpen, Creature, PurchaseRequest, User
from game.creature import GameError
from game.lab import level_for_xp
from game.purchase import REAL_SALES

KIND_LABELS = {
    AdCampaign.KIND_API_PUBLIC: "API عمومی",
    AdCampaign.KIND_API_PERSONAL: "API شخصی",
    AdCampaign.KIND_FORCE_JOIN: "لینک جوین اجباری",
    AdCampaign.KIND_BANNER: "لینک بنر",
}
LINK_PREFIX = {
    AdCampaign.KIND_FORCE_JOIN: "fj_",
    AdCampaign.KIND_BANNER: "bn_",
}
API_KINDS = {AdCampaign.KIND_API_PUBLIC, AdCampaign.KIND_API_PERSONAL}
LINK_KINDS = {AdCampaign.KIND_FORCE_JOIN, AdCampaign.KIND_BANNER}
API_FRESH_HOURS = 72

_key_cache: tuple[float, list[tuple[str, int]]] | None = None


def public_base_url() -> str:
    base = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("WEBHOOK_URL") or "").rstrip("/")
    if base:
        return base
    panel = (os.environ.get("ADMIN_PANEL_URL") or "").rstrip("/")
    if panel.endswith("/panel"):
        return panel[: -len("/panel")]
    return panel


def api_endpoint() -> str:
    base = public_base_url()
    return f"{base}/api/started/" if base else "/api/started/"


def _new_code() -> str:
    for _ in range(8):
        code = secrets.token_hex(4)
        if not AdCampaign.objects.filter(code=code).exists():
            return code
    raise GameError("ساخت کد کمپین ناموفق بود.")


def _new_key() -> str:
    for _ in range(8):
        key = secrets.token_urlsafe(24)
        if not AdCampaign.objects.filter(api_key=key).exists():
            return key
    raise GameError("ساخت کلید ناموفق بود.")


def invalidate_key_cache() -> None:
    global _key_cache
    _key_cache = None


def ensure_public_campaign() -> AdCampaign:
    """The shared key. Prefer the existing env key so partners already using it keep working."""
    from config import AD_API_KEY

    row = AdCampaign.objects.filter(kind=AdCampaign.KIND_API_PUBLIC).order_by("id").first()
    if row is not None:
        if AD_API_KEY and row.api_key != AD_API_KEY and not AdCampaign.objects.filter(api_key=AD_API_KEY).exists():
            # Env is the key partners were already given. Keep the row aligned with it.
            row.api_key = AD_API_KEY
            row.save(update_fields=["api_key"])
            invalidate_key_cache()
        return row
    key = AD_API_KEY or _new_key()
    row = AdCampaign.objects.create(
        name="API عمومی جوین اجباری",
        kind=AdCampaign.KIND_API_PUBLIC,
        code=_new_code(),
        api_key=key,
    )
    invalidate_key_cache()
    return row


def create_campaign(kind: str, name: str, price_toman: int = 0, note: str = "") -> AdCampaign:
    name = (name or "").strip()
    if kind not in (AdCampaign.KIND_API_PERSONAL, AdCampaign.KIND_FORCE_JOIN, AdCampaign.KIND_BANNER):
        raise GameError("نوع کمپین نامعتبر است.")
    if not name:
        raise GameError("اسم کمپین لازمه.")
    if price_toman < 0:
        raise GameError("قیمت نمی‌تونه منفی باشه.")
    row = AdCampaign.objects.create(
        name=name[:80],
        kind=kind,
        code=_new_code(),
        api_key=_new_key() if kind == AdCampaign.KIND_API_PERSONAL else None,
        price_toman=int(price_toman),
        note=(note or "").strip()[:200],
    )
    invalidate_key_cache()
    return row


def update_campaign(campaign_id: int, name: str, price_toman: int, note: str = "") -> AdCampaign:
    """Edit what the operator typed. The link and the key stay, so running ads keep counting."""
    row = _campaign(campaign_id)
    name = (name or "").strip()
    if not name:
        raise GameError("اسم کمپین لازمه.")
    if price_toman < 0:
        raise GameError("قیمت نمی‌تونه منفی باشه.")
    row.name, row.price_toman, row.note = name[:80], int(price_toman), (note or "").strip()[:200]
    row.save(update_fields=["name", "price_toman", "note"])
    return row


def set_active(campaign_id: int, active: bool) -> AdCampaign:
    row = _campaign(campaign_id)
    if row.kind == AdCampaign.KIND_API_PUBLIC and not active:
        raise GameError("API عمومی را نمی‌شود خاموش کرد.")
    if row.archived_at and active:
        raise GameError("اول کمپین را از بایگانی دربیار.")
    row.is_active = bool(active)
    row.save(update_fields=["is_active"])
    invalidate_key_cache()
    return row


def archive_campaign(campaign_id: int) -> AdCampaign:
    row = _campaign(campaign_id)
    if row.kind == AdCampaign.KIND_API_PUBLIC:
        raise GameError("API عمومی را نمی‌شود بایگانی کرد.")
    if row.archived_at:
        return row
    row.archived_at = timezone.now()
    row.is_active = False
    row.save(update_fields=["archived_at", "is_active"])
    invalidate_key_cache()
    return row


def unarchive_campaign(campaign_id: int) -> AdCampaign:
    row = _campaign(campaign_id)
    row.archived_at = None
    row.is_active = True
    row.save(update_fields=["archived_at", "is_active"])
    invalidate_key_cache()
    return row


def delete_campaign(campaign_id: int) -> str:
    row = _campaign(campaign_id)
    if row.kind == AdCampaign.KIND_API_PUBLIC:
        raise GameError("API عمومی را نمی‌شود حذف کرد.")
    name = row.name
    row.delete()
    invalidate_key_cache()
    return name


def rotate_personal_key(campaign_id: int) -> AdCampaign:
    row = _campaign(campaign_id)
    if row.kind != AdCampaign.KIND_API_PERSONAL:
        raise GameError("فقط کلید شخصی عوض می‌شود.")
    row.api_key = _new_key()
    row.save(update_fields=["api_key"])
    invalidate_key_cache()
    return row


def _campaign(campaign_id: int) -> AdCampaign:
    row = AdCampaign.objects.filter(id=campaign_id).first()
    if row is None:
        raise GameError("این کمپین پیدا نشد.")
    return row


def _same_key(given: str, expected: str) -> bool:
    if not given or not expected or len(given) != len(expected):
        return False
    return hmac.compare_digest(given, expected)


def campaign_for_key(key: str) -> AdCampaign | None:
    """Active API campaign for this key, or None. The env public key still works."""
    from config import AD_API_KEY

    key = (key or "").strip()
    if not key:
        return None
    public = ensure_public_campaign()
    if public.is_active and not public.archived_at and (_same_key(key, public.api_key or "") or _same_key(key, AD_API_KEY or "")):
        return public
    for row in AdCampaign.objects.filter(
        kind=AdCampaign.KIND_API_PERSONAL, is_active=True, archived_at__isnull=True
    ).exclude(api_key=None):
        if _same_key(key, row.api_key or ""):
            return row
    return None


def parse_payload(payload: str | None) -> tuple[str, str] | None:
    """('force_join'|'banner', code) from a /start payload, or None."""
    if not payload:
        return None
    payload = payload.strip()
    for kind, prefix in LINK_PREFIX.items():
        if payload.startswith(prefix):
            code = payload[len(prefix):]
            if code and all(ch.isalnum() for ch in code):
                return kind, code
    return None


def start_link(campaign: AdCampaign) -> str:
    from config import BOT_USERNAME

    prefix = LINK_PREFIX.get(campaign.kind)
    if not prefix or not BOT_USERNAME:
        return ""
    return f"https://t.me/{BOT_USERNAME}?start={prefix}{campaign.code}"


def record_open(user_id: int, payload: str | None) -> AdCampaign | None:
    parsed = parse_payload(payload)
    if parsed is None:
        return None
    kind, code = parsed
    campaign = AdCampaign.objects.filter(kind=kind, code=code, is_active=True, archived_at__isnull=True).first()
    if campaign is None:
        return None
    AdOpen.objects.create(campaign=campaign, user_id=user_id)
    return campaign


def bind_link(user: User, was_created: bool, payload: str | None) -> bool:
    """Attribute a not-yet-playing user who opened a campaign start link."""
    campaign = None
    parsed = parse_payload(payload)
    if parsed is not None:
        kind, code = parsed
        campaign = AdCampaign.objects.filter(kind=kind, code=code, is_active=True, archived_at__isnull=True).first()
    if campaign is None:
        return False
    if AdArrival.objects.filter(user=user).exists():
        return False
    already_playing = (not was_created) and Creature.objects.filter(owner=user).exists()
    if already_playing:
        return False
    try:
        AdArrival.objects.create(campaign=campaign, user=user, via="link")
    except IntegrityError:
        return False
    return True


def note_api_arrival(campaign: AdCampaign, user: User | None) -> bool:
    """A partner confirmed this user started. Count them only if they are fresh traffic."""
    if user is None or not user.started_gate or campaign.kind not in API_KINDS:
        return False
    if AdArrival.objects.filter(user=user).exists():
        return False
    if user.created_at < campaign.created_at:
        return False
    if timezone.now() - user.created_at > timedelta(hours=API_FRESH_HOURS):
        return False
    if Creature.objects.filter(owner=user).exists() and level_for_xp(user.lab_xp) >= 3:
        return False
    try:
        AdArrival.objects.create(campaign=campaign, user=user, via="api")
    except IntegrityError:
        return False
    return True


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def _score(parts: list[tuple[float, float]]) -> int:
    return int(round(sum(weight * value for weight, value in parts)))


def _day(value) -> date:
    return timezone.localtime(value).date()


def _returned(days: set[str], joined: date, horizon: int) -> bool:
    end = joined + timedelta(days=horizon)
    for raw in days:
        try:
            got = date.fromisoformat(raw)
        except ValueError:
            continue
        if joined < got <= end:
            return True
    return False


def campaign_report(campaign: AdCampaign, now=None) -> dict:
    now = now or timezone.now()
    arrivals = list(campaign.arrivals.select_related("user").order_by("arrived_at"))
    ids = [row.user_id for row in arrivals]
    played_ids = set(Creature.objects.filter(owner_id__in=ids).values_list("owner_id", flat=True)) if ids else set()
    buyer_ids = set(
        PurchaseRequest.objects.filter(user_id__in=ids, status="approved").values_list("user_id", flat=True)
    ) if ids else set()
    revenue = 0
    if ids:
        revenue = PurchaseRequest.objects.filter(REAL_SALES, user_id__in=ids, status="approved").aggregate(s=Sum("price_toman"))["s"] or 0
    active_days: dict[int, set[str]] = defaultdict(set)
    if ids:
        for uid, day in ActivityHour.objects.filter(user_id__in=ids).values_list("user_id", "day"):
            active_days[uid].add(day)
        for row in arrivals:
            if row.user.last_active_day:
                active_days[row.user_id].add(row.user.last_active_day)

    people = []
    for row in arrivals:
        user = row.user
        joined = _day(row.arrived_at)
        days = active_days.get(user.id, set())
        played = user.id in played_ids or user.lab_xp > 0 or bool(days) or user.active_days > 0
        people.append({
            "user": user,
            "joined": joined,
            "age_days": (timezone.localtime(now).date() - joined).days,
            "played": played,
            "lab": level_for_xp(user.lab_xp),
            "active_days": max(user.active_days, len(days)),
            "days": days,
            "banned": user.is_banned,
            "buyer": user.id in buyer_ids,
        })

    opens = campaign.opens.count()
    unique_opens = campaign.opens.values("user_id").distinct().count()
    arrived = len(people)
    played_n = sum(1 for p in people if p["played"])
    lab3_n = sum(1 for p in people if p["lab"] >= 3)
    banned_n = sum(1 for p in people if p["banned"])
    buyers_n = sum(1 for p in people if p["buyer"])
    labs = sorted(p["lab"] for p in people)
    median_lab = labs[len(labs) // 2] if labs else 0

    def window(min_age: int):
        return [p for p in people if p["age_days"] >= min_age]

    d1 = window(1)
    d3 = window(3)
    d7 = window(7)

    def rate(rows, pred) -> float:
        return (sum(1 for p in rows if pred(p)) / len(rows)) if rows else 0.0

    score_1 = score_3 = score_7 = None
    if d1:
        score_1 = _score([
            (30, rate(d1, lambda p: p["played"])),
            (25, rate(d1, lambda p: p["lab"] >= 2)),
            (30, rate(d1, lambda p: _returned(p["days"], p["joined"], 1))),
            (15, rate(d1, lambda p: not p["banned"])),
        ])
    if d3:
        score_3 = _score([
            (30, rate(d3, lambda p: _returned(p["days"], p["joined"], 3))),
            (30, rate(d3, lambda p: p["lab"] >= 3)),
            (20, rate(d3, lambda p: p["active_days"] >= 2)),
            (20, rate(d3, lambda p: p["played"])),
        ])
    if d7:
        score_7 = _score([
            (30, rate(d7, lambda p: _returned(p["days"], p["joined"], 7) or p["active_days"] >= 3)),
            (25, rate(d7, lambda p: p["lab"] >= 5)),
            (20, rate(d7, lambda p: p["active_days"] >= 3)),
            (15, rate(d7, lambda p: p["played"])),
            (10, rate(d7, lambda p: p["buyer"])),
        ])

    retained_1 = sum(1 for p in d1 if _returned(p["days"], p["joined"], 1))
    price = int(campaign.price_toman or 0)

    def unit(count: int) -> int | None:
        if price <= 0 or count <= 0:
            return None
        return int(round(price / count))

    latest = score_7 if score_7 is not None else score_3 if score_3 is not None else score_1
    value = None
    if price > 0 and latest is not None:
        value = round(latest / (price / 100_000), 1)

    return {
        "campaign": campaign,
        "users": [row.user for row in arrivals],
        "kind_label": KIND_LABELS.get(campaign.kind, campaign.kind),
        "link": start_link(campaign),
        "api_url": api_endpoint() if campaign.kind in API_KINDS else "",
        "opens": opens,
        "unique_opens": unique_opens,
        "arrived": arrived,
        "played": played_n,
        "played_pct": _pct(played_n, arrived),
        "lab3": lab3_n,
        "lab3_pct": _pct(lab3_n, arrived),
        "banned": banned_n,
        "buyers": buyers_n,
        "revenue": int(revenue),
        "median_lab": median_lab,
        "score_1": score_1,
        "score_3": score_3,
        "score_7": score_7,
        "score_1_n": len(d1),
        "score_3_n": len(d3),
        "score_7_n": len(d7),
        "retained_1": retained_1,
        "retained_1_pct": _pct(retained_1, len(d1)),
        "cost_start": unit(arrived),
        "cost_played": unit(played_n),
        "cost_retained": unit(retained_1),
        "value": value,
        "latest_score": latest,
    }


CHART_DAYS = 14
VIEWS = ("live", "archived", "all")


def _apply_ranks(reports: list[dict]) -> None:
    priced = [r for r in reports if r["campaign"].price_toman > 0 and r["value"] is not None]
    priced.sort(key=lambda r: r["value"], reverse=True)
    rank = {r["campaign"].id: i + 1 for i, r in enumerate(priced)}
    costs = sorted(r["cost_played"] for r in reports if r["cost_played"])
    median_cost = costs[len(costs) // 2] if costs else None
    for report in reports:
        report["value_rank"] = rank.get(report["campaign"].id)
        report["priced_count"] = len(priced)
        mine = report["cost_played"]
        if mine and median_cost:
            if mine < median_cost:
                report["cost_vs"] = "ارزان‌تر از میانه"
            elif mine > median_cost:
                report["cost_vs"] = "گران‌تر از میانه"
            else:
                report["cost_vs"] = "برابر میانه"
            report["median_cost"] = median_cost
        else:
            report["cost_vs"] = ""
            report["median_cost"] = median_cost


def _matches(report: dict, query: str) -> bool:
    if not query:
        return True
    campaign = report["campaign"]
    blob = " ".join(
        [
            campaign.name or "",
            campaign.note or "",
            campaign.code or "",
            report["kind_label"],
        ]
    ).casefold()
    return query.casefold() in blob


def _winner(reports: list[dict], key: str, reverse: bool = True) -> dict | None:
    rows = [r for r in reports if r.get(key) is not None]
    if key in ("arrived", "played", "value"):
        rows = [r for r in rows if r.get(key)]
    if key == "cost_played":
        rows = [r for r in rows if r.get(key)]
        reverse = False
    if not rows:
        return None
    rows.sort(key=lambda r: r[key], reverse=reverse)
    return rows[0]


def _day_keys(days: int) -> list[date]:
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    return [start + timedelta(days=i) for i in range(days)]


def _range_start(day: date):
    return timezone.make_aware(datetime.combine(day, time.min))


def _count_by_day(rows, days: list[date]) -> dict[date, int]:
    start = days[0]
    counts = {day: 0 for day in days}
    for value in rows:
        day = timezone.localtime(value).date()
        if day >= start and day in counts:
            counts[day] += 1
    return counts


def _bars(counts: dict[date, int], days: list[date]) -> list[dict]:
    peak = max(counts.values()) if counts else 0
    peak = peak or 1
    return [
        {
            "label": day.strftime("%m/%d"),
            "n": counts[day],
            "pct": int(round(100 * counts[day] / peak)),
        }
        for day in days
    ]


def _chart(campaign_ids: list[int], days: int = CHART_DAYS) -> dict:
    keys = _day_keys(days)
    if not campaign_ids:
        empty = _bars({day: 0 for day in keys}, keys)
        return {"days": keys, "arrivals": empty, "opens": empty, "total_arrivals": 0, "total_opens": 0}
    start = _range_start(keys[0])
    arrivals = AdArrival.objects.filter(campaign_id__in=campaign_ids, arrived_at__gte=start).values_list("arrived_at", flat=True)
    opens = AdOpen.objects.filter(campaign_id__in=campaign_ids, opened_at__gte=start).values_list("opened_at", flat=True)
    arrival_counts = _count_by_day(arrivals, keys)
    open_counts = _count_by_day(opens, keys)
    return {
        "days": keys,
        "arrivals": _bars(arrival_counts, keys),
        "opens": _bars(open_counts, keys),
        "total_arrivals": sum(arrival_counts.values()),
        "total_opens": sum(open_counts.values()),
    }


def _sparks(campaign_ids: list[int], days: int = CHART_DAYS) -> dict[int, list[dict]]:
    keys = _day_keys(days)
    sparks = {cid: {day: 0 for day in keys} for cid in campaign_ids}
    if not campaign_ids:
        return {cid: _bars(sparks[cid], keys) for cid in campaign_ids}
    start = _range_start(keys[0])
    for cid, arrived_at in AdArrival.objects.filter(
        campaign_id__in=campaign_ids, arrived_at__gte=start
    ).values_list("campaign_id", "arrived_at"):
        day = timezone.localtime(arrived_at).date()
        if cid in sparks and day in sparks[cid]:
            sparks[cid][day] += 1
    return {cid: _bars(sparks[cid], keys) for cid in campaign_ids}


def panel_page(query: str = "", kind: str = "", view: str = "live") -> dict:
    ensure_public_campaign()
    query = (query or "").strip()
    kind = (kind or "").strip()
    view = view if view in VIEWS else "live"
    all_rows = list(AdCampaign.objects.order_by("-created_at", "-id"))
    live_rows = [row for row in all_rows if row.archived_at is None]
    live_reports = [campaign_report(row) for row in live_rows]
    _apply_ranks(live_reports)
    live_by_id = {r["campaign"].id: r for r in live_reports}

    if view == "archived":
        shown_rows = [row for row in all_rows if row.archived_at is not None]
    elif view == "all":
        shown_rows = all_rows
    else:
        shown_rows = live_rows
    if kind in KIND_LABELS:
        shown_rows = [row for row in shown_rows if row.kind == kind]

    reports = []
    for row in shown_rows:
        report = live_by_id.get(row.id) or campaign_report(row)
        if _matches(report, query):
            reports.append(report)
    if view != "live":
        archived_reports = [r for r in reports if r["campaign"].archived_at]
        _apply_ranks(archived_reports)

    sparks = _sparks([r["campaign"].id for r in reports])
    for report in reports:
        report["spark"] = sparks.get(report["campaign"].id, [])
        report["today"] = report["spark"][-1]["n"] if report["spark"] else 0

    scored = [r for r in live_reports if r["latest_score"] is not None]
    scored.sort(key=lambda r: r["latest_score"], reverse=True)
    score_peak = max((r["latest_score"] for r in scored), default=1) or 1
    score_bars = [
        {
            "id": r["campaign"].id,
            "name": r["campaign"].name,
            "score": r["latest_score"],
            "pct": int(round(100 * r["latest_score"] / score_peak)),
        }
        for r in scored[:8]
    ]
    chart_ids = [row.id for row in live_rows]
    priced = [r for r in reports if r["campaign"].price_toman > 0]
    spent, bought = sum(r["campaign"].price_toman for r in priced), sum(r["played"] for r in priced)
    return {
        "reports": reports,
        "totals": {
            "today": sum(r["today"] for r in reports), "arrived": sum(r["arrived"] for r in reports),
            "price": spent, "revenue": sum(r["revenue"] for r in reports),
            # only campaigns with a price: the free ones would make it look cheaper than it is
            "cost": round(spent / bought) if spent and bought else None,
        },
        "query": query,
        "kind": kind if kind in KIND_LABELS else "",
        "view": view,
        "live_count": len(live_rows),
        "archived_count": sum(1 for row in all_rows if row.archived_at is not None),
        "kind_labels": KIND_LABELS,
        "best": {
            "score": _winner(live_reports, "latest_score"),
            "value": _winner(live_reports, "value"),
            "cheap": _winner(live_reports, "cost_played"),
            "arrivals": _winner(live_reports, "arrived"),
        },
        "chart": _chart(chart_ids),
        "score_bars": score_bars,
        "archive_hits": (
            sum(1 for row in all_rows if row.archived_at and _matches({"campaign": row, "kind_label": KIND_LABELS.get(row.kind, row.kind)}, query))
            if view == "live" and query
            else 0
        ),
    }


def panel_reports() -> list[dict]:
    return panel_page(view="all")["reports"]

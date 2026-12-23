"""The exclusive skins: 24 sold for real money (owner, 2026-12-21), 6 only from the monthly pass.

500,000 Toman each, one price for everybody, or by spinning (game/skin_wheel.py). Three join the gallery every week from the day the owner
opens the sale, and stay. No power, no level needed. Every copy has its number («شماره 7») and belongs
to its buyer for good: no gifts and no transfer (a kaiju that changes hands leaves its skin behind). An
order is a normal PurchaseRequest (gateway / receipt / store credit) whose contents are one «skin».
"""
from __future__ import annotations

import datetime
import json

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max
from django.utils import timezone

from bio_lab.models import BotConfig, Creature, PurchaseRequest, SkinUnlock, StoreCreditLedger, User
from game import skins
from game.creature import GameError

PRICE = 500_000
PER_WEEK = 3
# one crowd favourite in every week (what players of level 81+ own most), then the rest
ORDER = (
    "homa", "simurgh", "bahram", "rakhsh", "zahhak", "tishtrya", "azhdahak", "farnbagh", "shahbaz",
    "anahita", "apam_napat", "azargashasp", "alborzkuh", "tondarmehr", "karkas_darya", "vayu", "boloorzad", "karkadann",
    "almasgoon", "sang_div", "akhgarzad", "spandarmad", "zebarjad", "yashmtan",
)
# never sold: one a month, for finishing the pass (game/battlepass.py), from دی 1405 on
PASS_ORDER = ("derakhshandeh", "azarakhshtan", "gav_barmayeh", "sholehsay", "mahivar", "shahabshekan")


def key_of(slug: str) -> str:
    return f"{slug}_exclusive"


def slug_of(key: str) -> str:
    return key[: -len("_exclusive")] if skins.is_exclusive(key) else ""


def state() -> dict:
    """{on, start, week, released: [keys, newest week first], fresh, next_in: seconds | None}."""
    row = BotConfig.objects.filter(id=1).values("skin_sale_on", "skin_sale_start").first() or {}
    start = row.get("skin_sale_start")
    if not row.get("skin_sale_on") or start is None:
        return {"on": False, "start": start, "week": 0, "released": [], "fresh": [], "next_in": None}
    now = timezone.localtime()
    week = max(0, (now.date() - start).days // 7)
    out = [key_of(s) for s in ORDER[: PER_WEEK * (week + 1)]]
    fresh = out[PER_WEEK * week:]
    left = None
    if len(out) < len(ORDER):
        nxt = datetime.datetime.combine(start + datetime.timedelta(days=7 * (week + 1)), datetime.time.min, tzinfo=now.tzinfo)
        left = max(0, int((nxt - now).total_seconds()))
    return {"on": True, "start": start, "week": week, "released": fresh + [k for k in reversed(out) if k not in fresh],
            "fresh": fresh, "next_in": left}


def coming(st: dict | None = None) -> list[str]:
    """Next week's exclusives. A secret: only their dark shapes (game/skin_card.silhouette) may leave the server."""
    st = st or state()
    return [key_of(s) for s in ORDER[len(st["released"]):][:PER_WEEK]] if st["on"] else []


def set_open(on: bool) -> dict:
    """The owner's switch. The first opening starts the weekly release; closing keeps the calendar."""
    row, _ = BotConfig.objects.get_or_create(id=1)
    row.skin_sale_on = bool(on)
    if on and row.skin_sale_start is None:
        row.skin_sale_start = timezone.localdate()
    row.save(update_fields=["skin_sale_on", "skin_sale_start"])
    return state()


def offer(key: str, st: dict | None = None) -> dict:
    st = st or state()
    from game.skin_wheel import PRICES

    return {"open": key in st["released"], "fresh": key in st["fresh"], "price": PRICE, "spin": PRICES[0]}


def title(key: str) -> str:
    slug = slug_of(key)
    return f"اسکین انحصاری «{skins.EXCLUSIVES[slug]}» ({skins.NAMES[slug]})"


@transaction.atomic
def order(user: User, key: str) -> PurchaseRequest:
    """An awaiting-receipt request for one exclusive skin, always for the buyer."""
    from game import purchase

    user = User.objects.select_for_update().get(pk=user.pk)
    if user.receipt_blocked:
        raise GameError("دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    if key not in state()["released"]:
        raise GameError("این اسکین هنوز عرضه نشده یا فروش بسته‌ست.")
    if SkinUnlock.objects.filter(user=user, key=key).exists():
        raise GameError("این اسکین رو داری.")
    snap = {"id": None, "title": title(key), "contents": [{"type": "skin", "key": key}]}
    same = PurchaseRequest.objects.filter(user=user, item_json__contains=f'"{key}"')
    if same.filter(status="pending").exists():
        raise GameError("رسید همین اسکین رو فرستادی و در انتظار تأییده.")
    draft = same.filter(status__in=purchase._OPEN_DRAFT, price_toman=PRICE - F("discount_off")).order_by("-id").first()
    if draft is not None:   # a payment may already be on its way for this very order
        return draft
    purchase.drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=purchase._OPEN_DRAFT))
    return PurchaseRequest.objects.create(user=user, price_toman=PRICE, status="awaiting_receipt", product=f"skin:{key}",
                                          item_json=json.dumps(snap, ensure_ascii=False))


def grant(owner: User, key: str) -> SkinUnlock | None:
    """Give one numbered copy and put it on the owner's best kaiju of that species.
    None when they already have it (the buyer's money is returned by refund_duplicates)."""
    if SkinUnlock.objects.filter(user=owner, key=key).exists():
        return None
    row = None
    for _ in range(6):   # two copies sold in the same instant must not share a number
        serial = (SkinUnlock.objects.filter(key=key).aggregate(m=Max("serial"))["m"] or 0) + 1
        try:
            with transaction.atomic():
                row = SkinUnlock.objects.create(user=owner, key=key, buyer_id=owner.pk, paid=0, serial=serial)
            break
        except IntegrityError:
            if SkinUnlock.objects.filter(user=owner, key=key).exists():
                return None
    if row is None:
        raise GameError("ثبت اسکین انجام نشد؛ دوباره امتحان کن.")
    slug = slug_of(key)
    best = (Creature.objects.filter(owner=owner, name__in=(skins.NAMES[slug], slug))
            .order_by("-is_active", "-star_level", "-level", "id").first())
    if best is not None:
        Creature.objects.filter(pk=best.pk).update(skin_key=key, skin_owner_id=owner.pk, skin_serial=row.serial)
    return row


def refund_duplicates(req: PurchaseRequest, owner: User, contents: list[dict]) -> list[dict]:
    """The same skin paid twice (two payments on their way at once): the second price goes back to
    the buyer as store credit. Returns the contents still to be granted."""
    dup = [c for c in contents if c.get("type") == "skin" and SkinUnlock.objects.filter(user=owner, key=c["key"]).exists()]
    if dup and req.price_toman:
        StoreCreditLedger.objects.create(user_id=req.user_id, amount_toman=req.price_toman, reason="skin_duplicate",
                                         purchase_request_id=req.id)
        User.objects.filter(pk=req.user_id).update(store_credit_toman=F("store_credit_toman") + req.price_toman)
    return [c for c in contents if c not in dup]


def sold() -> dict[str, int]:
    """Copies out there per skin, however they were got."""
    return dict(SkinUnlock.objects.filter(serial__isnull=False).values_list("key").annotate(n=Count("id")))


def from_pass() -> dict[str, int]:
    """Copies given as the season pass's last prize (part of sold())."""
    from bio_lab.models import PassProgress

    return dict(PassProgress.objects.filter(skin_key__endswith="_exclusive").values_list("skin_key").annotate(n=Count("id")))

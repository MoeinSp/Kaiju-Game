"""«کد تخفیف»: codes a player types on an open real-money order (owner, 2026-12-21).

A code takes a percent (optionally capped) or a fixed Toman amount off ONE order. It can be tied to
certain products, a start / end time, a total number of uses, a number per player, a minimum order,
the first purchase only, or one single player. Codes are made in the web panel («کد تخفیف») or the
bot's admin menu; both write through `save`.

The order (PurchaseRequest) keeps what was applied: `discount_code`, `discount_off`, and the lowered
`price_toman`, so every payment way (gateway, card, store credit), the referral share and the sales
stats work on what is really paid. Rules that matter:

* an order that is being paid when its code runs out keeps the price for HOLD; a code the owner
  switched off stops at once (`settle`, called before money is asked for);
* an open order holds its use of a limited code for HOLD, so two players can't pay with the last one;
* changing the price drops the gateway track: a payment already on its way on the old track is not
  lost, game/purchase.py parks it as store credit;
* exclusive skins have one fixed price for everyone, so «همه‌ی محصولات» leaves them out. They take a
  code only when the owner ticks them;
* a code doesn't join a running «تخفیف همگانی / اشتراک» unless `on_sale` is ticked.
"""

from __future__ import annotations

import datetime
import re
import time
import unicodedata

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from bio_lab.models import DiscountCode, PurchaseRequest, User
from game.creature import GameError

HOLD = datetime.timedelta(hours=2)   # like the receipt window
MIN_PAY = 1_000                      # Toman: the gateway takes no less, and nothing is free
MAX_PERCENT = 95
OPEN = ("awaiting_receipt", "awaiting_payment")
WRONG_TRIES, WRONG_WINDOW = 8, 600   # wrong codes per player before a short pause
_WRONG: dict[int, list[float]] = {}

GROUPS = (
    ("custom", "طلا، الماس و دی‌ان‌ای"),
    ("pack", "پک‌ها"),
    ("vip", "اشتراک"),
    ("item", "پیشنهادها و بسته‌های تومانی"),
    ("skin", "اسکین‌های انحصاری"),
)
_RES = {"diamonds": "الماس", "coins": "طلا", "dna": "دی‌ان‌ای"}
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک")


# ── what an order is ──────────────────────────────────────────────────────────
def custom_product(coins: int, dna: int, diamonds: int) -> str:
    picked = [k for k, v in (("coins", coins), ("dna", dna), ("diamonds", diamonds)) if v]
    return f"custom:{picked[0]}" if len(picked) == 1 else "custom:mix"


def products() -> list[dict]:
    """Everything a code can be tied to: [{"key", "label", "goods": [(key, label)]}]."""
    from bio_lab.models import PurchasePack, ShopItem
    from game import skin_sales, skins
    from game.subscription import SUBSCRIPTION_TIERS

    items = {
        "custom": [(f"custom:{k}", label) for k, label in _RES.items()],
        "pack": [(f"pack:{p.id}", p.title + ("" if p.active else " (خاموش)")) for p in PurchasePack.objects.all()],
        "vip": [(f"vip:{k}", cfg["name"]) for k, cfg in SUBSCRIPTION_TIERS.items()],
        "item": [(f"item:{i.id}", i.title) for i in ShopItem.objects.filter(price_toman__gt=0, is_active=True).order_by("title")],
        "skin": [(f"skin:{skin_sales.key_of(s)}", f"{skins.EXCLUSIVES[s]} ({skins.NAMES[s]})") for s in skin_sales.ORDER],
    }
    return [{"key": key, "label": label, "goods": items[key]} for key, label in GROUPS]


def covers(targets: list, product: str) -> bool:
    if not targets:
        return not product.startswith(("skin", "credit"))
    return any(product == t or product.startswith(t + ":") for t in targets)


def targets_text(targets: list, catalogue: list[dict] | None = None) -> str:
    if not targets:
        return "همه‌ی محصولات (جز اسکین انحصاری)"
    names = {}
    for group in catalogue if catalogue is not None else products():
        names[group["key"]] = f"همه‌ی {group['label']}"
        names.update(group["goods"])
    return "، ".join(names.get(t, "محصول حذف‌شده") for t in targets)


# ── making and editing codes ──────────────────────────────────────────────────
def normalize(raw) -> str:
    """«يلدا ۱۴۰۵» / «yalda-20» → one spelling, so a player's keyboard doesn't matter."""
    # a code copied out of a Persian post brings invisible direction marks (category Cf) along
    text = "".join(ch for ch in str(raw or "") if unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", "", text.translate(_DIGITS)).strip("«»\"'`.:،").upper()


def random_code() -> str:
    from django.utils.crypto import get_random_string

    while True:
        code = get_random_string(8, "ABCDEFGHJKLMNPQRSTUVWXYZ23456789")   # no 0/O, 1/I
        if not DiscountCode.objects.filter(code=code).exists():
            return code


def save(data: dict, row: DiscountCode | None = None) -> DiscountCode:
    """Create or change a code. `data` has the model's field names; `only_user` is an id,
    @username or empty. Raises GameError with a text for the owner."""
    code = normalize(data.get("code")) or random_code()
    if not re.fullmatch(r"[\w-]{3,24}", code):
        raise GameError("کد باید 3 تا 24 حرف یا عدد باشه (خط تیره هم می‌شه).")
    if DiscountCode.objects.filter(code=code).exclude(pk=getattr(row, "pk", None)).exists():
        raise GameError(f"کد «{code}» از قبل هست.")
    kind = data.get("kind") or DiscountCode.PERCENT
    if kind not in (DiscountCode.PERCENT, DiscountCode.AMOUNT):
        raise GameError("نوع تخفیف نامعتبره.")
    num = {k: whole(data.get(k)) for k in ("value", "max_off", "min_order", "max_uses", "per_user")}
    if kind == DiscountCode.PERCENT and not 1 <= num["value"] <= MAX_PERCENT:
        raise GameError(f"درصد باید بین 1 تا {MAX_PERCENT} باشه.")
    if kind == DiscountCode.AMOUNT and num["value"] < 1_000:
        raise GameError("مبلغ تخفیف حداقل 1,000 تومانه.")
    if num["max_off"] and num["max_off"] < 1_000:
        raise GameError("سقف تخفیف حداقل 1,000 تومانه (یا خالی).")
    starts, ends = data.get("starts_at"), data.get("ends_at")
    if starts and ends and ends <= starts:
        raise GameError("زمان پایان باید بعد از شروع باشه.")
    if ends and ends <= timezone.now() and (row is None or row.ends_at != ends):
        raise GameError("زمان پایان گذشته.")
    catalogue = products()
    known = {g["key"] for g in catalogue} | {k for g in catalogue for k, _l in g["goods"]}
    old = set(row.targets) if row else set()
    targets = [t for t in dict.fromkeys(data.get("targets") or []) if t in known or t in old]
    targets = [t for t in targets if ":" not in t or t.split(":")[0] not in targets]   # a whole group covers its items
    row = row or DiscountCode()
    row.code, row.kind, row.targets = code, kind, targets
    for key, value in num.items():
        setattr(row, key, value)
    if kind == DiscountCode.AMOUNT:
        row.max_off = 0
    row.starts_at, row.ends_at = starts, ends
    row.first_buy, row.on_sale = bool(data.get("first_buy")), bool(data.get("on_sale"))
    row.only_user = _player(data.get("only_user"))
    row.note = str(data.get("note") or "").strip()[:120]
    row.save()
    return row


def whole(raw) -> int:
    text = str(raw if raw is not None else "").translate(_DIGITS).replace(",", "").replace("٬", "").strip()
    if not text:
        return 0
    if not text.isdigit() or len(text) > 9:
        raise GameError("یکی از عددها درست نیست.")
    return int(text)


def _player(raw) -> User | None:
    text = str(raw or "").translate(_DIGITS).strip().lstrip("@")
    if not text:
        return None
    user = User.objects.filter(id=int(text)).first() if text.isdigit() else None
    user = user or User.objects.filter(username__iexact=text).order_by("-id").first()
    if user is None:
        raise GameError(f"بازیکن «{text}» پیدا نشد.")
    return user


def set_active(pk: int, on: bool) -> DiscountCode:
    row = DiscountCode.objects.filter(pk=pk).first()
    if row is None:
        raise GameError("این کد پیدا نشد.")
    row.active = bool(on)
    row.save(update_fields=["active"])
    return row


def delete(pk: int) -> None:
    """Only a code nobody ordered with; a used one is switched off so its sales keep their code."""
    row = DiscountCode.objects.filter(pk=pk).first()
    if row is None:
        raise GameError("این کد پیدا نشد.")
    if row.orders.filter(status__in=("pending", "approved")).exists():
        raise GameError("با این کد خرید شده؛ به‌جای حذف، خاموشش کن.")
    row.delete()


def status(row: DiscountCode, used: int = 0) -> tuple[str, str]:
    """(key, Persian label) of a code right now."""
    now = timezone.now()
    if not row.active:
        return "off", "خاموش"
    if row.ends_at and row.ends_at <= now:
        return "ended", "تموم شده"
    if row.max_uses and used >= row.max_uses:
        return "full", "ظرفیت پر شده"
    if row.starts_at and row.starts_at > now:
        return "soon", "هنوز شروع نشده"
    return "on", "فعال"


def off_text(row: DiscountCode) -> str:
    if row.kind == DiscountCode.AMOUNT:
        return f"{row.value:,} تومان"
    return f"{row.value}٪" + (f" (تا {row.max_off:,} تومان)" if row.max_off else "")


def report(pk: int | None = None) -> list[dict]:
    """Every code, newest first, with its approved sales."""
    rows = DiscountCode.objects.select_related("only_user").annotate(
        used=Count("orders", filter=Q(orders__status="approved")),
        waiting=Count("orders", filter=Q(orders__status="pending")),
        sold=Sum("orders__price_toman", filter=Q(orders__status="approved")),
        given=Sum("orders__discount_off", filter=Q(orders__status="approved")),
        buyers=Count("orders__user", filter=Q(orders__status="approved"), distinct=True),
    ).order_by("-id")
    if pk is not None:
        rows = rows.filter(pk=pk)
    catalogue = products()
    out = []
    for r in rows:
        key, label = status(r, r.used + r.waiting)
        out.append({"row": r, "status": key, "status_label": label, "off": off_text(r), "used": r.used, "waiting": r.waiting,
                    "sold": r.sold or 0, "given": r.given or 0, "buyers": r.buyers,
                    "targets_text": targets_text(r.targets, catalogue)})
    return out


# ── using a code ──────────────────────────────────────────────────────────────
def any_live() -> bool:
    """Is there a code worth typing? The «کد تخفیف» field stays hidden without one."""
    now = timezone.now()
    return DiscountCode.objects.filter(active=True).filter(Q(ends_at=None) | Q(ends_at__gt=now)).filter(
        Q(starts_at=None) | Q(starts_at__lte=now)).exists()


def pay_after(row: DiscountCode, price: int) -> int:
    from game.globalsale import discounted

    if row.kind == DiscountCode.AMOUNT:
        off = row.value
    else:
        off = price - discounted(price, row.value)
        if row.max_off:
            off = min(off, row.max_off)
    return max(min(price, MIN_PAY), price - off)


def _taken(row: DiscountCode, but: int):
    """Orders that hold a use of this code (paid, under review, or being paid right now)."""
    return row.orders.exclude(pk=but).filter(
        Q(status__in=("pending", "approved")) | Q(status__in=OPEN, discount_at__gte=timezone.now() - HOLD))


def check(row: DiscountCode, req: PurchaseRequest) -> None:
    """Raise GameError when this order can't use this code."""
    now = timezone.now()
    price = int(req.price_toman) + int(req.discount_off)
    if not row.active or (row.only_user_id and row.only_user_id != req.user_id):
        raise GameError("این کد تخفیف درست نیست.")
    if row.starts_at and row.starts_at > now:
        raise GameError("این کد هنوز شروع نشده.")
    if row.ends_at and row.ends_at <= now:
        raise GameError("مهلت این کد تموم شده.")
    if not covers(row.targets, req.product):
        raise GameError("این کد برای این محصول نیست." if not row.targets
                        else f"این کد فقط برای اینه: {targets_text(row.targets)}")
    if row.min_order and price < row.min_order:
        raise GameError(f"این کد برای سفارش‌های {row.min_order:,} تومان به بالاست.")
    if req.sale_percent and not row.on_sale:
        raise GameError("این سفارش الان تخفیف داره و این کد باهاش جمع نمی‌شه.")
    if row.first_buy and PurchaseRequest.objects.filter(
            user_id=req.user_id, status__in=("pending", "approved")).exclude(pk=req.pk).exists():
        raise GameError("این کد فقط برای اولین خریده.")
    if row.per_user and _taken(row, req.pk).filter(user_id=req.user_id).count() >= row.per_user:
        raise GameError("این کد رو قبلاً استفاده کردی." if row.per_user == 1 else f"این کد رو هر نفر {row.per_user} بار می‌تونه بزنه.")
    if row.max_uses and _taken(row, req.pk).count() >= row.max_uses:
        raise GameError("ظرفیت این کد پر شده.")
    if pay_after(row, price) >= price:
        raise GameError("مبلغ این سفارش برای تخفیف خیلی کمه.")


def _order(req_id: int, user_id: int | None) -> PurchaseRequest:
    rows = PurchaseRequest.objects.select_for_update().filter(id=req_id)
    req = (rows.filter(user_id=user_id) if user_id is not None else rows).first()
    if req is None:
        raise GameError("این سفارش پیدا نشد.")
    if req.status not in OPEN:
        raise GameError("این سفارش دیگه قابل تغییر نیست.")
    return req


def _reprice(req: PurchaseRequest, row: DiscountCode | None) -> PurchaseRequest:
    full = int(req.price_toman) + int(req.discount_off)
    req.price_toman = pay_after(row, full) if row else full
    req.discount, req.discount_code = row, row.code if row else ""
    req.discount_off = full - req.price_toman
    req.discount_at = timezone.now() if row else None
    # the gateway page was made for the old price
    req.zibal_track_id = req.zibal_expires_at = None
    req.status, req.payment_method = "awaiting_receipt", ""
    req.save(update_fields=["price_toman", "discount", "discount_code", "discount_off", "discount_at", "zibal_track_id",
                            "zibal_expires_at", "status", "payment_method"])
    return req


def apply(req_id: int, user_id: int, raw: str) -> PurchaseRequest:
    """Put a code on the player's open order (another code on it is replaced)."""
    tries = [t for t in _WRONG.get(user_id, ()) if t > time.monotonic() - WRONG_WINDOW]
    if len(tries) >= WRONG_TRIES:
        raise GameError("چند بار کد اشتباه زدی؛ چند دقیقه دیگه دوباره امتحان کن.")
    code = normalize(raw)
    if not code:
        raise GameError("کد تخفیف رو بنویس.")
    with transaction.atomic():
        req = _order(req_id, user_id)
        row = DiscountCode.objects.select_for_update().filter(code=code).first()   # the limit is counted under this lock
        if row is not None and row.active and row.only_user_id in (None, user_id):
            _WRONG.pop(user_id, None)
            if req.discount_id == row.pk:
                return req
            check(row, req)
            return _reprice(req, row)
    if len(_WRONG) > 5_000:
        _WRONG.clear()
    _WRONG[user_id] = tries + [time.monotonic()]
    raise GameError("این کد تخفیف درست نیست.")


@transaction.atomic
def remove(req_id: int, user_id: int) -> PurchaseRequest:
    req = _order(req_id, user_id)
    return _reprice(req, None) if req.discount_code else req


def settle(req_id: int, user_id: int | None = None) -> None:
    """Before asking for money: take a code that stopped working off the order and say so (the
    player sees the new price instead of paying it unknowingly)."""
    with transaction.atomic():
        rows = PurchaseRequest.objects.select_for_update().filter(id=req_id, status__in=OPEN).exclude(discount_code="")
        req = (rows.filter(user_id=user_id) if user_id is not None else rows).first()
        if req is None:
            return
        row = DiscountCode.objects.select_for_update().filter(pk=req.discount_id).first()
        try:
            if row is None or not row.active:
                raise GameError("این کد دیگه فعال نیست.")
            if req.discount_at and req.discount_at >= timezone.now() - HOLD:
                return
            check(row, req)
            return
        except GameError as exc:
            code, why = req.discount_code, str(exc)
            _reprice(req, None)
    raise GameError(f"کد «{code}» از سفارشت برداشته شد: {why}\nمبلغ سفارش الان {req.price_toman:,} تومانه.")


# ── texts on the order ────────────────────────────────────────────────────────
def price_html(req: PurchaseRequest) -> str:
    """The «مبلغ» line(s) of an order."""
    if not req.discount_code:
        return f"💰 مبلغ: <b>{req.price_toman:,} تومان</b>"
    return (f"💰 مبلغ: <s>{req.price_toman + req.discount_off:,}</s> <b>{req.price_toman:,} تومان</b>\n"
            f"🏷 کد {req.discount_code}: <b>{req.discount_off:,}</b> تومان تخفیف")

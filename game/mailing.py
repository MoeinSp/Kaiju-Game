"""«پیام به خریدارها» (owner, 2027-01-01): a message with one button for the players who ever paid, or paid
lately. Written in the web panel (panel/views.py), sent by the bot process (bot/handlers/mailing.py).

The bot takes the players one by one, in id order, and moves `last_user_id` BEFORE each send: a restart in the
middle goes on from the next player and nobody can get the same message twice."""

from __future__ import annotations

import datetime
import html
import re

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from bio_lab.models import Mailing, PurchasePack, PurchaseRequest, ShopItem, User
from game.creature import GameError

MAX_TEXT = 3500        # Telegram takes 4,096 visible characters
MAX_LABEL = 40
MAX_DAYS = 3650
TAGS = ("b", "i", "u", "s")
_TAG = re.compile(r"&lt;(/?)(b|i|u|s)&gt;")
RESULTS = ("sent", "blocked", "failed")


def clean_text(raw: str) -> str:
    """What the owner typed → HTML Telegram takes: <b>, <i>, <u> and <s> work, everything else is plain text."""
    text = (raw or "").replace("\r\n", "\n").strip()
    if not text:
        raise GameError("متن پیام خالیه.")
    if len(text) > MAX_TEXT:
        raise GameError(f"متن خیلی بلنده؛ حداکثر {MAX_TEXT:,} حرف.")
    text = _TAG.sub(r"<\1\2>", html.escape(html.unescape(text), quote=False))
    opened: list[str] = []
    for close, tag in re.findall(r"<(/?)([bius])>", text):
        if not close:
            opened.append(tag)
        elif not opened or opened.pop() != tag:
            raise GameError(f"تگ <{tag}> درست بسته نشده.")
    if opened:
        raise GameError(f"تگ <{opened[-1]}> بسته نشده.")
    if not re.sub(r"<[^>]*>", "", text).strip():
        raise GameError("متن پیام خالیه.")
    return text


def buttons() -> list[dict]:
    """What the button under the message can open: the offers on sale right now, the packs, and a few screens.
    `label` is what it says when the owner leaves the label empty."""
    from game import paid_offers

    out = [{"key": "", "title": "بدون دکمه", "label": ""}]
    for cadence, name in ((paid_offers.CADENCE_WEEKLY, "هفتگی"), (paid_offers.CADENCE_DAILY, "امروز")):
        out += [{"key": f"deal:{it.id}", "title": f"{it.title} ({name}) · {it.price_toman:,} تومان", "label": f"خرید {it.title}"}
                for it in paid_offers.live_items(cadence)]
    out += [{"key": f"item:{it.id}", "title": f"{it.title} · {it.price_toman:,} تومان", "label": f"خرید {it.title}"}
            for it in ShopItem.objects.filter(is_active=True, offer_cadence="", price_toman__gt=0).order_by("sort_order", "id")
            if not it.offer_ends_at or it.offer_ends_at > timezone.now()]
    out += [{"key": f"pack:{p.id}", "title": f"{p.title} · {p.price_toman:,} تومان", "label": f"خرید {p.title}"}
            for p in PurchasePack.objects.filter(active=True).order_by("sort_order", "id")]
    return out + [{"key": "store", "title": "فروشگاه پک‌ها و افرها", "label": "دیدن پک‌ها و افرها"},
                  {"key": "vip", "title": "اشتراک طلایی", "label": "اشتراک طلایی"},
                  {"key": "app", "title": "مینی‌اپ", "label": "باز کردن مینی‌اپ"}]


def save(pk: int, *, text: str, days: int, button: str, label: str) -> Mailing:
    """A draft; `days` 0 = everybody who ever paid."""
    known = {b["key"]: b for b in buttons()}
    if button not in known:
        raise GameError("این دکمه دیگه توی فروش نیست؛ یکی دیگه انتخاب کن.")
    if not 0 <= days <= MAX_DAYS:
        raise GameError(f"تعداد روز باید بین 1 و {MAX_DAYS:,} باشه.")
    values = {"text": clean_text(text), "days": days, "button": button,
              "label": ((label or "").strip() or known[button]["label"])[:MAX_LABEL] if button else ""}
    if pk:
        if not Mailing.objects.filter(pk=pk, status=Mailing.DRAFT).update(**values):
            raise GameError("این پیام دیگه پیش‌نویس نیست.")
        return Mailing.objects.get(pk=pk)
    return Mailing.objects.create(**values)


def buyers(days: int = 0):
    """Players who paid real money (ever, or in the last `days` days) and are not banned."""
    paid = PurchaseRequest.objects.filter(status="approved", price_toman__gt=0)
    if days:
        paid = paid.filter(created_at__gte=timezone.now() - datetime.timedelta(days=days))
    return User.objects.filter(is_banned=False, id__in=paid.values("user_id"))


def start(pk: int) -> Mailing:
    """Hand a draft to the bot. A second press (or a second tab) changes nothing."""
    mail = Mailing.objects.filter(pk=pk).first()
    if mail is None or mail.status != Mailing.DRAFT:
        raise GameError("این پیام قبلاً فرستاده شده یا پاک شده.")
    if mail.button not in {b["key"] for b in buttons()}:
        raise GameError("دکمه‌ی این پیام دیگه توی فروش نیست؛ اول ویرایشش کن.")
    total = buyers(mail.days).count()
    if not total:
        raise GameError("هیچ خریداری توی این بازه نیست.")
    if not Mailing.objects.filter(pk=pk, status=Mailing.DRAFT).update(status=Mailing.SENDING, total=total, started_at=timezone.now()):
        raise GameError("این پیام قبلاً فرستاده شده.")
    return Mailing.objects.get(pk=pk)


def stop(pk: int) -> bool:
    return bool(Mailing.objects.filter(pk=pk, status=Mailing.SENDING).update(status=Mailing.STOPPED, finished_at=timezone.now()))


def delete(pk: int) -> bool:
    """Only a draft: what was sent stays in the list."""
    return bool(Mailing.objects.filter(pk=pk, status=Mailing.DRAFT).delete()[0])


def ask_test(pk: int) -> None:
    """The bot sends the owner alone a copy; the draft stays a draft."""
    if not Mailing.objects.filter(pk=pk, status=Mailing.DRAFT).update(test=True):
        raise GameError("این پیام دیگه پیش‌نویس نیست.")


# ── the bot's side ──

def take_tests() -> list[Mailing]:
    out = []
    for mail in Mailing.objects.filter(test=True):
        if Mailing.objects.filter(pk=mail.pk, test=True).update(test=False):
            out.append(mail)
    return out


def current() -> Mailing | None:
    return Mailing.objects.filter(status=Mailing.SENDING).order_by("started_at", "id").first()


def take_next(pk: int) -> int | None:
    """The next player to write to, marked as done already; None = stopped, or finished just now."""
    with transaction.atomic():
        mail = Mailing.objects.select_for_update().filter(pk=pk, status=Mailing.SENDING).first()
        if mail is None:
            return None
        uid = buyers(mail.days).filter(id__gt=mail.last_user_id).order_by("id").values_list("id", flat=True).first()
        if uid is None:
            mail.status, mail.finished_at = Mailing.DONE, timezone.now()
            mail.save(update_fields=["status", "finished_at"])
            return None
        mail.last_user_id = uid
        mail.save(update_fields=["last_user_id"])
        return uid


def count(pk: int, result: str) -> None:
    assert result in RESULTS
    Mailing.objects.filter(pk=pk).update(**{result: F(result) + 1})

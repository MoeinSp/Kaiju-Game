"""Public marketing / Enamad pages — no staff login required."""

from __future__ import annotations

import logging

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from sitepages.conf import pricing_packs, site_info
from sitepages.forms import InquiryForm

log = logging.getLogger(__name__)

NAV = (
    ("sitepages:home", "خانه"),
    ("sitepages:about", "درباره ما"),
    ("sitepages:pricing", "تعرفه و خرید"),
    ("sitepages:contact", "تماس با ما"),
    ("sitepages:terms", "قوانین"),
    ("sitepages:privacy", "حریم خصوصی"),
    ("sitepages:refund", "مرجوعی"),
    ("sitepages:complaints", "ثبت شکایت"),
)


def _ctx(**extra):
    info = site_info()
    return {"site": info, "nav": NAV, **extra}


def home(request):
    return render(request, "sitepages/home.html", _ctx(packs=pricing_packs()[:3]))


def about(request):
    return render(request, "sitepages/about.html", _ctx())


def terms(request):
    return render(request, "sitepages/terms.html", _ctx())


def privacy(request):
    return render(request, "sitepages/privacy.html", _ctx())


def refund(request):
    return render(request, "sitepages/refund.html", _ctx())


def pricing(request):
    return render(request, "sitepages/pricing.html", _ctx(packs=pricing_packs()))


def _notify_owner(kind: str, form: InquiryForm) -> None:
    """Best-effort: push the inquiry to the bot owner over Telegram."""
    import os
    import urllib.parse
    import urllib.request

    token = (os.environ.get("BOT_TOKEN") or "").strip()
    owner = (os.environ.get("OWNER_TELEGRAM_ID") or "").strip()
    if not token or not owner:
        return
    data = form.cleaned_data
    text = (
        f"📩 {kind}\n"
        f"نام: {data.get('name')}\n"
        f"ایمیل: {data.get('email') or '—'}\n"
        f"تلفن: {data.get('phone') or '—'}\n"
        f"پیام:\n{data.get('message')}"
    )
    body = urllib.parse.urlencode({
        "chat_id": owner,
        "text": text[:3500],
    }).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=8)
    except Exception:  # noqa: BLE001
        log.exception("site inquiry telegram notify failed")


@require_http_methods(["GET", "POST"])
def contact(request):
    form = InquiryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        log.info("contact from %s", form.cleaned_data.get("name"))
        _notify_owner("پیام تماس", form)
        messages.success(request, "پیام شما دریافت شد. به‌زودی پاسخ می‌دهیم.")
        return redirect("sitepages:contact")
    return render(request, "sitepages/contact.html", _ctx(form=form))


@require_http_methods(["GET", "POST"])
def complaints(request):
    form = InquiryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        log.info("complaint from %s: %s", form.cleaned_data.get("name"), form.cleaned_data.get("message")[:200])
        _notify_owner("شکایت سایت", form)
        messages.success(request, "شکایت شما ثبت شد. حداکثر تا ۷۲ ساعت کاری پیگیری می‌شود.")
        return redirect("sitepages:complaints")
    return render(request, "sitepages/complaints.html", _ctx(form=form))

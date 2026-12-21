"""Public Zibal payment callback + result pages (no login)."""

from __future__ import annotations

import logging

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

log = logging.getLogger(__name__)


@require_GET
def zibal_go(request: HttpRequest, pid: int) -> HttpResponse:
    """Pre-gateway hop: warn if the browser IP is outside Iran (VPN), else redirect.

    Telegram URL buttons open here so we can see the player's real IP — the bot
    itself never receives it. ``?continue=1`` skips the block after the warning.
    """
    from bio_lab.models import PurchaseRequest
    from config import get_bot_username
    from game import geoip, zibal as zibal_api

    req = PurchaseRequest.objects.filter(id=pid).first()
    if req is not None and not req.zibal_track_id and req.status in ("awaiting_payment", "awaiting_receipt"):
        # an older button of an order whose price changed since (a discount code): open the new checkout
        from game import purchase
        from game.creature import GameError

        try:
            purchase.start_zibal(req.id)
            req.refresh_from_db()
        except GameError as exc:
            return HttpResponse(str(exc), status=409, content_type="text/plain; charset=utf-8")
    if req is None or not req.zibal_track_id:
        return HttpResponse(
            "سفارش پرداخت پیدا نشد یا منقضی شده. به ربات برگرد و دوباره سفارش بده.",
            status=404,
            content_type="text/plain; charset=utf-8",
        )
    if req.status not in ("awaiting_payment", "awaiting_receipt"):
        # Already paid / cancelled — send them to the result page
        return HttpResponseRedirect(reverse("pay_zibal_result", kwargs={"pid": pid}))

    gateway = zibal_api.gateway_start_url(int(req.zibal_track_id))
    force = (request.GET.get("continue") or "") in ("1", "yes", "true")
    check = geoip.iran_check(request)
    iran = check.get("iran")

    if force or iran is True or iran is None:
        # Unknown geo → fail open so a dead lookup never blocks checkout
        if force:
            log.info(
                "zibal go forced pid=%s ip=%s country=%s",
                pid, check.get("ip"), check.get("country"),
            )
        return HttpResponseRedirect(gateway)

    # Clearly outside Iran — ask to turn VPN off
    bot = get_bot_username() or ""
    bot_url = f"https://t.me/{bot}" if bot else ""
    go_path = reverse("pay_zibal_go", kwargs={"pid": pid})
    ctx = {
        "pid": pid,
        "price": int(req.price_toman or 0),
        "country": check.get("country") or "—",
        "recheck_url": go_path,
        "continue_url": go_path + "?continue=1",
        "bot_url": bot_url,
    }
    return render(request, "pay/zibal_vpn.html", ctx)


@require_GET
def zibal_callback(request: HttpRequest) -> HttpResponse:
    """Zibal redirects the payer here after the gateway step.

    Query params (Zibal): success, trackId, orderId, status, … plus our pid=.
    """
    from game import purchase

    try:
        pid = int(request.GET.get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0
    if pid <= 0:
        return HttpResponse("سفارش نامعتبر است.", status=400, content_type="text/plain; charset=utf-8")

    try:
        success = int(request.GET.get("success") or 0)
    except (TypeError, ValueError):
        success = 0
    track_raw = request.GET.get("trackId")
    try:
        track_id = int(track_raw) if track_raw not in (None, "") else None
    except (TypeError, ValueError):
        track_id = None
    order_id = request.GET.get("orderId")

    try:
        result = purchase.handle_zibal_callback(
            pid=pid, success=success, track_id=track_id, order_id=order_id,
        )
    except Exception:
        log.exception("zibal callback crashed pid=%s", pid)
        result = {
            "ok": False, "status": "retry", "retry": True, "req": None,
            "message": "خطای داخلی. چند لحظه بعد صفحه را دوباره باز کنید.",
        }

    # Persist a short flash via query so reload of result can re-verify if retry
    status = result.get("status") or ("ok" if result.get("ok") else "failed")
    url = reverse("pay_zibal_result", kwargs={"pid": pid})
    if result.get("retry"):
        url += "?retry=1"
    else:
        url += f"?s={status}"
    return HttpResponseRedirect(url)


@require_GET
def zibal_result(request: HttpRequest, pid: int) -> HttpResponse:
    """Human-readable outcome page after callback (or a manual reload)."""
    from bio_lab.models import PurchaseRequest
    from config import get_bot_username
    from game import purchase

    req = PurchaseRequest.objects.filter(id=pid).first()
    retry_flag = request.GET.get("retry") == "1"
    status_q = (request.GET.get("s") or "").strip()

    # Reload after a verify network blip: try again if still awaiting payment
    if retry_flag and req is not None and req.status == "awaiting_payment" and req.zibal_track_id:
        from game import zibal as zibal_api

        try:
            result = purchase.handle_zibal_callback(
                pid=pid,
                success=1,
                track_id=int(req.zibal_track_id),
                order_id=zibal_api.game_order_id(pid),
            )
            req = result.get("req") or PurchaseRequest.objects.filter(id=pid).first()
            ok = bool(result.get("ok"))
            message = result.get("message") or ""
            retry = bool(result.get("retry"))
            status = result.get("status") or ("approved" if ok else "failed")
        except Exception:
            log.exception("zibal result retry failed pid=%s", pid)
            ok, retry, status = False, True, "retry"
            message = "چند لحظه بعد صفحه را دوباره باز کنید."
    elif req is not None and req.status == "approved":
        ok, retry, status = True, False, "approved"
        message = "پرداخت با موفقیت انجام شد و موجودی واریز شد."
    elif req is not None and req.status == "failed":
        ok, retry, status = False, False, "failed"
        message = (
            "پرداخت انجام نشد یا توسط شما لغو شد. "
            "اگر مبلغ از حسابتان کسر شده، تا ۷۲ ساعت آینده به حسابتان برمی‌گردد."
        )
    elif status_q == "credited":
        ok, retry, status = True, False, "credited"
        message = (
            "پرداخت تأیید شد و مبلغ به اعتبار فروشگاهت اضافه شد. "
            "دفعهٔ بعد از صفحهٔ پرداخت می‌تونی با اعتبار خرید کنی."
        )
    elif status_q == "mismatch":
        ok, retry, status = False, False, "mismatch"
        message = "پرداخت با سفارش هم‌خوانی ندارد. با پشتیبانی تماس بگیر."
    elif req is None:
        ok, retry, status = False, False, "mismatch"
        message = "سفارش پیدا نشد."
    else:
        ok, retry, status = False, True, "retry"
        message = "وضعیت پرداخت هنوز مشخص نیست. چند لحظه بعد صفحه را دوباره باز کنید."

    bot = get_bot_username() or ""
    bot_url = f"https://t.me/{bot}" if bot else ""
    try:
        mini_url = f"{purchase.public_base_url()}/app/"
    except Exception:
        mini_url = "/app/"

    ctx = {
        "ok": ok,
        "retry": retry,
        "status": status,
        "message": message,
        "req": req,
        "price": int(req.price_toman) if req else 0,
        "ref": (req.zibal_ref_number if req else "") or "",
        "card": (req.zibal_card_masked if req else "") or "",
        "pid": pid,
        "bot_url": bot_url,
        "mini_url": mini_url,
        "reload_url": reverse("pay_zibal_result", kwargs={"pid": pid}) + "?retry=1",
    }
    return render(request, "pay/zibal_result.html", ctx)

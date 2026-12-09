"""Zibal payment gateway — HTTP client + merchant encryption.

Docs: https://docs.zibal.ir/
No payment business logic lives here; game.purchase owns order state.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import urllib.error
import urllib.request
from typing import Any

from game.creature import GameError

log = logging.getLogger(__name__)

REQUEST_URL = "https://gateway.zibal.ir/v1/request"
VERIFY_URL = "https://gateway.zibal.ir/v1/verify"
START_URL = "https://gateway.zibal.ir/start/{track_id}"
HTTP_TIMEOUT = 15


def toman_to_rial(toman: int) -> int:
    return int(toman) * 10


def rial_to_toman(rial: int) -> int:
    return int(rial) // 10


def gateway_start_url(track_id: int) -> str:
    return START_URL.format(track_id=int(track_id))


# ── merchant encryption (Fernet, key derived from DJANGO_SECRET_KEY) ───────────

def _fernet():
    from cryptography.fernet import Fernet
    from django.conf import settings

    digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_merchant(merchant: str) -> str:
    raw = (merchant or "").strip().encode("utf-8")
    if not raw:
        return ""
    return _fernet().encrypt(raw).decode("ascii")


def decrypt_merchant(token: str) -> str:
    return _fernet().decrypt(token.encode("ascii")).decode("utf-8")


# ── HTTP ──────────────────────────────────────────────────────────────────────

def _post_json(url: str, payload: dict) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        log.error("zibal HTTP %s %s: %s", exc.code, url, detail)
        raise GameError("درگاه بانکی الان پاسخ نداد. چند لحظه بعد دوباره امتحان کن.") from exc
    except urllib.error.URLError as exc:
        log.error("zibal network error %s: %s", url, exc)
        raise GameError("ارتباط با درگاه بانکی برقرار نشد. چند لحظه بعد دوباره امتحان کن.") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        log.error("zibal bad JSON from %s: %s", url, raw[:300])
        raise GameError("پاسخ درگاه بانکی نامعتبر بود.") from exc
    if not isinstance(data, dict):
        raise GameError("پاسخ درگاه بانکی نامعتبر بود.")
    return data


# Player/admin-facing hints for common /v1/request result codes
_REQUEST_ERRORS = {
    102: "مرچنت زیبال پیدا نشد.",
    103: "مرچنت زیبال غیرفعال است.",
    104: "مرچنت زیبال نامعتبر است.",
    105: "مبلغ کمتر از حد مجاز درگاه است.",
    106: (
        "آدرس بازگشت (callback) با دامنه‌ی ثبت‌شده در پنل زیبال یکی نیست. "
        "یا دامنهٔ درگاه را در زیبال به همین سرور عوض کن، "
        "یا «آدرس callback زیبال» را در تنظیمات خرید روی همان دامنه بگذار."
    ),
    113: "مبلغ از سقف مجاز درگاه بیشتر است.",
    115: "IP سرور در پنل زیبال ثبت نشده (IP whitelist).",
    117: "آدرس callback خیلی بلند است.",
    140: "آدرس callback خالی است.",
}


def request_error_message(result: int, api_message: str = "") -> str:
    mapped = _REQUEST_ERRORS.get(int(result or 0))
    if mapped:
        return mapped
    detail = (api_message or "").strip()
    if detail:
        return f"درگاه بانکی درخواست را نپذیرفت ({result}): {detail}"
    return f"درگاه بانکی درخواست را نپذیرفت (کد {result})."


def request_payment(
    *,
    merchant: str,
    amount_rial: int,
    callback_url: str,
    order_id: str,
    description: str = "",
) -> int:
    """Create a Zibal payment. Returns trackId. Raises GameError on failure."""
    payload: dict[str, Any] = {
        "merchant": merchant,
        "amount": int(amount_rial),
        "callbackUrl": callback_url,
        "orderId": str(order_id),
    }
    # Keep description plain ASCII/digits — fancy emoji summaries have caused rejects.
    clean_desc = "".join(
        ch for ch in (description or f"order-{order_id}")
        if ch.isascii() and (ch.isalnum() or ch in " -_#.")
    )[:200].strip() or f"order-{order_id}"
    payload["description"] = clean_desc
    data = _post_json(REQUEST_URL, payload)
    result = data.get("result")
    if result != 100:
        api_msg = str(data.get("message") or "")
        log.warning(
            "zibal request failed result=%s message=%s callback=%s amount=%s",
            result, api_msg, callback_url, amount_rial,
        )
        raise GameError(request_error_message(int(result or 0), api_msg))
    track_id = data.get("trackId")
    if track_id is None:
        log.error("zibal request missing trackId: %s", data)
        raise GameError("درگاه بانکی پاسخ ناقص داد.")
    return int(track_id)


def verify_payment(*, merchant: str, track_id: int) -> dict:
    """Verify a paid track. Returns the raw verify dict.
    Success when result is 100 (first verify) or 201 (already verified)."""
    data = _post_json(VERIFY_URL, {"merchant": merchant, "trackId": int(track_id)})
    return data


def verify_ok(data: dict) -> bool:
    return int(data.get("result") or 0) in (100, 201)

"""Lightweight client IP / Iran detection for payment pre-checks.

Telegram never gives us the player's IP. We only see it when they open our
HTTPS checkout page. Prefer reverse-proxy country headers; fall back to a
short public GeoIP lookup. Fail open when unknown so a dead GeoIP never
blocks payment.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger(__name__)

GEO_TIMEOUT = 4
_PRIVATE_PREFIXES = (
    "127.", "10.", "192.168.", "0.", "::1", "fc", "fd", "fe80:",
)


def client_ip(request) -> str:
    """Best-effort public client IP behind Caddy/nginx/Cloudflare."""
    meta = getattr(request, "META", {}) or {}
    cf = (meta.get("HTTP_CF_CONNECTING_IP") or "").strip()
    if cf:
        return cf.split(",")[0].strip()
    xri = (meta.get("HTTP_X_REAL_IP") or "").strip()
    if xri:
        return xri.split(",")[0].strip()
    xff = (meta.get("HTTP_X_FORWARDED_FOR") or "").strip()
    if xff:
        # leftmost = original client when proxies append
        return xff.split(",")[0].strip()
    return (meta.get("REMOTE_ADDR") or "").strip()


def _is_private(ip: str) -> bool:
    low = (ip or "").lower()
    if not low:
        return True
    if any(low.startswith(p) for p in _PRIVATE_PREFIXES):
        return True
    if low.startswith("172."):
        return _is_172_private(low)
    return False


def _is_172_private(ip: str) -> bool:
    # 172.16.0.0 – 172.31.255.255
    parts = ip.split(".")
    if len(parts) < 2:
        return False
    try:
        return parts[0] == "172" and 16 <= int(parts[1]) <= 31
    except ValueError:
        return False


def header_country(request) -> str | None:
    meta = getattr(request, "META", {}) or {}
    for key in ("HTTP_CF_IPCOUNTRY", "HTTP_X_COUNTRY_CODE", "HTTP_X_APPENGINE_COUNTRY"):
        raw = (meta.get(key) or "").strip().upper()
        if raw and raw not in ("XX", "T1", "UNKNOWN"):
            return raw
    return None


def lookup_country_code(ip: str) -> str | None:
    """Return ISO country code via ip-api.com, or None on failure. Never raises."""
    if not ip or _is_private(ip):
        return None
    url = f"http://ip-api.com/json/{ip}?fields=status,countryCode"
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=GEO_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, OSError) as exc:
        log.warning("geoip lookup failed ip=%s: %s", ip, exc)
        return None
    if not isinstance(data, dict) or data.get("status") != "success":
        return None
    code = str(data.get("countryCode") or "").strip().upper()
    return code or None


def iran_check(request) -> dict[str, Any]:
    """Detect whether the browser IP looks Iranian.

    Returns:
      iran: True / False / None (unknown)
      ip, country, source
    """
    ip = client_ip(request)
    country = header_country(request)
    source = "header" if country else ""
    if not country:
        country = lookup_country_code(ip)
        source = "lookup" if country else "unknown"

    if country == "IR":
        iran: bool | None = True
    elif country:
        iran = False
    else:
        iran = None  # fail open at the call site

    return {
        "iran": iran,
        "ip": ip,
        "country": country or "",
        "source": source,
    }

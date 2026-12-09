"""Zibal gateway checks with mocked HTTP (no real network).

Run: python -m game.zibal_selftest
Creates/deletes a throwaway user.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
from datetime import timedelta

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
# Stable secret so Fernet round-trips in this process
os.environ.setdefault("DJANGO_SECRET_KEY", "zibal-selftest-secret-key-not-for-prod")
os.environ["PUBLIC_BASE_URL"] = "https://example.test"
os.environ["ZIBAL_RELAY_URL"] = "https://starsino.ir/api/payments/relay/game"
os.environ["DAILY_LIMIT_TOMAN"] = "700000"
os.environ.pop("ZIBAL_MERCHANT", None)
django.setup()

from django.utils import timezone  # noqa: E402

from bio_lab.models import BotConfig, PurchaseRequest, User  # noqa: E402
from game import botconfig, purchase, zibal  # noqa: E402
from game.creature import GameError  # noqa: E402

UID = 9100000888
_CALLS: list[tuple[str, dict]] = []
_RESPONSES: list[dict | Exception] = []


class _FakeResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_urlopen(req, timeout=None):
    url = req.full_url if hasattr(req, "full_url") else req.get_full_url()
    # Success notify hits Telegram — ignore (not part of Zibal contract).
    if "api.telegram.org" in url:
        return _FakeResp({"ok": True})
    body = json.loads(req.data.decode("utf-8")) if req.data else {}
    _CALLS.append((url, body))
    if not _RESPONSES:
        raise AssertionError(f"unexpected HTTP call to {url}")
    nxt = _RESPONSES.pop(0)
    if isinstance(nxt, Exception):
        raise nxt
    return _FakeResp(nxt)


def _wipe():
    PurchaseRequest.objects.filter(user_id=UID).delete()
    User.objects.filter(id=UID).delete()


def _user():
    return User.objects.create(id=UID, first_name="zibal", coins=0, dna_fragments=0, diamonds=0)


def _enable_zibal(*, test=True, merchant="live-merchant-xyz"):
    BotConfig.objects.update_or_create(
        id=1,
        defaults={
            "zibal_enabled": True,
            "zibal_test_mode": test,
            "zibal_merchant_enc": "" if test else zibal.encrypt_merchant(merchant),
            "buy_price_per_gold": 1.0,
            "buy_price_per_dna": 1.0,
            "buy_price_per_diamond": 1.0,
        },
    )
    botconfig.refresh_cache()


def _order(user, *, price=10_000, coins=10_000):
    return PurchaseRequest.objects.create(
        user=user,
        coins=coins,
        dna=0,
        diamonds=0,
        price_toman=price,
        status="awaiting_receipt",
    )


def check_request_payload():
    """1) request: amount is toman*10, GAME- orderId, relay callbackUrl with pid."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=12_345)
    _CALLS.clear()
    _RESPONSES[:] = [{"result": 100, "trackId": 4242}]
    result = purchase.start_zibal(req.id, user_id=user.id)
    assert result["track_id"] == 4242
    assert "4242" in result["url"]
    assert len(_CALLS) == 1
    url, body = _CALLS[0]
    assert url.endswith("/v1/request")
    assert body["amount"] == 12_345 * 10
    assert body["merchant"] == "zibal"
    assert body["orderId"] == f"GAME-{req.id}"
    assert body["callbackUrl"].startswith("https://starsino.ir/api/payments/relay/game")
    assert f"pid={req.id}" in body["callbackUrl"]
    assert "Game #" in body["description"]
    req.refresh_from_db()
    assert req.status == "awaiting_payment"
    assert req.payment_method == "zibal"
    assert req.zibal_track_id == 4242
    assert req.zibal_expires_at is not None
    assert req.zibal_expires_at > timezone.now()
    print("ok request payload (rial + GAME- + relay)")


def check_success_zero_no_verify():
    """2) success=0 → failed, verify not called."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user)
    req.zibal_track_id = 99
    req.payment_method = "zibal"
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    _CALLS.clear()
    _RESPONSES[:] = []
    out = purchase.handle_zibal_callback(
        pid=req.id, success=0, track_id=99, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is False
    assert out["status"] == "failed"
    assert _CALLS == []
    req.refresh_from_db()
    assert req.status == "failed"
    print("ok success=0 → failed, no verify")


def check_track_mismatch():
    """3) unrelated trackId → reject, no verify."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user)
    req.zibal_track_id = 111
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    _CALLS.clear()
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=999, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is False
    assert out["status"] == "mismatch"
    assert _CALLS == []
    req.refresh_from_db()
    assert req.status == "awaiting_payment"
    print("ok track mismatch")


def check_non_game_order_id():
    """3b) orderId without GAME- prefix → reject, no verify."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user)
    req.zibal_track_id = 111
    req.status = "awaiting_payment"
    req.save()
    _CALLS.clear()
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=111, order_id=str(req.id),
    )
    assert out["ok"] is False
    assert out["status"] == "mismatch"
    assert _CALLS == []
    print("ok non-GAME orderId rejected")


def check_amount_mismatch():
    """4) verify with wrong amount → not approved."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=5_000, coins=5_000)
    req.zibal_track_id = 55
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    _CALLS.clear()
    _RESPONSES[:] = [{
        "result": 100,
        "amount": 1,
        "orderId": f"GAME-{req.id}",
        "refNumber": "R1",
    }]
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=55, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is False
    assert out["status"] == "mismatch"
    assert any("/v1/verify" in u for u, _ in _CALLS)
    req.refresh_from_db()
    assert req.status != "approved"
    user.refresh_from_db()
    assert user.coins == 0
    print("ok amount mismatch")


def check_verify_success_credits():
    """5) verify OK → approved and balance credited."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=7_000, coins=7_000)
    req.zibal_track_id = 77
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    _RESPONSES[:] = [{
        "result": 100,
        "amount": 7_000 * 10,
        "orderId": f"GAME-{req.id}",
        "refNumber": "REF-77",
        "cardNumber": "6037-****-1234",
    }]
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=77, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is True
    assert out["status"] == "approved"
    req.refresh_from_db()
    assert req.status == "approved"
    assert req.zibal_ref_number == "REF-77"
    user.refresh_from_db()
    assert user.coins == 7_000
    print("ok verify success credits")


def check_idempotent_callback():
    """6) second callback → no double credit."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=3_000, coins=3_000)
    req.zibal_track_id = 33
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    payload = {
        "result": 100,
        "amount": 3_000 * 10,
        "orderId": f"GAME-{req.id}",
        "refNumber": "REF-33",
    }
    _RESPONSES[:] = [dict(payload)]
    purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=33, order_id=f"GAME-{req.id}",
    )
    user.refresh_from_db()
    assert user.coins == 3_000
    _CALLS.clear()
    _RESPONSES[:] = []
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=33, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is True
    assert out["status"] == "approved"
    assert _CALLS == []
    user.refresh_from_db()
    assert user.coins == 3_000
    print("ok idempotent callback")


def check_expired_no_verify():
    """7) more than 2h past expires_at → no verify."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user)
    req.zibal_track_id = 44
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() - timedelta(hours=3)
    req.save()
    _CALLS.clear()
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=44, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is False
    assert out["status"] == "expired"
    assert _CALLS == []
    req.refresh_from_db()
    assert req.status == "awaiting_payment"
    print("ok expired old payment → no verify")


def check_daily_limit():
    """8) rolling 24h cap blocks a new start when used+amount exceeds limit."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    os.environ["DAILY_LIMIT_TOMAN"] = "50000"
    try:
        # Existing pending zibal payment eats the budget
        prior = _order(user, price=40_000, coins=40_000)
        prior.payment_method = "zibal"
        prior.status = "awaiting_payment"
        prior.zibal_expires_at = timezone.now() + timedelta(minutes=10)
        prior.save()
        nxt = _order(user, price=20_000, coins=20_000)
        _CALLS.clear()
        _RESPONSES[:] = []
        try:
            purchase.start_zibal(nxt.id, user_id=user.id)
            raise AssertionError("expected daily limit GameError")
        except GameError as exc:
            assert "سقف" in str(exc)
            assert "باقی‌مانده" in str(exc)
        assert _CALLS == []
        print("ok daily limit blocks start")
    finally:
        os.environ["DAILY_LIMIT_TOMAN"] = "700000"


def check_concurrent_daily_limit():
    """9) concurrent starts under a tight cap — Postgres FOR UPDATE serializes;
    on SQLite we still assert final awaiting total cannot exceed the cap when
    the second start runs after the first has committed."""
    from django.db import connection

    _wipe()
    user = _user()
    _enable_zibal(test=True)
    os.environ["DAILY_LIMIT_TOMAN"] = "100000"
    try:
        if connection.vendor == "sqlite":
            # Sequential under the same rules the lock protects: first commits,
            # second must see it. Concurrent threads are not reliable on SQLite.
            a = _order(user, price=60_000, coins=60_000)
            b = _order(user, price=60_000, coins=60_000)
            _RESPONSES[:] = [{"result": 100, "trackId": 1001}]
            purchase.start_zibal(a.id, user_id=user.id)
            _CALLS.clear()
            _RESPONSES[:] = [{"result": 100, "trackId": 1002}]
            try:
                purchase.start_zibal(b.id, user_id=user.id)
                raise AssertionError("second start should hit daily limit")
            except GameError as exc:
                assert "سقف" in str(exc)
            assert _CALLS == []
            print("ok concurrent daily limit (sqlite sequential)")
            return

        a = _order(user, price=60_000, coins=60_000)
        b = _order(user, price=60_000, coins=60_000)
        _RESPONSES[:] = [
            {"result": 100, "trackId": 1001},
            {"result": 100, "trackId": 1002},
        ]
        errors: list[str] = []
        ok_count = {"n": 0}
        lock = threading.Lock()

        def _run(req_id: int):
            try:
                purchase.start_zibal(req_id, user_id=user.id)
                with lock:
                    ok_count["n"] += 1
            except GameError as exc:
                with lock:
                    errors.append(str(exc))

        t1 = threading.Thread(target=_run, args=(a.id,))
        t2 = threading.Thread(target=_run, args=(b.id,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert ok_count["n"] == 1, f"ok={ok_count['n']} errors={errors}"
        assert any("سقف" in e for e in errors)
        print(f"ok concurrent daily limit (ok={ok_count['n']}, blocked={len(errors)})")
    finally:
        os.environ["DAILY_LIMIT_TOMAN"] = "700000"


def check_encrypt_roundtrip():
    token = zibal.encrypt_merchant("merchant-abc")
    assert token and token != "merchant-abc"
    assert zibal.decrypt_merchant(token) == "merchant-abc"
    print("ok encrypt roundtrip")


def check_network_blip_no_failed():
    """Verify network error → retry, status not failed."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user)
    req.zibal_track_id = 12
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    _RESPONSES[:] = [urllib.error.URLError("boom")]
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=12, order_id=f"GAME-{req.id}",
    )
    assert out["retry"] is True
    assert "چند لحظه" in out["message"]
    req.refresh_from_db()
    assert req.status == "awaiting_payment"
    print("ok network blip → retry")


def main():
    import urllib.request as ur

    original = ur.urlopen
    ur.urlopen = _fake_urlopen
    import game.zibal as zmod

    zmod.urllib.request.urlopen = _fake_urlopen
    try:
        check_encrypt_roundtrip()
        check_request_payload()
        check_success_zero_no_verify()
        check_track_mismatch()
        check_non_game_order_id()
        check_amount_mismatch()
        check_verify_success_credits()
        check_idempotent_callback()
        check_expired_no_verify()
        check_daily_limit()
        check_concurrent_daily_limit()
        check_network_blip_no_failed()
        print("\nALL ZIBAL CHECKS PASSED")
    finally:
        ur.urlopen = original
        zmod.urllib.request.urlopen = original
        _wipe()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _wipe()
        raise

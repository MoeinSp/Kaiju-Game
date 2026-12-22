"""Zibal gateway checks with mocked HTTP (no real network).

Run: python -m game.zibal_selftest
Creates/deletes a throwaway user.
"""

from __future__ import annotations

import json
import os
import urllib.error
from datetime import timedelta

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
# Stable secret so Fernet round-trips in this process
os.environ.setdefault("DJANGO_SECRET_KEY", "zibal-selftest-secret-key-not-for-prod")
os.environ["PUBLIC_BASE_URL"] = "https://example.test"
os.environ["ZIBAL_RELAY_URL"] = "https://starsino.ir/api/payments/relay/game"
os.environ.pop("ZIBAL_MERCHANT", None)
os.environ.pop("DAILY_LIMIT_TOMAN", None)
django.setup()

from django.utils import timezone  # noqa: E402

from bio_lab.models import BotConfig, PurchaseRequest, StoreCreditLedger, User  # noqa: E402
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
    StoreCreditLedger.objects.filter(user_id=UID).delete()
    PurchaseRequest.objects.filter(user_id=UID).delete()
    User.objects.filter(id=UID).delete()


def _user():
    return User.objects.create(
        id=UID, first_name="zibal", coins=0, dna_fragments=0, diamonds=0, store_credit_toman=0,
    )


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
    assert f"/pay/zibal/go/{req.id}/" in result["url"]
    assert "4242" in result["gateway_url"]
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
    print("ok request payload (rial + GAME- + relay + checkout url)")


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


def check_track_reuse():
    """2b) second start_zibal within expiry reuses the same track (no new /request)."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=8_000)
    _RESPONSES[:] = [{"result": 100, "trackId": 555}]
    first = purchase.start_zibal(req.id, user_id=user.id)
    assert first["track_id"] == 555
    assert first.get("reused") is False
    _CALLS.clear()
    _RESPONSES[:] = []  # must not hit Zibal again
    second = purchase.start_zibal(req.id, user_id=user.id)
    assert second["track_id"] == 555
    assert second.get("reused") is True
    assert _CALLS == []
    req.refresh_from_db()
    assert req.zibal_track_id == 555
    print("ok start_zibal reuses track")


def check_track_mismatch():
    """3) paid track ≠ stored → verify + store credit (order stays open)."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=10_000, coins=10_000)
    req.zibal_track_id = 111
    req.status = "awaiting_payment"
    req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
    req.save()
    _CALLS.clear()
    _RESPONSES[:] = [{
        "result": 100,
        "amount": 10_000 * 10,
        "orderId": f"GAME-{req.id}",
        "refNumber": "ORPHAN-999",
    }]
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=999, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is True
    assert out["status"] == "credited"
    assert any("/v1/verify" in u for u, _ in _CALLS)
    req.refresh_from_db()
    assert req.status == "awaiting_payment"  # not auto-approved
    user.refresh_from_db()
    assert user.coins == 0
    assert user.store_credit_toman == 10_000
    assert StoreCreditLedger.objects.filter(zibal_track_id=999).count() == 1
    # second callback same orphan track → no double credit
    _CALLS.clear()
    _RESPONSES[:] = [{
        "result": 201,  # already verified
        "amount": 10_000 * 10,
        "orderId": f"GAME-{req.id}",
    }]
    out2 = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=999, order_id=f"GAME-{req.id}",
    )
    assert out2["status"] == "credited"
    user.refresh_from_db()
    assert user.store_credit_toman == 10_000
    print("ok track mismatch → store credit (idempotent)")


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
    """4) verify with wrong amount → store credit, not pack approve."""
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
        "amount": 4_000 * 10,  # paid less than order
        "orderId": f"GAME-{req.id}",
        "refNumber": "R1",
    }]
    out = purchase.handle_zibal_callback(
        pid=req.id, success=1, track_id=55, order_id=f"GAME-{req.id}",
    )
    assert out["ok"] is True
    assert out["status"] == "credited"
    assert any("/v1/verify" in u for u, _ in _CALLS)
    req.refresh_from_db()
    assert req.status != "approved"
    user.refresh_from_db()
    assert user.coins == 0
    assert user.store_credit_toman == 4_000
    print("ok amount mismatch → store credit")


def check_spend_credit():
    """4b) pay_with_store_credit fulfills when balance covers; refuses when short."""
    _wipe()
    user = _user()
    user.store_credit_toman = 3_000
    user.save(update_fields=["store_credit_toman"])
    req = _order(user, price=5_000, coins=5_000)
    try:
        purchase.pay_with_store_credit(req.id, user_id=user.id)
        raise AssertionError("expected insufficient credit")
    except GameError:
        pass
    user.store_credit_toman = 5_000
    user.save(update_fields=["store_credit_toman"])
    res = purchase.pay_with_store_credit(req.id, user_id=user.id)
    assert res["coins"] == 5_000
    req.refresh_from_db()
    assert req.status == "approved"
    assert req.payment_method == "credit"
    user.refresh_from_db()
    assert user.coins == 5_000
    assert user.store_credit_toman == 0
    assert StoreCreditLedger.objects.filter(reason="purchase_spend", user_id=UID).count() == 1
    print("ok spend store credit")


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


def check_paid_after_cancel_or_new_order():
    """2026-12-22: the player cancelled / ordered again while on the bank page → the money goes to the wallet."""
    for how in ("cancel", "new_order"):
        _wipe()
        user = _user()
        _enable_zibal(test=True)
        req = _order(user, price=50_000, coins=50_000)
        req.zibal_track_id = 51
        req.status = "awaiting_payment"
        req.payment_method = "zibal"
        req.zibal_expires_at = timezone.now() + timedelta(minutes=10)
        req.save()
        if how == "cancel":
            assert purchase.cancel_awaiting(user)
        else:
            purchase.create_pending(user, 20_000, 0, 0)
        req.refresh_from_db()   # still there, so the payment knows whose it is
        assert req.status == "failed"
        assert not PurchaseRequest.objects.filter(id=req.id, status__in=purchase._OPEN_DRAFT).exists()
        _RESPONSES[:] = [{"result": 100, "amount": 500_000, "orderId": f"GAME-{req.id}", "refNumber": "R51"}]
        out = purchase.handle_zibal_callback(pid=req.id, success=1, track_id=51, order_id=f"GAME-{req.id}")
        assert out["status"] == "credited", out
        user.refresh_from_db()
        assert user.store_credit_toman == 50_000 and user.coins == 0
        _RESPONSES[:] = [{"result": 201, "amount": 500_000, "orderId": f"GAME-{req.id}"}]   # already verified
        out = purchase.handle_zibal_callback(pid=req.id, success=1, track_id=51, order_id=f"GAME-{req.id}")
        user.refresh_from_db()
        assert user.store_credit_toman == 50_000   # once
    # a draft that never reached the gateway is still simply deleted
    _wipe()
    user = _user()
    req = _order(user)
    assert purchase.cancel_awaiting(user)
    assert not PurchaseRequest.objects.filter(id=req.id).exists()
    print("ok paid after cancel / new order → wallet")


def check_second_payment_on_paid_order():
    """An order already paid, paid again on another track → that second payment goes to the wallet."""
    _wipe()
    user = _user()
    _enable_zibal(test=True)
    req = _order(user, price=7_000)
    req.zibal_track_id = 70
    req.status = "approved"
    req.save()
    _RESPONSES[:] = [{"result": 100, "amount": 70_000, "orderId": f"GAME-{req.id}", "refNumber": "R71"}]
    out = purchase.handle_zibal_callback(pid=req.id, success=1, track_id=71, order_id=f"GAME-{req.id}")
    assert out["status"] == "credited", out
    user.refresh_from_db()
    assert user.store_credit_toman == 7_000
    _CALLS.clear()
    out = purchase.handle_zibal_callback(pid=req.id, success=1, track_id=70, order_id=f"GAME-{req.id}")
    assert out["status"] == "approved" and _CALLS == []
    print("ok second payment on a paid order → wallet")


def main():
    import urllib.request as ur

    original = ur.urlopen
    ur.urlopen = _fake_urlopen
    import game.zibal as zmod

    zmod.urllib.request.urlopen = _fake_urlopen
    try:
        check_encrypt_roundtrip()
        check_request_payload()
        check_track_reuse()
        check_success_zero_no_verify()
        check_track_mismatch()
        check_non_game_order_id()
        check_amount_mismatch()
        check_spend_credit()
        check_verify_success_credits()
        check_idempotent_callback()
        check_expired_no_verify()
        check_network_blip_no_failed()
        check_paid_after_cancel_or_new_order()
        check_second_payment_on_paid_order()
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

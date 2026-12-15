"""Smoke: rebind a telegram account id + one-shot transfer tokens."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone


def run() -> None:
    from bio_lab.models import AccountTransferToken, Building, Creature, ForgeMaterials, User
    from game import account_transfer as AT
    from game.creature import GameError

    src_id, dst_id = 9_202_015, 9_202_016
    User.objects.filter(id__in=(src_id, dst_id, 9_202_017, 9_202_018)).delete()
    AccountTransferToken.objects.filter(source_id_snapshot__in=(src_id, dst_id)).delete()

    src = User.objects.create(id=src_id, lab_name="SellerLab", lab_xp=1200, cup=400, coins=50_000)
    Building.objects.create(owner=src, building_type="main_hall", level=3)
    Building.objects.create(owner=src, building_type="dust_mine", level=2)
    Creature.objects.create(
        owner=src, name="آژدها", element="fire", rarity="epic",
        level=10, star_level=2, is_active=True,
        base_hp=100, base_atk=20, base_def=10, base_spd=10,
    )
    ForgeMaterials.objects.create(user=src, metal_dust=1234)

    # ── token mint + expiry + revoke ──────────────────────────────────────
    info = AT.create_token(src_id, 24, created_by_id=1)
    assert info["status"] == "active"
    assert info["code"]
    assert info["link"].endswith(f"axfer_{info['code']}")
    assert AT.parse_payload(f"axfer_{info['code']}") == info['code']
    assert AT.parse_payload("ref_123") is None
    assert AT.parse_code_arg(info["code"]) == info["code"]
    assert AT.parse_code_arg(f"axfer_{info['code']}") == info["code"]

    # second mint revokes the first
    info2 = AT.create_token(src_id, 1, created_by_id=1)
    old = AccountTransferToken.objects.get(code=info["code"])
    assert old.revoked_at is not None
    assert info2["code"] != info["code"]

    # expire
    tok = AccountTransferToken.objects.get(code=info2["code"])
    tok.expires_at = timezone.now() - timedelta(minutes=1)
    tok.save(update_fields=["expires_at"])
    try:
        AT.preview_token(info2["code"])
        raise AssertionError("expired token should fail preview")
    except GameError:
        pass

    # fresh token for redeem path
    live = AT.create_token(src_id, 48, created_by_id=1)
    code = live["code"]

    # destination empty shell
    shell = User.objects.create(id=dst_id, lab_name="BuyerTap", coins=5000, diamonds=100)
    assert AT.is_empty_shell(shell)

    preview = AT.preview_token(code)
    assert preview["from_id"] == src_id
    assert preview["creatures"] == 1

    res = AT.redeem_token(code, dst_id)
    assert res["to_id"] == dst_id
    assert not User.objects.filter(id=src_id).exists()
    dst = User.objects.get(id=dst_id)
    assert dst.lab_name == "SellerLab"
    assert dst.lab_xp == 1200
    assert Creature.objects.filter(owner_id=dst_id).count() == 1
    assert Building.objects.filter(owner_id=dst_id, building_type="dust_mine").count() == 1
    assert ForgeMaterials.objects.get(user_id=dst_id).metal_dust == 1234

    used = AccountTransferToken.objects.get(code=code)
    assert used.redeemed_at is not None
    assert used.redeemed_by_id == dst_id
    assert used.source_id is None
    assert used.source_id_snapshot == src_id

    # reuse fails
    try:
        AT.redeem_token(code, 9_202_018)
        raise AssertionError("used token should fail")
    except GameError:
        pass

    # overwrite a progressed destination — blocked without typed confirm
    other_id = 9_202_017
    other = User.objects.create(id=other_id, lab_name="Busy", lab_xp=50, cup=10, coins=9_000)
    Creature.objects.create(
        owner=other, name="سیمرغ", element="fire", rarity="rare",
        level=5, star_level=1, is_active=True,
        base_hp=80, base_atk=15, base_def=8, base_spd=12,
    )
    prev = AT.preview_transfer(dst_id, other_id)
    assert prev["overwrite_dest"] is True
    assert prev["confirm_phrase"] == AT.overwrite_confirm_phrase(other_id)
    try:
        AT.transfer_account(dst_id, other_id)
        raise AssertionError("overwrite without confirm must fail")
    except GameError:
        pass
    try:
        AT.transfer_account(dst_id, other_id, confirm="wrong")
        raise AssertionError("wrong phrase must fail")
    except GameError:
        pass

    ov = AT.transfer_account(dst_id, other_id, confirm=prev["confirm_phrase"])
    assert ov["to_id"] == other_id
    assert ov["overwrite_dest"] is True
    assert not User.objects.filter(id=dst_id).exists()
    assert not Creature.objects.filter(owner_id=other_id, name="سیمرغ").exists()
    moved = User.objects.get(id=other_id)
    assert moved.lab_name == "SellerLab"
    assert Creature.objects.filter(owner_id=other_id, name="آژدها").count() == 1

    User.objects.filter(id__in=(src_id, dst_id, other_id, 9_202_018)).delete()
    AccountTransferToken.objects.filter(code__in=(info["code"], info2["code"], code)).delete()


if __name__ == "__main__":
    import os
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
    django.setup()
    run()
    print("account_transfer_selftest OK")

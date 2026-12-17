"""Smoke: rebind a telegram account id + one-shot transfer tokens."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone


def run() -> None:
    from bio_lab.models import (
        AccountTransferToken,
        ActivityHour,
        Building,
        Creature,
        ForgeMaterials,
        User,
    )
    from game import account_transfer as AT
    from game.creature import GameError

    ids = (9_202_015, 9_202_016, 9_202_017, 9_202_018, 9_202_019, 9_202_020, 9_202_021, 9_202_022)
    src_id, dst_id = 9_202_015, 9_202_016
    User.objects.filter(id__in=ids).delete()
    ActivityHour.objects.filter(user_id__in=ids).delete()
    AccountTransferToken.objects.filter(source_id_snapshot__in=ids).delete()

    # ── is_empty_shell must catch wallet / building mules ─────────────────
    mule = User.objects.create(id=9_202_019, lab_name="Mule", coins=5000, bank_gold=80_000)
    assert AT.is_empty_shell(mule) is False
    mule.bank_gold = 0
    mule.save(update_fields=["bank_gold"])
    assert AT.is_empty_shell(mule) is True
    Building.objects.create(owner=mule, building_type="gold_collector", level=2)
    assert AT.is_empty_shell(mule) is False
    User.objects.filter(id=9_202_019).delete()

    old = timezone.now() - timedelta(days=10)
    src = User.objects.create(id=src_id, lab_name="SellerLab", lab_xp=1200, cup=400, coins=50_000)
    User.objects.filter(id=src_id).update(created_at=old)
    src.refresh_from_db()
    Building.objects.create(owner=src, building_type="main_hall", level=3)
    Building.objects.create(owner=src, building_type="dust_mine", level=2)
    Creature.objects.create(
        owner=src, name="آژدها", element="fire", rarity="epic",
        level=10, star_level=2, is_active=True,
        base_hp=100, base_atk=20, base_def=10, base_spd=10,
    )
    ForgeMaterials.objects.create(user=src, metal_dust=1234)
    ActivityHour.objects.create(user_id=src_id, day="2026-01-01", hour=10, private=True)

    # banned source cannot mint / transfer
    banned_id = 9_202_020
    User.objects.create(id=banned_id, lab_name="Banned", is_banned=True, coins=1000)
    User.objects.filter(id=banned_id).update(created_at=old)
    try:
        AT.create_token(banned_id, 1, created_by_id=1)
        raise AssertionError("banned source must not mint")
    except GameError:
        pass

    # admin source cannot mint (privilege must not travel)
    admin_id = 9_202_021
    User.objects.create(id=admin_id, lab_name="Admin", is_admin=True, coins=1000)
    User.objects.filter(id=admin_id).update(created_at=old)
    try:
        AT.create_token(admin_id, 1, created_by_id=1)
        raise AssertionError("admin source must not mint")
    except GameError:
        pass

    # brand-new account cannot mint (age gate) — timer only, no rule text
    new_id = 9_202_022
    User.objects.create(id=new_id, lab_name="NewLab", coins=1000)
    try:
        AT.create_token(new_id, 1, created_by_id=1)
        raise AssertionError("new account must wait a week")
    except GameError as exc:
        assert "دیگه دوباره امتحان کن" in str(exc)
        assert "هفته" not in str(exc)
    User.objects.filter(id=new_id).delete()

    # ── token mint + expiry + revoke ──────────────────────────────────────
    info = AT.create_token(src_id, 24, created_by_id=1)
    assert info["status"] == "active"
    assert info["code"]
    assert info["link"].endswith(f"axfer_{info['code']}")
    assert AT.parse_payload(f"axfer_{info['code']}") == info["code"]
    assert AT.parse_payload("ref_123") is None
    assert AT.parse_code_arg(info["code"]) == info["code"]
    assert AT.parse_code_arg(f"axfer_{info['code']}") == info["code"]
    assert AT.parse_code_arg(f"https://t.me/SomeBot?start=axfer_{info['code']}") == info["code"]
    assert AT.parse_code_arg(f"t.me/SomeBot?start=axfer_{info['code']}&x=1") == info["code"]
    assert AT.parse_code_arg(f"لینک: {info['link']}") == info["code"]
    # overwrite phrase: ZWNJ / Arabic digits / typed without half-space must match
    phrase = AT.overwrite_confirm_phrase(123456)
    assert "\u200c" not in phrase
    assert AT.confirm_phrases_match(phrase, phrase)
    assert AT.confirm_phrases_match("پاک‌کن-123456", phrase)  # typed/copied with ZWNJ
    assert AT.confirm_phrases_match("پاککن-۱۲۳۴۵۶", phrase)  # Persian digits
    assert not AT.confirm_phrases_match("پاککن-999", phrase)

    # weekly mint lock: second mint without waiting must fail
    try:
        AT.create_token(src_id, 1, created_by_id=1)
        raise AssertionError("second mint inside a week must fail")
    except GameError as exc:
        assert "دیگه دوباره امتحان کن" in str(exc)

    # backdate the first mint so remint is allowed (revokes the first)
    AccountTransferToken.objects.filter(code=info["code"]).update(
        created_at=timezone.now() - timedelta(days=8),
    )
    info2 = AT.create_token(src_id, 1, created_by_id=1)
    old_tok = AccountTransferToken.objects.get(code=info["code"])
    assert old_tok.revoked_at is not None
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

    # fresh token for redeem path (backdate prior mints so weekly mint lock allows it)
    AccountTransferToken.objects.filter(source_id_snapshot=src_id).update(
        created_at=timezone.now() - timedelta(days=8),
    )
    live = AT.create_token(src_id, 48, created_by_id=1)
    code = live["code"]

    # destination empty shell — but leave a colliding ActivityHour row (no FK)
    shell = User.objects.create(id=dst_id, lab_name="BuyerTap", coins=5000, diamonds=100)
    assert AT.is_empty_shell(shell)
    ActivityHour.objects.create(user_id=dst_id, day="2026-01-01", hour=10, private=False)

    preview = AT.preview_token(code)
    assert preview["from_id"] == src_id
    assert preview["creatures"] == 1

    res = AT.redeem_token(code, dst_id)
    assert res["to_id"] == dst_id
    assert not User.objects.filter(id=src_id).exists()
    dst = User.objects.get(id=dst_id)
    assert dst.lab_name == "SellerLab"
    assert dst.lab_xp == 1200
    assert dst.is_admin is False
    assert dst.account_transfer_ready_at is not None
    assert dst.account_transfer_ready_at > timezone.now()
    assert Creature.objects.filter(owner_id=dst_id).count() == 1
    assert Building.objects.filter(owner_id=dst_id, building_type="dust_mine").count() == 1
    assert ForgeMaterials.objects.get(user_id=dst_id).metal_dust == 1234
    assert ActivityHour.objects.filter(user_id=dst_id, day="2026-01-01", hour=10).count() == 1

    used = AccountTransferToken.objects.get(code=code)
    assert used.redeemed_at is not None
    assert used.redeemed_by_id == dst_id
    assert used.source_id is None
    assert used.source_id_snapshot == src_id

    # transferred account cannot mint again until cooldown ends
    try:
        AT.create_token(dst_id, 1, created_by_id=1)
        raise AssertionError("post-transfer cooldown must block mint")
    except GameError as exc:
        assert "دیگه دوباره امتحان کن" in str(exc)

    # reuse fails
    try:
        AT.redeem_token(code, 9_202_018)
        raise AssertionError("used token should fail")
    except GameError:
        pass

    # clear post-transfer cooldown so later overwrite path can run
    User.objects.filter(id=dst_id).update(account_transfer_ready_at=None)

    # banned destination cannot be overwritten (ban laundering)
    banned_dest = 9_202_018
    User.objects.create(id=banned_dest, lab_name="BannedDest", is_banned=True, coins=100)
    try:
        AT.preview_transfer(dst_id, banned_dest)
        raise AssertionError("banned dest must block preview")
    except GameError:
        pass
    User.objects.filter(id=banned_dest).delete()

    # bank-gold mule needs typed overwrite confirm
    bank_mule_id = 9_202_019
    User.objects.create(id=bank_mule_id, lab_name="BankMule", coins=5000, bank_gold=50_000)
    bank_prev = AT.preview_transfer(dst_id, bank_mule_id)
    assert bank_prev["overwrite_dest"] is True
    try:
        AT.transfer_account(dst_id, bank_mule_id)
        raise AssertionError("bank mule wipe without phrase must fail")
    except GameError:
        pass
    User.objects.filter(id=bank_mule_id).delete()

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

    phrase = prev["confirm_phrase"]
    assert AT.confirm_phrases_match(phrase, phrase)
    assert AT.confirm_phrases_match(f"پاک کن-{other_id}", phrase)
    assert AT.confirm_phrases_match(f"پاککن–{other_id}", phrase)  # en-dash
    assert AT.confirm_phrases_match(f"لطفا پاککن{other_id}", phrase)
    assert AT.looks_like_overwrite_confirm(f"پاککن-{other_id}")
    assert not AT.confirm_phrases_match(f"پاککن-{other_id + 1}", phrase)

    AT.set_pending_overwrite(other_id, "ABCD1234EFGH", phrase)
    pending = AT.get_pending_overwrite(other_id)
    assert pending is not None and pending["code"] == "ABCD1234EFGH"
    AT.clear_pending_overwrite(other_id)
    assert AT.get_pending_overwrite(other_id) is None

    ov = AT.transfer_account(dst_id, other_id, confirm=prev["confirm_phrase"])
    assert ov["to_id"] == other_id
    assert ov["overwrite_dest"] is True
    assert not User.objects.filter(id=dst_id).exists()
    assert not Creature.objects.filter(owner_id=other_id, name="سیمرغ").exists()
    moved = User.objects.get(id=other_id)
    assert moved.lab_name == "SellerLab"
    assert moved.is_admin is False
    assert Creature.objects.filter(owner_id=other_id, name="آژدها").count() == 1

    User.objects.filter(id__in=ids).delete()
    ActivityHour.objects.filter(user_id__in=ids).delete()
    AccountTransferToken.objects.filter(source_id_snapshot__in=ids).delete()


if __name__ == "__main__":
    import os
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
    django.setup()
    run()
    print("account_transfer_selftest OK")

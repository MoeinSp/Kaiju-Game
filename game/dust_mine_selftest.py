"""Smoke: dust_mine seeds, produces metal_dust into ForgeMaterials, not User."""

from __future__ import annotations


def run() -> None:
    import datetime

    from django.utils import timezone

    from bio_lab.models import Building, User
    from game import constants, forge_mats
    from game.buildings import collect, get_or_create_buildings, pending_amount, production_rate

    assert "dust_mine" in constants.BUILDING_TYPES
    cfg = constants.BUILDING_PRODUCTION["dust_mine"]
    assert cfg["resource"] == "metal_dust"
    assert cfg["rate_per_hour"] == 2.5
    assert cfg.get("worker_bonus_cap") == 3.5
    assert cfg.get("influence_mult") == 0.1
    assert constants.BUILDING_UNLOCK_HALL_LEVEL["dust_mine"] == 3
    # scaled influence — a max mythic alone must NOT fill the 3.5 cap
    mythic_max = constants.mine_influence("mythic", constants.MINE_INFLUENCE_REF_POWER) * 0.1
    assert mythic_max < 3.5
    assert abs(mythic_max - 1.2) < 1e-6
    assert constants.building_max_level("dust_mine") == 6
    assert constants.building_max_level("gold_collector") == 6
    assert constants.building_max_level("diamond_collector") == 6
    assert constants.building_max_level("dna_lab") == 6
    assert constants.building_max_level("fusion_lab") == 5
    # slower / dearer than default producers
    assert constants.building_upgrade_minutes("dust_mine", 1) == 360      # 6h
    assert constants.building_upgrade_minutes("dust_mine", 6) == 14400    # 10d
    assert constants.building_upgrade_gold("dust_mine", 1) == 5_000
    assert constants.building_upgrade_gold("dust_mine", 6) == 3_000_000
    assert constants.building_upgrade_gold("gold_collector", 6) == 2_000_000

    user = User.objects.create(id=9_101_014, lab_name="DustMineT", first_name="dust-mine-test")
    try:
        Building.objects.filter(owner=user).delete()
        Building.objects.create(owner=user, building_type="main_hall", level=3)
        buildings = get_or_create_buildings(user)
        by_type = {b.building_type: b for b in buildings}
        assert "dust_mine" in by_type
        mine = by_type["dust_mine"]
        assert mine.level == 0

        mine.level = 2
        mine.last_collected_at = timezone.now() - datetime.timedelta(hours=4)
        mine.banked_pending = 0.0
        mine.save(update_fields=["level", "last_collected_at", "banked_pending"])

        rate = production_rate(mine, 0.0)
        assert abs(rate - 5.0) < 1e-6  # 2.5 × level 2
        pending = pending_amount(mine)
        assert pending >= 19  # ~20 over 4h; allow floor

        before = forge_mats.snapshot(user)["metal_dust"]
        amount, resource = collect(user, mine)
        assert resource == "metal_dust"
        assert amount == pending
        after = forge_mats.snapshot(user)["metal_dust"]
        assert after == before + amount
        assert pending_amount(mine) == 0
    finally:
        User.objects.filter(id=user.id).delete()


if __name__ == "__main__":
    import os
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
    django.setup()
    run()
    print("dust_mine_selftest OK")

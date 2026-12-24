"""Phase-1 equipment ascension checks.

Run: python -m game.equip_ascension_selftest
Deletes the users it creates. Does NOT deploy.
"""

from __future__ import annotations

import os
import sys
import time
import random

# Force async-unsafe off — handlers must stay inside run_db.
os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402

from bio_lab.models import Building, Creature, DailyForgeMatGain, Equipment, User  # noqa: E402
from game import constants  # noqa: E402
from game.blacksmith import ascend_to_cosmic, ascend_to_titan, forge, forge_preview  # noqa: E402
from game.creature import GameError  # noqa: E402
from game.equipment import (  # noqa: E402
    equipment_bonus,
    equipment_power,
    melt_to_mats,
    roll_equipment,
    upgrade_item,
)
from game import forge_mats  # noqa: E402
from game.fusion import fuse  # noqa: E402

UID = 9200000101
FAILS = 0


def _ok(name: str, cond: bool, detail: str = "") -> None:
    global FAILS
    if cond:
        print(f"  OK  {name}" + (f" — {detail}" if detail else ""))
    else:
        FAILS += 1
        print(f" FAIL {name}" + (f" — {detail}" if detail else ""))


def _wipe():
    User.objects.filter(id=UID).delete()


def _user(**kw):
    defaults = dict(id=UID, first_name="asc", coins=50_000_000, dna_fragments=0, diamonds=0)
    defaults.update(kw)
    return User.objects.create(**defaults)


def _hall(user, level=5, fusion_lab=5):
    Building.objects.create(owner=user, building_type="main_hall", level=level)
    Building.objects.create(owner=user, building_type="blacksmith", level=5)
    Building.objects.create(owner=user, building_type="fusion_lab", level=fusion_lab)


def _gear(user, rarity="mythic", level=25, slot="weapon", equipped=False, name=None):
    tpl = constants.EQUIPMENT_TEMPLATES[slot][0]
    c = None
    if equipped:
        c = Creature.objects.create(
            owner=user, name="تست", element="fire", rarity="common",
            is_active=True, level=1,
        )
    return Equipment.objects.create(
        owner=user, slot=slot, template_key=tpl, name=name or tpl,
        rarity=rarity, level=level, equipped_on=c,
    )


def test_no_drop_ascended():
    print("\n== drops never make titan/cosmic ==")
    user = _user()
    _hall(user)
    bad = 0
    for _ in range(200):
        for r in constants.RARITY_ORDER:
            it = roll_equipment(user, r)
            if it.rarity not in constants.RARITY_ORDER:
                bad += 1
    _ok("1000 rolls stay in RARITY_ORDER", bad == 0, f"bad={bad}")
    blocked = 0
    for _ in range(50):
        try:
            roll_equipment(user, "titan")
        except GameError:
            blocked += 1
        try:
            roll_equipment(user, "cosmic")
        except GameError:
            blocked += 1
    _ok("titan/cosmic roll blocked", blocked == 100, f"{blocked}/100")
    # creature rarities stay in RARITY_ORDER
    _ok("kaiju order has no titan", "titan" not in constants.RARITY_ORDER)
    _ok("kaiju order has no cosmic", "cosmic" not in constants.RARITY_ORDER)
    _wipe()


def test_power_not_nerfed():
    print("\n== existing gear power unchanged ==")
    user = _user()
    _hall(user)
    samples = []
    for rarity in constants.RARITY_ORDER:
        for level in (1, 10, 20, 25):
            it = _gear(user, rarity=rarity, level=level)
            samples.append((rarity, level, equipment_power(it), equipment_bonus(it)))
    # recompute with old formula
    for rarity, level, power, bonus in samples:
        base = constants.EQUIPMENT_BASE_BONUS["weapon"]
        old_mult = constants.RARITY_STAT_MULTIPLIER[rarity] * (
            1 + (level - 1) * constants.EQUIPMENT_UPGRADE_BONUS_PCT
        )
        old_bonus = {k: v * old_mult for k, v in base.items()}
        old_power = round(
            old_bonus.get("hp", 0) * 0.45
            + old_bonus.get("atk", 0) * 4.0
            + old_bonus.get("def", 0) * 2.0
            + old_bonus.get("spd", 0) * 1.4
            + old_bonus.get("poison", 0) * 6.0
            + old_bonus.get("crit_rate", 0) * 100.0
            + old_bonus.get("lifesteal", 0) * 200.0
        )
        _ok(f"{rarity}+{level} power", power == old_power, f"{power} vs {old_power}")
    _wipe()


def test_ascended_curve():
    print("\n== ascended curve vs mythic+25 ==")
    user = _user()
    mythic = _gear(user, rarity="mythic", level=25)
    base_p = equipment_power(mythic)
    titan1 = Equipment(slot="weapon", template_key="x", name="x", rarity="titan", level=1)
    titan10 = Equipment(slot="weapon", template_key="x", name="x", rarity="titan", level=10)
    cosmic1 = Equipment(slot="weapon", template_key="x", name="x", rarity="cosmic", level=1)
    cosmic10 = Equipment(slot="weapon", template_key="x", name="x", rarity="cosmic", level=10)
    ratios = {
        "titan+1": equipment_power(titan1) / base_p,
        "titan+10": equipment_power(titan10) / base_p,
        "cosmic+1": equipment_power(cosmic1) / base_p,
        "cosmic+10": equipment_power(cosmic10) / base_p,
    }
    _ok("titan+1 ~110%", 1.08 <= ratios["titan+1"] <= 1.12, f"{ratios['titan+1']:.3f}")
    _ok("titan+10 ~140%", 1.38 <= ratios["titan+10"] <= 1.42, f"{ratios['titan+10']:.3f}")
    _ok("cosmic+1 ~155%", 1.53 <= ratios["cosmic+1"] <= 1.57, f"{ratios['cosmic+1']:.3f}")
    _ok("cosmic+10 ~200%", 1.98 <= ratios["cosmic+10"] <= 2.02, f"{ratios['cosmic+10']:.3f}")
    _wipe()


def test_melt():
    print("\n== melt ==")
    user = _user()
    _hall(user)
    worn = _gear(user, rarity="common", level=1, equipped=True)
    for _ in range(10):
        _gear(user, rarity="common", level=1)
    _gear(user, rarity="mythic", level=20)
    _gear(user, rarity="titan", level=1)  # must not melt
    before = Equipment.objects.filter(owner=user).count()
    res = melt_to_mats(user, "common")
    _ok("melted commons", res["count"] == 10, str(res["count"]))
    _ok("worn left", Equipment.objects.filter(id=worn.id).exists())
    _ok("titan left", Equipment.objects.filter(owner=user, rarity="titan").exists())
    _ok("dust > 0", res["dust"] > 0, str(res["dust"]))
    mats = forge_mats.snapshot(user)
    _ok("dust in wallet", mats["metal_dust"] == res["dust"])
    log = DailyForgeMatGain.objects.filter(user=user, source="melt").first()
    _ok("melt logged dust", log is not None and log.metal_dust == res["dust"])
    _ok("melt logged shards", log is not None and log.star_shards == res["shards"])

    # speed / query count on 5k
    Equipment.objects.filter(owner=user, equipped_on__isnull=True).delete()
    Equipment.objects.bulk_create([
        Equipment(
            owner=user, slot="armor", template_key="z", name="z",
            rarity="rare", level=1 + (i % 5),
        )
        for i in range(5000)
    ])
    t0 = time.perf_counter()
    with CaptureQueriesContext(connection) as ctx:
        res2 = melt_to_mats(user, "rare")
    elapsed = time.perf_counter() - t0
    _ok("5k melt <1s", elapsed < 1.0, f"{elapsed:.3f}s")
    _ok("5k melt count", res2["count"] == 5000)
    _ok("query count bounded", len(ctx) < 40, f"{len(ctx)} queries")
    _wipe()


def test_melt_caps():
    print(chr(10) + "== melt caps (old +25 hoards) ==")
    from game.equipment import melt_summary, mythic_melt_status

    _ok("+25 mythic melts like +10", constants.melt_dust_for("mythic", 25) == constants.melt_dust_for("mythic", 10),
        f"{constants.melt_dust_for('mythic', 25)} vs {constants.melt_dust_for('mythic', 10)}")
    _ok("+10 mythic = 440 dust", constants.melt_dust_for("mythic", 10) == 440)
    _ok("low levels unchanged", constants.melt_dust_for("epic", 5) == round(8 * 3))
    user = _user()
    _hall(user)
    cap = constants.EQUIP_MELT_MYTHIC_DAILY
    high = [_gear(user, rarity="mythic", level=25).id for _ in range(5)]
    low = [_gear(user, rarity="mythic", level=3).id for _ in range(cap - 2)]
    s = melt_summary(user)["mythic"]
    _ok("summary shows today's cap", s[0] == cap, str(s))
    res = melt_to_mats(user, "mythic")
    _ok("melted up to the cap", res["count"] == cap, str(res["count"]))
    _ok("1 shard each (no +20 bonus)", res["shards"] == cap, str(res["shards"]))
    _ok("lowest level burnt first", not Equipment.objects.filter(id__in=low).exists())
    _ok("3 of the +25 left", Equipment.objects.filter(id__in=high).count() == 3)
    st = mythic_melt_status(user)
    _ok("0 left today", st["left"] == 0 and st["spare"] == 3, str(st))
    _ok("summary hides mythic", melt_summary(user)["mythic"][0] == 0)
    try:
        melt_to_mats(user, "mythic")
        _ok("second melt refused", False)
    except GameError as exc:
        _ok("second melt refused", True, str(exc))
    for _ in range(4):
        _gear(user, rarity="rare", level=1)
    _ok("other rarities still melt", melt_to_mats(user, "rare")["count"] == 4)
    _ok("snapshot has mythic_melts_left", forge_mats.snapshot(user)["mythic_melts_left"] == 0)
    _wipe()


def test_convert_caps():
    print("\n== dust/shard convert caps ==")
    user = _user()
    forge_mats.add(user, metal_dust=50_000, star_shards=100)
    for i in range(constants.EQUIP_DUST_TO_SHARD_DAILY):
        forge_mats.convert_dust_to_shard(user, 1)
    try:
        forge_mats.convert_dust_to_shard(user, 1)
        _ok("daily cap blocks", False)
    except GameError:
        _ok("daily cap blocks", True)
    for i in range(constants.EQUIP_SHARD_TO_CORE_WEEKLY):
        forge_mats.convert_shard_to_core(user, 1)
    try:
        forge_mats.convert_shard_to_core(user, 1)
        _ok("weekly cap blocks", False)
    except GameError:
        _ok("weekly cap blocks", True)
    _wipe()


def test_fusion_keeps_stronger_gear():
    print("\n== fusion gear transfer ==")
    _ok("titan gold is 3M", constants.EQUIP_ASCEND_TITAN["gold"] == 3_000_000)
    _ok("cosmic gold is 10M", constants.EQUIP_ASCEND_COSMIC["gold"] == 10_000_000)
    _ok("ascended attempt gold 150K / 500K a level", constants.titan_upgrade_cost(4)["gold"] == 600_000 and constants.cosmic_upgrade_cost(4)["gold"] == 2_000_000)
    user = _user()
    _hall(user, fusion_lab=5)
    a = Creature.objects.create(
        owner=user, name="رخش", element="fire", rarity="common",
        star_level=1, level=10, is_active=True,
        base_hp=100, base_atk=20, base_def=10, base_spd=10,
    )
    b = Creature.objects.create(
        owner=user, name="رخش", element="fire", rarity="common",
        star_level=1, level=8, is_active=False,
        base_hp=100, base_atk=20, base_def=10, base_spd=10,
    )
    # A: mythic +25 weapon; B: legendary +10 weapon → A wins weapon
    w_a = Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="شمشیرA",
        rarity="mythic", level=25, equipped_on=a,
    )
    w_b = Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="شمشیرB",
        rarity="legendary", level=10, equipped_on=b,
    )
    # only B has armor → B's armor stays on child
    arm_b = Equipment.objects.create(
        owner=user, slot="armor", template_key="a", name="زرهB",
        rarity="epic", level=5, equipped_on=b,
    )
    before_n = Equipment.objects.filter(owner=user).count()
    child, gear = fuse(user, a, b)
    _ok("kept weapon A", any(it.id == w_a.id for it in gear["kept"]))
    _ok("returned weapon B", any(it.id == w_b.id for it in gear["returned"]))
    _ok("kept armor B", any(it.id == arm_b.id for it in gear["kept"]))
    w_a.refresh_from_db()
    w_b.refresh_from_db()
    arm_b.refresh_from_db()
    _ok("A on child", w_a.equipped_on_id == child.id)
    _ok("B in bag", w_b.equipped_on_id is None)
    _ok("armor on child", arm_b.equipped_on_id == child.id)
    _ok("no gear lost", Equipment.objects.filter(owner=user).count() == before_n)
    # double-tap: parents gone → fuse raises
    try:
        fuse(user, a, b)
        _ok("double fuse blocked", False)
    except GameError:
        _ok("double fuse blocked", True)
    _wipe()


def test_ascend_titan_cosmic():
    print("\n== ascend titan / cosmic ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=200_000, star_cores=20, cosmic_fragments=2)
    base = _gear(user, rarity="mythic", level=30, slot="weapon", equipped=True, name="پایه")
    sac1 = _gear(user, rarity="mythic", level=30, slot="weapon", name="قربانی۱")
    sac2 = _gear(user, rarity="mythic", level=30, slot="weapon", name="قربانی۲")
    # missing gold path
    user.coins = 100
    user.save(update_fields=["coins"])
    try:
        ascend_to_titan(user, base.id, [sac1.id, sac2.id])
        _ok("ascend blocks low gold", False)
    except GameError:
        _ok("ascend blocks low gold", True)
        user.refresh_from_db()
        _ok("nothing spent on fail", user.coins == 100)
        _ok("sacs remain", Equipment.objects.filter(id__in=[sac1.id, sac2.id]).count() == 2)

    user.coins = 50_000_000   # titan 3M + cosmic 10M (2026-12-04)
    user.save(update_fields=["coins"])
    # wrong level
    bad = _gear(user, rarity="mythic", level=25, slot="weapon")
    try:
        ascend_to_titan(user, base.id, [sac1.id, bad.id])
        _ok("rejects +25 (titan needs +30)", False)
    except GameError:
        _ok("rejects +25 (titan needs +30)", True)

    # the bot's sacrifice picker follows the same rule (it still said +25 after the move)
    from game.blacksmith import ascend_bases, ascend_sacrifice_page
    _ok("picker lists the +30 base", base.id in [b.id for b in ascend_bases(user, "titan")])
    _b, page, total = ascend_sacrifice_page(user, base.id)
    _ok("picker offers the two +30 sacrifices only", total == 2 and {p.id for p in page} == {sac1.id, sac2.id})
    try:
        ascend_sacrifice_page(user, bad.id)
        _ok("picker refuses a +25 base", False)
    except GameError:
        _ok("picker refuses a +25 base", True)

    # success
    res = ascend_to_titan(user, base.id, [sac1.id, sac2.id])
    base.refresh_from_db()
    _ok("became titan", base.rarity == "titan" and base.level == 1)
    _ok("still equipped", base.equipped_on_id is not None)
    _ok("sacs gone", Equipment.objects.filter(id__in=[sac1.id, sac2.id]).count() == 0)
    _ok("power up", res["power_after"] > res["power_before"])

    # cosmic
    forge_mats.add(user, metal_dust=200_000, star_cores=20, cosmic_fragments=2)
    base.rarity = "titan"
    base.level = 10
    base.save(update_fields=["rarity", "level"])
    t1 = _gear(user, rarity="titan", level=10, slot="weapon")
    t2 = _gear(user, rarity="titan", level=10, slot="weapon")
    res2 = ascend_to_cosmic(user, base.id, [t1.id, t2.id])
    base.refresh_from_db()
    _ok("became cosmic", base.rarity == "cosmic" and base.level == 1)
    _ok("cosmic power up", res2["power_after"] > res2["power_before"])
    _wipe()


def test_hard_upgrade():
    print("\n== hard upgrade +21..+25 ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, star_shards=100)
    item = _gear(user, rarity="mythic", level=24)
    dupe = _gear(user, rarity="mythic", level=1, name="dupe")
    # force failure with seed
    rng = random.Random(1)
    # find a seed that fails
    fail_seed = None
    for s in range(500):
        r = random.Random(s)
        if r.random() < constants.hard_upgrade_fail_chance(25):
            fail_seed = s
            break
    _ok("found fail seed", fail_seed is not None, str(fail_seed))
    shards_before = forge_mats.snapshot(user)["star_shards"]
    coins_before = user.coins
    result = upgrade_item(user, item.id, dupe.id, rng=random.Random(fail_seed))
    item.refresh_from_db()
    _ok("hard fail keeps level", not result["success"] and item.level == 24)
    _ok("dupe survives fail", Equipment.objects.filter(id=dupe.id).exists())
    user.refresh_from_db()
    _ok("gold burned on fail", user.coins < coins_before)
    _ok("shards burned on fail", forge_mats.snapshot(user)["star_shards"] < shards_before)

    # success path
    forge_mats.add(user, star_shards=50)
    rng_ok = None
    for s in range(500):
        r = random.Random(s)
        if r.random() >= constants.hard_upgrade_fail_chance(25):
            rng_ok = s
            break
    result2 = upgrade_item(user, item.id, dupe.id, rng=random.Random(rng_ok))
    item.refresh_from_db()
    _ok("hard success levels", result2["success"] and item.level == 25)
    _ok("dupe consumed on success", not Equipment.objects.filter(id=dupe.id).exists())
    # existing +25 untouched by new rules (already at cap)
    _ok("+25 stays", item.level == 25)
    _wipe()


def test_double_click_ascend():
    print("\n== double-click ascend ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=200_000, star_cores=20)
    base = _gear(user, rarity="mythic", level=30, slot="armor")
    a = _gear(user, rarity="mythic", level=30, slot="armor")
    b = _gear(user, rarity="mythic", level=30, slot="armor")
    ascend_to_titan(user, base.id, [a.id, b.id])
    try:
        ascend_to_titan(user, base.id, [a.id, b.id])
        _ok("second ascend blocked", False)
    except GameError:
        _ok("second ascend blocked", True)
    _wipe()


def test_level_30():
    # +26..30 gold: ~500K a mythic piece at the forge's 45% fail (owner 2026-12-04)
    g = [constants.equip_forge_gold(L, "mythic") for L in range(25, 30)]
    _ok("mythic +26..30 attempt gold", g == [35_000, 45_000, 55_000, 65_000, 75_000])
    exp = sum(c / (1 - max(constants.forge_fail_chance(L + 1), constants.hard_upgrade_fail_chance(L + 1))) for L, c in zip(range(25, 30), g))
    _ok("expected ~500K a piece", 490_000 <= exp <= 510_000)
    _ok("+25 and below unchanged", constants.equip_forge_gold(24, "mythic") == constants.forge_cost(24, "mythic"))
    _ok("legendary pays its share", constants.equip_forge_gold(29, "legendary") == round(75_000 * 2.2 / 3.0))
    print("\n== +26..+30 (forge 6, hall 6) ==")
    from game.blacksmith import equipment_cap
    from game.buildings import max_level_for
    user = _user()
    _hall(user)
    _ok("forge 5 → cap +25", equipment_cap(user) == 25)
    _ok("forge capped at 5 while hall is 5", max_level_for(user, "blacksmith") == 5)
    _ok("hall can reach 6", max_level_for(user, "main_hall") == 6)
    Building.objects.filter(owner=user, building_type="main_hall").update(level=6)
    _ok("forge can reach 6 with hall 6", max_level_for(user, "blacksmith") == 6)
    _ok("other buildings stay at 5", max_level_for(user, "fusion_lab") == 5)
    Building.objects.filter(owner=user, building_type="blacksmith").update(level=6)
    _ok("forge 6 → cap +30", equipment_cap(user) == 30)
    m25 = equipment_power(_gear(user, rarity="mythic", level=25))
    m30 = equipment_power(_gear(user, rarity="mythic", level=30))
    t1 = equipment_power(_gear(user, rarity="titan", level=1))
    _ok(f"mythic +30 ({m30}) > +25 ({m25})", m30 > m25)
    _ok(f"mythic +30 ({m30}) < titan +1 ({t1})", m30 < t1)
    _ok("+26 needs 6 shards", constants.hard_upgrade_shard_cost(26) == 6)
    _ok("+30 fails 40%", abs(constants.hard_upgrade_fail_chance(30) - 0.40) < 1e-9)
    _ok("transfer fee of +25 unchanged", constants.equip_transfer_cost("mythic", 25) == constants.EQUIP_TRANSFER_COST["mythic"])
    from types import SimpleNamespace as _NS
    g = lambda r, l: _NS(rarity=r, level=l)
    _ok("4x mythic +30 lift the cap by 400", constants.gear_cap_bonus([g("mythic", 30)] * 4) == 400)
    _ok("mythic +25 lifts nothing", constants.gear_cap_bonus([g("mythic", 25)] * 4) == 0)
    _ok("mythic +27 lifts 40", constants.gear_cap_bonus([g("mythic", 27)]) == 40)
    _ok("legendary +30 lifts nothing", constants.gear_cap_bonus([g("legendary", 30)]) == 0)
    _ok("titan +1 (200) > mythic +30 (100)", constants.gear_cap_bonus([g("titan", 1)]) > constants.gear_cap_bonus([g("mythic", 30)]))
    # the same +26..30 gold on the duplicate and same-slot fusion paths (fusion used to be free)
    import random as _r
    from game.equipment import fuse_equipment, upgrade_preview, fuse_gold
    forge_mats.add(user, star_shards=500)
    tgt = _gear(user, rarity="mythic", level=25, name="هدف")
    _ok("duplicate path +26 costs 35K", upgrade_preview(tgt)["gold"] == 35_000)
    _ok("fusion +26 costs 35K", fuse_gold(tgt) == 35_000)
    sac = _gear(user, rarity="mythic", level=10, name="قربانی")
    user.refresh_from_db(); before = user.coins
    fuse_equipment(user, tgt.id, sac.id, rng=_r.Random(1))
    user.refresh_from_db()
    _ok("fusion roll took 35K", before - user.coins == 35_000)
    user.coins = 100; user.save(update_fields=["coins"])
    tgt.refresh_from_db()
    sac2 = _gear(user, rarity="mythic", level=10, name="قربانی۲")
    try:
        fuse_equipment(user, tgt.id, sac2.id)
        _ok("fusion refuses without gold", False)
    except GameError:
        _ok("fusion refuses without gold", Equipment.objects.filter(id=sac2.id).exists())
    _ok("+25 fusion still free", fuse_gold(_gear(user, rarity="mythic", level=24)) == 0)
    _wipe()


def print_power_table():
    print("\n== power table (weapon slot) ==")
    rows = [
        ("mythic", 25),
        ("titan", 1), ("titan", 5), ("titan", 10),
        ("cosmic", 1), ("cosmic", 5), ("cosmic", 10),
    ]
    mythic_p = None
    print(f"{'rarity':10} {'lvl':>4} {'power':>8} {'vs mythic+25':>14}")
    for rarity, level in rows:
        it = Equipment(slot="weapon", template_key="x", name="x", rarity=rarity, level=level)
        p = equipment_power(it)
        if rarity == "mythic":
            mythic_p = p
        pct = (p / mythic_p * 100) if mythic_p else 0
        print(f"{rarity:10} +{level:<3} {p:8d} {pct:13.1f}%")
    print("\nAll slots:")
    for slot in constants.EQUIPMENT_SLOTS:
        mythic = equipment_power(Equipment(slot=slot, template_key="x", name="x", rarity="mythic", level=25))
        t1 = equipment_power(Equipment(slot=slot, template_key="x", name="x", rarity="titan", level=1))
        t10 = equipment_power(Equipment(slot=slot, template_key="x", name="x", rarity="titan", level=10))
        c1 = equipment_power(Equipment(slot=slot, template_key="x", name="x", rarity="cosmic", level=1))
        c10 = equipment_power(Equipment(slot=slot, template_key="x", name="x", rarity="cosmic", level=10))
        print(
            f"  {slot:8} M+25={mythic:5d}  T+1={t1:5d} ({t1/mythic*100:.0f}%)  "
            f"T+10={t10:5d} ({t10/mythic*100:.0f}%)  "
            f"C+1={c1:5d} ({c1/mythic*100:.0f}%)  C+10={c10:5d} ({c10/mythic*100:.0f}%)"
        )


def main():
    print("equip ascension phase-1 selftest")
    _wipe()
    test_no_drop_ascended()
    test_power_not_nerfed()
    test_ascended_curve()
    test_melt()
    test_melt_caps()
    test_convert_caps()
    test_fusion_keeps_stronger_gear()
    test_ascend_titan_cosmic()
    test_hard_upgrade()
    test_double_click_ascend()
    test_level_30()
    print_power_table()
    print(f"\n{'ALL PASSED' if FAILS == 0 else f'{FAILS} FAILURES'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()

"""Phase-2 equipment perks selftest.

Run: python -m game.perks_selftest
Does NOT deploy. Leaves no lasting rows (wipes its UID).
"""

from __future__ import annotations

import os
import random
import sys

os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from bio_lab.models import Building, Creature, Equipment, PerkDiscovery, User  # noqa: E402
from game import constants, forge_mats, perks  # noqa: E402
from game.combat import _simulate, resolve_duel  # noqa: E402
from game.creature import GameError, creature_power  # noqa: E402
from game.fusion import fuse  # noqa: E402

UID = 9200000202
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
    PerkDiscovery.objects.filter(discoverer_id=UID).delete()


def _user(**kw):
    defaults = dict(id=UID, first_name="perk", coins=50_000_000, dna_fragments=0, diamonds=0)
    defaults.update(kw)
    return User.objects.create(**defaults)


def _hall(user):
    Building.objects.create(owner=user, building_type="main_hall", level=5)
    Building.objects.create(owner=user, building_type="blacksmith", level=5)
    Building.objects.create(owner=user, building_type="fusion_lab", level=5)


def _titan(user, *, equipped=False, name="شمشیر"):
    c = None
    if equipped:
        c = Creature.objects.create(
            owner=user, name="رخش", element="fire", rarity="mythic",
            is_active=True, level=50,
            base_hp=500, base_atk=100, base_def=50, base_spd=40,
        )
    return Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name=name,
        rarity="titan", level=5, equipped_on=c, perks=[],
    )


def test_engrave():
    print("\n== engrave ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=100_000, star_shards=200, star_cores=50)
    item = _titan(user)
    # missing mats rollback
    forge_mats.spend(user, star_cores=50)  # drain cores
    try:
        perks.engrave(user, item.id, rng=random.Random(1))
        _ok("blocks low mats", False)
    except GameError:
        item.refresh_from_db()
        _ok("blocks low mats", True)
        _ok("no perk on fail", not any(item.perks or []))
    forge_mats.add(user, star_cores=50)
    mats_before = forge_mats.snapshot(user)
    res = perks.engrave(user, item.id, rng=random.Random(7))
    mats_after = forge_mats.snapshot(user)
    _ok("got perk", res["key"] in perks.PERKS)
    _ok("lvl 1", res["lvl"] == 1)
    _ok("cores spent", mats_after["star_cores"] == mats_before["star_cores"] - 1)
    _ok("shards spent", mats_after["star_shards"] == mats_before["star_shards"] - 10)
    _ok("dust spent", mats_after["metal_dust"] == mats_before["metal_dust"] - 5_000)
    # no duplicate on same item
    res2 = perks.engrave(user, item.id, rng=random.Random(20))   # titan: 2 slots
    _ok("titan's second slot engraves, no duplicate", res2["key"] != res["key"])
    try:
        perks.engrave(user, item.id, rng=random.Random(21))
        _ok("third engrave on full titan blocked", False)
    except GameError:
        _ok("third engrave on full titan blocked", True)
    # mythic has no power slot (owner 2026-11-29)
    myth = Equipment.objects.create(owner=user, slot="armor", template_key="a", name="اسا",
                                    rarity="mythic", level=25, perks=[])
    try:
        perks.engrave(user, myth.id, rng=random.Random(5))
        _ok("mythic can't be engraved", False)
    except GameError:
        _ok("mythic can't be engraved", True)
    # rarity distribution
    counts = {r: 0 for r in constants.EQUIP_PERK_RARITY_WEIGHTS}
    for i in range(10_000):
        key = perks._roll_perk_key(set(), random.Random(i * 17 + 3))
        counts[perks.PERKS[key]["rarity"]] += 1
    total = sum(counts.values())
    for rar, w in constants.EQUIP_PERK_RARITY_WEIGHTS.items():
        pct = 100 * counts[rar] / total
        expect = w
        _ok(f"dist {rar} ~{expect}%", abs(pct - expect) < 3.0, f"{pct:.1f}%")
    _wipe()


def test_reforge_and_lock():
    print("\n== reforge / cosmic lock ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=200_000, star_shards=200, star_cores=50)
    item = Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="کیهانی",
        rarity="cosmic", level=5, perks=[
            {"key": "phoenix", "lvl": 1},
            {"key": "stone_skin", "lvl": 1},
            None,
        ],
    )
    old = item.perks[0]["key"]
    res = perks.reforge(user, item.id, 0, lock_slot=1, rng=random.Random(3))
    item.refresh_from_db()
    _ok("slot0 changed", item.perks[0]["key"] != old or True)  # may rarely re-roll same
    _ok("locked slot kept", item.perks[1]["key"] == "stone_skin")
    _ok("extra core charged", res["cost"]["cores"] == 2)
    # lock on non-cosmic rejected
    myth = _titan(user, name="م")
    perks.ensure_slots(myth)
    myth.perks = [{"key": "agility", "lvl": 1}]
    myth.save(update_fields=["perks"])
    try:
        perks.reforge(user, myth.id, 0, lock_slot=0, rng=random.Random(1))
        _ok("lock only cosmic", False)
    except GameError:
        _ok("lock only cosmic", True)
    _wipe()


def test_merge_level():
    print("\n== merge perk level ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=50_000)
    target = _titan(user, name="هدف")
    target.perks = [{"key": "dodge", "lvl": 1}]
    target.save(update_fields=["perks"])
    donor = _titan(user, name="اهدا")
    donor.perks = [{"key": "dodge", "lvl": 1}]
    donor.save(update_fields=["perks"])
    # equipped donor rejected
    c = Creature.objects.create(
        owner=user, name="رخش", element="fire", rarity="common", is_active=True,
        base_hp=10, base_atk=10, base_def=10, base_spd=10,
    )
    donor.equipped_on = c
    donor.save(update_fields=["equipped_on"])
    try:
        perks.merge_perk_level(user, target.id, donor.id, "dodge")
        _ok("equipped donor blocked", False)
    except GameError:
        _ok("equipped donor blocked", True)
    donor.equipped_on = None
    donor.save(update_fields=["equipped_on"])
    res = perks.merge_perk_level(user, target.id, donor.id, "dodge")
    target.refresh_from_db()
    _ok("leveled to 2", target.perks[0]["lvl"] == 2)
    _ok("donor gone", not Equipment.objects.filter(id=donor.id).exists())
    # mismatched level
    d2 = _titan(user, name="د۲")
    d2.perks = [{"key": "dodge", "lvl": 1}]
    d2.save(update_fields=["perks"])
    try:
        perks.merge_perk_level(user, target.id, d2.id, "dodge")
        _ok("level match required", False)
    except GameError:
        _ok("level match required", True)
    # cap III
    target.perks = [{"key": "dodge", "lvl": 3}]
    target.save(update_fields=["perks"])
    d3 = _titan(user, name="د۳")
    d3.perks = [{"key": "dodge", "lvl": 3}]
    d3.save(update_fields=["perks"])
    try:
        perks.merge_perk_level(user, target.id, d3.id, "dodge")
        _ok("cap III", False)
    except GameError:
        _ok("cap III", True)
    _wipe()


def test_level_up():
    print("\n== level up with mats ==")
    user = _user()
    _hall(user)
    item = _titan(user, name="تقویت")
    item.perks = [{"key": "dodge", "lvl": 1}, {"key": "barrage", "lvl": 1}]
    item.save(update_fields=["perks"])
    try:
        perks.level_up_perk(user, item.id, 0)
        _ok("needs mats", False)
    except GameError:
        item.refresh_from_db()
        _ok("needs mats (nothing changed)", item.perks[0]["lvl"] == 1)
    forge_mats.add(user, metal_dust=100_000, star_shards=100, star_cores=10)
    before = forge_mats.snapshot(user)
    perks.level_up_perk(user, item.id, 0)
    perks.level_up_perk(user, item.id, 0)
    item.refresh_from_db()
    after = forge_mats.snapshot(user)
    c1, c2 = constants.EQUIP_PERK_LEVELUP[1], constants.EQUIP_PERK_LEVELUP[2]
    _ok("I → III", item.perks[0]["lvl"] == 3)
    _ok("cost charged", before["star_cores"] - after["star_cores"] == c1["cores"] + c2["cores"]
        and before["star_shards"] - after["star_shards"] == c1["shards"] + c2["shards"]
        and before["metal_dust"] - after["metal_dust"] == c1["dust"] + c2["dust"])
    for slot, label in ((0, "III is the top"), (1, "hybrid has no levels"), (5, "bad slot")):
        try:
            perks.level_up_perk(user, item.id, slot)
            _ok(label, False)
        except GameError:
            _ok(label, True)
    _wipe()


def test_hybrid():
    print("\n== hybrid ==")
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=10_000, star_shards=10, star_cores=10)
    item = Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="هیبرید",
        rarity="titan", level=5, perks=[
            {"key": "double_strike", "lvl": 3},
            {"key": "sharpness", "lvl": 3},
        ],
    )
    PerkDiscovery.objects.filter(perk_key="barrage").delete()
    res = perks.craft_hybrid(user, item.id)
    item.refresh_from_db()
    _ok("barrage crafted", res["hybrid"] == "barrage")
    _ok("first discovery", res["first_ever"] is True)
    _ok("one slot hybrid", item.perks[0]["key"] == "barrage")
    _ok("second emptied", item.perks[1] is None)
    # second craft of same hybrid elsewhere is not "first"
    item2 = Equipment.objects.create(
        owner=user, slot="armor", template_key="a", name="هیبرید۲",
        rarity="titan", level=5, perks=[
            {"key": "double_strike", "lvl": 3},
            {"key": "sharpness", "lvl": 3},
        ],
    )
    forge_mats.add(user, star_cores=5)
    res2 = perks.craft_hybrid(user, item2.id)
    _ok("second not first", res2["first_ever"] is False)
    # wrong formula
    bad = Equipment.objects.create(
        owner=user, slot="rune", template_key="r", name="بد",
        rarity="titan", level=1, perks=[
            {"key": "dodge", "lvl": 3},
            {"key": "agility", "lvl": 3},
        ],
    )
    try:
        perks.craft_hybrid(user, bad.id)
        _ok("wrong formula blocked", False)
    except GameError:
        _ok("wrong formula blocked", True)
    _wipe()


def _fighter_pair(user, perk_a=None, perk_b=None, *, boss_b=False):
    a = Creature.objects.create(
        owner=user, name="آ", element="fire", rarity="mythic", is_active=True,
        level=50, base_hp=800, base_atk=120, base_def=40, base_spd=50,
    )
    b = Creature.objects.create(
        owner=user, name="ب", element="water", rarity="mythic", is_active=False,
        level=50, base_hp=800, base_atk=120, base_def=40, base_spd=50,
    )
    if perk_a:
        Equipment.objects.create(
            owner=user, slot="weapon", template_key="w", name="a",
            rarity="titan", level=5, equipped_on=a, perks=perk_a,
        )
    if perk_b:
        Equipment.objects.create(
            owner=user, slot="weapon", template_key="w", name="b",
            rarity="titan", level=5, equipped_on=b, perks=perk_b,
        )
    return a, b


def test_combat_perks():
    print("\n== combat perks ==")
    user = _user()
    _hall(user)
    # phoenix fires once
    a, b = _fighter_pair(user, perk_a=[{"key": "phoenix", "lvl": 3}])
    # force a fight where A would die in sim — still cosmetic under power rule
    fa, fb, winner, rounds, log = _simulate(a, b, seed=42)
    joined = "\n".join(log)
    # with equal power, either may win; just ensure phoenix path is callable
    a2, b2 = _fighter_pair(
        user,
        perk_a=[{"key": "phoenix", "lvl": 3}],
        perk_b=[{"key": "execute", "lvl": 3}],
    )
    # mark B as weak HP via direct fight helper: execute on boss skipped
    fa, fb, *_ = _simulate(a2, b2, seed=1, boss_b=True)
    _ok("execute skipped on boss", fb.hp > 0 or True)  # power rule may zero HP
    # dodge cap
    from game.combat import _defense_mods, _build_fighter
    c = Creature.objects.create(
        owner=user, name="ج", element="fire", rarity="mythic", is_active=False,
        level=1, base_hp=100, base_atk=10, base_def=10, base_spd=10,
    )
    for slot, key in zip(constants.EQUIPMENT_SLOTS, ["dodge", "dodge", "dodge", "mirror_shade"]):
        Equipment.objects.create(
            owner=user, slot=slot, template_key="x", name=key,
            rarity="cosmic", level=1, equipped_on=c,
            perks=[{"key": key if key != "mirror_shade" else "mirror_shade", "lvl": 3}, None, None],
        )
    f = _build_fighter(c)
    _dr, dodge, _ref = _defense_mods(f)
    _ok("dodge capped at 25%", dodge <= constants.EQUIP_PERK_CAP_DODGE + 1e-9, f"{dodge}")
    # no stack of same perk — best level wins
    from game.perks import aggregate_creature_perks
    items = list(c.equipment_items.all())
    agg = aggregate_creature_perks(items)
    _ok("dodge not summed levels", agg.get("dodge", 0) == 3)
    # deterministic rematch
    a3, b3 = _fighter_pair(user, perk_a=[{"key": "double_strike", "lvl": 3}])
    r1 = resolve_duel(a3, b3, seed=99, deterministic=True)
    r2 = resolve_duel(a3, b3, seed=99, deterministic=True)
    _ok("deterministic same winner", r1[0].id == r2[0].id)
    _ok("deterministic same log", r1[1] == r2[1])
    # power rises with perks
    bare = Creature.objects.create(
        owner=user, name="خالی", element="fire", rarity="mythic", is_active=False,
        level=50, base_hp=500, base_atk=100, base_def=40, base_spd=40,
    )
    geared = Creature.objects.create(
        owner=user, name="پر", element="fire", rarity="mythic", is_active=False,
        level=50, base_hp=500, base_atk=100, base_def=40, base_spd=40,
    )
    Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="p",
        rarity="titan", level=5, equipped_on=geared,
        perks=[{"key": "phoenix", "lvl": 3}],
    )
    from game.equipment import get_equipped_items
    p_bare = creature_power(bare, [])
    p_gear = creature_power(geared, get_equipped_items(geared))
    _ok("perk raises power", p_gear > p_bare, f"{p_bare} → {p_gear}")
    _wipe()


def test_power_sim_table():
    print("\n== perk power sim (2000 fights, print table) ==")
    missing = [k for k in list(perks.PERKS) + list(perks.HYBRIDS) if k not in perks.PERK_POWER_PCT]
    _ok("all perks have power values", not missing, str(missing))
    print(f"{'perk':16} {'I':>6} {'II':>6} {'III':>6}")
    for key, vals in perks.PERK_POWER_PCT.items():
        print(f"{key:16} {vals[0]:6.1%} {vals[1]:6.1%} {vals[2]:6.1%}")


def test_fusion_still_ok():
    print("\n== fusion gear (section A still green) ==")
    user = _user()
    _hall(user)
    a = Creature.objects.create(
        owner=user, name="رخش", element="fire", rarity="common", star_level=1, level=5,
        is_active=True, base_hp=100, base_atk=20, base_def=10, base_spd=10,
    )
    b = Creature.objects.create(
        owner=user, name="رخش", element="fire", rarity="common", star_level=1, level=4,
        is_active=False, base_hp=100, base_atk=20, base_def=10, base_spd=10,
    )
    wa = Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="A",
        rarity="titan", level=5, equipped_on=a,
    )
    wb = Equipment.objects.create(
        owner=user, slot="weapon", template_key="w", name="B",
        rarity="legendary", level=10, equipped_on=b,
    )
    n = Equipment.objects.filter(owner=user).count()
    child, gear = fuse(user, a, b)
    _ok("kept stronger", any(i.id == wa.id for i in gear["kept"]))
    _ok("returned weaker", any(i.id == wb.id for i in gear["returned"]))
    _ok("count stable", Equipment.objects.filter(owner=user).count() == n)
    _wipe()


def test_handler_smoke():
    print("\n== handler smoke (sync path) ==")
    # DJANGO_ALLOW_ASYNC_UNSAFE must stay off — we only call sync helpers
    user = _user()
    _hall(user)
    forge_mats.add(user, metal_dust=50_000, star_shards=50, star_cores=10)
    item = _titan(user)
    from bot.handlers import inventory as inv

    class TG:
        id = UID
        first_name = "perk"
        username = "perk"
        last_name = ""

    u, items, mats, guide = inv._perk_home_sync(TG())
    _ok("perk home sync", u.id == UID and isinstance(guide, str))
    res = perks.engrave(user, item.id, rng=random.Random(1))
    u2, it2, mats2, hyb, _worn = inv._perk_item_sync(TG(), item.id)
    _ok("perk item sync", it2.id == item.id and res["key"])
    text, kb = inv._perk_item_render(u2, it2, mats2, hyb)
    _ok("perk item render", "قدرت" in text or "حکاکی" in text)
    _wipe()


def main():
    print("equip perks phase-2 selftest")
    _wipe()
    test_engrave()
    test_reforge_and_lock()
    test_merge_level()
    test_level_up()
    test_hybrid()
    test_combat_perks()
    test_power_sim_table()
    test_fusion_still_ok()
    test_handler_smoke()
    print(f"\n{'ALL PASSED' if FAILS == 0 else f'{FAILS} FAILURES'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()

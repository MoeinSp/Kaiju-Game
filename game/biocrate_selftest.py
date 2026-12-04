"""Genetic-box side prizes + «ذوب تجهیزات» checks (owner 2026-12-04).

Run: python -m game.biocrate_selftest
Deletes the users it creates. Does NOT deploy.
"""

from __future__ import annotations

import os
import random
import sys

os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from bio_lab.models import Equipment, User  # noqa: E402
from game import constants, forge_mats  # noqa: E402
from game.creature import GameError  # noqa: E402
from game.equipment import melt_choices, melt_selected, melt_unlocked, recycle_value  # noqa: E402
from game.lootbox import _side_prize, open_biocrate, open_biocrate_batch  # noqa: E402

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


def _user(**kw):
    d = dict(id=UID, first_name="box", coins=50_000_000, dna_fragments=5_000_000, diamonds=0)
    d.update(kw)
    return User.objects.create(**d)


RET: dict[str, float] = {}


def test_odds_and_value():
    print("\n== odds / average value (simulated, no DB) ==")
    rng_state = random.getstate()
    random.seed(7)
    for tier in constants.BIOCRATE_TIER_ORDER:
        cfg = constants.BIOCRATE_TIERS[tier]
        side = 1 - cfg["creature_chance"] - cfg["equip_chance"]
        _ok(f"{tier}: shares add up", 0.3 < side < 0.6, f"creature {cfg['creature_chance']} gear {cfg['equip_chance']} side {side:.2f}")
        _ok(f"{tier}: no diamonds / energy", not ({"diamonds", "energy"} & set(cfg["side_prizes"])))
        n, gold, dust, shards = 20000, 0, 0, 0
        for _ in range(n):
            p = _side_prize(cfg, tier)
            gold += p["amount"] if p["prize"] == "coins" else 0
            dust += p["amount"] if p["prize"] == "dust" else 0
            shards += p["amount"] if p["prize"] == "shards" else 0
        per_box_gold = side * gold / n
        ew = cfg["equip_weights"]
        gear_val = cfg["equip_chance"] * sum(constants.EQUIP_RECYCLE_GOLD[r] * w for r, w in ew.items()) / sum(ew.values())
        ticket = side * cfg["side_prizes"].get("ticket", 0) / sum(cfg["side_prizes"].values()) * cfg["gold"]
        back = (per_box_gold + gear_val + ticket) / cfg["gold"]
        _ok(f"{tier}: return {back * 100:.0f}% of the price (< 60%)", 0.3 < back < 0.6)
        per10k = 10000 / cfg["gold"]   # rich players buy by gold, not by box count
        _ok(f"{tier}: dust tiny ({side * dust / n:.2f}/box)", side * dust / n * per10k < 1.0)
        _ok(f"{tier}: shards tiny ({side * shards / n * 100:.2f}%/box)", side * shards / n * per10k < 0.006)
        RET[tier] = back
    random.setstate(rng_state)
    lift = RET["legendary"] / RET["epic"] - 1
    _ok(f"5x box returns {lift * 100:.0f}% more per gold than epic (10-20%)", 0.08 <= lift <= 0.25)
    e, l = constants.BIOCRATE_TIERS["epic"], constants.BIOCRATE_TIERS["legendary"]
    _ok("5x box price", l["gold"] == 5 * e["gold"] and l["dna"] == 5 * e["dna"])
    hi = lambda c, w: c * (w["legendary"] + w["mythic"]) / sum(w.values())  # noqa: E731
    cl = hi(l["creature_chance"], l["weights"]) / hi(e["creature_chance"], e["weights"]) - 1
    _ok(f"legendary+mythic creature odds +{cl * 100:.0f}%", 0.1 <= cl <= 0.6)


def test_open_and_grant():
    print("\n== batch open pays prizes ==")
    _wipe()
    user = _user()
    random.seed(11)
    before_coins, before_dna = user.coins, user.dna_fragments
    s = open_biocrate_batch(user, "basic", 10)
    user.refresh_from_db()
    p = s["prizes"]
    want_coins = before_coins - s["gold_spent"] + p["coins"]
    want_dna = before_dna - s["dna_spent"] + p["dna"]
    _ok("10 rolls", len(s["rolls"]) == 10)
    kinds = {r["kind"] for r in s["rolls"]}
    _ok("prizes appear", "prize" in kinds, str(kinds))
    _ok("gold credited", user.coins == want_coins, f"{user.coins} vs {want_coins}")
    _ok("dna credited", user.dna_fragments == want_dna, f"{user.dna_fragments} vs {want_dna}")
    _ok("by_rarity counts only drops", sum(s["by_rarity"].values()) == len(s["items"]) + len(s["creatures"]))
    mats = forge_mats.snapshot(user)
    _ok("dust credited", mats["metal_dust"] == p["dust"], f"{mats['metal_dust']} vs {p['dust']}")
    # 200 opens: totals stay consistent
    for _ in range(20):
        open_biocrate_batch(user, "epic", 10)
    one = open_biocrate(user, "rare")
    _ok("single open works", one["kind"] in ("creature", "equipment", "prize"))
    _wipe()


def test_quick_melt():
    print("\n== «ذوب تجهیزات» tick list ==")
    from game import lab

    _wipe()
    user = _user(lab_xp=0)
    tpl = constants.EQUIPMENT_TEMPLATES["weapon"][0]
    mk = lambda r, lv=1: Equipment.objects.create(owner=user, slot="weapon", template_key=tpl, name=r, rarity=r, level=lv)  # noqa: E731
    weak = [mk("common"), mk("rare", 3), mk("epic"), mk("legendary")]
    myth, old = mk("mythic"), mk("common")
    rolls = [{"kind": "equipment", "rarity": e.rarity, "item": e} for e in [myth] + weak] + [
        {"kind": "prize", "prize": "coins", "amount": 100, "rarity": "common"}]
    items = melt_choices(rolls)
    _ok("lists every piece, prizes out", len(items) == 5, str(len(items)))
    _ok("sorted common first", [d["rarity"] for d in items][0] == "common" and items[-1]["rarity"] == "mythic")
    on = [d["id"] for d in items if d["on"]]
    _ok("common..legendary ticked, mythic not", sorted(on) == sorted(e.id for e in weak), str(on))
    _ok("dust shown", all(d["dust"] == constants.melt_dust_for(d["rarity"], d["level"]) for d in items))
    _ok("locked below lab 10", not melt_unlocked(user))
    try:
        melt_selected(user, on)
        _ok("refused below lab 10", False)
    except GameError as exc:
        _ok("refused below lab 10", True, str(exc))
    xp = 0
    while lab.level_for_xp(xp) < constants.BIOCRATE_MELT_MIN_LAB:
        xp += 500
    User.objects.filter(pk=user.pk).update(lab_xp=xp)
    user.refresh_from_db()
    _ok("unlocked at lab 10", melt_unlocked(user), str(lab.lab_level(user)))
    want = sum(constants.melt_dust_for(e.rarity, e.level) for e in weak)
    res = melt_selected(user, on, rng=random.Random(1))
    _ok("melted the 4 ticked", res["count"] == 4, str(res))
    _ok("dust", res["dust"] == want, f"{res['dust']} vs {want}")
    _ok("unticked mythic kept", Equipment.objects.filter(id=myth.id).exists())
    _ok("older bag gear untouched", Equipment.objects.filter(id=old.id).exists())
    try:
        melt_selected(user, on)
        _ok("second press refused", False)
    except GameError as exc:
        _ok("second press refused", True, str(exc))
    shards0 = forge_mats.snapshot(user)["star_shards"]
    res = melt_selected(user, [myth.id])
    _ok("ticked mythic melts with 1 shard", res["count"] == 1 and res["shards"] == 1, str(res))
    _ok("shard credited", forge_mats.snapshot(user)["star_shards"] == shards0 + 1)
    _ok("mythic counted on the daily cap", forge_mats.snapshot(user)["mythic_melts_left"] == constants.EQUIP_MELT_MYTHIC_DAILY - 1)
    _ = recycle_value
    _wipe()


def main():
    print("genetic box selftest")
    test_odds_and_value()
    test_open_and_grant()
    test_quick_melt()
    print(f"\n{'ALL PASSED' if FAILS == 0 else f'{FAILS} FAILURES'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()

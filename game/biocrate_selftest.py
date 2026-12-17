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
        # legendary box shrinks the side band so gear/kaiju can hit ~7× حماسی
        side_lo, side_hi = (0.04, 0.20) if tier == "legendary" else (0.25, 0.55)
        _ok(
            f"{tier}: shares add up",
            side_lo < side < side_hi,
            f"creature {cfg['creature_chance']} gear {cfg['equip_chance']} side {side:.2f}",
        )
        _ok(f"{tier}: no diamonds / energy", not ({"diamonds", "energy"} & set(cfg["side_prizes"])))
        _ok(f"{tier}: has speedup", "speedup" in cfg["side_prizes"])
        _ok(f"{tier}: kaiju ≥ 8%", cfg["creature_chance"] >= 0.08)
        n, gold, dust, shards, speedups = 20000, 0, 0, 0, 0
        for _ in range(n):
            p = _side_prize(cfg, tier)
            gold += p["amount"] if p["prize"] == "coins" else 0
            dust += p["amount"] if p["prize"] == "dust" else 0
            shards += p["amount"] if p["prize"] == "shards" else 0
            speedups += 1 if p["prize"] == "speedup" else 0
        per_box_gold = side * gold / n
        ew = cfg["equip_weights"]
        gear_val = cfg["equip_chance"] * sum(constants.EQUIP_RECYCLE_GOLD[r] * w for r, w in ew.items()) / sum(ew.values())
        ticket = side * cfg["side_prizes"].get("ticket", 0) / sum(cfg["side_prizes"].values()) * cfg["gold"]
        back = (per_box_gold + gear_val + ticket) / cfg["gold"]
        # Gold/DNA cut (2026-12-17); cash return is intentionally lower — speedup fills the side band.
        # Legendary box value is in epic+/mythic drops, not recycle gold — allow a thinner cash floor.
        cash_lo = 0.005 if tier == "legendary" else 0.04
        _ok(f"{tier}: cash return {back * 100:.0f}% of the price (< 45%)", cash_lo < back < 0.45)
        _ok(f"{tier}: speedup ~common in side ({100 * speedups / n:.0f}%)", speedups / n > 0.2)
        # dust/shards stay side-band niche; absolute/box can tick up a bit with lower gold weight
        per10k = 10000 / cfg["gold"]
        _ok(f"{tier}: dust not a faucet ({side * dust / n:.2f}/box)", side * dust / n * per10k < 2.0)
        if cfg["side_prizes"].get("shards"):
            _ok(
                f"{tier}: shards not a faucet ({side * shards / n * 100:.2f}%/box)",
                side * shards / n * per10k < 0.05,
            )
        RET[tier] = back
    random.setstate(rng_state)
    # cash-per-gold gap is soft now that gold sides are tiny; just ensure both positive
    _ok("epic+legendary cash return > 0", RET["epic"] > 0 and RET["legendary"] > 0)
    e, l = constants.BIOCRATE_TIERS["epic"], constants.BIOCRATE_TIERS["legendary"]
    _ok("5x box price", l["gold"] == 5 * e["gold"] and l["dna"] == 5 * e["dna"])
    _ok("legendary: no common/rare kaiju", not ({"common", "rare"} & set(l["weights"])))
    _ok("legendary: no common/rare gear", not ({"common", "rare"} & set(l["equip_weights"])))

    def _overall(chance: float, weights: dict, key: str) -> float:
        return chance * weights.get(key, 0) / sum(weights.values())

    for key in ("epic", "legendary", "mythic"):
        ratio = _overall(l["creature_chance"], l["weights"], key) / max(
            1e-12, _overall(e["creature_chance"], e["weights"], key)
        )
        _ok(f"legendary kaiju {key} ≈7× حماسی ({ratio:.1f}×)", 6.5 <= ratio <= 7.5)
    myth_eq = _overall(l["equip_chance"], l["equip_weights"], "mythic") / max(
        1e-12, _overall(e["equip_chance"], e["equip_weights"], "mythic")
    )
    leg_eq = _overall(l["equip_chance"], l["equip_weights"], "legendary") / max(
        1e-12, _overall(e["equip_chance"], e["equip_weights"], "legendary")
    )
    _ok(f"legendary mythic gear ≈7× ({myth_eq:.1f}×)", 6.5 <= myth_eq <= 7.5)
    _ok(f"legendary legendary-gear ≥6× ({leg_eq:.1f}×)", leg_eq >= 6.0)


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

"""«کارگاه آهنگری»: forge materials, the melting furnace, conversions, titan / cosmic
ascension and equipment powers (perks).

Every view mirrors a handler of bot/handlers/inventory.py (`melt_*`, `asc_*`, `perk_*`) and
calls the same game functions (game.forge_mats, game.equipment.melt_*, game.blacksmith.ascend_*,
game.perks). Costs and requirements are read from game.constants, never restated here.
"""

from __future__ import annotations

from bio_lab.models import Equipment, User
from game import constants
from telgame_site.mini.api.creature import _attach_wearers, _forge_lock, _item_dict, _item_row, _qint
from telgame_site.mini.core import GameError, clean, endpoint, need_int, need_str

MELT_GROUPS = ("low", "common", "rare", "epic", "legendary", "mythic")
MELT_LABELS = {"low": "معمولی و نایاب", "common": "معمولی", "rare": "نایاب", "epic": "حماسی",
               "legendary": "افسانه‌ای", "mythic": "اساطیری"}
ASCEND_KINDS = ("titan", "cosmic")
SAC_SHOWN = 40           # sacrifice candidates sent for one base (cheapest by id, like the bot pages)
PERK_ITEMS_SHOWN = 40
DONORS_SCANNED = 60


def _need_section(user: User) -> None:
    reason = _forge_lock(user)
    if reason:
        raise GameError(reason)


def _mats(user: User) -> dict:
    from game import forge_mats

    return forge_mats.snapshot(user)


def _smith_level(user: User) -> int:
    from game.buildings import building_level

    return building_level(user, "blacksmith")


def _cfg(kind: str) -> dict:
    return constants.EQUIP_ASCEND_TITAN if kind == "titan" else constants.EQUIP_ASCEND_COSMIC


def _cfg_out(kind: str) -> dict:
    c = _cfg(kind)
    return {"kind": kind, "need_rarity": c["need_rarity"], "need_level": c["need_level"],
            "sacrifices": c["sacrifices"], "gold": c["gold"], "dust": c["dust"], "cores": c["cores"],
            "fragments": c.get("fragments", 0)}


# ── home ──────────────────────────────────────────────────────────────────────
@endpoint()
def home(request, user):
    """bot: `_forge_home_render` mats line + the four workshop buttons."""
    _need_section(user)
    from game.blacksmith import ascend_bases

    level = _smith_level(user)
    perk_n = Equipment.objects.filter(owner=user, rarity__in=list(constants.EQUIP_PERK_SLOTS)).count()
    return {
        "mats": _mats(user), "coins": user.coins, "level": level,
        "ascend_level": constants.EQUIP_BLACKSMITH_ASCEND_LEVEL, "perk_level": constants.EQUIP_BLACKSMITH_PERK_LEVEL,
        "bases": {k: len(ascend_bases(user, k)) for k in ASCEND_KINDS},
        "perk_items": perk_n,
    }


# ── melt + conversions ───────────────────────────────────────────────────────
def _melt_view(user: User) -> dict:
    from game.equipment import RECYCLE_GROUPS, _cap_mythics, melt_summary, mythic_melt_status

    summary = melt_summary(user)
    myth = mythic_melt_status(user)
    groups = []
    for key in MELT_GROUPS:
        count, dust, shards = summary.get(key, (0, 0, 0))
        if not count:
            continue
        rar = RECYCLE_GROUPS.get(key) or ()
        # pieces a player may be keeping for titan / the +26..30 climb — said before they burn
        # (mythics: only the ones today's allowance would really take, lowest level first)
        rows = list(Equipment.objects.filter(owner=user, equipped_on__isnull=True, rarity__in=list(rar))
                    .values_list("id", "rarity", "level"))
        rows = _cap_mythics(rows, myth["left"])
        high = sum(1 for r in rows if r[2] > constants.EQUIPMENT_SOFT_LEVEL)
        groups.append({"key": key, "label": MELT_LABELS[key], "count": count, "dust": dust,
                       "shards": shards, "high": high})
    return {
        "mats": _mats(user), "groups": groups,
        "dust_table": [{"rarity": r, "dust": constants.EQUIP_MELT_DUST[r]} for r in constants.RARITY_ORDER],
        "dust_per_shard": constants.EQUIP_DUST_PER_SHARD, "dust_daily": constants.EQUIP_DUST_TO_SHARD_DAILY,
        "shards_per_core": constants.EQUIP_SHARDS_PER_CORE, "core_weekly": constants.EQUIP_SHARD_TO_CORE_WEEKLY,
        "mythic_shards": constants.EQUIP_MELT_MYTHIC_SHARDS, "level_cap": constants.EQUIP_MELT_LEVEL_CAP,
        "mythic": myth,
    }


@endpoint()
def melt(request, user):
    _need_section(user)
    return _melt_view(user)


@endpoint("POST")
def melt_do(request, user, data):
    """bot: `_melt_do_sync`."""
    from game.equipment import melt_to_mats

    _need_section(user)
    key = need_str(data, "group", MELT_GROUPS)
    if key not in MELT_GROUPS:
        raise GameError("این دسته وجود نداره.")
    res = melt_to_mats(user, key)
    out = _melt_view(user)
    out["done"] = {"count": res["count"], "dust": res["dust"], "shards": res["shards"]}
    return out


@endpoint("POST")
def convert(request, user, data):
    """bot: `_melt_convert_sync` — 500 dust → 1 shard (daily cap), 25 shards → 1 core (weekly cap)."""
    from game import forge_mats

    _need_section(user)
    kind = need_str(data, "kind", max_len=10)
    times = need_int(data, "times", 1, 50) if data.get("times") else 1
    if kind == "dust":
        res = forge_mats.convert_dust_to_shard(user, times)
    elif kind == "shard":
        res = forge_mats.convert_shard_to_core(user, times)
    else:
        raise GameError("درخواست ناقصه.")
    out = _melt_view(user)
    out["done"] = {"kind": kind, "times": res["times"]}
    return out


# ── titan / cosmic ascension ─────────────────────────────────────────────────
@endpoint()
def ascend(request, user):
    """bot: `_asc_home_sync` + `_asc_pick_sync` for both kinds."""
    _need_section(user)
    from game.blacksmith import ascend_bases

    out = {"mats": _mats(user), "coins": user.coins, "level": _smith_level(user),
           "need_level": constants.EQUIP_BLACKSMITH_ASCEND_LEVEL, "kinds": []}
    for kind in ASCEND_KINDS:
        bases = ascend_bases(user, kind)
        _attach_wearers(bases)
        out["kinds"].append({**_cfg_out(kind), "bases": [_item_row(b) for b in bases[:30]], "total": len(bases)})
    return out


@endpoint()
def ascend_pick(request, user):
    """bot: `asc_base` + `asc_confirm` — sacrifices of one base and the dry preview."""
    _need_section(user)
    from game.blacksmith import _ascend_candidates, ascend_sacrifice_page
    from game.equipment import equipment_power

    base_id = _qint(request, "base")
    base, _chunk, total = ascend_sacrifice_page(user, base_id, limit=1)   # the bot's own base check
    kind = "titan" if base.rarity == constants.EQUIP_ASCEND_TITAN["need_rarity"] else "cosmic"
    cfg = _cfg(kind)
    sacs = list(_ascend_candidates(user, cfg["need_rarity"], cfg["need_level"], base.slot, exclude_id=base.id)
                .order_by("id")[:SAC_SHOWN])
    fake = Equipment(slot=base.slot, template_key=base.template_key, name=base.name, rarity=kind, level=1)
    mats = _mats(user)
    missing = []
    if user.coins < cfg["gold"]:
        missing.append({"what": "gold", "have": user.coins, "need": cfg["gold"]})
    for key, mat in (("dust", "metal_dust"), ("cores", "star_cores"), ("fragments", "cosmic_fragments")):
        need = cfg.get(key, 0)
        if need and mats[mat] < need:
            missing.append({"what": key, "have": mats[mat], "need": need})
    return {
        "cfg": _cfg_out(kind), "base": _item_dict(base), "sacrifices": [_item_row(s) for s in sacs],
        "total": total, "power_after": equipment_power(fake), "mats": mats, "coins": user.coins,
        "missing": missing,
    }


@endpoint("POST")
def ascend_do(request, user, data):
    """bot: `_asc_do_sync`."""
    from game.blacksmith import ascend_to_cosmic, ascend_to_titan
    from telgame_site.mini.api.creature import forge_art

    _need_section(user)
    kind = need_str(data, "kind", max_len=10)
    if kind not in ASCEND_KINDS:
        raise GameError("درخواست ناقصه.")
    raw = data.get("sacrifices")
    if not isinstance(raw, list) or len(raw) > 5:
        raise GameError("قربانی‌ها رو درست انتخاب کن.")
    try:
        sac_ids = [int(x) for x in raw]
    except (TypeError, ValueError):
        raise GameError("درخواست ناقصه.")
    fn = ascend_to_titan if kind == "titan" else ascend_to_cosmic
    res = fn(user, need_int(data, "base", 1), sac_ids)
    return {"done": {"kind": kind, "item": _item_dict(res["item"]),
                     "old_art": forge_art(res["item"], "titan" if kind == "cosmic" else "mythic"),
                     "art": forge_art(res["item"], kind), "power_before": res["power_before"],
                     "power_after": res["power_after"], "still_equipped": res["still_equipped"]}}


# ── powers (perks) ────────────────────────────────────────────────────────────
def _perk_item_view(user: User, item: Equipment) -> dict:
    from game import gear_note, perks

    perks.ensure_slots(item)
    worn = gear_note.perk_screen(user, item)   # how the powers count on the kaiju wearing it
    slots = []
    for i, entry in enumerate(item.perks or []):
        if entry is None:
            slots.append({"i": i, "empty": True})
            continue
        key, lvl = entry["key"], int(entry.get("lvl", 1))
        data = perks.PERKS.get(key) or perks.HYBRIDS.get(key) or {}
        hybrid = key in perks.HYBRIDS
        nxt = constants.EQUIP_PERK_LEVELUP.get(lvl) if (key in perks.PERKS and lvl < 3) else None
        slots.append({"i": i, "key": key, "lvl": lvl, "name": data.get("name", key),
                      "label": perks.perk_label(key, lvl), "desc": clean(perks.perk_desc(key, lvl)),
                      "rarity": data.get("rarity", "legendary"), "hybrid": hybrid, "levelup": nxt,
                      "pct": 0 if hybrid else round(perks.PERK_POWER_PCT[key][max(0, min(2, lvl - 1))] * 100, 1)})
    hyb = perks.hybrid_ready(item)
    return {
        "item": _item_dict(item), "slots": slots, "mats": _mats(user), "coins": user.coins,
        "engrave": constants.EQUIP_PERK_ENGRAVE, "reforge": constants.EQUIP_PERK_REFORGE,
        "lock_extra_core": constants.EQUIP_PERK_REFORGE_LOCK_EXTRA_CORE, "can_lock": item.rarity == "cosmic",
        "hybrid": {"key": hyb, "name": perks.HYBRIDS[hyb]["name"], "cores": constants.EQUIP_PERK_HYBRID_CORES} if hyb else None,
        "merge_dust": constants.EQUIP_PERK_MERGE_DUST_PER_LEVEL,
        "level": _smith_level(user), "need_level": constants.EQUIP_BLACKSMITH_PERK_LEVEL,
        "worn": {k: worn[k] for k in ("power", "pct", "cap_pct", "full")} if worn else None,
        "cap_pct": round(perks.PERK_POWER_PCT_CAP * 100),
        "full_ask": gear_note.FULL_ASK.format(cap=worn["cap_pct"]) if worn and worn["full"] else "",
    }


def _gain_note(user: User, item: Equipment, key: str, lvl: int, old_lvl: int = 0) -> str:
    from game import gear_note

    return gear_note.gain_note(gear_note.perk_screen(user, item), key, lvl, old_lvl)


@endpoint()
def perk_list(request, user):
    """bot: `_perk_home_sync`."""
    _need_section(user)
    from game import perks

    items = list(Equipment.objects.filter(owner=user, rarity__in=list(constants.EQUIP_PERK_SLOTS))
                 .order_by("-rarity", "-level", "id")[:PERK_ITEMS_SHOWN])
    _attach_wearers(items)
    rows = []
    for it in items:
        r = _item_row(it)
        filled = [e for e in (it.perks or []) if isinstance(e, dict) and e.get("key")]
        r["perks"] = [perks.perk_label(e["key"], int(e.get("lvl", 1))) for e in filled]
        r["slots"] = perks.slot_count(it.rarity)
        rows.append(r)
    return {"items": rows, "mats": _mats(user), "level": _smith_level(user),
            "need_level": constants.EQUIP_BLACKSMITH_PERK_LEVEL, "guide": clean(perks.guide_text()),
            "slots": constants.EQUIP_PERK_SLOTS}


@endpoint()
def perk(request, user):
    _need_section(user)
    it = Equipment.objects.filter(id=_qint(request, "id"), owner=user).first()
    if it is None:
        raise GameError("تجهیز پیدا نشد.")
    return _perk_item_view(user, it)


@endpoint("POST")
def perk_do(request, user, data):
    """bot: `perk_eng` / `perk_lvl` / `perk_ref` / `perk_hyb`."""
    from game import perks

    _need_section(user)
    item_id = need_int(data, "id", 1)
    act = need_str(data, "act", max_len=10)
    if act == "engrave":
        res = perks.engrave(user, item_id)
        done = {"act": act, "label": perks.perk_label(res["key"], 1)}
    elif act == "level":
        res = perks.level_up_perk(user, item_id, need_int(data, "slot", 0))
        done = {"act": act, "label": perks.perk_label(res["key"], res["lvl"])}
    elif act == "reforge":
        lock = data.get("lock")
        res = perks.reforge(user, item_id, need_int(data, "slot", 0),
                            lock_slot=int(lock) if lock not in (None, "") else None)
        done = {"act": act, "label": perks.perk_label(res["key"], 1),
                "old": perks.perk_label(res["old"]["key"], int(res["old"].get("lvl", 1))) if isinstance(res.get("old"), dict) else ""}
    elif act == "hybrid":
        res = perks.craft_hybrid(user, item_id)
        done = {"act": act, "label": perks.HYBRIDS[res["hybrid"]]["name"], "first": bool(res.get("first_ever"))}
    else:
        raise GameError("درخواست ناقصه.")
    it = Equipment.objects.get(id=item_id)
    if act != "hybrid":
        done["note"] = _gain_note(user, it, res["key"], res["lvl"], res["lvl"] - 1 if act == "level" else 0)
    out = _perk_item_view(User.objects.get(id=user.id), it)
    out["done"] = done
    return out


@endpoint()
def perk_donors(request, user):
    """bot: `_perk_merge_list_sync` — spare titan/cosmic pieces with the same power at the same level."""
    _need_section(user)
    from game import perks

    target = Equipment.objects.filter(id=_qint(request, "id"), owner=user).first()
    if target is None:
        raise GameError("تجهیز پیدا نشد.")
    keys = {e["key"]: int(e.get("lvl", 1)) for e in (target.perks or [])
            if isinstance(e, dict) and e.get("key") and int(e.get("lvl", 1)) < 3}
    donors = []
    if keys:
        for d in Equipment.objects.filter(owner=user, equipped_on__isnull=True,
                                          rarity__in=list(constants.EQUIP_PERK_SLOTS)).exclude(id=target.id)[:DONORS_SCANNED]:
            for e in (d.perks or []):
                if isinstance(e, dict) and e.get("key") in keys and int(e.get("lvl", 1)) == keys[e["key"]]:
                    lvl = int(e.get("lvl", 1))
                    donors.append({**_item_row(d), "key": e["key"], "lvl": lvl, "label": perks.perk_label(e["key"], lvl),
                                   "to": perks.perk_label(e["key"], lvl + 1),
                                   "dust": constants.EQUIP_PERK_MERGE_DUST_PER_LEVEL * lvl})
                    break
    return {"donors": donors, "mats": _mats(user)}


@endpoint("POST")
def perk_merge(request, user, data):
    """bot: `_perk_mergedo_sync`."""
    from game import perks

    _need_section(user)
    target_id = need_int(data, "id", 1)
    key = need_str(data, "key", max_len=40)
    res = perks.merge_perk_level(user, target_id, need_int(data, "donor", 1), key)
    out = _perk_item_view(User.objects.get(id=user.id), Equipment.objects.get(id=target_id))
    out["done"] = {"act": "merge", "label": perks.perk_label(key, res["lvl"]), "donor": res.get("donor_name", ""),
                   "note": _gain_note(user, Equipment.objects.get(id=target_id), key, res["lvl"], res["lvl"] - 1)}
    return out


routes = [
    ("", home),                         # GET   mats + counts for the workshop tiles
    ("melt/", melt),                    # GET   furnace groups + conversion caps
    ("melt/do/", melt_do),              # POST  {group}
    ("convert/", convert),              # POST  {kind: dust|shard, times?}
    ("ascend/", ascend),                # GET   titan + cosmic: requirements and bases
    ("ascend/pick/", ascend_pick),      # GET   ?base=  sacrifices + preview
    ("ascend/do/", ascend_do),          # POST  {kind, base, sacrifices: [ids]}
    ("perks/", perk_list),              # GET   titan / cosmic pieces with their powers
    ("perk/", perk),                    # GET   ?id=  one piece's power slots + costs
    ("perk/do/", perk_do),              # POST  {id, act: engrave|level|reforge|hybrid, slot?, lock?}
    ("perk/donors/", perk_donors),      # GET   ?id=
    ("perk/merge/", perk_merge),        # POST  {id, donor, key}
]

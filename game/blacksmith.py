"""Blacksmith — gold (and material) equipment upgrades, plus titan/cosmic ascension."""

from __future__ import annotations

import random

from django.db import transaction

from bio_lab.models import AnnouncementMark, Equipment, User
from bio_lab.repository import lock_row
from game import constants
from game.buildings import building_level, is_built
from game.creature import GameError, InsufficientGoldError


def equipment_cap(user: User) -> int:
    """How high this player can level *normal* equipment right now. Each blacksmith
    level adds EQUIPMENT_LEVELS_PER_BLACKSMITH_LEVEL, so a level-1 forge caps items
    at +5, a level-5 forge at +25 and a level-6 forge at +30. Returns 0 when the forge isn't built.

    Titan/cosmic ignore this — their cap is EQUIP_ASCENDED_CURVE's max_level, but
    the forge must still be at EQUIP_BLACKSMITH_ASCEND_LEVEL."""
    forge_level = building_level(user, "blacksmith")
    return min(
        constants.EQUIPMENT_MAX_LEVEL,
        forge_level * constants.EQUIPMENT_LEVELS_PER_BLACKSMITH_LEVEL,
    )


def assert_forge_available(user: User) -> None:
    if not is_built(user, "blacksmith"):
        raise GameError("اول باید ⚒ آهنگری رو از «🏗 ساختمون‌ها» بسازی.")


def assert_ascend_forge(user: User) -> None:
    assert_forge_available(user)
    lvl = building_level(user, "blacksmith")
    if lvl < constants.EQUIP_BLACKSMITH_ASCEND_LEVEL:
        raise GameError(
            f"تکامل و ارتقای تایتان/کیهانی نیاز به آهنگری سطح "
            f"{constants.EQUIP_BLACKSMITH_ASCEND_LEVEL} داره (الان {lvl})."
        )


def item_level_cap(user: User, item: Equipment) -> int:
    if item.rarity in constants.EQUIP_ASCENDED_RARITIES:
        return constants.equip_level_cap(item.rarity)
    return equipment_cap(user)


def forge_preview(item: Equipment, user: User | None = None) -> dict:
    """Cost/risk of the next level, shown before the player commits."""
    target = item.level + 1
    ascended = item.rarity in constants.EQUIP_ASCENDED_RARITIES
    if ascended:
        cap = constants.equip_level_cap(item.rarity)
        cost_info = (
            constants.titan_upgrade_cost(item.level)
            if item.rarity == "titan"
            else constants.cosmic_upgrade_cost(item.level)
        )
        return {
            "target_level": target,
            "cost": cost_info["gold"],
            "dust": cost_info["dust"],
            "shards": cost_info["shards"],
            "cores": cost_info["cores"],
            "fail_chance": constants.ascended_fail_chance(target),
            "cap": cap,
            "at_max": item.level >= cap,
            "ascended": True,
            "guard": None,
        }

    cap = equipment_cap(user) if user is not None else constants.EQUIPMENT_MAX_LEVEL
    shards = constants.hard_upgrade_shard_cost(target)
    hard_fail = constants.hard_upgrade_fail_chance(target)
    base_fail = constants.forge_fail_chance(target)
    fail = max(base_fail, hard_fail)
    at_max = item.level >= cap
    guard_dust = 0 if at_max else constants.EQUIP_GUARD_DUST.get(target, 0)
    return {
        "target_level": target,
        "cost": constants.equip_forge_gold(item.level, item.rarity),
        "dust": 0,
        "shards": shards,
        "cores": 0,
        "fail_chance": fail,
        "cap": cap,
        "at_max": at_max,
        "ascended": False,
        "guard": {
            "dust": guard_dust, "fail_chance": fail * constants.EQUIP_GUARD_FAIL_MULT,
        } if guard_dust else None,
    }


@transaction.atomic
def forge(user: User, item_id: int, *, guard_target: int | None = None, rng: random.Random | None = None) -> dict:
    """Levels an item with gold (+ forge mats for hard/ascended tiers). No duplicate
    required. Past the safe floor (or on hard/ascended tiers) an attempt can fail and
    burn the payment without a level-up. `guard_target` = «محافظ کوره»: extra dust
    on this one try, spent either way, for half the fail chance (mythic and below, +21…+30).
    It is the level the player saw the price of, so a second tap never buys the next, dearer one."""
    from game import forge_mats

    rng = rng or random
    lock_row(user)  # a double-tap used to forge twice for one payment
    try:
        item = Equipment.objects.select_for_update().get(id=item_id)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    if item.owner_id != user.id:
        raise GameError("این تجهیزات مال تو نیست.")

    ascended = item.rarity in constants.EQUIP_ASCENDED_RARITIES
    if ascended:
        assert_ascend_forge(user)
    else:
        assert_forge_available(user)

    preview = forge_preview(item, user)
    if preview["at_max"]:
        if ascended:
            raise GameError(f"این تجهیزات به سقف (+{preview['cap']}) رسیده.")
        raise GameError(
            f"این تجهیزات به سقف فعلی (+{preview['cap']}) رسیده — "
            "برای بالاتر رفتن باید ⚒ آهنگری رو ارتقا بدی."
        )
    if guard_target is not None:
        if guard_target != preview["target_level"]:
            raise GameError("سطح این تجهیزات عوض شده؛ یه بار دیگه بازش کن و قیمت تازه رو ببین.")
        if not preview["guard"]:
            raise GameError("«محافظ کوره» فقط برای ارتقای +21 تا +30 تجهیزاته.")
        preview["dust"] += preview["guard"]["dust"]
        preview["fail_chance"] = preview["guard"]["fail_chance"]
    cost = preview["cost"]
    if user.coins < cost:
        raise InsufficientGoldError(
            f"طلا کافی نداری! این آهنگری <b>{cost:,}</b> طلا می‌خواد (الان {user.coins:,} داری).",
            need=cost, have=user.coins,
        )
    if preview["shards"] or preview["dust"] or preview["cores"]:
        forge_mats.spend(
            user,
            metal_dust=preview["dust"],
            star_shards=preview["shards"],
            star_cores=preview["cores"],
        )

    user.coins -= cost
    user.save(update_fields=["coins"])

    if rng.random() < preview["fail_chance"]:
        return {
            "success": False, "item": item, "cost": cost,
            "shards": preview["shards"], "dust": preview["dust"], "cores": preview["cores"],
            "fail_chance": preview["fail_chance"],
        }

    item.level += 1
    item.save(update_fields=["level"])
    return {
        "success": True, "item": item, "cost": cost,
        "shards": preview["shards"], "dust": preview["dust"], "cores": preview["cores"],
        "fail_chance": preview["fail_chance"],
    }


def forgeable_items(user: User) -> list[Equipment]:
    """Items below the player's current ceiling (ascended use their own cap)."""
    from game.equipment import rarity_rank

    cap = equipment_cap(user)
    forge_lvl = building_level(user, "blacksmith")
    ascend_ok = forge_lvl >= constants.EQUIP_BLACKSMITH_ASCEND_LEVEL
    out = []
    for item in Equipment.objects.filter(owner=user):
        if item.rarity in constants.EQUIP_ASCENDED_RARITIES:
            if ascend_ok and item.level < constants.equip_level_cap(item.rarity):
                out.append(item)
        elif item.level < cap:
            out.append(item)
    return sorted(out, key=lambda e: (e.slot, -rarity_rank(e.rarity), -e.level, e.id))


def _ascend_candidates(user: User, rarity: str, level: int, slot: str, *, exclude_id: int | None = None):
    qs = Equipment.objects.filter(
        owner=user, rarity=rarity, level=level, slot=slot, equipped_on__isnull=True,
    )
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    return qs


def ascend_bases(user: User, kind: str) -> list[Equipment]:
    """Eligible base pieces for titan (mythic+30) or cosmic (titan+10) ascension."""
    cfg = constants.EQUIP_ASCEND_TITAN if kind == "titan" else constants.EQUIP_ASCEND_COSMIC
    return list(
        Equipment.objects.filter(
            owner=user, rarity=cfg["need_rarity"], level=cfg["need_level"],
        ).order_by("slot", "id")
    )


def ascend_sacrifice_page(
    user: User, base_id: int, offset: int = 0, limit: int = 8,
) -> tuple[Equipment, list[Equipment], int]:
    base = Equipment.objects.filter(id=base_id, owner=user).first()
    if base is None:
        raise GameError("تجهیز پایه پیدا نشد.")
    # the same rule as _check_ascend_inputs (it said mythic +25 after titan moved to +30)
    for cfg in (constants.EQUIP_ASCEND_TITAN, constants.EQUIP_ASCEND_COSMIC):
        if base.rarity == cfg["need_rarity"] and base.level == cfg["need_level"]:
            rarity, level = cfg["need_rarity"], cfg["need_level"]
            break
    else:
        raise GameError("این تجهیز برای تکامل مناسب نیست.")
    qs = _ascend_candidates(user, rarity, level, base.slot, exclude_id=base.id)
    total = qs.count()
    return base, list(qs.order_by("id")[offset:offset + limit]), total


def _check_ascend_inputs(
    user: User, kind: str, base: Equipment, sac_ids: list[int], *, lock: bool = False,
) -> tuple[list[Equipment], dict]:
    cfg = constants.EQUIP_ASCEND_TITAN if kind == "titan" else constants.EQUIP_ASCEND_COSMIC
    if base.rarity != cfg["need_rarity"] or base.level != cfg["need_level"]:
        raise GameError(
            f"پایه باید {constants.equip_rarity_label(cfg['need_rarity'])} "
            f"+{cfg['need_level']} باشه."
        )
    need = cfg["sacrifices"]
    ids = list(dict.fromkeys(int(i) for i in sac_ids))
    if base.id in ids:
        raise GameError("نمی‌تونی پایه رو به‌عنوان قربانی انتخاب کنی.")
    if len(ids) != need:
        raise GameError(f"باید دقیقاً {need} قربانی انتخاب کنی.")
    qs = Equipment.objects.filter(
        id__in=ids, owner=user, rarity=cfg["need_rarity"], level=cfg["need_level"],
        slot=base.slot, equipped_on__isnull=True,
    )
    if lock:
        qs = qs.select_for_update()
    sacs = list(qs)
    if len(sacs) != need:
        raise GameError(
            "قربانی‌ها باید هم‌اسلات، هم‌رده، هم‌سطح، پوشیده‌نشده و مال خودت باشن."
        )
    return sacs, cfg


def ascend_preview(user: User, kind: str, base_id: int, sac_ids: list[int]) -> dict:
    from game.equipment import equipment_power
    from game import forge_mats

    base = Equipment.objects.filter(id=base_id, owner=user).first()
    if base is None:
        raise GameError("تجهیز پایه پیدا نشد.")
    sacs, cfg = _check_ascend_inputs(user, kind, base, sac_ids)
    before = equipment_power(base)
    # synthetic after-power
    fake = Equipment(
        slot=base.slot, template_key=base.template_key, name=base.name,
        rarity=kind, level=1,
    )
    after = equipment_power(fake)
    mats = forge_mats.snapshot(user)
    missing = []
    if user.coins < cfg["gold"]:
        missing.append(f"طلا: {user.coins:,}/{cfg['gold']:,}")
    if mats["metal_dust"] < cfg["dust"]:
        missing.append(f"خاکه: {mats['metal_dust']:,}/{cfg['dust']:,}")
    if mats["star_cores"] < cfg["cores"]:
        missing.append(f"هسته: {mats['star_cores']:,}/{cfg['cores']:,}")
    if kind == "cosmic" and mats["cosmic_fragments"] < cfg.get("fragments", 0):
        missing.append(f"تکه‌ی کیهان: {mats['cosmic_fragments']:,}/{cfg['fragments']:,}")
    return {
        "base": base, "sacrifices": sacs, "cfg": cfg, "kind": kind,
        "power_before": before, "power_after": after,
        "mats": mats, "missing": missing, "ok": not missing,
    }


@transaction.atomic
def ascend_to_titan(user: User, base_id: int, sac_ids: list[int]) -> dict:
    return _ascend(user, "titan", base_id, sac_ids)


@transaction.atomic
def ascend_to_cosmic(user: User, base_id: int, sac_ids: list[int]) -> dict:
    return _ascend(user, "cosmic", base_id, sac_ids)


def _ascend(user: User, kind: str, base_id: int, sac_ids: list[int]) -> dict:
    from game import forge_mats
    from game.equipment import equipment_power
    from game.ledger import record_gain

    lock_row(user)
    assert_ascend_forge(user)
    try:
        base = Equipment.objects.select_for_update().get(id=base_id)
    except Equipment.DoesNotExist:
        raise GameError("تجهیز پایه پیدا نشد.")
    if base.owner_id != user.id:
        raise GameError("این تجهیزات مال تو نیست.")

    sacs, cfg = _check_ascend_inputs(user, kind, base, sac_ids, lock=True)

    if user.coins < cfg["gold"]:
        raise InsufficientGoldError(
            f"طلا کافی نداری! تکامل <b>{cfg['gold']:,}</b> طلا می‌خواد (الان {user.coins:,} داری).",
            need=cfg["gold"], have=user.coins,
        )
    forge_mats.spend(
        user,
        metal_dust=cfg["dust"],
        star_cores=cfg["cores"],
        cosmic_fragments=cfg.get("fragments", 0),
    )
    user.coins -= cfg["gold"]
    user.save(update_fields=["coins"])

    before = equipment_power(base)
    equipped_on_id = base.equipped_on_id
    Equipment.objects.filter(id__in=[s.id for s in sacs]).delete()
    base.rarity = kind
    base.level = 1
    # keep existing perks and pad empty slots for the new rarity (mythic→titan→cosmic)
    from game import perks as perk_mod

    base.save(update_fields=["rarity", "level"])
    perk_mod.ensure_slots(base, save=True)
    after = equipment_power(base)
    record_gain(user, f"ascend_{kind}", coins=0)
    announce = _maybe_announce(user, base, kind)
    return {
        "item": base, "kind": kind,
        "power_before": before, "power_after": after,
        "still_equipped": equipped_on_id is not None,
        "announce": announce,
    }


def _maybe_announce(user: User, item: Equipment, kind: str) -> str | None:
    """Queue group announcements for first titan per slot/player, and every cosmic."""
    if not constants.EQUIP_ASCEND_ANNOUNCE:
        return None
    import html

    from bio_lab.repository import lab_mention

    slot_label = constants.EQUIPMENT_SLOT_LABELS.get(item.slot, item.slot)
    name = html.escape(item.name)
    texts: list[str] = []

    if kind == "titan":
        keys = [
            f"titan_first_slot:{item.slot}",
            f"titan_first_user:{user.id}",
        ]
        for key, msg in zip(keys, [
            f"🔱 <b>اولین {slot_label} تایتان سرور ساخته شد!</b>\n"
            f"{lab_mention(user)} «{name}» رو تکامل داد.",
            f"🔱 {lab_mention(user)} اولین تجهیز تایتان خودش رو ساخت: «{name}»!",
        ]):
            _mark, created = AnnouncementMark.objects.get_or_create(key=key)
            if created:
                texts.append(msg)
    else:
        texts.append(
            f"🌌 <b>تجهیز کیهانی متولد شد!</b>\n"
            f"{lab_mention(user)} «{name}» ({slot_label}) رو به رده‌ی کیهانی رسوند."
        )

    if not texts:
        return None
    for text in texts:
        push_group_announcement(user, text)
    return texts[0]


def push_group_announcement(user: User, text: str) -> None:
    """Queue `text` for the player's groups (up to 20, newest first) through the outbox."""
    from bio_lab.models import GroupMembership
    from game import outbox

    groups = (
        GroupMembership.objects.filter(user=user, left_at__isnull=True)
        .order_by("-id").values_list("group_id", flat=True)[:20]
    )
    for gid in groups:
        outbox.push("group_post", {"chat_id": gid, "text": text})

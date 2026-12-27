"""Forge materials wallet — metal dust, star shards/cores, cosmic fragments.

Earned mostly by melting spare gear (game.equipment.melt_to_mats). Spent on hard
upgrades (+21…+30), titan/cosmic forging, and ascension. Cosmic fragments are
admin/season grants only in phase 1.
"""

from __future__ import annotations

import datetime

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from bio_lab.models import ForgeMaterials, User
from bio_lab.repository import lock_row
from game import constants
from game.creature import GameError


def get(user: User) -> ForgeMaterials:
    row, _ = ForgeMaterials.objects.get_or_create(user_id=user.pk)
    return row


def snapshot(user: User) -> dict:
    row = get(user)
    return {
        "metal_dust": row.metal_dust,
        "star_shards": row.star_shards,
        "star_cores": row.star_cores,
        "cosmic_fragments": row.cosmic_fragments,
        "dust_converts_left": _dust_left(row),
        # shards this dust can become right now (today's cap included)
        "dust_ready": min(_dust_left(row), row.metal_dust // constants.EQUIP_DUST_PER_SHARD),
        "shard_converts_left": _shard_left(row),
        "day_resets": resets_in(), "week_resets": resets_in(week=True),
        "mythic_melts_left": mythic_melts_left(row),
    }


def _today() -> str:
    from game.daily import today_str

    return today_str()


def _week() -> str:
    """The cores' week starts on Saturday, as players count it (owner, 2026-12-27); its label is that Saturday."""
    today = timezone.localdate()
    return (today - datetime.timedelta(days=(today.weekday() + 2) % 7)).isoformat()


def resets_in(week: bool = False) -> str:
    """How long until the daily (or weekly) cap opens again: «2 روز و 5 ساعت»."""
    now = timezone.localtime()
    days = 7 - (now.weekday() + 2) % 7 if week else 1
    end = timezone.make_aware(datetime.datetime.combine(now.date() + datetime.timedelta(days=days), datetime.time.min))
    minutes = max(1, int((end - now).total_seconds()) // 60)
    d, h, m = minutes // 1440, minutes % 1440 // 60, minutes % 60
    parts = [f"{n} {word}" for n, word in ((d, "روز"), (h, "ساعت"), (m, "دقیقه")) if n]
    return " و ".join(parts[:2])


def _refresh_caps(row: ForgeMaterials) -> list[str]:
    fields: list[str] = []
    day = _today()
    if row.dust_day != day:
        row.dust_day = day
        row.dust_converts = 0
        fields.extend(["dust_day", "dust_converts"])
    week = _week()
    if row.shard_week != week:
        row.shard_week = week
        row.shard_converts = 0
        fields.extend(["shard_week", "shard_converts"])
    return fields


def _dust_left(row: ForgeMaterials) -> int:
    if row.dust_day != _today():
        return constants.EQUIP_DUST_TO_SHARD_DAILY
    return max(0, constants.EQUIP_DUST_TO_SHARD_DAILY - row.dust_converts)


def mythic_melts_left(row: ForgeMaterials | None) -> int:
    """Mythic pieces this player may still melt today."""
    if row is None or row.mythic_melt_day != _today():
        return constants.EQUIP_MELT_MYTHIC_DAILY
    return max(0, constants.EQUIP_MELT_MYTHIC_DAILY - row.mythic_melts)


def note_mythic_melts(user: User, n: int) -> None:
    """Count `n` melted mythics against today's cap (caller holds the user lock)."""
    if n <= 0:
        return
    row = ForgeMaterials.objects.select_for_update().filter(user_id=user.pk).first()
    if row is None:
        row = ForgeMaterials.objects.create(user_id=user.pk)
    day = _today()
    if row.mythic_melt_day != day:
        row.mythic_melt_day, row.mythic_melts = day, 0
    row.mythic_melts += int(n)
    row.save(update_fields=["mythic_melt_day", "mythic_melts"])


def _shard_left(row: ForgeMaterials) -> int:
    if row.shard_week != _week():
        return constants.EQUIP_SHARD_TO_CORE_WEEKLY
    return max(0, constants.EQUIP_SHARD_TO_CORE_WEEKLY - row.shard_converts)


@transaction.atomic
def add(
    user: User,
    *,
    metal_dust: int = 0,
    star_shards: int = 0,
    star_cores: int = 0,
    cosmic_fragments: int = 0,
    source: str = "",
) -> ForgeMaterials:
    lock_row(user)
    row = ForgeMaterials.objects.select_for_update().filter(user_id=user.pk).first()
    if row is None:
        row = ForgeMaterials.objects.create(user_id=user.pk)
        row = ForgeMaterials.objects.select_for_update().get(pk=row.pk)
    if metal_dust:
        row.metal_dust = F("metal_dust") + int(metal_dust)
    if star_shards:
        row.star_shards = F("star_shards") + int(star_shards)
    if star_cores:
        row.star_cores = F("star_cores") + int(star_cores)
    if cosmic_fragments:
        row.cosmic_fragments = F("cosmic_fragments") + int(cosmic_fragments)
    fields = [f for f, n in (
        ("metal_dust", metal_dust), ("star_shards", star_shards),
        ("star_cores", star_cores), ("cosmic_fragments", cosmic_fragments),
    ) if n]
    if fields:
        row.save(update_fields=fields)
        row.refresh_from_db()
    if source and (metal_dust or star_shards or star_cores):
        from game.ledger import record_mat_gain

        record_mat_gain(
            user, source,
            metal_dust=metal_dust, star_shards=star_shards, star_cores=star_cores,
        )
    return row


@transaction.atomic
def spend(
    user: User,
    *,
    metal_dust: int = 0,
    star_shards: int = 0,
    star_cores: int = 0,
    cosmic_fragments: int = 0,
) -> ForgeMaterials:
    """Deduct materials or raise a Persian GameError naming what's short."""
    lock_row(user)
    row = ForgeMaterials.objects.select_for_update().filter(user_id=user.pk).first()
    if row is None:
        row = ForgeMaterials.objects.create(user_id=user.pk)
        row = ForgeMaterials.objects.select_for_update().get(pk=row.pk)
    need = {
        "خاکه‌ی فلز": (metal_dust, row.metal_dust),
        "خرده‌ی ستاره": (star_shards, row.star_shards),
        "هسته‌ی ستاره": (star_cores, row.star_cores),
        "تکه‌ی کیهان": (cosmic_fragments, row.cosmic_fragments),
    }
    short = [f"{label}: {have:,}/{want:,}" for label, (want, have) in need.items() if want > have]
    if short:
        raise GameError("مواد کوره کافی نیست:\n" + "\n".join(short))
    if metal_dust:
        row.metal_dust -= int(metal_dust)
    if star_shards:
        row.star_shards -= int(star_shards)
    if star_cores:
        row.star_cores -= int(star_cores)
    if cosmic_fragments:
        row.cosmic_fragments -= int(cosmic_fragments)
    row.save(update_fields=["metal_dust", "star_shards", "star_cores", "cosmic_fragments"])
    return row


@transaction.atomic
def convert_dust_to_shard(user: User, times: int = 1) -> dict:
    """500 dust → 1 shard, capped at EQUIP_DUST_TO_SHARD_DAILY per game day."""
    times = max(1, int(times))
    lock_row(user)
    row = ForgeMaterials.objects.select_for_update().filter(user_id=user.pk).first()
    if row is None:
        raise GameError("هنوز هیچ خاکه‌ای نداری.")
    caps = _refresh_caps(row)
    if caps:
        row.save(update_fields=caps)
    left = constants.EQUIP_DUST_TO_SHARD_DAILY - row.dust_converts
    if left <= 0:
        raise GameError(
            f"سقف تبدیل امروز پر شده "
            f"(حداکثر {constants.EQUIP_DUST_TO_SHARD_DAILY} بار در روز).\n{resets_in()} دیگه دوباره باز می‌شه."
        )
    times = min(times, left)
    cost = times * constants.EQUIP_DUST_PER_SHARD
    if row.metal_dust < cost:
        can = row.metal_dust // constants.EQUIP_DUST_PER_SHARD
        if can <= 0:
            raise GameError(
                f"خاکه کافی نیست — هر خرده {constants.EQUIP_DUST_PER_SHARD:,} خاکه می‌خواد "
                f"(الان {row.metal_dust:,} داری)."
            )
        times = can
        cost = times * constants.EQUIP_DUST_PER_SHARD
    row.metal_dust -= cost
    row.star_shards += times
    row.dust_converts += times
    row.save(update_fields=["metal_dust", "star_shards", "dust_converts", "dust_day"])
    return {"times": times, "dust": cost, "shards": times, "mats": snapshot(user)}


@transaction.atomic
def convert_shard_to_core(user: User, times: int = 1) -> dict:
    """25 shards → 1 core, capped at EQUIP_SHARD_TO_CORE_WEEKLY per week (from Saturday)."""
    times = max(1, int(times))
    lock_row(user)
    row = ForgeMaterials.objects.select_for_update().filter(user_id=user.pk).first()
    if row is None:
        raise GameError("هنوز هیچ خرده‌ای نداری.")
    caps = _refresh_caps(row)
    if caps:
        row.save(update_fields=caps)
    left = constants.EQUIP_SHARD_TO_CORE_WEEKLY - row.shard_converts
    if left <= 0:
        raise GameError(
            f"سقف تبدیل این هفته پر شده "
            f"(حداکثر {constants.EQUIP_SHARD_TO_CORE_WEEKLY} بار در هفته).\n"
            f"هر شنبه ساعت 00:00 ریست می‌شه؛ {resets_in(week=True)} دیگه."
        )
    times = min(times, left)
    cost = times * constants.EQUIP_SHARDS_PER_CORE
    if row.star_shards < cost:
        can = row.star_shards // constants.EQUIP_SHARDS_PER_CORE
        if can <= 0:
            raise GameError(
                f"خرده کافی نیست — هر هسته {constants.EQUIP_SHARDS_PER_CORE} خرده می‌خواد "
                f"(الان {row.star_shards:,} داری)."
            )
        times = can
        cost = times * constants.EQUIP_SHARDS_PER_CORE
    row.star_shards -= cost
    row.star_cores += times
    row.shard_converts += times
    row.save(update_fields=["star_shards", "star_cores", "shard_converts", "shard_week"])
    return {"times": times, "shards": cost, "cores": times, "mats": snapshot(user)}


@transaction.atomic
def grant_cosmic_fragment(user: User, n: int = 1, reason: str = "admin") -> ForgeMaterials:
    """Phase-1 only source of cosmic fragments (admin / future season hooks)."""
    n = max(1, int(n))
    row = add(user, cosmic_fragments=n)
    try:
        from game.ledger import record_gain

        record_gain(user, f"cosmic_fragment:{reason}", diamonds=0)
    except Exception:
        pass
    return row


def maybe_nightmare_core(user: User) -> bool:
    """10% chance to grant a star core after a nightmare dungeon clear."""
    import random

    if random.random() >= constants.EQUIP_NIGHTMARE_CORE_CHANCE:
        return False
    add(user, star_cores=1, source="dungeon")
    return True

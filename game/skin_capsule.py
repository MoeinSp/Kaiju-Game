"""«کپسول اسکین»: a regular skin for playing (owner, 2026-12-21: rare, a daily player gets about four
a month). A day with DAY_FIGHTS hunts / arena attacks is an active day; NEED of them fill a capsule
that opens to a skin the player does not have, of a species they own.

Nothing is written while playing: active days are read from DailyActionLog, and opening a capsule only
moves `SkinAlbum.capsule_from` past the days it used. Each theme has its own way («راه ویژه»): walking
it this week makes that theme likelier.
"""
from __future__ import annotations

import datetime
import random

from django.db import transaction
from django.db.models import Max, Sum

from bio_lab.models import AllianceWarMember, Creature, DailyActionLog, EndlessScore, SkinAlbum, SkinUnlock, User
from game import skins
from game.creature import GameError
from game.daily import today_str

ACTIONS = ("hunt", "arena_attack")
DAY_FIGHTS = 30
NEED = 7
WINDOW = 28          # older active days are forgotten: two a week still fill one, up to four can wait
ALL_OWNED_SHARDS = 60
WEAR_NOW = 3         # weight of a skin one of the player's kaiju can put on today

BASE = {"shadow": 40, "cyber": 25, "undead": 25, "divine": 8, "cosmic": 2}
WAY_BOOST = {"shadow": 3, "cyber": 3, "undead": 3, "divine": 3, "cosmic": 6}
WAY = {
    "shadow": "رسیدن به طبقه‌ی 10 سیاه‌چال بی‌انتها توی این هفته",
    "cyber": "کاپ 2,400 به بالا توی آرنا",
    "undead": "3 ضربه به غول سرگردان توی 7 روز اخیر",
    "divine": "امتیاز گرفتن برای اتحاد توی جنگ این هفته",
    "cosmic": "هر چهار راه بالا با هم",
}


def _shift(day: str, n: int) -> str:
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()


def _active_days(user: User, album: SkinAlbum | None) -> list[str]:
    today = today_str()
    spent = album.capsule_from if album else ""
    after = max(spent, _shift(today, -WINDOW))
    days = list(DailyActionLog.objects.filter(user=user, action__in=ACTIONS, day__gt=after, day__lte=today)
                .values("day").annotate(n=Sum("count")).filter(n__gte=DAY_FIGHTS).order_by("day").values_list("day", flat=True))
    return days if spent else days[-NEED:]   # before the first capsule old play is worth one, not four


def fights_today(user: User) -> int:
    return DailyActionLog.objects.filter(user=user, action__in=ACTIONS, day=today_str()).aggregate(n=Sum("count"))["n"] or 0


def progress(user: User) -> dict:
    album = SkinAlbum.objects.filter(user=user).first()
    days = _active_days(user, album)
    fights = fights_today(user)
    ready = len(days) // NEED
    return {"ready": ready, "days": NEED if ready else len(days), "need": NEED,
            "today": min(fights, DAY_FIGHTS), "today_need": DAY_FIGHTS}


def ways(user: User) -> dict[str, bool]:
    """Which themes' ways this player walked."""
    from game.season import week_key

    week = week_key()
    done = {
        "shadow": EndlessScore.objects.filter(user=user, week=week, best_floor__gte=10).exists(),
        "cyber": (user.cup or 0) >= 2400,
        "undead": (DailyActionLog.objects.filter(user=user, action="worldboss_hit", day__gte=_shift(today_str(), -6))
                   .aggregate(n=Sum("count"))["n"] or 0) >= 3,
        "divine": AllianceWarMember.objects.filter(user=user, week=week, points__gt=0).exists(),
    }
    done["cosmic"] = all(done.values())
    return done


def _pool(user: User, done: dict[str, bool]) -> list[tuple[str, float]]:
    """Every regular skin the player lacks, for the species they own, with its weight."""
    owned = set(SkinUnlock.objects.filter(user=user).values_list("key", flat=True))
    best: dict[str, float] = {}   # the same species in several rarities counts once
    for name, rarity, level in Creature.objects.filter(owner=user).values_list("name", "rarity").annotate(top=Max("level")):
        slug = skins.SPECIES_TO_SLUG.get(name, name)
        if slug not in skins.CATALOGS:
            continue
        can_wear = level >= skins.unlock_level(Creature(name=name, rarity=rarity))
        for key in skins.base_keys(skins.CATALOGS[slug]):
            theme = key.rsplit("_", 1)[-1]
            if theme in BASE and key not in owned:
                weight = BASE[theme] * (WAY_BOOST[theme] if done[theme] else 1) * (WEAR_NOW if can_wear else 1)
                best[key] = max(weight, best.get(key, 0))
    return sorted(best.items())


def odds(user: User) -> list[dict]:
    done = ways(user)
    pool = _pool(user, done)
    total = sum(w for _k, w in pool) or 1
    return [{"theme": t, "name": skins.THEMES[t][0], "way": WAY[t], "done": done[t],
             "pct": round(100 * sum(w for k, w in pool if k.endswith("_" + t)) / total, 1)} for t in BASE]


@transaction.atomic
def open_capsule(user: User, rng=random) -> dict:
    """Spend NEED active days → {"key", "theme"}, or {"shards"} when nothing is left to give."""
    user = User.objects.select_for_update().get(pk=user.pk)
    album, _ = SkinAlbum.objects.select_for_update().get_or_create(user=user)
    days = _active_days(user, album)
    if len(days) < NEED:
        raise GameError(f"کپسول هنوز پر نشده: {len(days)} روز فعال از {NEED}.")
    album.capsule_from = days[NEED - 1]
    pool = _pool(user, ways(user))
    if not pool:
        album.shards += ALL_OWNED_SHARDS
        album.save(update_fields=["capsule_from", "shards"])
        return {"shards": ALL_OWNED_SHARDS}
    album.save(update_fields=["capsule_from"])
    key = rng.choices([k for k, _w in pool], weights=[w for _k, w in pool], k=1)[0]
    SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=key, paid=0)
    return {"key": key, "theme": key.rsplit("_", 1)[-1]}

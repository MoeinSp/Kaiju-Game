"""Showing a skin off in a group: the «رونمایی» card, «نبرد اسکین» and «تالار اسکین» (owner, 2026-12-23).

Everybody in the group may press the public buttons, players or not: that is the point, others see the
skin and want one. Nothing here gives gold, diamonds or power, so there is nothing to farm: a card only
counts how many people liked it. Rows are kept a few days, for «محبوب‌ترین این هفته».
"""
from __future__ import annotations

import datetime

from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from bio_lab.models import Creature, GroupMembership, SkinShow, SkinShowVote, SkinUnlock, User
from game import skins
from game.creature import GameError

DUEL_MINUTES = 10
KEEP_DAYS = 8
HALL_SIZE = 6


def holders(key: str) -> int:
    """How many players have this skin: the honest number on the card."""
    return SkinUnlock.objects.filter(key=key).count()


def best_look(user: User, want: str = "") -> tuple[Creature, str] | None:
    """The look to show: `want` when the player owns it (a skin key or a species), else what they wear
    (the active kaiju first, an exclusive before a regular one), else any skin they own."""
    owned = dict(SkinUnlock.objects.filter(user=user).values_list("key", "id"))
    if not owned:
        return None
    best = skins.best_of_each(user)
    looks = []
    for slug, c in best.items():
        worn = skins.active(c)
        for key in skins.CATALOGS[slug]:
            if key not in owned or (want and want not in (key, slug, key.rsplit("_", 1)[-1])):
                continue
            looks.append(((key == worn and c.is_active, skins.is_exclusive(key), key == worn, owned[key]), c, key))
    return max(looks, key=lambda row: row[0])[1:] if looks else None


def _entry(user: User, creature: Creature, key: str) -> dict:
    from bio_lab.repository import creature_name, lab_mention, lab_plain

    slug = skins.species(creature)
    return {"user_id": user.id, "key": key, "name": skins.CATALOGS[slug][key][0], "species": skins.NAMES[slug], "level": creature.level,
            "kaiju": creature_name(creature, mark=False), "lab": lab_plain(user), "mention": lab_mention(user), "exclusive": skins.is_exclusive(key),
            "serial": SkinUnlock.objects.filter(user=user, key=key).values_list("serial", flat=True).first() or 0,
            "holders": holders(key), "public": skins.public(key)}


def _look(user: User, want: str = "") -> dict:
    found = None if user.is_banned else best_look(user, want)
    if found is None:
        raise GameError("no_skin")
    return _entry(user, *found)


def _new(**fields) -> SkinShow:
    SkinShow.objects.filter(created__lt=timezone.now() - datetime.timedelta(days=KEEP_DAYS)).delete()
    return SkinShow.objects.create(**fields)


# ── «رونمایی» ─────────────────────────────────────────────────────────────────────
def brag(user: User, chat_id: int, want: str = "") -> tuple[int, dict]:
    look = _look(user, want)
    return _new(chat_id=chat_id, user=user, key=look["key"]).pk, look


# ── «نبرد اسکین» ──────────────────────────────────────────────────────────────
def duel(user: User, foe: User, chat_id: int, foe_want: str = "") -> tuple[int, list[dict]]:
    if user.pk == foe.pk:
        raise GameError("با خودت که نمی‌شه! روی پیام یکی دیگه ریپلای کن.")
    mine = _look(user)
    try:
        theirs = _look(foe, foe_want)
    except GameError:
        raise GameError("foe_no_skin") from None
    now = timezone.now()
    running = SkinShow.objects.filter(chat_id=chat_id, foe__isnull=False, closed=False, ends_at__gt=now)
    if running.filter(user__in=(user, foe)).exists() or running.filter(foe__in=(user, foe)).exists():
        raise GameError("یکی از شما الان وسط یه نبرد اسکینه. صبر کنین رأی‌گیریش تموم شه.")
    row = _new(chat_id=chat_id, user=user, key=mine["key"], foe=foe, foe_key=theirs["key"], ends_at=now + datetime.timedelta(minutes=DUEL_MINUTES))
    return row.pk, [mine, theirs]


def _sides(row: SkinShow) -> list[dict]:
    """Both looks as they were when the duel began, whatever is worn now."""
    out = []
    for user, key in ((row.user, row.key), (row.foe, row.foe_key)):
        slug = skins.slug_of(key)
        c = skins.best_of_each(user).get(slug) or Creature(owner=user, name=skins.NAMES[slug], level=1)
        out.append(_entry(user, c, key))
    return out


# ── the public buttons ────────────────────────────────────────────────────────
@transaction.atomic
def vote(show_id: int, voter_id: int, side: int) -> dict:
    """{result: on | off | moved, votes: [a, b]}, or {result: "over"} for a duel whose time is up."""
    row = SkinShow.objects.select_for_update().filter(pk=show_id).first()
    if row is None:
        raise GameError("این کارت قدیمی شده.")
    if row.foe_id and (row.closed or row.ends_at <= timezone.now()):
        return {"result": "over"}
    if voter_id in (row.user_id, row.foe_id):
        raise GameError("به خودت که نمی‌شه! بذار بقیه بگن." if not row.foe_id else "تو خودت توی نبردی؛ رأی با بقیه‌ست.")
    old = SkinShowVote.objects.filter(show=row, voter_id=voter_id).first()
    if old is None:
        SkinShowVote.objects.create(show=row, voter_id=voter_id, side=side)
        result = "on"
    elif old.side == side:
        old.delete()
        result = "off"
    else:
        old.side = side
        old.save(update_fields=["side"])
        result = "moved"
    row.votes = SkinShowVote.objects.filter(show=row, side=0).count()
    row.foe_votes = SkinShowVote.objects.filter(show=row, side=1).count()
    row.save(update_fields=["votes", "foe_votes"])
    return {"result": result, "votes": [row.votes, row.foe_votes]}


def close(show_id: int) -> dict | None:
    """End a duel once: {message_id, chat_id, sides, votes, winner: 0 | 1 | None}. None = already ended."""
    if not SkinShow.objects.filter(pk=show_id, foe__isnull=False, closed=False).update(closed=True):
        return None
    row = SkinShow.objects.select_related("user", "foe").get(pk=show_id)
    votes = [row.votes, row.foe_votes]
    return {"chat_id": row.chat_id, "message_id": row.message_id, "sides": _sides(row), "votes": votes,
            "winner": None if votes[0] == votes[1] else int(votes[1] > votes[0])}


# ── «تالار اسکین» ─────────────────────────────────────────────────────────────
def hall(chat_id: int) -> dict:
    """The exclusives of this group's members: {cells (one per player, the best collectors first), owners,
    skins, star: the week's most liked look | None}."""
    members = GroupMembership.objects.filter(group_id=chat_id, left_at__isnull=True, user__is_banned=False).values("user_id")
    rows = list(SkinUnlock.objects.filter(user_id__in=members, key__endswith="_exclusive").select_related("user").order_by("serial", "id"))
    shown = skins.public_exclusives()
    worn = {(uid, key) for uid, key in Creature.objects.filter(owner_id__in={r.user_id for r in rows}, skin_key__endswith="_exclusive").values_list("owner_id", "skin_key")}
    by_user: dict[int, list[SkinUnlock]] = {}
    for r in rows:
        if r.key in shown:   # one that is still a surprise (an old pass prize) is not announced here
            by_user.setdefault(r.user_id, []).append(r)
    order = sorted(by_user.values(), key=lambda mine: (-len(mine), min(r.serial or 9999 for r in mine)))
    cells, taken = [], set()
    for mine in order[:HALL_SIZE]:   # different skins on the wall as far as possible
        r = min(mine, key=lambda r: (r.key in taken, (r.user_id, r.key) not in worn, r.serial or 9999))
        taken.add(r.key)
        slug = skins.slug_of(r.key)
        cells.append({"key": r.key, "name": skins.EXCLUSIVES[slug], "species": skins.NAMES[slug], "lab": r.user.lab_name or f"آزمایشگاه {r.user_id}",
                      "serial": r.serial or 0, "count": len(mine)})
    week = timezone.now() - datetime.timedelta(days=7)
    top = (SkinShow.objects.filter(chat_id=chat_id, foe__isnull=True, created__gt=week, votes__gt=0, user__is_banned=False)
           .values("user_id", "key").annotate(n=Sum("votes"), c=Count("id")).order_by("-n", "c").first())
    star = None
    if top:
        from bio_lab.repository import lab_mention

        star = {"mention": lab_mention(User.objects.get(pk=top["user_id"])), "name": skins.CATALOGS[skins.slug_of(top["key"])][top["key"]][0], "votes": top["n"]}
    return {"cells": cells, "owners": len(by_user), "skins": sum(map(len, by_user.values())), "star": star}

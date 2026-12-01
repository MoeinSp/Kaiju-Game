"""One guardian seat per player (game/guardian.py), and no 5★ copies in the gem-kaiju shop
(game/gemkaiju.py).

Run: python -m game.guardian_selftest   (on a throwaway DB: everything runs in one
transaction that is rolled back)
"""

from __future__ import annotations

import datetime
import os
from unittest import mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from bio_lab.models import Creature, Group, GroupMembership, User  # noqa: E402
from bio_lab.repository import group_member_creatures  # noqa: E402
from game import constants, gemkaiju, guardian  # noqa: E402
from game.creature import GameError  # noqa: E402

BASE = 9500000000
_next = [BASE]


def _user(power: int, **kw) -> User:
    _next[0] += 1
    user = User.objects.create(id=_next[0], lab_name=f"مح{_next[0]}", **kw)
    _kaiju(user, power)
    return user


def _kaiju(user, power: int, **kw) -> Creature:
    data = {"name": "بهرام", "element": "fire", "rarity": "mythic", "is_active": True, "star_level": 1}
    return Creature.objects.create(owner=user, **{**data, **kw}, base_hp=0, base_atk=0, base_def=power // 2, base_spd=0)


def _active(user) -> Creature:
    return Creature.objects.get(owner=user, is_active=True)


def _group(*users) -> Group:
    _next[0] += 1
    group = Group.objects.create(id=-_next[0], title="g")
    GroupMembership.objects.bulk_create(GroupMembership(group=group, user=u) for u in users)
    return group


def _seat(group: Group) -> int | None:
    c = Group.objects.get(id=group.id).guardian_creature
    return c.owner_id if c else None


def _ensure(group: Group):
    group.refresh_from_db()
    return guardian.ensure_guardian(group, group_member_creatures(group))


def _refused(fn, *args) -> str:
    try:
        fn(*args)
    except GameError as exc:
        return str(exc)
    raise AssertionError("not refused")


def check_auto():
    """Empty seats go to the strongest member who guards no other group."""
    top, mid, low = _user(9000), _user(5000), _user(1000)
    a, b, c, d = _group(top, mid, low), _group(top, mid), _group(top, mid, low), _group(top, mid, low)
    assert _ensure(a).owner_id == top.id
    assert _ensure(b).owner_id == mid.id
    assert _ensure(c).owner_id == low.id
    assert _ensure(d) is None and _seat(d) is None
    assert _ensure(a).owner_id == top.id, "a seat that is taken never moves by itself"


def check_resign():
    top, mid, low = _user(9000), _user(5000), _user(1000)
    a, b = _group(top, mid, low), _group(mid)
    _ensure(a), _ensure(b)
    assert (_seat(a), _seat(b)) == (top.id, mid.id)
    assert not guardian.resign_guardian(a, mid, group_member_creatures(a)), "only the guardian can resign"
    assert guardian.resign_guardian(a, top, group_member_creatures(a))
    assert (_seat(a), _seat(b)) == (low.id, mid.id), "mid already guards b"
    assert a.guardian_creature.owner_id == low.id, "the caller's object follows"
    assert guardian.resign_guardian(a, low, group_member_creatures(a))
    assert _seat(a) == top.id, "top is free again"
    c = _group(mid)
    assert _ensure(c) is None
    assert guardian.resign_guardian(b, mid, group_member_creatures(b)) and _seat(b) is None


def check_take():
    """Winning another group's seat moves the winner there; a loss changes nothing."""
    top, mid, low = _user(9000), _user(5000), _user(1000)
    a, b = _group(top, low), _group(mid, top)
    Group.objects.filter(id=a.id).update(guardian_creature=_active(top))
    Group.objects.filter(id=b.id).update(guardian_creature=_active(mid))
    with mock.patch.object(guardian, "resolve_duel_report", lambda x, y: {"winner": y}):
        assert guardian.challenge_guardian(b, top, _active(top))[::2] == (False, False)
    assert (_seat(a), _seat(b)) == (top.id, mid.id)
    with mock.patch.object(guardian, "resolve_duel_report", lambda x, y: {"winner": x}):
        won, report, moved = guardian.challenge_guardian(b, top, _active(top))
        assert won and report and moved
        assert (_seat(a), _seat(b)) == (low.id, top.id)
        assert _refused(guardian.challenge_guardian, b, top, _active(top)) == guardian.ALREADY_GUARDIAN
        won, report, moved = guardian.challenge_guardian(a, mid, _active(mid))
        assert won and not moved, "mid had no seat to leave"
    # an empty seat: no fight, and it counts as the one seat too
    c = _group(top)
    won, report, moved = guardian.challenge_guardian(c, top, _active(top))
    assert won and report is None and moved
    assert _seat(c) == top.id and _seat(b) is None, "everybody else in b guards a group"


def check_changed_during_duel():
    """The seat changes hands while the duel is fought: the new guardian is fought instead."""
    me, first, second = _user(9000), _user(2000), _user(3000)
    a = _group(me, first, second)
    Group.objects.filter(id=a.id).update(guardian_creature=_active(first))
    fought = []

    def duel(x, y):
        fought.append(y.owner_id)
        if len(fought) == 1:
            Group.objects.filter(id=a.id).update(guardian_creature=_active(second))
        return {"winner": x}

    with mock.patch.object(guardian, "resolve_duel_report", duel):
        assert guardian.challenge_guardian(a, me, _active(me))[0]
    assert fought == [first.id, second.id] and _seat(a) == me.id


def check_owner_change():
    """A kaiju that changes hands leaves its seat: its new owner doesn't become the guardian."""
    old, new, mid = _user(9000), _user(100), _user(5000)
    a, b = _group(old, mid), _group(mid)
    kaiju = _active(old)
    Group.objects.filter(id=a.id).update(guardian_creature=kaiju)
    callbacks = []
    with mock.patch.object(guardian.transaction, "on_commit", lambda fn, **kw: callbacks.append(fn)):
        guardian.release_seats_of(kaiju.id)
    Creature.objects.filter(id=kaiju.id).update(owner=new, is_active=False)
    assert _seat(a) == new.id, "(that was the bug)"
    for fn in callbacks:
        fn()
    assert _seat(a) == mid.id
    Group.objects.filter(id=b.id).update(guardian_creature=None)
    assert _ensure(b) is None


def check_settle():
    """Several seats from the old rule: one stays (still a member, then the biggest group)."""
    hog, mid, low, lone = _user(9000), _user(5000), _user(1000), _user(500)
    small, big, left = _group(hog, lone), _group(hog, mid, low), _group(hog, mid, low, lone)
    GroupMembership.objects.filter(group=left, user=hog).update(left_at=timezone.now())
    for g in (small, big, left):
        Group.objects.filter(id=g.id).update(guardian_creature=_active(hog))
    before = Group.objects.filter(guardian_creature__isnull=False).count()
    guardian.settle_extra_seats()
    assert _seat(big) == hog.id
    assert {_seat(small), _seat(left)} == {lone.id, mid.id}
    assert guardian.settle_extra_seats() == 0, "nothing left to do"
    assert Group.objects.filter(guardian_creature__isnull=False).count() <= before


def check_gem_offer():
    """A kaiju the player has at 5★ is never sold; the confirmed offer is the one that's bought."""
    user = User.objects.create(id=BASE - 1, lab_name="فروش", diamonds=5000)
    assert gemkaiju.gem_offer(user) is None
    best = _kaiju(user, 9000, name="بهرام", star_level=constants.STAR_MAX)
    copy = _kaiju(user, 8000, name="بهرام", star_level=3, is_active=False)
    day = datetime.date(2026, 12, 1)
    assert gemkaiju.gem_offer(user)["maxed"], "its 3★ copy isn't offered either"
    assert "5 ستاره" in _refused(gemkaiju.buy_gem_kaiju, user)
    _kaiju(user, 5000, name="سیمرغ", star_level=4, is_active=False)
    _kaiju(user, 4000, name="بهرام", rarity="legendary", is_active=False)   # another rarity = another kaiju
    _kaiju(user, 6000, name="زبرجد", element="crystal", rarity="rare", star_level=5, is_active=False)
    seen = set()
    for i in range(40):
        with mock.patch.object(gemkaiju, "_today", lambda: day + datetime.timedelta(days=i)):
            o = gemkaiju.gem_offer(user)
            assert gemkaiju.gem_offer(user) == o, "stable through the day"
            seen.add((o["name"], o["rarity"]))
            assert o["price"] == gemkaiju.GEM_PRICE[o["rarity"]]
    assert seen == {("سیمرغ", "mythic"), ("بهرام", "legendary")}, seen
    assert gemkaiju.ancient_offer(user)["maxed"]
    assert best.id and copy.id

    offer = gemkaiju.gem_offer(user)
    assert "عوض شده" in _refused(gemkaiju.buy_gem_kaiju, user, "0")
    user.refresh_from_db()
    assert user.diamonds == 5000
    # the confirmed kaiju reaches 5★ before the tap: refused, not swapped
    c = Creature.objects.get(owner=user, name=offer["name"], rarity=offer["rarity"], star_level__lt=5)
    Creature.objects.filter(id=c.id).update(star_level=5)
    assert "عوض شده" in _refused(gemkaiju.buy_gem_kaiju, user, offer["ref"])
    offer = gemkaiju.gem_offer(user)
    got = gemkaiju.buy_gem_kaiju(user, offer["ref"])
    assert (got["creature"].name, got["creature"].rarity) == (offer["name"], offer["rarity"])
    assert got["diamonds"] == 5000 - offer["price"]
    assert "قبلاً خریدی" in _refused(gemkaiju.buy_gem_kaiju, user, offer["ref"])


def main():
    checks = (check_auto, check_resign, check_take, check_changed_during_duel, check_owner_change,
              check_settle, check_gem_offer)
    for check in checks:
        with transaction.atomic():
            check()
            transaction.set_rollback(True)
        print("ok", check.__name__)
    assert not User.objects.filter(id__gte=BASE - 1, id__lt=BASE + 100_000).exists()
    print("guardian selftest passed")


if __name__ == "__main__":
    main()

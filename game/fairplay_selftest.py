"""The fair arena rules (game/fairplay.py + game/season.py): the 60% rule, free weak losses,
the newcomer shields, the smooth reset and the wins the season rewards need.

Run: python -m game.fairplay_selftest   (on a throwaway DB: everything runs in one
transaction that is rolled back, but a search may show real rows)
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

from bio_lab.models import (  # noqa: E402
    ActivityHour,
    AttackLog,
    Creature,
    SeasonResult,
    SeasonState,
    Team,
    User,
)
from game import arena, constants, fairplay, season  # noqa: E402
from game.creature import create_starter_creature, creature_power  # noqa: E402

BASE = 9400000000
CUP = 70_000          # a band no real row of the test DB sits in
_next = [BASE]


def _ago(**kw):
    return timezone.now() - datetime.timedelta(**kw)


def _day(days: int) -> str:
    return (timezone.localtime() - datetime.timedelta(days=days)).date().isoformat()


def _user(cup: int = CUP, age: int = 60, seen: int | None = 0, started=None, **kw) -> User:
    """`age` = days since sign-up; `seen` = days since the last bot day (None = never)."""
    _next[0] += 1
    user = User.objects.create(id=_next[0], lab_name=f"آز{_next[0]}", cup=cup, coins=1000, dna_fragments=100,
                               last_active_day="" if seen is None else _day(seen), started_at=started, **kw)
    User.objects.filter(id=user.id).update(created_at=_ago(days=age))
    user.refresh_from_db()
    return user


def _kaiju(user, power: int, active: bool = True, element: str = "fire") -> Creature:
    """A kaiju whose card power is exactly `power` (no gear, no research)."""
    c = Creature(owner=user, name="بهرام", element=element, rarity="mythic", star_level=1, is_active=active,
                 base_hp=0, base_atk=0, base_def=0, base_spd=0)
    c.base_def = power // 2
    assert creature_power(c, []) in (power, power - 1), (power, creature_power(c, []))
    if creature_power(c, []) != power:   # an odd number: hp adds 0.45 a point
        c.base_def -= 1
        for hp in range(1, 12):
            c.base_hp = hp
            if creature_power(c, []) == power:
                break
    c.save()
    assert creature_power(c, []) == power
    return c


def _player(power: int, **kw) -> User:
    user = _user(**kw)
    _kaiju(user, power)
    return user


def _opp(target: User) -> dict:
    return {"is_fake": False, "user": target, "label": "حریف", "cup": target.cup, "power": 1, "loot_pool": 0}


def _bot(power: int, cup: int = CUP) -> dict:
    return {"is_fake": True, "user": None, "label": "ربات", "cup": cup, "power": power, "element": "fire", "loot_pool": 10}


def _blocked(attacker: User, target: User, **kw) -> bool:
    try:
        with transaction.atomic():
            arena.attack(attacker, _opp(target), **kw)
            transaction.set_rollback(True)
    except arena.OpponentUnavailableError:
        return True
    return False


def _found(attacker: User, n: int = 12) -> set:
    """Who the search can bring (None = a bot)."""
    out = set()
    for _ in range(n):
        opp = arena.find_opponent(attacker)
        out.add(opp["user"].id if opp["user"] else None)
    return out


def _clear():
    """Every test starts alone in its cup band."""
    User.objects.filter(id__gt=BASE, id__lt=BASE + 100_000).update(is_banned=True)


def check_reset():
    want = {0: 0, 500: 500, 1000: 1000, 1001: 1001, 2000: 1600, 3000: 2200, 3999: 2799, 4000: 2800, 5000: 3400}
    assert {c: season.reset_cup(c) for c in want} == want
    for cup in range(0, 9000):
        assert season.reset_cup(cup) <= cup and season.reset_cup(cup) <= season.reset_cup(cup + 1)


def check_ratio():
    assert [fairplay.min_power(p) for p in (0, 1, 5000, 10000, 12345)] == [0, 1, 3000, 6000, 7407]
    _clear()
    me = _player(5000)
    weak, fair, strong = _player(2999), _player(3000), _player(11000)
    assert _found(me, 40) == {fair.id, strong.id}
    assert _blocked(me, weak) and not _blocked(me, fair) and not _blocked(me, strong)
    # the weak one may raid the strong one
    assert not _blocked(weak, me)


def check_whole_account():
    _clear()
    me = _user()
    weak_c, strong_c = _kaiju(me, 1000, active=True), _kaiju(me, 10000, active=False)
    Team.objects.create(owner=me, slot1=weak_c, slot2=strong_c)
    small = _player(1200)
    assert _found(me) == {None}, "a weak fighter must not open weak targets"
    assert _blocked(me, small)
    # «تعویض» after a search changes nothing
    Creature.objects.filter(id=weak_c.id).update(is_active=False)
    Creature.objects.filter(id=strong_c.id).update(is_active=True)
    assert _blocked(me, small)
    # the defender side is the whole account too: a weak active kaiju doesn't hide a strong one
    big = _player(1000)
    _kaiju(big, 9000, active=False)
    assert _found(me) == {big.id} and not _blocked(me, big)


def check_saved_power():
    _clear()
    me = _player(5000)
    # a saved number that is too high: counted for real, dropped, and the copy is fixed
    weak = _player(1000)
    User.objects.filter(id=weak.id).update(best_power=9999, best_power_at=timezone.now())
    with mock.patch.object(arena.connection, "in_atomic_block", False):   # (this test runs inside one)
        assert _found(me, 2) == {None}
    weak.refresh_from_db()
    assert weak.best_power == 1000
    # …but not from inside someone else's transaction (other rows stay unlocked)
    User.objects.filter(id=weak.id).update(best_power=9999)
    assert _found(me, 2) == {None}
    weak.refresh_from_db()
    assert weak.best_power == 9999
    # a saved number that is too low keeps a target out until the refresh brings it up to date
    User.objects.filter(id=weak.id).update(is_banned=True)
    grown = _player(8000)
    User.objects.filter(id=grown.id).update(best_power=100, best_power_at=_ago(days=1))
    assert _found(me, 2) == {None}
    while fairplay.refresh_some(seconds=60, limit=500):
        pass
    grown.refresh_from_db()
    assert grown.best_power == 8000 and _found(me, 2) == {grown.id}
    # many weak ones: the search stops counting and brings a bot
    _clear()
    for _ in range(arena.MAX_POWER_CHECKS + 5):
        _player(100)
    me = _player(5000)
    with mock.patch.object(fairplay, "fair_target", wraps=fairplay.fair_target) as spy:
        assert arena.find_opponent(me)["is_fake"]
    assert spy.call_count == arena.MAX_POWER_CHECKS
    # …and a fair one hidden behind 8 nearer weak ones is still found
    _clear()
    for _ in range(8):
        _player(100)
    far = _player(5000, cup=CUP + 300)
    assert _found(me, 6) == {far.id}


def check_idle():
    _clear()
    me = _player(10000)
    idle = _player(100, seen=20)
    never = _player(100, seen=None)
    edge = _player(100, seen=14)
    app = _player(100, seen=20)            # plays only in the Mini App
    old_app = _player(100, seen=20)
    back = _player(100, age=60, seen=20, started=_ago(days=10))   # really started 10 days ago
    ActivityHour.objects.create(user_id=app.id, day=_day(1), hour=3, private=True)
    ActivityHour.objects.create(user_id=old_app.id, day=_day(15), hour=3, private=True)
    users = [idle, never, edge, app, old_app, back]
    want = {idle.id, never.id, old_app.id}
    sql = set(User.objects.filter(fairplay.idle_q(), id__in=[u.id for u in users]).values_list("id", flat=True))
    assert sql == want == {u.id for u in users if fairplay.is_idle(u)}
    assert _found(me, 60) == want
    assert not _blocked(me, idle) and _blocked(me, app) and _blocked(me, edge)


def check_newcomer():
    _clear()
    old_row = _user(age=40)                 # wrote in a group 40 days ago, starts the game now
    create_starter_creature(old_row)
    old_row.refresh_from_db()
    left = fairplay.newcomer_left(old_row)
    assert abs(left - 3 * 86400) < 60
    assert abs(arena.group_shield_remaining_seconds(old_row) - 3 * 86400) < 60
    assert arena.is_arena_protected(old_row) and not arena.is_shielded(old_row)
    # a second «starter» (a player who somehow has no active kaiju) doesn't start it again
    User.objects.filter(id=old_row.id).update(started_at=None, group_shield_until=None)
    old_row.refresh_from_db()
    create_starter_creature(old_row)
    old_row.refresh_from_db()
    assert old_row.started_at is None and old_row.group_shield_until is None

    raider = _player(100)                   # weak on purpose: the 60% rule lets them try anyone
    legacy_new = _player(5000, age=2)       # an account from before started_at existed
    legacy_old = _player(5000, age=4)
    starter = _player(5000, age=40, started=_ago(days=2))
    done = _player(5000, age=40, started=_ago(days=4))
    users = [legacy_new, legacy_old, starter, done]
    settled = set(User.objects.filter(fairplay.settled_q(), id__in=[u.id for u in users]).values_list("id", flat=True))
    assert settled == {legacy_old.id, done.id} == {u.id for u in users if not fairplay.newcomer_left(u)}
    assert _found(raider, 40) & {u.id for u in users} == settled
    assert _blocked(raider, starter) and _blocked(raider, legacy_new) and not _blocked(raider, done)
    assert _blocked(raider, starter, revenge=True)

    # the newcomer's own opponents: bots only, and fighting doesn't touch the shield
    assert _found(starter, 10) == {None}
    assert _blocked(starter, done)          # a hand-made / old card
    assert not _blocked(starter, done, revenge=True)
    before = fairplay.newcomer_left(starter)
    assert arena.attack(starter, _bot(10))["won"]
    starter.refresh_from_db()
    assert starter.shield_until is None and before - fairplay.newcomer_left(starter) < 60
    text = arena.arena_shield_status_text(starter, html=False)
    assert text == "1 روز" or text.startswith("23 ساعت و "), text
    assert [arena._fmt_shield_remaining(h * 3600) for h in (72, 71, 23)] == ["3 روز", "2 روز و 23 ساعت", "23 ساعت و 0 دقیقه"]

    # a bought shield starts after the newcomer shield
    User.objects.filter(id=starter.id).update(diamonds=10_000)
    tier = next(iter(constants.SHIELD_SHOP_TIERS))
    hours = constants.SHIELD_SHOP_TIERS[tier]["hours"]
    got = arena.buy_shield(starter, tier)["remaining"]
    assert abs(got - (before + hours * 3600)) < 60
    User.objects.filter(id=done.id).update(diamonds=10_000)
    assert abs(arena.buy_shield(done, tier)["remaining"] - hours * 3600) < 60


def check_weak_loss():
    _clear()
    me = _user()
    c = _kaiju(me, 2999)
    _kaiju(me, 5000, active=False)
    Team.objects.create(owner=me, slot1=c)
    # a bot: lost, nothing moves
    res = arena.attack(me, _bot(12000))
    me.refresh_from_db()
    assert (res["won"], res["cup_delta"], res["weak_loss"], me.cup) == (False, 0, True, CUP)
    # a real player: their cup doesn't rise either, and they still get the short shield
    foe = _player(9000)
    res = arena.attack(me, _opp(foe))
    foe.refresh_from_db()
    assert (res["cup_delta"], res["defense"]["cup_change"], foe.cup) == (0, 0, CUP)
    assert arena.is_shielded(foe)
    assert AttackLog.objects.filter(attacker=me, cup_delta=0, attacker_won=False).count() == 2
    # a WIN with a weak fighter pays as before
    res = arena.attack(me, _bot(10))
    assert res["won"] and res["cup_delta"] > 0 and not res["weak_loss"]
    # exactly 60%: a normal loss
    for power, weak in ((2999, True), (3000, False), (5000, False)):
        c.delete()
        c = _kaiju(me, power)
        Team.objects.filter(owner=me).update(slot1=c)
        me.refresh_from_db()
        res = arena.attack(me, _bot(12000))
        assert (res["cup_delta"] == 0) == weak == res["weak_loss"], power
        # the card says the same as the fight
        me.refresh_from_db()
        assert (arena.cup_delta(me, CUP, False, power) == 0) == weak
    # «سرم خشم» counts: the fight was really fought with that power
    c.delete()
    c = _kaiju(me, 2999)
    Team.objects.filter(owner=me).update(slot1=c)
    with mock.patch("game.serums.take", lambda user, kind: 1.15 if user and kind == "rage" else 1.0):
        res = arena.attack(me, _bot(12000))
    assert not res["won"] and res["cup_delta"] < 0 and not res["weak_loss"]
    # a fresh count, never the saved copy
    User.objects.filter(id=me.id).update(best_power=1)
    assert arena.attack(User.objects.get(id=me.id), _bot(12000))["weak_loss"]


def check_revenge():
    _clear()
    me, weak = _player(10000), _player(100)
    assert _blocked(me, weak) and not _blocked(me, weak, revenge=True)


def check_season():
    key = constants.SEASON_REWARD_WINS_FROM
    start = timezone.make_aware(datetime.datetime.combine(datetime.date.fromisoformat(key), datetime.time.min),
                                timezone.get_current_timezone())
    end = start + datetime.timedelta(days=season.SEASON_DAYS)
    assert season.season_key(start) == key and season.season_key(start - datetime.timedelta(seconds=1)) < key
    assert season.needs_wins(key) and season.needs_wins("2026-12-21") and not season.needs_wins("2026-11-23")

    def wins(user, n, at, **kw):
        fields = {"attacker_won": True, "is_fake_defender": True, "defender_label": "ربات", **kw}
        logs = AttackLog.objects.bulk_create([AttackLog(attacker=user, **fields) for _ in range(n)])
        AttackLog.objects.filter(id__in=[x.id for x in logs]).update(created_at=at)

    def close(closing: str, now_key: str) -> dict:
        User.objects.exclude(id__gt=BASE).update(cup=0)   # (rolled back) only the test players finish
        users = {
            "ten": _user(cup=5000), "nine": _user(cup=4000), "outside": _user(cup=3000), "lost": _user(cup=2000),
            "group": _user(cup=1500), "low": _user(cup=500),
        }
        inside = start + datetime.timedelta(days=3)
        wins(users["ten"], 9, inside)
        wins(users["ten"], 1, end - datetime.timedelta(seconds=1))
        wins(users["low"], 10, start)
        wins(users["nine"], 9, inside)
        wins(users["outside"], 9, inside)
        wins(users["outside"], 5, start - datetime.timedelta(seconds=1))
        wins(users["outside"], 5, end)
        wins(users["lost"], 20, inside, attacker_won=False)
        wins(users["group"], 20, inside, from_group=True)
        SeasonState.objects.update_or_create(id=1, defaults={"last_closed_season": closing})
        with mock.patch.object(season, "season_key", lambda when=None: now_key):
            assert season._close_cups() == closing
            assert season._close_cups() is None
        paid = {}
        for name, before in users.items():
            after = User.objects.get(id=before.id)
            paid[name] = after.diamonds > before.diamonds
            assert (after.coins > before.coins) == paid[name]
            assert after.cup == season.reset_cup(before.cup)
            row = SeasonResult.objects.get(week_key=closing, user=after)
            assert (row.cup_before, row.cup_after) == (before.cup, after.cup)
        ranks = list(SeasonResult.objects.filter(week_key=closing, user_id__in=[u.id for u in users.values()])
                     .order_by("rank").values_list("user_id", flat=True))
        assert ranks == [u.id for u in users.values()]   # no wins: still ranked and reset like everyone
        return paid

    with transaction.atomic():
        paid = close(key, "2026-12-21")
        assert paid == {"ten": True, "low": True, "nine": False, "outside": False, "lost": False, "group": False}
        transaction.set_rollback(True)
    with transaction.atomic():   # the season players started under the old rule keeps it
        assert all(close("2026-11-23", key).values())
        transaction.set_rollback(True)

    me = _user()
    with mock.patch.object(season, "season_key", lambda when=None: "2026-11-23"):
        assert season.arena_wins(me) is None
    with mock.patch.object(season, "season_key", lambda when=None: key):
        assert season.arena_wins(me) == 0
        wins(me, 4, start)
        wins(me, 3, end)
        assert season.arena_wins(me) == 4
        wins(me, 30, start)
        assert season.arena_wins(me) == constants.SEASON_REWARD_MIN_WINS


def main():
    checks = (check_reset, check_ratio, check_whole_account, check_saved_power, check_idle, check_newcomer,
              check_weak_loss, check_revenge, check_season)
    for check in checks:
        with transaction.atomic():
            check()
            transaction.set_rollback(True)
        print("ok", check.__name__)
    assert not User.objects.filter(id__gt=BASE, id__lt=BASE + 100_000).exists()
    print("fairplay selftest passed")


if __name__ == "__main__":
    main()

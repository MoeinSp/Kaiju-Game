"""«فال هیولا»: once a day across every group, paid by the strongest kaiju, and every line
fits its prize kind.

Run: python -m game.fortune_selftest
Deletes the users it creates.
"""

from __future__ import annotations

import datetime
import os
import re
from unittest import mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from django.utils import timezone  # noqa: E402

from bio_lab.models import (  # noqa: E402
    Creature,
    DailyActionLog,
    DailyForgeMatGain,
    DailyResourceGain,
    Equipment,
    ForgeMaterials,
    SpeedupCard,
    User,
)
from game import constants, fortune, keywords  # noqa: E402
from game.creature import GameError, creature_power  # noqa: E402
from game.energy import get_max_energy  # noqa: E402
from game.fortune_texts import TEXTS, lines_for  # noqa: E402

UID = 9300000001


def _wipe():
    User.objects.filter(id=UID).delete()


def _user(days_old: int = 30, energy: int = 0) -> User:
    _wipe()
    user = User.objects.create(
        id=UID, first_name="فال", lab_name="فال", coins=1000, dna_fragments=50, diamonds=10,
        energy=energy, energy_updated_at=timezone.now(),
    )
    User.objects.filter(id=UID).update(created_at=timezone.now() - datetime.timedelta(days=days_old))
    user.refresh_from_db()
    return user


def _kaiju(user, name="بهرام", element="electric", **kw) -> Creature:
    return Creature.objects.create(owner=user, name=name, element=element, **kw)


def _draw(user, kind=None, power=None):
    """draw() with the rolled kind and / or the strongest kaiju's power forced."""
    patches = []
    if kind:
        patches.append(mock.patch.object(fortune, "CHANCES", {kind: 1}))
    if power is not None:
        real = fortune._strongest
        patches.append(mock.patch.object(fortune, "_strongest", lambda u: (real(u)[0], power)))
    for p in patches:
        p.start()
    try:
        return fortune.draw(user)
    finally:
        for p in patches:
            p.stop()


def _check_tables():
    assert sum(fortune.CHANCES.values()) == 100
    assert set(fortune.CHANCES) == set(TEXTS)
    floors = [t.min_power for t in fortune.TIERS]
    assert floors == [0, 1_000, 2_500, 5_000, 8_000, 11_000, 12_500, 14_000, 15_500]
    for i, t in enumerate(fortune.TIERS):
        assert fortune.tier_for(t.min_power) is t
        if i:
            assert fortune.tier_for(t.min_power - 1) is fortune.TIERS[i - 1]
            before = fortune.TIERS[i - 1]
            for field in ("coins", "dna", "dust", "diamonds", "golden"):
                a, b = getattr(before, field), getattr(t, field)
                assert b[0] > a[0] and b[1] > a[1], (field, t.min_power)
            assert t.energy > before.energy
            assert t.cards[0] * t.cards[1] >= before.cards[0] * before.cards[1]
        assert t.cards[1] in constants.SPEEDUP_MINUTES
        for field in ("coins", "dna", "dust", "diamonds"):
            lo, hi = getattr(t, field)
            for pick, want in ((0, lo), (-1, hi)):   # both ends can come out, nothing outside can
                with mock.patch("random.randrange", lambda a, b, s=1, pick=pick: range(a, b, s)[pick]):
                    assert fortune._between((lo, hi)) == want, (field, lo, hi)
    assert fortune.tier_for(15_960) is fortune.TIERS[-1] and fortune.tier_for(99_999) is fortune.TIERS[-1]


def _check_texts():
    elements = set(constants.SPECIES.values())
    seen = set()
    for kind, lines in TEXTS.items():
        for line in lines:
            text, only = line if isinstance(line, tuple) else (line, None)
            assert only is None or only in elements, (kind, only)
            assert text.count("{k}") == 1 and text.count("{") == 1, text
            assert text not in seen, text
            seen.add(text)
            assert not re.search(r"[۰-۹٠-٩<>&A-Za-z]", text.replace("{k}", "")), text
            assert not re.search(r"[\U0001F000-\U0001FAFF☀-➿]", text), text
            assert "یه کارت سرعت" not in text   # up to 6 cards
        for element in elements:
            assert len(lines_for(kind, element)) >= 8, (kind, element)
    assert any("ته دریا" in t for t in lines_for("coins", "water"))
    assert not any("ته دریا" in t for t in lines_for("coins", "fire"))
    return len(seen)


def _check_grants():
    for tier in fortune.TIERS:
        for kind in fortune.CHANCES:
            user = _user()
            _kaiju(user)
            res = _draw(user, kind, tier.min_power)
            assert res["ok"] and res["kind"] == kind and res["power"] == tier.min_power, (kind, tier)
            assert res["text"] in lines_for(kind, "electric")
            prize = res["prize"]
            fresh = User.objects.get(id=UID)
            got = {
                "coins": fresh.coins - 1000, "dna": fresh.dna_fragments - 50, "diamonds": fresh.diamonds - 10,
                "energy": fresh.energy,
                "dust": ForgeMaterials.objects.filter(user=user).values_list("metal_dust", flat=True).first() or 0,
            }
            card = SpeedupCard.objects.filter(owner=user).first()
            want = dict.fromkeys(got, 0)
            if kind == "golden":
                assert (prize["coins"], prize["diamonds"]) == tier.golden
            elif kind == "energy":
                assert prize["energy"] == tier.energy
            elif kind == "speedup":
                assert (card.count, card.minutes) == tier.cards == (prize["cards"], prize["minutes"])
            else:
                lo, hi = getattr(tier, kind)
                assert lo <= prize[kind] <= hi
            want.update({k: v for k, v in prize.items() if k in want})
            assert got == want, (kind, got, want)
            assert (card is None) == (kind != "speedup")
            # everything paid in gold / DNA / gems / dust is in the ledger, under this source
            row = DailyResourceGain.objects.filter(user=user).first()
            paid = (want["coins"], want["dna"], want["diamonds"])
            assert ((row.coins, row.dna, row.diamonds) if row else (0, 0, 0)) == paid
            assert row is None or row.source == fortune.ACTION
            mat = DailyForgeMatGain.objects.filter(user=user).first()
            assert (mat.metal_dust if mat else 0) == want["dust"]


def _check_daily_limit():
    user = _user()
    _kaiju(user)
    assert _draw(user, "coins")["ok"]
    coins = User.objects.get(id=UID).coins
    stale = User.objects.get(id=UID)
    again = _draw(stale, "coins")
    assert again["ok"] is False and 0 < again["wait"] <= 86_400
    assert User.objects.get(id=UID).coins == coins
    assert DailyActionLog.objects.get(user=user, action=fortune.ACTION).count == 1

    today = timezone.localtime()
    late = today.replace(hour=23, minute=58, second=0, microsecond=0)
    with mock.patch("django.utils.timezone.now", return_value=late):
        assert fortune.seconds_until_next() == 120
        assert _draw(user, "coins")["ok"] is False
    with mock.patch("django.utils.timezone.now", return_value=late + datetime.timedelta(minutes=3)):
        assert _draw(user, "coins")["ok"], "a new Tehran day opens a new fortune"

    # a failure while paying uses nothing up
    user = _user()
    _kaiju(user)
    with mock.patch.object(fortune, "_grant", side_effect=RuntimeError):
        try:
            _draw(user, "coins")
            raise AssertionError("the failure must come out")
        except RuntimeError:
            pass
    assert _draw(user, "coins")["ok"]

    # no kaiju yet: refused, but today's fortune is still there
    user = _user()
    try:
        fortune.draw(user)
        raise AssertionError("no kaiju, no fortune")
    except GameError:
        pass
    _kaiju(user)
    assert fortune.draw(user)["ok"]


def _check_strongest():
    user = _user()
    _kaiju(user, "رخش", is_active=True, base_hp=200, base_atk=40, base_def=40, base_spd=40)
    strong = _kaiju(user, "بهرام", is_active=False, base_hp=900, base_atk=200, base_def=200, base_spd=200,
                    custom_name="پهلوون")
    res = _draw(user, "coins")
    assert res["name"] == "پهلوون" and res["power"] == creature_power(strong, [])

    # gear counts: it makes the weaker kaiju the stronger one
    user = _user()
    plain = _kaiju(user, "رخش", base_hp=300, base_atk=60, base_def=60, base_spd=60)
    geared = _kaiju(user, "سیمرغ", "fire", is_active=False, base_hp=250, base_atk=50, base_def=50, base_spd=50)
    item = Equipment.objects.create(owner=user, slot="weapon", template_key="x", name="x", rarity="mythic",
                                    level=25, equipped_on=geared)
    assert creature_power(geared, []) < creature_power(plain, []) < creature_power(geared, [item])
    res = _draw(user, "coins")
    assert res["name"] == "سیمرغ" and res["power"] == creature_power(geared, [item])


def _check_swaps():
    """Full energy and young accounts get the tier's gold, with a gold line."""
    user = _user()
    _kaiju(user)
    top = get_max_energy(user)
    need = fortune.TIERS[0].energy
    for energy, want in ((top, "coins"), (top - need + 1, "coins"), (top - need, "energy")):
        user = _user(energy=energy)
        _kaiju(user)
        res = _draw(user, "energy", 0)
        assert res["kind"] == want, (energy, res)
        assert res["text"] in lines_for(want, "electric")
        fresh = User.objects.get(id=UID)
        assert (fresh.energy == top and fresh.coins == 1000) if want == "energy" else fresh.coins > 1000
    for days, kinds in ((6, ("coins", "coins")), (8, ("diamonds", "golden"))):
        for rolled, want in zip(("diamonds", "golden"), kinds):
            user = _user(days_old=days)
            _kaiju(user)
            res = _draw(user, rolled, 16_000)
            assert res["kind"] == want, (days, rolled, res)
            if want == "coins":
                assert User.objects.get(id=UID).diamonds == 10
                assert 400_000 <= res["prize"]["coins"] <= 750_000


def main():
    try:
        assert keywords.match("فال هیولا") == keywords.match("فال‌ هيولا؟") == keywords.match("فال کایجو") == "fortune"
        assert keywords.match("فال") is None and keywords.match("فال هیولا بگیر") is None
        assert keywords.SECTION_OF["fortune"] == "economy"
        assert constants.ENERGY_CAPS[fortune.ACTION] == 1
        _check_tables()
        lines = _check_texts()
        _check_grants()
        _check_daily_limit()
        _check_strongest()
        _check_swaps()
        print(f"fortune selftest: OK ({len(fortune.TIERS)} tiers x {len(fortune.CHANCES)} kinds, {lines} lines)")
    finally:
        _wipe()


if __name__ == "__main__":
    main()

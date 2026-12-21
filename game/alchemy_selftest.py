"""Smoke tests for «کیمیاگری» (game/alchemy.py).

Run: python -m game.alchemy_selftest
"""

from __future__ import annotations

import os
import random

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from django.db import transaction  # noqa: E402

from bio_lab.models import Creature, Equipment, User  # noqa: E402
from game import alchemy as alch  # noqa: E402
from game import alchemy_buffs  # noqa: E402
from game.creature import GameError  # noqa: E402

A = 9210001001


def _wipe():
    User.objects.filter(id=A).delete()


def _user():
    return User.objects.create(
        id=A, first_name="کیمیا", lab_name="لاب کیمیا",
        coins=100_000, dna_fragments=5_000_000, diamonds=50,
    )


def _kaiju(user, *, rarity="mythic", star=1, level=20, active=False, element="fire"):
    return Creature.objects.create(
        owner=user, name="بهرام", element=element, rarity=rarity,
        star_level=star, level=level, is_active=active,
        base_hp=100, base_atk=40, base_def=30, base_spd=20,
    )


def _gear(user, *, rarity="mythic", level=5):
    return Equipment.objects.create(
        owner=user, slot="weapon", template_key="t", name="تیغ تست",
        rarity=rarity, level=level,
    )


def main():
    _wipe()
    prev_enabled = alch.ALCHEMY_ENABLED
    alch.ALCHEMY_ENABLED = True
    try:
        u = _user()
        assert alch.TICKET_SIZES == (2, 4, 6)
        assert alch.TICKET_SCORE_CAP[2] == 60
        assert alch.TICKET_SCORE_CAP[4] == 80
        assert alch.TICKET_SCORE_CAP[6] == 100
        assert alch.dna_cost_for(2) == 1_500
        assert alch.dna_cost_for(4) == 6_000
        assert alch.dna_cost_for(6) == 18_000

        # ticket grant clamps
        assert alch.grant_tickets(u, 2, 100) == alch.TICKET_CAP[2]
        u.refresh_from_db()
        assert u.alchemy_ticket_2 == alch.TICKET_CAP[2]
        assert alch.grant_tickets(u, 2, 5) == 0

        # one strong piece no longer fills the top ticket alone
        from game import constants as _c

        god = type("C", (), {
            "rarity": "mythic", "star_level": 5, "level": 140, "element": "crystal",
        })()
        god_raw = alch._creature_raw(god, power=float(_c.PREMIUM_MAX_POWER))
        assert god_raw >= 25
        solo = alch.normalize_score(god_raw, 6)
        assert 60 <= solo < 95, solo   # one god crystal kaiju is a big step, not the whole bar

        fire_god = type("C", (), {
            "rarity": "mythic", "star_level": 5, "level": 140, "element": "fire",
        })()
        fire_raw = alch._creature_raw(fire_god, power=float(_c.MAX_KAIJU_POWER))
        assert 40 <= alch.normalize_score(fire_raw, 6) < solo

        # full-table odds at fill=1 for size 6
        loot = alch.loot_preview(6, 100.0, fill=1.0)
        assert abs(loot["unit_chance_pct"] - 70) <= 1
        assert abs(loot["mats_chance_pct"] - 15) <= 1
        assert abs(loot["buff_chance_pct"] - 10) <= 1
        assert abs(loot["diamonds_chance_pct"] - 5) <= 1

        # size 4 / 2 have unit tips
        assert "افسانه" in alch.loot_preview(4, 80.0, 1.0)["unit_tip"]
        assert "حماسی" in alch.loot_preview(2, 60.0, 1.0)["unit_tip"]

        # perform: DNA + ticket, always one reward line
        commons = [_kaiju(u, rarity="common", star=1, level=1) for _ in range(2)]
        User.objects.filter(pk=u.pk).update(alchemy_ticket_2=1, dna_fragments=5_000_000)
        u.refresh_from_db()
        dna_before = u.dna_fragments
        picks = [{"kind": "creature", "id": c.id} for c in commons]
        with transaction.atomic():
            result = alch.perform(u, 2, picks)
        reward = result["reward"]
        assert reward["text"]
        assert result["dna_cost"] == 1_500
        assert Creature.objects.filter(id__in=[c.id for c in commons]).count() == 0
        u.refresh_from_db()
        assert u.alchemy_ticket_2 == 0
        assert u.dna_fragments == dna_before - 1_500

        # gear burn on size 4
        User.objects.filter(pk=u.pk).update(alchemy_ticket_4=1, dna_fragments=5_000_000)
        u.refresh_from_db()
        gears = [_gear(u, rarity="epic", level=3) for _ in range(4)]
        with transaction.atomic():
            alch.perform(u, 4, [{"kind": "equipment", "id": g.id} for g in gears])
        assert Equipment.objects.filter(id__in=[g.id for g in gears]).count() == 0

        # active rejected
        User.objects.filter(pk=u.pk).update(alchemy_ticket_2=1)
        u.refresh_from_db()
        active = _kaiju(u, active=True)
        filler = _kaiju(u)
        try:
            alch.preview(u, 2, [
                {"kind": "creature", "id": active.id},
                {"kind": "creature", "id": filler.id},
            ])
            raise AssertionError("active should fail")
        except GameError:
            pass

        # buffs
        alchemy_buffs.grant(u, "mine_prod", hours=24)
        assert alchemy_buffs.mult(u, "mine_prod") == 1.5

        # seeded unit rolls stay valid
        random.seed(11)
        for size in alch.TICKET_SIZES:
            for _ in range(20):
                kind = alch._pick_weighted(alch._blend_tables(size, 1.0))
                assert kind in (
                    "unit_mythic", "unit_legend", "unit_epic", "unit_weak",
                    "mats", "buff", "diamonds",
                )

        print("alchemy_selftest OK")
    finally:
        alch.ALCHEMY_ENABLED = prev_enabled
        _wipe()


if __name__ == "__main__":
    main()

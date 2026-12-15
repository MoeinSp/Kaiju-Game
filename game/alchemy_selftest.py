"""Smoke tests for «کیمیاگری» (game/alchemy.py).

Run: python -m game.alchemy_selftest
"""

from __future__ import annotations

import os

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
        coins=100_000, dna_fragments=500_000, diamonds=50,
    )


def _kaiju(user, *, rarity="mythic", star=1, level=20, active=False):
    return Creature.objects.create(
        owner=user, name="بهرام", element="fire", rarity=rarity,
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
    try:
        u = _user()
        assert alch.TICKET_SCORE_CAP[3] == 55
        assert alch.TICKET_SCORE_CAP[10] == 100

        # ticket grant clamps
        assert alch.grant_tickets(u, 3, 100) == alch.TICKET_CAP[3]
        u.refresh_from_db()
        assert u.alchemy_ticket_3 == alch.TICKET_CAP[3]
        assert alch.grant_tickets(u, 3, 5) == 0

        # DNA cost grows with score and ticket size
        c20 = alch.dna_cost(20, 3)
        c80 = alch.dna_cost(80, 3)
        c80_10 = alch.dna_cost(80, 10)
        assert c80 > c20 > 200
        assert c80_10 > c80

        # 10 mythics → soft guarantee SS floor
        mythics = [_kaiju(u, rarity="mythic", star=3, level=30) for _ in range(10)]
        inputs = [alch.score_creature(c) for c in mythics]
        assert alch.guarantee_floor(inputs) == "SS"
        raw = sum(i.raw_score for i in inputs)
        score = alch.normalize_score(raw, 10)
        assert score >= 85
        assert alch.effective_band(score, inputs) == "SS"

        # 3 commons → low score, no high guarantee
        commons = [_kaiju(u, rarity="common", star=1, level=1) for _ in range(3)]
        low = [alch.score_creature(c) for c in commons]
        assert alch.guarantee_floor(low) is None
        assert alch.normalize_score(sum(i.raw_score for i in low), 3) < 40

        # perform burns + grants
        alch.grant_tickets(u, 3, 1)  # already at cap — force one via update
        User.objects.filter(pk=u.pk).update(alchemy_ticket_3=1, dna_fragments=500_000)
        u.refresh_from_db()
        picks = [{"kind": "creature", "id": c.id} for c in commons]
        # need inactive free — commons already inactive
        with transaction.atomic():
            result = alch.perform(u, 3, picks)
        assert result["score"] >= 0
        assert result["reward"]["text"]
        assert Creature.objects.filter(id__in=[c.id for c in commons]).count() == 0
        u.refresh_from_db()
        assert u.alchemy_ticket_3 == 0

        # gear burn
        User.objects.filter(pk=u.pk).update(alchemy_ticket_3=1, dna_fragments=500_000)
        u.refresh_from_db()
        gears = [_gear(u, rarity="epic", level=3) for _ in range(3)]
        with transaction.atomic():
            alch.perform(u, 3, [{"kind": "equipment", "id": g.id} for g in gears])
        assert Equipment.objects.filter(id__in=[g.id for g in gears]).count() == 0

        # active creature rejected
        User.objects.filter(pk=u.pk).update(alchemy_ticket_3=1)
        u.refresh_from_db()
        active = _kaiju(u, active=True)
        filler = [_kaiju(u) for _ in range(2)]
        try:
            alch.preview(u, 3, [
                {"kind": "creature", "id": active.id},
                {"kind": "creature", "id": filler[0].id},
                {"kind": "creature", "id": filler[1].id},
            ])
            raise AssertionError("active should fail")
        except GameError:
            pass

        # buffs
        alchemy_buffs.grant(u, "mine_prod")
        assert alchemy_buffs.mult(u, "mine_prod") == 1.5
        alchemy_buffs.grant(u, "free_hunt")
        assert alchemy_buffs.consume_charge(u, "free_hunt") is True
        assert alchemy_buffs.consume_charge(u, "free_hunt") is False

        print("alchemy_selftest OK")
    finally:
        _wipe()


if __name__ == "__main__":
    main()

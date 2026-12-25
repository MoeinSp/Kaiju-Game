"""«گردونه‌ی اسکین»: an exclusive skin by spinning, and it always comes in the end (owner, 2026-12-23).

A circle of eight places: the skin itself and seven side prizes, the same for every skin. A spin takes
one place; what came out is gone, so nothing comes twice, the skin gets likelier every time and the
eighth spin IS the skin. The circle is kept for good: a player may stop and go on another day.

Every spin is paid in diamonds (owner, 2026-12-25; Tomans from a wallet before that, `SkinWheel.paid`).
No side prize gives diamonds back. All prizes and prices are shown before the first spin, and that the
skin is certain by the eighth; the odds are not written anywhere (owner, 2026-12-23). Side prizes give
no power that can't be earned.
"""
from __future__ import annotations

import random

from django.db import transaction
from django.db.models import Count, F, Q, Sum

from bio_lab.models import SkinAlbum, SkinUnlock, SkinWheel, User
from bio_lab.repository import lock_row
from game import constants, skin_sales, skins
from game.creature import GameError

PRICES = constants.SKIN_SPIN_PRICES
# the skin's chance, in percent, on the first … eighth spin: rare early, so exclusives stay rare now that
# diamonds pay for them (owner, 2026-12-25); three of four circles run to the last spin
SKIN_CHANCES = (0.3, 0.5, 1, 1.5, 3, 6, 15, 100)
SKIN = 0                 # the skin's place in the circle (the top)
ALL_OWNED = 40           # shards for the regular skin of a player who has all of this kaiju's
# (icon, amount, unit, full text, what itemshop.grant_contents gives | None = this module's own)
CELLS = (
    ("mask", "خود", "اسکین", "خود اسکین انحصاری", None),
    ("chest", "1", "جعبه‌ی جادویی", "1 جعبه‌ی جادویی", {"type": "chest", "tier": "magical", "count": 1}),
    ("skin_shard", "40", "تکه اسکین", "40 تکه‌ی اسکین", {"shards": 40}),
    ("chest", "2", "جعبه‌ی امگا", "2 جعبه‌ی امگا", {"type": "chest", "tier": "mega", "count": 2}),
    ("spark", "یه", "اسکین معمولی", "یه اسکین معمولی برای همین هیولا", None),
    ("spark", "یه", "اسکین به انتخاب خودت", "یه اسکین معمولی این هیولا به انتخاب خودت", None),
    ("chest", "1", "جعبه‌ی طلایی", "1 جعبه‌ی طلایی", {"type": "chest", "tier": "golden", "count": 1}),
    ("bolt", "5", "کارت سرعت", "5 کارت سرعت 24 ساعته", {"type": "speedup", "minutes": 1440, "count": 5}),
)
REGULAR = 4
PICK = 5
CHESTS = (1, 3, 6)
# pictures of the places: static/img/summon_<name>.webp, drawn by design/summon_wheel.html
ART = ("skin", "chest_magic", "shard1", "chest", "regular", "pick", "chest_gold", "speed")
# the regular skin: one the player lacks, easier styles likelier (the capsule's own weights)


def chance(n: int) -> float:
    """The skin's chance, in percent, on the spin after `n` spins."""
    return SKIN_CHANCES[n]


def _weights(left: list[int]) -> list[float]:
    """The skin's chance for this spin; the side prizes still in the circle share the rest evenly."""
    skin = chance(len(CELLS) - len(left))
    return [skin if i == SKIN else (100 - skin) / (len(left) - 1) for i in left]


def _missing(user: User, key: str) -> dict[str, float]:
    """{regular skin of this kaiju the player lacks: weight}. The maxed kaiju's free one is not given away."""
    from game.skin_capsule import BASE

    catalog = skins.base_keys(skins.CATALOGS[skins.slug_of(key)])
    owned = set(SkinUnlock.objects.filter(user=user, key__in=catalog).values_list("key", flat=True))
    return {k: BASE[t] for k in sorted(catalog) if (t := k.rsplit("_", 1)[-1]) in BASE and k not in owned}


def _open(key: str, row: SkinWheel | None) -> bool:
    """A circle somebody paid into stays open even while the sale is closed."""
    return key in skin_sales.state()["released"] or bool(row and row.won)


def _old_art(text: str, art: str) -> str:
    """The picture of a prize that came out while the circle still held other ones (before 2026-12-25)."""
    return "diamond3" if "الماس" in text else "shard1" if "تکه" in text else art


def _ref(row: SkinWheel) -> int:
    """How this circle's chests are told from those of a bought pack (their ref is a shop item)."""
    return -row.pk


def open_chests(user: User, key: str) -> list[dict]:
    from game import reward_chests

    row = SkinWheel.objects.filter(user=user, key=key).first()
    if row is None:
        raise GameError("جعبه‌ی باز نشده‌ای نداری.")
    return reward_chests.open_all(user, "offer", _ref(row))


def options(user: User, key: str) -> list[dict]:
    """What the prize «به انتخاب خودت» offers: the regular skins of this kaiju the player lacks, else shards."""
    catalog = skins.CATALOGS[skins.slug_of(key)]
    return [{"key": k, "name": catalog[k][0]} for k in _missing(user, key)] or [{"key": "", "name": f"{ALL_OWNED} تکه‌ی اسکین"}]


def _add_shards(user: User, n: int) -> str:
    album, _ = SkinAlbum.objects.select_for_update().get_or_create(user=user)
    album.shards = F("shards") + n
    album.save(update_fields=["shards"])
    return f"{n} تکه‌ی اسکین"


@transaction.atomic
def pick(user: User, key: str, choice: str) -> dict:
    """Take the chosen regular skin → {"regular": key | None, "text"}."""
    user = lock_row(user)
    row = SkinWheel.objects.select_for_update().filter(user=user, key=key, pick=True).first()
    if row is None:
        raise GameError("اسکینی برای انتخاب نداری.")
    if choice not in [o["key"] for o in options(user, key)]:
        raise GameError("این اسکین رو نمی‌شه انتخاب کرد؛ صفحه رو تازه کن.")
    if choice:
        SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=choice, paid=0)
        text = f"اسکین «{skins.CATALOGS[skins.slug_of(key)][choice][0]}»"
    else:
        text = _add_shards(user, ALL_OWNED)
    row.pick, row.won = False, [[c, p, text if c == PICK else t] for c, p, t in row.won]
    row.save()
    return {"regular": choice or None, "text": text}


def state(user: User, key: str) -> dict:
    slug = skin_sales.slug_of(key)
    row = SkinWheel.objects.filter(user=user, key=key).first() if slug else None
    owned = bool(slug) and SkinUnlock.objects.filter(user=user, key=key).exists()
    if not slug or not (owned or _open(key, row)):
        raise GameError("گردونه‌ی این اسکین الان باز نیست.")
    from game import reward_chests

    won = row.won if row else []
    n, regular = len(won), _missing(user, key)
    balance = User.objects.values_list("diamonds", flat=True).get(pk=user.pk)
    going = not owned and n < len(PRICES)
    gone = {w[0]: w[2] for w in won}
    cells = []
    for i, (icon, amount, unit, text, _gift) in enumerate(CELLS):
        art = ART[i]
        if i in gone and i != SKIN:
            text = gone[i]
            art = _old_art(text, art)
        elif i in (REGULAR, PICK) and not regular:
            icon, amount, unit, text = "skin_shard", str(ALL_OWNED), "تکه اسکین", f"{ALL_OWNED} تکه‌ی اسکین (همه‌ی معمولی‌های این هیولا رو داری)"
            art = "shard2"
        cells.append({"i": i, "art": art, "icon": icon, "amount": amount, "unit": unit, "text": text, "skin": i == SKIN,
                      "won": owned if i == SKIN else i in gone})
    return {
        "key": key, "slug": slug, "name": skins.EXCLUSIVES[slug], "species": skins.NAMES[slug], "owned": owned, "going": going,
        "n": n, "of": len(PRICES), "price": PRICES[n] if going else 0, "rest": sum(PRICES[n:]) if going else 0, "balance": balance,
        "chests": reward_chests.unopened(user, "offer", _ref(row)).count() if gone else 0,
        "pick": options(user, key) if row and row.pick else [],
        "cells": cells, "won": [w[2] for w in won], "sure": going and n == len(PRICES) - 1,
        "steps": [{"n": i + 1, "price": p, "done": i < n} for i, p in enumerate(PRICES)],
    }


@transaction.atomic
def spin(user: User, key: str, n: int, rng=None, price: int | None = None) -> dict:
    """Spin number `n`+1 → {"cell", "text", "price", "skin", "serial", "regular"}. `n` is what the player's
    screen showed: a second tap on an old screen pays nothing, nor does one that showed another `price`."""
    from game import itemshop

    rng = rng or random.SystemRandom()
    user = lock_row(user)
    slug = skin_sales.slug_of(key)
    row = SkinWheel.objects.select_for_update().filter(user=user, key=key).first()
    if not slug or not _open(key, row):
        raise GameError("گردونه‌ی این اسکین الان باز نیست.")
    if SkinUnlock.objects.filter(user=user, key=key).exists():
        raise GameError("این اسکین رو داری.")
    row = row or SkinWheel.objects.create(user=user, key=key)
    if len(row.won) != n or n >= len(PRICES):
        raise GameError("این چرخش قبلاً انجام شده؛ صفحه رو تازه کن.")
    if price is not None and price != PRICES[n]:
        raise GameError("قیمت چرخش عوض شده؛ صفحه رو ببند و دوباره باز کن.")
    price = PRICES[n]
    if user.diamonds < price:
        raise GameError(f"الماس کافی نداری! این چرخش {price:,} الماس می‌خواد (الان {user.diamonds:,} داری).")
    user.diamonds -= price
    user.save(update_fields=["diamonds"])
    left = [i for i in range(len(CELLS)) if i not in {w[0] for w in row.won}]
    cell = rng.choices(left, _weights(left))[0]
    out = {"cell": cell, "text": CELLS[cell][3], "price": price, "skin": cell == SKIN, "serial": 0, "regular": None, "pick": False}
    gift = CELLS[cell][4]
    if cell == SKIN:
        out["serial"] = skin_sales.grant(user, key).serial
        row.done = True
    elif cell == REGULAR and (pool := _missing(user, key)):
        got = rng.choices(list(pool), list(pool.values()))[0]
        SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=got, paid=0)
        out["regular"] = got
        out["text"] = f"اسکین «{skins.CATALOGS[slug][got][0]}»"
    elif cell == PICK and _missing(user, key):
        row.pick = out["pick"] = True
    elif gift is None or "shards" in gift:
        out["text"] = _add_shards(user, gift["shards"] if gift else ALL_OWNED)
    else:
        itemshop.grant_contents(user, [gift], ref=_ref(row))
    row.won = [*row.won, [cell, price, out["text"]]]
    row.diamonds += price
    row.save()
    return out


def started(user: User) -> list[str]:
    """Skins whose circle this player began and has not finished, or that still owe a chosen skin."""
    mine = SkinUnlock.objects.filter(user=user).values("key")
    return list(SkinWheel.objects.filter(user=user).exclude(won=[]).filter(Q(pick=True) | Q(done=False) & ~Q(key__in=mine)).order_by("-updated").values_list("key", flat=True))


def first(user: User) -> str:
    """The circle a link without a skin opens: one already begun, else this week's first that is still missing."""
    fresh = skin_sales.state()["released"]
    mine = set(SkinUnlock.objects.filter(user=user, key__in=fresh).values_list("key", flat=True))
    return next(iter(started(user) + [k for k in fresh if k not in mine] + fresh), "")


def report() -> dict:
    """For the admin panel: circles begun, finished by the skin, and what was spent in them."""
    got = SkinWheel.objects.exclude(won=[]).aggregate(n=Count("id"), done=Count("id", filter=Q(done=True)), paid=Sum("paid"), diamonds=Sum("diamonds"), players=Count("user", distinct=True))
    return {k: v or 0 for k, v in got.items()}

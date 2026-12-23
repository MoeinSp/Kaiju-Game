"""«گردونه‌ی اسکین»: an exclusive skin by spinning, and it always comes in the end (owner, 2026-12-23).

A circle of eight places: the skin itself and seven side prizes, the same for every skin. A spin takes
one place; what came out is gone, so nothing comes twice, the skin gets likelier every time and the
eighth spin IS the skin. The circle is kept for good: a player may stop and go on another day.

Every spin is paid from the wallet (game/store_credit.py). The player fills it once, for one spin or
the whole way; what a lucky early skin leaves over stays in the wallet for the next one. All prizes
and prices are shown before the first Toman, and that the skin is certain by the eighth; the odds are
not written anywhere (owner, 2026-12-23). Side prizes give no power that can't be earned.
"""
from __future__ import annotations

import json
import random

from django.db import transaction
from django.db.models import Count, F, Q, Sum

from bio_lab.models import PurchaseRequest, SkinAlbum, SkinUnlock, SkinWheel, User
from bio_lab.repository import lock_row
from game import constants, skin_sales, skins
from game.creature import GameError

PRICES = constants.SKIN_SPIN_PRICES
SKIN_WEIGHT = 0.4        # every side prize weighs 1
SKIN = 0                 # the skin's place in the circle (the top)
ALL_OWNED = 120          # shards for the regular skin of a player who has all of this kaiju's
# (icon, amount, unit, full text, what itemshop.grant_contents gives | None = this module's own)
CELLS = (
    ("mask", "خود", "اسکین", "خود اسکین انحصاری", None),
    ("diamond", "300", "الماس", "300 الماس", {"type": "diamonds", "amount": 300}),
    ("skin_shard", "80", "تکه اسکین", "80 تکه‌ی اسکین", {"shards": 80}),
    ("chest", "2", "جعبه‌ی امگا", "2 جعبه‌ی امگا", {"type": "chest", "tier": "mega", "count": 2}),
    ("spark", "یه", "اسکین معمولی", "یه اسکین معمولی برای همین هیولا", None),
    ("diamond", "150", "الماس", "150 الماس", {"type": "diamonds", "amount": 150}),
    ("skin_shard", "100", "تکه اسکین", "100 تکه‌ی اسکین", {"shards": 100}),
    ("bolt", "5", "کارت سرعت", "5 کارت سرعت 24 ساعته", {"type": "speedup", "minutes": 1440, "count": 5}),
)
REGULAR = 4
CHEST = 3
# pictures of the places: static/img/summon_<name>.webp, drawn by design/summon_wheel.html
ART = ("skin", "diamond3", "shard1", "chest", "regular", "diamond1", "shard2", "speed")
# the regular skin: one the player lacks, easier styles likelier (the capsule's own weights)


def chance(n: int) -> float:
    """The skin's chance, in percent, on the spin after `n` spins."""
    left = len(PRICES) - 1 - n
    return 100 * SKIN_WEIGHT / (SKIN_WEIGHT + left)


def _missing(user: User, key: str) -> dict[str, float]:
    """{regular skin of this kaiju the player lacks: weight}. The maxed kaiju's free one is not given away."""
    from game.skin_capsule import BASE

    catalog = skins.base_keys(skins.CATALOGS[skins.slug_of(key)])
    owned = set(SkinUnlock.objects.filter(user=user, key__in=catalog).values_list("key", flat=True))
    return {k: BASE[t] for k in sorted(catalog) if (t := k.rsplit("_", 1)[-1]) in BASE and k not in owned}


def _open(key: str, row: SkinWheel | None) -> bool:
    """A circle somebody paid into stays open even while the sale is closed."""
    return key in skin_sales.state()["released"] or bool(row and row.won)


def _ref(row: SkinWheel) -> int:
    """How this circle's chests are told from those of a bought pack (their ref is a shop item)."""
    return -row.pk


def open_chests(user: User, key: str) -> list[dict]:
    from game import reward_chests

    row = SkinWheel.objects.filter(user=user, key=key).first()
    if row is None:
        raise GameError("جعبه‌ی باز نشده‌ای نداری.")
    return reward_chests.open_all(user, "offer", _ref(row))


def state(user: User, key: str) -> dict:
    slug = skin_sales.slug_of(key)
    row = SkinWheel.objects.filter(user=user, key=key).first() if slug else None
    owned = bool(slug) and SkinUnlock.objects.filter(user=user, key=key).exists()
    if not slug or not (owned or _open(key, row)):
        raise GameError("گردونه‌ی این اسکین الان باز نیست.")
    from game import reward_chests, store_credit

    won = row.won if row else []
    n, regular = len(won), _missing(user, key)
    balance = store_credit.balance(User.objects.only("store_credit_toman").get(pk=user.pk))
    going = not owned and n < len(PRICES)
    gone = {w[0] for w in won}
    cells = []
    for i, (icon, amount, unit, text, _gift) in enumerate(CELLS):
        if i == REGULAR and not regular and i not in gone:
            icon, amount, unit, text = "skin_shard", str(ALL_OWNED), "تکه اسکین", f"{ALL_OWNED} تکه‌ی اسکین (همه‌ی معمولی‌های این هیولا رو داری)"
        cells.append({"i": i, "art": "shard2" if i == REGULAR and icon != "spark" else ART[i], "icon": icon, "amount": amount, "unit": unit, "text": text, "skin": i == SKIN,
                      "won": owned if i == SKIN else i in gone})
    ways = {s: max(0, sum(PRICES[n:n + s]) - balance) for s in (1, 3, len(PRICES) - n) if 0 < s <= len(PRICES) - n} if going else {}
    return {
        "key": key, "slug": slug, "name": skins.EXCLUSIVES[slug], "species": skins.NAMES[slug], "owned": owned, "going": going,
        "n": n, "of": len(PRICES), "price": PRICES[n] if going else 0, "rest": sum(PRICES[n:]) if going else 0, "balance": balance,
        "chests": reward_chests.unopened(user, "offer", _ref(row)).count() if CHEST in gone else 0,
        "cells": cells, "won": [w[2] for w in won], "sure": going and n == len(PRICES) - 1,
        "steps": [{"n": i + 1, "price": p, "done": i < n} for i, p in enumerate(PRICES)],
        "charges": [{"spins": s, "amount": a} for s, a in sorted(ways.items()) if a > 0],
    }


@transaction.atomic
def spin(user: User, key: str, n: int, rng=None) -> dict:
    """Spin number `n`+1 → {"cell", "text", "price", "skin", "serial", "regular"}. `n` is what the player's
    screen showed: a second tap on an old screen pays nothing."""
    from game import itemshop, store_credit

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
    price = PRICES[n]
    store_credit.spend_credit(user, price, reason="skin_wheel")
    left = [i for i in range(len(CELLS)) if i not in {w[0] for w in row.won}]
    cell = rng.choices(left, [SKIN_WEIGHT if i == SKIN else 1 for i in left])[0]
    out = {"cell": cell, "text": CELLS[cell][3], "price": price, "skin": cell == SKIN, "serial": 0, "regular": None}
    gift = CELLS[cell][4]
    if cell == SKIN:
        out["serial"] = skin_sales.grant(user, key).serial
        row.done = True
    elif cell == REGULAR and (pool := _missing(user, key)):
        got = rng.choices(list(pool), list(pool.values()))[0]
        SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=got, paid=0)
        out["regular"] = got
        out["text"] = f"اسکین «{skins.CATALOGS[slug][got][0]}»"
    elif gift is None or "shards" in gift:
        shards = gift["shards"] if gift else ALL_OWNED
        album, _ = SkinAlbum.objects.select_for_update().get_or_create(user=user)
        album.shards = F("shards") + shards
        album.save(update_fields=["shards"])
        out["text"] = f"{shards} تکه‌ی اسکین"
    else:
        user.refresh_from_db(fields=["coins", "dna_fragments", "diamonds"])
        itemshop.grant_contents(user, [gift], ref=_ref(row))
        if gift["type"] == "diamonds":
            from game.ledger import record_gain

            record_gain(user, "skin_wheel", diamonds=gift["amount"])
    row.won = [*row.won, [cell, price, out["text"]]]
    row.paid += price
    row.save()
    return out


# ── filling the wallet ───────────────────────────────────────────────────────
@transaction.atomic
def charge(user: User, key: str, spins: int) -> PurchaseRequest:
    """An order that puts money in the wallet: what `spins` more spins still need."""
    from game import purchase

    user = User.objects.select_for_update().get(pk=user.pk)
    if user.receipt_blocked:
        raise GameError("دسترسی تو به ثبت رسید خرید مسدود شده. با پشتیبانی در تماس باش.")
    amount = next((c["amount"] for c in state(user, key)["charges"] if c["spins"] == spins), 0)
    if not amount:
        raise GameError("کیف پولت برای این چرخش‌ها کافیه.")
    product = f"credit:{key}"
    draft = PurchaseRequest.objects.filter(user=user, product=product, price_toman=amount, status__in=purchase._OPEN_DRAFT).order_by("-id").first()
    if draft is not None:   # a payment may already be on its way for this very order
        return draft
    purchase.drop_drafts(PurchaseRequest.objects.filter(user=user, status__in=purchase._OPEN_DRAFT))
    snap = {"id": None, "title": f"شارژ کیف پول برای گردونه‌ی «{skins.EXCLUSIVES[skin_sales.slug_of(key)]}»",
            "contents": [{"type": "credit", "amount": amount, "key": key}]}
    return PurchaseRequest.objects.create(user=user, price_toman=amount, status="awaiting_receipt", product=product,
                                          item_json=json.dumps(snap, ensure_ascii=False))


def started(user: User) -> list[str]:
    """Skins whose circle this player began and has not finished."""
    mine = SkinUnlock.objects.filter(user=user).values("key")
    return list(SkinWheel.objects.filter(user=user, done=False).exclude(won=[]).exclude(key__in=mine).order_by("-updated").values_list("key", flat=True))


def report() -> dict:
    """For the admin panel: circles begun, finished by the skin, and the money spent in them."""
    got = SkinWheel.objects.exclude(won=[]).aggregate(n=Count("id"), done=Count("id", filter=Q(done=True)), paid=Sum("paid"), players=Count("user", distinct=True))
    return {k: v or 0 for k, v in got.items()}

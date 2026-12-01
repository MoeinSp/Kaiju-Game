"""💎 Daily gem-kaiju offers in the special-items shop.

1) «کایجوی الماسی» — same species+rarity as one of the player's three strongest
   epic+/legendary/mythic kaiju (a fusion partner). Price by rarity (max 750).
2) «کایجوی باستانی» — same species+rarity as one of the three strongest
   crystal/plasma kaiju the player owns. Price by rarity (max 1000). Crystal/plasma
   are harder to grow, so they rarely win the regular gem roll; this is their lane.

A kaiju the player already has at 5★ is never offered (owner, 2026-12-01): another copy of it
is no use. «The same kaiju» is the fusion's own rule: same name + same rarity.
"""

from __future__ import annotations

import random
import zlib

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Creature, User
from game import constants
from game.creature import GameError

# Regular gem: epic+ only. Same rarity ladder as ancient ×0.75 (mythic 1000 → 750).
GEM_PRICE = {"mythic": 750, "legendary": 375, "epic": 185}
_GEM_RARITIES = ("mythic", "legendary", "epic")

# Ancient: any rarity among crystal/plasma. Mythic 1000 → common 50.
ANCIENT_PRICE = {
    "mythic": 1000,
    "legendary": 500,
    "epic": 250,
    "rare": 100,
    "common": 50,
}
ANCIENT_ELEMENTS = constants.PREMIUM_ELEMENTS  # crystal, plasma
ANCIENT_TITLE = "کایجوی باستانی"


def _today():
    return timezone.localdate()


def _pick(user: User, pool: list[Creature], salt: int) -> Creature:
    pool = pool[:3]
    seed = user.id * 1_000_003 + _today().toordinal() + salt
    return random.Random(seed).choice(pool)


def _offer(user: User, kind: str, title: str, pool: list[Creature], prices: dict, claimed: bool, salt: int) -> dict | None:
    """Today's offer out of `pool`, or None when the pool is empty. `maxed`: every kaiju in it
    is already 5★, so there is nothing to sell. `ref` names exactly this offer: fusing one to
    5★ changes today's pick, and a confirm screen must never buy something else."""
    from game.creature import creature_power

    if not pool:
        return None
    base = {"kind": kind, "title": title, "claimed": claimed, "maxed": False}
    done = {(c.name, c.rarity) for c in pool if c.star_level >= constants.STAR_MAX}
    pool = [c for c in pool if (c.name, c.rarity) not in done]
    if not pool:
        return {**base, "maxed": True}
    pool.sort(key=creature_power, reverse=True)
    chosen = _pick(user, pool, salt)
    price = prices[chosen.rarity]
    return {
        **base,
        "name": chosen.name,
        "element": chosen.element,
        "rarity": chosen.rarity,
        "price": price,
        "ref": f"{zlib.crc32(f'{chosen.name}|{chosen.element}|{chosen.rarity}|{price}'.encode()):x}",
    }


def gem_offer(user: User) -> dict | None:
    """Today's regular gem-kaiju offer, or None when they own no epic+ kaiju. Deterministic
    per (user, day): the pick among the top 3 is stable while those stay the top 3."""
    pool = list(Creature.objects.filter(owner=user, rarity__in=_GEM_RARITIES))
    return _offer(user, "gem", "کایجوی الماسی", pool, GEM_PRICE, user.gem_kaiju_claimed_on == _today(), salt=0)


def ancient_offer(user: User) -> dict | None:
    """Today's ancient (crystal/plasma) gem offer, or None with no premium-element kaiju."""
    pool = list(Creature.objects.filter(owner=user, element__in=ANCIENT_ELEMENTS))
    # a different salt so it isn't locked to the gem pick
    return _offer(user, "ancient", ANCIENT_TITLE, pool, ANCIENT_PRICE,
                  user.ancient_kaiju_claimed_on == _today(), salt=17)


def _buy(user: User, offer: dict, claim_field: str, ref: str | None) -> dict:
    if offer["maxed"]:
        raise GameError(maxed_text(offer))
    if ref and ref != offer["ref"]:
        raise GameError("پیشنهاد امروزت عوض شده.\nدوباره فروشگاه رو باز کن و پیشنهاد جدید رو ببین.")
    price = int(offer["price"])
    if user.diamonds < price:
        raise GameError(
            f"الماس کافی نداری! این کایجو {price} الماس می‌خواد (الان {user.diamonds} داری)."
        )
    from game.itemshop import _make_creature

    creature = _make_creature(user, offer["rarity"], offer["element"], offer["name"])
    user.diamonds -= price
    setattr(user, claim_field, _today())
    user.save(update_fields=["diamonds", claim_field])
    return {
        "creature": creature,
        "price": price,
        "coins": user.coins,
        "diamonds": user.diamonds,
        "offer": offer,
    }


def maxed_text(offer: dict) -> str:
    return f"همه‌ی کایجوهایی که به {offer['title']} می‌خورن رو 5 ستاره کردی؛ امروز پیشنهادی نیست."


@transaction.atomic
def buy_gem_kaiju(user: User, ref: str | None = None) -> dict:
    """Buy today's regular gem kaiju (once per day). `ref`: the offer the player confirmed."""
    user = User.objects.select_for_update().get(id=user.id)
    if user.gem_kaiju_claimed_on == _today():
        raise GameError("کایجوی الماسیِ امروز رو قبلاً خریدی — فردا دوباره بیا.")
    offer = gem_offer(user)
    if offer is None:
        raise GameError(
            "الان کایجوی الماسی برات موجود نیست — باید حداقل یه کایجوی حماسی، افسانه‌ای یا اساطیری داشته باشی."
        )
    return _buy(user, offer, "gem_kaiju_claimed_on", ref)


@transaction.atomic
def buy_ancient_kaiju(user: User, ref: str | None = None) -> dict:
    """Buy today's ancient crystal/plasma kaiju (once per day, separate from the gem offer)."""
    user = User.objects.select_for_update().get(id=user.id)
    if user.ancient_kaiju_claimed_on == _today():
        raise GameError(f"{ANCIENT_TITLE} امروز رو قبلاً خریدی — فردا دوباره بیا.")
    offer = ancient_offer(user)
    if offer is None:
        raise GameError(
            f"الان {ANCIENT_TITLE} برات موجود نیست — باید حداقل یه کایجوی کریستال یا پلاسما داشته باشی."
        )
    return _buy(user, offer, "ancient_kaiju_claimed_on", ref)

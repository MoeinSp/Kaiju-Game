"""Admin gift of any real-money pack / paid deal to one player.

Catalog is every active Toman ShopItem (daily, weekly, پیشنهاد ویژه) plus every
active PurchasePack — not limited to today's rotation, so the owner can gift a
deal that isn't currently on the store shelf.
"""

from __future__ import annotations

import json

from bio_lab.models import PurchasePack, ShopItem, User
from game.creature import GameError
from game.paid_offers import CADENCE_LABEL


def catalog() -> list[dict]:
    """All giftable offers/packs for the admin picker, stable order."""
    out: list[dict] = []
    for p in PurchasePack.objects.filter(active=True).order_by("sort_order", "id"):
        from game.purchase import pack_contents_summary

        out.append({
            "key": f"pack:{p.id}",
            "kind": "pack",
            "id": p.id,
            "emoji": p.emoji or "🎁",
            "title": p.title,
            "tag": "پک ثابت",
            "summary": pack_contents_summary(p),
            "price": int(p.price_toman or 0),
        })
    for it in ShopItem.objects.filter(is_active=True, price_toman__gt=0).order_by(
        "offer_cadence", "sort_order", "id"
    ):
        cadence = (it.offer_cadence or "").strip()
        if cadence in CADENCE_LABEL:
            tag = CADENCE_LABEL[cadence]
        elif it.is_offer:
            tag = "پیشنهاد ویژه"
        else:
            tag = "بسته تومانی"
        try:
            contents = json.loads(it.contents_json or "[]")
        except (TypeError, ValueError):
            contents = []
        from game import itemshop

        out.append({
            "key": f"item:{it.id}",
            "kind": "item",
            "id": it.id,
            "emoji": it.emoji or "🎁",
            "title": it.title,
            "tag": tag,
            "summary": itemshop.content_summary(contents),
            "price": int(it.price_toman or 0),
        })
    return out


def _contents_for(user: User, kind: str, offer_id: int) -> tuple[str, str, list]:
    """(title, emoji, contents) for one catalog entry, as this player would get it."""
    from game import itemshop

    if kind == "pack":
        p = PurchasePack.objects.filter(id=offer_id, active=True).first()
        if p is None:
            raise GameError("این پک پیدا نشد یا غیرفعاله.")
        parts = []
        if p.coins:
            parts.append({"type": "coins", "amount": int(p.coins)})
        if p.dna:
            parts.append({"type": "dna", "amount": int(p.dna)})
        if p.diamonds:
            parts.append({"type": "diamonds", "amount": int(p.diamonds)})
        return p.title, p.emoji or "🎁", parts
    if kind == "item":
        it = ShopItem.objects.filter(id=offer_id, is_active=True).first()
        if it is None or not it.price_toman:
            raise GameError("این افر پیدا نشد یا غیرفعاله.")
        try:
            contents = itemshop.contents_for(user, it)
        except (TypeError, ValueError) as exc:
            raise GameError("محتوای این افر خراب است.") from exc
        return it.title, it.emoji or "🎁", contents
    raise GameError("نوع افر نامعتبره.")


def gift(user: User, kind: str, offer_id: int) -> dict:
    """Grant the pack/deal contents to `user`. Returns {title, emoji, notes}."""
    from game import itemshop

    title, emoji, raw = _contents_for(user, kind, offer_id)
    contents = [c for c in raw if c]
    if not contents:
        raise GameError("این افر محتوایی برای اهدا نداره.")
    notes = itemshop.grant_contents(user, contents, ref=offer_id if kind == "item" else None)
    user.refresh_from_db()
    return {"title": title, "emoji": emoji, "notes": notes, "kind": kind, "id": offer_id}

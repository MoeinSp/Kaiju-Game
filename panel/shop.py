"""«پک‌ها و افرها» and «قیمت‌ها» in the web panel (owner, 2026-12-25 and 2027-01-01).

The bot's admin menu edits the same rows (game/purchase.py, game/itemshop.py); this only reads the
forms and checks every value, so a typo can't publish a broken product.
"""
from __future__ import annotations

import json

from django.db import transaction

from bio_lab.models import PurchasePack, ShopItem
from game import botconfig, constants, itemshop, purchase
from game.creature import GameError

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")
# the form asks the price of this many units, so nobody types 0.05
PRICE_UNIT = {"coins": 10_000, "dna": 1_000, "diamonds": 1}
CADENCES = (("", "همیشه توی فروشگاه"), ("daily", "افر روزانه (نوبتی)"), ("weekly", "افر هفتگی (نوبتی)"))
AMOUNTS = {"coins": "طلا", "diamonds": "الماس", "dna": "دی‌ان‌ای", "metal_dust": "خاکه‌ی فلز", "star_shards": "خرده‌ی ستاره", "star_cores": "هسته‌ی ستاره",
           "dungeon_keys": "کلید سیاه‌چال", "shadow_cores": "هسته‌ی سایه", "cosmic_fragments": "تکه‌ی کیهان"}
ART_LABELS = {"gold_5": "گنج طلا", "gold_4": "صندوق طلا", "hub_chests": "جعبه‌ها", "hub_boxes": "کپسول شانسی", "hub_vip": "تاج VIP",
              "hub_energy": "انرژی", "hub_fusion": "ادغام", "hub_shop": "فروشگاه", "hub_dungeon": "سیاه‌چال", "hub_pass": "بلیت"}
MAX_AMOUNT = 2_000_000_000


def number(raw, label: str, *, low: float = 0, high: float = MAX_AMOUNT, whole: bool = True):
    """«۱۰٬۰۰۰» / «10,000» / empty (= 0) → a number inside [low, high]."""
    text = str(raw if raw is not None else "").translate(_DIGITS)
    for ch in ",٬، ":
        text = text.replace(ch, "")
    try:
        n = (int if whole else float)(text or 0)
    except ValueError:
        raise GameError(f"«{label}» باید عدد باشه.") from None
    if not low <= n <= high:   # nan fails too
        raise GameError(f"«{label}» باید بین {low:,} و {high:,} باشه.")
    return n


def _tiers() -> dict:
    from game.arena_chests import ARENA_CHEST_TIERS
    from game.subscription import SUBSCRIPTION_TIERS

    rarity = [[r, itemshop._rarity_word(r)] for r in reversed(constants.RARITY_ORDER)]
    return {
        "chest": [[k, v["name"]] for k, v in ARENA_CHEST_TIERS.items()],
        "vip": [[k, v["name"]] for k, v in SUBSCRIPTION_TIERS.items()],
        "xp_capsule": [[k, v["label"]] for k, v in constants.XP_CAPSULES.items()],
        "rarity": rarity,
        "element": [["", "تصادفی"]] + [[e, constants.ELEMENT_WORDS[e]] for e in constants.ELEMENTS],
        "slot": [[s, constants.EQUIPMENT_SLOT_LABELS[s]] for s in constants.EQUIPMENT_SLOTS],
        "minutes": [[str(m), f"{m} دقیقه" if m < 60 else f"{m // 60} ساعت"] for m in constants.SPEEDUP_MINUTES],
    }


def content_kinds() -> list[dict]:
    """What the editor offers: [{type, label, fields: [[name, label, choices | None, default]]}]."""
    t = _tiers()
    rows = [{"type": k, "label": v, "fields": [["amount", "مقدار", None, 1]]} for k, v in AMOUNTS.items()]
    return rows + [
        {"type": "chest", "label": "جعبه", "fields": [["tier", "نوع", t["chest"], ""], ["count", "تعداد", None, 1]]},
        {"type": "vip", "label": "اشتراک VIP", "fields": [["tier", "نوع", t["vip"], ""], ["days", "روز", None, 7]]},
        {"type": "speedup", "label": "کارت سرعت", "fields": [["minutes", "زمان", t["minutes"], "60"], ["count", "تعداد", None, 1]]},
        {"type": "creature_pick", "label": "هیولای دلخواه (انتخاب با بازیکن)", "fields": [["rarity", "کمیابی", t["rarity"], "mythic"], ["count", "تعداد", None, 1]]},
        {"type": "creature", "label": "هیولا", "fields": [["rarity", "کمیابی", t["rarity"], "mythic"], ["element", "عنصر", t["element"], ""], ["name", "اسم (اختیاری)", None, ""]]},
        {"type": "equipment", "label": "تجهیزات", "fields": [["slot", "نوع", t["slot"], ""], ["rarity", "کمیابی", t["rarity"], "legendary"], ["name", "اسم (اختیاری)", None, ""]]},
        {"type": "xp_capsule", "label": "غذای هیولا", "fields": [["tier", "نوع", t["xp_capsule"], ""], ["count", "تعداد", None, 1]]},
        {"type": "energy", "label": "انرژی کامل", "fields": []},
    ]


def read_contents(raw: str, old: list[dict]) -> list[dict]:
    """The editor's JSON → contents the engine can grant. A component the editor doesn't know (an
    exclusive skin) is only accepted when the item already had it."""
    try:
        rows = json.loads(raw or "[]")
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise GameError("محتوای آیتم خونده نشد؛ صفحه رو تازه کن و دوباره بزن.")
    kinds = {k["type"]: k for k in content_kinds()}
    out = []
    for row in rows:
        kind = kinds.get(row.get("type"))
        if kind is None:
            if row not in old:
                raise GameError("یکی از محتواها شناخته نشد.")
            out.append(row)
            continue
        good = {"type": kind["type"]}
        for name, label, choices, _default in kind["fields"]:
            value = row.get(name)
            if choices is not None:
                value = "" if value is None else str(value)
                if value not in [c[0] for c in choices]:
                    raise GameError(f"{kind['label']}: «{label}» رو انتخاب کن.")
                good[name] = int(value) if name == "minutes" else (value or None)
            elif name == "name":
                good[name] = str(value or "").strip()[:48] or None
            else:
                top = MAX_AMOUNT if name == "amount" else 3650 if name == "days" else 1000
                good[name] = number(value, f"{kind['label']}، {label}", low=1, high=top)
        out.append(good)
    if not out:
        raise GameError("حداقل یه محتوا اضافه کن.")
    return out


# ── the free amount («مقدار دلخواه») ───────────────────────────────────────────
def prices() -> list[dict]:
    botconfig.refresh_cache()   # the bot may have changed them
    now = botconfig.get_buy_prices()
    return [{"key": k, "unit": unit, "label": purchase.RES_LABEL[k], "value": f"{now[k] * unit:.4f}".rstrip("0").rstrip(".")}
            for k, unit in PRICE_UNIT.items()]


def save_prices(post) -> None:
    per = {k: number(post.get(k), f"قیمت {purchase.RES_LABEL[k]}", high=100_000_000, whole=False) / unit for k, unit in PRICE_UNIT.items()}
    minimum = number(post.get("minimum"), "حداقل خرید", high=1_000_000_000)
    botconfig.set_buy_prices(per["coins"], per["dna"], per["diamonds"])
    botconfig.set_buy_min(minimum)


# ── packs ─────────────────────────────────────────────────────────────────────
def save_pack(pk: int, post) -> dict:
    values = dict(
        title=post.get("title"), emoji=itemshop.plain_emoji(post.get("emoji")),
        coins=number(post.get("coins"), "طلا"), dna=number(post.get("dna"), "دی‌ان‌ای"), diamonds=number(post.get("diamonds"), "الماس"),
        price_toman=number(post.get("price_toman"), "قیمت", high=1_000_000_000),
        discount_percent=number(post.get("discount_percent"), "برچسب تخفیف", high=95),
    )
    order = number(post.get("sort_order"), "ترتیب", high=10_000)
    pack = purchase.update_pack(pk, **values) if pk else purchase.create_pack(**values)
    if str(post.get("sort_order") or "").strip():
        PurchasePack.objects.filter(pk=pack["id"]).update(sort_order=order)
    return pack


# ── shop items ────────────────────────────────────────────────────────────────
def save_item(pk: int, post, ends_at) -> ShopItem:
    item = ShopItem.objects.filter(pk=pk).first() if pk else ShopItem()
    if item is None:
        raise GameError("این آیتم پیدا نشد.")
    title = (post.get("title") or "").strip()[:64]
    if not title:
        raise GameError("عنوان آیتم خالیه.")
    toman = number(post.get("price_toman"), "قیمت (تومان)", high=1_000_000_000)
    coins, diamonds = number(post.get("price_coins"), "قیمت (طلا)"), number(post.get("price_diamonds"), "قیمت (الماس)")
    if not (toman or coins or diamonds):
        raise GameError("قیمت رو بنویس.")
    if toman and (coins or diamonds):
        raise GameError("قیمت یا تومانیه یا با طلا و الماس؛ هر دو با هم نمی‌شه.")
    cadence = post.get("offer_cadence") or ""
    if cadence not in [c[0] for c in CADENCES]:
        raise GameError("نوع نمایش درست نیست.")
    if cadence and not toman:
        raise GameError("افر روزانه و هفتگی باید قیمت تومانی داشته باشه.")
    art = post.get("offer_art") or ""
    if art and art not in itemshop.OFFER_ARTS and art != item.offer_art:
        raise GameError("عکس درست نیست.")
    old = json.loads(item.contents_json or "[]")
    values = dict(
        title=title, emoji=itemshop.plain_emoji(post.get("emoji")), description=(post.get("description") or "").strip()[:256],
        price_toman=toman, price_coins=coins, price_diamonds=diamonds,
        contents_json=json.dumps(read_contents(post.get("contents"), old), ensure_ascii=False),
        max_per_user=number(post.get("max_per_user"), "سقف خرید هر نفر", high=100_000),
        sort_order=number(post.get("sort_order"), "ترتیب", low=-100, high=10_000),   # below 0: a deal that is always on
        offer_cadence=cadence, offer_period_limit=number(post.get("offer_period_limit") or 1, "سقف خرید هر نوبت", low=1, high=1000),
        is_offer=bool(post.get("is_offer")), offer_ends_at=ends_at,
        offer_discount=number(post.get("offer_discount"), "برچسب تخفیف", high=90), offer_art=art,
    )
    if post.get("active") in ("0", "1"):
        values["is_active"] = post.get("active") == "1"
    for k, v in values.items():
        setattr(item, k, v)
    if item.pk:
        item.save(update_fields=list(values))
    else:
        item.save()
    return item


# ── «پک‌ها و افرها»: the list with its quick edit ────────────────────────────────
GROUPS = (("daily", "روزانه"), ("weekly", "هفتگی"), ("special", "پیشنهاد ویژه"), ("always", "همیشه توی فروشگاه"), ("pack", "پک طلا و الماس"))
PRICES = (("price_toman", "تومان"), ("price_diamonds", "الماس"), ("price_coins", "طلا"))
COUNTED = ("amount", "count", "days")   # the number of a component; it has at most one
# a new offer starts with a little of everything (paid_offers.EXTRAS has the reason)
STARTER = [{"type": "coins", "amount": 1_000_000}, {"type": "speedup", "minutes": 60, "count": 2}, {"type": "xp_capsule", "tier": "large", "count": 2}]


def halls() -> list[list]:
    """[[main hall level, its share of an offer's gold and DNA]], for the editor's preview."""
    return [[n, constants.offer_hall_scale(n)] for n in range(1, constants.building_max_level(constants.MAIN_BUILDING) + 1)]


def _lines(contents: list[dict]) -> list[dict]:
    """A component as one line of a card: its name, and its number when it has one."""
    kinds = {k["type"]: k for k in content_kinds()}
    out = []
    for at, c in enumerate(contents):
        kind, field = kinds.get(c.get("type")), next((f for f in COUNTED if f in c), None)
        if kind is None or field is None:
            out.append({"label": itemshop.content_summary([c])})
            continue
        picked = [dict(choices).get(str(c.get(name) or "")) for name, _l, choices, _d in kind["fields"] if choices]
        out.append({"at": at, "type": c["type"], "value": c[field], "days": field == "days",
                    "label": " · ".join([kind["label"], *filter(None, picked)])})
    return out


def offers() -> list[dict]:
    """Every offer, shop item and pack as a card, the ones that are on first."""
    from django.db.models import Count, Sum

    from bio_lab.models import PurchaseRequest, ShopItemPurchase
    from game import paid_offers

    paid = PurchaseRequest.objects.filter(status="approved")
    sold = dict(ShopItemPurchase.objects.values_list("item_id").annotate(Sum("count")))
    sold.update(paid.filter(shop_item__isnull=False).order_by().values_list("shop_item_id").annotate(Count("id")))
    live = {it.id for cadence in ("daily", "weekly") for it in paid_offers.live_items(cadence)}
    out = []
    for it in ShopItem.objects.order_by("-is_active", "sort_order", "id"):
        group = it.offer_cadence or ("special" if it.is_offer else "always")
        out.append({"kind": "item", "id": it.id, "title": it.title, "emoji": it.emoji, "active": it.is_active, "group": group,
                    "live": it.id in live, "ends": it.offer_ends_at, "discount": it.offer_discount, "sold": sold.get(it.id, 0),
                    "lines": _lines(json.loads(it.contents_json or "[]")),
                    "prices": [{"name": k, "label": label, "value": getattr(it, k)} for k, label in PRICES if getattr(it, k)]})
    for p in PurchasePack.objects.order_by("-active", "sort_order", "id"):
        out.append({"kind": "pack", "id": p.id, "title": p.title, "emoji": p.emoji, "active": p.active, "group": "pack", "discount": p.discount_percent,
                    "lines": [{"at": k, "type": k, "value": getattr(p, k), "label": AMOUNTS[k]} for k in ("coins", "diamonds", "dna") if getattr(p, k)],
                    "prices": [{"name": "price_toman", "label": "تومان", "value": p.price_toman}]})
    names = dict(GROUPS)
    for o in out:
        o["place"] = names.get(o["group"], o["group"])
    return sorted(out, key=lambda o: not o["active"])


def quick_item(pk: int, post) -> ShopItem:
    """Only the numbers of a card: amounts and price. `t0`, `t1`… say which component each number was
    typed for, so a page left open from before another edit can't put a number on the wrong one."""
    with transaction.atomic():
        item = ShopItem.objects.select_for_update().filter(pk=pk).first()
        if item is None:
            raise GameError("این افر پیدا نشد.")
        contents = json.loads(item.contents_json or "[]")
        lines = [ln for ln in _lines(contents) if "at" in ln]
        if [post.get(f"t{ln['at']}") for ln in lines] != [ln["type"] for ln in lines] or f"t{len(contents)}" in post:
            raise GameError("محتوای این افر عوض شده؛ عددها رو دوباره بنویس.")
        for ln in lines:
            row = contents[ln["at"]]
            field = next(f for f in COUNTED if f in row)
            top = MAX_AMOUNT if field == "amount" else 3650 if field == "days" else 1000
            row[field] = number(post.get(f"n{ln['at']}"), ln["label"], low=1, high=top)
        item.contents_json = json.dumps(contents, ensure_ascii=False)
        for k, label in PRICES:
            if getattr(item, k):
                setattr(item, k, number(post.get(k), f"قیمت ({label})", low=1, high=1_000_000_000))
        item.save(update_fields=["contents_json", *(k for k, _l in PRICES)])
    return item


def quick_pack(pk: int, post) -> dict:
    p = PurchasePack.objects.filter(pk=pk).first()
    if p is None:
        raise GameError("این پک پیدا نشد.")
    amounts = {k: number(post.get(f"n{k}"), AMOUNTS[k], low=1) if getattr(p, k) else 0 for k in ("coins", "diamonds", "dna")}
    return purchase.update_pack(pk, title=p.title, emoji=p.emoji, discount_percent=p.discount_percent,
                                price_toman=number(post.get("price_toman"), "قیمت", low=1, high=1_000_000_000), **amounts)


def copy_item(pk: int) -> ShopItem:
    """A switched-off copy to start a new offer from."""
    item = ShopItem.objects.filter(pk=pk).first()
    if item is None:
        raise GameError("این افر پیدا نشد.")
    item.pk, item._state.adding = None, True
    item.title, item.is_active = f"{item.title[:58]} (کپی)", False
    item.save()
    return item

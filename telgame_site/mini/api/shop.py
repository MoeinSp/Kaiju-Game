"""Economy: monster boxes, the daily shop (+ special items, gem kaiju, shields, gold packs),
the gold/دی‌ان‌ای exchange, gear recycling, the energy refill and the read-only VIP page.

Every view is an adapter over the functions the bot's handlers call (bot/handlers/lootbox.py,
shop.py, exchange.py, equip_exchange.py, energy.py, subscription.py)."""

from __future__ import annotations

import json

from django.utils import timezone

from game import constants
from telgame_site.mini.core import (
    GameError, asset_img, clean, creature_list, endpoint, equipment_img, need_int, need_str,
    pack, species_img, unpack,
)

BOX_COUNTS = (1, 10)          # the bot's «باز کردن (۱×)» / «باز کردن (۱۰×)» buttons
FREE_BOX_TIERS = ("bronze", "silver")
SHOWN_OFFER_MAX_AGE = 6 * 3600


# ── shared helpers (also used by api/market.py) ───────────────────────────────
def hall_state(user, action: str) -> dict:
    """{req, level, locked} for a section of SECTION_HALL_REQ — the same rule as
    bot.gates.hall_gated (the active story quest's section is let through)."""
    from bot.handlers.private import SECTION_HALL_REQ
    from game import story
    from game.buildings import main_hall_level

    req = SECTION_HALL_REQ.get(action)
    level = main_hall_level(user)
    locked = req is not None and level < req and story.active_cta_action(user) != action
    return {"req": req or 0, "level": level, "locked": locked}


def hall_gate(user, action: str) -> None:
    st = hall_state(user, action)
    if st["locked"]:
        raise GameError(
            f"این بخش از سطح {st['req']} «تالار مِهر» باز می‌شه (الان سطح {st['level']}). "
            "اول تالار مِهرت رو ارتقا بده."
        )


def feature_img(name: str):
    from game.media import get_feature_image_path

    return asset_img(get_feature_image_path(name))


def item_dict(it) -> dict:
    from game.equipment import equipment_power

    return {"id": it.id, "name": it.name, "slot": it.slot, "rarity": it.rarity, "level": it.level,
            "power": equipment_power(it), "img": equipment_img(it)}


def _rolls(user, rolls: list[dict]) -> list[dict]:
    creatures = [r["creature"] for r in rolls if r["kind"] == "creature"]
    by_id = {d["id"]: d for d in creature_list(user, creatures)} if creatures else {}
    out = []
    for r in rolls:
        if r["kind"] == "creature":
            out.append({"kind": "creature", "rarity": r["rarity"], "creature": by_id[r["creature"].id]})
        elif r["kind"] == "prize":   # genetic-box side prize (gold / دی‌ان‌ای / خاکه / خرده / بلیط)
            out.append({"kind": "prize", "rarity": "common", "prize": r["prize"], "amount": r["amount"]})
        else:
            out.append({"kind": "equipment", "rarity": r["rarity"], "item": item_dict(r["item"])})
    return out


def _fresh(user):
    """The player re-read after an action: the game functions charge a locked re-fetch, so the
    view's `user` is stale (the bot's *_sync helpers call user.refresh_from_db() for the same
    reason before they draw the screen again)."""
    from bio_lab.models import User

    return User.objects.get(pk=user.pk)


def _best_index(summary: dict) -> int:
    """Index of the headline drop; -1 when a batch gave only side prizes."""
    if summary.get("best") is None:
        return -1
    for i, r in enumerate(summary["rolls"]):
        if r is summary["best"]:
            return i
    return 0


def _side_labels() -> dict[str, str]:
    from game.alchemy import TICKET_LABEL

    return {
        "coins": "طلا", "dna": "دی‌ان‌ای", "dust": "خاکه‌ی فلز",
        "shards": "خرده‌ی ستاره", "ticket": "بلیط باکس رایگان",
        "alchemy_t2": TICKET_LABEL[2], "alchemy_t4": TICKET_LABEL[4], "alchemy_t6": TICKET_LABEL[6],
        "speedup": "کارت سرعت",
    }


def _side_odds(cfg: dict) -> tuple[str, list[dict]]:
    side = cfg.get("side_prizes")
    if not side:
        return "0", []
    share = 1 - cfg["creature_chance"] - cfg.get("equip_chance", 1.0)
    total = sum(side.values())
    lo, hi = cfg.get("gold_range", constants.BIOCRATE_SIDE_GOLD)
    dlo, dhi = cfg.get("dna_range", constants.BIOCRATE_SIDE_DNA)
    slo, shi = cfg.get("shards", (1, 1))
    amount = {
        "coins": f"{int(cfg['gold'] * lo):,}-{int(cfg['gold'] * hi):,}",
        "dna": f"{int(cfg['dna'] * dlo):,}-{int(cfg['dna'] * dhi):,}",
        "dust": "{}-{}".format(*cfg.get("dust", (2, 6))),
        "shards": f"{slo}-{shi}" if shi > slo else str(slo),
        "ticket": "1",
        "alchemy_t2": "1-3", "alchemy_t4": "1-3", "alchemy_t6": "1-3",
        "speedup": "5-30",
    }
    labels = _side_labels()
    return f"{share * 100:g}", [
        {
            "key": k, "label": labels.get(k, k), "amount": amount.get(k, "1"),
            "pct": f"{share * w / total * 100:.2g}",
        }
        for k, w in side.items()
    ]


# ── boxes ─────────────────────────────────────────────────────────────────────
def _pity_left(user, tier: str) -> int:
    from game.lootbox import pity_left

    return pity_left(user, tier)


def _free_tiers(user) -> list[str]:
    from game.lootbox import can_claim_free_diamond_box

    return [t for t in FREE_BOX_TIERS if can_claim_free_diamond_box(user, t)]


@endpoint()
def badge(request, user):
    return {"free_boxes": len(_free_tiers(user))}


def _boxes_payload(user) -> dict:
    from game.lootbox import BULK_OPEN, BULK_PAY, batch_open_cost, priced_biocrate_cfg

    gold = []
    for tier in constants.BIOCRATE_TIER_ORDER:
        cfg = priced_biocrate_cfg(user, tier)
        cc = cfg["creature_chance"]
        weights = cfg["weights"]
        total = sum(weights.values())
        ew = cfg.get("equip_weights", constants.LOOTBOX_RARITY_WEIGHTS)
        et = sum(ew.values())
        gs = cfg.get("equip_chance", 1 - cc)
        side_total, side = _side_odds(cfg)
        gold.append({
            "tier": tier, "label": clean(cfg["label"]), "gold": cfg["gold"], "dna": cfg["dna"],
            "hall": cfg["hall"], "full_gold": cfg["full_gold"], "full_dna": cfg["full_dna"],
            # the same numbers, formatted the same way, as the bot's box detail screen
            "equip_total": f"{gs * 100:g}", "creature_total": f"{cc * 100:g}",
            "side_total": side_total, "side": side,
            "equip": [{"rarity": r, "pct": f"{gs * w / et * 100:.2g}"} for r, w in ew.items()],
            "creature": [{"rarity": r, "pct": f"{cc * w / total * 100:.2g}"} for r, w in weights.items()],
            "cost": {str(n): batch_open_cost(user, tier, n) for n in BOX_COUNTS},
        })
    free = _free_tiers(user)
    diamond = []
    for tier, cfg in constants.DIAMOND_BOX_TIERS.items():
        diamond.append({
            "tier": tier, "label": clean(cfg["label"]), "cost": cfg["cost_diamonds"],
            "bulk_cost": BULK_PAY * cfg["cost_diamonds"],
            "daily_free": tier in FREE_BOX_TIERS, "free": tier in free,
            "odds": [{"rarity": r, "pct": f"{w:g}"} for r, w in cfg["weights"].items()],
            "pity_rarity": cfg.get("pity"), "pity_every": constants.DIAMOND_BOX_PITY,
            "pity_left": _pity_left(user, tier),
        })
    return {
        "tickets": user.biocrate_tickets, "gold": gold, "diamond": diamond,
        "bulk_pay": BULK_PAY, "bulk_open": BULK_OPEN, "free_boxes": len(free),
        "img_gold": feature_img("biocrate"), "img_diamond": feature_img("diamond_box"),
    }


@endpoint()
def boxes(request, user):
    return _boxes_payload(user)


@endpoint("POST")
def box_open(request, user, data):
    """Gold «باکس ژنتیکی»: 1 or 10 boxes, tickets first (bot: bc_open)."""
    from game.lootbox import open_biocrate_batch

    tier = need_str(data, "tier", constants.BIOCRATE_TIERS)
    count = need_int(data, "count")
    if count not in BOX_COUNTS:
        raise GameError("تعداد نامعتبره.")
    from game.equipment import melt_choices, melt_unlocked

    summary = open_biocrate_batch(user, tier, count)
    # «ذوب تجهیزات» tick list — only from lab level 10 (owner 2026-12-04)
    melt = [dict(d, name=clean(d["name"])) for d in melt_choices(summary["rolls"])] if melt_unlocked(user) else []
    from game.lootbox import seal_overflow_notes

    return {
        "prizes": summary.get("prizes") or {},
        "seal_notes": seal_overflow_notes(summary.get("prizes") or {}),
        "melt": melt,
        "mythic_daily": constants.EQUIP_MELT_MYTHIC_DAILY,
        "box": "gold", "tier": tier, "label": clean(constants.BIOCRATE_TIERS[tier]["label"]),
        "rolls": _rolls(user, summary["rolls"]), "best": _best_index(summary),
        "by_rarity": summary["by_rarity"], "opened": summary["opened"],
        "from_tickets": summary["from_tickets"], "paid_boxes": summary["paid_boxes"],
        "gold_spent": summary["gold_spent"], "dna_spent": summary["dna_spent"],
        "tickets_left": summary["tickets_left"],
        "boxes": _boxes_payload(_fresh(user)),   # the screen after the opening (new prices, tickets)
    }


@endpoint("POST")
def box_melt(request, user, data):
    """«ذوب تجهیزات» under a genetic-box result (bot: bc_melt / bc_mdo) — the ticked pieces."""
    from game.equipment import melt_selected

    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 200:
        raise GameError("چیزی برای ذوب انتخاب نشده.")
    try:
        ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        raise GameError("شناسه‌ها نامعتبرن.")
    res = melt_selected(user, ids)
    return {"done": {"count": res["count"], "dust": res["dust"], "shards": res["shards"],
                     "mythic_skipped": res["mythic_skipped"]}, "mats": res["mats"]}


@endpoint("POST")
def box_diamond(request, user, data):
    """One diamond «باکس هیولا». `free: true` = the daily free one (never charges)."""
    from game.lootbox import open_diamond_box

    tier = need_str(data, "tier", constants.DIAMOND_BOX_TIERS)
    result = open_diamond_box(user, tier, require_free=bool(data.get("free")))
    cfg = constants.DIAMOND_BOX_TIERS[tier]
    return {
        "box": "diamond", "tier": tier, "label": clean(cfg["label"]),
        "rolls": _rolls(user, [result]), "best": 0, "opened": 1,
        "is_free": bool(result.get("is_free")),
        "diamonds_spent": 0 if result.get("is_free") else cfg["cost_diamonds"],
        "boxes": _boxes_payload(_fresh(user)),
    }


@endpoint("POST")
def box_diamond_bulk(request, user, data):
    from game.lootbox import BULK_PAY, open_diamond_box_bulk

    tier = need_str(data, "tier", constants.DIAMOND_BOX_TIERS)
    summary = open_diamond_box_bulk(user, tier)
    cfg = constants.DIAMOND_BOX_TIERS[tier]
    return {
        "box": "diamond", "tier": tier, "label": clean(cfg["label"]),
        "rolls": _rolls(user, summary["rolls"]), "best": _best_index(summary),
        "by_rarity": summary["by_rarity"], "opened": summary["opened"], "paid": summary["paid"],
        "is_free": False, "diamonds_spent": BULK_PAY * cfg["cost_diamonds"],
        "boxes": _boxes_payload(_fresh(user)),
    }


# ── daily shop ────────────────────────────────────────────────────────────────
def _offer_group(key: str) -> str:
    # the bot's three sections: food (XP capsules), speedup cards, the rest
    return "food" if key.startswith("cap_") else "speed" if key.startswith("speedup") else "other"


def _summary(contents) -> str:
    from game import itemshop

    try:
        # the bot writes diamonds as «500 💎»; the app strips emoji, so the word goes in instead
        return clean(itemshop.content_summary(contents or []).replace("💎", "الماس"))
    except (KeyError, TypeError):
        return ""


# the picture of an offer card (presentation only)
_OFFER_ART = {"food": "drops/drop_capsule.jpg"}


def offers_payload(user) -> list[dict]:
    """The «پیشنهاد ویژه» packs this player can buy now (game.itemshop.active_offers), as the
    Mini App shows them: the popup, the home-screen bubble and the top of the shop."""
    from game import globalsale, itemshop
    from game.buildings import main_hall_level

    out = []
    offers = itemshop.active_offers(user)
    hall = main_hall_level(user) if offers else None
    for o in offers:
        it = o["item"]
        try:
            contents = itemshop.contents_for(user, it, hall)
        except (ValueError, TypeError):
            contents = []
        art = it.offer_art or ("gold_5" if any(c.get("type") == "coins" for c in contents) else "hub_chests")
        max_n = it.max_per_user or 0
        bought_n = int(o["bought"] or 0)
        left_n = max(0, max_n - bought_n) if max_n else None
        row = {
            "id": it.id, "title": clean(it.title), "gets": _summary(contents),
            "price_coins": it.price_coins, "price_diamonds": it.price_diamonds,
            "price_toman": it.price_toman, "was_toman": o["was_toman"],
            "was_coins": o["was_coins"], "was_diamonds": o["was_diamonds"], "discount": it.offer_discount,
            "ends_in": o["ends_in"], "max": max_n, "bought": bought_n,
            "left": left_n, "purchased": bool(max_n and bought_n >= max_n),
            "sold_out": left_n == 0 if left_n is not None else False,
            "art": f"img/{art}.jpg",
        }
        if it.price_toman:
            v = globalsale.view(it.price_toman, it.offer_discount)
            row["price_toman"] = v["price"]
            row["was_toman"] = v["original"]
            row["discount"] = v["discount"]
            row["sale_percent"] = v["sale_percent"]
            row["sale_reason"] = v["sale_reason"]
        out.append(row)
    return out


@endpoint()
def offers(request, user):
    return {"offers": offers_payload(user)}


def _store_payload(user) -> dict:
    """The whole shop screen — what the bot's _panel_sync / _buy_sync hand to its renderer."""
    from bio_lab.models import ShopItemPurchase
    from bot.handlers.shop import is_quantity_offer
    from game import gemkaiju, itemshop, shop
    from game.buildings import main_hall_level
    from game.arena import group_shield_remaining_seconds, shield_remaining_seconds

    offers = []
    for o in shop.offers_with_remaining(user):
        group = _offer_group(o["key"])
        offers.append({
            "key": o["key"], "title": clean(o["title"]), "group": group,
            "img": asset_img(_OFFER_ART[group]) if group in _OFFER_ART else None,
            "price": o["price"], "base": o["cost"], "currency": o["currency"],
            "featured": bool(o.get("featured")), "limit": int(o.get("limit", 0) or 0),
            "remaining": o["remaining"], "qty": is_quantity_offer(o["key"]),
            "gets": _summary(o.get("contents")),
            # what the bot keeps in user_data: the price this player was SHOWN (shop.buy
            # never charges more than it)
            "token": pack(user, "shop_offer", {"k": o["key"], "p": o["price"], "c": o["currency"]}),
        })

    special = itemshop.list_items(active_only=True)
    bought = dict(ShopItemPurchase.objects.filter(user=user, item__in=special).values_list("item_id", "count")) if special else {}
    items = []
    hall = main_hall_level(user) if special else None
    for it in special:
        try:
            contents = itemshop.contents_for(user, it, hall)
        except (ValueError, TypeError):
            contents = []
        items.append({
            "id": it.id, "title": clean(it.title), "gets": _summary(contents),
            "price_coins": it.price_coins, "price_diamonds": it.price_diamonds, "price_toman": it.price_toman,
            "max_per_user": it.max_per_user or 0, "bought": bought.get(it.id, 0),
        })

    gem = gemkaiju.gem_offer(user)
    if gem and not gem["maxed"]:
        gem = {**gem, "img": species_img(gem["name"], gem["element"], gem["rarity"])}
    ancient = gemkaiju.ancient_offer(user)
    if ancient and not ancient["maxed"]:
        ancient = {**ancient, "img": species_img(ancient["name"], ancient["element"], ancient["rarity"])}

    gate = hall_state(user, "shield_shop")
    shield = {
        "locked": gate["locked"], "req": gate["req"],
        "attack_cost_hours": constants.SHIELD_ATTACK_COST_HOURS,
        "group_attack_cost_hours": constants.GROUP_SHIELD_ATTACK_COST_HOURS,
        "arena_label": constants.ARENA_SHIELD_LABEL,
        "group_label": constants.GROUP_SHIELD_LABEL,
        "arena": {"left": shield_remaining_seconds(user), "tiers": _shield_tiers(constants.SHIELD_SHOP_TIERS)},
        "group": {"left": group_shield_remaining_seconds(user), "tiers": _shield_tiers(constants.GROUP_SHIELD_SHOP_TIERS)},
    }
    # the daily offers, their limits and the gem kaiju all turn over at midnight (game.daily.today_str)
    import datetime

    from django.utils import timezone

    now = timezone.localtime()
    midnight = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "resets_in": max(0, int((midnight - now).total_seconds())),
        "special": offers_payload(user),
        "offers": offers, "items": items, "gem": gem, "ancient": ancient, "shield": shield,
        "gold_packs": [{"idx": i, "gold": p["gold"], "diamonds": p["diamonds"]} for i, p in enumerate(shop.GOLD_PACKS)],
        "img": feature_img("shop"), "img_shield": feature_img("shield_shop"), "img_gold": feature_img("gold_shop"),
        "img_pack": feature_img("item_shop"),
    }


@endpoint()
def store(request, user):
    return _store_payload(user)


def _shield_tiers(table: dict) -> list[dict]:
    return [{"tier": k, "hours": c["hours"], "diamonds": c["diamonds"], "label": clean(c["label"])} for k, c in table.items()]


@endpoint("POST")
def store_buy(request, user, data):
    from bot.handlers.shop import is_quantity_offer
    from game import shop

    shown = unpack(user, "shop_offer", data.get("token"), max_age=SHOWN_OFFER_MAX_AGE)
    key = str(shown.get("k"))
    count = need_int(data, "count", 1, 100_000) if data.get("count") is not None else 1
    if count > 1 and not is_quantity_offer(key):
        raise GameError("این آفر رو فقط تکی می‌شه خرید.")
    offer = shop.buy(user, key, count=count, shown_price=shown.get("p"), shown_currency=shown.get("c"))
    return {
        "title": clean(offer["title"]), "count": offer["count"], "currency": offer["currency"],
        "total_price": offer["total_price"], "notes": [clean(n) for n in offer["notes"]],
        "store": _store_payload(_fresh(user)),
    }


@endpoint("POST")
def store_item(request, user, data):
    from game import itemshop

    result = itemshop.buy(user, need_int(data, "id", 1))
    return {"title": clean(result["title"]), "notes": [clean(n) for n in result["notes"]],
            "store": _store_payload(_fresh(user))}


@endpoint("POST")
def store_gem(request, user, data):
    from game import gemkaiju

    kind = (data.get("kind") or "gem").strip() if isinstance(data, dict) else "gem"
    ref = data.get("ref") if isinstance(data, dict) else None
    result = (gemkaiju.buy_ancient_kaiju if kind == "ancient" else gemkaiju.buy_gem_kaiju)(
        user, ref if isinstance(ref, str) else None)
    return {"creature": creature_list(user, [result["creature"]])[0], "price": result["price"],
            "kind": kind, "title": (result.get("offer") or {}).get("title") or "",
            "store": _store_payload(_fresh(user))}


@endpoint("POST")
def store_shield(request, user, data):
    from game.arena import buy_group_shield, buy_shield

    hall_gate(user, "shield_shop")
    kind = need_str(data, "kind", ("arena", "group"))
    tier = need_str(data, "tier")
    result = (buy_shield if kind == "arena" else buy_group_shield)(user, tier)
    return {"kind": kind, "left": result["remaining"], "store": _store_payload(_fresh(user))}


@endpoint("POST")
def store_gold(request, user, data):
    from game import shop

    bought = shop.buy_gold_pack(user, need_int(data, "idx"))
    return {"gold": bought["gold"], "diamonds": bought["diamonds"]}   # nothing on the shop screen changes


# ── exchange (gold ↔ دی‌ان‌ای) ─────────────────────────────────────────────────────
def _exchange_open(user):
    from game import exchange as ex

    hall_gate(user, "exchange")
    if not ex.ENABLED:
        raise GameError("مبادله فعلاً غیرفعاله.")
    return ex


def _exchange_payload(user, ex) -> dict:
    recycle = hall_state(user, "equip_exchange")
    return {
        "coins": user.coins, "dna": user.dna_fragments,
        "rate_buy": ex.GOLD_PER_DNA_BUY, "rate_sell": ex.GOLD_PER_DNA_SELL, "max_dna": ex.MAX_EXCHANGE_DNA,
        # quick picks: always whole دی‌ان‌ای amounts (to get for buy_dna, to give for buy_gold)
        "presets": {
            "buy_dna": [ex.describe("buy_dna", amt) for amt in ex.PRESET_DNA],
            "buy_gold": [ex.describe("buy_gold", amt) for amt in ex.PRESET_SELL],
        },
        "recycle": {"locked": recycle["locked"], "req": recycle["req"]},
        "img": feature_img("exchange"),
    }


@endpoint()
def exchange_panel(request, user):
    return _exchange_payload(user, _exchange_open(user))


@endpoint()
def exchange_preview(request, user):
    """?direction=buy_dna|buy_gold&amount=N&unit=dna — N is always دی‌ان‌ای: what the player gets
    (buy_dna) or gives (buy_gold). Without `unit` (an app page opened before 2026-12-21) buy_gold
    still reads N as gold to receive."""
    ex = _exchange_open(user)
    direction = need_str(request.GET, "direction", ex.DIRECTIONS)
    amount = need_int(request.GET, "amount", 1, 10**12)
    old_gold = direction == "buy_gold" and request.GET.get("unit") != "dna"
    deal = ex.describe(direction, ex.dna_for_gold(amount) if old_gold else amount)
    if direction == "buy_dna":
        enough = user.coins >= deal["gold"]
    else:
        enough = user.dna_fragments >= deal["dna"]
    return {**deal, "enough": enough}


@endpoint("POST")
def exchange_do(request, user, data):
    ex = _exchange_open(user)
    result = ex.exchange(user, need_str(data, "direction", ex.DIRECTIONS), need_int(data, "dna", 1), via="mini")
    return {"direction": result["direction"], "dna": result["dna"], "gold": result["gold"],
            "exchange": _exchange_payload(_fresh(user), ex)}


# ── gear recycling (legendary / mythic gear → genetic-box tickets) ────────────
def _recycle_payload(user) -> dict:
    from game.equipment import exchangeable_equipment, ticket_value

    items = []
    for it in exchangeable_equipment(user):
        row = item_dict(it)
        row["tickets"] = ticket_value(it)
        items.append(row)
    return {
        "tickets": user.biocrate_tickets, "items": items,
        "values": [{"rarity": r, "tickets": v} for r, v in constants.EQUIP_TICKET_VALUE.items()],
        "img": feature_img("equip_exchange"),
    }


@endpoint()
def recycle_panel(request, user):
    hall_gate(user, "equip_exchange")
    return _recycle_payload(user)


@endpoint("POST")
def recycle_do(request, user, data):
    from game.equipment import exchange_for_tickets

    hall_gate(user, "equip_exchange")
    raw = data.get("ids")
    if not isinstance(raw, list) or not raw or len(raw) > 2000:
        raise GameError("چیزی انتخاب نکردی.")
    try:
        ids = [int(i) for i in raw]
    except (TypeError, ValueError):
        raise GameError("درخواست ناقصه.")
    result = exchange_for_tickets(user, ids)  # filters by owner / unequipped / ticket-worthy
    return {"tickets": result["tickets"], "count": result["count"], "total": result["total"],
            "recycle": _recycle_payload(_fresh(user))}


# ── energy ────────────────────────────────────────────────────────────────────
def _energy_payload(user) -> dict:
    from game.energy import (
        apply_refill_escalate,
        get_energy_regen_interval_seconds,
        refill_cost_for_amount,
        refill_quote,
        seconds_until_next_point,
    )
    from game.subscription import is_subscription_active

    quote = refill_quote(user)  # syncs in memory; caller doesn't need to save
    mult = int(quote.get("escalate_mult") or 1)
    cost = (
        quote["cost"] if quote["needed"] > 0
        else apply_refill_escalate(refill_cost_for_amount(quote["max_energy"]), mult)
    )
    return {
        "energy": quote["energy"], "max_energy": quote["max_energy"],
        "needed": quote["needed"],
        "next_in": 0 if quote["energy"] >= quote["max_energy"] else seconds_until_next_point(user),
        "regen_seconds": round(get_energy_regen_interval_seconds(user)),
        "cost": cost, "diamonds": user.diamonds,
        "subscriber": is_subscription_active(user),
        "gold": bool(quote.get("gold")),
        "half_amount": int(quote.get("half_amount") or 0),
        "half_cost": int(quote.get("half_cost") or 0),
        "escalate_mult": mult,
        "show_escalate": bool(quote.get("show_escalate")),
        "escalate_hint": quote.get("escalate_hint") or "",
        "base_max": constants.MAX_ENERGY, "sub_max": constants.MAX_ENERGY_SUBSCRIBER,
    }


@endpoint()
def energy_panel(request, user):
    return _energy_payload(user)


@endpoint("POST")
def energy_refill(request, user, data):
    from game.energy import refill_energy

    half = bool(data.get("half"))
    result = refill_energy(user, half=half)
    return {"cost": result["cost"], "energy": result["energy"],
            "needed": result.get("needed", 0), "filled": result.get("filled", 0),
            "half": half, "panel": _energy_payload(_fresh(user))}


# ── real-money store: packs, preset packages, VIP, custom amount (game/purchase.py) ──
# The bot's «خرید الماس» flow, unchanged: an order is a PurchaseRequest «awaiting_receipt»; the
# player pays card-to-card and sends the receipt PHOTO in the bot chat, where the bot's receipt
# handler finds the request by user (it looks back RECEIPT_WINDOW_H hours) and the owner approves.
RECEIPT_WINDOW_H = 2
# ready-made packages, priced by the owner's per-unit prices (nothing here sets a price)
PRESETS = {
    "diamonds": [(100, "مشت الماس"), (250, "کیسه‌ی الماس"), (500, "صندوق الماس"), (1000, "ویترین الماس"), (2500, "گنجینه‌ی الماس")],
    "coins": [(500_000, "کیسه‌ی طلا"), (1_000_000, "کوزه‌ی طلا"), (2_500_000, "صندوق طلا"), (5_000_000, "گاوصندوق طلا"), (10_000_000, "کوه طلا")],
    "dna": [(10_000, "ویال دی‌ان‌ای"), (25_000, "سه‌ویال دی‌ان‌ای"), (50_000, "کیف دی‌ان‌ای"), (100_000, "راکتور دی‌ان‌ای")],
}
PRESET_ART = {"diamonds": "diamond", "coins": "gold", "dna": "dna"}


def _pack_art(p: dict) -> str:
    kinds = [r for r in ("coins", "dna", "diamonds") if p[r]]
    if len(kinds) != 1:
        return "img/pack_bundle.jpg"
    res = kinds[0]
    sizes = [a for a, _n in PRESETS[res]]
    idx = sum(1 for a in sizes if p[res] >= a)                  # bigger pack → bigger pile
    return f"img/{PRESET_ART[res]}_{max(1, min(idx, len(sizes)))}.jpg"


def _vip_data(user) -> dict:
    from game.battlepass import gold_skin_perk
    from game.subscription import SUBSCRIPTION_TIERS, effective_price, get_subscription_info, upgrade_quote

    info, skin = get_subscription_info(user), gold_skin_perk()
    return {
        "active": info["is_active"], "tier": info["tier"], "tier_name": info["tier_name"],
        "until": int(info["until"].timestamp()) if info["is_active"] and info["until"] else None,
        "days_left": info["days_left"], "hours_left": info["hours_left"],
        "upgrade": (lambda q: q and {k: q[k] for k in ("price", "full", "off", "days")})(upgrade_quote(user)),   # silver → gold
        "tiers": [{
            "key": cfg["key"], "name": cfg["name"], "price_toman": effective_price(cfg["key"])[0],
            "list_price": cfg["price_toman"], "discount": (lambda d: d.percent if d else 0)(effective_price(cfg["key"])[2]),
            "days": cfg["duration_days"],
            "perks": [clean(p) for p in cfg["perks"][:2] + ([skin] if skin and cfg["key"] == "gold" else []) + cfg["perks"][2:]],
        } for cfg in SUBSCRIPTION_TIERS.values()],
        "img": feature_img("subscription"),
    }


@endpoint()
def vip(request, user):
    return _vip_data(user)


def _pending(user):
    import datetime

    from django.utils import timezone

    from bio_lab.models import PurchaseRequest

    since = timezone.now() - datetime.timedelta(hours=RECEIPT_WINDOW_H)
    # awaiting_payment = open Zibal checkout; treat as an open order so returning
    # from the gateway doesn't look like "no order"
    return (
        PurchaseRequest.objects.filter(
            user=user,
            status__in=("awaiting_receipt", "awaiting_payment"),
            created_at__gte=since,
        )
        .order_by("-id")
        .first()
    )


def _pay_info(req, user=None) -> dict:
    from config import get_bot_username
    from game import botconfig, discounts, purchase, store_credit

    card, holder = botconfig.get_buy_card()
    credit = 0
    if user is not None:
        credit = store_credit.balance(user)
    elif req is not None:
        from bio_lab.models import User
        u = User.objects.filter(id=req.user_id).only("store_credit_toman").first()
        credit = store_credit.balance(u) if u else 0
    price, topup = int(req.price_toman or 0), purchase.is_topup(req)
    out = {
        "id": req.id,
        "summary": clean(purchase.request_summary(req)),
        "price": price,
        "card": card,
        "holder": holder,
        "zibal": botconfig.zibal_ready(),
        "bot": get_bot_username() or None,
        "hours": RECEIPT_WINDOW_H,
        "code": req.discount_code, "off": req.discount_off,
        "codes": not topup and (bool(req.discount_code) or discounts.any_live()),
        "topup": topup,   # the app watches the wallet instead of waiting for goods
    }
    # Only expose credit when the player actually has some — keep it off empty wallets.
    if credit > 0:
        out["store_credit"] = credit
        out["can_pay_credit"] = not topup and credit >= price > 0
    return out


@endpoint()
def paid(request, user):
    """The store page: is it open, owner packs, ready-made packages, VIP, the custom builder."""
    from game import botconfig, purchase

    botconfig.refresh_cache()   # prices / card / packs are set from the bot (another process)
    prices = botconfig.get_buy_prices()
    minimum = botconfig.get_buy_min()
    custom = botconfig.inbot_purchase_ready()
    link = botconfig.get_buy_link()
    packs = [dict(p, contents=clean(p["contents"]), img=_pack_art(p)) for p in purchase.list_active_packs()] \
        if botconfig.packs_ready() else []
    from game import globalsale, itemshop, paid_offers
    from game.buildings import main_hall_level

    sale = globalsale.active_sync()
    presets = []
    if custom:
        for res, rows in PRESETS.items():
            for i, (amount, name) in enumerate(rows, 1):
                list_price = round(amount * prices[res])
                price = globalsale.apply(list_price, sale)
                if prices[res] > 0 and price >= minimum and amount <= purchase.MAX_UNITS[res]:
                    presets.append({
                        "res": res, "amount": amount, "name": name, "price": price,
                        "list_price": list_price,
                        "discount": sale.percent if sale and price < list_price else 0,
                        "img": f"img/{PRESET_ART[res]}_{min(i, 5 if res != 'dna' else 4)}.jpg",
                    })
    deals = paid_offers.list_for_user(user)
    for bucket in deals.values():
        for d in bucket:
            d["gets"] = _summary(d["contents"])   # with the word «الماس»: the app strips the 💎
            d["title"] = clean(d["title"])
    pending = _pending(user)
    pay_ok = bool(botconfig.get_buy_card()[0]) or botconfig.zibal_ready()
    ready = botconfig.store_ready() or (pay_ok and paid_offers.any_live())
    sale_info = None
    if sale is not None:
        sale_info = {
            "percent": sale.percent,
            "reason": (sale.reason or "").strip(),
            "ends_in": max(0, int((sale.ends_at - timezone.now()).total_seconds())),
        }
    from game import store_credit

    credit = store_credit.balance(user)
    payload = {
        "ready": ready, "custom": custom, "min": minimum,
        "link": {"url": link[0], "title": clean(link[1])} if link else None,
        "prices": prices, "steps": purchase.STEP, "max": purchase.MAX_UNITS,
        "packs": packs, "presets": presets, "vip": _vip_data(user),
        "offers": offers_payload(user),
        "deals": deals,
        "hall_note": itemshop.hall_note(main_hall_level(user)) if any(deals.values()) or itemshop.active_offers(user) else "",
        "sale": sale_info,
        "zibal": botconfig.zibal_ready(),
        "card": bool(botconfig.get_buy_card()[0]),
        "pending": {"summary": clean(purchase.request_summary(pending)), "price": pending.price_toman} if pending else None,
        "banner": "img/store_banner.jpg",
    }
    if credit > 0:
        payload["store_credit"] = credit
    return payload


@endpoint("POST")
def paid_order(request, user, data):
    """Place an order (pack / ready-made package / VIP / custom amount) and get pay info;
    the bot also DMs card/receipt instructions when a card is configured."""
    from game import botconfig, purchase

    botconfig.refresh_cache()
    card, _holder = botconfig.get_buy_card()
    if not card and not botconfig.zibal_ready():
        raise GameError("پرداخت فعلاً فعال نیست — کارت یا درگاه بانکی ثبت نشده.")
    kind = need_str(data, "kind", ("pack", "preset", "vip", "custom", "item"))
    if kind == "vip":
        req = purchase.create_subscription_pending(user, need_str(data, "tier"))
    elif kind == "item":   # a real-money «پیشنهاد ویژه» / بسته‌ی ویژه (ShopItem.price_toman)
        req = purchase.create_item_pending(user, need_int(data, "id", 1))
    else:
        if not botconfig.store_ready():
            raise GameError("خرید درون‌برنامه‌ای الان فعال نیست.")
        if kind == "pack":
            req = purchase.create_pack_pending(user, need_int(data, "id", 1))
        elif kind == "preset":
            res = need_str(data, "res", tuple(PRESETS))
            amount = need_int(data, "amount", 1)
            if amount not in {a for a, _n in PRESETS[res]}:
                raise GameError("این بسته وجود نداره.")
            req = purchase.create_pending(user, **{"coins": 0, "dna": 0, "diamonds": 0, res: amount})
        else:
            amt = {r: need_int(data, r, 0, purchase.MAX_UNITS[r]) if data.get(r) not in (None, "") else 0 for r in ("coins", "dna", "diamonds")}
            req = purchase.create_pending(user, **amt)
    # Immediate DM from this web process (don't wait for the bot outbox tick),
    # plus an outbox backup so the bot can re-send with its keyboard.
    if card:
        purchase.deliver_receipt_card(user.id, req)
    return _pay_info(req, user)


@endpoint("POST")
def paid_zibal(request, user, data):
    """Start Zibal checkout for the player's open order; returns ``{url}``."""
    from game import botconfig, purchase

    botconfig.refresh_cache()
    req = _pending(user)
    if req is None:
        # allow explicit pid from the pay sheet
        pid = data.get("id") or data.get("pid")
        if pid:
            from bio_lab.models import PurchaseRequest
            req = PurchaseRequest.objects.filter(id=int(pid), user=user).first()
    if req is None:
        raise GameError("سفارش بازی نداری؛ اول سفارش رو ثبت کن.")
    result = purchase.start_zibal(req.id, user_id=user.id)
    return {"url": result["url"], "id": result["req_id"], "track_id": result["track_id"]}


@endpoint()
def paid_status(request, user):
    """Has the money of this order arrived? The app asks while the player is at the bank's page."""
    from bio_lab.models import PurchaseRequest

    raw = request.GET.get("id") or ""
    status = PurchaseRequest.objects.filter(id=int(raw), user=user).values_list("status", flat=True).first() if raw.isdecimal() and len(raw) < 12 else None
    return {"status": status or "gone", "paid": status == "approved"}


@endpoint("POST")
def paid_credit(request, user, data):
    """Pay the open order fully from store credit (only when balance covers price)."""
    from game import purchase

    req = _pending(user)
    if req is None:
        pid = data.get("id") or data.get("pid")
        if pid:
            from bio_lab.models import PurchaseRequest
            req = PurchaseRequest.objects.filter(id=int(pid), user=user).first()
    if req is None:
        raise GameError("سفارش بازی نداری؛ اول سفارش رو ثبت کن.")
    res = purchase.pay_with_store_credit(req.id, user_id=user.id)
    try:
        purchase.announce_purchase_approved(res, method="credit")
    except Exception:
        pass
    return {
        "ok": True,
        "id": res.get("req_id"),
        "summary": clean(res.get("summary") or ""),
        "price": int(res.get("price") or 0),
    }


@endpoint()
def paid_card(request, user):
    """The card again for the player's open order (the «پرداخت و ارسال رسید» callout)."""
    req = _pending(user)
    if req is None:
        raise GameError("سفارش بازی نداری؛ اگه رسید فرستادی، منتظر تأیید باش.")
    return _pay_info(req, user)


@endpoint("POST")
def paid_code(request, user, data):
    """Put a discount code on the open order, or take it off with an empty one."""
    from game import botconfig, discounts, purchase

    req_id, code = need_int(data, "id", 1), str(data.get("code") or "")[:64]
    req = discounts.apply(req_id, user.id, code) if code.strip() else discounts.remove(req_id, user.id)
    if botconfig.get_buy_card()[0]:   # the card message in the chat still says the old amount
        purchase.deliver_receipt_card(user.id, req)
    return _pay_info(req, user)


@endpoint("POST")
def paid_cancel(request, user, data):
    """Cancel the open awaiting-receipt draft (before a photo was sent)."""
    from game import purchase

    if not purchase.cancel_awaiting(user):
        raise GameError("سفارش بازی برای لغو نیست.")
    return {"ok": True}


routes = [
    ("badge/", badge),
    ("boxes/", boxes),
    ("boxes/open/", box_open),
    ("boxes/melt/", box_melt),
    ("boxes/diamond/", box_diamond),
    ("boxes/diamond_bulk/", box_diamond_bulk),
    ("store/", store),
    ("store/buy/", store_buy),
    ("store/item/", store_item),
    ("offers/", offers),            # GET  the «پیشنهاد ویژه» packs (popup, home bubble, shop top)
    ("store/gem/", store_gem),
    ("store/shield/", store_shield),
    ("store/gold/", store_gold),
    ("exchange/", exchange_panel),
    ("exchange/preview/", exchange_preview),
    ("exchange/do/", exchange_do),
    ("recycle/", recycle_panel),
    ("recycle/do/", recycle_do),
    ("energy/", energy_panel),
    ("energy/refill/", energy_refill),
    ("vip/", vip),
    ("paid/", paid),                # GET  the real-money store
    ("paid/order/", paid_order),    # POST place an order → card to pay (+ the bot DMs it)
    ("paid/card/", paid_card),      # GET  the card again for the open order
    ("paid/zibal/", paid_zibal),    # POST start Zibal gateway → {url}
    ("paid/status/", paid_status),  # GET  ?id= has this order been paid?
    ("paid/credit/", paid_credit),  # POST pay with store credit → {ok}
    ("paid/code/", paid_code),      # POST {id, code} discount code on the open order ("" = take it off)
    ("paid/cancel/", paid_cancel),  # POST cancel awaiting-receipt / awaiting-payment draft
]

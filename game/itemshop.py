"""Owner-authored shop items and packs.

The owner builds offers from the admin panel by sending a short spec (see
parse_spec below); players buy them from «🛍 آیتم‌های ویژه» in the shop. An item's
`contents` is a list of reward components, so a single mythic creature and a big
multi-part «pack» use exactly the same machinery — a pack is just an item with more
than one component.
"""

from __future__ import annotations

import json
import random

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Creature, Equipment, ShopItem, User
from game import constants
from game.creature import GameError, InsufficientGoldError

# ── rarity / element / slot vocab (accept English keys + common Persian aliases) ──
_RARITY_ALIASES = {
    "common": "common", "معمولی": "common",
    "rare": "rare", "نایاب": "rare",
    "epic": "epic", "حماسی": "epic",
    "legendary": "legendary", "افسانه‌ای": "legendary", "افسانه": "legendary",
    "mythic": "mythic", "اساطیری": "mythic",
}
_ELEMENT_ALIASES = {
    "fire": "fire", "آتش": "fire",
    "water": "water", "آب": "water",
    "earth": "earth", "خاک": "earth",
    "electric": "electric", "الکتریسیته": "electric", "برق": "electric",
    "crystal": "crystal", "کریستال": "crystal", "بلور": "crystal",
    "plasma": "plasma", "پلاسما": "plasma",
}
_SLOT_ALIASES = {
    "weapon": "weapon", "سلاح": "weapon",
    "armor": "armor", "زره": "armor",
    "rune": "rune", "طلسم": "rune",
    "offhand": "offhand", "غلاف": "offhand",
}
_COIN_WORDS = {"سکه", "طلا", "coins", "coin", "gold"}
_DIAMOND_WORDS = {"جم", "الماس", "diamonds", "diamond", "gem", "gems"}
_DNA_WORDS = {"dna", "دی‌ان‌ای", "دی‌ان‌آی", "دیان‌ای"}


def _to_int(tok: str) -> int | None:
    # tolerate Persian digits
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
    tok = tok.translate(trans)
    return int(tok) if tok.lstrip("-").isdigit() else None


def parse_spec(text: str) -> dict:
    """Parse the owner's item spec into {title, emoji, price_coins, price_diamonds,
    contents}. Raises GameError with a helpful message on any bad line.

    Format (one item per message):
        <title>
        قیمت: 19000 جم            (or: 5000 سکه 50 جم — either/both, any order)
        سکه 10000                 (content lines, one component each)
        جم 25
        dna 200
        کارت 60 3                 (speedup: minutes [count])
        هیولا mythic fire         (creature: rarity [element])
        تجهیزات weapon legendary  (equipment: slot rarity)
    """
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if len(lines) < 2:
        raise GameError(
            "قالب ناقصه. حداقل دو خط لازمه: خط اول عنوان، خط دوم قیمت. "
            "بعدش هر خط یه محتوا (مثل «سکه 10000» یا «هیولا mythic fire»)."
        )

    title = lines[0][:64]
    emoji = "🎁"
    # allow a leading emoji in the title line: "🐉 اژدهای اساطیری"
    if title and title.split()[0] and not title.split()[0].isascii() and len(title.split()[0]) <= 4:
        maybe = title.split()[0]
        if any(ord(ch) > 0x2600 for ch in maybe):
            emoji = maybe
            title = title[len(maybe):].strip() or title

    price_coins = 0
    price_diamonds = 0
    price_line = lines[1].replace("قیمت", " ").replace(":", " ").replace("price", " ")
    ptoks = price_line.split()
    i = 0
    while i < len(ptoks):
        n = _to_int(ptoks[i])
        if n is not None and i + 1 < len(ptoks):
            unit = ptoks[i + 1].lower()
            if unit in _COIN_WORDS:
                price_coins = n
            elif unit in _DIAMOND_WORDS:
                price_diamonds = n
            i += 2
            continue
        i += 1
    if price_coins <= 0 and price_diamonds <= 0:
        raise GameError(
            "خط قیمت رو نفهمیدم. مثال: «قیمت: 19000 جم» یا «قیمت: 5000 سکه 50 جم»."
        )

    contents = [_parse_content_line(ln) for ln in lines[2:]]
    if not contents:
        raise GameError("حداقل یه خط محتوا لازمه (مثل «سکه 10000» یا «تجهیزات weapon legendary»).")

    return {
        "title": title, "emoji": emoji,
        "price_coins": price_coins, "price_diamonds": price_diamonds,
        "contents": contents,
    }


def parse_price_line(text: str) -> tuple[int, int]:
    """Parse a free-form price like «5000 سکه 50 جم» → (coins, diamonds). Raises
    GameError if no valid price is found. Used by the inline admin builder."""
    toks = text.replace("قیمت", " ").replace(":", " ").replace("price", " ").split()
    coins = diamonds = 0
    i = 0
    while i < len(toks):
        n = _to_int(toks[i])
        if n is not None and i + 1 < len(toks):
            unit = toks[i + 1].lower()
            if unit in _COIN_WORDS:
                coins = max(0, n)
            elif unit in _DIAMOND_WORDS:
                diamonds = max(0, n)
            i += 2
            continue
        i += 1
    if coins <= 0 and diamonds <= 0:
        raise GameError("قیمت رو نفهمیدم. مثال: «5000 سکه» یا «19000 جم» یا «5000 سکه 50 جم».")
    return coins, diamonds


OFFER_CHEST_SOURCE = "offer"   # reward_chests source of the boxes inside a shop pack

# «پیشنهاد ویژه» (ShopItem.is_offer …): the owner's builder keeps it in draft["offer"] =
# {"on": bool, "ends": unix time | None, "discount": 0-90, "art": picture key}
OFFER_FIELDS = ("is_offer", "offer_ends_at", "offer_discount", "offer_art")
OFFER_ARTS = ("gold_5", "gold_4", "hub_chests", "hub_boxes", "hub_vip", "hub_energy", "hub_fusion", "hub_shop", "hub_dungeon", "hub_pass")


def plain_emoji(text: str | None) -> str:
    """An item's emoji as one short plain glyph. The bot's builder starts from a `<tg-emoji …>` tag,
    which is longer than the column: PostgreSQL refused the whole item."""
    import re

    return re.sub(r"<[^>]*>?", "", str(text or "")).strip()[:8] or "🎁"


def _offer_fields(draft: dict) -> dict:
    import datetime

    o = draft.get("offer") or {}
    ends = o.get("ends")
    return {
        "is_offer": bool(o.get("on")),
        "offer_ends_at": datetime.datetime.fromtimestamp(ends, tz=datetime.timezone.utc) if ends else None,
        "offer_discount": max(0, min(90, int(o.get("discount") or 0))),
        "offer_art": o.get("art") if o.get("art") in OFFER_ARTS else "",
    }


def active_offers(user: User) -> list[dict]:
    """The «پیشنهاد ویژه» packs this player can still buy right now, soonest-ending first:
    active, flagged as an offer, not past their end, and under the player's purchase limit."""
    from django.db.models import Q

    from bio_lab.models import ShopItemPurchase

    now = timezone.now()
    # Cadence deals (daily/weekly) live in paid_offers.list_for_user — keeping them here
    # duplicated the card without period-cap / purchased state, so players could tap a
    # sold-out deal from «پیشنهاد ویژه» and get a bare GameError.
    items = list(
        ShopItem.objects.filter(is_active=True, is_offer=True)
        .filter(Q(offer_cadence="") | Q(offer_cadence__isnull=True))
        .filter(Q(offer_ends_at__isnull=True) | Q(offer_ends_at__gt=now))
        .order_by("offer_ends_at", "sort_order", "id")
    )
    bought = dict(ShopItemPurchase.objects.filter(user=user, item__in=items).values_list("item_id", "count")) if items else {}
    out = []
    for it in items:
        n = bought.get(it.id, 0)
        if it.max_per_user and n >= it.max_per_user:
            continue
        was = (lambda price: int(round(price / (1 - it.offer_discount / 100))) if it.offer_discount and price else 0)
        out.append({"item": it, "bought": n, "was_coins": was(it.price_coins), "was_diamonds": was(it.price_diamonds),
                    "was_toman": was(it.price_toman),
                    "ends_in": max(0, int((it.offer_ends_at - now).total_seconds())) if it.offer_ends_at else None})
    return out


def create_item_from_draft(draft: dict) -> ShopItem:
    return ShopItem.objects.create(
        title=draft["title"][:64], emoji=plain_emoji(draft.get("emoji")),
        price_coins=draft.get("price_coins", 0), price_diamonds=draft.get("price_diamonds", 0),
        price_toman=draft.get("price_toman", 0),
        contents_json=json.dumps(draft["contents"], ensure_ascii=False),
        max_per_user=max(0, int(draft.get("max_per_user", 0))),
        **_offer_fields(draft),
    )


def update_item_from_draft(item_id: int, draft: dict) -> ShopItem:
    """Re-save an existing shop item from an edited draft (button-driven edit flow)."""
    item = ShopItem.objects.filter(id=item_id).first()
    if item is None:
        raise GameError("این آیتم دیگه وجود نداره.")
    item.title = draft["title"][:64]
    item.emoji = plain_emoji(draft.get("emoji"))
    item.price_coins = draft.get("price_coins", 0)
    item.price_diamonds = draft.get("price_diamonds", 0)
    item.price_toman = draft.get("price_toman", 0)
    item.contents_json = json.dumps(draft["contents"], ensure_ascii=False)
    item.max_per_user = max(0, int(draft.get("max_per_user", 0)))
    for k, v in _offer_fields(draft).items():
        setattr(item, k, v)
    item.save(update_fields=["title", "emoji", "price_coins", "price_diamonds", "price_toman",
                             "contents_json", "max_per_user", *OFFER_FIELDS])
    return item


def item_to_draft(item: ShopItem) -> dict:
    """Load an existing item back into the builder-draft shape so the owner can edit it
    with the same button flow, then re-save (draft carries edit_id)."""
    return {
        "title": item.title, "emoji": item.emoji or "🎁",
        "price_coins": item.price_coins, "price_diamonds": item.price_diamonds, "price_toman": item.price_toman,
        "contents": json.loads(item.contents_json), "max_per_user": item.max_per_user,
        "edit_id": item.id,
        "offer": {"on": item.is_offer, "ends": item.offer_ends_at.timestamp() if item.offer_ends_at else None,
                  "discount": item.offer_discount, "art": item.offer_art},
    }


def _parse_content_line(line: str) -> dict:
    toks = line.split()
    head = toks[0].lower()
    rest = toks[1:]

    if head in _COIN_WORDS:
        n = _to_int(rest[0]) if rest else None
        if not n or n <= 0:
            raise GameError(f"مقدار سکه توی «{line}» درست نیست.")
        return {"type": "coins", "amount": n}
    if head in _DIAMOND_WORDS:
        n = _to_int(rest[0]) if rest else None
        if not n or n <= 0:
            raise GameError(f"مقدار جم توی «{line}» درست نیست.")
        return {"type": "diamonds", "amount": n}
    if head in _DNA_WORDS:
        n = _to_int(rest[0]) if rest else None
        if not n or n <= 0:
            raise GameError(f"مقدار دی‌ان‌ای توی «{line}» درست نیست.")
        return {"type": "dna", "amount": n}
    if head in ("کارت", "speedup", "سرعت"):
        minutes = _to_int(rest[0]) if rest else None
        if minutes not in constants.SPEEDUP_MINUTES:
            raise GameError(
                f"دقیقه‌ی کارت سرعت توی «{line}» نامعتبره. یکی از این‌ها: "
                + "، ".join(str(m) for m in constants.SPEEDUP_MINUTES)
            )
        count = _to_int(rest[1]) if len(rest) > 1 else 1
        return {"type": "speedup", "minutes": minutes, "count": max(1, count or 1)}
    if head in ("هیولا", "creature", "کایجو"):
        if not rest or rest[0] not in _RARITY_ALIASES:
            raise GameError(f"نایابیِ هیولا توی «{line}» نامعتبره (مثل mythic/اساطیری).")
        rarity = _RARITY_ALIASES[rest[0]]
        element = None
        name_toks = rest[1:]
        if name_toks and name_toks[0] in _ELEMENT_ALIASES:
            element = _ELEMENT_ALIASES[name_toks[0]]
            name_toks = name_toks[1:]
        # anything left over is a custom name: «هیولا mythic fire اژدهای آتش»
        name = " ".join(name_toks).strip() or None
        return {"type": "creature", "rarity": rarity, "element": element, "name": name}
    if head in ("تجهیزات", "equipment", "آیتم", "item"):
        if len(rest) < 2 or rest[0] not in _SLOT_ALIASES or rest[1] not in _RARITY_ALIASES:
            raise GameError(f"تجهیزات توی «{line}» باید به شکل «تجهیزات [اسلات] [نایابی]» باشه.")
        # anything after slot+rarity is a custom name: «تجهیزات weapon legendary شمشیر مرگ»
        name = " ".join(rest[2:]).strip() or None
        return {"type": "equipment", "slot": _SLOT_ALIASES[rest[0]], "rarity": _RARITY_ALIASES[rest[1]], "name": name}
    if head in ("خاکه", "خاکه‌ی", "metal_dust", "dust"):
        n = _to_int(rest[0]) if rest else None
        if not n or n <= 0:
            raise GameError(f"مقدار خاکه توی «{line}» درست نیست.")
        return {"type": "metal_dust", "amount": n}
    if head in ("خرده", "خرده‌ی", "star_shards", "shard", "shards"):
        n = _to_int(rest[0]) if rest else None
        if not n or n <= 0:
            raise GameError(f"مقدار خرده‌ی ستاره توی «{line}» درست نیست.")
        return {"type": "star_shards", "amount": n}
    if head in ("هسته", "هسته‌ی", "star_cores", "core", "cores"):
        n = _to_int(rest[0]) if rest else None
        if not n or n <= 0:
            raise GameError(f"مقدار هسته‌ی ستاره توی «{line}» درست نیست.")
        return {"type": "star_cores", "amount": n}

    raise GameError(
        f"خط «{line}» رو نشناختم. کلمه‌های مجاز: سکه، جم، dna، کارت، هیولا، تجهیزات، خاکه، خرده، هسته."
    )


def _rarity_word(rarity: str) -> str:
    """«اساطیری» from «🔴 اساطیری» — summaries shouldn't repeat the emoji+word twice."""
    label = constants.RARITY_LABELS.get(rarity, rarity)
    parts = label.split(maxsplit=1)
    return parts[-1] if parts else rarity


# ── offers by main hall (owner 2027-01-01) ────────────────────────────────────
# An offer is written for the highest hall. These parts of it are smaller below that
# (constants.offer_hall_scale); everything else is the same for everybody.
HALL_SCALED = ("coins", "dna")


def is_deal(item: ShopItem) -> bool:
    return bool(item.price_toman or item.is_offer)


def at_hall(contents: list[dict], hall: int) -> list[dict]:
    """What a player with this main hall gets from contents written for the highest one."""
    scale = constants.offer_hall_scale(hall)
    return [{**c, "amount": max(1, round(c["amount"] * scale))} if c["type"] in HALL_SCALED else c for c in contents]


def contents_for(user: User, item: ShopItem, hall: int | None = None) -> list[dict]:
    """What THIS player gets from the item: the one way to show, order or pay its contents.
    `hall`: their main hall, when the caller already knows it."""
    contents = json.loads(item.contents_json or "[]")
    if not is_deal(item) or not any(c["type"] in HALL_SCALED for c in contents):
        return contents
    if hall is None:
        from game.buildings import main_hall_level

        hall = main_hall_level(user)
    return at_hall(contents, hall)


def hall_note(hall: int) -> str:
    """The line under a list of offers; "" when the player already gets everything."""
    scale, top = constants.offer_hall_scale(hall), constants.building_max_level(constants.MAIN_BUILDING)
    if scale >= 1:
        return ""
    return f"طلا و دی‌ان‌ای افرها با تالار مِهر بیشتر می‌شه: سطح {max(1, hall)} = {round(scale * 100)}٪ · سطح {top} = 100٪"


# ── rendering ─────────────────────────────────────────────────────────────────
def content_summary(contents: list[dict]) -> str:
    """One line for shop cards. Identical lines collapse to ``N× …`` so two mythic
    picks read as «۲× اساطیری دلخواه», not «هیولای اساطیری + هیولای اساطیری»."""
    ordered: list[tuple[str, int]] = []
    index: dict[str, int] = {}

    def add(label: str, n: int = 1) -> None:
        n = max(1, int(n or 1))
        if label in index:
            i = index[label]
            ordered[i] = (label, ordered[i][1] + n)
        else:
            index[label] = len(ordered)
            ordered.append((label, n))

    for c in contents:
        t = c["type"]
        if t == "coins":
            add(f"{c['amount']:,} طلا")
        elif t == "diamonds":
            add(f"{c['amount']} 💎")
        elif t == "dna":
            add(f"{c['amount']:,} دی‌ان‌ای")
        elif t == "energy":
            add("انرژی کامل")
        elif t == "xp_capsule":
            cap = constants.XP_CAPSULES.get(c.get("tier"), {})
            add(f"{cap.get('emoji', '🧪')} {cap.get('label', 'کپسول اکسپی')} (غذای هیولا)", c.get("count", 1))
        elif t == "speedup":
            add(f"کارت سرعت {c['minutes']} دقیقه", c["count"])
        elif t == "creature_pick":
            add(f"{_rarity_word(c.get('rarity') or 'mythic')} دلخواه", c.get("count", 1))
        elif t == "creature":
            el = f" {constants.ELEMENT_WORDS[c['element']]}" if c.get("element") else ""
            nm = f" «{c['name']}»" if c.get("name") else ""
            add(f"هیولای {_rarity_word(c['rarity'])}{el}{nm}")
        elif t == "equipment":
            nm = f" «{c['name']}»" if c.get("name") else ""
            add(f"{constants.EQUIPMENT_SLOT_LABELS[c['slot']]} {_rarity_word(c['rarity'])}{nm}")
        elif t in EXTRA_TYPES:
            add(extra_label(c))
    out = []
    for label, n in ordered:
        # extra_label for chests already embeds its own «N× …»
        if n > 1 and not label[:1].isdigit():
            out.append(f"{n}× {label}")
        else:
            out.append(label)
    return " + ".join(out) or "—"


# Contents only a real-money pack used to lack: prize boxes (opened by the player), VIP days,
# dungeon keys, shadow cores, and pick-your-species tickets. Granted by grant_contents.
EXTRA_TYPES = (
    "chest", "vip", "dungeon_keys", "shadow_cores", "creature_pick", "skin",
    "cosmic_fragments", "metal_dust", "star_shards", "star_cores",
)


def extra_label(c: dict) -> str:
    t = c["type"]
    if t == "skin":
        from game import skin_sales

        return skin_sales.title(c["key"])
    if t == "chest":
        from game.arena_chests import ARENA_CHEST_TIERS

        tier = c["tier"]
        # accept legacy alias used in copy («omega») → arena key «mega»
        if tier == "omega":
            tier = "mega"
        return f"{c.get('count', 1)}× {ARENA_CHEST_TIERS[tier]['name']}"
    if t == "vip":
        from game.subscription import SUBSCRIPTION_TIERS

        return f"{SUBSCRIPTION_TIERS[c['tier']]['name']} {c['days']} روزه"
    if t == "dungeon_keys":
        return f"{c['amount']} کلید سیاه‌چال"
    if t == "creature_pick":
        n = max(1, int(c.get("count", 1)))
        return f"{n}× {_rarity_word(c.get('rarity') or 'mythic')} دلخواه"
    if t == "cosmic_fragments":
        return f"{c['amount']:,} تکه‌ی کیهان"
    if t == "metal_dust":
        return f"{c['amount']:,} خاکه‌ی فلز"
    if t == "star_shards":
        return f"{c['amount']:,} خرده‌ی ستاره"
    if t == "star_cores":
        return f"{c['amount']:,} هسته‌ی ستاره"
    return f"{c['amount']} هسته‌ی سایه"


def price_text(item: ShopItem) -> str:
    if item.price_toman:
        return f"{item.price_toman:,} تومان"
    bits = []
    if item.price_coins:
        bits.append(f"{item.price_coins:,} طلا")
    if item.price_diamonds:
        bits.append(f"{item.price_diamonds} 💎")
    return " + ".join(bits) or "رایگان"


# ── CRUD ──────────────────────────────────────────────────────────────────────
def create_item(spec: dict) -> ShopItem:
    return ShopItem.objects.create(
        title=spec["title"], emoji=spec["emoji"], description=spec.get("description", ""),
        price_coins=spec["price_coins"], price_diamonds=spec["price_diamonds"],
        contents_json=json.dumps(spec["contents"], ensure_ascii=False),
    )


def list_items(active_only: bool = True) -> list[ShopItem]:
    qs = ShopItem.objects.all()
    if active_only:
        qs = qs.filter(is_active=True)
    return list(qs.order_by("sort_order", "id"))


def shelf_items() -> list[ShopItem]:
    """The packs on the shop's own shelf: the daily / weekly deals are sold in the buy store, which
    knows which of them are on today, and an offer past its end is gone."""
    from django.db.models import Q

    return list(ShopItem.objects.filter(is_active=True, offer_cadence="")
                .exclude(Q(is_offer=True) & Q(offer_ends_at__lte=timezone.now())).order_by("sort_order", "id"))


def get_item(item_id: int) -> ShopItem | None:
    return ShopItem.objects.filter(id=item_id).first()


def delete_item(item_id: int) -> None:
    ShopItem.objects.filter(id=item_id).delete()


def toggle_item(item_id: int) -> bool:
    item = ShopItem.objects.filter(id=item_id).first()
    if item is None:
        raise GameError("این آیتم پیدا نشد.")
    item.is_active = not item.is_active
    item.save(update_fields=["is_active"])
    return item.is_active


# ── granting ──────────────────────────────────────────────────────────────────
def _make_creature(user: User, rarity: str, element: str | None, name: str | None = None) -> Creature:
    element = element or constants.random_element()
    mult = constants.RARITY_STAT_MULTIPLIER[rarity]
    return Creature.objects.create(
        owner=user, name=(name or constants.random_species_name(element))[:64], element=element, rarity=rarity,
        base_hp=round(constants.STARTER_BASE_HP * mult),
        base_atk=round(constants.STARTER_BASE_ATK * mult),
        base_def=round(constants.STARTER_BASE_DEF * mult),
        base_spd=round(constants.STARTER_BASE_SPD * mult),
        is_active=False,
    )


def _make_equipment(user: User, slot: str, rarity: str, name: str | None = None) -> Equipment:
    template = random.choice(constants.EQUIPMENT_TEMPLATES[slot])
    return Equipment.objects.create(
        owner=user, slot=slot, template_key=template, name=(name or template)[:48], rarity=rarity
    )


def grant_contents(user: User, contents: list[dict], ref: int | None = None) -> list[str]:
    """Apply every component to `user` and return human-readable notes. Coins/dna/
    diamonds are batched into one save; creatures/equipment are created as rows; prize boxes
    wait unopened (reward_chests, source "offer", `ref` = the shop item)."""
    notes = []
    money_fields = set()
    for c in contents:
        t = c["type"]
        if t == "skin":
            from game import skin_sales

            got = skin_sales.grant(user, c["key"])
            notes.append(f"{extra_label(c)} · شماره {got.serial}" if got else f"{extra_label(c)} (از قبل داشت)")
        elif t == "coins":
            user.coins += c["amount"]; money_fields.add("coins"); notes.append(f"{c['amount']:,} طلا")
        elif t == "diamonds":
            user.diamonds += c["amount"]; money_fields.add("diamonds"); notes.append(f"{c['amount']} 💎")
        elif t == "dna":
            user.dna_fragments += c["amount"]; money_fields.add("dna_fragments"); notes.append(f"{c['amount']} دی‌ان‌ای")
        elif t == "energy":
            from django.utils import timezone
            from game.energy import get_max_energy
            user.energy = get_max_energy(user)
            user.energy_updated_at = timezone.now()
            money_fields.update({"energy", "energy_updated_at"})
            notes.append("انرژی کامل")
        elif t == "xp_capsule":
            from game.creature import add_capsules
            tier = c.get("tier"); count = int(c.get("count", 1))
            add_capsules(user, tier, count)
            money_fields.add("xp_capsules")
            cap = constants.XP_CAPSULES.get(tier, {})
            notes.append(f"{count}× {cap.get('emoji', '🧪')} {cap.get('label', 'کپسول اکسپی')}")
        elif t == "speedup":
            from game.buildings import grant_speedup_card
            grant_speedup_card(user, c["minutes"], count=c["count"])
            notes.append(f"{c['count']}× کارت سرعت {c['minutes']} دقیقه")
        elif t == "creature":
            cr = _make_creature(user, c["rarity"], c.get("element"), c.get("name"))
            notes.append(f"هیولای {constants.RARITY_LABELS[c['rarity']]} «{cr.name}»")
        elif t == "equipment":
            it = _make_equipment(user, c["slot"], c["rarity"], c.get("name"))
            notes.append(f"{constants.EQUIPMENT_SLOT_LABELS[c['slot']]} «{it.name}» {constants.RARITY_LABELS[c['rarity']]}")
        elif t == "chest":
            from game import reward_chests

            tier = "mega" if c.get("tier") == "omega" else c["tier"]
            for _ in range(max(1, int(c.get("count", 1)))):
                reward_chests.give(user, tier, OFFER_CHEST_SOURCE, ref)
            notes.append(extra_label({**c, "tier": tier}) + " (باز نشده)")
        elif t == "creature_pick":
            from game import creature_pick

            n = creature_pick.grant_tickets(
                user, rarity=c.get("rarity") or "mythic", count=c.get("count", 1),
            )
            notes.append(f"{n}× {_rarity_word(c.get('rarity') or 'mythic')} دلخواه (انتخاب کن)")
        elif t == "vip":
            from game.subscription import activate_subscription

            activate_subscription(user, c["tier"], days=int(c["days"]))
            notes.append(extra_label(c))
        elif t in ("dungeon_keys", "shadow_cores"):
            from bio_lab.models import DungeonProfile
            from django.db.models import F

            field = "keys" if t == "dungeon_keys" else "shadow_cores"
            prof, _ = DungeonProfile.objects.get_or_create(user=user)
            DungeonProfile.objects.filter(pk=prof.pk).update(**{field: F(field) + int(c["amount"])})
            notes.append(extra_label(c))
        elif t == "cosmic_fragments":
            from game.forge_mats import grant_cosmic_fragment

            grant_cosmic_fragment(user, int(c["amount"]), reason="itemshop")
            notes.append(extra_label(c))
        elif t in ("metal_dust", "star_shards", "star_cores"):
            from game.forge_mats import add as add_mats

            kwargs = {t: int(c["amount"]), "source": "offer"}
            add_mats(user, **kwargs)
            notes.append(extra_label(c))
    if money_fields:
        user.save(update_fields=list(money_fields))
    return notes


@transaction.atomic
def buy(user: User, item_id: int) -> dict:
    from bio_lab.models import ShopItemPurchase

    item = ShopItem.objects.select_for_update().filter(id=item_id, is_active=True).first()
    if item is None:
        raise GameError("این آیتم دیگه در دسترس نیست.")
    if item.price_toman:
        raise GameError("این بسته با پرداخت کارت‌به‌کارت خریده می‌شه، نه با طلا و الماس.")
    if item.is_offer and item.offer_ends_at and item.offer_ends_at <= timezone.now():
        raise GameError("زمان این پیشنهاد ویژه تموم شده.")
    # per-user purchase limit
    purchase = None
    if item.max_per_user and item.max_per_user > 0:
        purchase, _ = ShopItemPurchase.objects.select_for_update().get_or_create(user=user, item=item)
        if purchase.count >= item.max_per_user:
            raise GameError(
                f"این آیتم محدوده — هر نفر حداکثر {item.max_per_user} بار می‌تونه بخره و تو سقفت رو زدی."
            )
    user = User.objects.select_for_update().get(id=user.id)
    if user.coins < item.price_coins:
        raise InsufficientGoldError(
            f"طلا کافی نداری! این آیتم <b>{item.price_coins:,}</b> طلا می‌خواد (الان {user.coins:,} داری).",
            need=item.price_coins, have=user.coins,
        )
    if user.diamonds < item.price_diamonds:
        raise GameError(f"الماس کافی نداری! این آیتم {item.price_diamonds} الماس می‌خواد.")
    if item.price_coins:
        user.coins -= item.price_coins
    if item.price_diamonds:
        user.diamonds -= item.price_diamonds
    user.save(update_fields=["coins", "diamonds"])

    notes = grant_contents(user, contents_for(user, item), ref=item.id)
    if purchase is not None:
        purchase.count += 1
        purchase.save(update_fields=["count"])
    return {"title": item.title, "emoji": item.emoji, "notes": notes,
            "coins": user.coins, "diamonds": user.diamonds}

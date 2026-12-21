import random

from django.db import transaction

from bio_lab.models import Creature, User
from bio_lab.repository import lock_row
from game import constants
from game.creature import GameError, InsufficientGoldError
from game.equipment import roll_equipment


def roll_rarity(weights: dict[str, float] | None = None) -> str:
    weights = weights or constants.LOOTBOX_RARITY_WEIGHTS
    rarities = list(weights)
    return random.choices(rarities, weights=list(weights.values()), k=1)[0]


def _roll_creature(user: User, rarity: str) -> Creature:
    """Dropped inactive — get_active_creature() assumes exactly one is_active=True
    row per owner, so a biocrate creature must never silently steal that slot from
    whatever the player already has active. Players activate it themselves via
    /select once they see it in /collection."""
    mult = constants.RARITY_STAT_MULTIPLIER[rarity]
    element = constants.random_element()
    return Creature.objects.create(
        owner=user,
        name=constants.random_species_name(element),
        element=element,
        rarity=rarity,
        base_hp=round(constants.STARTER_BASE_HP * mult),
        base_atk=round(constants.STARTER_BASE_ATK * mult),
        base_def=round(constants.STARTER_BASE_DEF * mult),
        base_spd=round(constants.STARTER_BASE_SPD * mult),
        is_active=False,
    )


# Bulk-open deal: pay for BULK_PAY boxes, open BULK_OPEN (one free).
BULK_PAY = 10
BULK_OPEN = 11


def _biocrate_roll_once(user: User, cfg: dict, tier: str) -> dict:
    """One biocrate outcome WITHOUT charging — shared by single and bulk opens.

    Decide creature-vs-equipment FIRST (per-tier chance), then roll rarity from the
    table that belongs to that outcome — pricier tiers give a creature more often
    and skew its rarity higher; equipment uses the tier's own gear table."""
    roll = random.random()
    if roll < cfg["creature_chance"]:
        rarity = roll_rarity(cfg["weights"])
        creature = _roll_creature(user, rarity)
        return {"kind": "creature", "rarity": rarity, "creature": creature, "tier": tier}
    if "side_prizes" in cfg and roll >= cfg["creature_chance"] + cfg.get("equip_chance", 1.0):
        return _side_prize(cfg, tier)
    rarity = roll_rarity(cfg.get("equip_weights"))
    item = roll_equipment(user, rarity)
    return {"kind": "equipment", "rarity": rarity, "item": item, "tier": tier}


_ALCHEMY_PRIZE_KEYS = {"alchemy_t2": 2, "alchemy_t4": 4, "alchemy_t6": 6}


def _side_prize(cfg: dict, tier: str) -> dict:
    """One side prize (NOT granted yet — `_grant_side_prizes` pays a whole batch at once)."""
    prizes = cfg["side_prizes"]
    key = random.choices(list(prizes), weights=list(prizes.values()), k=1)[0]
    if key == "coins":
        lo, hi = cfg.get("gold_range", constants.BIOCRATE_SIDE_GOLD)
        amount = max(10, int(round(cfg["gold"] * random.uniform(lo, hi), -1)))
    elif key == "dna":
        lo, hi = cfg.get("dna_range", constants.BIOCRATE_SIDE_DNA)
        amount = max(1, int(round(cfg["dna"] * random.uniform(lo, hi))))
    elif key == "dust":
        amount = random.randint(*cfg.get("dust", (2, 6)))
    elif key == "shards":
        amount = random.randint(*cfg.get("shards", (1, 1)))
    elif key == "speedup":
        choices = cfg.get("speedup_choices", ((5, 55), (15, 35), (30, 10)))
        amount = random.choices(
            [m for m, _w in choices], weights=[w for _m, w in choices], k=1
        )[0]
    elif key in _ALCHEMY_PRIZE_KEYS:
        amount = random.randint(1, 3)
    else:  # ticket (biocrate)
        amount = 1
    return {"kind": "prize", "prize": key, "amount": amount, "rarity": "common", "tier": tier}


def prize_totals(rolls: list[dict]) -> dict:
    out = {
        "coins": 0, "dna": 0, "dust": 0, "shards": 0, "ticket": 0,
        "alchemy_t2": 0, "alchemy_t4": 0, "alchemy_t6": 0,
        # speedup: number of cards (minutes live on each roll's amount for the reveal)
        "speedup": 0,
    }
    for r in rolls:
        if r.get("kind") != "prize":
            continue
        key = r["prize"]
        if key == "speedup":
            out["speedup"] += 1
        else:
            out[key] = out.get(key, 0) + int(r["amount"])
        if r.get("over"):   # seals that did not fit and were paid in gold (_grant_side_prizes)
            out["over_" + key] = out.get("over_" + key, 0) + r["over"]
            out["gold_" + key] = out.get("gold_" + key, 0) + r["over_gold"]
    return out


def seal_overflow_notes(prizes: dict) -> list[str]:
    """«مُهر سیمرغ پر بود؛ 2 تا شد 50,000 طلا» for a batch's totals."""
    from game.alchemy import over_text

    return [over_text(size, prizes["over_" + key], prizes["gold_" + key])
            for key, size in _ALCHEMY_PRIZE_KEYS.items() if prizes.get("over_" + key)]


def _grant_side_prizes(user: User, rolls: list[dict]) -> dict:
    """Pay every side prize of a batch in one write. `user` must be locked by the caller."""
    tot = prize_totals(rolls)
    if not any(tot.values()):
        return tot
    from django.db.models import F

    User.objects.filter(pk=user.pk).update(
        coins=F("coins") + tot["coins"], dna_fragments=F("dna_fragments") + tot["dna"],
        biocrate_tickets=F("biocrate_tickets") + tot["ticket"],
    )
    user.coins = int(user.coins or 0) + tot["coins"]
    user.dna_fragments += tot["dna"]
    user.biocrate_tickets += tot["ticket"]
    if tot["dust"] or tot["shards"]:
        from game import forge_mats

        forge_mats.add(user, metal_dust=tot["dust"], star_shards=tot["shards"], source="biocrate")
    from game import alchemy as alchemy_mod

    for prize_key, size in _ALCHEMY_PRIZE_KEYS.items():
        n = int(tot.get(prize_key, 0) or 0)
        if n:
            got = alchemy_mod.give(user, size, n)
            if got["over"]:   # noted on one roll: every screen reads its prizes from the rolls
                first = next(r for r in rolls if r.get("prize") == prize_key)
                first["over"], first["over_gold"] = got["over"], got["gold"]
    # Each speedup roll stores minutes in `amount`; grant one card per roll.
    from game.buildings import grant_speedup_card

    for r in rolls:
        if r.get("kind") == "prize" and r.get("prize") == "speedup":
            mins = int(r.get("amount") or 0)
            if mins > 0:
                grant_speedup_card(user, mins, count=1)
    return tot


def _biocrate_cfg(tier: str) -> dict:
    cfg = constants.BIOCRATE_TIERS.get(tier)
    if cfg is None:
        raise GameError("این نوع باکس ژنتیکی وجود نداره.")
    return cfg


def priced_biocrate_cfg(user: User, tier: str) -> dict:
    """Tier config with gold/دی‌ان‌ای scaled to the player's main-hall level
    (hall/cap of the list price — see constants.hall_scaled_cost)."""
    from game.buildings import main_hall_level

    base = _biocrate_cfg(tier)
    cfg = dict(base)
    hall = main_hall_level(user)
    cfg["gold"] = constants.hall_scaled_cost(base["gold"], hall, base.get("full_hall"))
    cfg["dna"] = constants.hall_scaled_cost(base["dna"], hall, base.get("full_hall"))
    cfg["hall"] = hall
    cfg["full_gold"] = base["gold"]
    cfg["full_dna"] = base["dna"]
    return cfg


def _charge_biocrate(user: User, cfg: dict, times: int) -> None:
    gold, dna = cfg["gold"] * times, cfg["dna"] * times
    if user.dna_fragments < dna:
        raise GameError(
            f"{dna} دی‌ان‌ای لازمه (الان {user.dna_fragments} داری). "
            "دی‌ان‌ای از شکار، دخمه، آزمایشگاه دی‌ان‌ای و پاداش آفلاین به‌دست می‌آد."
        )
    from game.wallet import spend_wallet

    if not spend_wallet(user, gold):
        raise InsufficientGoldError(
            f"این جعبه <b>{gold:,}</b> طلا می‌خواهد (الان {int(user.coins or 0):,} داری).",
            need=gold, have=int(user.coins or 0),
        )
    user.dna_fragments -= dna
    user.save(update_fields=["coins", "dna_fragments"])


@transaction.atomic
def open_biocrate(user: User, tier: str = "basic") -> dict:
    lock_row(user)
    cfg = priced_biocrate_cfg(user, tier)
    _charge_biocrate(user, cfg, 1)
    result = _biocrate_roll_once(user, cfg, tier)
    _grant_side_prizes(user, [result])
    return result


def batch_open_cost(user: User, tier: str, count: int) -> dict:
    """How a batch of `count` opens would be paid: tickets first (1 box each), the rest
    with the tier's gold+دی‌ان‌ای. Read-only — used to preview the price before opening."""
    cfg = priced_biocrate_cfg(user, tier)
    count = max(1, int(count))
    from_tickets = min(user.biocrate_tickets, count)
    paid = count - from_tickets
    return {
        "count": count, "from_tickets": from_tickets, "paid": paid,
        "gold": cfg["gold"] * paid, "dna": cfg["dna"] * paid,
        "unit_gold": cfg["gold"], "unit_dna": cfg["dna"], "hall": cfg["hall"],
    }


@transaction.atomic
def open_biocrate_batch(user: User, tier: str, count: int) -> dict:
    """Open `count` genetic boxes of `tier`, spending tickets FIRST (one box each) and
    paying the tier's gold+دی‌ان‌ای for the remainder. Tickets come from exchanging spare
    legendary/mythic gear (game.equipment.exchange_for_tickets)."""
    count = max(1, int(count))
    user = User.objects.select_for_update().get(id=user.id)
    cfg = priced_biocrate_cfg(user, tier)
    from_tickets = min(user.biocrate_tickets, count)
    paid = count - from_tickets
    gold, dna = cfg["gold"] * paid, cfg["dna"] * paid
    if user.dna_fragments < dna:
        raise GameError(f"{dna} دی‌ان‌ای لازمه (الان {user.dna_fragments} داری).")
    from game.wallet import spend_wallet

    if not spend_wallet(user, gold):
        raise InsufficientGoldError(
            f"این باز کردن <b>{gold:,}</b> طلا می‌خواهد (الان {int(user.coins or 0):,} داری)"
            + (f" — {from_tickets} تا با بلیط رایگانه." if from_tickets else "") + ".",
            need=gold, have=int(user.coins or 0),
        )
    user.biocrate_tickets -= from_tickets
    user.dna_fragments -= dna
    user.save(update_fields=["biocrate_tickets", "coins", "dna_fragments"])
    rolls = [_biocrate_roll_once(user, cfg, tier) for _ in range(count)]
    _grant_side_prizes(user, rolls)
    summary = _summarise_rolls(rolls, tier, paid=count, opened=count)
    summary["from_tickets"] = from_tickets
    summary["paid_boxes"] = paid
    summary["gold_spent"] = gold
    summary["dna_spent"] = dna
    summary["tickets_left"] = user.biocrate_tickets
    summary["single"] = rolls[0] if count == 1 else None
    return summary


@transaction.atomic
def open_biocrate_bulk(user: User, tier: str = "basic") -> dict:
    """Pay for BULK_PAY boxes, open BULK_OPEN (one free). Returns an aggregate."""
    lock_row(user)
    cfg = priced_biocrate_cfg(user, tier)
    _charge_biocrate(user, cfg, BULK_PAY)
    rolls = [_biocrate_roll_once(user, cfg, tier) for _ in range(BULK_OPEN)]
    _grant_side_prizes(user, rolls)
    return _summarise_rolls(rolls, tier, paid=BULK_PAY, opened=BULK_OPEN)


def _summarise_rolls(rolls: list[dict], tier: str, paid: int, opened: int) -> dict:
    """Fold a bunch of box outcomes into counts for a compact 'you opened 11' screen.
    `best` is the single highest-rarity drop, to headline the reveal."""
    order = {r: i for i, r in enumerate(constants.RARITY_ORDER)}
    creatures = [r for r in rolls if r["kind"] == "creature"]
    items = [r for r in rolls if r["kind"] == "equipment"]
    by_rarity: dict[str, int] = {}
    for r in creatures + items:
        by_rarity[r["rarity"]] = by_rarity.get(r["rarity"], 0) + 1
    # side prizes never headline the reveal; a batch of only prizes has no «best»
    drops = creatures + items
    best = max(drops, key=lambda r: order.get(r["rarity"], 0)) if drops else None
    return {
        "bulk": True,
        "tier": tier,
        "paid": paid,
        "opened": opened,
        "rolls": rolls,
        "creatures": creatures,
        "items": items,
        "by_rarity": by_rarity,
        "best": best,
        "prizes": prize_totals(rolls),
    }


def _diamond_box_cfg(tier: str) -> dict:
    if tier not in constants.DIAMOND_BOX_TIERS:
        raise GameError("این نوع جعبه‌ی الماسی وجود نداره.")
    return constants.DIAMOND_BOX_TIERS[tier]


def _charge_diamond_box(user: User, cfg: dict, times: int) -> None:
    cost = cfg["cost_diamonds"] * times
    if user.diamonds < cost:
        raise GameError(f"الماس کافی نداری! این خرید {cost} الماس هزینه داره (الان {user.diamonds} داری).")
    user.diamonds -= cost
    user.save(update_fields=["diamonds"])


def pity_left(user: User, tier: str) -> int:
    """How many more opens of this box until its rarity is guaranteed (1 = the next one)."""
    misses = int((user.box_pity or {}).get(tier, 0))
    return max(1, constants.DIAMOND_BOX_PITY - misses)


def _diamond_box_roll_once(user: User, cfg: dict, tier: str) -> dict:
    """One creature from a diamond box. Tracks the guarantee: after DIAMOND_BOX_PITY - 1
    opens in a row without the box's rarity (or better), the next roll only draws from
    that rarity and above. The caller holds the user row lock."""
    order = constants.RARITY_ORDER
    target = cfg.get("pity")
    pity = dict(user.box_pity or {})
    misses = int(pity.get(tier, 0))
    weights = cfg["weights"]
    forced = bool(target) and misses >= constants.DIAMOND_BOX_PITY - 1
    if forced:
        weights = {r: w for r, w in weights.items() if order.index(r) >= order.index(target)}
    rarity = roll_rarity(weights)
    if target:
        pity[tier] = 0 if order.index(rarity) >= order.index(target) else misses + 1
        user.box_pity = pity
        User.objects.filter(pk=user.pk).update(box_pity=pity)
    creature = _roll_creature(user, rarity)
    return {"kind": "creature", "rarity": rarity, "creature": creature, "tier": tier, "guaranteed": forced}


def can_claim_free_diamond_box(user: User, tier: str) -> bool:
    """Check if the user can open their daily free monster box of `tier` (bronze / silver)."""
    if tier not in ("bronze", "silver"):
        return False
    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    action = f"free_{tier}_box"
    return not DailyActionLog.objects.filter(
        user=user, action=action, day=today_str(), count__gte=1
    ).exists()


def can_claim_free_bronze_box(user: User) -> bool:
    """Check if the user can open their daily free bronze monster box."""
    return can_claim_free_diamond_box(user, "bronze")


def can_claim_free_silver_box(user: User) -> bool:
    """Check if the user can open their daily free silver monster box."""
    return can_claim_free_diamond_box(user, "silver")


@transaction.atomic
def open_diamond_box(user: User, tier: str, require_free: bool = False) -> dict:
    """Diamond boxes always yield a creature (never equipment) — this is the "open
    a new monster with diamonds" path the gold Bio-Crate doesn't guarantee.

    Each player receives 1 free Bronze and 1 free Silver Monster Box daily.
    If available, opening is free and consumes today's daily free allowance."""
    cfg = _diamond_box_cfg(tier)
    user = User.objects.select_for_update().get(id=user.id)
    is_free = False
    if tier in ("bronze", "silver"):
        from bio_lab.models import DailyActionLog
        from game.daily import today_str

        day = today_str()
        action = f"free_{tier}_box"
        log, _ = DailyActionLog.objects.select_for_update().get_or_create(
            user=user, action=action, day=day, defaults={"count": 0}
        )
        if log.count == 0:
            log.count = 1
            log.save(update_fields=["count"])
            is_free = True

    if not is_free:
        if require_free:
            # the player tapped «باز کردن رایگان» (no price confirm was shown) but the
            # free one is already used — a double-tap used to charge diamonds here
            raise GameError("باکس رایگان امروزت رو قبلاً گرفتی.")
        _charge_diamond_box(user, cfg, 1)

    result = _diamond_box_roll_once(user, cfg, tier)
    result["is_free"] = is_free
    return result


@transaction.atomic
def open_diamond_box_bulk(user: User, tier: str) -> dict:
    """Pay for BULK_PAY diamond boxes, open BULK_OPEN (one free)."""
    cfg = _diamond_box_cfg(tier)
    lock_row(user)  # a double-tap used to open 22 boxes for the price of 10
    _charge_diamond_box(user, cfg, BULK_PAY)
    rolls = [_diamond_box_roll_once(user, cfg, tier) for _ in range(BULK_OPEN)]
    return _summarise_rolls(rolls, tier, paid=BULK_PAY, opened=BULK_OPEN)

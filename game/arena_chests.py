"""Clash Royale-style Arena Chests.

- Earned ONLY by winning in PvP Arena.
- Maximum 4 chest slots per player.
- 4 Chest types with real-time unlock timers:
  * 🥈 Silver Chest: 3 hours
  * 🥇 Golden Chest: 8 hours
  * 🔮 Magical Chest: 12 hours
  * 👑 Mega Chest: 24 hours
- Rewards scale with the player's Cup League at the time the chest was won.
- Only 1 chest can unlock at a time (unless queued by a VIP subscriber).
- Subscribed users (Silver / Gold) can queue 1 chest to auto-unlock next.
"""

from __future__ import annotations

import datetime
import math
import random
from django.db import transaction
from django.utils import timezone

from bio_lab.models import ArenaChest, Creature, User
from bio_lab.repository import lock_row
from game import constants
from game.creature import GameError
from game.equipment import roll_equipment
from game.lootbox import roll_rarity, _roll_creature
from game.subscription import is_subscription_active

ARENA_CHEST_MAX_SLOTS = 4

ARENA_CHEST_TIERS = {
    "silver": {
        "key": "silver",
        "name": "جعبه نقره‌ای",
        "emoji": "🥈",
        "unlock_hours": 3,
        "weight": 70.0,  # 70% drop rate
        "base_gold": 3600,   # owner 2026-12-06: x3 (was 1200 / 40)
        "base_dna": 120,
        "diamonds": (0, 0),
        "creature_chance": 0.35,
        "guaranteed_creature_rarity": "common",
        "rarity_weights": {"common": 88, "rare": 11, "epic": 1},
        "equip_weights": {"common": 88, "rare": 11, "epic": 1},
    },
    "golden": {
        "key": "golden",
        "name": "جعبه طلایی",
        "emoji": "🥇",
        "unlock_hours": 8,
        "weight": 20.0,  # 20% drop rate
        "base_gold": 11400,  # owner 2026-12-06: x3 (was 3800 / 120)
        "base_dna": 360,
        "diamonds": (0, 0),
        "creature_chance": 0.65,
        "guaranteed_creature_rarity": "rare",
        "rarity_weights": {"common": 50, "rare": 40, "epic": 9.5, "legendary": 0.5},
        "equip_weights": {"common": 50, "rare": 40, "epic": 9.5, "legendary": 0.5},
    },
    "magical": {
        "key": "magical",
        "name": "جعبه جادویی",
        "emoji": "🔮",
        "unlock_hours": 12,
        "weight": 7.5,  # 7.5% drop rate
        "base_gold": 60000,  # owner 2026-12-06: x6 (was 10000 / 350, 2-5 diamonds)
        "base_dna": 2100,
        "diamonds": (6, 15),
        "creature_chance": 0.85,
        "guaranteed_creature_rarity": "epic",
        "rarity_weights": {"rare": 40, "epic": 50, "legendary": 9.5, "mythic": 0.5},
        "equip_weights": {"rare": 40, "epic": 50, "legendary": 9.5, "mythic": 0.5},
    },
    "mega": {
        "key": "mega",
        "name": "جعبه‌ی امگا",
        "emoji": "👑",
        "unlock_hours": 24,
        "weight": 2.5,  # 2.5% drop rate
        "base_gold": 168000,  # owner 2026-12-06: x6 (was 28000 / 900, 8-20 diamonds)
        "base_dna": 5400,
        "diamonds": (15, 35),
        "creature_chance": 1.0,
        "guaranteed_creature_rarity": "legendary",
        "rarity_weights": {"epic": 40, "legendary": 52, "mythic": 8},
        "equip_weights": {"epic": 40, "legendary": 52, "mythic": 8},
    },
}


def get_guaranteed_rarity(chest_type: str, cup: int) -> str:
    """Return the minimum guaranteed creature/equipment rarity based on cup count.

    Mega (امگا / مگا):
      - 0-1499: epic (حداقل حماسی)
      - 1500+: legendary (حداقل افسانه‌ای)
      (the mythic share is NOT a floor — see mega_mythic_chance: 30% → 70% by league)
    Magical (جادویی):
      - 0-1499: rare (حداقل کمیاب)
      - 1500-3499: epic (حداقل حماسی)
      - 3500+: legendary (حداقل افسانه‌ای)
    Golden (طلایی):
      - 0-1499: common (حداقل معمولی با شانس کمیاب)
      - 1500-3499: rare (حداقل کمیاب)
      - 3500+: epic (حداقل حماسی)
    Silver (نقره‌ای):
      - 0-3499: common (حداقل معمولی)
      - 3500+: rare (حداقل کمیاب)
    """
    cup = max(0, int(cup))
    if chest_type == "mega":
        if cup >= 1500:
            return "legendary"
        return "epic"
    elif chest_type == "magical":
        if cup >= 3500:
            return "legendary"
        elif cup >= 1500:
            return "epic"
        return "rare"
    elif chest_type == "golden":
        if cup >= 3500:
            return "epic"
        elif cup >= 1500:
            return "rare"
        return "common"
    else:  # silver
        if cup >= 3500:
            return "rare"
        return "common"


def rarity_range(chest_type: str, cup: int) -> str:
    """«حداقل حماسی · تا اساطیری» — the floor this chest has at `cup` and the best it can give,
    so «تضمینی» is never read as «only that rarity» (players thought a magical chest was a sure
    legendary; it is legendary-or-better only from 3,500 cups)."""
    from game import constants

    cfg = ARENA_CHEST_TIERS[chest_type]
    floor = get_guaranteed_rarity(chest_type, cup)
    best = max((r for r, w in cfg["rarity_weights"].items() if w > 0), key=constants.RARITY_ORDER.index)
    best = max(best, floor, key=constants.RARITY_ORDER.index)
    label = constants.RARITY_LABELS
    if best == floor:
        return f"حداقل {label[floor]}"
    return f"حداقل {label[floor]} · تا {label[best]}"


def contents(chest_type: str, cup: int) -> dict:
    """What a chest won at `cup` holds — ONE source for the bot card and the Mini App, so
    the text says exactly what grant_chest_contents pays. The odds stay ours: players are never
    shown a percentage (owner, 2026-12-30)."""
    cfg = ARENA_CHEST_TIERS.get(chest_type, ARENA_CHEST_TIERS["silver"])
    mult = league_multiplier(cup)
    floor = get_guaranteed_rarity(cfg["key"], cup)
    weights = get_chest_effective_weights(cfg["key"], cup, cfg["rarity_weights"])
    best = max([r for r, w in weights.items() if w > 0] + [floor], key=constants.RARITY_ORDER.index)
    return {
        "coins": round(cfg["base_gold"] * mult), "dna": round(cfg["base_dna"] * mult),
        "diamonds": tuple(cfg.get("diamonds", (0, 0))),
        "dust": int(constants.EQUIP_MAT_ARENA_CHEST_DUST.get(cfg["key"], 50)),
        "sure_creature": cfg["creature_chance"] >= 1, "floor": floor, "best": best,
    }


MEGA_MYTHIC_CHANCE_MIN = 0.30  # lowest league (برنز I)
MEGA_MYTHIC_CHANCE_MAX = 0.70  # highest league (قهرمان)


def mega_mythic_chance(cup: int) -> float:
    """Chance an Omega chest holds a MYTHIC: a straight line over the 16 leagues, from 30%
    in the lowest to 70% in the highest. (It used to be 8% below 1,500 cups, 13% up to
    3,500 and a guaranteed 100% above — a cliff, and a free mythic for every top player.)"""
    leagues = constants.LEAGUES
    idx = leagues.index(constants.league_for_cup(cup))
    step = idx / max(1, len(leagues) - 1)
    return MEGA_MYTHIC_CHANCE_MIN + (MEGA_MYTHIC_CHANCE_MAX - MEGA_MYTHIC_CHANCE_MIN) * step


def get_chest_effective_weights(chest_type: str, cup: int, base_weights: dict[str, float]) -> dict[str, float]:
    """Filter base weights so that any rarity below get_guaranteed_rarity is strictly excluded.
    For the Omega chest the mythic share is then pinned to mega_mythic_chance(cup) and the
    rest keeps its own proportions (epic : legendary below 1,500 cups, legendary above)."""
    guaranteed = get_guaranteed_rarity(chest_type, cup)
    min_idx = constants.RARITY_ORDER.index(guaranteed)
    filtered = {
        r: w for r, w in (base_weights or {}).items()
        if r in constants.RARITY_ORDER and constants.RARITY_ORDER.index(r) >= min_idx and w > 0
    }
    if not filtered:
        return {guaranteed: 100.0}
    if chest_type == "mega":
        p = mega_mythic_chance(cup)
        rest = {r: w for r, w in filtered.items() if r != "mythic"}
        rest_total = sum(rest.values())
        if rest_total <= 0:
            return {"mythic": 100.0}
        out = {r: (1 - p) * 100.0 * w / rest_total for r, w in rest.items()}
        out["mythic"] = p * 100.0
        return out
    return filtered


def get_user_chests(user: User) -> list[ArenaChest]:
    """Return all chests belonging to user, sorted by slot number (1..4).
    Also refreshes any chest whose unlock timer has elapsed."""
    advance_user_chests(user)
    # select_related: seconds_until_ready / speedup cost may read chest.user from
    # async handlers after run_db — a lazy FK fetch would SynchronousOnlyOperation.
    return list(
        ArenaChest.objects.select_related("user")
        .filter(user=user, slot__lte=ARENA_CHEST_MAX_SLOTS)
        .order_by("slot")
    )


def get_free_slot(user: User) -> int | None:
    used_slots = set(ArenaChest.objects.filter(user=user).values_list("slot", flat=True))
    for s in range(1, ARENA_CHEST_MAX_SLOTS + 1):
        if s not in used_slots:
            return s
    return None


def roll_chest_tier() -> str:
    tiers = list(ARENA_CHEST_TIERS.keys())
    weights = [ARENA_CHEST_TIERS[t]["weight"] for t in tiers]
    return random.choices(tiers, weights=weights, k=1)[0]


def league_multiplier(cup: int) -> float:
    """Multiplier for gold and دی‌ان‌ای based on player's cup league (1.0x at Bronze to ~3.25x at Champion)."""
    lg = constants.league_for_cup(cup)
    try:
        idx = constants.LEAGUES.index(lg)
    except ValueError:
        idx = 0
    return 1.0 + (idx * 0.15)


@transaction.atomic
def award_chest_on_win(user: User) -> ArenaChest | None:
    """Award a chest upon winning a ranked arena duel — none while the 4 slots are full
    (the owner's rule: open a chest to make room, nothing waits anywhere else)."""
    slot = get_free_slot(user)
    if slot is None:
        return None
    return ArenaChest.objects.create(
        user=user,
        slot=slot,
        chest_type=roll_chest_tier(),
        cup_at_drop=user.cup,
        status="locked",
    )


def advance_user_chests(user: User) -> None:
    """Transition any expired unlocking chests to 'ready' and auto-start any queued chest.
    Correctly accounts for elapsed time since the previous chest finished."""
    now = timezone.now()
    while True:
        unlocking = ArenaChest.objects.filter(user=user, status="unlocking").first()
        if unlocking:
            if unlocking.unlock_finishes_at and unlocking.unlock_finishes_at <= now:
                finish_time = unlocking.unlock_finishes_at
                unlocking.status = "ready"
                unlocking.save(update_fields=["status"])

                # Check if there is a queued chest to auto-start
                queued = ArenaChest.objects.filter(user=user, status="queued").order_by("slot").first()
                if queued:
                    cfg = ARENA_CHEST_TIERS.get(queued.chest_type, ARENA_CHEST_TIERS["silver"])
                    duration = _unlock_duration(user, cfg)
                    start_time = finish_time
                    fin_time = start_time + duration
                    queued.unlock_starts_at = start_time
                    queued.unlock_finishes_at = fin_time
                    if fin_time <= now:
                        queued.status = "ready"
                        queued.save(update_fields=["status", "unlock_starts_at", "unlock_finishes_at"])
                        continue
                    else:
                        queued.status = "unlocking"
                        queued.save(update_fields=["status", "unlock_starts_at", "unlock_finishes_at"])
                        break
                else:
                    break
            else:
                break
        else:
            # If no chest is actively unlocking, any queued chest should immediately start unlocking
            queued = ArenaChest.objects.filter(user=user, status="queued").order_by("slot").first()
            if queued:
                cfg = ARENA_CHEST_TIERS.get(queued.chest_type, ARENA_CHEST_TIERS["silver"])
                duration = _unlock_duration(user, cfg)
                start_time = now
                fin_time = start_time + duration
                queued.unlock_starts_at = start_time
                queued.unlock_finishes_at = fin_time
                if fin_time <= now:
                    queued.status = "ready"
                    queued.save(update_fields=["status", "unlock_starts_at", "unlock_finishes_at"])
                    continue
                else:
                    queued.status = "unlocking"
                    queued.save(update_fields=["status", "unlock_starts_at", "unlock_finishes_at"])
                    break
            else:
                break


FIRST_CHEST_SECONDS = 5


def first_chest(user: User) -> bool:
    """The chest of the tutorial («اولین جعبه‌ی آرنا», owner 2026-12-24): a newcomer who never opened one gets it
    in FIRST_CHEST_SECONDS, or at once and for free. The answer is kept on `user`: screens render outside the DB thread."""
    known = getattr(user, "_first_chest", None)
    if known is None:
        from game import story

        step = int(getattr(user, "story_step", 0) or 0)
        known = step <= story.FIRST_CHEST_STEP and not story._check_arena_chest(user)[2]
        user._first_chest = known
    return known


def _unlock_duration(user: User, cfg: dict) -> datetime.timedelta:
    """How long a chest of this tier takes to open for this player.
    «ساعت شنی» relic: −15%. Active Silver/Gold subscription: half the unlock time."""
    from game import relics
    from game.subscription import is_subscription_active

    if first_chest(user):
        return datetime.timedelta(seconds=FIRST_CHEST_SECONDS)
    hours = cfg["unlock_hours"] * relics.mult(user, "sand_clock")
    if is_subscription_active(user):
        hours *= 0.5
    return datetime.timedelta(hours=hours)


@transaction.atomic
def start_unlock(user: User, chest_id: int) -> ArenaChest:
    lock_row(user)  # the player row is the mutex for «one chest unlocking at a time»
    advance_user_chests(user)
    chest = ArenaChest.objects.select_for_update().filter(id=chest_id, user=user).first()
    if not chest:
        raise GameError("این جعبه پیدا نشد.")
    if chest.status != "locked":
        raise GameError("این جعبه قفل نیست؛ یا در حال باز شدنه یا آماده‌ست.")

    # Check if another chest is actively unlocking
    active = ArenaChest.objects.filter(user=user, status="unlocking").exists()
    if active:
        raise GameError("هم‌اکنون یک جعبه دیگر در حال باز شدن است! نمی‌توانی دو جعبه را همزمان باز کنی.")

    cfg = ARENA_CHEST_TIERS.get(chest.chest_type, ARENA_CHEST_TIERS["silver"])
    now = timezone.now()
    duration = _unlock_duration(user, cfg)

    chest.status = "unlocking"
    chest.unlock_starts_at = now
    chest.unlock_finishes_at = now + duration
    chest.save(update_fields=["status", "unlock_starts_at", "unlock_finishes_at"])
    return chest


@transaction.atomic
def queue_chest(user: User, chest_id: int) -> ArenaChest:
    advance_user_chests(user)
    if not is_subscription_active(user):
        raise GameError("قابلیت در صف گذاشتن جعبه فقط مخصوص دارندگان اشتراک ویژه (نقره‌ای و طلایی) است!")

    chest = ArenaChest.objects.select_for_update().filter(id=chest_id, user=user).first()
    if not chest:
        raise GameError("این جعبه پیدا نشد.")
    if chest.status != "locked":
        raise GameError("تنها جعبه‌های قفل شده را می‌توانی در صف بگذاری.")

    # If no chest is actively unlocking, start it directly!
    if not ArenaChest.objects.filter(user=user, status="unlocking").exists():
        return start_unlock(user, chest_id)

    # Check if user already has a queued chest
    if ArenaChest.objects.filter(user=user, status="queued").exists():
        raise GameError("هم‌اکنون یک جعبه در صف داری! سقف صف ۱ جعبه است.")

    chest.status = "queued"
    chest.save(update_fields=["status"])
    return chest


def seconds_until_ready(chest: ArenaChest, user: User | None = None) -> int:
    if chest.status == "ready":
        return 0
    if chest.status != "unlocking" or not chest.unlock_finishes_at:
        cfg = ARENA_CHEST_TIERS.get(chest.chest_type, ARENA_CHEST_TIERS["silver"])
        owner = user
        if owner is None:
            # Cached by select_related — safe even after run_db hands the row to async.
            owner = getattr(chest, "user", None)
        if owner is None:
            return int(datetime.timedelta(hours=cfg["unlock_hours"]).total_seconds())
        return int(_unlock_duration(owner, cfg).total_seconds())
    now = timezone.now()
    rem = (chest.unlock_finishes_at - now).total_seconds()
    return max(0, int(rem))


def _format_remaining(seconds: float | int) -> str:
    secs = int(max(0, seconds))
    h = secs // 3600
    m = (secs % 3600) // 60
    s = secs % 60
    if h > 0:
        return f"{h}س {m}د"
    if m > 0:
        return f"{m}د {s}ث"
    return f"{s}ث"


def speedup_diamond_cost(chest: ArenaChest, user: User | None = None) -> int:
    secs = seconds_until_ready(chest, user=user)
    if secs <= 0 or first_chest(user or chest.user):
        return 0
    # 1 diamond per 15 minutes remaining, minimum 1 diamond
    mins = math.ceil(secs / 60)
    return max(1, math.ceil(mins / 15))


@transaction.atomic
def speedup_with_diamonds(user: User, chest_id: int) -> ArenaChest:
    user = User.objects.select_for_update().get(id=user.id)
    chest = ArenaChest.objects.select_for_update().filter(id=chest_id, user=user).first()
    if not chest:
        raise GameError("این جعبه پیدا نشد.")
    if chest.status not in ("unlocking", "locked", "queued"):
        raise GameError("این جعبه در حال حاضر آماده باز شدنه!")

    cost = speedup_diamond_cost(chest, user=user)
    if user.diamonds < cost:
        raise GameError(f"الماس کافی نداری! باز کردن فوری این جعبه {cost} الماس لازم داره (الان {user.diamonds} داری).")

    user.diamonds -= cost
    user.save(update_fields=["diamonds"])

    chest.status = "ready"
    chest.unlock_finishes_at = timezone.now()
    chest.save(update_fields=["status", "unlock_finishes_at"])
    advance_user_chests(user)
    return chest


@transaction.atomic
def open_chest(user: User, chest_id: int) -> dict:
    advance_user_chests(user)
    user = User.objects.select_for_update().get(id=user.id)
    chest = ArenaChest.objects.select_for_update().filter(id=chest_id, user=user).first()
    if not chest:
        raise GameError("این جعبه پیدا نشد.")

    now = timezone.now()
    is_ready = chest.status == "ready" or (chest.status == "unlocking" and chest.unlock_finishes_at and chest.unlock_finishes_at <= now)
    if not is_ready:
        raise GameError("تایمر این جعبه هنوز تمام نشده است!")

    contents = grant_chest_contents(user, chest.chest_type, chest.cup_at_drop)
    cfg = contents["cfg"]
    coins, dna, diamonds = contents["coins"], contents["dna"], contents["diamonds"]
    creature, item, rarity = contents["creature"], contents["item"], contents["rarity"]

    chest_type_key = chest.chest_type
    slot_num = chest.slot
    chest.delete()

    already_unlocking = set(
        ArenaChest.objects.filter(user=user, status="unlocking").values_list("id", flat=True)
    )
    advance_user_chests(user)

    # only a chest that went from the queue to «unlocking» RIGHT NOW counts — one the
    # player started by hand earlier used to be announced as «auto-started» too
    next_started = (
        ArenaChest.objects.filter(user=user, status="unlocking").exclude(id__in=already_unlocking).first()
    )

    return {
        "tier": chest_type_key,
        "name": cfg["name"],
        "emoji": cfg["emoji"],
        "slot": slot_num,
        "coins": coins,
        "dna": dna,
        "diamonds": diamonds,
        "creature": creature,
        "item": item,
        "rarity": rarity,
        "mat_dust": contents["mat_dust"], "mat_shards": contents["mat_shards"], "seals": contents["seals"],
        "next_started": next_started,
    }


def mat_totals(results: list[dict]) -> dict:
    """The forge materials of opened chests, for the Mini App's reveal."""
    return {"dust": sum(r.get("mat_dust", 0) for r in results), "shards": sum(r.get("mat_shards", 0) for r in results)}


def grant_chest_contents(user: User, chest_type: str, cup: int, source: str = "arena_chest") -> dict:
    """Roll and GRANT what a chest of `chest_type` holds for a player at `cup` — gold and
    دی‌ان‌ای scaled by league, a creature OR an item at the tier's guaranteed rarity, and the
    diamond bonus of the top tiers. `user` must already be locked by the caller. Shared by
    arena chests (open_chest) and the weekly mission box track (game.daily.claim_box)."""
    cfg = ARENA_CHEST_TIERS.get(chest_type, ARENA_CHEST_TIERS["silver"])
    chest = type("_Chest", (), {"chest_type": cfg["key"], "cup_at_drop": cup})
    mult = league_multiplier(chest.cup_at_drop)

    coins = round(cfg["base_gold"] * mult)
    dna = round(cfg["base_dna"] * mult)

    # Creature vs Equipment
    creature = None
    item = None
    give_creature = random.random() < cfg["creature_chance"]
    guaranteed = get_guaranteed_rarity(chest.chest_type, chest.cup_at_drop)

    if give_creature:
        c_weights = get_chest_effective_weights(chest.chest_type, chest.cup_at_drop, cfg["rarity_weights"])
        rarity = roll_rarity(c_weights)
        if constants.RARITY_ORDER.index(rarity) < constants.RARITY_ORDER.index(guaranteed):
            rarity = guaranteed
        creature = _roll_creature(user, rarity)
    else:
        e_weights = get_chest_effective_weights(chest.chest_type, chest.cup_at_drop, cfg.get("equip_weights", {}))
        rarity = roll_rarity(e_weights)
        if constants.RARITY_ORDER.index(rarity) < constants.RARITY_ORDER.index(guaranteed):
            rarity = guaranteed
        item = roll_equipment(user, rarity)

    # Small diamond bonus on higher tier chests
    lo, hi = cfg.get("diamonds", (0, 0))
    diamonds = random.randint(lo, hi) if hi > 0 else 0

    user.coins += coins
    user.dna_fragments += dna
    if diamonds:
        user.diamonds += diamonds
    user.save(update_fields=["coins", "dna_fragments", "diamonds"])

    from game.ledger import record_gain
    record_gain(user, source, coins=coins, dna=dna, diamonds=diamonds)

    # Phase 2 mat drip on arena / shared chests (war chests get dust at settle instead)
    mat_dust = 0
    mat_shards = 0
    if source != "alliance_war":
        from game import forge_mats

        mat_dust = int(constants.EQUIP_MAT_ARENA_CHEST_DUST.get(cfg["key"], 50))
        if random.random() < constants.EQUIP_MAT_ARENA_CHEST_SHARD_CHANCE:
            mat_shards = 1
        forge_mats.add(
            user, metal_dust=mat_dust, star_shards=mat_shards,
            source="arena_chest" if source == "arena_chest" else source,
        )

    # Alchemy tickets: mega (امگا) always top seal; magical often mid seal.
    seals: list[dict] = []   # game.alchemy.give: what fitted, and what became gold
    if cfg["key"] == "mega":
        from game import alchemy as alchemy_mod

        seals.append(alchemy_mod.give(user, 6, random.randint(1, 2)))
    elif cfg["key"] == "magical":
        from game import alchemy as alchemy_mod

        if random.random() < 0.70:
            seals.append(alchemy_mod.give(user, 4, random.randint(1, 3)))

    return {
        "cfg": cfg, "tier": cfg["key"], "name": cfg["name"], "emoji": cfg["emoji"],
        "coins": coins, "dna": dna, "diamonds": diamonds,
        "creature": creature, "item": item, "rarity": rarity,
        "mat_dust": mat_dust, "mat_shards": mat_shards,
        "seals": seals,
    }


@transaction.atomic
def admin_grant_chest(user: User, chest_type: str) -> ArenaChest:
    """Admin tool to grant an arena chest to a player's first free slot."""
    cfg = ARENA_CHEST_TIERS.get(chest_type)
    if not cfg:
        raise GameError("نوع جعبه نامعتبر است.")
    slot = get_free_slot(user)
    if slot is None:
        raise GameError("تمامی ۴ جایگاه جعبه‌های این کاربر پر است.")
    return ArenaChest.objects.create(
        user=user,
        slot=slot,
        chest_type=chest_type,
        cup_at_drop=user.cup,
        status="locked",
    )

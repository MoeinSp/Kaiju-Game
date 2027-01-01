import random

MIN_GROUP_MEMBERS = 10

ELEMENTS = ["fire", "water", "earth", "electric", "crystal", "plasma"]

# each element deals bonus damage to the elements in its strong list
ELEMENT_STRONG_AGAINST = {
    "fire": ["earth"],
    "earth": ["electric"],
    "electric": ["water"],
    "water": ["fire"],
    "crystal": ["water", "electric"],
    "plasma": ["fire", "earth"],
}

ELEMENT_WORDS = {
    "fire": "آتش",
    "water": "آب",
    "earth": "خاک",
    "electric": "الکتریسیته",
    "crystal": "کریستال",
    "plasma": "پلاسما",
}

ELEMENT_EMOJI_KEYS = {
    "fire": "element_fire",
    "water": "element_water",
    "earth": "element_earth",
    "electric": "element_electric",
    "crystal": "element_crystal",
    "plasma": "element_plasma",
}

# plain-unicode labels — kept for contexts that can't render <tg-emoji> (button text,
# non-HTML messages). Prefer element_label() in any HTML message body.
ELEMENT_LABELS = {
    "fire": "🔥 آتش",
    "water": "💧 آب",
    "earth": "🪨 خاک",
    "electric": "⚡ الکتریسیته",
    "crystal": "🔮 کریستال",
    "plasma": "⚛️ پلاسما",
}


def element_label(element: str) -> str:
    """Owner-customizable element label for HTML message bodies."""
    from game.emoji import get_emoji

    if element not in ELEMENT_WORDS:   # e.g. a hunt «encounter» (chest / thief / spring) has no element
        return "—"
    return f"{get_emoji(ELEMENT_EMOJI_KEYS[element])} {ELEMENT_WORDS[element]}"


def is_strong_against(attacker_element: str, defender_element: str) -> bool:
    """True if attacker_element has an elemental advantage against defender_element."""
    targets = ELEMENT_STRONG_AGAINST.get(attacker_element, [])
    if isinstance(targets, (list, set, tuple)):
        return defender_element in targets
    return defender_element == targets

# Names drawn from Persian myth (Shahnameh / Avestan lore) rather than invented
# words. **SPECIES is the single source of truth and the mapping is strictly
# one-to-one**: a name determines its element, and no name appears under two
# elements. That's not cosmetic — `name` is the fusion identity key (two creatures
# only fuse if their names match), so a name shared by two different species would
# let unrelated creatures fuse together.
SPECIES = {
    # fire — آتش و اژدها
    "سیمرغ": "fire",
    "اژدهاک": "fire",
    "آذرگشسب": "fire",
    "ضحاک": "fire",
    "فرنبغ": "fire",
    # water — آب و دریا
    "اپم‌نپات": "water",
    "آناهیتا": "water",
    "تیشتر": "water",
    "کرکس دریا": "water",
    "ماهی‌ور": "water",
    # earth — خاک و کوه
    "کرکدان": "earth",
    "البرزکوه": "earth",
    "اسپندارمذ": "earth",
    "گاوبرمایه": "earth",
    "سنگ‌دیو": "earth",
    # electric — رعد و باد
    "بهرام": "electric",
    "وایو": "electric",
    "هما": "electric",
    "رخش": "electric",
    "شهباز": "electric",
    # crystal — کانی‌ها و بلورهای منشوری باستانی
    "زبرجد": "crystal",
    "یشم‌تن": "crystal",
    "بلورزاد": "crystal",
    "درخشنده": "crystal",
    "الماس‌گون": "crystal",
    # plasma — انرژی و ذرات باردار کیهانی
    "اخگرزاد": "plasma",
    "شهاب‌شکن": "plasma",
    "تندرمهر": "plasma",
    "آذرخش‌تن": "plasma",
    "شعله‌سای": "plasma",
}

# derived view: element -> [names]. Built from SPECIES so the two can never drift.
SPECIES_NAMES: dict[str, list[str]] = {}
for _name, _element in SPECIES.items():
    SPECIES_NAMES.setdefault(_element, []).append(_name)


def species_element(name: str) -> str | None:
    """The element a species name belongs to, or None if it isn't a known species
    (e.g. a creature created before the registry existed)."""
    return SPECIES.get(name)

# Element advantage is deliberately strong so picking the RIGHT element is a real,
# match-deciding strategy (a hunt you'd lose neutral becomes winnable with the right
# creature). Attacker with the advantage deals 1.45×; on the wrong side, 0.55×.
STRONG_MULTIPLIER = 1.45
WEAK_MULTIPLIER = 0.55

RARITY_ORDER = ["common", "rare", "epic", "legendary", "mythic"]

RARITY_LABELS = {
    "common": "⚪ معمولی",
    "rare": "🔵 نایاب",
    "epic": "🟣 حماسی",
    "legendary": "🟡 افسانه‌ای",
    "mythic": "🔴 اساطیری",
}

RARITY_STAT_MULTIPLIER = {
    "common": 1.0,
    "rare": 1.15,
    "epic": 1.35,
    "legendary": 1.6,
    "mythic": 2.0,
}

# ── Equipment-only rarities above mythic (never on kaiju, never rolled as drops) ─
# Mythic +25 multiplier = 2.0 × (1 + 24×0.15) = 9.2 — that is the 100% baseline.
# Ascended curve is (start_mult, per_level_growth, max_level) so power =
#   start × (1 + (level-1) × growth) × EQUIPMENT_BASE_BONUS[stat]
# Tuned vs mythic+25: titan+1≈110%, +10≈140%; cosmic+1≈155%, +10≈200%.
EQUIP_RARITY_ORDER = RARITY_ORDER + ["titan", "cosmic"]
EQUIP_RARITY_LABELS = {
    **RARITY_LABELS,
    "titan": "🔱 تایتان",
    "cosmic": "🌌 کیهانی",
}
EQUIP_RARITY_STAT_MULTIPLIER = {
    **RARITY_STAT_MULTIPLIER,
    # titan/cosmic ignore this table — EQUIP_ASCENDED_CURVE replaces both rarity×level
}
EQUIP_ASCENDED_CURVE = {
    "titan": (10.12, 0.0303, 10),
    "cosmic": (14.26, 0.0323, 10),
}
EQUIP_ASCENDED_RARITIES = frozenset(EQUIP_ASCENDED_CURVE)
EQUIP_MELT_DUST = {"common": 1, "rare": 3, "epic": 8, "legendary": 25, "mythic": 80}
EQUIP_MELT_LEVEL_BONUS = 0.5
# levels above this add no more melt dust — old cheap +25 hoards must not flood the
# furnace (owner 2026-12-04); a +25 mythic melts like a +10 one
EQUIP_MELT_LEVEL_CAP = 10
EQUIP_MELT_MYTHIC_SHARDS = 1          # shards per melted mythic (no level bonus since 2026-12-04)
EQUIP_MELT_MYTHIC_DAILY = 20          # mythic pieces a player may melt per game day (lowest level first)
EQUIP_MELT_LEGENDARY_SHARD_CHANCE = 0.20
EQUIP_DUST_PER_SHARD = 500
EQUIP_DUST_TO_SHARD_DAILY = 20    # this, the weekly cores and the mythic melts: doubled by the owner 2026-12-24
EQUIP_SHARDS_PER_CORE = 25
EQUIP_SHARD_TO_CORE_WEEKLY = 4
EQUIP_NIGHTMARE_CORE_CHANCE = 0.10
EQUIP_ASCEND_TITAN = {
    "cores": 3, "dust": 20_000, "gold": 3_000_000,   # owner 2026-12-04 (was 1.5M)
    "need_rarity": "mythic", "need_level": 30, "sacrifices": 2,   # owner 2026-12-03: titan from mythic +30 (was +25)
}
EQUIP_ASCEND_COSMIC = {
    "fragments": 1, "cores": 10, "dust": 100_000, "gold": 10_000_000,   # owner 2026-12-04 (was 2M)
    "need_rarity": "titan", "need_level": 10, "sacrifices": 2,
}
EQUIP_HARD_UPGRADE_MIN_TARGET = 21
# +26…+30 (owner 2026-12-03, forge level 6): the same climb continued
EQUIP_HARD_SHARD_COST = {21: 1, 22: 2, 23: 3, 24: 4, 25: 5, 26: 6, 27: 7, 28: 8, 29: 9, 30: 10}
EQUIP_HARD_FAIL_CHANCE = {21: 0.10, 22: 0.15, 23: 0.20, 24: 0.25, 25: 0.30,
                          26: 0.32, 27: 0.34, 28: 0.36, 29: 0.38, 30: 0.40}
# «محافظ کوره» (owner 2026-12-23): optional dust on one +21…+30 try — half the fail chance.
# Dust had no use before the first titan, so it piled up.
EQUIP_GUARD_DUST = {t: 200 * (t - 20) for t in range(21, 31)}
EQUIP_GUARD_FAIL_MULT = 0.5
# Ascended upgrades (titan/cosmic +1→+10): materials scale with *current* level
# (see titan_upgrade_cost / cosmic_upgrade_cost below).
EQUIP_COSMIC_CORE_LEVELS = frozenset({5, 10})  # target levels that also cost 1 star core
EQUIP_ASCENDED_FAIL_START = 0.20
EQUIP_ASCENDED_FAIL_END = 0.40
EQUIP_ASCEND_ANNOUNCE = True
EQUIP_BLACKSMITH_ASCEND_LEVEL = 5  # forge must be maxed for titan/cosmic work

# ── Phase-2 mat drip (small steady sources beyond melt) ──────────────────────
EQUIP_MAT_DUNGEON_SHARDS = {"normal": 1, "hard": 2, "nightmare": 3, "endless": 1}
EQUIP_MAT_DUNGEON_DUST = (100, 300)  # inclusive roll on clear (WON)
EQUIP_MAT_WORLDBOSS_SHARD = 1
EQUIP_MAT_WORLDBOSS_TOP10_SHARD = 5
EQUIP_MAT_WORLDBOSS_FIRST_SHARD = 10
EQUIP_MAT_ARENA_CHEST_DUST = {
    "silver": 50, "golden": 120, "magical": 200, "mega": 300,
}
EQUIP_MAT_ARENA_CHEST_SHARD_CHANCE = 0.05
EQUIP_MAT_WAR_CHEST_DUST = {
    "silver": 200, "golden": 400, "magical": 800,
}
EQUIP_MAT_DAILY_LOGIN_DUST = 100

# ── Equipment perks (phase 2) ────────────────────────────────────────────────
EQUIP_PERK_SLOTS = {"titan": 2, "cosmic": 3}   # mythic has none (owner 2026-11-29): powers are the ascended tiers' prize
EQUIP_PERK_ENGRAVE = {"cores": 1, "shards": 10, "dust": 5_000}
EQUIP_PERK_REFORGE = {"cores": 1, "shards": 10, "dust": 10_000}
EQUIP_PERK_REFORGE_LOCK_EXTRA_CORE = 1  # cosmic lock costs +1 core
EQUIP_PERK_MERGE_DUST_PER_LEVEL = 5_000  # dust = this × current level n
# «تقویت قدرت»: raise a perk a level with forge mats, no donor item (mythic has no power slot, so a
# donor would be a whole titan). Keyed by the CURRENT level → cost of reaching the next one.
EQUIP_PERK_LEVELUP = {
    1: {"cores": 1, "shards": 15, "dust": 15_000},
    2: {"cores": 2, "shards": 30, "dust": 40_000},
}
EQUIP_PERK_HYBRID_CORES = 2
EQUIP_PERK_RARITY_WEIGHTS = {"common": 60, "rare": 28, "epic": 10, "legendary": 2}
EQUIP_PERK_ANNOUNCE_LEGENDARY = True
EQUIP_PERK_ANNOUNCE_HYBRID_FIRST = True
EQUIP_PERK_CAP_DODGE = 0.25
EQUIP_PERK_CAP_DR = 0.30
EQUIP_PERK_CAP_REFLECT = 0.30
EQUIP_BLACKSMITH_PERK_LEVEL = 5

# ── The single power anchor the whole reward economy is balanced against ──────
# This is the combat_rating of a FULLY-maxed kaiju: a mythic 5★ at max level, every
# body part at its 140 cap, four mythic +25 pieces, and every research track maxed
# (measured at 11,581 — see the shell check — rounded to a clean 11,500). Hunt's
# max-loot power, the arena bot/guardian ceiling, and the mine-influence reference
# all key off THIS constant, so a maxed kaiju always sits at exactly 100% of each
# curve. It's a FIXED number on purpose: if the real achievable max later drifts a
# little (a balance tweak, a new part cap), the reward percentages don't silently
# move with it — everything stays balanced until this value is deliberately changed.
MAX_KAIJU_POWER = 11500
# «فرم سیاه» (game/shadow.py): each of its levels adds this much power to a creature AND lifts
# that creature's own cap by the same amount (11,500 → 12,500 at level 5). Nothing else moves
# the cap — see power_cap().
SHADOW_MAX_LEVEL = 5
SHADOW_POWER_PER_LEVEL = 200


# 🔮 crystal / ⚛️ plasma (2026-11-05): the transfer-proof elements — harder to max (research ×2,
# no trading), so their body parts reach higher (see part_upgrade_cap) and their ceiling sits above
# the rest. A fully-maxed mythic 5★ with 180-level parts measured 13,341 on prod; rounded down like
# MAX_KAIJU_POWER so it is reachable a little before every last level.
PREMIUM_ELEMENTS = ("crystal", "plasma")
PREMIUM_MAX_POWER = 13000


def is_premium_element(element) -> bool:
    return element in PREMIUM_ELEMENTS


def base_power_cap(element=None) -> int:
    """The ceiling before the black form: PREMIUM_MAX_POWER for crystal/plasma, else MAX_KAIJU_POWER."""
    return PREMIUM_MAX_POWER if is_premium_element(element) else MAX_KAIJU_POWER


# Ascended gear (titan / cosmic) lifts its wearer's ceiling per worn piece, like the black form
# does: 20% of the maxed mythic+25 kaiju already sat AT the cap (prod 2026-11-28), so without this
# the new tiers would have changed nothing for exactly the players they were made for.
EQUIP_GEAR_CAP_BONUS = {"titan": 200, "cosmic": 400}
# Worn MYTHIC gear above +25 (forge level 6, owner 2026-12-03) lifts the ceiling too: +20 per level
# past +25, so a +30 piece gives +100 and a full +30 set +400. Sized from the raw gain: +25 → +30
# is about half of what +25 → titan +1 adds, and titan +1 (+200) stays the bigger lift.
# MAX_KAIJU_POWER itself does not move — hunt loot, arena bots, tower and mines are anchored on it.
EQUIP_HIGH_LEVEL_CAP_RARITY = "mythic"
EQUIP_HIGH_LEVEL_CAP_PER_LEVEL = 20


def gear_cap_bonus(equipped_items) -> int:
    total = 0
    for i in (equipped_items or ()):
        rarity = getattr(i, "rarity", "")
        total += EQUIP_GEAR_CAP_BONUS.get(rarity, 0)
        if rarity == EQUIP_HIGH_LEVEL_CAP_RARITY:
            total += EQUIP_HIGH_LEVEL_CAP_PER_LEVEL * max(0, int(getattr(i, "level", 0) or 0) - EQUIPMENT_SOFT_LEVEL)
    return total


def real_kaiju_power_cap() -> int:
    """The power that earns the wheel's full prizes: crystal/plasma ceiling, black form 5, four cosmic
    pieces and 20% of engraved powers. Wheel prizes scale up to THIS, not the older MAX_KAIJU_POWER
    anchor used by hunts and mines. The limit of the powers went to 40% on 2026-12-30 and this number
    stayed on purpose: raising it would have cut everybody else's prizes."""
    raw = (PREMIUM_MAX_POWER
           + SHADOW_POWER_PER_LEVEL * SHADOW_MAX_LEVEL
           + 4 * EQUIP_GEAR_CAP_BONUS["cosmic"])
    return round(raw * 1.20)


def power_cap(creature, equipped_items=None) -> int:
    """This creature's power ceiling: its element's base cap, raised by its black-form level and
    by worn titan / cosmic gear (pass `equipped_items`; without it the gear part is 0).
    The crystal/plasma ceiling is a PLAYER's reward only: the unsaved, ownerless stand-ins the game
    fights with (arena bots, Mugen guardians, hunt targets, campaign / idle-dungeon enemies) keep
    MAX_KAIJU_POWER even when they roll crystal or plasma, so no opponent got harder."""
    element = getattr(creature, "element", None) if getattr(creature, "owner_id", None) else None
    return (base_power_cap(element)
            + SHADOW_POWER_PER_LEVEL * max(0, int(getattr(creature, "shadow_level", 0) or 0))
            + gear_cap_bonus(equipped_items))


def shadow_bonus(creature) -> int:
    return SHADOW_POWER_PER_LEVEL * max(0, int(getattr(creature, "shadow_level", 0) or 0))

# A creature's MAX level is set by its rarity (the base ceiling) plus its star tier
# (fusion raises the ceiling). So rarity matters twice — higher rarity has both
# stronger per-level stats (RARITY_STAT_MULTIPLIER) AND a higher level ceiling —
# and fusing to more stars unlocks more levels on top.
CREATURE_MAX_LEVEL_BY_RARITY = {
    "common": 20,
    "rare": 40,
    "epic": 60,
    "legendary": 80,
    "mythic": 100,
}
CREATURE_MAX_LEVEL_PER_STAR = 10  # each ⭐ above the first raises the ceiling by this


def creature_max_level(rarity: str, star_level: int = 1) -> int:
    base = CREATURE_MAX_LEVEL_BY_RARITY.get(rarity, 20)
    return base + max(0, (star_level or 1) - 1) * CREATURE_MAX_LEVEL_PER_STAR

# chance that a fusion result upgrades one tier above the higher-rarity parent
RARITY_UPGRADE_CHANCE = {
    "common": 0.25,
    "rare": 0.15,
    "epic": 0.08,
    "legendary": 0.03,
}

# odds when opening a Bio-Crate (game/lootbox.py) — a completely separate roll from
# fusion's upgrade chance above, spec'd independently by the economy design
LOOTBOX_RARITY_WEIGHTS = {
    "common": 70,
    "rare": 20,
    "epic": 7,
    "legendary": 2.5,
    "mythic": 0.5,
}

STARTER_BASE_HP = 50
STARTER_BASE_ATK = 10
STARTER_BASE_DEF = 10
STARTER_BASE_SPD = 10

DUEL_WIN_COINS = 30  # legacy flat reward; free duels now use duel_win_reward() below
DUEL_WIN_XP = 20
DUEL_LOSE_XP = 5

# A free «دوئل» now costs energy (like every other combat action) and pays a reward
# that SCALES with the opponent you beat — flat 30 gold that ignored the fight and
# cost nothing was the complaint. Reward keys off the loser's level, so beating a
# stronger player is worth more, and there's a small دی‌ان‌ای cut on top.
DUEL_ENERGY_COST = 1
DUEL_WIN_COINS_BASE = 20
DUEL_WIN_COINS_PER_OPP_LEVEL = 7
DUEL_WIN_COINS_CAP = 300
DUEL_WIN_XP_BASE = 15
DUEL_WIN_XP_PER_OPP_LEVEL = 3
DUEL_WIN_DNA_PER_OPP_LEVEL = 0.5  # e.g. beating a level-10 opponent → 5 دی‌ان‌ای


def duel_win_reward(opponent_level: int) -> dict:
    """Scaled reward for winning a free duel against a creature at `opponent_level`."""
    lvl = max(1, opponent_level)
    rebase = 50 / 30  # ENERGY_REBASE (defined further down)
    return {
        "coins": round(min(DUEL_WIN_COINS_CAP, DUEL_WIN_COINS_BASE + lvl * DUEL_WIN_COINS_PER_OPP_LEVEL) * rebase),
        "xp": round((DUEL_WIN_XP_BASE + lvl * DUEL_WIN_XP_PER_OPP_LEVEL) * rebase),
        "dna": int(lvl * DUEL_WIN_DNA_PER_OPP_LEVEL * rebase),
    }

# only GOLD is transferable between players — دی‌ان‌ای and diamonds are not, to keep
# the premium/genetic economies from being farmed across throwaway accounts
GIVE_RESOURCE_ALIASES = {
    "coins": "coins",
    "coin": "coins",
    "gold": "coins",
    "سکه": "coins",
    "طلا": "coins",
}
# Player-facing name for DNA. Latin «DNA» breaks RTL Telegram/mini text runs — always use this.
DNA_LABEL = "دی‌ان‌ای"
GIVE_RESOURCE_LABELS = {"coins": "طلا", "dna_fragments": DNA_LABEL, "diamonds": "الماس"}

MUTATION_EVENT_STAT_LABELS = {
    "base_hp": "❤️ HP",
    "base_atk": "⚔️ ATK",
    "base_def": "🛡 DEF",
    "base_spd": "💨 SPD",
}
MUTATION_EVENT_HP_BONUS = (2, 6)
MUTATION_EVENT_OTHER_BONUS = (1, 3)

# interactive skill-based duel (the "advanced" battle mode, as opposed to /duel's
# instant auto-resolve — used when both players want to play the fight out live)
SKILL_USES_PER_BATTLE = 2
BATTLE_CRIT_CHANCE = 0.12
BATTLE_CRIT_MULTIPLIER = 1.5

ELEMENT_SKILLS = {
    "fire": {"name": "🔥 گلوله آتشین", "desc": "دمیج ویرانگر مضاعف", "power_mult": 2.0},
    "water": {"name": "💧 موج شفا", "desc": "۲۵٪ HP ماکسیمم رو ترمیم می‌کنه", "heal_pct": 0.25},
    "earth": {"name": "🪨 دیوار سنگی", "desc": "نیمی از ضربه‌ی بعدی حریف رو خنثی می‌کنه", "shield_pct": 0.5},
    "electric": {"name": "⚡ شوک برق", "desc": "حریف یک نوبت برق می‌گیره و از دست می‌ده", "stun": True},
    "crystal": {"name": "🔮 منشور بازتابنده", "desc": "دمیج کریستالی و سپر محافظتی", "power_mult": 1.7, "shield_pct": 0.4},
    "plasma": {"name": "⚛️ انفجار پلاسما", "desc": "شلیک پرتو فوق‌حرارتی و دمیج سنگین", "power_mult": 2.2},
}

# daily caps for actions with no natural cooldown of their own (guardian stipend is a
# once-a-day claim, not a grindable action, so a flat daily cap fits it — feed/raid_attack
# use the regenerating energy pool below instead, which encourages checking back
# throughout the day rather than dumping everything in one sitting)
ENERGY_CAPS = {
    "guardian_stipend": 1,
    "free_bronze_box": 1,
    "free_silver_box": 1,
}

# The guardian's daily salary scales with the power of the guardian creature: a
# maxed creature (power == ARENA_BOT_MAX_POWER) earns the full amount, weaker
# guardians earn proportionally less down to a small floor (so even a fresh
# guardian gets something worth claiming). Paid once per day PER PLAYER — the
# daily-action log is keyed on the user, so it's shared across every group.
GUARDIAN_SALARY_MIN_COINS = 1_000
GUARDIAN_SALARY_MIN_DNA = 40

# regenerating stamina pool spent on feed/raid_attack — refills over real time instead
# of resetting once a day, so there's a reason to come back every couple hours
# ── Energy re-base (Oct 2026): fewer, bigger actions ──
# The bar went from 50 @ 6 min to 30 @ 10 min: it still fills in 5 hours, but a full bar
# is 30 taps instead of 50 (the most active players were pressing «شکار» 100–200 times a
# day). EVERYTHING paid per energy is multiplied by ENERGY_REBASE (= 50/30) so a full bar
# and a full day pay exactly what they did, and every «do it N times» target is ×0.6.
# When adding a reward for an action that costs energy, multiply it by ENERGY_REBASE.
MAX_ENERGY = 30
MAX_ENERGY_SUBSCRIBER = 60   # any active subscription (was 100 when the base was 50)
ENERGY_REBASE = 50 / 30
# Diamond-vein group drops are the only diamond source that scales with how many
# groups you're in, so they get a stricter-than-normal gate on top of the general
# drop cooldown: a per-player 1-hour cooldown AND a hard daily cap. Stops players
# from farming diamonds by sweeping the vein drop across dozens of groups.
DIAMOND_VEIN_COOLDOWN_MINUTES = 60
DIAMOND_VEIN_DAILY_CAP = 1  # a player may claim at most one diamond vein per day
JACKPOT_DROP_DAILY_CAP = 3   # a player may claim at most 3 rare jackpots per day across all groups
ENERGY_REGEN_MINUTES = 10  # empty -> full in 5 hours
# Instant diamond refill is priced by how many points are actually missing
# (max includes gold-sub / relic / alliance). ≤40 → mid, >40 → high.
ENERGY_REFILL_HIGH_THRESHOLD = 40
ENERGY_REFILL_COST_MID = 30
ENERGY_REFILL_COST_HIGH = 50
ENERGY_REFILL_DIAMOND_COST = ENERGY_REFILL_COST_MID  # legacy alias (admin defaults)
FEED_ENERGY_COST = 1
RAID_ATTACK_ENERGY_COST = 1
GUARDIAN_CHALLENGE_ENERGY_COST = 1
HUNT_ENERGY_COST = 1
# a group «اتک» on a player loots this share of the loser's gold (capped), instead
# of a flat reward. The gold cap is the ATTACKER's main-hall level × 50,000
# (hall 1 → 50k … hall 6 → 300k). DNA keeps the old 1/20 ratio of that gold cap.
GROUP_ATTACK_LOOT_PERCENT = 0.10
GROUP_ATTACK_LOOT_PER_HALL = 50_000
GROUP_ATTACK_LOOT_CAP = 100_000  # hall-2 equivalent; live cap is group_attack_loot_caps()
GROUP_ATTACK_DNA_CAP = 5_000
# flat rest between group PvP «اتک»s (attacker-scoped; raid-boss hits use RAID_COOLDOWN_SECONDS)
GROUP_PVP_COOLDOWN_SECONDS = 300

# consecutive daily /start streak — resets if a day is missed, capped so late-game
# players don't snowball into absurd payouts
# Legacy constants — rewards now live in game.login_calendar.DAY_REWARDS (30-day cycle).
LOGIN_STREAK_BASE_COINS = 15
LOGIN_STREAK_COINS_PER_DAY = 10
LOGIN_STREAK_CAP_DAYS = 30
LOGIN_STREAK_DNA_EVERY = 5  # bonus دی‌ان‌ای every N-day milestone
LOGIN_STREAK_DNA_BONUS = 10

# key -> {action, target, label, coins, dna}
# Missions may pay "speedup": <minutes> on top of coins/dna — that's the main way
# a player keeps a stock of build-timer cards, since they aren't sold anywhere.
MISSION_DEFS = {
    # DAILY missions (reset at Tehran midnight). Every one is doable alone in the private
    # chat — the weekly box track needs ~88% of ALL points, so nothing here may depend on
    # a group or an alliance. Rewards are in «hunt units» (game.daily.mission_unit: what
    # one won «هم‌سطح» hunt pays THIS player), so a mission is worth the same number of
    # hunts at every stage of the game instead of a flat trickle of gold:
    #   gold_u × unit gold, dna_u × unit دی‌ان‌ای, plus the fixed extras.
    "hunt_5": {"action": "hunt", "target": 3, "label": "شکار (۳ بار)",
               "gold_u": 1.5, "dna_u": 1.5, "capsule": ("small", 2), "points": 10},
    "hunt_15": {"action": "hunt", "target": 9, "label": "شکار (۹ بار)",
                "gold_u": 3.0, "dna_u": 3.0, "speedup": 10, "points": 15},
    "arena_attack_3": {"action": "arena_attack", "target": 2, "label": "حمله در آرنا (۲ بار)",
                       "gold_u": 1.5, "dna_u": 1.0, "points": 10},
    "arena_attack_8": {"action": "arena_attack", "target": 5, "label": "حمله در آرنا (۵ بار)",
                       "gold_u": 3.0, "dna_u": 2.0, "speedup": 15, "points": 15},
    "feed_5": {"action": "feed", "target": 3, "label": "تغذیه‌ی هیولا (۳ بار)",
               "gold_u": 1.0, "dna_u": 0.5, "capsule": ("small", 3), "points": 10},
    "collect_3": {"action": "collect", "target": 3, "label": "جمع‌آوری از ساختمان‌ها (۳ بار)",
                  "gold_u": 1.0, "dna_u": 1.0, "points": 10},
    # counts a mission that CAME BACK (dispatch._pay), not a send: send + «لغو» used to tick it
    "dispatch_1": {"action": "dispatch_done", "target": 1, "label": "تموم کردن یک مأموریت اعزامی",
                   "gold_u": 1.5, "dna_u": 1.0, "speedup": 5, "points": 10},
    "wheel_1": {"action": "wheel_spin", "target": 1, "label": "چرخوندن گردونه‌ی شانس",
                "gold_u": 0.5, "dna_u": 0.0, "points": 5},
}

# WEEKLY missions (reset with the arena week — Monday, Tehran). Harder, more points,
# bigger rewards. Progress is the SUM of the week's daily counters for the action.
# The two that need other people (raid = alliance, fusion = spare duplicates) are a
# small enough share that the top box is reachable without them.
WEEKLY_MISSION_DEFS = {
    "w_hunt_70": {"action": "hunt", "target": 42, "label": "شکار (۴۲ بار در هفته)",
                  "gold_u": 10, "dna_u": 10, "diamonds": 10, "points": 40},
    "w_arena_35": {"action": "arena_attack", "target": 21, "label": "حمله در آرنا (۲۱ بار در هفته)",
                   "gold_u": 10, "dna_u": 6, "diamonds": 10, "points": 40},
    "w_dispatch_10": {"action": "dispatch_done", "target": 10, "label": "۱۰ مأموریت اعزامی کامل در هفته",
                      "gold_u": 8, "dna_u": 8, "speedup": 60, "points": 30},
    "w_collect_15": {"action": "collect", "target": 15, "label": "جمع‌آوری از ساختمان‌ها (۱۵ بار در هفته)",
                     "gold_u": 5, "dna_u": 5, "points": 20},
    "w_feed_25": {"action": "feed", "target": 15, "label": "تغذیه‌ی هیولا (۱۵ بار در هفته)",
                  "gold_u": 5, "dna_u": 2, "capsule": ("medium", 2), "points": 20},
    "w_raid_10": {"action": "raid_attack", "target": 6, "label": "ضربه به باس رید (۶ بار در هفته)",
                  "gold_u": 6, "dna_u": 6, "diamonds": 5, "points": 25},
    "w_fusion_1": {"action": "fusion", "target": 1, "label": "یک ادغام در هفته",
                   "gold_u": 6, "dna_u": 2, "speedup": 60, "points": 15},
}

MISSION_DAILY_POINTS = sum(m["points"] for m in MISSION_DEFS.values())
MISSION_WEEKLY_POINTS = sum(m["points"] for m in WEEKLY_MISSION_DEFS.values())
# everything a player could possibly score in one week
MISSION_WEEK_MAX_POINTS = MISSION_DAILY_POINTS * 7 + MISSION_WEEKLY_POINTS

# The weekly BOX TRACK: reach a share of the week's maximum points → open a box (an
# arena-chest tier, opened on the spot). Boxes get better up the track and the last one
# is the Omega (mega) box at ~88% — i.e. roughly «did almost everything all week».
MISSION_BOX_TRACK = (
    (0.08, "silver"),
    (0.20, "silver"),
    (0.35, "golden"),
    (0.52, "golden"),
    (0.70, "magical"),
    (0.88, "mega"),
)


def mission_box_thresholds() -> list[tuple[int, str]]:
    """[(points needed, chest tier)] for the weekly track, rounded to a tidy 5."""
    return [(int(round(MISSION_WEEK_MAX_POINTS * frac / 5.0)) * 5, tier) for frac, tier in MISSION_BOX_TRACK]


# Starter pack of build-timer cards. The early main-hall upgrades are the slowest
# part of a new player's first session, so they get enough cards to blow through
# the first couple of them instead of staring at a countdown.
STARTING_SPEEDUP_CARDS = {5: 3, 30: 1}

# generous welcome package — a new player should be able to build, forge, and open
# a diamond box on day one instead of grinding before the game opens up
STARTING_COINS = 5000
STARTING_DNA = 100
STARTING_DIAMONDS = 100

# The first lab name is set free at /start. Changing it afterwards costs diamonds,
# and each rename costs more than the last so a name isn't churned casually:
# rename #1 = 100, #2 = 200, #3 = 300, …
LAB_RENAME_BASE_COST = 100


def lab_rename_cost(renames_done: int) -> int:
    if renames_done < 0:  # the lab still carries its auto-given name → the first rename is free
        return 0
    return LAB_RENAME_BASE_COST * (max(0, renames_done) + 1)


# Feeding spends ENERGY as well as gold on purpose — with gold alone a rich player could
# buy a whole level cap in a minute. Re-based with the energy change (was 20 gold → 15 XP).
FEED_COST_COINS = 33
FEED_XP_GAIN = 25

TRAIN_COOLDOWN_HOURS = 4
TRAIN_XP_GAIN = 40

# 🧪 XP capsules — the ONLY way to «تغذیه» a creature now (feeding no longer costs
# gold). Three tiers with escalating XP, bought in the daily shop. Stored per-user as
# a {tier: count} dict on User.xp_capsules. `xp` is instant creature XP per capsule.
# Ordered small→large; feeding «همه» consumes the biggest first so a nearly-maxed
# creature wastes the fewest.
# «غذای هیولا» — live animals your kaiju eats for XP. Three sizes (mouse/chicken/cat).
# Keys stay small/medium/large (stored on User.xp_capsules), only the flavour changed.
XP_CAPSULES = {
    "small":  {"emoji": "🐭", "label": "موش", "xp": 30},
    "medium": {"emoji": "🐔", "label": "مرغ", "xp": 120},
    "large":  {"emoji": "🐱", "label": "گربه", "xp": 500},
}
XP_CAPSULE_ORDER = ("small", "medium", "large")  # small→large

def xp_capsule(tier: str) -> dict:
    return XP_CAPSULES[tier]

# Creature level-up XP scales with the level so deep levels are a real grind.
# It used to be a flat 100 per level, which made level 30 as cheap to reach as
# level 2 and let a fed creature snowball forever. The curve is pinned so that
# the very first level-up (1 -> 2) still costs the old 100 — early game is
# unchanged — and then climbs: ~400 at level 5, ~1000 at level 10, ~2750 at
# level 20. Growth is super-linear (a linear term plus an exponential one) so
# each level costs strictly more than the last.
# Cut ~30% (base 70→49, linear 30→21) to make creature leveling meaningfully easier —
# the deep-level grind read as "خیلی خیلی سخته". Creature LEVEL is a stored field that
# only changes inside add_xp(), never re-derived from xp, so lowering the curve does NOT
# retroactively raise anyone's level; it only makes the NEXT level-ups cheaper (a
# creature already close to a level-up may finish it on its next feed/battle, which is
# the intended relief). The exponent is unchanged, so higher levels still cost more.
CREATURE_XP_BASE = 49
CREATURE_XP_LINEAR = 21
CREATURE_XP_EXPONENT = 1.5


def xp_for_creature_level(level: int) -> int:
    """XP needed to advance FROM `level` to `level`+1. Strictly increasing, so
    leveling a creature deep is a long-term investment rather than a formality."""
    return round(CREATURE_XP_BASE + CREATURE_XP_LINEAR * max(1, level) ** CREATURE_XP_EXPONENT)


LEVEL_UP_HP = 10
LEVEL_UP_ATK = 2
LEVEL_UP_DEF = 2
LEVEL_UP_SPD = 1


def canonical_base_stats(rarity: str, level: int) -> dict[str, int]:
    """The base stats a creature of a given rarity+level SHOULD have — a single curve
    keyed ONLY on rarity and level, so two creatures of the same rarity and level always
    have identical base stats regardless of how they were bred/fused.

    This is exactly the curve a fresh creature follows: it hatches at
    round(STARTER×rarity_mult) (level 1) and gains a flat LEVEL_UP_* per level. Star tier
    is deliberately NOT a factor here — stars raise power through the star_mult in
    effective_stats and unlock a higher level ceiling, so a maxed 5★ still out-powers a
    maxed 1★ of the same rarity without needing inflated base stats. Fusion/breeding no
    longer compound base stats on top of this, which is what let two 'maxed' mythics
    differ by ~25% (سیمرغ 1744 vs کرکس‌دریا 1090 base HP)."""
    mult = RARITY_STAT_MULTIPLIER.get(rarity, 1.0)
    lvl = max(1, int(level))
    return {
        "base_hp": round(STARTER_BASE_HP * mult) + (lvl - 1) * LEVEL_UP_HP,
        "base_atk": round(STARTER_BASE_ATK * mult) + (lvl - 1) * LEVEL_UP_ATK,
        "base_def": round(STARTER_BASE_DEF * mult) + (lvl - 1) * LEVEL_UP_DEF,
        "base_spd": round(STARTER_BASE_SPD * mult) + (lvl - 1) * LEVEL_UP_SPD,
    }

BODY_PARTS = {
    "wings": {"label": "🦋 بال‌ها (سرعت)", "stat": "spd", "bonus": 2},
    "armor": {"label": "🛡 زره (دفاع)", "stat": "def", "bonus": 3},
    "fangs": {"label": "🦷 نیش (حمله)", "stat": "atk", "bonus": 3},
    "poison": {"label": "☠️ غدد سمی (زهر هر راند)", "stat": "poison", "bonus": 1},
}

# Each body part's upgrade cap scales with BOTH rarity and star:
#   • a rarity floor at 1★ — common 20, rare 30, epic 40, legendary 50, mythic 60
#   • +20 per extra star on top of that floor
# so e.g. mythic 1★ caps at 60 and mythic 5★ at the absolute max of 140, while a
# common 5★ still caps at 100. Higher rarity AND more stars (fusion) both raise the
# ceiling, so part power tracks a creature's whole prestige, not just its stars.
PART_UPGRADE_CAP_PER_STAR = 20
PART_UPGRADE_BASE_BY_RARITY = {
    "common": 20, "rare": 30, "epic": 40, "legendary": 50, "mythic": 60,
}
PART_UPGRADE_MAX = 140  # mythic 5★: 60 + 4×20
# 🔮/⚛️ crystal & plasma: +20 on the 1★ floor and +25 a star → mythic 1★ 80, mythic 5★ 180
PREMIUM_PART_FIRST_BONUS = 20
PREMIUM_PART_CAP_PER_STAR = 25
PREMIUM_PART_UPGRADE_MAX = 180  # mythic 5★: 60 + 20 + 4×25


def part_cap_per_star(element=None) -> int:
    return PREMIUM_PART_CAP_PER_STAR if element in PREMIUM_ELEMENTS else PART_UPGRADE_CAP_PER_STAR


def part_upgrade_max(element=None) -> int:
    return PREMIUM_PART_UPGRADE_MAX if element in PREMIUM_ELEMENTS else PART_UPGRADE_MAX


def part_upgrade_cap(rarity: str, star_level: int, element=None) -> int:
    base = PART_UPGRADE_BASE_BY_RARITY.get(rarity, 20)
    if element in PREMIUM_ELEMENTS:
        base += PREMIUM_PART_FIRST_BONUS
    return base + (max(1, star_level) - 1) * part_cap_per_star(element)


# A silent per-rarity discount on body-part upgrades: lower rarities pay less (they're
# the ones a newer/casual player is upgrading), mythic pays the full price. Applied on
# top of part_upgrade_cost; deliberately NOT surfaced anywhere in the UI.
PART_COST_RARITY_MULT = {
    "common": 0.5, "rare": 0.6, "epic": 0.7, "legendary": 0.8, "mythic": 1.0,
}


def part_cost_rarity_mult(rarity: str) -> float:
    return PART_COST_RARITY_MULT.get(rarity, 1.0)

# ── Equipment ────────────────────────────────────────────────────────────────
# 4 slots per creature; at most one equipped item per slot (enforced in
# game/equipment.py, not at the DB level, since a slot is a property of *where*
# an Equipment row is equipped, not a fixed column on Creature).
EQUIPMENT_SLOTS = ["weapon", "armor", "rune", "offhand"]

EQUIPMENT_SLOT_LABELS = {
    "weapon": "⚔️ سلاح",
    "armor": "🛡 زره",
    "rune": "💍 طلسم",
    "offhand": "🧪 غلاف",
}

EQUIPMENT_TEMPLATES = {
    "weapon": ["پنجه‌های فولادی", "شمشیر لیزری", "تبر استخوانی"],
    "armor": ["زره تیتانیومی", "فلس‌های اژدها", "سپر انرژی"],
    "rune": ["حلقه سم", "گردنبند خون‌خوار"],
    "offhand": ["غدد اسیدی", "پرتاب‌کننده آتش"],
}

# base bonus at rarity=common, level=1 — scales up by RARITY_STAT_MULTIPLIER and by
# EQUIPMENT_UPGRADE_BONUS_PCT per +level. "poison" reuses the creature poison-gland
# stat as the DoT mechanic instead of inventing a parallel damage-over-time system.
EQUIPMENT_BASE_BONUS = {
    "weapon": {"atk": 4, "crit_rate": 0.03},
    "armor": {"hp": 15, "def": 4},
    "rune": {"spd": 3, "lifesteal": 0.03},
    "offhand": {"poison": 2},
}

# How each bonus stat is written to a player. `is_percent` matters: crit_rate and
# lifesteal are stored as fractions (0.03), and printing those raw would show a
# "+0.03 crit" that reads like a rounding error rather than +3%.
EQUIPMENT_BONUS_LABELS = {
    "atk": ("حمله", False),
    "hp": ("جان", False),
    "def": ("دفاع", False),
    "spd": ("سرعت", False),
    "poison": ("زهر", False),
    "crit_rate": ("کریتیکال", True),
    "lifesteal": ("جون‌خواری", True),
}

# absolute ceiling (blacksmith level 6 x 5 levels each — level 6 needs main hall 6, owner
# 2026-12-03); the *effective* cap for a player is game.blacksmith.equipment_cap()
EQUIPMENT_MAX_LEVEL = 30
EQUIPMENT_UPGRADE_BONUS_PCT = 0.15  # each +level up to +25 adds 15% on top of the base bonus
# +26…+30 add only 5% each, so mythic +30 (2.0 × 4.85 = 9.7, see equip_level_mult) stays under
# titan +1 (10.12) and the ascended tiers keep their point (owner 2026-12-03)
EQUIPMENT_SOFT_LEVEL = 25
EQUIPMENT_UPGRADE_BONUS_PCT_HIGH = 0.05
# the transfer fee curve stays anchored at +25 (the old max) so existing items don't get cheaper
EQUIP_TRANSFER_FULL_LEVEL = 25


def equip_level_mult(level: int) -> float:
    """The level part of a normal (non-ascended) item's multiplier: 1 at +1, 4.6 at +25, 4.85 at +30."""
    lv = max(1, int(level or 1))
    return (1 + (min(lv, EQUIPMENT_SOFT_LEVEL) - 1) * EQUIPMENT_UPGRADE_BONUS_PCT
            + max(0, lv - EQUIPMENT_SOFT_LEVEL) * EQUIPMENT_UPGRADE_BONUS_PCT_HIGH)
EQUIPMENT_UPGRADE_GOLD_COST = 40  # per +level, scaled by current level in upgrade_cost-style formula
# same-slot equipment fusion (any sword into any sword): flexible but risky, unlike
# the risk-free exact-duplicate upgrade. Better/rarer sacrifices improve the odds.
EQUIPMENT_FUSE_FAIL_CHANCE = 0.35
EQUIPMENT_DUPES_TO_UPGRADE = 1  # duplicate equipment (same slot+template+rarity) consumed per +level

BASE_CRIT_CHANCE = 0.10
BASE_LIFESTEAL = 0.0

# ── Economy: loot boxes, fusion, wagered duels, alliance heist ────────────────
BIOCRATE_GOLD_COST = 500   # doubled per owner request (was 250)
BIOCRATE_DNA_COST = 150    # sink rebalance 2026-12-07 (was 60; before that 30 / 15)

# Genetic-box TICKETS: earned by exchanging spare gear (see game/equipment.py). One
# ticket opens one basic genetic box for free. A mythic piece is worth 2, a legendary 1.
EQUIP_TICKET_VALUE = {"mythic": 2, "legendary": 1}

# «بازیافت به طلا»: unequipped gear turned into gold in bulk (game/equipment.py). Base gold
# for a +1 piece; each level above +1 adds EQUIP_RECYCLE_LEVEL_BONUS of the base, so some
# of the forge gold comes back. Kept well under what the gear costs to get: the gear of a
# basic genetic box (500 gold + 30 دی‌ان‌ای) recycles for ~80 gold on average, so buying boxes
# to recycle them can never make gold.
EQUIP_RECYCLE_GOLD = {"common": 40, "rare": 100, "epic": 250, "legendary": 450, "mythic": 900}
EQUIP_RECYCLE_LEVEL_BONUS = 0.5
BIOCRATE_CREATURE_CHANCE = 0.08  # 8% yields a creature (was 4%; owner 2026-12-17)

# Rarity split when the crate rolls a creature. Mythic *overall* odds match the
# pre-2026-12-17 tables (owner 2026-12-17: keep higher kaiju chance, restore mythic).
# basic: 8% × 0.15% = 0.012% overall mythic kaiju (same as old 4% × 0.3%).
BIOCRATE_CREATURE_RARITY_WEIGHTS = {
    "common": 83.15,
    "rare": 14,
    "epic": 1.7,
    "legendary": 0.7,
    "mythic": 0.15,
}

# Bio-Crate tiers (owner 2026-12-17): less gold/DNA side loot, more speedup cards,
# higher kaiju chance. Mythic kaiju/equip overall % restored 2026-12-17 (equip_chance
# back to pre-tune so mythic gear lines match; creature mythic weights scaled).
BIOCRATE_TIERS = {
    "basic": {
        "label": "📦 باکس ژنتیکی معمولی", "gold": BIOCRATE_GOLD_COST, "dna": BIOCRATE_DNA_COST,
        "creature_chance": BIOCRATE_CREATURE_CHANCE, "weights": BIOCRATE_CREATURE_RARITY_WEIGHTS,
        "equip_weights": LOOTBOX_RARITY_WEIGHTS,  # standard: mostly common gear
        "equip_chance": 0.50,  # mythic gear overall = old (0.50 × 0.5%)
        # alchemy_t*: «کیمیاگری» seals (2/4/6), only in the epic and legendary boxes (owner
        # 2026-12-21; their old share went to speedup); speedup = 5/15/30-min cards
        "side_prizes": {
            "coins": 12, "dna": 6, "dust": 5, "ticket": 3, "speedup": 52,
        },
        "dust": (1, 3),
        "speedup_choices": ((5, 55), (15, 35), (30, 10)),
    },
    "rare": {
        "label": "🎁 باکس ژنتیکی نایاب", "gold": 4000, "dna": 550,
        "creature_chance": 0.16,
        # mythic overall 0.10% (old): 16% × 0.625%
        "weights": {"common": 53.375, "rare": 39, "epic": 5, "legendary": 2.3, "mythic": 0.625},
        "equip_weights": {"common": 10, "rare": 55, "epic": 25, "legendary": 8, "mythic": 2},
        "equip_chance": 0.45,
        "side_prizes": {
            "coins": 12, "dna": 6, "dust": 5, "ticket": 3, "shards": 0.5, "speedup": 58,
        },
        "dust": (5, 15),
        "speedup_choices": ((5, 45), (15, 40), (30, 15)),
    },
    "epic": {
        "label": "💎 باکس ژنتیکی حماسی", "gold": 10000, "dna": 1_100,
        "creature_chance": 0.24,
        # mythic overall ≈0.311% (old 18% × 1.7/98.4): 24% × 1.296%
        "weights": {"common": 40.404, "rare": 45, "epic": 8.7, "legendary": 4, "mythic": 1.296},
        "equip_weights": {"common": 3, "rare": 20, "epic": 50, "legendary": 20, "mythic": 7},
        "equip_chance": 0.40,
        "side_prizes": {
            "coins": 10, "dna": 5, "dust": 5, "ticket": 3, "shards": 1,
            "alchemy_t2": 1.2, "alchemy_t4": 1.6, "alchemy_t6": 0.8, "speedup": 58.4,   # seals: a tenth of before
        },
        "dust": (10, 25),
        "speedup_choices": ((5, 35), (15, 40), (30, 25)),
    },
    "legendary": {
        # Price = 5× حماسی. Good drops (epic/legendary/mythic kaiju + gear) target ≈7×
        # حماسی overall. Ordinary/common (and rare) removed — only حماسی+ tiers.
        # Equip: full 7× on mythic (19.6%) + as much legendary as the band allows
        # (~50%; 7× of حماسی's 8% would be 56%). Epic-gear 7× of 20% can't fit beside that.
        "label": "👑 باکس ژنتیکی افسانه‌ای", "gold": 50000, "dna": 5_500,
        "full_hall": 5,   # the full price from the hall of 5★ kaiju on, not from the cap (owner 2026-12-21)
        "creature_chance": 0.24,
        # overall ≈ epic 14.7% · legendary 6.8% · mythic 2.2%  (= 7× حماسی)
        "weights": {"epic": 61.27, "legendary": 28.17, "mythic": 9.13},
        # overall ≈ legendary 50.4% · mythic 19.6%  (mythic = 7× حماسی; legendary ≈6.3×)
        "equip_weights": {"legendary": 72.0, "mythic": 28.0},
        "equip_chance": 0.70,
        "side_prizes": {
            "coins": 6, "dna": 3, "dust": 4, "ticket": 2, "shards": 1,
            "alchemy_t2": 3, "alchemy_t4": 7, "alchemy_t6": 8, "speedup": 46,   # seals: half of before
        },
        "gold_range": (0.5, 1.4),
        "dna_range": (0.15, 0.4),
        "dust": (60, 150),
        "shards": (4, 8),
        "speedup_choices": ((5, 20), (15, 40), (30, 40)),
    },
}
# Side prizes: gold/DNA cut down (owner 2026-12-17); speedup cards fill the gap.
# Gold = box price × BIOCRATE_SIDE_GOLD; DNA = box DNA × BIOCRATE_SIDE_DNA.
# Average cash return stays well under the price so boxes can't mint gold.
BIOCRATE_SIDE_GOLD = (0.4, 1.2)
# DNA prize = box DNA cost × this
BIOCRATE_SIDE_DNA = (0.12, 0.35)
# «ذوب تجهیزات» under a box result (owner 2026-12-04): a tick list of the pieces just opened,
# these rarities ticked by default, mythic listed but unticked; shown from lab level 10
BIOCRATE_QUICK_MELT = ("common", "rare", "epic", "legendary")
BIOCRATE_MELT_MIN_LAB = 10
BIOCRATE_TIER_ORDER = ["basic", "rare", "epic", "legendary"]

FUSION_GOLD_COST = 120  # legacy floor / fallback; real cost is fusion_cost() below
# Fusion is a major power spike (a strictly-stronger, higher-star creature), so its
# price has to climb hard with what you're forging — a flat 120 gold made pushing to
# 5★ almost free. Cost scales by the parents' shared STAR and their rarity.
FUSION_BASE_GOLD_COST = 400
FUSION_STAR_COST_MULT = {1: 1, 2: 3, 3: 8, 4: 20, 5: 40}  # keyed by the parents' current star
FUSION_RARITY_COST_MULT = {"common": 1.0, "rare": 1.8, "epic": 3.0, "legendary": 5.0, "mythic": 8.0}


def fusion_cost(parent_star: int, rarity: str) -> int:
    """Gold to fuse two creatures that are at `parent_star` and (the higher) `rarity`.
    Ranges from ~400 (1★ common) to ~256k (5★ mythic), so high-star fusion is a real
    long-term gold sink instead of pocket change."""
    star_mult = FUSION_STAR_COST_MULT.get(parent_star, FUSION_STAR_COST_MULT[max(FUSION_STAR_COST_MULT)])
    rarity_mult = FUSION_RARITY_COST_MULT.get(rarity, 1.0)
    return round(FUSION_BASE_GOLD_COST * star_mult * rarity_mult)
# A fused creature must ALWAYS come out stronger than either parent — otherwise the
# gold + the two creatures you sank into it bought a downgrade. The child inherits
# the BEST of each parent's base stat, keeps the higher of each body-part upgrade
# (previously reset to 0, silently deleting everything you'd paid to upgrade), then
# gains a slice of the weaker parent plus a flat growth bump on top.
FUSION_WEAK_PARENT_SHARE = 0.25   # child adds this much of the weaker parent's stat
FUSION_STAT_GROWTH = {"base_hp": 12, "base_atk": 3, "base_def": 3, "base_spd": 2}
FUSION_RARITY_UPGRADE_BUMP = 1.15  # extra multiplier when the fusion also upgrades rarity
# The child keeps the STRONGER parent's build; the weaker parent's investment
# (body-part upgrades it paid gold for, and its level) isn't just lost — a modest
# slice of it comes back to the child as XP. Kept small on purpose ("نه زیاد").
FUSION_WEAK_XP_PER_PART_LEVEL = 30
FUSION_WEAK_XP_PER_LEVEL = 12

DUEL_WAGER_MAX = 500

# ── Player-to-player trading (game/transfer.py) ───────────────────────────────
# Transferring a creature or a piece of gear: the RECEIVER pays diamonds (scaled by
# what they're getting), a 1-day cooldown applies to both sides, and the receiver
# must have progressed far enough (building levels) to hold it — so a throwaway fake
# account can't instantly stockpile high-star creatures.
TRANSFER_COOLDOWN_HOURS = 24  # fallback only — creatures AND gear use the by-rarity table below

# Transfer cooldown: the SENDER has none (kaiju or gear). The RECEIVER of a kaiju waits
# one day per star (1★ = 24 h … 5★ = 120 h). Gear has no stars, so its receiver still
# waits a short lock by rarity.
TRANSFER_COOLDOWN_HOURS_BY_RARITY = {
    "common": 2, "rare": 4, "epic": 6, "legendary": 8, "mythic": 12,
}
KAIJU_RECEIVER_COOLDOWN_HOURS_PER_STAR = 24


def transfer_sender_cooldown_hours(rarity: str) -> int:
    """Transfer cooldown (kaiju or gear) for the sender: none."""
    return 0


def transfer_receiver_cooldown_hours(rarity: str, star_level: int | None = None) -> int:
    """Receiver lock. A kaiju passes its star (1 day per star); gear omits star and uses rarity."""
    if star_level is not None:
        star = max(1, min(int(star_level or 1), STAR_MAX))
        return KAIJU_RECEIVER_COOLDOWN_HOURS_PER_STAR * star
    return TRANSFER_COOLDOWN_HOURS_BY_RARITY.get(rarity, 12)


def transfer_cooldown_hours(rarity: str, star_level: int) -> int:
    """Back-compat alias for receiver cooldown."""
    return transfer_receiver_cooldown_hours(rarity, star_level)


# creature diamond cost = star base × rarity multiplier. The star base now grows by the
# same combined-monster factor as the cooldown (2^(star-1)×100: 100/200/400/800/1600),
# so a higher-star kaiju costs proportionally more diamonds to hand over.
CREATURE_TRANSFER_STAR_COST = {1: 100, 2: 200, 3: 400, 4: 800, 5: 1600}
CREATURE_TRANSFER_RARITY_MULT = {
    "common": 0.12, "rare": 0.25, "epic": 0.45, "legendary": 0.7, "mythic": 1.5,
}
# equipment is much cheaper — a flat per-rarity price. Cut to one-third (was
# 15/35/70/130/250) — equipment transfer diamond fee reduced by ~66%.
EQUIP_TRANSFER_COST = {
    "common": 5, "rare": 12, "epic": 23, "legendary": 43, "mythic": 83,
}
# Maximum gold price the seller can ask for when transferring an equipment piece.
EQUIP_TRANSFER_MAX_GOLD_PRICE = 100_000
# Creature gold price is a band. A 1★ ceiling is UNIT; each extra star doubles it.
# The floor is half the ceiling. Stars above MAX_STAR cannot be transferred.
CREATURE_TRANSFER_UNIT_GOLD = {
    "common": 62_500, "rare": 125_000, "epic": 312_500, "legendary": 625_000, "mythic": 1_250_000,
}
CREATURE_TRANSFER_MAX_STAR = {
    "common": 5, "rare": 5, "epic": 5, "legendary": 4, "mythic": 3,
}
# toward the sender's «100 arena wins» gate, at most this many wins against the SAME
# real player count — repeatedly beating one cooperating alt no longer unlocks transfers
TRANSFER_GATE_MAX_WINS_PER_OPPONENT = 3


def creature_transfer_price_bounds(rarity: str, star_level: int) -> tuple[int, int] | None:
    """(floor, ceiling) gold for a creature sale, or None when that star cannot be transferred."""
    star = int(star_level or 1)
    cap = CREATURE_TRANSFER_MAX_STAR.get(rarity, 5)
    unit = CREATURE_TRANSFER_UNIT_GOLD.get(rarity)
    if unit is None or star < 1 or star > cap:
        return None
    ceiling = unit * (2 ** (star - 1))
    return ceiling // 2, ceiling


def creature_transfer_max_price(rarity: str, star_level: int) -> int:
    bounds = creature_transfer_price_bounds(rarity, star_level)
    return bounds[1] if bounds else 0
# receiver prerequisites by the creature's star: (main_hall level, fusion_lab level).
# main_hall is the whole game's bottleneck (weeks to max), so this is the real
# anti-fake-account gate — you can't receive a 5★ without a mature base.
CREATURE_TRANSFER_REQS = {
    1: {"main_hall": 1, "fusion_lab": 0},
    2: {"main_hall": 2, "fusion_lab": 0},
    3: {"main_hall": 3, "fusion_lab": 1},
    4: {"main_hall": 4, "fusion_lab": 2},
    5: {"main_hall": 5, "fusion_lab": 3},
}
# equipment receiver prereq: only the rarer gear needs a bit of a base
EQUIP_TRANSFER_MAIN_HALL_REQ = {
    "common": 1, "rare": 1, "epic": 2, "legendary": 3, "mythic": 3,
}


def creature_transfer_cost(star_level: int, rarity: str) -> int:
    star_base = CREATURE_TRANSFER_STAR_COST.get(star_level, CREATURE_TRANSFER_STAR_COST[max(CREATURE_TRANSFER_STAR_COST)])
    return round(star_base * CREATURE_TRANSFER_RARITY_MULT.get(rarity, 1.0))


def equip_transfer_cost(rarity: str, level: int | None = None) -> int:
    """Diamond fee to transfer an equipment piece. The per-rarity price in
    EQUIP_TRANSFER_COST is the *maxed* (level = EQUIPMENT_MAX_LEVEL) cost; a
    lower-level item is discounted in 20% steps of how close it is to max, so a
    fresh +1 is cheap to pass around while a maxed one is a real diamond sink.
    Rarity still sets the base, so a mythic costs far more than a common at any
    given level."""
    base = EQUIP_TRANSFER_COST.get(rarity, EQUIP_TRANSFER_COST["common"])
    if level is None or level >= EQUIP_TRANSFER_FULL_LEVEL:
        return base
    frac = max(0, level) / EQUIP_TRANSFER_FULL_LEVEL
    if frac <= 0.25:
        mult = 0.20
    elif frac <= 0.50:
        mult = 0.40
    elif frac <= 0.75:
        mult = 0.60
    else:
        mult = 0.80
    return max(1, round(base * mult))


def equip_transfer_blacksmith_req(level: int) -> int:
    """Minimum blacksmith (آهنگری) level the RECEIVER must have to accept an item of
    this level: their forge must be able to support it (cap = blacksmith × 5), so a
    player can't suddenly receive gear far beyond what their own forge could make."""
    import math as _math

    return _math.ceil(max(1, level) / EQUIPMENT_LEVELS_PER_BLACKSMITH_LEVEL)

HEIST_STEAL_PERCENT = 0.20
HEIST_COOLDOWN_HOURS = 6
HEIST_DAILY_ATTEMPTS = 3
ENERGY_CAPS["heist"] = HEIST_DAILY_ATTEMPTS

# ── Star prestige — never player-set directly; the only source is fusion, which
# demands two creatures of the SAME species name at the SAME star. STAR_MAX is the
# absolute ceiling, but each player's real cap is their main hall's level (see
# game.buildings.star_cap) — so stars are gated behind base progression. ────────
STAR_MAX = 5
STAR_STAT_BONUS_PCT = 0.05

# ── Buildings: the backbone of progression. Everything is level-gated by the main
# hall — no other building may exceed its level, so the hall is the deliberate
# bottleneck the whole base plans around. Production accrues lazily (same pattern
# as game/energy.py's stamina regen — computed from last_collected_at, no
# background ticking).
#
# **Level 0 means "not built yet"** — only the main hall starts at level 1. The
# first "upgrade" of any other building is its construction.
MAIN_BUILDING = "main_hall"
BUILDING_TYPES = [
    "main_hall",
    "gold_collector",
    "diamond_collector",
    "dna_lab",
    "dust_mine",
    "blacksmith",
    "fusion_lab",
    "trade_hall",
    "research_lab",
    "dispatch_hq",
    "serum_lab",
]
BUILDING_LABELS = {
    "main_hall": "🏛 تالار مِهر",  # the main hall; everything else is capped by its level
    "gold_collector": "🏭 جمع‌کننده طلا",
    "diamond_collector": "💎 جمع‌کننده الماس",
    "dna_lab": "🧬 آزمایشگاه دی‌ان‌ای",
    "dust_mine": "⛏ معدن خاکه",
    "blacksmith": "⚒ آهنگری",
    "fusion_lab": "🔮 تالار ادغام",
    "trade_hall": "🏦 بانک طلا",
    "research_lab": "🔬 آزمایشگاه",
    "dispatch_hq": "🧭 پایگاه اعزام",
    "serum_lab": "🧪 آزمایشگاه سرم",
}
BUILDING_DESCRIPTIONS = {
    "main_hall": "قلبِ آزمایشگاته و سقفِ سطحِ بقیه‌ی ساختمون‌ها رو تعیین می‌کنه.",
    "gold_collector": "این ساختمون به‌مرور برات طلا تولید می‌کنه تا ذخیره‌ت پر بشه.",
    "diamond_collector": "این ساختمون به‌مرور برات الماس تولید می‌کنه (خیلی کند، چون الماس ارز ویژه‌ست).",
    "dna_lab": "این ساختمون به‌مرور برات دی‌ان‌ای تولید می‌کنه که خرجِ پرورش و ادغام می‌شه.",
    "dust_mine": "از دل سنگ، خاکه‌ی فلز درمیاره — ماده‌ی خام ارتقای تایتان/کیهانی و تبدیل به خرده‌ی ستاره.",
    "blacksmith": "برای ارتقای تجهیزات لازمه؛ هر سطحش سقفِ سطحِ تجهیزات رو 5 تا بالاتر می‌بره (سطح 6 = تا +30، با تالار مهر سطح 6).",
    "fusion_lab": "اینجا هیولاهای تکراری رو یکی می‌کنی تا ستاره‌شون بره بالا.",
    "trade_hall": "بانک طلا. از منوی پایگاه واریز و برداشت می‌شود. روزانه ۲٪ از مبلغ بانک به عنوان سود به موجودی شما اضافه می‌شود.",
    "research_lab": "قلبِ پژوهش‌های پیشرفته. اینجا روی عناصر و توانایی‌ها تحقیق می‌کنی و به همه‌ی هیولاهات بونوس دائمی می‌دی.",
    "dispatch_hq": "مرکز فرماندهی مأموریت‌های اعزامی. بدونِ این هم می‌تونی هیولا بفرستی، ولی با یه جایگاه و فهرستِ کوتاه.",
    "serum_lab": "با دی‌ان‌ای سرم می‌سازه: خشم برای آرنا، ردیاب برای شکار، جنگاور برای اتک گروهی، پوسته برای دفاع، ترمیم برای سیاه‌چال و غول‌کش برای غول سرگردان.",
}
# One-line "why upgrade this" — shown as the «📈 مزیت ارتقا» bullet on each building card.
BUILDING_UPGRADE_BENEFIT = {
    "gold_collector": "تولید و ظرفیت ذخیره‌ی طلا بیشتر می‌شه.",
    "diamond_collector": "تولید و ظرفیت ذخیره‌ی الماس بیشتر می‌شه.",
    "dna_lab": "تولید و ظرفیت ذخیره‌ی دی‌ان‌ای بیشتر می‌شه.",
    "dust_mine": "تولید و ظرفیت ذخیره‌ی خاکه‌ی فلز بیشتر می‌شه.",
    "blacksmith": "سقفِ سطحِ تجهیزات بالاتر می‌ره (هر سطح +۵، سطح ۶ تا +۳۰).",
    "fusion_lab": "سقفِ ستاره‌ی هیولاهات بالاتر می‌ره.",
    "trade_hall": "گنجایش بانک و سقف برداشت روزانه بالاتر می‌رود.",
    "research_lab": "سقفِ سطحِ پژوهش‌ها بالاتر می‌ره (لِوِلِ ساختمون = بیشترین لِوِلی که هر پژوهش می‌تونه بره).",
    "dispatch_hq": "جایگاهِ اعزام و تعدادِ مأموریتِ روزانه بیشتر می‌شه و جایزه‌ی مأموریت‌ها بالا می‌ره.",
    "serum_lab": "قفسه‌ی سرم بزرگ‌تر و ساخت سریع‌تر می‌شه، سرم‌های تازه باز می‌شن و سقفِ سطحِ هر سرم بالاتر می‌ره.",
}
# Optional extra rule bullet (already carries its own leading icon), shown after the benefit.
BUILDING_RULE_NOTE = {
    "trade_hall": "⭐ قانون انتقال هیولا: سطح بانک هر دو نفر باید حداقل به‌اندازه‌ی تعداد ستاره‌های هیولا باشه (مثلاً برای هیولای ۳ ستاره، بانک هر دو طرف باید سطح ۳ یا بالاتر باشه).",
    "fusion_lab": "💡 نکته: برای داشتن هیولای با ستاره‌ی بالاتر، اول باید لِوِلِ این ساختمون رو ببری بالا (مثلاً هیولای ۴ ستاره، ساختمون سطح ۴ می‌خواد).",
    "serum_lab": "🧪 نکته: سطحِ هر سرم نمی‌تونه از سطحِ این ساختمون جلو بزنه؛ سرم‌ها رو توی خودِ آزمایشگاه یکی‌یکی ارتقا می‌دی.",
    "research_lab": "🔬 نکته: لِوِلِ هر پژوهش نمی‌تونه از لِوِلِ این ساختمون جلو بزنه (ساختمون سطح ۳ ⟵ پژوهش تا سطح ۳). برای «آزمایشگاه» باید تالار مِهر سطح ۵ باشه.",
}
BUILDING_MAX_LEVEL = 5   # every building except the ones below
# owner 2026-12-03: the main hall and the forge get a 6th level (forge 6 = gear up to +30,
# and it needs hall 6 like every building needs the hall).
# owner 2026-12-15: resource producers (gold / diamond / dust / DNA) also reach 6 —
# production scales with level, so L6 is +20% rate & storage vs L5, plus one extra worker slot.
BUILDING_MAX_LEVEL_BY_TYPE = {
    "main_hall": 6,
    "blacksmith": 6,
    "gold_collector": 6,
    "diamond_collector": 6,
    "dust_mine": 6,
    "dna_lab": 6,
}


def building_max_level(building_type: str) -> int:
    return BUILDING_MAX_LEVEL_BY_TYPE.get(building_type, BUILDING_MAX_LEVEL)


def hall_price_scale(hall_level: int, full_at: int | None = None) -> float:
    """Fraction of the full list price at this main-hall level: level/cap (`full_at`: an earlier full price).
    Cap = building_max_level("main_hall") (6 today) — raising the hall max later
    (e.g. to 7) automatically changes every hall-scaled cost to n/7 without edits."""
    cap = full_at or building_max_level("main_hall")
    lvl = max(1, min(int(hall_level or 1), cap))
    return lvl / cap


def hall_scaled_cost(base: int, hall_level: int, full_at: int | None = None) -> int:
    """List price × hall/cap, rounded (at least 1). Used by genetic boxes and the cave."""
    return max(1, round(int(base) * hall_price_scale(hall_level, full_at)))


# Gold and DNA inside an offer (owner 2027-01-01): what the owner types is the amount at the HIGHEST main
# hall; hall 1 gets this share of it and the halls in between grow evenly. A hall 7 in
# BUILDING_MAX_LEVEL_BY_TYPE makes 7 the full amount, nothing else to change.
OFFER_HALL_MIN_SCALE = 0.5


def offer_hall_scale(hall_level: int) -> float:
    top = building_max_level("main_hall")
    if top <= 1:
        return 1.0
    lvl = max(1, min(int(hall_level or 1), top))
    return OFFER_HALL_MIN_SCALE + (1 - OFFER_HALL_MIN_SCALE) * (lvl - 1) / (top - 1)


# Whoever plays without a kaiju is told what to do, in words that work in a group and in the private chat
# (a game WORD in a group shows the egg itself: bot/handlers/group_start.py).
NO_KAIJU = "هنوز کایجو نداری! توی گروه بنویس «شروع» یا توی پیوی ربات /start رو بزن تا تخمت بشکنه و کایجوت رو بگیری."

# Lab-level required to REACH each building level. Lab level comes from actual play
# (missions, fusions, rewards…), which a throwaway account can't rush, so this stops
# someone from speed-maxing a building (e.g. the main hall) on day one.
BUILDING_LEVEL_LAB_REQ = {1: 0, 2: 3, 3: 7, 4: 12, 5: 18, 6: 22}
# The main hall's level 3 opens the forge and the fusion hall. More than half of the newcomers who reached it
# (2026-12-29) stopped there: lab level 7 is ~90 hunts away, then the hall took 19 hours (5 seconds now: building_is_quick).
MAIN_HALL_LAB_REQ = {3: 5}


def building_lab_req(building_type: str, target_level: int) -> int:
    if building_type == MAIN_BUILDING and target_level in MAIN_HALL_LAB_REQ:
        return MAIN_HALL_LAB_REQ[target_level]
    return BUILDING_LEVEL_LAB_REQ.get(target_level, 0)


# Main-hall level required before a building can be CONSTRUCTED at all. This is
# separate from max_level_for(), which caps how high a building may go: the hall
# already limited every building's level, but everything was buildable from day
# one, so raising the hall only ever raised a ceiling — it never *revealed*
# anything. Staggering the unlocks gives each hall level its own reward and
# paces the opening instead of dumping six construction sites on a new player.
#
# One unlock per hall level, so raising the hall ALWAYS reveals a new building —
# there's never a "dead" level that only lifts a ceiling. The order follows the
# natural power curve: income first, then the resource the mid-game spends
# (دی‌ان‌ای), then the two upgrade workshops, and finally the fusion hall — the
# creature-combination building that grants prestige stars — as the reward for
# fully maxing the main hall.
BUILDING_UNLOCK_HALL_LEVEL = {
    "gold_collector": 1,      # درآمد پایه از ابتدا
    "dna_lab": 2,             # آزمایشگاه دی‌ان‌ای
    "fusion_lab": 2,          # تالار ادغام و افزایش ستاره
    "trade_hall": 2,          # بانک طلا — همان ساختمان قبلی، فقط اسم نمایشی عوض شده
    "blacksmith": 3,          # آهنگری و ارتقای تجهیزات
    "diamond_collector": 3,   # معدن جمع‌کننده الماس
    "dust_mine": 3,           # معدن خاکه — همراه آهنگری (مصرف خاکه برای تایتان/کیهانی)
    "research_lab": 5,        # آزمایشگاه تحقیقات ژنتیک
    "dispatch_hq": 2,         # پایگاه اعزام (هم‌زمان با خودِ مأموریت اعزامی)
    "serum_lab": 2,           # آزمایشگاه سرم (game/serums.py)
}

# ── Upgrade pacing ────────────────────────────────────────────────────────────
# Explicit per-level tables rather than a formula, because the thing being tuned
# is a *total*: taking every building to level 5 should occupy about **3 weeks**
# of real time. A `base * level` formula can't express that shape — it makes the
# early levels too slow and the late ones nowhere near slow enough.
#
# Keys are the level being *reached* (so 1 is construction, 5 is the final tier).
#
# Total build time, with the single-worker rule that makes these add up:
#   5 buildings x (24+144+576+1440+2880)  = 25,320 min
#   main hall, which starts at level 1    =  5,040 min
#   --------------------------------------------------
#   30,360 min = 506 h = 21.1 days  (~3 weeks)
# Speed-up cards from missions and the wheel pull that down a bit for an active
# player; rushing with diamonds is faster still, deliberately. (These were 1.6x
# smaller for a ~13-day target; loot income was cut by the same 1.6x below so the
# gold-vs-clock balance is unchanged — gold stays felt-but-not-binding.)
# Doubled across the board, with the top two tiers stretched much further apart:
# level 4 = 3 days, level 5 = 5 days. Base progression is now a multi-week haul.
BUILDING_UPGRADE_MINUTES = {1: 48, 2: 288, 3: 1152, 4: 4320, 5: 7200, 6: 10080}   # 6: hall/forge/mines, 7 days
# The main hall's FIRST upgrade (→ level 2) is the gate to fusion, the cave, dispatch and
# the season pass. 86% of players never got past it behind a ~5-hour timer. Since 2026-12-24 the step 1 → 2
# of EVERY building takes BUILDING_CONSTRUCT_SECONDS like the construction itself (owner: the tutorial should
# flow), except those with their own clock below; this figure only stays in the build-out estimate.
MAIN_HALL_LEVEL2_MINUTES = 5
BUILDING_QUICK_LEVEL = 2   # up to this level a step takes BUILDING_CONSTRUCT_SECONDS
MAIN_HALL_QUICK_LEVEL = 3   # the hall alone goes one further (owner 2026-12-30: «5 ثانیه تا سریع رد شن»)

# Per-building overrides (keyed by target level). Dust mine is slower/dearer than
# the default producers: L1 = 6h (not the 5s fast-construct), L6 = 10 days / 3M gold;
# mid tiers follow the same relative curve as BUILDING_UPGRADE_* scaled to those ends.
BUILDING_UPGRADE_MINUTES_BY_TYPE: dict[str, dict[int, int]] = {
    "dust_mine": {1: 360, 2: 1440, 3: 3600, 4: 8640, 5: 11520, 6: 14400},
    #               6h      24h      2.5d      6d       8d        10d
}


def building_is_quick(building_type: str, target_level: int) -> bool:
    """Reaching this level takes BUILDING_CONSTRUCT_SECONDS, not the clock of the table."""
    if building_type in BUILDING_UPGRADE_MINUTES_BY_TYPE:
        return False
    return target_level <= (MAIN_HALL_QUICK_LEVEL if building_type == "main_hall" else BUILDING_QUICK_LEVEL)


def building_upgrade_minutes(building_type: str, target_level: int) -> int:
    if building_type == "main_hall" and 2 <= target_level <= MAIN_HALL_QUICK_LEVEL:
        return MAIN_HALL_LEVEL2_MINUTES
    override = BUILDING_UPGRADE_MINUTES_BY_TYPE.get(building_type)
    if override is not None and target_level in override:
        return override[target_level]
    return BUILDING_UPGRADE_MINUTES[target_level]

# Gold is sized to be *felt but not binding*: the constraint is meant to be the
# clock, not the wallet. These came down when hunt and raid income was cut — with
# the old figures, gold overtook the timers as the bottleneck and full build-out
# needed ~21 days of income against a 13-day clock, which would have quietly
# broken the 1–2 week target. Full build-out is now ~63k, roughly 80% of what a
# moderately active player earns over those 13 days, leaving the rest for crates,
# fusion and the forge.
BUILDING_UPGRADE_GOLD = {1: 250, 2: 1500, 3: 8000, 4: 80000, 5: 250000, 6: 2_000_000}   # 6: hall/forge/mines
BUILDING_UPGRADE_GOLD_BY_TYPE: dict[str, dict[int, int]] = {
    "dust_mine": {1: 5_000, 2: 20_000, 3: 75_000, 4: 350_000, 5: 1_000_000, 6: 3_000_000},
}


def building_upgrade_gold(building_type: str, target_level: int) -> int:
    override = BUILDING_UPGRADE_GOLD_BY_TYPE.get(building_type)
    if override is not None and target_level in override:
        return override[target_level]
    return BUILDING_UPGRADE_GOLD[target_level]


# First CONSTRUCTION (level 0 → 1) of a not-yet-built building takes only a few
# seconds — a new player shouldn't stare at an empty lot for hours before the base
# takes shape. The real multi-week gate lives entirely in the LEVEL-UP steps (2→5),
# whose minutes are unchanged. Only the 0→1 step reads this value — except buildings
# listed in BUILDING_UPGRADE_MINUTES_BY_TYPE, which keep their full L1 timer.
BUILDING_CONSTRUCT_SECONDS = 5

# ── Trade hall is the bank ───────────────────────────────────────────────────────
# Level 0 is not built: no transfers. Capacity is 1M per level, up to 5M.
# A player can move 20% of capacity out per day (wallet withdraw + outgoing transfer).
# Creature trades still need both halls at least at the creature's star.
BANK_CAPACITY = {0: 0, 1: 1_000_000, 2: 2_000_000, 3: 3_000_000, 4: 4_000_000, 5: 5_000_000}
BANK_WITHDRAW_PERCENT = 20
BANK_NEW_ACCOUNT_DAYS = 7
BANK_NEW_ACCOUNT_RECEIVE_CAP = 30_000
BANK_INTEREST_PERCENT = 2  # of the bank balance at Tehran midnight, paid into the free wallet


def trade_hall_gold_cap(level: int) -> int:
    """Bank capacity for a trade-hall level. Level 0 holds nothing."""
    level = max(0, min(int(level or 0), BUILDING_MAX_LEVEL))
    return BANK_CAPACITY.get(level, 0)


def bank_daily_withdraw(level: int) -> int:
    return trade_hall_gold_cap(level) * BANK_WITHDRAW_PERCENT // 100


# ── 🔬 آزمایشگاه (research lab) tracks ───────────────────────────────────────────
# Research is the endgame gold+دی‌ان‌ای sink: costs are deliberately high, each level takes
# 12h × level of REAL time (L1=12h … L5=60h), and — unlike buildings — a research job can
# only be rushed with diamonds (speed-up cards are refused). Every track tops out at
# level 5 and can never exceed the research-lab building's own level.
RESEARCH_MAX_LEVEL = 5
RESEARCH_GOLD_COST = {1: 200_000, 2: 400_000, 3: 700_000, 4: 1_100_000, 5: 1_600_000}
# sink rebalance 2026-12-07 (~2.4×)
RESEARCH_DNA_COST = {1: 1_200, 2: 2_200, 3: 3_400, 4: 4_800, 5: 6_500}


# The two premium elements cost — and take — twice as much to research as the base four.
RESEARCH_COST_TIME_MULT = {"elem_crystal": 2, "elem_plasma": 2}


def research_mult(key: str | None) -> int:
    return RESEARCH_COST_TIME_MULT.get(key or "", 1)


def research_seconds(target_level: int, key: str | None = None) -> int:
    """Real-time for a research level: 12h for level 1, +12h for each level after
    (× research_mult for the track — crystal / plasma take double)."""
    lvl = max(1, min(int(target_level), RESEARCH_MAX_LEVEL))
    return 12 * lvl * 3600 * research_mult(key)

# A player runs one building upgrade at a time by default. Buying the SECOND builder
# (a one-time diamond purchase) lets two upgrades run in parallel — halving the
# real-time wall of a full build-out for players who invest in it.
SECOND_BUILDER_DIAMONDS = 1000
MAX_BUILDER_SLOTS = 2

# rate_per_hour/cap_base scale by *level; diamond_collector's rate is deliberately
# tiny since diamonds are the premium currency. Buildings absent from this table
# (main hall, blacksmith, fusion lab) are pure gates — they unlock things instead
# of producing resources.
BUILDING_PRODUCTION = {
    # gold + دی‌ان‌ای collectors were far too stingy — bumped ~4× (rate and storage), and
    # their stationed-kaiju bonus is amplified via `worker_mult`. The diamond collector
    # is deliberately left as-is (rate, cap AND worker_mult=1.0) — it's balanced.
    "gold_collector": {"rate_per_hour": 80.0, "cap_base": 800, "resource": "coins", "worker_mult": 1.8},
    # Diamond stays tightly bounded: each kaiju's mine influence is scaled
    # (influence_mult) and the total is capped (worker_bonus_cap). Rate × level, so
    # L6 is +20% vs L5 at the same worker bonus (and one extra worker slot).
    # owner 2026-12-15: base rate −20% (0.1→0.08). Same relative cut everywhere, but
    # absolute loss is tiny at low level (L1 ≈ −0.02/hr) and full at max L6+workers (−20%).
    "diamond_collector": {"rate_per_hour": 0.08, "cap_base": 1, "resource": "diamonds", "worker_mult": 1.0, "influence_mult": 0.182, "worker_bonus_cap": 10.92},
    "dna_lab": {"rate_per_hour": 8.0, "cap_base": 80, "resource": "dna_fragments", "worker_mult": 1.8},
    # Metal dust for titan/cosmic — slower than DNA so melt/dungeon stay the bulk source.
    # L5 no workers ≈ 12.5/hr · 150 storage · ~300/day; L6 ≈ 15/hr · 180 · ~360/day (+20%).
    # Worker influence is scaled (influence_mult) then capped at +350%: a single max
    # mythic no longer maxes the mine alone — filling slots matters. At the cap,
    # L5 ≈ 56/hr · ~1.3k/day; L6 ≈ 67.5/hr · ~1.6k/day.
    # Credited to ForgeMaterials.metal_dust (not User.*) — see game.buildings.collect.
    "dust_mine": {
        "rate_per_hour": 2.5, "cap_base": 30, "resource": "metal_dust",
        "worker_mult": 1.0, "influence_mult": 0.1, "worker_bonus_cap": 3.5,
    },
}

# each blacksmith level raises the equipment ceiling by this much, so a level-1
# forge caps items at +5, a level-5 forge at +25 and a level-6 forge (needs hall 6) at +30
EQUIPMENT_LEVELS_PER_BLACKSMITH_LEVEL = 5

# ── Stationed creatures ───────────────────────────────────────────────────────
# A production building hosts up to `level` creatures, and each one raises output
# by its own level times this rate. A level-10 creature is +20%, so raising a
# creature and then putting it to work compounds — which is the point.
# The cap stops a full late-game roster from turning idle income into the whole
# economy; hunting and raiding have to stay worth doing.
WORKER_BONUS_PER_CREATURE_LEVEL = 0.06  # base per-level bonus; gold/دی‌ان‌ای amplify it via worker_mult
WORKER_BONUS_CAP = 7.2  # up to +720% output from stationed creatures (raised so rarity has room to matter)
# a stationed worker's contribution is multiplied by its rarity — a mythic worker is
# worth several commons of the same level, so rarer monsters are better miners
WORKER_RARITY_MULT = {"common": 1.0, "rare": 1.4, "epic": 2.0, "legendary": 3.0, "mythic": 4.5}
# A stationed kaiju's mine influence scales with its POWER. The per-rarity values below
# are the FLOOR (a fresh, weak kaiju of that rarity starts here): mythic +120%,
# legendary +96%, epic +72%, rare +48%, common +24%. From there the influence climbs
# progressively with power up to the per-rarity MAX ceiling (common +300%, rare +400%,
# epic +500%, legendary +600%, mythic +800%) for a fully-maxed kaiju with maxed gear.
WORKER_MINE_INFLUENCE_BY_RARITY = {
    "common": 1.0,     # +100% base
    "rare": 1.5,       # +150% base
    "epic": 2.0,       # +200% base
    "legendary": 3.0,  # +300% base
    "mythic": 4.0,     # +400% base
}
WORKER_MINE_INFLUENCE_MAX_BY_RARITY = {
    "common": 5.0,      # +500% max
    "rare": 6.0,        # +600% max
    "epic": 8.0,        # +800% max
    "legendary": 10.0,  # +1000% max
    "mythic": 12.0,     # +1200% max
}
MINE_INFLUENCE_REF_POWER = MAX_KAIJU_POWER
MINE_INFLUENCE_MAX = 12.0  # +1200% (mythic ceiling)


def mine_influence(rarity: str, power: float = 0.0) -> float:
    """A stationed kaiju's production bonus as a multiplier addend (1.0 = +100%).
    Scales progressively from the per-rarity floor (common +100%, rare +150%, epic +200%, legendary +300%, mythic +400%)
    up to the per-rarity ceiling (common +500%, rare +600%, epic +800%, legendary +1000%, mythic +1200%) at MINE_INFLUENCE_REF_POWER."""
    floor = WORKER_MINE_INFLUENCE_BY_RARITY.get(rarity, 1.0)
    max_val = WORKER_MINE_INFLUENCE_MAX_BY_RARITY.get(rarity, 5.0)
    ratio = min(1.0, max(0.0, float(power)) / MINE_INFLUENCE_REF_POWER)
    return floor + (max_val - floor) * ratio


# Diamond mine preserves its exact percentages
DIAMOND_WORKER_MINE_INFLUENCE_BY_RARITY = {
    "common": 0.24 * 0.182, "rare": 0.48 * 0.182, "epic": 0.72 * 0.182, "legendary": 0.96 * 0.182, "mythic": 1.20 * 0.182,
}
DIAMOND_WORKER_MINE_INFLUENCE_MAX_BY_RARITY = {
    "common": 3.0 * 0.182, "rare": 4.0 * 0.182, "epic": 5.0 * 0.182, "legendary": 6.0 * 0.182, "mythic": 8.0 * 0.182,
}


def diamond_mine_influence(rarity: str, power: float = 0.0) -> float:
    """Stationed kaiju's production bonus for Diamond Collector (preserves exact tuned percentages)."""
    floor = DIAMOND_WORKER_MINE_INFLUENCE_BY_RARITY.get(rarity, 0.24 * 0.182)
    max_val = DIAMOND_WORKER_MINE_INFLUENCE_MAX_BY_RARITY.get(rarity, 3.0 * 0.182)
    ratio = min(1.0, max(0.0, float(power)) / MINE_INFLUENCE_REF_POWER)
    return floor + (max_val - floor) * ratio

# ── Monster Cave / egg incubation (game/breeding.py) ──────────────────────────
# Two phases, deliberately decoupled:
#   1. MATING — the two parents are LOCKED in the cave. Only ONE mating runs at a
#      time, so this is the real serial bottleneck. When it finishes, an egg is
#      laid and the parents are freed.
#   2. HATCHING — the laid egg incubates on its own SHORT timer. Several eggs can
#      incubate at once, so this phase can't be the gate (a player could stack many).
# THE MATING TIME is therefore the significant one and scales hard with BOTH parents'
# rarity (sum of indices): mythic+mythic = 36h, decreasing down to 1h for common+common.
CAVE_MATING_HOURS_BY_RARITY_SUM = {
    0: 1,    # common + common
    1: 2,
    2: 4,
    3: 7,
    4: 10,
    5: 15,
    6: 21,   # legendary + legendary (or mythic + epic)
    7: 28,   # mythic + legendary
    8: 36,   # mythic + mythic
}
# Egg incubation is now SHORT (parallel phase), keyed only to the top rarity.
EGG_HATCH_SHORT_MINUTES = {
    "common": 10,
    "rare": 20,
    "epic": 30,
    "legendary": 45,
    "mythic": 60,
}


def cave_mating_minutes(rarity_a: str, rarity_b: str) -> int:
    """Mating (parents-locked) duration — the serial gate; scales with both parents."""
    s = RARITY_ORDER.index(rarity_a) + RARITY_ORDER.index(rarity_b)
    return CAVE_MATING_HOURS_BY_RARITY_SUM[s] * 60


def egg_hatch_minutes(rarity_a: str, rarity_b: str) -> int:
    """Egg incubation — short, keyed to the top parent rarity (parallel phase)."""
    return EGG_HATCH_SHORT_MINUTES[higher_rarity(rarity_a, rarity_b)]


# ── Cave offspring rarity ─────────────────────────────────────────────────────
# The egg's rarity is decided ENTIRELY by the two parents' rarities and can NEVER
# exceed the higher of the two:
#   • both parents SAME rarity R  → 60% R, 40% one tier below R.
#   • parents of DIFFERENT rarity → mostly the LOWER rarity; the chance of the HIGHER
#     one shrinks with the GAP between them (1 tier apart 25% … 4 tiers apart 6%).
# The gap scaling is the balance: mating time and دی‌ان‌ای cost fall fast when one parent is
# junk, so with a flat 25% a mythic + a COMMON was the best mythic factory in the game
# (≈40h / 4,800 دی‌ان‌ای per mythic vs ≈60h / 8,300 دی‌ان‌ای for mythic + mythic, and it needed
# only ONE mythic). Expected cost per top-rarity egg now always favours a matching pair.
CAVE_SAME_RARITY_TOP_CHANCE = 0.60   # P(keep the shared rarity) when both parents match (60% same, 40% one tier below)
CAVE_MIXED_RARITY_TOP_CHANCE = 0.25  # (legacy name) the 1-tier-gap chance
CAVE_MIXED_TOP_CHANCE_BY_GAP = {1: 0.25, 2: 0.15, 3: 0.10, 4: 0.06}
# Crystal / plasma hatchlings reach the TOP rarity half as often as the other elements, in
# every pairing (60% -> 30%, 25% -> 12.5%, ...), so a maxed mythic crystal/plasma is twice
# as hard to breed. Applied at hatch time to the newborn's OWN element, so a fire/water/...
# newborn from the same egg keeps the normal odds.
CAVE_HALF_CHANCE_ELEMENTS = ("crystal", "plasma")
CAVE_HALF_CHANCE_FACTOR = 0.5


def cave_top_chance_for_element(p_top: float, element: str) -> float:
    return p_top * CAVE_HALF_CHANCE_FACTOR if element in CAVE_HALF_CHANCE_ELEMENTS else p_top


def cave_mixed_top_chance(rarity_a: str, rarity_b: str) -> float:
    gap = abs(RARITY_ORDER.index(rarity_a) - RARITY_ORDER.index(rarity_b))
    return CAVE_MIXED_TOP_CHANCE_BY_GAP.get(gap, CAVE_MIXED_RARITY_TOP_CHANCE)


def cave_offspring_rarities(rarity_a: str, rarity_b: str) -> dict:
    """(top, fallback, p_top) for a pairing — see the rules above. `p_top` is the
    probability the egg hatches at `top`; otherwise it hatches at `fallback`."""
    lo = rarity_a if RARITY_ORDER.index(rarity_a) <= RARITY_ORDER.index(rarity_b) else rarity_b
    hi = higher_rarity(rarity_a, rarity_b)
    if lo == hi:
        return {"top": hi, "fallback": prev_rarity(hi), "p_top": CAVE_SAME_RARITY_TOP_CHANCE}
    return {"top": hi, "fallback": lo, "p_top": cave_mixed_top_chance(lo, hi)}


# (legacy — kept for any old caller; the roll now uses cave_offspring_rarities)
CAVE_TOP_CHANCE_SAME_SPECIES = 0.60
CAVE_TOP_CHANCE_DIFF_SPECIES = 0.30


def cave_top_chance(same_species: bool) -> float:
    return CAVE_TOP_CHANCE_SAME_SPECIES if same_species else CAVE_TOP_CHANCE_DIFF_SPECIES
# Finishing an egg early is a FIXED per-rarity diamond price (not the time-based
# building formula), and deliberately far higher than a building speed-up — a rare
# creature should be a real diamond decision, not a cheap skip.
EGG_HATCH_DIAMOND_COST = {
    "common": 120,
    "rare": 250,
    "epic": 450,
    "legendary": 650,
    "mythic": 800,
}

# دی‌ان‌ای cost for pairing by exact rarity combination (higher, lower).
# sink rebalance 2026-12-07 (~2.3×)
BREEDING_DNA_COST_BY_PAIR = {
    ("mythic", "mythic"): 12_000,
    ("mythic", "legendary"): 7_000,
    ("mythic", "epic"): 5_000,
    ("mythic", "rare"): 3_700,
    ("mythic", "common"): 2_800,

    ("legendary", "legendary"): 4_500,
    ("legendary", "epic"): 3_200,
    ("legendary", "rare"): 2_300,
    ("legendary", "common"): 1_600,

    ("epic", "epic"): 1_900,
    ("epic", "rare"): 1_150,
    ("epic", "common"): 800,

    ("rare", "rare"): 700,
    ("rare", "common"): 450,

    ("common", "common"): 250,
}

# Base same-rarity costs (kept for quick lookups and guide displays)
BREEDING_DNA_COST = {
    "common": 250,
    "rare": 700,
    "epic": 1_900,
    "legendary": 4_500,
    "mythic": 12_000,
}


def cave_dna_cost(rarity_a: str, rarity_b: str, hall_level: int | None = None) -> int:
    """دی‌ان‌ای cost to breed two creatures in the Monster Cave. Scales by both parents'
    rarities, then by main-hall level (same hall_scaled_cost curve as genetic boxes)."""
    idx_a = RARITY_ORDER.index(rarity_a)
    idx_b = RARITY_ORDER.index(rarity_b)
    hi = rarity_a if idx_a >= idx_b else rarity_b
    lo = rarity_b if idx_a >= idx_b else rarity_a
    base = BREEDING_DNA_COST_BY_PAIR.get((hi, lo), BREEDING_DNA_COST.get(hi, 250))
    if hall_level is None:
        return base
    return hall_scaled_cost(base, hall_level)
# Bonuses to the offspring's rarity-upgrade roll. They reward a *considered*
# pairing over two random creatures — matching element, matching species, and raw
# power all push the odds up, but the cap keeps it a roll rather than a formula.
BREEDING_SAME_ELEMENT_BONUS = 0.10
BREEDING_SAME_SPECIES_BONUS = 0.05
BREEDING_POWER_PER_BONUS_POINT = 60  # every 60 combined power adds 1 percentage point
BREEDING_POWER_BONUS_CAP = 0.15
BREEDING_MAX_UPGRADE_CHANCE = 0.60
# the newborn inherits half its parents' average level, so propagation beats a
# lootbox creature without handing over a finished fighter
BREEDING_LEVEL_INHERIT = 0.5

# ── Speed-up cards: consumable items that shave time off the active building
# upgrade. Fixed denominations in minutes, rewarded by the daily wheel and a
# handful of other activities rather than sold directly. ───────────────────────
SPEEDUP_MINUTES = [1, 5, 10, 15, 30, 60, 720, 1440]
SPEEDUP_LABELS = {
    1: "⏱ ۱ دقیقه",
    5: "⏱ ۵ دقیقه",
    10: "⏱ ۱۰ دقیقه",
    15: "⏱ ۱۵ دقیقه",
    30: "⏱ ۳۰ دقیقه",
    60: "⏱ ۱ ساعت",
    720: "⏱ ۱۲ ساعت",
    1440: "⏱ ۲۴ ساعت",
}
# Just the duration, no clock glyph — for sentences that already say "card", where
# SPEEDUP_LABELS' bare "⏱ ۳۰ دقیقه" reads like a countdown rather than an item.
SPEEDUP_PLAIN_LABELS = {
    1: "۱ دقیقه‌ای",
    5: "۵ دقیقه‌ای",
    10: "۱۰ دقیقه‌ای",
    15: "۱۵ دقیقه‌ای",
    30: "۳۰ دقیقه‌ای",
    60: "۱ ساعته",
    720: "۱۲ ساعته",
    1440: "۲۴ ساعته",
}


def _fa_digits(n) -> str:
    # numbers are shown with Latin (Western) digits everywhere in the bot
    return str(n)


def speedup_label(minutes: int) -> str:
    """SPEEDUP_LABELS lookup with a safe fallback for any minute value (so a new
    denomination can never KeyError a screen the way `speedup: 10` once did)."""
    if minutes in SPEEDUP_LABELS:
        return SPEEDUP_LABELS[minutes]
    if minutes % 60 == 0:
        return f"⏱ {_fa_digits(minutes // 60)} ساعت"
    return f"⏱ {_fa_digits(minutes)} دقیقه"


def speedup_plain_label(minutes: int) -> str:
    if minutes in SPEEDUP_PLAIN_LABELS:
        return SPEEDUP_PLAIN_LABELS[minutes]
    if minutes % 60 == 0:
        return f"{_fa_digits(minutes // 60)} ساعته"
    return f"{_fa_digits(minutes)} دقیقه‌ای"

# Diamonds can also finish an upgrade outright, priced from the time still left.
# Deliberately cheap per minute at the short end (a minimum charge stops 1-minute
# finishes being free) and linear after that, so diamonds are a convenience for
# impatient players rather than a way to buy the whole tech tree instantly.
DIAMOND_FINISH_MIN_COST = 1
DIAMOND_FINISH_PER_HOUR = 6  # diamonds per remaining hour, rounded up


def diamond_finish_cost(remaining_seconds: float) -> int:
    """Diamonds needed to instantly finish an upgrade with this much time left."""
    import math as _math

    if remaining_seconds <= 0:
        return 0  # the timer already ran out — finishing it is free, not the minimum price
    hours = remaining_seconds / 3600
    return max(DIAMOND_FINISH_MIN_COST, _math.ceil(hours * DIAMOND_FINISH_PER_HOUR))


# Instantly finishing the Monster Cave (breeding) costs this many times the base
# diamond-finish price — cave rushing is meant to be a premium sink, unlike a plain
# building upgrade. Applies ONLY to the cave/egg finish, never building upgrades.
CAVE_FINISH_MULTIPLIER = 4

# ── cave extras (owner 2026-12-11) ──
# «گرم کن»: a free tap that takes an hour off a running mating; one tap every 2 hours,
# 3 a day per player (across all of their pairs).
CAVE_WARM_MINUTES = 60
CAVE_WARM_COOLDOWN_MINUTES = 120
CAVE_WARM_DAILY = 3
# «شمارنده‌ی شانس»: same-rarity parents that miss the top rarity this many times in a row
# get the next egg of THAT rarity at the top for sure. Counted per rarity and only for
# same-rarity pairs, so cheap pairs can never charge a mythic guarantee.
CAVE_PITY_MISSES = 3
# «پوسته‌ی تخم»: metal dust from every cave egg, by the newborn's rarity
CAVE_SHELL_DUST = {"common": 30, "rare": 60, "epic": 120, "legendary": 200, "mythic": 350}

# ── «حالت تازه‌کار» of the Mini App (owner 2026-12-11) ──
# A player who started on/after GUIDED_SINCE sees only the basics; each part of the app shows up
# when the story («قدم بعدی») reaches the step that needs it (telgame_site/mini/static/core.js
# K.GUIDE). From GUIDED_UNTIL_STEP completed steps on, everything is shown. Older players never.
GUIDED_SINCE = (2026, 12, 11)
GUIDED_UNTIL_STEP = 17   # = the end of the tutorial's chapter 2 (game/story.py CHAPTERS)
GUIDED_UNTIL_LAB = 7     # …or this lab level, for a player who does not follow the chapters
BOT_GUIDED_SINCE = (2026, 12, 23)   # the bot's private menu does the same (game/lessons.py UNLOCK)

# ── Daily prize wheel: one free spin/day (capped via ENERGY_CAPS below), a
# weighted table of small prizes across every resource plus speed-up cards. ─────
WHEEL_DAILY_LIMIT = 1
ENERGY_CAPS["wheel_spin"] = WHEEL_DAILY_LIMIT
ENERGY_CAPS["wheel_gold"] = 1   # «گردونه‌ی طلایی»: a second wheel for gold subscribers (game/wheel.py)
ENERGY_CAPS["fortune"] = 1   # «فال هیولا» (game/fortune.py): one a day across every group
ENERGY_CAPS["spit_newbie"] = 5  # «تف‌بازی»: newcomers one player can be paid for bringing in a day (50 الماس each)
ENERGY_CAPS["spit_extra_diamond"] = 5   # «تف‌بازی»: the 1-diamond prize of a 4th+ win, at most this many a day
ENERGY_CAPS["spit_extra_energy"] = 10   # «تف‌بازی»: the 2-energy prize of a 4th+ win, at most this many a day
ENERGY_CAPS["spit_win"] = 3  # «تف‌بازی» (game/spitgame.py): the day's first win pays big, the next two a little

# First N combat plays of the day (hunt + arena_attack): exactly one of them randomly
# pays EARLY_PLAY_DIAMOND_BONUS diamonds (game.daily.maybe_early_play_bonus).
EARLY_PLAY_ACTIONS = frozenset({"hunt", "arena_attack"})
EARLY_PLAY_WINDOW = 3
EARLY_PLAY_DIAMOND_BONUS = 10
EARLY_PLAY_BONUS_ACTION = "early_play_diamond"  # DailyActionLog key; at most once/day
ENERGY_CAPS[EARLY_PLAY_BONUS_ACTION] = 1

# ── Casino (paid gamble, «کازینو») ─────────────────────────────────────────────
# Four tables: one free spin/day plus three paid tiers (cheap→expensive). Each
# table is weighted with a real chance of «nothing» (the house edge) and a rare
# jackpot, so it reads as a gamble rather than a guaranteed payout. The paid
# tiers' expected value sits a little under their cost.
CASINO_TIERS = {
    "free": {
        # the free option IS the daily wheel — same limit & prizes (game.wheel)
        "label": "🎁 چرخ رایگان روزانه (قرعه‌کشی)", "cost": 0, "currency": None, "daily": True,
        "desc": "همون قرعه‌کشیِ رایگان روزانه‌ست — روزی یک‌بار.",
    },
    "bronze": {
        # coin-only payouts (no diamonds — a coin table that paid the premium
        # currency would be a coin→diamond pump) with a real house edge: coin EV
        # ~119 against the 150 cost.
        "label": "🥉 میز برنزی", "cost": 150, "currency": "coins", "daily": False,
        "desc": "شرط ۱۵۰ طلا.",
        "prizes": [
            {"kind": "nothing", "amount": 0, "weight": 20, "label": "باختی 😔"},
            {"kind": "coins", "amount": 100, "weight": 30, "label": "۱۰۰ طلا"},
            {"kind": "coins", "amount": 220, "weight": 20, "label": "۲۲۰ طلا"},
            {"kind": "coins", "amount": 400, "weight": 9, "label": "۴۰۰ طلا"},
            {"kind": "dna", "amount": 5, "weight": 5, "label": "۵ دی‌ان‌ای"},
            {"kind": "coins", "amount": 900, "weight": 1, "label": "🎉 جک‌پات ۹۰۰ طلا"},
        ],
    },
    "silver": {
        "label": "🥈 میز نقره‌ای", "cost": 600, "currency": "coins", "daily": False,
        "desc": "شرط ۶۰۰ طلا.",
        "prizes": [
            {"kind": "nothing", "amount": 0, "weight": 22, "label": "باختی 😔"},
            {"kind": "coins", "amount": 400, "weight": 30, "label": "۴۰۰ طلا"},
            {"kind": "coins", "amount": 850, "weight": 20, "label": "۸۵۰ طلا"},
            {"kind": "coins", "amount": 1600, "weight": 9, "label": "۱۶۰۰ طلا"},
            {"kind": "dna", "amount": 18, "weight": 7, "label": "۱۸ دی‌ان‌ای"},
            {"kind": "coins", "amount": 4000, "weight": 2, "label": "🎉 جک‌پات ۴۰۰۰ طلا"},
        ],
    },
    "gold": {
        "label": "🥇 میز طلایی (الماسی)", "cost": 12, "currency": "diamonds", "daily": False,
        "desc": "شرط ۱۲ الماس.",
        "prizes": [
            {"kind": "nothing", "amount": 0, "weight": 14, "label": "باختی 😔"},
            {"kind": "diamonds", "amount": 7, "weight": 25, "label": "۷ الماس"},
            {"kind": "diamonds", "amount": 14, "weight": 22, "label": "۱۴ الماس"},
            {"kind": "diamonds", "amount": 25, "weight": 14, "label": "۲۵ الماس"},
            {"kind": "coins", "amount": 3000, "weight": 8, "label": "۳۰۰۰ طلا"},
            {"kind": "dna", "amount": 45, "weight": 4, "label": "۴۵ دی‌ان‌ای"},
            {"kind": "diamonds", "amount": 90, "weight": 2, "label": "🎉 جک‌پات ۹۰ الماس"},
        ],
    },
}
CASINO_TIER_ORDER = ["free", "bronze", "silver", "gold"]
WHEEL_PRIZES = [
    {"key": "coins_small", "kind": "coins", "amount": 50, "weight": 28, "label": "۵۰ طلا"},
    {"key": "coins_medium", "kind": "coins", "amount": 150, "weight": 14, "label": "۱۵۰ طلا"},
    {"key": "dna_small", "kind": "dna", "amount": 3, "weight": 20, "label": "۳ دی‌ان‌ای"},
    {"key": "dna_medium", "kind": "dna", "amount": 8, "weight": 8, "label": "۸ دی‌ان‌ای"},
    {"key": "diamonds_small", "kind": "diamonds", "amount": 2, "weight": 14, "label": "۲ الماس"},
    {"key": "speedup_5", "kind": "speedup", "amount": 5, "weight": 3, "label": "کارت سرعت ۵ دقیقه"},
    {"key": "speedup_15", "kind": "speedup", "amount": 15, "weight": 1, "label": "کارت سرعت ۱۵ دقیقه"},
    {"key": "jackpot", "kind": "coins", "amount": 500, "weight": 1, "label": "🎉 جک‌پات ۵۰۰ طلا"},
]

# ── Diamond boxes: paid with diamonds, always yield a creature (unlike the gold
# Bio-Crate, which can give equipment too) — this is the "open a new monster with
# diamonds" tier. Each tier is a fully independent rarity-weight table; the
# top tier deliberately skews heavily toward legendary/mythic. ─────────────────
DIAMOND_BOX_TIERS = {
    # keys stay bronze/silver/gold/legendary (callbacks, daily free boxes, metrics use them);
    # the NAMES say what the box is for. Odds raised 2026-10-14 — a mythic used to cost
    # 2,000-10,000 diamonds on average from these boxes against 300-500 in the black market.
    "bronze": {
        "label": "🔵 باکس نایاب",
        "cost_diamonds": 20,
        "weights": {"common": 48, "rare": 34, "epic": 13, "legendary": 4.3, "mythic": 0.7},
        "pity": "rare",
    },
    "silver": {
        "label": "🟣 باکس حماسی",
        "cost_diamonds": 50,
        "weights": {"common": 22, "rare": 35, "epic": 29, "legendary": 11.5, "mythic": 2.5},
        "pity": "epic",
    },
    "gold": {
        "label": "🟡 باکس افسانه‌ای",
        "cost_diamonds": 120,
        "weights": {"rare": 22, "epic": 40, "legendary": 27, "mythic": 11},
        "pity": "legendary",
    },
    "legendary": {
        "label": "🔴 باکس اساطیری",
        "cost_diamonds": 300,
        "weights": {"legendary": 62, "mythic": 38},
        "pity": "mythic",
    },
}
# Guarantee: within every DIAMOND_BOX_PITY opens of the same box at least one creature of
# the box's own rarity («pity» above) or better — the 5th open after four misses is forced.
DIAMOND_BOX_PITY = 5

# ── Blacksmith: levels equipment with pure gold, no duplicate needed (that's what
# game.equipment.upgrade_item is for). The tradeoff is risk — past a safe floor the
# attempt can fail and only burn the gold, so duplicates stay the reliable path. ──
FORGE_BASE_GOLD_COST = 60  # scaled by the item's current level
FORGE_RARITY_COST_MULT = {
    "common": 1.0, "rare": 1.3, "epic": 1.7, "legendary": 2.2, "mythic": 3.0,
    "titan": 8.0, "cosmic": 20.0,  # fallback only; ascended path uses EQUIP_*_GOLD_COST
}
FORGE_SAFE_LEVEL = 3  # attempts up to this target level never fail
FORGE_FAIL_CHANCE_PER_LEVEL = 0.08  # each level past the safe floor adds this much failure chance
FORGE_MAX_FAIL_CHANCE = 0.45

# ── Cup arena (PvP raiding): matchmaking is by cup, loot is a slice of the
# defender's gold, and a fresh defender gets a shield so they can't be farmed.
# The soft cap below is the important bit — see game/arena.py's cup_delta(). ─────
# Loot is tuned against the hunt, since both cost one energy. A successful raid
# pays roughly 1.8x a normal hunt — it was 3x, and before that 7x. The point of a
# raid is no longer the gold: it's the cup. Gold that arrives faster than it can
# be spent makes the build timers meaningless, and building is the spine of the
# game, so raiding has to be a grind you work at rather than a faucet.
ARENA_LOOT_PERCENT = 0.10
ARENA_LOOT_MIN = 50  # guaranteed base loot for winning a raid even if defender is broke
ARENA_SHIELD_HOURS = 12  # free main shield after a lost arena defense
GROUP_SHIELD_HOURS = 12  # separate anti-farm grace after a lost group «اتک»
# Group has no activity-guard: one «اتک» burns the whole free 12h group shield.
GROUP_SHIELD_ATTACK_COST_HOURS = 12

# Distinct names so players stop treating the two timers as one "سپر".
ARENA_SHIELD_LABEL = "حفاظ آرنا"
GROUP_SHIELD_LABEL = "حفاظ گروه"
ARENA_SHIELD_EMOJI = "🛡"
GROUP_SHIELD_EMOJI = "🧱"

# After the main arena shield ends: up to ARENA_GUARD_MAX_MINUTES of "activity
# guard" (Clash-style). Only active while the player had arena activity in the
# last ARENA_GUARD_ACTIVITY_SECONDS; past the 30-min ceiling they are fully
# matchable even if still tapping buttons.
ARENA_GUARD_MAX_MINUTES = 30
ARENA_GUARD_ACTIVITY_SECONDS = 5 * 60

# Purchasable arena shields (diamonds). Unlike the free grace after being raided,
# these are bought up-front for long stretches of protection. Each attack YOU launch
# spends SHIELD_ATTACK_COST_HOURS off your MAIN shield (not the activity guard) —
# so a week-long shield survives many raids before you're exposed again.
SHIELD_ATTACK_COST_HOURS = 3
# Labels filled after _shield_duration_word is defined (see below).
SHIELD_SHOP_TIERS = {
    "8h":  {"hours": 8,   "diamonds": 80},
    "24h": {"hours": 24,  "diamonds": 150},
    "3d":  {"hours": 72,  "diamonds": 350},
    "7d":  {"hours": 168, "diamonds": 500},
}


def group_shield_diamonds(arena_diamonds: int) -> int:
    """Same tier as the arena shield, 25% cheaper. Half a diamond rounds up."""
    return (int(arena_diamonds) * 75 + 50) // 100


def _shield_duration_word(hours: int) -> str:
    if hours == 8:
        return "۸ ساعته"
    if hours == 24:
        return "۲۴ ساعته"
    if hours == 72:
        return "۳ روزه"
    if hours == 168:
        return "یک‌هفته‌ای"
    return f"{hours} ساعته"


def _group_shield_tiers() -> dict:
    tiers = {}
    for key, cfg in SHIELD_SHOP_TIERS.items():
        tiers[key] = {
            "hours": cfg["hours"],
            "diamonds": group_shield_diamonds(cfg["diamonds"]),
            "label": f"{GROUP_SHIELD_EMOJI} {GROUP_SHIELD_LABEL} {_shield_duration_word(cfg['hours'])}",
        }
    return tiers


for _k, _cfg in SHIELD_SHOP_TIERS.items():
    _cfg["label"] = f"{ARENA_SHIELD_EMOJI} {ARENA_SHIELD_LABEL} {_shield_duration_word(_cfg['hours'])}"

# Group shop is the arena table with group_shield_diamonds() — one duration list.
GROUP_SHIELD_SHOP_TIERS = _group_shield_tiers()
ARENA_ATTACK_ENERGY_COST = 1

# Loot is capped against the ATTACKER's own progression stage, not the defender's
# wallet. Without this, one lucky match against a hoarder hands a new player more
# gold than hours of hunting and skips the whole early economy; with it, raiding
# is reliably a bit better than hunting instead of a jackpot.
# The cap is what most raids actually pay, since 5% of an active player's purse
# usually exceeds it. Keyed to the ATTACKER's level, not the defender's wealth,
# so one lucky match against a rich player can't skip a week of progression.
# Trimmed alongside the hunt-loot cut so a raid stays ~1.8x a hunt (the intended
# ratio) instead of drifting into a relative jackpot once hunting was nerfed.
ARENA_LOOT_CAP_BASE = 22
ARENA_LOOT_CAP_PER_LEVEL = 4

# The swing used to be WIN 22 + gap/5 clamped to [3, 70] and LOSS 14 − gap/5 clamped the
# same way, so most cards read «+70 / −3»: a jackpot for a win and nothing for a loss.
# Now the gap matters half as much, a win is worth 5…40 and a loss costs 6…30 — an even
# match is about +20 / −12 and the extremes are +40 / −6 (underdog) and +5 / −30 (bully).
ARENA_CUP_WIN_BASE = 20
ARENA_CUP_LOSS_BASE = 12
ARENA_CUP_MIN_DELTA = 5   # smallest win
ARENA_CUP_MAX_DELTA = 40  # biggest win
ARENA_CUP_LOSS_MIN = 6    # smallest loss
ARENA_CUP_LOSS_MAX = 30   # biggest loss
ARENA_CUP_GAP_DIVISOR = 10  # 1 cup per this many points of rating gap

# Arena/PvP wins now also pay a little دی‌ان‌ای, scaled by the attacker's level.
ARENA_WIN_DNA_BASE = 2
ARENA_WIN_DNA_PER_LEVEL = 0.2
GROUP_ATTACK_WIN_DNA = 3   # winning a group «اتک» on a player
RAID_HIT_DNA = 1           # legacy flat drip (kept for back-compat); see raid_hit_dna()
# Per-hit raid reward — paid IMMEDIATELY on every hit (no end-of-raid pool). Both دی‌ان‌ای
# and gold scale with the damage that ACTUALLY LANDED (overkill on a low-HP boss doesn't
# count — see attack_boss), and both hit their cap at RAID_REWARD_MAX_DAMAGE landed
# damage.
#
# Anchor (2026-12-15): live max kaiju power ≈ 18,700; those hits land ~2.5k–3.5k on a
# strong boss (p99≈3k). Cap damage at 3,000 so only near-max power reliably earns the
# full purse (50,000 gold + 5,000 دی‌ان‌ای). Weaker kaiju / weak bosses scale down.
RAID_REWARD_MAX_DAMAGE = 3_000
RAID_HIT_DNA_MAX = 5_000
RAID_HIT_DNA_MIN = 100
RAID_HIT_COIN_MAX = 50_000
RAID_HIT_COIN_MIN = 1_000


def raid_hit_dna(damage: int) -> int:
    frac = min(1.0, max(0, damage) / RAID_REWARD_MAX_DAMAGE)
    return max(RAID_HIT_DNA_MIN, min(RAID_HIT_DNA_MAX, round(RAID_HIT_DNA_MAX * frac)))


def raid_hit_coins(damage: int) -> int:
    frac = min(1.0, max(0, damage) / RAID_REWARD_MAX_DAMAGE)
    return max(RAID_HIT_COIN_MIN, min(RAID_HIT_COIN_MAX, round(RAID_HIT_COIN_MAX * frac)))
ARENA_MATCH_CUP_BAND = 1000  # real opponents within +/- this cup range are eligible (closer cups preferred)
ARENA_STARTING_CUP = 0

# Fair play (game/fairplay.py; owner, 2026-12-01). The ratio compares whole ACCOUNTS (the
# strongest kaiju with its gear), not the fighter: «تعویض» changes the fighter after the search.
ARENA_FAIR_RATIO = 0.60       # a raid target's strongest kaiju vs yours; below it = not matched
ARENA_FAIR_IDLE_DAYS = 14     # accounts nobody has played for longer than this: anyone can raid them
ARENA_NEWCOMER_DAYS = 3       # newcomer shield: arena + group «اتک»; own arena opponents are bots

# A player's cup is soft-capped by their actual creature power: past the ceiling
# implied by their power, wins award steeply less. Without this a weak player could
# ride a lucky streak into a bracket that then farms them forever. Tuned generously
# enough that a normally-progressing player is never damped — it's a guard rail for
# outliers, not a tax on everyone.
ARENA_CUP_PER_POWER = 3.0  # rescaled with the combat-accurate power metric (was 4.0)
ARENA_OVERCAP_DAMPING = 0.25  # cup gain multiplier once you're above your deserved cup

# GLOBAL diminishing returns on cup, independent of power. The deserved-cup guard
# above only reins in players climbing ABOVE their power; a genuinely strong player
# could still ride the ladder to 10k because their deserved cup is enormous. This
# soft cap makes every extra cup cost more no matter how strong you are: each win's
# gain is scaled by SOFTCAP/(SOFTCAP+cup), and losses grow the further past the
# softcap you sit. Net effect — the ladder compresses at the top, ~5000 is a real
# grind and ~10000 is nearly asymptotic, and the field stays in close competition.
ARENA_CUP_SOFTCAP = 2500

# Bot (fake) opponents scale from very weak at low cup to a FULLY-MAXED kaiju at the
# ceiling. ARENA_BOT_MAX_POWER is anchored to MAX_KAIJU_POWER — the strongest kaiju a
# player can actually build — so the top-cup bot is a genuine mirror match (a maxed
# player is ~50/50 at the very top and never faces something stronger than the game's
# real maximum), while everyone weaker walls out earlier where the bot first matches them.
# The exponent makes low cups easy and the climb bite near the top.
ARENA_BOT_MAX_CUP = 4000
ARENA_BOT_MAX_POWER = MAX_KAIJU_POWER
ARENA_BOT_POWER_EXP = 1.35

# Fake opponents shown when no real player sits in the cup band — their lab names
# are generated from a facility-type × descriptor grid (+ an occasional serial
# number) so the roster shows hundreds of distinct, flavored names instead of the
# same handful cycling over and over on a small player base.
ARENA_LAB_TYPES = [
    "آزمایشگاه", "کارگاه", "پایگاه", "ایستگاه", "پناهگاه", "قرارگاه", "مرکز ژنتیک",
    "لانه", "آشیانه", "کندوی", "دخمه", "سنگر", "برج", "مقر", "انبار", "کارخانه",
    "تالار", "حوضچه", "معدن", "رصدخانه", "دژ", "زیستگاه", "کلونی", "بنکده",
]
ARENA_LAB_DESCRIPTORS = [
    "سایه", "نور", "مه", "زنگار", "فولاد", "یخ", "آتش", "خون", "طوفان", "رعد",
    "خاکستر", "اعماق", "سکوت", "تاریکی", "سرخ", "کبود", "زمرد", "سیاه", "طلایی",
    "نقره‌ای", "متروک", "مخفی", "گمشده", "ممنوعه", "باستانی", "شمالی", "جنوبی",
    "دورافتاده", "زیرزمینی", "مقدس", "منجمد", "سوزان", "وحشی", "خفته", "بی‌نام",
    "شکسته", "واپسین", "نفرین‌شده", "درخشان", "پوشالی", "تهی", "غبار",
]
ARENA_LAB_SERIALS = ["۳", "۷", "۹", "۱۳", "۲۱", "۴۲", "۷۷", "۹۹", "X", "Ω", "Z"]


def random_lab_name() -> str:
    """A varied, flavored bot-lab name. ~20 types × ~40 descriptors (+ optional
    serial) gives 800+ distinct names, so the arena bot roster never looks repetitive."""
    name = f"{random.choice(ARENA_LAB_TYPES)} {random.choice(ARENA_LAB_DESCRIPTORS)}"
    if random.random() < 0.18:
        name += f" شماره {random.choice(ARENA_LAB_SERIALS)}"
    return name


# Back-compat: a few call sites still read this list directly. Kept as a small
# static sample; the live roster uses random_lab_name() above.
ARENA_FAKE_LAB_NAMES = [
    "آزمایشگاه سایه", "کارگاه نور", "پایگاه متروک", "لانه یخ",
    "مرکز ژنتیک کبود", "پناهگاه شماره ۷", "ایستگاه دورافتاده", "آشیانه زنگار",
    "قرارگاه مه", "کندوی فولاد",
]
# Bot loot scales with the attacker's own level so raiding bots keeps pace with
# progression instead of going stale — the spread stays wide so it still gambles.
# Deliberately averaging a little under the real-opponent cap, so matchmaking
# against actual players stays the preferable outcome — but wide enough that a
# bot raid is still a gamble worth taking rather than a consolation prize.
ARENA_FAKE_LOOT_BASE = (10, 31)
ARENA_FAKE_LOOT_PER_LEVEL = 2.5


def arena_loot_cap(attacker_level: int) -> int:
    return ARENA_LOOT_CAP_BASE + max(0, attacker_level) * ARENA_LOOT_CAP_PER_LEVEL


def arena_fake_loot_range(attacker_level: int) -> tuple[int, int]:
    # ARENA_FAKE_LOOT_PER_LEVEL is a float, so bonus is too — int() it, otherwise
    # random.randint() (used on this range) raises TypeError on the fake-opponent
    # branch and the whole "find opponent" flow silently dies.
    bonus = int(max(0, attacker_level) * ARENA_FAKE_LOOT_PER_LEVEL)
    return ARENA_FAKE_LOOT_BASE[0] + bonus, ARENA_FAKE_LOOT_BASE[1] + bonus


# Loot from a BOT/fake opponent scales super-linearly with the raider's cup, so a
# high-cup player who can't find a real target isn't stuck on ~9 coins. Real players
# still pay the flat 10%-of-gold (arena.expected_loot); this is bot-only.
ARENA_FAKE_LOOT_MIN = 25


def arena_fake_loot(cup: int) -> int:
    cup = max(0, cup)
    return round((ARENA_FAKE_LOOT_MIN + cup * 0.2 + (cup ** 1.3) / 60) * 0.95)


# ── Arena win loot (cup-scaled, rolled fresh per attack) ─────────────────────
# Gold scales linearly with the player's cup: cup 0 pays 500–1000, cup 4000+ pays
# 5000–15000. Every attack rolls a fresh random amount inside that band, and the دی‌ان‌ای
# reward is roughly a twentieth of the gold (with a little jitter so it isn't a
# tell-tale exact ratio). Applies to both real-player and bot arena wins.
ARENA_LOOT_CUP_REF = 4000
# ×ENERGY_REBASE (were 500–1000 and 5000–15000 when a bar was 50 attacks). Loot taken
# from a REAL defender is still 10% of what they hold — that is their gold, not minted.
ARENA_LOOT_GOLD_AT_ZERO = (833, 1667)
ARENA_LOOT_GOLD_AT_REF = (8333, 25000)
# Flat multiplier on BOT arena loot (cup band + DNA). Real-player 10% wallet loot
# does not use this. Was 1.10; −5% across the board (owner 2026-12-15).
ARENA_LOOT_BONUS = 1.045
# Bot-only cut on top of the cup band: 0% at cup 0 → 30% at ARENA_LOOT_CUP_REF+.
# Low cups barely notice; high-cup bot farms lose the full 30%.
ARENA_BOT_LOOT_CUT_AT_REF = 0.30
# Extra cup-scaled trim on ALL arena loot (bot roll and the real 10% wallet slice):
# ~0% at cup 0, ~5% at mid cup (2000), 10% at ARENA_LOOT_CUP_REF+. New players keep
# almost the old payout; max-cup farms lose a tenth.
ARENA_LOOT_CUP_CUT_AT_REF = 0.10


def arena_bot_loot_mult(cup: int) -> float:
    """1.0 at cup 0 → (1 − ARENA_BOT_LOOT_CUT_AT_REF) at ARENA_LOOT_CUP_REF+."""
    frac = max(0.0, min(1.0, max(0, int(cup)) / ARENA_LOOT_CUP_REF))
    return 1.0 - ARENA_BOT_LOOT_CUT_AT_REF * frac


def arena_cup_loot_mult(cup: int) -> float:
    """1.0 at cup 0 → 0.90 at ARENA_LOOT_CUP_REF+. Linear, so cup 2000 is 0.95."""
    frac = max(0.0, min(1.0, max(0, int(cup)) / ARENA_LOOT_CUP_REF))
    return 1.0 - ARENA_LOOT_CUP_CUT_AT_REF * frac


def arena_scale_loot(amount: int, cup: int) -> int:
    return max(0, round(int(amount) * arena_cup_loot_mult(cup)))


def arena_real_loot(attacker_cup: int, coins: int, dna: int) -> tuple[int, int]:
    """10% of a real defender's gold and DNA, then the attacker's cup-scaled trim."""
    gold = arena_scale_loot(max(0, int(coins) // 10), attacker_cup)
    dna_amt = arena_scale_loot(max(0, int(dna) // 10), attacker_cup)
    return gold, dna_amt


def group_attack_loot_caps(hall_level: int) -> tuple[int, int]:
    """(gold cap, DNA cap) for one winning group «اتک», keyed to the attacker's main hall."""
    hall = max(1, min(int(hall_level or 1), building_max_level("main_hall")))
    gold = hall * GROUP_ATTACK_LOOT_PER_HALL
    dna = gold * GROUP_ATTACK_DNA_CAP // GROUP_ATTACK_LOOT_CAP
    return gold, dna


def arena_loot_roll(cup: int) -> tuple[int, int]:
    """Random (gold, dna) for one BOT arena win, scaled by the player's cup. Returns a
    freshly-rolled pair every call — roll once per attack and reuse the result for both
    the preview and the payout so they always match. Real-player loot is still 10% of
    their wallet (not this roll), then the same cup trim via arena_real_loot()."""
    frac = max(0.0, min(1.0, max(0, int(cup)) / ARENA_LOOT_CUP_REF))
    cut = arena_bot_loot_mult(cup) * arena_cup_loot_mult(cup)
    lo = round((ARENA_LOOT_GOLD_AT_ZERO[0] + (ARENA_LOOT_GOLD_AT_REF[0] - ARENA_LOOT_GOLD_AT_ZERO[0]) * frac) * ARENA_LOOT_BONUS * cut)
    hi = round((ARENA_LOOT_GOLD_AT_ZERO[1] + (ARENA_LOOT_GOLD_AT_REF[1] - ARENA_LOOT_GOLD_AT_ZERO[1]) * frac) * ARENA_LOOT_BONUS * cut)
    if hi < lo:
        hi = lo
    gold = random.randint(lo, hi)
    dna = max(1, round(gold / 20 * random.uniform(0.9, 1.1)))
    return gold, dna


# ── Arena leagues ───────────────────────────────────────────────────────────
# Cup 0 → 5000 is split into named tiers (Bronze … Champion). Each WINNING arena
# raid pays a flat league bonus on top of the loot, rising with the tier. Owner's table
# (2026-12-03): the top league pays 20,000🪙 / 1,000🧬 per win and the rest follow the same
# curve (cup ~2,000 ≈ 6-8k gold); DNA is gold ÷ 20. These are FINAL per-win numbers —
# the old ×ENERGY_REBASE step is not applied to them any more. `min_cup` is the floor to
# BE in that league (list is ascending; league_for_cup walks from the top).
# Per-win league bonus halved 2026-12-07 (owner): top was 20k🪙/win and dominated
# arena income (~40%+ of daily gold for high-cup grinders sitting on bots).
LEAGUES = [
    {"min_cup": 0,    "key": "bronze_1",  "emoji": "🥉", "name": "برنز I",    "coins": 300,   "dna": 15},
    {"min_cup": 200,  "key": "bronze_2",  "emoji": "🥉", "name": "برنز II",   "coins": 500,   "dna": 25},
    {"min_cup": 400,  "key": "bronze_3",  "emoji": "🥉", "name": "برنز III",  "coins": 750,   "dna": 38},
    {"min_cup": 650,  "key": "silver_1",  "emoji": "🥈", "name": "نقره I",    "coins": 1_100, "dna": 55},
    {"min_cup": 900,  "key": "silver_2",  "emoji": "🥈", "name": "نقره II",   "coins": 1_500, "dna": 75},
    {"min_cup": 1150, "key": "silver_3",  "emoji": "🥈", "name": "نقره III",  "coins": 1_950, "dna": 98},
    {"min_cup": 1450, "key": "gold_1",    "emoji": "🥇", "name": "طلا I",     "coins": 2_500, "dna": 125},
    {"min_cup": 1750, "key": "gold_2",    "emoji": "🥇", "name": "طلا II",    "coins": 3_250, "dna": 163},
    {"min_cup": 2050, "key": "gold_3",    "emoji": "🥇", "name": "طلا III",   "coins": 3_900, "dna": 195},
    {"min_cup": 2400, "key": "plat_1",    "emoji": "💠", "name": "پلاتین I",  "coins": 4_600, "dna": 230},
    {"min_cup": 2750, "key": "plat_2",    "emoji": "💠", "name": "پلاتین II", "coins": 5_350, "dna": 268},
    {"min_cup": 3100, "key": "diamond_1", "emoji": "💎", "name": "الماس I",   "coins": 6_150, "dna": 308},
    {"min_cup": 3450, "key": "diamond_2", "emoji": "💎", "name": "الماس II",  "coins": 7_000, "dna": 350},
    {"min_cup": 3850, "key": "master",    "emoji": "🔮", "name": "استاد",     "coins": 8_000, "dna": 400},
    {"min_cup": 4300, "key": "legend",    "emoji": "🏵", "name": "اسطوره",    "coins": 9_000, "dna": 450},
    {"min_cup": 4750, "key": "champion",  "emoji": "👑", "name": "قهرمان",    "coins": 10_000,"dna": 500},
]


def league_for_cup(cup: int) -> dict:
    """The league a given cup falls in (highest tier whose min_cup it reaches)."""
    cup = max(0, int(cup))
    chosen = LEAGUES[0]
    for lg in LEAGUES:
        if cup >= lg["min_cup"]:
            chosen = lg
        else:
            break
    return chosen


def next_league(cup: int) -> dict | None:
    """The next league up from the current cup, or None if already at the top."""
    cur = league_for_cup(cup)
    idx = LEAGUES.index(cur)
    return LEAGUES[idx + 1] if idx + 1 < len(LEAGUES) else None


# ── Cup season ─────────────────────────────────────────────────────────────────
# The reset used to drop everyone to almost the same cup (4,976 became 1,256), so a new
# season began with the strongest labs raiding newcomers. Now only the part above
# SEASON_KEEP_BELOW shrinks, smoothly: more cups before the reset never means fewer after it.
SEASON_KEEP_BELOW = 1000
SEASON_KEEP_PCT = 0.60
# The league and rank rewards look at the cup only, and a kept cup must not pay by itself:
# from the season named here on, they need this many arena wins in that same season.
SEASON_REWARD_MIN_WINS = 10
SEASON_REWARD_WINS_FROM = "2026-12-07"


def forge_cost(item_level: int, rarity: str) -> int:
    return round(FORGE_BASE_GOLD_COST * item_level * FORGE_RARITY_COST_MULT.get(rarity, 1.0))


# +26…+30 gold per attempt (owner 2026-12-04: «~500K a mythic piece from +25 to +30»). At the
# forge's 45% fail (forge_fail_chance caps there from +9) a piece takes ~9.1 attempts:
# (35+45+55+65+75)K × 1/0.55 ≈ 500K. Other rarities pay the same × their FORGE_RARITY_COST_MULT share.
EQUIP_HIGH_LEVEL_GOLD = {26: 35_000, 27: 45_000, 28: 55_000, 29: 65_000, 30: 75_000}


def high_level_gold(target_level: int, rarity: str) -> int:
    """Gold for one +26…+30 attempt on ANY path (forge, duplicate, same-slot fusion) — 0 below.
    One price for all three, or fusion with spare mythics would skip the gold entirely."""
    high = EQUIP_HIGH_LEVEL_GOLD.get(target_level)
    if not high:
        return 0
    return round(high * FORGE_RARITY_COST_MULT.get(rarity, 1.0) / FORGE_RARITY_COST_MULT["mythic"])


def equip_forge_gold(item_level: int, rarity: str) -> int:
    """Gold for one forge attempt from `item_level` to the next level (non-ascended gear)."""
    return high_level_gold(item_level + 1, rarity) or forge_cost(item_level, rarity)


def forge_fail_chance(target_level: int) -> float:
    if target_level <= FORGE_SAFE_LEVEL:
        return 0.0
    return min(FORGE_MAX_FAIL_CHANCE, (target_level - FORGE_SAFE_LEVEL) * FORGE_FAIL_CHANCE_PER_LEVEL)


def equip_rarity_label(rarity: str) -> str:
    return EQUIP_RARITY_LABELS.get(rarity) or RARITY_LABELS.get(rarity, rarity)


def equip_level_cap(rarity: str) -> int:
    curve = EQUIP_ASCENDED_CURVE.get(rarity)
    return curve[2] if curve else EQUIPMENT_MAX_LEVEL


def hard_upgrade_shard_cost(target_level: int) -> int:
    return EQUIP_HARD_SHARD_COST.get(target_level, 0)


def hard_upgrade_fail_chance(target_level: int) -> float:
    return EQUIP_HARD_FAIL_CHANCE.get(target_level, 0.0)


def ascended_fail_chance(target_level: int) -> float:
    """Fail chance when forging titan/cosmic toward `target_level` (2..10)."""
    if target_level <= 1:
        return 0.0
    span = max(1, equip_level_cap("titan") - 1)  # 9 steps from +1→+10
    t = min(1.0, max(0.0, (target_level - 2) / (span - 1)))
    return EQUIP_ASCENDED_FAIL_START + t * (EQUIP_ASCENDED_FAIL_END - EQUIP_ASCENDED_FAIL_START)


def melt_dust_for(rarity: str, level: int) -> int:
    base = EQUIP_MELT_DUST.get(rarity, 0)
    level = min(int(level or 1), EQUIP_MELT_LEVEL_CAP)
    return round(base * (1 + EQUIP_MELT_LEVEL_BONUS * max(0, level - 1)))


def titan_upgrade_cost(level: int) -> dict:
    """Materials to forge a titan from `level` → level+1."""
    return {
        "shards": 3 + level,
        "dust": 5_000 * level,
        "gold": 150_000 * level,   # owner 2026-12-04 (was 50K): ~10M for +1→+10
        "cores": 0,
    }


def cosmic_upgrade_cost(level: int) -> dict:
    """Materials to forge a cosmic from `level` → level+1."""
    target = level + 1
    return {
        "shards": 6 + 2 * level,
        "dust": 25_000 * level,
        "gold": 500_000 * level,   # owner 2026-12-04 (was 200K): ~34M for +1→+10
        "cores": 1 if target in EQUIP_COSMIC_CORE_LEVELS else 0,
    }


def upgrade_cost(current_level: int) -> int:
    # NOTE: this is NO LONGER the price of a body-part upgrade (that's
    # part_upgrade_cost below). It survives only as the FIXED reference curve behind
    # game.creature._part_invested_gold, which turns a devoured creature's part levels
    # into refunded XP. Keeping it independent of the live part price means retuning
    # part_upgrade_cost can never destabilise devour XP.
    return 50 * (current_level + 1)


def _part_cost_discount(level: int) -> float:
    """Fraction of the base price actually charged at this level (a per-band discount
    applied ON TOP of the base curve). New players quit if the early grind bites, so
    the 10-20 band is slashed hard; the discount tapers back to almost nothing at the
    top, where a player has plenty of gold. Below level 10 is already cheap → no cut."""
    if level < 10:
        return 1.00
    if level < 20:
        return 0.30   # «خیلی کاهش» — new-player band, 70% off
    if level < 40:
        return 0.50   # 50% off
    if level < 60:
        return 0.60   # 40% off
    if level < 80:
        return 0.80   # 20% off
    return 0.90        # 80-100 → 10% off


def part_upgrade_cost(current_level: int) -> int:
    """Gold to raise a body part from `current_level` to the next level.

    A power curve `40*(L+1)^1.5` with per-band discounts (see _part_cost_discount) so
    the mid-game — especially the new-player 10-20 band — isn't a wall. Sample prices:

        L 0→1  : 40        L 20→21 : 1,789
        L 10→11: 438       L 50→51 : 8,485
        L 15→16 : 792      L 80→81 : 26,127   L 99→100: 36,000

    Cumulative-to-cap per part drops accordingly (roughly: 1★≈14k, 3★≈250k, 5★≈1.0M).
    """
    lvl = max(0, current_level)
    cost = 40 * (lvl + 1) ** 1.5 * _part_cost_discount(lvl)
    # Prices at/below level 100 are UNCHANGED. Past level 100 (only reachable now that
    # high-rarity/high-star caps go up to 140) an escalating endgame surcharge kicks in
    # so the final stretch is deliberately expensive and slow: +12% per level past 100,
    # i.e. the 139→140 upgrade costs ~5.7× its bare-curve price on top of the curve's own
    # rise. Nothing below 100 is affected.
    if lvl >= 100:
        cost *= 1 + (lvl - 100) * 0.12
    return max(1, round(cost))


def random_element() -> str:
    return random.choice(ELEMENTS)


def random_species_name(element: str) -> str:
    return random.choice(SPECIES_NAMES[element])


# ── 1v1 duel outcome: DETERMINISTIC ───────────────────────────────────────────
# A duel (hunt, arena, group attack, guardian challenge, heist, Mugen Tower) is decided
# by ONE comparison the player can do in their head:
#     effective power = power × 1.20 for the side that has the element advantage
#     higher effective power wins — always. A tie goes to the attacker.
# No dice: 12,001 beats a 10,000 that has the advantage (12,000 effective); 11,999 loses.
ELEMENT_ADVANTAGE_POWER_FACTOR = 1.20


def effective_duel_powers(power_a: int, elem_a, power_b: int, elem_b) -> tuple[int, int]:
    """(effective_a, effective_b): each side's power, ×1.20 for the element-advantaged one."""
    ea, eb = max(0, int(power_a)), max(0, int(power_b))
    if elem_a and elem_b:
        if is_strong_against(elem_a, elem_b):
            ea = round(ea * ELEMENT_ADVANTAGE_POWER_FACTOR)
        elif is_strong_against(elem_b, elem_a):
            eb = round(eb * ELEMENT_ADVANTAGE_POWER_FACTOR)
    return ea, eb


def duel_attacker_wins(power_a: int, elem_a, power_b: int, elem_b) -> bool:
    ea, eb = effective_duel_powers(power_a, elem_a, power_b, elem_b)
    return ea >= eb


def element_multiplier(attacker_element: str, defender_element: str) -> float:
    if is_strong_against(attacker_element, defender_element):
        return STRONG_MULTIPLIER
    if is_strong_against(defender_element, attacker_element):
        return WEAK_MULTIPLIER
    return 1.0


def element_advantage_chain() -> str:
    """Compact one-line cycle of who beats whom, e.g. 🔥 › 🪨 › ⚡ › 💧 › 🔥."""
    from game.emoji import get_emoji

    seq = ["fire", "earth", "electric", "water", "fire"]
    return "🔁 ترتیب برتری عناصر پایه: " + " › ".join(get_emoji(ELEMENT_EMOJI_KEYS[e]) for e in seq)


def element_advantage_lines() -> str:
    """Who-beats-whom, one pairing per line — easier to read than the cramped cycle.
    Each element on its own row pointing at the element it's strong against."""
    lines = ["🔁 <b>برتری عناصر پایه:</b>"]
    for e in ("fire", "earth", "electric", "water"):  # follow the beat cycle
        targets = ELEMENT_STRONG_AGAINST.get(e, [])
        t_str = "، ".join(element_label(t) for t in targets)
        lines.append(f"{element_label(e)} ⟶ {t_str}")
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append("✨ <b>عناصر برتر و باستانی:</b>")
    lines.append(f"{element_label('crystal')} ⟶ {element_label('water')}، {element_label('electric')}")
    lines.append(f"{element_label('plasma')} ⟶ {element_label('fire')}، {element_label('earth')}")
    return "\n".join(lines)


def element_cycle_block() -> str:
    """The full superiority cycle on its own clear line, under a header — the footer
    shown at the end of every battle report so players can read who beats whom at a
    glance."""
    seq = ["fire", "earth", "electric", "water", "fire"]
    chain = " › ".join(element_label(e) for e in seq)
    return (
        f"🔁 <b>چرخه برتری عناصر پایه:</b>\n{chain}\n\n"
        f"✨ <b>عناصر برتر:</b>\n"
        f"• {element_label('crystal')} ⟶ {element_label('water')} و {element_label('electric')}\n"
        f"• {element_label('plasma')} ⟶ {element_label('fire')} و {element_label('earth')}"
    )


def element_matchup_note(my_element: str, opp_element: str) -> str:
    """A one-line elemental heads-up for a fight preview: warns when the opponent's
    element beats yours, cheers when yours beats theirs, empty when neutral."""
    if is_strong_against(opp_element, my_element):
        return (
            f"⚠️ <b>احتمال باخت بیشتره:</b> {element_label(opp_element)} به "
            f"{element_label(my_element)} برتری داره."
        )
    if is_strong_against(my_element, opp_element):
        return (
            f"✅ <b>برتری عنصری با توئه:</b> {element_label(my_element)} به "
            f"{element_label(opp_element)} برتری داره."
        )
    return ""


def next_rarity(rarity: str) -> str:
    idx = RARITY_ORDER.index(rarity)
    return RARITY_ORDER[min(idx + 1, len(RARITY_ORDER) - 1)]


def prev_rarity(rarity: str) -> str:
    idx = RARITY_ORDER.index(rarity)
    return RARITY_ORDER[max(idx - 1, 0)]


def higher_rarity(rarity_a: str, rarity_b: str) -> str:
    return rarity_a if RARITY_ORDER.index(rarity_a) >= RARITY_ORDER.index(rarity_b) else rarity_b


def render_bar(current: int, total: int, width: int = 10) -> str:
    total = max(total, 1)
    filled = min(width, max(0, round(width * max(current, 0) / total)))
    return "■" * filled + "□" * (width - filled)


# «گردونه‌ی اسکین» (game/skin_wheel.py): diamonds of the first … eighth spin, the owner's (2026-12-25; Tomans before)
SKIN_SPIN_PRICES = (50, 100, 150, 250, 350, 450, 550, 700)

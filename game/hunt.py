import random

from django.db import transaction

from bio_lab.models import Creature, User
from game import constants
from game.combat import fight_summary, resolve_battle
from game import lab
from game.creature import GameError, add_xp, effective_stats

WILD_NAMES = ["Ferabeast", "Grimhide", "Rustclaw", "Mossfang", "Duskrunner"]

# each tier scales the wild creature's stats and its payout together, so picking a
# tougher target is a real risk/reward decision rather than a free upgrade.
# `stat_mult` sizes the opponent (difficulty); `reward_mult` scales the loot.
# stat_mult sizes the wild creature RELATIVE TO THE PLAYER'S STRONGEST kaiju (the
# benchmark, see spawn_wild_creature) — never to whichever creature happens to be
# active. So a hunt is winnable if you bring your strongest kaiju with the RIGHT
# element: normal (0.95×) is a reliable win with element advantage and a coin-flip
# without it, and strong (1.05×) is hard-but-possible — only the strongest kaiju with
# the right element clears it, which is why its loot is much bigger.
HUNT_TIERS = {
    "weak": {"label": "🟢 ضعیف", "stat_mult": 0.80, "reward_mult": 0.6},
    "normal": {"label": "🟡 هم‌سطح", "stat_mult": 0.95, "reward_mult": 0.8},
    "strong": {"label": "🔴 قوی", "stat_mult": 1.05, "reward_mult": 1.2},
}
# reward_mult was 0.6 / 1.0 / 2.8 while a fight was a dice roll (≈96% / 67% / 34% to win).
# Duels are deterministic now: the card says «می‌بری» or «می‌بازی», so nobody spends
# energy on a loss — every hunt taken is a win. To keep gold/دی‌ان‌ای/XP PER ENERGY where it
# was, the per-win reward is re-based to roughly (old reward × old win chance):
# 0.6×0.96≈0.6, 1.0×0.67→0.8, 2.8×0.34→1.2 (kept above the plain expectation so the
# harder targets are still worth looking for). The HUNT_MAX_COIN cap is unchanged.

# Hunt loot scales PURELY with the player creature's power — the stronger your kaiju,
# the more it earns, independent of cup or anything else. Tier only sizes the target
# (a risk/reward difficulty knob).
HUNT_COIN_PER_POWER = 0.40   # gold income doubled again (was 0.20) per owner request
HUNT_DNA_PER_POWER = 0.012
# a flat multiplier on ALL hunt loot (gold and دی‌ان‌ای), applied on top of the ranges below
# (and after the gold cap) so it lifts the preview, the payout AND the cap together.
# Stacked owner bumps on the base hunt curve: 1.10 × 1.10 × 1.10 = 1.331 (+33.1%).
# … × constants.ENERGY_REBASE: a bar is 30 hunts instead of 50, each pays 50/30 as much.
HUNT_LOOT_BONUS = 1.331 * constants.ENERGY_REBASE
# Ceiling on hunt GOLD: the best possible hunt for a FULLY-maxed kaiju tops out at
# HUNT_MAX_COIN gold, scaled down proportionally for weaker kaiju. This ONLY lowers the
# top of the range — the minimum (weak-tier / unlucky roll) is never raised or lowered.
# Anchored to the game-wide MAX_KAIJU_POWER so "max kaiju → max hunt loot" always holds.
HUNT_MAX_COIN = 4000  # before HUNT_LOOT_BONUS (which now carries the energy re-base)
HUNT_POWER_FOR_MAX_COIN = constants.MAX_KAIJU_POWER
HUNT_XP_WIN = 42   # ×ENERGY_REBASE (were 25 / 8)
HUNT_XP_LOSE = 13
# «بعدی» (searching for a better target) costs a little gold, scaled by power, so
# hunting a good loot is a small deliberate spend rather than free infinite rerolls.
# Halved from 0.012/5 — searching for a hunt should be cheap (arena keeps its own).
HUNT_SCOUT_COST_PER_POWER = 0.006
HUNT_SCOUT_COST_MIN = 3


def _player_power(creature: Creature) -> int:
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    return creature_power(creature, get_equipped_items(creature))


def strongest_power(user: User) -> int:
    """The power of the player's STRONGEST kaiju (gear included), across their whole
    collection. Kept for callers that genuinely want the collection ceiling; hunts use
    hunt_benchmark_power() instead so an unavailable creature doesn't inflate difficulty."""
    from game.roster_power import best_power

    return max(20, best_power(user))


def hunt_benchmark_power(user: User) -> int:
    """The benchmark a hunt is sized against: the strongest kaiju the player can
    ACTUALLY field for this hunt right now — the active creature or one of their team
    (the swap picker's choices), excluding any that are busy (mining or breeding).

    This fixes the unfair case where the collection's strongest kaiju is locked away —
    not selected and not in the team, or in the team but busy in a mine/cave — so it
    can't be brought to the fight. Sizing the wild against a creature the player can't
    deploy made hunts unwinnable; the benchmark now tracks what's genuinely available,
    and falls back to the strongest non-busy creature if the team set is all locked."""
    from game.creature import creature_power
    from game.equipment import equipped_items_map
    from game.workers import busy_creature_ids
    from bio_lab.repository import get_active_creature, team_choices

    busy = busy_creature_ids(user)
    # fieldable = the active creature + the team roster the swap picker offers
    fieldable: dict[int, Creature] = {}
    active = get_active_creature(user)
    if active is not None:
        fieldable[active.id] = active
    for c in team_choices(user):
        fieldable.setdefault(c.id, c)

    def _best(creatures) -> int:
        free = [c for c in creatures if c.id not in busy]
        gear = equipped_items_map(free)   # one query for everyone's gear, not one per creature
        return max((creature_power(c, gear.get(c.id, [])) for c in free), default=0)

    best = _best(fieldable.values())
    if best == 0:
        # everything fieldable is busy (or no active/team at all) — fall back to the
        # strongest creature that isn't locked, so difficulty still tracks something real
        from game.roster_power import roster_powers

        powers = roster_powers(user)
        best = max((power for cid, power in powers.items() if cid not in busy), default=0)
    return max(20, best)


def scout_cost(creature: Creature, power: int | None = None) -> int:
    if power is None:
        power = _player_power(creature)
    return max(HUNT_SCOUT_COST_MIN, round(power * HUNT_SCOUT_COST_PER_POWER))


def hunt_coin_range(power: int, tier: str) -> tuple[int, int]:
    """Coin loot for a hunt — scales ONLY with the player creature's power (× tier),
    with the TOP of the range capped so the best hunt at ~max power yields HUNT_MAX_COIN
    gold (proportionally less at lower power). The cap never raises the minimum: it only
    trims a high roll down to the ceiling."""
    mult = HUNT_TIERS[tier]["reward_mult"]
    base = max(0, power) * HUNT_COIN_PER_POWER
    lo = round(base * mult * 0.85)
    hi = round(base * mult * 1.15)
    cap = round(HUNT_MAX_COIN * min(1.0, max(0, power) / HUNT_POWER_FOR_MAX_COIN))
    hi = min(hi, cap)
    lo = min(lo, hi)  # never let the floor exceed the (possibly capped) ceiling
    # +10% bonus applied AFTER the cap so the top of the range genuinely rises
    return (round(lo * HUNT_LOOT_BONUS), round(hi * HUNT_LOOT_BONUS))


def hunt_dna_range(player_power: int, tier: str) -> tuple[int, int]:
    mult = HUNT_TIERS[tier]["reward_mult"]
    base = max(0, player_power) * HUNT_DNA_PER_POWER
    return (round(base * mult * 0.7 * HUNT_LOOT_BONUS), round((base + 1) * mult * 1.3 * HUNT_LOOT_BONUS))


def hunt_reward_roll(power: int, tier: str, seed: int | None = None,
                     loot_mult: float = 1.0) -> tuple[int, int]:
    """A single (coins, dna) draw for one hunt win, taken from the power×tier ranges.
    Seeding with the scouted target's `seed` makes the number deterministic, so the
    scout card shows exactly what the win will pay (as long as the same fighter/power
    resolves it). `loot_mult` scales the payout (auto-hunt passes 0.5)."""
    rng = random.Random(seed)
    clo, chi = hunt_coin_range(power, tier)
    dlo, dhi = hunt_dna_range(power, tier)
    coins = round(rng.randint(clo, chi) * loot_mult)
    dna = round(rng.randint(dlo, dhi) * loot_mult)
    return coins, dna


def spawn_wild_creature(benchmark_power: int, tier: str = "normal", seed: int | None = None) -> Creature:
    """Builds an unsaved (ephemeral) Creature scaled to `benchmark_power` (the player's
    STRONGEST kaiju) and the difficulty tier, purely to reuse the combat-math functions —
    never persisted, so its id stays None. `seed` makes a scouted target reproducible AND
    keeps it fixed while the player swaps which creature fights it."""
    from game.creature import base_share_for_rating

    rng = random.Random(seed)
    cfg = HUNT_TIERS[tier]
    variance = rng.uniform(0.92, 1.08) * cfg["stat_mult"]
    target_power = max(20, round(max(20, benchmark_power) * variance))
    share = base_share_for_rating(target_power)
    return Creature(
        name=rng.choice(WILD_NAMES),
        element=rng.choice(constants.ELEMENTS),
        rarity="common",
        level=1,
        base_hp=share, base_atk=share, base_def=share, base_spd=share,
    )


# A special random encounter is EARNED by a real hunt (energy spent), not rolled on every
# «حریف بعدی»: each finished hunt has this chance to bank one encounter, and the next scout
# shows it. It used to be a 2% roll on every scout — a scout costs ~70 gold and no energy, so
# auto-clickers farmed up to 2,500 diamonds a day from the chest / crystal-cave encounters
# (2026-10-18). Encounters per day are now bounded by hunts, i.e. by energy.
ENCOUNTER_CHANCE = 0.05
_ENCOUNTER_CREDIT = "hunt_enc_credit"  # DailyActionLog action: encounters earned, not yet shown


def _grant_encounter_credit(user: User) -> None:
    from django.db.models import F

    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    row, _ = DailyActionLog.objects.get_or_create(user=user, action=_ENCOUNTER_CREDIT, day=today_str())
    DailyActionLog.objects.filter(pk=row.pk).update(count=F("count") + 1)


def _take_encounter_credit(user: User) -> bool:
    """Spend one earned encounter (atomic: two parallel scouts can't both use it)."""
    from django.db.models import F

    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    return DailyActionLog.objects.filter(
        user=user, action=_ENCOUNTER_CREDIT, day=today_str(), count__gt=0,
    ).update(count=F("count") - 1) > 0

# The encounter a player was actually SHOWN and hasn't resolved yet.
# resolve_encounter_action() pops it, so a card pays exactly once — without this, every
# repeated/forged «henc:» tap paid the reward again (no energy, no limit).
# Persisted in DailyActionLog (action «hunt_enc_show:<type>») so a bot restart / redeploy
# no longer voids an open spring/thief card that players already earned with energy.
from game.bounded import BoundedDict  # noqa: E402

_PENDING_ENCOUNTERS: dict[int, str] = BoundedDict(50_000)
_PENDING_ENC_ACTION_PREFIX = "hunt_enc_show:"
_ENCOUNTER_ACTIONS = {
    "chest": ("open", "leave"), "thief": ("fight", "leave"),
    "fork": ("crystal", "volcano"), "spring": ("drink", "leave"),
}


def _set_pending_encounter(user: User, enc_type: str) -> None:
    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    day = today_str()
    DailyActionLog.objects.filter(
        user=user, day=day, action__startswith=_PENDING_ENC_ACTION_PREFIX,
    ).delete()
    DailyActionLog.objects.update_or_create(
        user=user, day=day, action=f"{_PENDING_ENC_ACTION_PREFIX}{enc_type}",
        defaults={"count": 1},
    )
    _PENDING_ENCOUNTERS[user.id] = enc_type


def _clear_pending_encounter(user: User) -> None:
    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    DailyActionLog.objects.filter(
        user=user, day=today_str(), action__startswith=_PENDING_ENC_ACTION_PREFIX,
    ).delete()
    _PENDING_ENCOUNTERS.pop(user.id, None)


def _pop_pending_encounter(user: User, enc_type: str) -> bool:
    """True only for the encounter that was shown, and only once (memory + DB)."""
    from django.db.models import F

    from bio_lab.models import DailyActionLog
    from game.daily import today_str

    mem = _PENDING_ENCOUNTERS.pop(user.id, None)
    day = today_str()
    action = f"{_PENDING_ENC_ACTION_PREFIX}{enc_type}"
    paid = DailyActionLog.objects.filter(
        user=user, day=day, action=action, count__gt=0,
    ).update(count=F("count") - 1) > 0
    if paid:
        DailyActionLog.objects.filter(
            user=user, day=day, action__startswith=_PENDING_ENC_ACTION_PREFIX,
        ).exclude(action=action).delete()
        return True
    # Memory hit with a stale/missing DB row (pre-persist cards): still honor once.
    return mem == enc_type

ENCOUNTERS = {
    "chest": {
        "title": "🎁 صندوقچه طلسم‌شده باستانی",
        "desc": "در حین جست‌وجو در شکاف صخره‌ها، یک صندوقچه قدیمی پوشیده از رون‌های کهن پیدا کردی!",
    },
    "thief": {
        "title": "🦹 کایجوی دزد سایه‌ها",
        "desc": "یک کایجوی چابک و دزد با کیسه‌ای پر از غنایم از پشت بوته‌ها بیرون پرید!",
    },
    "fork": {
        "title": "🧭 دوراهی غار اسرارآمیز",
        "desc": "به یک دوراهی رسیدی: سمت راست «غار کریستالی» و سمت چپ «دشت آتشفشانی»!",
    },
    "spring": {
        "title": "💧 چشمه زندگی کهن",
        "desc": "چشمه‌ای با آب زلال و درخشان پیدا کردی که هاله‌ای از انرژی پاک ازش متصاعد می‌شه.",
    },
}


# The benchmark a scouted wild was sized against, remembered by (user, seed). It used to be
# recomputed whenever the card was rebuilt, and the benchmark depends on which creatures
# are fieldable — so swapping the active creature could change the wild's power under the
# player («حریف عوض شد»). The bot is one process, so this in-memory memo covers its cards;
# the Mini App carries the benchmark inside its signed card instead. A miss (bot restart)
# falls back to recomputing it.
_BENCH_MEMO: dict[tuple[int, int], int] = {}
_BENCH_MEMO_MAX = 20_000


def _remember_bench(user_id: int, seed: int, bench: int) -> None:
    if len(_BENCH_MEMO) >= _BENCH_MEMO_MAX:
        for key in list(_BENCH_MEMO)[: _BENCH_MEMO_MAX // 4]:   # drop the oldest quarter
            _BENCH_MEMO.pop(key, None)
    _BENCH_MEMO[(user_id, int(seed))] = int(bench)


def bench_for(user: User, seed: int | None, bench: int | None = None) -> int:
    """The benchmark of the card (user, seed): the given one, the remembered one, or —
    for an unknown card — the current benchmark."""
    if bench:
        return int(bench)
    if seed is not None:
        known = _BENCH_MEMO.get((user.id, int(seed)))
        if known:
            return known
    return hunt_benchmark_power(user)


def scout_one(user: User, player_creature: Creature, benchmark_power: int | None = None) -> dict:
    """A single previewable opponent — the player searches again ("بعدی") until they
    like what they see. Carries the seed so resolve_hunt rebuilds the exact opponent. The
    wild is sized to the player's STRONGEST kaiju, so it stays the same if they switch
    creatures to fight it."""
    from game import story
    from game.creature import creature_power

    first = story.on_first_hunt(user)
    # an encounter only if a real hunt earned one (see ENCOUNTER_CHANCE)
    if not first and _take_encounter_credit(user):
        enc_type = random.choice(list(ENCOUNTERS.keys()))
        _set_pending_encounter(user, enc_type)
        return {
            "is_encounter": True,
            "enc_type": enc_type,
            "title": ENCOUNTERS[enc_type]["title"],
            "desc": ENCOUNTERS[enc_type]["desc"],
            "tier": "normal",
            "seed": random.randrange(1_000_000),
            "name": ENCOUNTERS[enc_type]["title"],
            "element": "neutral",
            "power": 0,
            "reward_mult": 1.0,
        }

    _clear_pending_encounter(user)  # a fresh scout replaces any open encounter
    tier = random.choice(list(HUNT_TIERS))
    seed = random.randrange(1_000_000)
    bench = benchmark_power if benchmark_power is not None else hunt_benchmark_power(user)
    if first:   # the lesson is a fight the newcomer wins: the easy size, of an element theirs beats
        tier = "weak"
    wild = spawn_wild_creature(bench, tier, seed)
    for _ in range(40 if first else 0):
        if wild.element in constants.ELEMENT_STRONG_AGAINST.get(player_creature.element, ()):
            break
        seed = random.randrange(1_000_000)
        wild = spawn_wild_creature(bench, tier, seed)
    _remember_bench(user.id, seed, bench)
    return {
        "is_encounter": False,
        "tier": tier,
        "seed": seed,
        "bench": bench,
        "name": wild.name,
        "element": wild.element,
        # canonical power metric (same as profile/arena), so «قدرت حریف» is comparable
        # to the player's own shown power — not a different, smaller stat-sum.
        "power": creature_power(wild),
        "reward_mult": HUNT_TIERS[tier]["reward_mult"],
    }


def rebuild_target(user: User, tier: str, seed: int, bench: int | None = None) -> dict:
    """Rebuild the EXACT same scouted opponent from its (tier, seed) — used when the
    player swaps which creature fights it, so the target stays identical."""
    from game.creature import creature_power

    bench = bench_for(user, seed, bench)
    wild = spawn_wild_creature(bench, tier, seed)
    return {
        "tier": tier, "seed": seed, "bench": bench, "name": wild.name, "element": wild.element,
        "power": creature_power(wild), "reward_mult": HUNT_TIERS[tier]["reward_mult"],
    }


def estimated_reward(tier: str, power: int = 0) -> tuple[int, int]:
    """(min_coins, max_coins) shown while scouting — scales with the creature's power."""
    return hunt_coin_range(power, tier)


# 0.625 × the (re-based) normal reward 0.8 = the same 0.5 of the OLD normal hunt, so
# auto-hunt income is unchanged by the tier re-base above
AUTO_HUNT_LOOT_MULT = 0.625
WIN_CHANCE_EXP = 14  # mirrors bot.handlers.private._WIN_CHANCE_EXP for the fast auto-hunt
# Auto-hunt is a hands-off convenience, not a real duel — the player can't pick the
# right element per target like they do in a manual hunt, so raw power-ratio odds felt
# unfair ("باخت‌های غیرمنطقی"). We GUARANTEE a win floor of AUTO_HUNT_WIN_FLOOR of the
# batch (rounded down) and roll the remaining hunts at the power-ratio odds, which climb
# to ~1.0 for a strong kaiju. So a batch of N auto-hunts wins between floor(N×0.60) and N
# (e.g. 50 hunts → 30–50 wins), and a stronger kaiju lands nearer the top — no unlucky
# batch ever drops below 60%.
AUTO_HUNT_WIN_FLOOR = 0.60


def resolve_auto_hunt(user: User, creature: Creature, hunts: int,
                      loot_mult: float | None = None) -> dict:
    """INSTANT statistical resolution of `hunts` normal-tier hunts — no per-hunt combat
    simulation (that made a 50-hunt batch crawl). Each hunt independently wins with the
    calibrated power-ratio probability (targets have random elements → treated as neutral)
    and rolls half loot on a win (plus subscription bonus if active). Applies aggregated
    gold/دی‌ان‌ای/XP/lab in one shot and returns the totals. Caller handles energy + mission counting."""
    from game.ledger import record_gain
    from game.subscription import get_subscription_tier

    sub_tier = get_subscription_tier(user)
    if sub_tier == "gold":
        sub_bonus_pct = 50
        sub_name = "طلایی"
    elif sub_tier == "silver":
        sub_bonus_pct = 25
        sub_name = "نقره‌ای"
    else:
        sub_bonus_pct = 0
        sub_name = None

    if loot_mult is None:
        if sub_bonus_pct == 50:
            loot_mult = AUTO_HUNT_LOOT_MULT * 1.50
        elif sub_bonus_pct == 25:
            loot_mult = AUTO_HUNT_LOOT_MULT * 1.25
        else:
            loot_mult = AUTO_HUNT_LOOT_MULT

    hunts = max(0, int(hunts))
    benchmark = hunt_benchmark_power(user)
    player_power = _player_power(creature)
    target_power = max(20, round(benchmark * HUNT_TIERS["normal"]["stat_mult"]))
    ratio = max(1, player_power) / max(1, target_power)
    rk = ratio ** WIN_CHANCE_EXP
    p = max(0.0, min(1.0, rk / (1 + rk)))  # raw power-ratio odds for the non-guaranteed hunts

    # guarantee the win floor, then roll the rest at the power-ratio odds
    guaranteed = int(hunts * AUTO_HUNT_WIN_FLOOR)
    wins = guaranteed
    for _ in range(hunts - guaranteed):
        if random.random() < p:
            wins += 1
    losses = hunts - wins

    base_coins = base_dna = 0
    coins = dna = 0
    for _ in range(wins):
        raw_c = random.randint(*hunt_coin_range(player_power, "normal"))
        raw_d = random.randint(*hunt_dna_range(player_power, "normal"))

        bc = round(raw_c * AUTO_HUNT_LOOT_MULT)
        bd = round(raw_d * AUTO_HUNT_LOOT_MULT)
        base_coins += bc
        base_dna += bd

        if sub_bonus_pct == 50:
            c = round(bc * 1.50)
            d = round(bd * 1.50)
        elif sub_bonus_pct == 25:
            c = round(bc * 1.25)
            d = round(bd * 1.25)
        else:
            c = bc
            d = bd

        coins += c
        dna += d

    xp = wins * HUNT_XP_WIN + losses * HUNT_XP_LOSE

    user.coins += coins
    user.dna_fragments += dna
    user.save(update_fields=["coins", "dna_fragments"])
    if coins or dna:
        record_gain(user, "hunt", coins=coins, dna=dna)
    levels = add_xp(creature, xp)
    creature.save()

    # lab / battle-pass / war points aggregated (mirrors lab.award per hunt, but instant)
    lab_xp = wins * lab.LAB_XP_AWARDS["hunt_win"] + losses * lab.LAB_XP_AWARDS["hunt_loss"]
    lab_up = lab.add_lab_xp(user, lab_xp)
    try:
        from game import battlepass

        battlepass.award(user, lab_xp)
    except Exception:  # pragma: no cover - pass points are non-critical
        pass
    try:
        from game import alliance

        alliance.add_war_points(user, lab_xp)
    except Exception:  # pragma: no cover
        pass

    return {
        "hunts": hunts, "wins": wins, "losses": losses,
        "coins": coins, "dna": dna, "xp": xp, "levels": levels, "lab_up": bool(lab_up),
        "base_coins": base_coins, "base_dna": base_dna,
        "bonus_coins": max(0, coins - base_coins), "bonus_dna": max(0, dna - base_dna),
        "sub_tier": sub_tier, "sub_name": sub_name, "sub_bonus_pct": sub_bonus_pct,
    }


def resolve_hunt(user: User, player_creature: Creature, tier: str = "normal",
                 seed: int | None = None, loot_mult: float = 1.0, bench: int | None = None) -> dict:
    """Plays out one solo PvE encounter and applies rewards. Caller handles energy. The
    wild is sized to the player's STRONGEST kaiju (fixed by the seed), so whichever
    creature they bring fights the SAME opponent — switching to the right element is the
    strategy, not a way to shrink the target. `loot_mult` scales the gold/دی‌ان‌ای payout —
    auto-hunt passes AUTO_HUNT_LOOT_MULT (0.5) so it earns half of a manual hunt."""
    # apply the owner's 🔬 research combat buffs to the player's kaiju for this fight
    from game import research

    from game import events

    loot_mult = loot_mult * events.hunt_loot_mult(player_creature.element)  # «هفته‌ی عنصر»
    from game import alliance_boosts

    loot_mult = loot_mult * alliance_boosts.mult(user, "loot")  # بوست اتحاد «غنیمت»
    from game import alchemy_buffs

    loot_mult = loot_mult * alchemy_buffs.mult(user, "hunt_loot")
    research.attach_research(user, player_creature)
    wild = spawn_wild_creature(bench_for(user, seed, bench), tier, seed)   # the same wild the card showed
    fight = resolve_battle(player_creature, wild)      # = resolve_duel, plus the sides for the app's scene
    winner, log_text = fight["winner"], fight["compact"]
    won = winner is player_creature
    reward_mult = HUNT_TIERS[tier]["reward_mult"]
    power = _player_power(player_creature)

    if won:
        # seed-based so the scout card's shown number equals the actual payout
        coins, dna = hunt_reward_roll(power, tier, seed, loot_mult)
        from game import relics  # «بت طلایی» / «شیشه‌ی ژن» (dungeon relics)

        coins = round(coins * relics.mult(user, "golden_idol"))
        dna = round(dna * relics.mult(user, "dna_vial"))
        from game import serums  # «سرم ردیاب»: spent by this won hunt

        tracker = serums.take(user, "tracker")
        coins, dna = round(coins * tracker), round(dna * tracker)
        xp_gain = round(HUNT_XP_WIN * reward_mult)
    else:
        coins = 0
        dna = 0
        xp_gain = HUNT_XP_LOSE

    user.coins += coins
    user.dna_fragments += dna
    user.save(update_fields=["coins", "dna_fragments"])
    if coins or dna:
        from game.ledger import record_gain

        record_gain(user, "hunt", coins=coins, dna=dna)
    levels = add_xp(player_creature, xp_gain)
    player_creature.save()
    lab_up = lab.award(user, "hunt_win" if won else "hunt_loss")
    # a finished hunt may earn a special encounter — shown on the next «حریف بعدی»
    encounter_found = random.random() < ENCOUNTER_CHANCE
    if encounter_found:
        _grant_encounter_credit(user)

    return {
        "won": won,
        "lab_up": lab_up,
        "encounter_found": encounter_found,
        "log_text": log_text,
        "fight": fight_summary(fight),
        "wild_name": wild.name,
        "tier": tier,
        "coins": coins,
        "dna": dna,
        "xp": xp_gain,
        "levels": levels,
    }


@transaction.atomic
def resolve_encounter_action(user: User, player_creature: Creature, enc_type: str, action: str) -> dict:
    """Resolve an action on a special random hunt encounter. Pays only for the encounter
    the player was actually shown, and only once (see _PENDING_ENCOUNTERS)."""
    from game.ledger import record_gain
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    if action not in _ENCOUNTER_ACTIONS.get(enc_type, ()):
        raise GameError("این رویداد دیگه معتبر نیست. دوباره شکار رو بزن.")
    # Lock first so two parallel taps can't both pass the pending check.
    user = User.objects.select_for_update().get(id=user.id)
    if not _pop_pending_encounter(user, enc_type):
        raise GameError("این رویداد قبلاً استفاده شده یا منقضی شده. دوباره شکار رو بزن.")

    if player_creature:
        power = max(50, creature_power(player_creature, get_equipped_items(player_creature)))   # the card's power
    else:
        power = 100

    base_coin = max(1500, round(power * 4.2))
    base_dna = max(50, round(power * 0.20))

    xp_gain = max(30, round(power * 0.04))
    coins = 0
    dna = 0
    diamonds = 0
    energy_gain = 0
    msg = ""

    if enc_type == "chest":
        if action == "open":
            if random.random() < 0.65:
                diamonds = random.randint(3, 7)
                coins = round(base_coin * random.uniform(0.8, 1.1))
                dna = round(base_dna * random.uniform(0.7, 1.1))
                msg = f"🎉 <b>قفل صندوقچه باستانی شکست!</b> غنائمی معادل ۱۰ شکار کامل شامل <b>{coins:,} طلا</b>، <b>{dna} دی‌ان‌ای</b> و <b>{diamonds} الماس</b> کشف شد!"
            else:
                loss = max(0, min(round(base_coin * 0.25), user.coins))
                user.coins -= loss
                user.save(update_fields=["coins"])
                msg = f"💥 <b>تله انفجاری!</b> گاز سمی از صندوقچه خارج شد و در حین عقب‌نشینی <b>{loss:,} طلا</b> از دست دادی!"
                return {"success": False, "msg": msg, "coins": -loss, "dna": 0, "diamonds": 0, "energy": 0}
        else:
            msg = "🏃 با احتیاط از کنار صندوقچه گذشتی و مسیرت رو ادامه دادی."
            return {"success": True, "msg": msg, "coins": 0, "dna": 0, "diamonds": 0, "energy": 0}

    elif enc_type == "thief":
        if action == "fight":
            coins = round(base_coin * random.uniform(0.9, 1.15))
            dna = round(base_dna * random.uniform(0.8, 1.2))
            xp_gain = max(50, round(power * 0.06))
            msg = f"⚔️ <b>کایجوی دزد شکست خورد!</b> کیسه غنائم سنگینش (معادل ۱۰ شکار) شامل <b>{coins:,} طلا</b> و <b>{dna} دی‌ان‌ای</b> به دست تو افتاد!"
        else:
            msg = "🏃 از کایجوی دزد فاصله گرفتی و گذاشتی در تاریکی فرار کنه."
            return {"success": True, "msg": msg, "coins": 0, "dna": 0, "diamonds": 0, "energy": 0}

    elif enc_type == "fork":
        if action == "crystal":
            coins = round(base_coin * random.uniform(0.7, 0.95))
            dna = round(base_dna * random.uniform(1.0, 1.5))
            diamonds = random.randint(2, 5)
            msg = f"💎 <b>غار کریستالی:</b> در اعماق غار درخشان، <b>{coins:,} طلا</b>، <b>{dna} دی‌ان‌ای</b> و <b>{diamonds} الماس</b> استخراج کردی!"
        else:
            coins = round(base_coin * random.uniform(1.0, 1.3))
            dna = round(base_dna * random.uniform(0.5, 0.8))
            msg = f"🌋 <b>دشت آتشفشانی:</b> از میان سنگ‌های مذاب عبور کردی و <b>{coins:,} طلای باستانی</b> پیدا کردی!"

    elif enc_type == "spring":
        if action == "drink":
            energy_gain = 12  # ×0.6 with the 30-point bar (was 20 of 50)
            xp_gain = max(50, round(power * 0.08))
            from game.energy import get_max_energy, sync_energy
            sync_energy(user)
            user.energy = min(get_max_energy(user), user.energy + energy_gain)
            user.save(update_fields=["energy", "energy_updated_at"])
            from game.daily import record_action

            record_action(user, "energy_spring")   # read by game/report.find_suspicious_activity
            msg = f"✨ <b>نوشیدن از چشمه حیات:</b> جان و روان کایجوت تازه شد! <b>+{energy_gain} انرژی فوری</b> و <b>+{xp_gain} XP</b> دریافت کردی!"
        else:
            msg = "🏃 از کنار چشمه آرام گذشتی."
            return {"success": True, "msg": msg, "coins": 0, "dna": 0, "diamonds": 0, "energy": 0}

    if coins > 0:
        user.coins += coins
    if dna > 0:
        user.dna_fragments += dna
    if diamonds > 0:
        user.diamonds += diamonds
    user.save(update_fields=["coins", "dna_fragments", "diamonds"])

    if coins > 0 or dna > 0 or diamonds > 0:
        record_gain(user, "hunt_encounter", coins=coins, dna=dna, diamonds=diamonds)

    if xp_gain > 0 and player_creature:
        add_xp(player_creature, xp_gain)
        player_creature.save()

    return {
        "success": True,
        "msg": msg,
        "coins": coins,
        "dna": dna,
        "diamonds": diamonds,
        "energy": energy_gain,
        "xp": xp_gain,
    }


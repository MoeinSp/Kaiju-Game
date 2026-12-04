import random
from dataclasses import dataclass

from bio_lab.models import Creature
from bio_lab.repository import creature_name
from game import constants, dividers
from game.creature import battle_stats, combat_rating, creature_power
from game.emoji import get_emoji
from game.equipment import get_equipped_items

MAX_ROUNDS = 12
CRIT_MULTIPLIER = 1.5
# Real, per-fight variance. Combat used to be fully deterministic (a fixed per-matchup
# seed + a ±3% wobble) so a given pairing ALWAYS resolved the same way — which made the
# shown win-% a lie: the fight was already decided, yet the player saw "65%". Now every
# fight rolls fresh, so the stronger side USUALLY wins (you can analyse and decide) but
# a close matchup genuinely can go either way, and a rematch can flip. The spread is
# tuned (see win_chance_pct's calibration) so a clear power lead is ~90% and parity is
# ~50%, never a guaranteed 0/100.
DMG_VARIANCE = (0.85, 1.15)

# Per-fight "form": once per duel each fighter rolls an overall offensive multiplier in
# [1-FORM_SWING, 1+FORM_SWING]. This is what turns the fight from a near-step-function
# (where any power edge is decisive, because atk+def+hp+spd all compound) into a smooth,
# analysable curve: a fighter can have a good or bad day. The swing width is tuned so
# parity ≈ 50/50 and a large power lead ≈ 90% — see win_chance_pct, which is calibrated
# to the win-rate this produces.
FORM_SWING = 0.38


@dataclass
class Fighter:
    creature: Creature
    stats: dict[str, float]
    hp: float
    dmg_dealt: float = 0.0
    crits: int = 0
    form: float = 1.0
    perks: dict | None = None  # key → level
    is_boss: bool = False
    phoenix_used: bool = False
    stunned: bool = False
    stun_guard: bool = False  # just lost a turn to a stun: can't be stunned again before acting
    undying_dr_rounds: int = 0
    bleed_ticks: list | None = None  # [(dmg, rounds_left), ...]
    items: list | None = None  # the worn gear, so the verdict uses creature_power like the cards
    dmg_taken_mult: float = 1.0  # a mode's passive (campaign element traits); 1.0 = none


def build_fighter(creature: Creature, items: list | None = None, *, is_boss: bool = False) -> Fighter:
    """THE fighter every mode builds (duel, campaign 3v3, live battle, raid): battle_stats
    (scaled to the card's power) + the worn gear's perks. `items` = pre-fetched gear; None
    fetches it (sync code only). Wild / unsaved creatures carry no gear."""
    from game.perks import aggregate_creature_perks, perk_value

    if items is None:
        items = get_equipped_items(creature) if getattr(creature, "pk", None) else []
    stats = battle_stats(creature, items)
    perks = aggregate_creature_perks(items)
    # agility: permanent SPD%
    if "agility" in perks:
        stats["spd"] = round(stats["spd"] * (1 + perk_value("agility", perks["agility"])))
    # venom: poison multiplier
    if "venom" in perks and stats.get("poison", 0) > 0:
        stats["poison"] = round(stats["poison"] * perk_value("venom", perks["venom"]))
    # thunder («صاعقه») acts first: handled in the turn order, never as fake SPD — SPD feeds
    # combat_rating, and +10,000 of it used to push the fighter straight to its power ceiling
    f = Fighter(creature, stats, 0, perks=perks, is_boss=is_boss, bleed_ticks=[], items=items)
    f.hp = f.stats["hp"]
    f.form = 1.0
    return f


_build_fighter = build_fighter  # old private name


def strike(attacker: Fighter, defender: Fighter, rng: random.Random) -> dict:
    """One hit with every equipment power (dodge, crit edge, reflect, bleed, execute, stun,
    double strike, phoenix…), for modes that write their own log line. Returns
    {dmg: landed on the defender (incl. poison / extra hits), back: reflected onto the
    attacker, crit, events: [perk event lines]}; dmg == 0 and no events → a dodge."""
    dealt, back, crits = attacker.dmg_dealt, defender.dmg_dealt, attacker.crits
    events: list[str] = []
    _attack(attacker, defender, events, rng, major_only=True)
    return {"dmg": round(attacker.dmg_dealt - dealt), "back": round(defender.dmg_dealt - back),
            "crit": attacker.crits > crits, "events": events}


def tick_bleed(source: Fighter, target: Fighter) -> int:
    """Apply `source`'s pending bleed ticks to `target`; returns the damage dealt."""
    before = source.dmg_dealt
    _tick_bleed(source, target, [])
    return round(source.dmg_dealt - before)


def _simulate(creature_a: Creature, creature_b: Creature, *, seed: int | None = None, deterministic: bool = False,
              power_a: int | None = None, power_b: int | None = None,
              boss_b: bool = False) -> tuple[Fighter, Fighter, Fighter, int, list[str]]:
    """Play out one duel. Returns (fa, fb, winner, rounds, blow_by_blow).
    Single source of truth so every result view (compact, detailed, structured) is the
    same fight rather than three copies of the loop that could drift apart.
    `boss_b=True` marks creature_b as a boss (execute/stun/berserk_exec disabled)."""
    rng = random.Random(seed) if seed is not None else random.Random()
    # wild / unsaved creatures (hunt targets, tower guardians) carry no gear
    fa = _build_fighter(creature_a, is_boss=False)
    fb = _build_fighter(creature_b, is_boss=boss_b or getattr(creature_b, "_is_boss", False))

    blow_by_blow: list[str] = []
    round_num = 0
    while fa.hp > 0 and fb.hp > 0 and round_num < MAX_ROUNDS:
        round_num += 1
        if round_num > 1:
            blow_by_blow.append("")
        blow_by_blow.append(f"<b>راند {round_num}</b>")
        _tick_bleed(fa, fb, blow_by_blow)
        _tick_bleed(fb, fa, blow_by_blow)
        # faster attacks first; the tiny seeded tiebreak is deterministic
        order = sorted([fa, fb], key=lambda f: (bool(_perk_lvl(f, "thunder")), f.stats["spd"], rng.random()),
                       reverse=True)
        for attacker, defender in ((order[0], order[1]), (order[1], order[0])):
            if attacker.hp <= 0 or defender.hp <= 0:
                continue
            if attacker.stunned:
                attacker.stunned = False
                attacker.stun_guard = True
                blow_by_blow.append(f"💫 {creature_name(attacker.creature)} گیج شده — نوبت از دست رفت!")
                continue
            _attack(attacker, defender, blow_by_blow, rng, major_only=False)
            attacker.stun_guard = False
            if attacker.undying_dr_rounds > 0:
                attacker.undying_dr_rounds -= 1

    winner = _decide_winner(fa, fb)
    # THE RULE (constants.duel_attacker_wins): the outcome is DETERMINISTIC — the side
    # with the higher effective power wins, where the element-advantaged side counts
    # ×1.20; a tie goes to the attacker (creature_a). Powers are the same numbers the
    # cards show (creature_power: clamped at MAX_KAIJU_POWER), or the explicit
    # power_a/power_b a caller displayed (bots, tower guardians). The simulated exchange
    # above is cosmetic; we make its HP report agree with the decided winner, so a
    # «می‌بری» card can never be followed by a loss.
    # exactly creature_power — the number on the cards (black form, gear ceiling, perks). fa.stats
    # carries combat-only perk tweaks (agility, venom) and must not decide the verdict
    pa = power_a if power_a is not None else creature_power(creature_a, fa.items)
    pb = power_b if power_b is not None else creature_power(creature_b, fb.items)
    intended = fa if constants.duel_attacker_wins(pa, creature_a.element, pb, creature_b.element) else fb
    loser = fb if intended is fa else fa
    if winner is not intended:
        winner = intended
    if loser.hp > 0:
        loser.hp = 0
    if intended.hp <= 0:
        intended.hp = max(1, round(intended.stats["hp"] * 0.15))
    return fa, fb, winner, round_num, blow_by_blow


def _side(f: Fighter) -> dict:
    return {
        "name": creature_name(f.creature), "element": f.creature.element,
        "hp": max(0, round(f.hp)), "max_hp": max(1, round(f.stats["hp"])), "crits": f.crits,
    }


def _hp_compact(side: dict) -> str:
    """Compact end-of-fight health for one fighter: icon + name + bar + percent."""
    hp, maxhp = side["hp"], side["max_hp"]
    icon = "💀" if hp <= 0 else "❤️"
    pct = round(100 * max(hp, 0) / max(1, maxhp))
    bar = constants.render_bar(hp, maxhp, width=10)
    return f"{icon} <b>{side['name']}</b>\n      <code>{bar}</code> {pct}%"


def battle_report(sa: dict, sb: dict, winner_name: str, rounds: int, mult: float,
                  *, victor_line: str | None = None, reward_block: str | None = None) -> str:
    """The unified end-of-battle text, shared by every mode (hunt, group boss, PvP,
    arena) so they all read identically. `victor_line` adds a «پیروز میدان» mention
    for player-vs-player fights; `reward_block` is inserted just before the element
    cycle so loot always sits in the same place. Attacker is `sa`, defender is `sb`.

    Without a reward block the report is embedded in a screen that draws its own two
    «6-2» divider lines, so it only uses blank lines (two lines per message at most)."""
    div = dividers.line() if reward_block else ""
    a_lbl = constants.element_label(sa["element"])
    b_lbl = constants.element_label(sb["element"])
    if mult > 1:
        match = f"⚖️ برتری عنصر با <b>{sa['name']}</b>\n      20% قدرت بیشتر"
    elif mult < 1:
        match = f"⚖️ برتری عنصر با <b>{sb['name']}</b>\n      20% قدرت بیشتر"
    else:
        match = "⚖️ عنصرها خنثی · بدون برتری"
    lines = [
        f"🗡 مهاجم: <b>{sa['name']}</b> · {a_lbl}",
        f"🛡 مدافع: <b>{sb['name']}</b> · {b_lbl}",
        match,
        div,
        _hp_compact(sa),
        _hp_compact(sb),
        "",
        f"{get_emoji('trophy')} فاتح نبرد: <b>{winner_name}</b> · در {rounds} راند",
    ]
    if victor_line:
        lines.append(f"👑 پیروز میدان: {victor_line} 🎉")
    if reward_block:
        lines += [div, reward_block]
    return "\n".join(lines)


def _detail_text(fa: Fighter, fb: Fighter, winner: Fighter, rounds: int, blow_by_blow: list[str]) -> str:
    div = dividers.line()
    a_emoji = get_emoji(constants.ELEMENT_EMOJI_KEYS[fa.creature.element])
    b_emoji = get_emoji(constants.ELEMENT_EMOJI_KEYS[fb.creature.element])
    return "\n".join([
        "🔍 <b>گزارش نبرد</b>",
        f"🗡 {creature_name(fa.creature)} {a_emoji}  ⚔️  {creature_name(fb.creature)} {b_emoji} 🛡",
        div,
        "\n".join(blow_by_blow),
        div,
        f"{get_emoji('trophy')} برنده: <b>{creature_name(winner.creature)}</b> · در {rounds} راند",
    ])


def resolve_battle(creature_a: Creature, creature_b: Creature, *, seed: int | None = None, deterministic: bool = False,
                   power_a: int | None = None, power_b: int | None = None,
                   boss_b: bool = False) -> dict:
    """Rich core result for callers that want to slot rewards into the shared report
    themselves: structured sides, winner, round count, element multiplier, and the
    ready-made compact / detail strings. Attacker is `creature_a`.
    `boss_b=True` disables execute/stun/berserk_exec against creature_b."""
    fa, fb, winner, rounds, blow = _simulate(
        creature_a, creature_b, seed=seed, deterministic=deterministic,
        power_a=power_a, power_b=power_b, boss_b=boss_b,
    )
    sa, sb = _side(fa), _side(fb)
    mult = constants.element_multiplier(fa.creature.element, fb.creature.element)
    return {
        "winner": winner.creature, "winner_name": creature_name(winner.creature),
        "rounds": rounds, "mult": mult, "a": sa, "b": sb,
        "compact": battle_report(sa, sb, creature_name(winner.creature), rounds, mult),
        "detail": _detail_text(fa, fb, winner, rounds, blow),
    }


def fight_summary(r: dict) -> dict:
    """What a front end needs to replay a resolve_battle() result as a short scene: rounds,
    each side's health left (percent), crits, and the element edge for the attacker.
    Attacker first. JSON-safe."""
    sides = [r["a"], r["b"]]
    return {
        "rounds": r["rounds"], "mult": r["mult"],
        "hp": [round(100 * max(0, s["hp"]) / max(1, s["max_hp"])) for s in sides],
        "max_hp": [s["max_hp"] for s in sides], "crits": [s["crits"] for s in sides],
    }


def resolve_duel(creature_a: Creature, creature_b: Creature, *, seed: int | None = None, deterministic: bool = False,
                 power_a: int | None = None, power_b: int | None = None,
                 boss_b: bool = False) -> tuple[Creature, str]:
    """Simulates a duel, returning (winner, compact_log). For the full blow-by-blow
    too, call resolve_duel_detailed()."""
    r = resolve_battle(
        creature_a, creature_b, seed=seed, deterministic=deterministic,
        power_a=power_a, power_b=power_b, boss_b=boss_b,
    )
    return r["winner"], r["compact"]


def resolve_duel_detailed(creature_a: Creature, creature_b: Creature, *, seed: int | None = None, deterministic: bool = False,
                          boss_b: bool = False) -> tuple[Creature, str, str]:
    """Like resolve_duel but also returns a detailed blow-by-blow log (one line per
    hit) for the optional «جزییات حمله» view."""
    r = resolve_battle(creature_a, creature_b, seed=seed, deterministic=deterministic, boss_b=boss_b)
    return r["winner"], r["compact"], r["detail"]


def resolve_duel_report(creature_a: Creature, creature_b: Creature, *, boss_b: bool = False) -> dict:
    """Structured result for rich battle cards — winner, round count, and each side's
    final/max HP + element + crits. Rolls fresh like resolve_duel (probabilistic), so
    it's one independent play-out of the matchup, not a fixed outcome."""
    fa, fb, winner, rounds, _blow = _simulate(creature_a, creature_b, boss_b=boss_b)
    return {
        "winner": winner.creature, "rounds": rounds,
        "a": _side(fa), "b": _side(fb),
        "mult": constants.element_multiplier(fa.creature.element, fb.creature.element),
    }


def _perk_lvl(f: Fighter, key: str) -> int:
    return int((f.perks or {}).get(key, 0) or 0)


def _tick_bleed(source: Fighter, target: Fighter, detail: list[str]) -> None:
    if not source.bleed_ticks:
        return
    left = []
    for dmg, rounds in source.bleed_ticks:
        if target.hp <= 0:
            left.append((dmg, rounds))
            continue
        target.hp -= dmg
        source.dmg_dealt += dmg
        detail.append(f"      🩸 خونریزی <b>{dmg:,}</b>")
        if rounds > 1:
            left.append((dmg, rounds - 1))
    source.bleed_ticks = left


def _try_revive(f: Fighter, detail: list[str], *, major: bool = True) -> bool:
    """Phoenix / undying — once per fight. Returns True if revived."""
    from game.perks import perk_value

    if f.phoenix_used or f.hp > 0:
        return False
    # undying beats phoenix if both present
    if _perk_lvl(f, "undying"):
        f.hp = max(1, round(f.stats["hp"] * 0.30))
        f.phoenix_used = True
        f.undying_dr_rounds = 3
        if major:
            detail.append(f"🧬 نامیرا فعال شد! ({creature_name(f.creature)})")
        return True
    lvl = _perk_lvl(f, "phoenix")
    if lvl:
        f.hp = max(1, round(f.stats["hp"] * perk_value("phoenix", lvl)))
        f.phoenix_used = True
        if major:
            detail.append(f"🔥 ققنوس فعال شد! ({creature_name(f.creature)})")
        return True
    return False


def _defense_mods(defender: Fighter) -> tuple[float, float, float]:
    """(damage_reduction, dodge_chance, reflect_frac) after caps."""
    from game.perks import perk_value

    dr = 0.0
    dodge = 0.0
    reflect = 0.0
    if _perk_lvl(defender, "stone_skin"):
        dr += perk_value("stone_skin", _perk_lvl(defender, "stone_skin"))
    if defender.undying_dr_rounds > 0:
        dr += 0.20
    if _perk_lvl(defender, "dodge"):
        dodge += perk_value("dodge", _perk_lvl(defender, "dodge"))
    if _perk_lvl(defender, "mirror_shade"):
        dodge = max(dodge, 0.10)
    if _perk_lvl(defender, "reflect"):
        reflect += perk_value("reflect", _perk_lvl(defender, "reflect"))
    if _perk_lvl(defender, "thorn_venom"):
        reflect = max(reflect, 0.20)
    dr = min(dr, constants.EQUIP_PERK_CAP_DR)
    dodge = min(dodge, constants.EQUIP_PERK_CAP_DODGE)
    reflect = min(reflect, constants.EQUIP_PERK_CAP_REFLECT)
    return dr, dodge, reflect


def _attack(
    attacker: Fighter, defender: Fighter, detail: list[str], rng: random.Random,
    *, major_only: bool = False, force_crit: bool = False, is_extra: bool = False,
) -> None:
    """Resolves one hit. All randomness comes from the seeded `rng`.
    `major_only` keeps the log to phoenix/execute/stun only (compact reports)."""
    from game.perks import perk_value

    mult = constants.element_multiplier(attacker.creature.element, defender.creature.element)
    atk = attacker.stats["atk"] * attacker.form
    # rage / berserk: under 30% HP
    if attacker.hp / max(1.0, attacker.stats["hp"]) < 0.30:
        if _perk_lvl(attacker, "rage"):
            atk *= 1 + perk_value("rage", _perk_lvl(attacker, "rage"))
    base = max(1.0, atk - defender.stats["def"] * 0.5)

    dr, dodge_chance, reflect_frac = _defense_mods(defender)
    if dodge_chance and rng.random() < dodge_chance:
        if not major_only:
            detail.append(f"🛡 {creature_name(defender.creature)} جاخالی داد!")
        if _perk_lvl(defender, "mirror_shade"):
            # full reflect of the would-be hit
            mirror = round(base * mult * rng.uniform(*DMG_VARIANCE))
            attacker.hp -= mirror
            defender.dmg_dealt += mirror
            if not major_only:
                detail.append(f"      🪞 سایه‌ی آینه <b>{mirror:,}</b>")
            if attacker.hp <= 0:
                _try_revive(attacker, detail, major=True)
        return

    is_crit = force_crit or rng.random() < attacker.stats["crit_rate"]
    crit_mult = CRIT_MULTIPLIER
    if is_crit and _perk_lvl(attacker, "sharpness"):
        crit_mult *= 1 + perk_value("sharpness", _perk_lvl(attacker, "sharpness"))
    dmg = round(base * mult * rng.uniform(*DMG_VARIANCE) * (crit_mult if is_crit else 1.0))
    dmg = max(1, round(dmg * (1.0 - dr) * defender.dmg_taken_mult))

    defender.hp -= dmg
    attacker.dmg_dealt += dmg
    if is_crit:
        attacker.crits += 1

    tags = ["بحرانی"] if is_crit else []
    if mult > 1:
        tags.append("بسیار مؤثر")
    elif mult < 1:
        tags.append("کم‌اثر")
    hit = f"{'💥' if is_crit else '⚔️'} <b>{dmg:,}</b> آسیب" + "".join(f" · {t}" for t in tags)

    extra = []
    if attacker.stats["lifesteal"] > 0:
        healed = round(dmg * attacker.stats["lifesteal"])
        if healed > 0:
            attacker.hp = min(attacker.stats["hp"], attacker.hp + healed)
            extra.append(f"{get_emoji('lifesteal')} {healed:,} مکش جون")

    if attacker.stats["poison"] > 0 and defender.hp > 0:
        poison_dmg = attacker.stats["poison"]
        defender.hp -= poison_dmg
        attacker.dmg_dealt += poison_dmg
        extra.append(f"{get_emoji('poison')} {poison_dmg:,} سم")

    if reflect_frac > 0 and dmg > 0:
        reflected = round(dmg * reflect_frac)
        attacker.hp -= reflected
        defender.dmg_dealt += reflected
        if not major_only:
            extra.append(f"🪞 بازتاب {reflected:,}")
        if _perk_lvl(defender, "thorn_venom") and attacker.hp > 0:
            thorn = max(1, round(reflected * 0.25))
            attacker.hp -= thorn
            if not major_only:
                extra.append(f"☠️ خار سمی {thorn:,}")

    if _perk_lvl(attacker, "bleed") and dmg > 0 and defender.hp > 0:
        tick = max(1, round(dmg * perk_value("bleed", _perk_lvl(attacker, "bleed"))))
        attacker.bleed_ticks = list(attacker.bleed_ticks or []) + [(tick, 2)]

    # execute / berserk_exec (not on bosses)
    if not defender.is_boss and defender.hp > 0:
        hp_pct = defender.hp / max(1.0, defender.stats["hp"])
        exec_thresh = 0.0
        if _perk_lvl(attacker, "execute"):
            exec_thresh = max(exec_thresh, perk_value("execute", _perk_lvl(attacker, "execute")))
        if (
            _perk_lvl(attacker, "berserk_exec")
            and attacker.hp / max(1.0, attacker.stats["hp"]) < 0.30
        ):
            exec_thresh = max(exec_thresh, 0.15)
        if exec_thresh and hp_pct < exec_thresh:
            defender.hp = 0
            detail.append(f"☠ اعدام! ({creature_name(defender.creature)})")

    # stun / thunder (not on bosses); no two stuns in a row (defender.stunned cleared on skip)
    if not defender.is_boss and defender.hp > 0 and not defender.stunned and not defender.stun_guard:
        stun_chance = 0.0
        if _perk_lvl(attacker, "stun"):
            stun_chance = max(stun_chance, perk_value("stun", _perk_lvl(attacker, "stun")))
        if _perk_lvl(attacker, "thunder"):
            stun_chance = max(stun_chance, 0.10)
        if stun_chance and rng.random() < stun_chance:
            defender.stunned = True
            detail.append(f"💫 گیج! ({creature_name(defender.creature)})")

    if not major_only and not is_extra:
        key = constants.ELEMENT_EMOJI_KEYS.get(attacker.creature.element)
        icon = get_emoji(key) if key else "•"
        detail.append(f"{icon} {creature_name(attacker.creature)} ← {creature_name(defender.creature)}")
        detail.append(f"      {hit}")
        if extra:
            detail.append("      " + " · ".join(extra))
    elif not major_only and is_extra:
        detail.append(f"      ⚡ رگبار {hit}")

    if defender.hp <= 0:
        _try_revive(defender, detail, major=True)
    if attacker.hp <= 0:
        _try_revive(attacker, detail, major=True)

    # double strike / barrage — one extra hit (no chain)
    if not is_extra and defender.hp > 0 and attacker.hp > 0:
        if _perk_lvl(attacker, "barrage") and rng.random() < 0.16:
            _attack(attacker, defender, detail, rng, major_only=major_only, force_crit=True, is_extra=True)
        elif _perk_lvl(attacker, "double_strike"):
            chance = perk_value("double_strike", _perk_lvl(attacker, "double_strike"))
            if rng.random() < chance:
                _attack(attacker, defender, detail, rng, major_only=major_only, is_extra=True)


def _power(f: Fighter) -> float:
    # same combat-accurate rating used everywhere else, so the timeout tiebreak
    # agrees with the power number the player was shown
    return combat_rating(f.stats)


def _decide_winner(fa: Fighter, fb: Fighter) -> Fighter:
    if fa.hp <= 0 and fb.hp > 0:
        return fb
    if fb.hp <= 0 and fa.hp > 0:
        return fa
    # both alive (timeout): higher remaining-HP ratio wins; if that ties, the
    # stronger creature does — so the outcome is never a coin flip.
    ratio_a = fa.hp / max(1.0, fa.stats["hp"])
    ratio_b = fb.hp / max(1.0, fb.stats["hp"])
    if abs(ratio_a - ratio_b) > 1e-9:
        return fa if ratio_a > ratio_b else fb
    return fa if _power(fa) >= _power(fb) else fb

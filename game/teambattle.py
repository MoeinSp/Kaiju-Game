"""3v3 team battle engine — a gauntlet auto-battler that makes a deep roster matter.

Each side fields up to three creatures; the front fighters trade blows, and when
one faints the next steps up, until one team is wiped. The fighters and every hit
come from the shared engine (game.combat.build_fighter / strike): card-power stats
and the same equipment powers as a duel; this module only adds the 3v3 gauntlet,
the element traits and synergy. Two things reward thoughtful
team-building:

* **Element traits** — each creature carries a passive from its element (fire hits
  harder, water is bulkier, earth takes less, electric crits more), so *which*
  creatures you field changes the outcome.
* **Element synergy** — a team whose three creatures share one element gets a small
  team-wide attack bonus, rewarding a committed theme over a random three.

Used by the PvE campaign (game/campaign.py). Deterministic under a given seed so
the preview and the real fight agree and tests are stable.
"""

from __future__ import annotations

import random

from bio_lab.models import Creature
from game import constants
from game.combat import Fighter, build_fighter, strike, tick_bleed
from game.creature import combat_rating
from game.equipment import equipped_items_map

MAX_TURNS = 60

# passive trait each element grants a fighter, applied when stats are built
ELEMENT_TRAIT = {
    "fire": {"atk_mult": 1.25},        # aggressor
    "water": {"hp_mult": 1.25},        # bulwark
    "earth": {"dmg_taken_mult": 0.82}, # tank
    "electric": {"crit_bonus": 0.15},  # striker
    "crystal": {"dmg_taken_mult": 0.88, "atk_mult": 1.15}, # reflective prism
    "plasma": {"atk_mult": 1.22, "crit_bonus": 0.10},     # cosmic burst
}
SYNERGY_ATK_BONUS = 0.10  # all three share an element → +10% atk team-wide


def _build_side(creatures: list[Creature], synergy: bool) -> list[Fighter]:
    """The shared fighter (game.combat.build_fighter: card-power stats + equipment powers),
    plus this mode's element trait / synergy on top."""
    # enemy/campaign creatures are ephemeral (no pk) — never query equipment for them
    gear = equipped_items_map([c for c in creatures if c.pk])
    fighters = []
    for c in creatures:
        f = build_fighter(c, gear.get(c.id, []) if c.pk else [])
        trait = ELEMENT_TRAIT.get(c.element, {})
        f.stats["atk"] = f.stats["atk"] * trait.get("atk_mult", 1.0) * (1 + SYNERGY_ATK_BONUS if synergy else 1)
        f.stats["hp"] = round(f.stats["hp"] * trait.get("hp_mult", 1.0))
        f.stats["crit_rate"] = f.stats["crit_rate"] + trait.get("crit_bonus", 0.0)
        f.hp = f.stats["hp"]
        f.dmg_taken_mult = trait.get("dmg_taken_mult", 1.0)
        fighters.append(f)
    return fighters


def _same_element(creatures: list[Creature]) -> bool:
    return len(creatures) == 3 and len({c.element for c in creatures}) == 1


def _down(f: Fighter, log: list[str]) -> None:
    if f.hp <= 0 and not getattr(f, "_down_logged", False):
        f._down_logged = True
        log.append(f"☠️ <b>{f.creature.name}</b> از پا افتاد!")


def _hit(rng: random.Random, attacker: Fighter, defender: Fighter, log: list[str]) -> None:
    if attacker.stunned:   # an equipment stun costs exactly one turn (stun_guard: never twice running)
        attacker.stunned = False
        attacker.stun_guard = True
        log.append(f"💫 {attacker.creature.name} گیج شده — نوبتش رفت!")
        return
    bled = tick_bleed(attacker, defender)
    if bled:
        log.append(f"🩸 {defender.creature.name} <b>−{bled}</b>")
    if defender.hp > 0:
        mult = constants.element_multiplier(attacker.creature.element, defender.creature.element)
        r = strike(attacker, defender, rng)
        if r["dmg"] <= 0 and not r["events"]:
            log.append(f"🛡 {defender.creature.name} جاخالی داد!")
        else:
            tags = ("💥" if r["crit"] else "") + ("🔺" if mult > 1 else "🔻" if mult < 1 else "")
            tag_txt = f" <i>{tags}</i>" if tags else ""
            log.append(f"{attacker.creature.name} ➜ {defender.creature.name} <b>−{r['dmg']}</b>{tag_txt}")
        if r["back"]:
            log.append(f"🪞 {attacker.creature.name} <b>−{r['back']}</b>")
        log.extend(r["events"])
    attacker.stun_guard = False
    if attacker.undying_dr_rounds > 0:
        attacker.undying_dr_rounds -= 1
    _down(defender, log)
    _down(attacker, log)


def resolve(team_a: list[Creature], team_b: list[Creature], seed: int | None = None) -> dict:
    """Fight two teams. Returns {winner: 'a'|'b', log, survivors_a, survivors_b}."""
    rng = random.Random(seed)
    fa = _build_side(team_a, _same_element(team_a))
    fb = _build_side(team_b, _same_element(team_b))

    log: list[str] = []
    ia = ib = 0
    turn = 0
    while ia < len(fa) and ib < len(fb) and turn < MAX_TURNS:
        turn += 1
        a, b = fa[ia], fb[ib]
        # faster fighter strikes first («صاعقه» always does); the stable sort keeps side a first on a tie
        first, second = sorted((a, b), key=lambda f: (bool((f.perks or {}).get("thunder")), f.stats["spd"]),
                               reverse=True)
        _hit(rng, first, second, log)
        if second.hp > 0 and first.hp > 0:
            _hit(rng, second, first, log)
        while ia < len(fa) and fa[ia].hp <= 0:
            ia += 1
        while ib < len(fb) and fb[ib].hp <= 0:
            ib += 1

    a_alive = sum(1 for f in fa if f.hp > 0)
    b_alive = sum(1 for f in fb if f.hp > 0)
    if a_alive != b_alive:
        winner = "a" if a_alive > b_alive else "b"
    else:
        # timeout / simultaneous wipe → compare remaining HP fraction
        ha = sum(max(0, f.hp) for f in fa)
        hb = sum(max(0, f.hp) for f in fb)
        winner = "a" if ha >= hb else "b"
    return {"winner": winner, "log": log, "survivors_a": a_alive, "survivors_b": b_alive}


def team_power(creatures: list[Creature]) -> int:
    """A quick strength number for a team, for previews/matchmaking."""
    synergy = _same_element(creatures)
    return sum(combat_rating(f.stats) for f in _build_side(creatures, synergy))


def battle_summary(log: list[str], max_lines: int = 16) -> str:
    """Trim a battle log so a long gauntlet still fits in one Telegram message."""
    if len(log) <= max_lines:
        return "\n".join(log)
    head = log[: max_lines - 3]
    return "\n".join(head + ["<i>…</i>"] + log[-2:])

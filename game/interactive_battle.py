"""Live, player-driven 1v1 («نبرد زنده»). Every hit runs through the shared engine
(game.combat.build_fighter / strike): the same card-power stats and the same equipment powers
as a duel or the campaign. State that must outlive a turn (phoenix used, undying rounds,
pending bleed, stun guard) lives in InteractiveBattle.perk_state. Sync code only (gear reads),
except render_battle_card, which reads what attach_player_names prepared."""
import random

from bio_lab.models import Creature, InteractiveBattle
from bio_lab.repository import creature_name
from game import constants
from game.combat import Fighter, _defense_mods, _try_revive, build_fighter, strike, tick_bleed
from game.creature import GameError, battle_stats, effective_stats
from game.emoji import get_emoji

OTHER_SIDE = {"a": "b", "b": "a"}


def _creature(battle: InteractiveBattle, side: str) -> Creature:
    return battle.creature_a if side == "a" else battle.creature_b


def max_hp(creature: Creature) -> int:
    """A fighter's full HP in this mode — card-power stats with its gear (sync: reads gear)."""
    from game.equipment import get_equipped_items

    return round(battle_stats(creature, get_equipped_items(creature))["hp"])


def pick_first_turn(creature_a: Creature, creature_b: Creature) -> str:
    fa, fb = build_fighter(creature_a), build_fighter(creature_b)
    thunder_a, thunder_b = bool((fa.perks or {}).get("thunder")), bool((fb.perks or {}).get("thunder"))
    if thunder_a != thunder_b:   # «صاعقه» always strikes first
        return "a" if thunder_a else "b"
    a_roll = fa.stats["spd"] + random.uniform(0, 3)
    b_roll = fb.stats["spd"] + random.uniform(0, 3)
    return "a" if a_roll >= b_roll else "b"


def _load(battle: InteractiveBattle) -> dict[str, Fighter]:
    state = battle.perk_state or {}
    out = {}
    for side in ("a", "b"):
        f = build_fighter(_creature(battle, side))
        st = state.get(side) or {}
        f.hp = getattr(battle, f"hp_{side}")
        f.stunned = getattr(battle, f"stunned_{side}")
        f.phoenix_used = bool(st.get("revived"))
        f.undying_dr_rounds = int(st.get("undying", 0) or 0)
        f.bleed_ticks = [tuple(t) for t in st.get("bleed", [])]
        f.stun_guard = bool(st.get("guard"))
        out[side] = f
    return out


def _store(battle: InteractiveBattle, fighters: dict[str, Fighter]) -> None:
    state = {}
    for side, f in fighters.items():
        setattr(battle, f"hp_{side}", max(0, round(f.hp)))
        setattr(battle, f"stunned_{side}", bool(f.stunned))
        state[side] = {"revived": f.phoenix_used, "undying": f.undying_dr_rounds,
                       "bleed": [list(t) for t in (f.bleed_ticks or [])], "guard": f.stun_guard}
    battle.perk_state = state


def _shield(battle: InteractiveBattle, side: str, target: Fighter, landed: int) -> int:
    """Earth/crystal shield: refunds half of the next landed hit. Returns what finally landed."""
    attr = f"shield_active_{side}"
    if not getattr(battle, attr) or landed <= 0:
        return landed
    setattr(battle, attr, False)
    refund = landed // 2
    target.hp += refund
    return landed - refund


def _skill_hit(battle: InteractiveBattle, side: str, attacker: Fighter, target: Fighter,
               power_mult: float, def_frac: float) -> int:
    """A damage skill: the skill's own formula on card-power stats, softened by the target's
    damage-reduction power and shield; a lethal one can still trigger phoenix / undying."""
    mult = constants.element_multiplier(attacker.creature.element, target.creature.element) * power_mult
    base = max(1.0, attacker.stats["atk"] - target.stats["def"] * def_frac)
    dr = _defense_mods(target)[0]
    landed = max(1, round(base * mult * (1.0 - dr)))
    target.hp -= landed
    landed = _shield(battle, side, target, landed)
    if target.hp <= 0:
        _try_revive(target, [], major=False)
    return landed


def perform_action(battle: InteractiveBattle, actor_side: str, action: str) -> list[str]:
    """Mutates `battle` in place with the effect of `action`. Returns log lines."""
    defender_side = OTHER_SIDE[actor_side]
    actor = _creature(battle, actor_side)
    defender = _creature(battle, defender_side)

    if action == "forfeit":
        setattr(battle, f"hp_{actor_side}", 0)
        return [f"{get_emoji('forfeit_action')} {actor.name} تسلیم شد."]
    if action not in ("attack", "skill"):
        raise GameError("این حرکت شناخته‌شده نیست.")

    fighters = _load(battle)
    me, foe = fighters[actor_side], fighters[defender_side]
    lines: list[str] = []

    if action == "skill":
        uses_attr = f"skill_uses_{actor_side}"
        if getattr(battle, uses_attr) <= 0:
            raise GameError("اسکیل این نبرد تموم شده!")
        setattr(battle, uses_attr, getattr(battle, uses_attr) - 1)

    # the actor's pending bleed (from an earlier hit) lands at the start of its turn
    bled = tick_bleed(me, foe)
    if bled:
        lines.append(f"🩸 خونریزی {defender.name}: {bled:,} دمیج")

    if action == "attack":
        if foe.hp > 0:
            r = strike(me, foe, random.Random())
            executed = any("اعدام" in e for e in r["events"])
            landed = r["dmg"] if executed else _shield(battle, defender_side, foe, r["dmg"])
            if r["dmg"] <= 0 and not r["events"]:
                lines.append(f"🛡 {defender.name} جاخالی داد!")
            else:
                crit_txt = " 💥کریتیکال!" if r["crit"] else ""
                lines.append(f"{get_emoji('attack_action')} {actor.name} حمله کرد و {landed:,} دمیج به {defender.name} زد{crit_txt}")
            if r["back"]:
                lines.append(f"🪞 {r['back']:,} دمیج به خود {actor.name} برگشت")
            lines.extend(r["events"])
    else:
        skill = constants.ELEMENT_SKILLS[actor.element]
        if actor.element == "fire":
            dealt = _skill_hit(battle, defender_side, me, foe, skill["power_mult"], 0.3)
            lines.append(f"{skill['name']}! {actor.name} یه ضربه‌ی ویرانگر زد و {dealt:,} دمیج وارد کرد!")
        elif actor.element == "water":
            old_hp = me.hp
            me.hp = min(me.stats["hp"], old_hp + round(me.stats["hp"] * skill["heal_pct"]))
            lines.append(f"{skill['name']}! {actor.name} {round(me.hp - old_hp):,} HP ترمیم کرد.")
        elif actor.element == "earth":
            setattr(battle, f"shield_active_{actor_side}", True)
            lines.append(f"{skill['name']}! {actor.name} یه سپر سنگی گرفت (نیمی از ضربه‌ی بعدی خنثی می‌شه).")
        elif actor.element == "electric":
            foe.stunned = True
            lines.append(f"{skill['name']}! {defender.name} برق‌گرفته شد و نوبت بعدیش رو از دست می‌ده!")
        elif actor.element == "crystal":
            dealt = _skill_hit(battle, defender_side, me, foe, skill["power_mult"], 0.4)
            setattr(battle, f"shield_active_{actor_side}", True)
            lines.append(f"{skill['name']}! {actor.name} با درخشش منشور بلورین {dealt:,} دمیج وارد کرد و سپر کریستالی گرفت!")
        elif actor.element == "plasma":
            dealt = _skill_hit(battle, defender_side, me, foe, skill["power_mult"], 0.2)
            lines.append(f"{skill['name']}! {actor.name} پرتو پلاسمای فوق‌حرارتی شلیک کرد و {dealt:,} دمیج سنگین زد!")

    me.stun_guard = False
    if me.undying_dr_rounds > 0:
        me.undying_dr_rounds -= 1
    _store(battle, fighters)
    return lines


def advance_turn(battle: InteractiveBattle) -> list[str]:
    """Switches whose turn it is, resolving a stun skip if needed. Call only when the battle isn't over."""
    other = OTHER_SIDE[battle.turn]
    stunned_attr = f"stunned_{other}"
    if getattr(battle, stunned_attr):
        setattr(battle, stunned_attr, False)
        state = dict(battle.perk_state or {})
        state[other] = {**(state.get(other) or {}), "guard": True}   # one lost turn, never two running
        battle.perk_state = state
        creature = _creature(battle, other)
        return [f"{get_emoji('element_electric')} {creature_name(creature)} هنوز برق‌گرفته‌ست و این نوبت رو از دست داد!"]
    battle.turn = other
    return []


def is_finished(battle: InteractiveBattle) -> tuple[bool, str | None]:
    if battle.hp_a <= 0:
        return True, "b"
    if battle.hp_b <= 0:
        return True, "a"
    return False, None


def render_hp_bar(current: int, total: int, width: int = 10) -> str:
    return constants.render_bar(current, total, width) + f" (<code>{max(current, 0):,}</code>/<code>{total:,}</code>)"


def attach_player_names(battle: InteractiveBattle) -> InteractiveBattle:
    """Resolve both players' display names and full HP (ORM) — call in the sync layer,
    before the card is rendered from async code."""
    from bio_lab.repository import display_name

    battle._player_names = {"a": display_name(battle.player_a), "b": display_name(battle.player_b)}
    battle._max_hp = {"a": max_hp(battle.creature_a), "b": max_hp(battle.creature_b)}
    return battle


def render_battle_card(battle: InteractiveBattle) -> str:
    # full HP comes from attach_player_names (sync, reads gear); never query from async code
    full = getattr(battle, "_max_hp", None) or {
        "a": effective_stats(battle.creature_a)["hp"], "b": effective_stats(battle.creature_b)["hp"]}
    names = getattr(battle, "_player_names", None) or {}

    def who(side: str) -> str:
        creature = battle.creature_a if side == "a" else battle.creature_b
        return f"{creature_name(creature)} ({names[side]})" if names.get(side) else creature_name(creature)

    lines = [
        f"{get_emoji('battle')} <b>نبرد زنده</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🦁 <b>{who('a')}</b>\n❤️ سلامت: {render_hp_bar(battle.hp_a, full['a'])}",
        f"🐯 <b>{who('b')}</b>\n❤️ سلامت: {render_hp_bar(battle.hp_b, full['b'])}",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    if battle.log:
        tail = battle.log.strip().split("\n")[-6:]
        lines.append("<blockquote>" + "\n".join(tail) + "</blockquote>")
        lines.append("━━━━━━━━━━━━━━━━━━━━")

    if battle.status == "active":
        skill_uses = battle.skill_uses_a if battle.turn == "a" else battle.skill_uses_b
        lines.append(f"⏳ نوبت: <b>{who(battle.turn)}</b> (مهارت باقی‌مانده: <code>{skill_uses}</code>)")
    elif battle.status == "finished":
        winner_side = "a" if battle.hp_b <= 0 else "b"
        lines.append(f"{get_emoji('trophy')} <b>برنده: {who(winner_side)}!</b>")

    return "\n".join(lines)

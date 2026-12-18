import datetime
import math
import random

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Creature, User
from bio_lab.repository import creature_name, lock_row
from game import constants


class GameError(Exception):
    """Raised for expected game-rule violations (not enough coins, cooldown, etc.)."""


class InsufficientGoldError(GameError):
    """A GameError specifically for 'not enough gold'. Carries the numbers so a
    handler can edit the message and offer a «خرید طلا با الماس» button, instead of
    the player hitting a dead end. `need`/`have` may be None for a generic message."""

    def __init__(self, message: str, need: int | None = None, have: int | None = None):
        self.need, self.have = need, have
        super().__init__(message)


class CreatureBusyError(GameError):
    """A creature can't be used because it's working (mining) or breeding. Carries the
    creature id/name and whether it's `freeable` (a mining worker that a one-tap
    «آزاد کردن» can release — breeding/active aren't), so a handler can offer a
    release-and-resume button instead of a dead-end error."""

    def __init__(self, creature: Creature, status: str, freeable: bool):
        self.creature_id = creature.id
        self.creature_name = creature.name
        self.status = status
        self.freeable = freeable
        super().__init__(f"«{creature_name(creature)}» الان مشغوله ({status}) — اول آزادش کن.")


def effective_stats(creature: Creature, equipped_items: list | None = None) -> dict[str, float]:
    """`equipped_items` must be pre-fetched by the caller (e.g. via
    game.equipment.get_equipped_items) — this function never queries the DB itself,
    so it stays safe to call from async Telegram-handler code as long as callers
    that need equipment bonuses fetch the list beforehand in sync context."""
    from game.equipment import creature_equipment_bonus

    bonus = creature_equipment_bonus(equipped_items) if equipped_items else {}
    # star_level is a fusion-generation prestige counter (never player-set — see
    # game.fusion.fuse) that scales the creature's own stats, not its gear's bonus
    star_mult = 1 + (creature.star_level - 1) * constants.STAR_STAT_BONUS_PCT
    stats = {
        "hp": round(creature.base_hp * star_mult) + round(bonus.get("hp", 0)),
        "atk": round((creature.base_atk + creature.fangs_lvl * constants.BODY_PARTS["fangs"]["bonus"]) * star_mult)
        + round(bonus.get("atk", 0)),
        "def": round((creature.base_def + creature.armor_lvl * constants.BODY_PARTS["armor"]["bonus"]) * star_mult)
        + round(bonus.get("def", 0)),
        "spd": round((creature.base_spd + creature.wings_lvl * constants.BODY_PARTS["wings"]["bonus"]) * star_mult)
        + round(bonus.get("spd", 0)),
        "poison": creature.poison_lvl * constants.BODY_PARTS["poison"]["bonus"] + round(bonus.get("poison", 0)),
        "crit_rate": constants.BASE_CRIT_CHANCE + bonus.get("crit_rate", 0),
        "lifesteal": constants.BASE_LIFESTEAL + bonus.get("lifesteal", 0),
    }
    # 🔬 research-lab buffs. Prefer a transient dict the sync layer attached; otherwise
    # fall back to the process-level research cache (pure in-memory read — game.research
    # never lets this hit the DB). Both are absent/empty for players without research, so
    # this stays a no-op there. Guarded so a buff lookup can never break stat math.
    r = getattr(creature, "_research", None)
    if r is None:
        try:
            from game import research

            r = research.combat_bonuses_for(creature.owner_id, creature.element)
        except Exception:  # noqa: BLE001 — a buff hiccup must never break combat/power
            r = None
    if r:
        stats["hp"] = round(stats["hp"] * r["hp_mult"])
        stats["atk"] = round(stats["atk"] * r["atk_mult"])
        stats["def"] = round(stats["def"] * r["def_mult"])
        stats["spd"] = round(stats["spd"] * r["spd_mult"])
        stats["crit_rate"] += r["crit_add"]
        stats["lifesteal"] += r["leech_add"]
    return stats


def combat_rating(stats: dict) -> int:
    """One 'power' number that actually tracks who wins a duel.

    In resolve_duel() a point of ATK is worth far more than a point of HP — damage
    lands every round while HP only delays the end — so the old flat
    hp+atk+def+spd sum was misleading: an HP-bloated creature scored high yet lost
    to a leaner attacker (the "۱۱۰۰ از ۱۸۰۰ می‌بره" complaint). These weights
    approximate each stat's marginal value in the fight, so a higher rating now
    genuinely means "usually wins".
    """
    crit = stats.get("crit_rate", constants.BASE_CRIT_CHANCE)
    offense = stats["atk"] * (1 + crit * 0.5) + stats.get("poison", 0)
    offense *= 1 + stats.get("lifesteal", 0)
    return round(
        stats["hp"] * 0.45
        + offense * 4.0
        + stats["def"] * 2.0
        + stats["spd"] * 1.4
    )


def creature_power(creature: Creature, equipped_items: list | None = None) -> int:
    """Canonical strength score for any creature — the single source of truth every
    display, leaderboard and matchmaker delegates to, so a power number always
    means the same thing and always predicts combat. Clamped to the creature's ceiling —
    MAX_KAIJU_POWER (PREMIUM_MAX_POWER for crystal/plasma), raised only by its «فرم سیاه» level, which also adds its power bonus
    (constants.power_cap / shadow_bonus)."""
    rating = combat_rating(effective_stats(creature, equipped_items)) + constants.shadow_bonus(creature)
    capped = min(constants.power_cap(creature, equipped_items), rating)
    if not equipped_items:
        return capped
    from game.perks import perk_power_pct

    # equipment powers count on top of the ceiling (see game.perks.PERK_POWER_PCT)
    return round(capped * (1 + perk_power_pct(equipped_items)))


# stats that combat_rating is linear in: scaling all of them by k scales the rating by k
_POWER_SCALED_STATS = ("hp", "atk", "def", "spd", "poison")


def battle_stats(creature: Creature, equipped_items: list | None = None) -> dict[str, float]:
    """The ONE set of fighting stats every HP-based mode uses (duel exchange, campaign 3v3,
    live battle, raid hits): effective_stats rescaled so combat_rating(result) equals
    creature_power(creature, items), the number the cards show. So the ceiling, the black
    form, the titan/cosmic ceiling lift and the equipment powers' % all reach every mode the
    same way, instead of each engine reading raw stats (which ignored all four).

    Only a PLAYER's creature is rescaled: the unsaved stand-ins the game fights with (campaign
    / tower enemies, bosses, bots) keep their own tuned stats. Never queries the DB — pass
    `equipped_items` fetched in sync code."""
    stats = dict(effective_stats(creature, equipped_items))
    if not getattr(creature, "owner_id", None):
        return stats
    raw = combat_rating(stats)
    target = creature_power(creature, equipped_items)
    if raw > 0 and target > 0 and target != raw:
        k = target / raw
        for key in _POWER_SCALED_STATS:
            if stats.get(key):
                stats[key] = round(stats[key] * k)
    return stats


def raw_power(creature: Creature, equipped_items: list | None = None) -> int:
    """The rating before any cap and without the black form — «has this creature reached the
    cap?» (the black-form requirement)."""
    return combat_rating(effective_stats(creature, equipped_items))


def creature_base_power(creature: Creature, equipped_items: list | None = None) -> int:
    """Power WITHOUT the owner's 🔬 research-lab buffs — the creature's own
    gear+parts+level strength. Used where we want to show the raw base separately
    from the research-boosted number."""
    sentinel = object()
    prev = getattr(creature, "_research", sentinel)
    creature._research = {}  # empty dict → effective_stats applies no research buffs
    try:
        return combat_rating(effective_stats(creature, equipped_items))
    finally:
        if prev is sentinel:
            try:
                del creature._research
            except AttributeError:
                pass
        else:
            creature._research = prev


# Equal-split share S (hp=atk=def=spd=S, level 1, no gear, crit 0.10) has
# combat_rating ≈ 8.05·S; this inverts that so a synthetic opponent built to a
# target rating sits on the SAME curve real creatures are measured on.
_EQUAL_SPLIT_RATING_PER_SHARE = 8.05


def base_share_for_rating(power: int) -> int:
    """Inverse of combat_rating for a bot/boss built with equal base stats."""
    return max(1, round(power / _EQUAL_SPLIT_RATING_PER_SHARE))


def create_starter_creature(owner: User) -> Creature:
    element = constants.random_element()
    creature = Creature.objects.create(
        owner=owner,
        name=constants.random_species_name(element),
        element=element,
    )
    # self-healing: callers only reach here when get_active_creature() found no
    # active row, but if that's because of a stale multi-active state rather than
    # zero creatures, this keeps the invariant (exactly one is_active=True per owner)
    others = Creature.objects.filter(owner=owner).exclude(id=creature.id).update(is_active=False)
    if not others and owner.started_at is None:
        from game.fairplay import start_game

        start_game(owner)
    return creature


def xp_to_max_level(creature: Creature) -> int:
    """Total XP this creature still needs to reach its max level (rarity+star). 0 when
    already maxed. Used to stop a player over-feeding creatures into a full target —
    every point beyond this is wasted (add_xp discards overflow)."""
    max_level = constants.creature_max_level(creature.rarity, creature.star_level)
    if creature.level >= max_level:
        return 0
    need = max(0, constants.xp_for_creature_level(creature.level) - creature.xp)
    for lvl in range(creature.level + 1, max_level):
        need += constants.xp_for_creature_level(lvl)
    return need


def add_xp(creature: Creature, amount: int) -> int:
    """Adds xp and applies level-ups in place, capped at the creature's max level
    (set by its rarity + star, see constants.creature_max_level). Once maxed, extra
    XP is discarded rather than stored, so the bar reads as full. Caller saves it."""
    max_level = constants.creature_max_level(creature.rarity, creature.star_level)
    creature.xp += amount
    levels_gained = 0
    while creature.level < max_level and creature.xp >= constants.xp_for_creature_level(creature.level):
        creature.xp -= constants.xp_for_creature_level(creature.level)
        creature.level += 1
        creature.base_hp += constants.LEVEL_UP_HP
        creature.base_atk += constants.LEVEL_UP_ATK
        creature.base_def += constants.LEVEL_UP_DEF
        creature.base_spd += constants.LEVEL_UP_SPD
        levels_gained += 1
    if creature.level >= max_level:
        creature.xp = 0  # maxed — don't hoard overflow XP
    return levels_gained


# Same-rarity sacrifices needed to take a fresh level-1 kaiju to its max level.
# Every rarity uses the same count (owner 2026-12-19).
DEVOUR_SAME_TO_MAX = {
    "common": 200,
    "rare": 200,
    "epic": 200,
    "legendary": 200,
    "mythic": 200,
}
# One rarity step = 2× impact. Higher food halves the count; lower food doubles it.
DEVOUR_RARITY_STEP = 2


def fresh_xp_to_max(rarity: str, star_level: int = 1) -> int:
    """XP to take a level-1 creature of this rarity/star from 0 XP to its level cap."""
    max_level = constants.creature_max_level(rarity, star_level)
    return sum(constants.xp_for_creature_level(lvl) for lvl in range(1, max_level))


def devour_count_to_max(target_rarity: str, sacrifice_rarity: str) -> float:
    """How many sacrifices of `sacrifice_rarity` fill a fresh target of `target_rarity`."""
    base = DEVOUR_SAME_TO_MAX.get(target_rarity, DEVOUR_SAME_TO_MAX["common"])
    try:
        delta = constants.RARITY_ORDER.index(sacrifice_rarity) - constants.RARITY_ORDER.index(target_rarity)
    except ValueError:
        delta = 0
    return base / (DEVOUR_RARITY_STEP ** delta)


def _devour_xp(sacrifice: Creature, target: Creature) -> int:
    """XP `target` gains from eating `sacrifice`.

    Count-based: rarity gap only. Level, stars and body parts of the sacrifice do not
    change the payout, so «۲۰۰ اساطیری» stays exact. The slice is sized off the
    target's full bar (level 1 → its max), so a higher-star target still maxes in the
    same number of feeds."""
    bar = fresh_xp_to_max(target.rarity, target.star_level)
    count = devour_count_to_max(target.rarity, sacrifice.rarity)
    if bar <= 0 or count <= 0:
        return 1
    # ceil so the stated count always reaches the cap despite integer XP steps
    return max(1, math.ceil(bar / count))


def devour_candidates(user: User, target_id: int) -> list[Creature]:
    """Creatures that may be fed to `target_id`: any of the player's OTHER creatures
    that aren't currently active or busy (mining / breeding)."""
    from game.workers import busy_creature_ids

    busy = busy_creature_ids(user)   # the same «working / breeding / on a mission» set, in 3 queries total
    out = [c for c in Creature.objects.filter(owner=user).exclude(id=target_id)
           if not c.is_active and c.id not in busy]
    # rarest-then-strongest first, so the best sacrifices sit on the first page
    rank = {r: i for i, r in enumerate(constants.RARITY_ORDER)}
    out.sort(key=lambda c: (rank.get(c.rarity, 0), c.star_level, c.level, c.id), reverse=True)
    return out


@transaction.atomic
def devour_creature(user: User, target_id: int, sacrifice_id: int) -> dict:
    """Feed one creature to another (fusion-without-stars): the sacrifice is consumed
    and the target gains XP (possibly levelling up). No same-name/same-star rule."""
    target = Creature.objects.filter(id=target_id, owner=user).first()
    sacrifice = Creature.objects.filter(id=sacrifice_id, owner=user).first()
    if target is None or sacrifice is None:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    if target.id == sacrifice.id:
        raise GameError("نمی‌تونی یه موجود رو به خودش بدی.")
    if sacrifice.is_active:
        raise GameError("موجود فعال رو نمی‌شه قربانی کرد — اول یکی دیگه رو فعال کن.")
    from game.workers import creature_status

    status = creature_status(user, sacrifice)
    if status is not None:
        raise GameError(f"«{sacrifice.name}» الان مشغوله ({status}) — اول آزادش کن.")

    xp = _devour_xp(sacrifice, target)
    sac_name = sacrifice.name
    levels = add_xp(target, xp)
    target.save()
    sacrifice.delete()
    return {"xp": xp, "levels": levels, "sac_name": sac_name, "target": target, "new_level": target.level}


@transaction.atomic
def devour_creatures(user: User, target_id: int, sacrifice_ids: list[int]) -> dict:
    """Feed several creatures to one target in a single atomic action (multi-select
    devour). Skips any id that's since become invalid (active/busy/gone) instead of
    aborting the whole batch, and returns the running totals plus the names actually
    consumed. Raises only if the target itself is invalid or nothing was eaten."""
    target = Creature.objects.filter(id=target_id, owner=user).first()
    if target is None:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    from game.workers import creature_status

    total_xp = 0
    total_levels = 0
    eaten: list[str] = []
    # de-dupe and drop the target itself defensively
    for sac_id in dict.fromkeys(sacrifice_ids):
        if sac_id == target_id:
            continue
        sacrifice = Creature.objects.filter(id=sac_id, owner=user).first()
        if sacrifice is None or sacrifice.is_active:
            continue
        if creature_status(user, sacrifice) is not None:
            continue
        total_xp += _devour_xp(sacrifice, target)
        eaten.append(sacrifice.name)
        sacrifice.delete()

    if not eaten:
        raise GameError("هیچ‌کدوم از انتخاب‌ها قابل قربانی نبودن (فعال/مشغول یا حذف‌شده).")
    total_levels = add_xp(target, total_xp)
    target.save()
    return {
        "xp": total_xp,
        "levels": total_levels,
        "eaten": eaten,
        "count": len(eaten),
        "target": target,
        "new_level": target.level,
    }


@transaction.atomic
def feed(user: User, creature: Creature) -> int:
    lock_row(user)
    lock_row(creature)
    if user.coins < constants.FEED_COST_COINS:
        raise InsufficientGoldError(
            f"طلا کافی نداری! هزینه تغذیه <b>{constants.FEED_COST_COINS:,}</b> طلاست "
            f"(الان {user.coins:,} داری).",
            need=constants.FEED_COST_COINS, have=user.coins,
        )
    user.coins -= constants.FEED_COST_COINS
    levels_gained = add_xp(creature, constants.FEED_XP_GAIN)
    user.save(update_fields=["coins"])
    creature.save()
    return levels_gained


# ── 🧪 XP-capsule feeding ─────────────────────────────────────────────────────
# «تغذیه» now spends XP capsules (see constants.XP_CAPSULES) instead of gold. A
# capsule gives a fixed chunk of instant XP; feeding stops the moment the creature
# hits its level cap so no capsule is ever wasted past the max.


def capsule_counts(user: User) -> dict[str, int]:
    """The user's XP-capsule inventory as {tier: count}, defaulting missing tiers to 0
    and ignoring any stray/unknown keys. Safe to call on a fresh user (empty dict)."""
    raw = user.xp_capsules or {}
    return {t: int(raw.get(t, 0) or 0) for t in constants.XP_CAPSULE_ORDER}


def total_capsules(user: User) -> int:
    return sum(capsule_counts(user).values())


def add_capsules(user: User, tier: str, count: int) -> None:
    """Grant `count` capsules of `tier` (used by the shop grant path). Caller saves,
    OR pass a freshly-locked user — this only mutates the dict + marks the field."""
    if tier not in constants.XP_CAPSULES or count <= 0:
        return
    inv = capsule_counts(user)
    inv[tier] = inv.get(tier, 0) + int(count)
    user.xp_capsules = inv


def creature_is_maxed(creature: Creature) -> bool:
    return creature.level >= constants.creature_max_level(creature.rarity, creature.star_level)


@transaction.atomic
def feed_capsules(user: User, creature: Creature, plan: list[tuple[str, int]]) -> dict:
    """Consume capsules per `plan` (an ordered list of (tier, count)) and feed the XP to
    `creature`, one capsule at a time, stopping the instant the creature is maxed so
    nothing is wasted. Locks both rows. Returns a summary dict.

    `plan` counts are intents; the actual consumption is clamped to what the user owns
    and to what the creature can still absorb before its level cap."""
    u = User.objects.select_for_update().get(id=user.id)
    c = Creature.objects.select_for_update().get(id=creature.id)
    inv = capsule_counts(u)

    if creature_is_maxed(c):
        raise GameError("این کایجو به سقف سطحش رسیده — تغذیه بی‌فایده‌ست. اول ستاره‌ش رو با ترکیب بالا ببر.")

    consumed: dict[str, int] = {}
    total_xp = 0
    levels = 0
    for tier, want in plan:
        if tier not in constants.XP_CAPSULES:
            continue
        take = min(int(want), inv.get(tier, 0))
        xp_each = constants.XP_CAPSULES[tier]["xp"]
        for _ in range(take):
            if creature_is_maxed(c):
                break
            levels += add_xp(c, xp_each)
            total_xp += xp_each
            inv[tier] -= 1
            consumed[tier] = consumed.get(tier, 0) + 1
        if creature_is_maxed(c):
            break

    if not consumed:
        raise GameError("کپسولی برای مصرف نداری. از «فروشگاه روزانه» کپسول اکسپی بخر.")

    u.xp_capsules = inv
    u.save(update_fields=["xp_capsules"])
    c.save()
    # keep caller instances fresh
    user.xp_capsules = inv
    creature.level, creature.xp = c.level, c.xp
    creature.base_hp, creature.base_atk = c.base_hp, c.base_atk
    creature.base_def, creature.base_spd = c.base_def, c.base_spd
    return {
        "consumed": consumed, "xp": total_xp, "levels": levels,
        "new_level": c.level, "maxed": creature_is_maxed(c),
        "remaining": capsule_counts(u),
    }


def train(creature: Creature) -> int:
    now = timezone.now()
    if creature.last_trained_at is not None:
        elapsed = now - creature.last_trained_at
        cooldown = datetime.timedelta(hours=constants.TRAIN_COOLDOWN_HOURS)
        if elapsed < cooldown:
            remaining = cooldown - elapsed
            hours, remainder = divmod(int(remaining.total_seconds()), 3600)
            minutes = remainder // 60
            raise GameError(f"هیولات هنوز خسته‌ست، {hours} ساعت و {minutes} دقیقه دیگه صبر کن.")
    creature.last_trained_at = now
    levels_gained = add_xp(creature, constants.TRAIN_XP_GAIN)
    creature.save()
    return levels_gained


def apply_random_mutation(creature: Creature) -> tuple[str, int]:
    """Applies one free random stat bump (e.g. from a group mutation event). Returns (stat, bonus)."""
    stat = random.choice(list(constants.MUTATION_EVENT_STAT_LABELS))
    lo, hi = (
        constants.MUTATION_EVENT_HP_BONUS if stat == "base_hp" else constants.MUTATION_EVENT_OTHER_BONUS
    )
    bonus = random.randint(lo, hi)
    setattr(creature, stat, getattr(creature, stat) + bonus)
    creature.save(update_fields=[stat])
    return stat, bonus


def list_creatures(user: User) -> list[Creature]:
    return list(Creature.objects.filter(owner=user).order_by("id"))


@transaction.atomic
def set_active_creature(user: User, creature_id: int) -> Creature:
    lock_row(user)  # serialises two parallel selects — otherwise both end up active
    try:
        target = Creature.objects.get(id=creature_id)
    except Creature.DoesNotExist:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    if target.owner_id != user.id:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    # The other half of the "one job at a time" rule (game/workers.py owns the
    # first half). Without this a player could station a creature in a mine and
    # then make it active, and it would be both mining and fighting.
    # Imported lazily: game.workers imports this module.
    from game.workers import creature_status

    status = creature_status(user, target)
    if status is not None and not target.is_active:
        raise GameError(
            f"«{target.name}» الان مشغوله ({status}) — اول آزادش کن تا بتونی فعالش کنی."
        )
    Creature.objects.filter(owner=user).exclude(id=creature_id).update(is_active=False)
    target.is_active = True
    target.save(update_fields=["is_active"])
    return target


def part_bulk_cost(current_level: int, count: int, rarity: str = "mythic") -> int:
    """Total gold to raise a body part `count` levels from `current_level` — the sum of
    the escalating per-level costs (so a ×5 buy is priced exactly as five ×1s), times a
    silent per-rarity discount (lower rarities pay less; mythic pays full)."""
    base = sum(constants.part_upgrade_cost(current_level + i) for i in range(max(1, count)))
    return max(1, round(base * constants.part_cost_rarity_mult(rarity)))


def reset_progression_for_transfer(creature: Creature) -> None:
    """Strip a creature down to a fresh statline when it changes hands (see
    game.transfer.transfer_creature). Level → 1, all XP and body-part upgrades cleared,
    and base stats reset to a just-hatched creature of the SAME rarity. Only the STAR
    (fusion prestige) and identity (breed / element / rarity) survive — the new owner
    re-levels and re-upgrades it from scratch. The nickname is cleared and the rename
    counter reset, so the new owner gets a fresh (first-rename-free) name.

    The caller is responsible for saving the row (transfer_creature does a full save)."""
    mult = constants.RARITY_STAT_MULTIPLIER.get(creature.rarity, 1.0)
    creature.level = 1
    creature.xp = 0
    creature.base_hp = round(constants.STARTER_BASE_HP * mult)
    creature.base_atk = round(constants.STARTER_BASE_ATK * mult)
    creature.base_def = round(constants.STARTER_BASE_DEF * mult)
    creature.base_spd = round(constants.STARTER_BASE_SPD * mult)
    creature.wings_lvl = 0
    creature.armor_lvl = 0
    creature.fangs_lvl = 0
    creature.poison_lvl = 0
    creature.custom_name = ""
    creature.name_changes = 0


@transaction.atomic
def upgrade_part(user: User, creature: Creature, part: str, count: int = 1) -> tuple[int, int]:
    """Raise a body part by `count` levels in one paid step. Returns (new_level,
    total_cost). Charges the full escalating sum up front; all-or-nothing (if the
    player can't afford the whole batch, nothing is upgraded)."""
    if part not in constants.BODY_PARTS:
        raise GameError("این عضو وجود نداره.")
    lock_row(user)
    lock_row(creature)
    count = max(1, count)
    current_level = getattr(creature, f"{part}_lvl")
    cap = constants.part_upgrade_cap(creature.rarity, creature.star_level, creature.element)
    if current_level >= cap:
        # plain text (no HTML): these surface in a Telegram alert popup, which shows
        # tags literally rather than rendering them.
        if creature.rarity == "mythic" and creature.star_level >= 5:
            raise GameError(
                f"⛔ این عضو به سقف نهایی {constants.part_upgrade_max(creature.element)} رسیده — بالاتر از این نمی‌ره."
            )
        # keep this SHORT — it surfaces in a Telegram callback alert, capped at 200 chars
        raise GameError(
            f"⛔ سقف ارتقای این عضو برای این هیولا ({creature.star_level}⭐) عددِ {cap} است. "
            f"با فیوژن ستاره رو بالا ببر (هر ستاره +{constants.part_cap_per_star(creature.element)}، تا {constants.part_upgrade_max(creature.element)} در اساطیریِ ۵⭐)."
        )
    # never overshoot the cap in a bulk (×5/×10) buy
    count = min(count, cap - current_level)
    total = part_bulk_cost(current_level, count, creature.rarity)
    if user.coins < total:
        raise InsufficientGoldError(
            f"طلا کافی نداری! ارتقای {count} سطحِ این عضو <b>{total:,}</b> طلا می‌خواد "
            f"(موجودی: {user.coins:,}).",
            need=total, have=user.coins,
        )
    user.coins -= total
    setattr(creature, f"{part}_lvl", current_level + count)
    user.save(update_fields=["coins"])
    creature.save(update_fields=[f"{part}_lvl"])
    return current_level + count, total

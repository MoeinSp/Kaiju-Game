"""غار هیولا — the Monster Cave: two creatures lay an egg that hatches over time.

Deliberately shaped as the opposite trade to fusion (game/fusion.py):

* **fusion** burns both parents instantly for a guaranteed star-up. Costly,
  immediate, and it shrinks your collection.
* **propagation** keeps both parents but locks them up for hours, and pays out a
  *new* creature whose rarity is a roll. Cheap in creatures, expensive in time.

Because creatures are the scarce resource, the timers are long — the rarer the
parents, the longer the wait, so mass-producing legendaries isn't a thing you can
grind in an afternoon.

Offspring rarity starts at the better parent's tier and can climb from there. The
bonuses reward *matching* — same element, same species — and raw power, so a
considered pairing beats throwing two random creatures together.

Two phases, decoupled so the parents aren't hostage to the whole wait:

* **mating** (BreedingJob) — the two parents are busy in the cave. `start()`
  begins it; when `ready()`, `lay_egg()` (or `finish_cave_with_diamonds()`) frees
  the parents and lays an egg.
* **hatching** (Egg) — the laid egg incubates on its own. Because the parents are
  already free, the player can send a new pair into the cave immediately, so
  several eggs can incubate at once. `hatch()` (or `finish_egg_with_diamonds()`)
  turns a ready egg into a creature.

Settlement is lazy, like every other timer in this codebase (see
game/buildings.py, game/energy.py): there's no background job — the panel polls
`ready()` / `egg_ready()` and the collect actions are what finish things.
"""

from __future__ import annotations

import datetime
import random

from django.db import transaction
from django.utils import timezone

from bio_lab.models import BreedingJob, Creature, Egg, User
from game import constants, lab
from game.buildings import is_built
from game.creature import GameError
from game.equipment import get_equipped_items
from game.workers import assert_free

# Propagation runs out of the same genetics hall that fusion uses. Deliberately
# not a new building type: the build-out pacing in constants.py is tuned to a
# specific 1-2 week total, and adding a seventh building would silently stretch
# it past the target.
BREEDING_BUILDING = "fusion_lab"


def assert_available(user: User) -> None:
    if not is_built(user, BREEDING_BUILDING):
        label = constants.BUILDING_LABELS[BREEDING_BUILDING]
        raise GameError(f"اول باید {label} رو از «🏗 ساختمون‌ها» بسازی.")


def max_cave_jobs(user: User) -> int:
    from game.subscription import get_subscription_tier

    return 2 if get_subscription_tier(user) == "gold" else 1


def active_jobs(user: User) -> list[BreedingJob]:
    return list(BreedingJob.objects.filter(owner=user).select_related("parent_a", "parent_b").order_by("finishes_at"))


def active_job(user: User) -> BreedingJob | None:
    return BreedingJob.objects.filter(owner=user).select_related("parent_a", "parent_b").first()


def mating_minutes(parent_a: Creature, parent_b: Creature, user: User | None = None) -> int:
    """Phase-1 (mating) duration — the SERIAL gate, scaled by BOTH parents' rarity
    (mythic+mythic = 36h, down to 1h). Only one mating runs at a time, so this is the
    real bottleneck; the egg then incubates quickly (and several eggs can stack)."""
    from game import alliance_boosts

    minutes = constants.cave_mating_minutes(parent_a.rarity, parent_b.rarity)
    owner = user if user is not None else getattr(parent_a, "owner", None)
    if owner is not None:
        minutes = max(1, round(minutes * alliance_boosts.time_mult(owner, "cave")))
    return minutes


def hatch_minutes(parent_a: Creature, parent_b: Creature, user: User | None = None) -> int:
    """Phase-2 (egg incubation) duration — keyed to BOTH parents' rarities, so a
    mythic+mythic pair waits much longer than a mythic+legendary one."""
    from game import alliance_boosts

    minutes = constants.egg_hatch_minutes(parent_a.rarity, parent_b.rarity)
    owner = user if user is not None else getattr(parent_a, "owner", None)
    if owner is not None:
        minutes = max(1, round(minutes * alliance_boosts.time_mult(owner, "cave")))
    return minutes


def dna_cost(parent_a: Creature, parent_b: Creature, user: User | None = None) -> int:
    from game.buildings import main_hall_level

    hall = main_hall_level(user) if user is not None else None
    return constants.cave_dna_cost(parent_a.rarity, parent_b.rarity, hall)


def _power(creature: Creature) -> int:
    from game.creature import creature_power

    return creature_power(creature)


def offspring_rarities(parent_a: Creature, parent_b: Creature) -> dict:
    """(top, fallback, p_top) for this pairing. The egg can never exceed the higher
    parent's rarity: same-rarity parents give 50/50 (that rarity vs one below), and
    mixed-rarity parents give 90% the LOWER rarity / 10% the higher one."""
    return constants.cave_offspring_rarities(parent_a.rarity, parent_b.rarity)


def top_chance(parent_a: Creature, parent_b: Creature) -> float:
    """Probability the egg lands at the pair's TOP rarity (see offspring_rarities)."""
    return offspring_rarities(parent_a, parent_b)["p_top"]


def active_eggs(user: User) -> list[Egg]:
    """Every egg this player has incubating right now (ordered soonest-first)."""
    return list(Egg.objects.filter(owner=user))


def preview(user: User, parent_a: Creature, parent_b: Creature) -> dict:
    """Everything the confirmation screen needs, without starting anything."""
    r = offspring_rarities(parent_a, parent_b)
    top, fallback, p_top = r["top"], r["fallback"], r["p_top"]
    return {
        "mating_minutes": mating_minutes(parent_a, parent_b, user),
        "hatch_minutes": hatch_minutes(parent_a, parent_b, user),
        "dna": dna_cost(parent_a, parent_b, user),
        "base_rarity": top,          # the top attainable rarity (never exceeded)
        "top_rarity": top,
        "fallback_rarity": fallback,  # what you get on a miss
        "top_chance": p_top,
        "same_element": parent_a.element == parent_b.element,
        "same_species": parent_a.name == parent_b.name,
        "finish_gems": constants.EGG_HATCH_DIAMOND_COST.get(top, constants.EGG_HATCH_DIAMOND_COST["common"]),
    }


@transaction.atomic
def start(user: User, parent_a: Creature, parent_b: Creature) -> BreedingJob:
    """Phase 1: send two parents into the cave to mate. They're locked until the
    mating timer finishes, at which point lay_egg() frees them and lays an egg."""
    # lock the player so a double-tapped «شروع» can't create two jobs / charge دی‌ان‌ای
    # twice: the second call blocks here, then sees the job the first created and bounces
    user = User.objects.select_for_update().get(id=user.id)
    assert_available(user)
    if parent_a.id == parent_b.id:
        raise GameError("دو هیولای متفاوت انتخاب کن — یه هیولا نمی‌تونه با خودش جفت بشه.")
    from game.subscription import get_subscription_tier

    max_jobs = 2 if get_subscription_tier(user) == "gold" else 1
    if BreedingJob.objects.filter(owner=user).count() >= max_jobs:
        raise GameError(
            f"ظرفیت غار هیولا پر است ({max_jobs} جفت همزمان). صبر کن تخم بذارن، بعد جفت بعدی رو بفرست."
            + (" (با اشتراک طلایی می‌توانی تا ۲ جفت همزمان داشته باشی)" if max_jobs == 1 else "")
        )

    # both parents must be idle: not active, not mining, not already in the cave
    assert_free(user, parent_a, for_action="بفرستی توی غار هیولا")
    assert_free(user, parent_b, for_action="بفرستی توی غار هیولا")

    cost = dna_cost(parent_a, parent_b, user)
    if user.dna_fragments < cost:
        raise GameError(f"دی‌ان‌ای کافی نداری! این جفت‌گیری {cost:,} دی‌ان‌ای لازم داره.")
    user.dna_fragments -= cost
    user.save(update_fields=["dna_fragments"])

    minutes = mating_minutes(parent_a, parent_b, user)
    return BreedingJob.objects.create(
        owner=user,
        parent_a=parent_a,
        parent_b=parent_b,
        finishes_at=timezone.now() + datetime.timedelta(minutes=minutes),
    )


def ready(job: BreedingJob) -> bool:
    return timezone.now() >= job.finishes_at


def seconds_left(job: BreedingJob) -> int:
    return max(0, int((job.finishes_at - timezone.now()).total_seconds()))


def _lay_egg_from(user: User, job: BreedingJob) -> Egg:
    """Turn a finished mating job into an incubating egg and free the parents.

    The recipe (base rarity, upgrade odds, both parents, inherited level) is
    frozen onto the Egg here, so hatching later doesn't care what happens to the
    parents in the meantime."""
    parent_a, parent_b = job.parent_a, job.parent_b
    r = offspring_rarities(parent_a, parent_b)
    egg = Egg.objects.create(
        owner=user,
        from_cave=True,
        same_rarity=parent_a.rarity == parent_b.rarity and r["top"] != r["fallback"],
        base_rarity=r["top"],           # the TOP attainable rarity (never exceeded)
        upgrade_chance=r["p_top"],      # P(hit the top); otherwise → fallback_rarity
        fallback_rarity=r["fallback"],  # what it becomes on a miss (the lower parent, or one tier down)
        parent_a_name=parent_a.name,
        parent_a_element=parent_a.element,
        parent_b_name=parent_b.name,
        parent_b_element=parent_b.element,
        # the newborn inherits NOTHING from its parents' training — it hatches at level
        # 1 and must be raised from scratch, like any fresh creature (only its species/
        # element and the bred rarity come from the parents, which IS the cave mechanic).
        inherit_level=1,
        finishes_at=timezone.now() + datetime.timedelta(
            minutes=hatch_minutes(parent_a, parent_b, user)
        ),
    )
    job.delete()  # frees both parents — the cave is open again
    return egg


@transaction.atomic
def lay_egg(user: User, job_id: int | None = None) -> Egg:
    """Phase 1 → 2: the mating is done, so lay the egg and free the parents."""
    # lock the player: a double-tapped «برداشتن تخم» must not lay two eggs from one job
    user = User.objects.select_for_update().get(id=user.id)
    if job_id is not None:
        job = BreedingJob.objects.filter(id=job_id, owner=user).select_related("parent_a", "parent_b").first()
    else:
        job = active_job(user)
    if job is None:
        raise GameError("هیچ جفتی توی غار نیست.")
    if not ready(job):
        raise GameError("هنوز جفت‌گیری تموم نشده — صبر کن تایمرش تموم بشه.")
    return _lay_egg_from(user, job)


def egg_ready(egg: Egg) -> bool:
    return timezone.now() >= egg.finishes_at


def egg_seconds_left(egg: Egg) -> int:
    return max(0, int((egg.finishes_at - timezone.now()).total_seconds()))


@transaction.atomic
def hatch(user: User, egg_id: int) -> tuple[Creature, dict]:
    """Phase 2 → done: hatch a ready egg into a creature. The rarity/species roll
    happens HERE, from the recipe frozen on the egg — that's what keeps the egg's
    contents a genuine mystery until this moment."""
    # lock the egg row so a double-tapped «باز کردن تخم» can't hatch one egg into two
    # creatures: the second call blocks, then finds the egg already gone and bounces.
    egg = Egg.objects.select_for_update().filter(id=egg_id, owner=user).first()
    if egg is None:
        raise GameError("این تخم پیدا نشد.")
    if not egg_ready(egg):
        raise GameError("تخم هنوز سر باز نکرده — صبر کن تایمرش تموم بشه.")

    # egg.base_rarity is the TOP (max parent) rarity; hit it with prob upgrade_chance,
    # otherwise fall back to fallback_rarity (the lower parent, or — for legacy eggs
    # laid before that column existed — one tier below the top). Never exceeds the top.
    # the child is one of the two parent species, never a blend — `name` is the
    # fusion identity key, so a hybrid name would create an unfuseable species.
    # Picked BEFORE the rarity roll: a crystal/plasma newborn rolls at half the chance.
    if random.random() < 0.5:
        name, element = egg.parent_a_name, egg.parent_a_element
    else:
        name, element = egg.parent_b_name, egg.parent_b_element
    from game import events

    # «شمارنده‌ی شانس»: per rarity, same-rarity eggs only (see CAVE_PITY_MISSES)
    user = User.objects.select_for_update().get(id=user.id)
    pity = dict(user.cave_pity or {})
    key = egg.base_rarity
    pity_used = egg.same_rarity and int(pity.get(key, 0)) >= constants.CAVE_PITY_MISSES
    top_chance = constants.cave_top_chance_for_element(egg.upgrade_chance, element)
    hit_top = pity_used or random.random() < min(0.95, top_chance + events.cave_top_bonus())  # «هفته‌ی غار خوش‌شانس»
    fallback = egg.fallback_rarity or constants.prev_rarity(egg.base_rarity)
    rarity = egg.base_rarity if hit_top else fallback
    if egg.same_rarity:
        pity[key] = 0 if hit_top else int(pity.get(key, 0)) + 1
        user.cave_pity = pity
        user.save(update_fields=["cave_pity"])
    shell = constants.CAVE_SHELL_DUST.get(rarity, 0) if egg.from_cave else 0
    if shell:
        from game import forge_mats

        forge_mats.add(user, metal_dust=shell, source="cave")
    level = egg.inherit_level
    # canonical base stats keyed on rarity+level, so a hatchling matches every other
    # creature of the same rarity and level (no lineage-based divergence)
    canon = constants.canonical_base_stats(rarity, level)

    child = Creature.objects.create(
        owner=user,
        name=name,
        element=element,
        rarity=rarity,
        star_level=1,  # stars come only from fusion — the cave never grants them
        level=level,
        xp=0,
        base_hp=canon["base_hp"],
        base_atk=canon["base_atk"],
        base_def=canon["base_def"],
        base_spd=canon["base_spd"],
        is_active=False,  # single-active-creature rule
    )

    parents = (egg.parent_a_name, egg.parent_b_name)
    egg.delete()
    lab.award(user, "breeding")
    return child, {
        "base_rarity": egg.base_rarity,
        "rarity": rarity,
        "hit_top": hit_top,
        "level": level,
        "parents": parents,
        "pity_used": bool(pity_used),
        # misses still needed before a sure hit at this rarity (None: the egg doesn't count)
        "pity_left": (constants.CAVE_PITY_MISSES - pity[key]) if egg.same_rarity else None,
        "shell_dust": shell,
    }


# ══════════════════ «گرم کن» and «شمارنده‌ی شانس» ══════════════════
def warm_status(user: User) -> dict:
    """{used, left, wait, minutes}: today's «گرم کن» taps and seconds until the next one."""
    from game.daily import get_daily_count

    used = get_daily_count(user, "cave_warm")
    wait = 0
    if user.cave_warm_at is not None:
        nxt = user.cave_warm_at + datetime.timedelta(minutes=constants.CAVE_WARM_COOLDOWN_MINUTES)
        wait = max(0, int((nxt - timezone.now()).total_seconds()))
    return {"used": used, "left": max(0, constants.CAVE_WARM_DAILY - used), "daily": constants.CAVE_WARM_DAILY,
            "wait": wait, "minutes": constants.CAVE_WARM_MINUTES}


@transaction.atomic
def warm(user: User, job_id: int) -> BreedingJob:
    """«گرم کن»: take CAVE_WARM_MINUTES off a running mating — free, CAVE_WARM_DAILY a day,
    one every CAVE_WARM_COOLDOWN_MINUTES (per player, whichever pair)."""
    from game.daily import record_action

    user = User.objects.select_for_update().get(id=user.id)
    job = BreedingJob.objects.select_for_update().filter(id=job_id, owner=user).first()
    if job is None:
        raise GameError("این جفت توی غار نیست.")
    if ready(job):
        raise GameError("جفت‌گیری تموم شده؛ تخم رو بردار.")
    st = warm_status(user)
    if st["left"] <= 0:
        raise GameError(f"امروز {constants.CAVE_WARM_DAILY} بار غار رو گرم کردی. فردا دوباره!")
    if st["wait"] > 0:
        mins = (st["wait"] + 59) // 60
        h, m = divmod(mins, 60)
        when = f"{h} ساعت و {m} دقیقه" if h and m else f"{h} ساعت" if h else f"{m} دقیقه"
        raise GameError(f"غار هنوز گرمه! {when} دیگه دوباره گرمش کن.")
    now = timezone.now()
    job.finishes_at = max(now, job.finishes_at - datetime.timedelta(minutes=constants.CAVE_WARM_MINUTES))
    job.save(update_fields=["finishes_at"])
    user.cave_warm_at = now
    user.save(update_fields=["cave_warm_at"])
    record_action(user, "cave_warm")
    return job


def pity_count(user: User, rarity: str) -> int:
    """Same-rarity misses in a row at `rarity` (0..CAVE_PITY_MISSES)."""
    return min(constants.CAVE_PITY_MISSES, int((user.cave_pity or {}).get(rarity, 0)))


def pair_pity(user: User, parent_a: Creature, parent_b: Creature) -> dict | None:
    """The pity meter for a pair, or None when the pair doesn't count (mixed rarities,
    or a pair that can't miss)."""
    if parent_a.rarity != parent_b.rarity:
        return None
    r = offspring_rarities(parent_a, parent_b)
    if r["top"] == r["fallback"]:
        return None
    n = pity_count(user, r["top"])
    return {"rarity": r["top"], "count": n, "need": constants.CAVE_PITY_MISSES,
            "sure": n >= constants.CAVE_PITY_MISSES}


def cave_finish_price(job: BreedingJob) -> int:
    # cave rushing is a premium sink — 4× the base diamond-finish price (cave only)
    base = constants.diamond_finish_cost((job.finishes_at - timezone.now()).total_seconds())
    return base * constants.CAVE_FINISH_MULTIPLIER


def egg_finish_price(egg: Egg) -> int:
    """Diamonds to hatch this egg right now — priced from the time still left (like
    every other diamond-finish), so it drops as the egg incubates. The cave is a
    premium sink, so it's 4× the base finish price."""
    return constants.diamond_finish_cost(egg_seconds_left(egg)) * constants.CAVE_FINISH_MULTIPLIER


@transaction.atomic
def finish_cave_with_diamonds(user: User, job_id: int | None = None) -> Egg:
    """Pay diamonds to end the mating right now and lay the egg. Priced from the
    time still left, like every other diamond-finish in the game."""
    # lock the player so a double-tap can't charge diamonds twice / lay two eggs
    user = User.objects.select_for_update().get(id=user.id)
    if job_id is not None:
        job = BreedingJob.objects.filter(id=job_id, owner=user).select_related("parent_a", "parent_b").first()
    else:
        job = active_job(user)
    if job is None:
        raise GameError("هیچ جفتی توی غار نیست.")
    if ready(job):
        return _lay_egg_from(user, job)  # already done — just lay it, no charge
    cost = cave_finish_price(job)
    if user.diamonds < cost:
        raise GameError(f"الماس کافی نداری! فوری‌کردن جفت‌گیری {cost} الماس می‌خواد.")
    user.diamonds -= cost
    user.save(update_fields=["diamonds"])
    return _lay_egg_from(user, job)


@transaction.atomic
def finish_egg_with_diamonds(user: User, egg_id: int) -> Egg:
    """Pay diamonds to make an egg ready to hatch right now."""
    # lock BOTH the player (for the diamond charge) and the egg row, so a double-tap
    # can't charge twice
    user = User.objects.select_for_update().get(id=user.id)
    egg = Egg.objects.select_for_update().filter(id=egg_id, owner=user).first()
    if egg is None:
        raise GameError("این تخم پیدا نشد.")
    if egg_ready(egg):
        return egg
    cost = egg_finish_price(egg)
    if user.diamonds < cost:
        raise GameError(f"الماس کافی نداری! فوری‌کردن این تخم {cost} الماس می‌خواد.")
    user.diamonds -= cost
    egg.finishes_at = timezone.now()
    user.save(update_fields=["diamonds"])
    egg.save(update_fields=["finishes_at"])
    return egg


@transaction.atomic
def cancel(user: User, job_id: int | None = None) -> BreedingJob:
    """Abandon the mating in progress. The دی‌ان‌ای is not refunded — otherwise a
    player could park two creatures whenever they weren't using them and cancel
    for free. (Laid eggs can't be cancelled; they only hatch.)"""
    user = User.objects.select_for_update().get(id=user.id)
    if job_id is not None:
        job = BreedingJob.objects.filter(id=job_id, owner=user).first()
    else:
        job = active_job(user)
    if job is None:
        raise GameError("هیچ جفتی توی غار نیست.")
    job.delete()
    return job


def parent_candidates(user: User, exclude_id: int | None = None) -> list[Creature]:
    """Idle creatures eligible as a parent. Equipment is irrelevant here, but the
    caller often wants power, so sort by level like every other picker."""
    from game.workers import free_creatures

    return [c for c in free_creatures(user) if c.id != exclude_id]


def creature_power(creature: Creature) -> int:
    """Public helper so screens can rank candidates the same way the roll does."""
    from game.creature import creature_power as _cp

    return _cp(creature, get_equipped_items(creature))

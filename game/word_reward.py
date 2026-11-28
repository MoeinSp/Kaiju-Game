"""The periodic reward that group trigger words hand out.

Several words («جایزه», «کایجو», …) all lead here and share **one GLOBAL** cooldown
per player (stored on User.reward_ready_at, not per-group) — so adding the bot to
many groups no longer multiplies the payout, and cycling synonyms doesn't help
either. The cooldown is a fresh random 4–6 minutes chosen after each claim. Every
off-cooldown claim always pays out a (small) prize — no empty/blank results.

Prizes are small on purpose. This is a reason to keep the group alive, not an
income stream; the numbers sit well under what a few minutes of hunting pays, so
nobody is better off spamming a word than playing the game.
"""

from __future__ import annotations

import datetime
import random

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Group, User
from game import constants, lab
from game.daily import record_action

# The cooldown is a fresh RANDOM value in this window, chosen after every claim, and
# it's GLOBAL per player (stored on User, not per-group) — so being in 30 groups no
# longer means 30× the reward. Every off-cooldown claim always pays a prize.
COOLDOWN_MIN_SECONDS = 4 * 60
COOLDOWN_MAX_SECONDS = 6 * 60

# (weight, kind, low, high) — `kind` names the resource so the caller can render
# the right emoji without re-deriving it from the amount.
# No diamonds here any more — the group «جایزه» pays gold / دی‌ان‌ای / speed-up cards only
# (diamonds stay a deliberate, capped faucet via the رگه‌ی الماس drop). The old diamond
# weight was folded into coins.
PRIZES: tuple[tuple[int, str, int, int], ...] = (
    (48, "coins", 120, 400),
    (24, "dna", 6, 22),
    (10, "speedup", 0, 0),   # minutes chosen from SPEEDUP_CHOICES below
    (10, "food", 0, 0),      # a live animal to feed a kaiju — tier from FOOD_TIER_CHOICES
    (8, "jackpot", 700, 1600),  # gold, but announced as a jackpot
)
SPEEDUP_CHOICES: tuple[tuple[int, int], ...] = ((1, 55), (5, 33), (30, 12))  # (minutes, weight)
# «غذای هیولا» drop: mostly the small animal, rarely the big one (so it's a nice-but-not-
# spammy bonus). tiers are the keys of constants.XP_CAPSULES.
FOOD_TIER_CHOICES: tuple[tuple[str, int], ...] = (("small", 72), ("medium", 24), ("large", 4))

PRIZE_LABELS = {
    "coins": "طلا",
    "dna": "دی‌ان‌ای",
    "diamonds": "الماس",
    "speedup": "کارت سرعت",
    "jackpot": "جکپات طلا",
    "food": "غذای هیولا",
}


def seconds_left(user: User) -> int:
    """0 when the player may claim right now (global, across every group)."""
    if user.reward_ready_at is None:
        return 0
    return max(0, int((user.reward_ready_at - timezone.now()).total_seconds()))


def _reward_scale(user: User) -> float:
    """Multiplier that scales the gold/دی‌ان‌ای/jackpot reward by the player's strength —
    lab level and (heavily) their active creature's power — so «جایزه» stays worthwhile
    for strong players instead of paying the same tiny flat amount to everyone."""
    from bio_lab.repository import get_active_creature
    from game.creature import battle_stats
    from game.equipment import get_equipped_items
    from game.lab import reward_level

    c = get_active_creature(user)
    power = 0
    if c is not None:
        s = battle_stats(c, get_equipped_items(c))   # card-power stats: gear + equipment powers count
        power = round(s["hp"] + s["atk"] + s["def"] + s["spd"])
    return 1 + reward_level(user) * 0.06 + power * 0.0025


def _roll_prize(user: User) -> tuple[str, int, int, str | None]:
    kind = random.choices([p[1] for p in PRIZES], weights=[p[0] for p in PRIZES], k=1)[0]
    low, high = next((lo, hi) for _w, k, lo, hi in PRIZES if k == kind)
    amount = random.randint(low, high) if high else 0
    # gold / دی‌ان‌ای / jackpot scale with the player's power; speed-up cards & food don't
    if kind in ("coins", "jackpot", "dna"):
        amount = round(amount * _reward_scale(user))
        if kind == "jackpot":
            amount = min(amount, constants.JACKPOT_DROP_MAX_COINS)
    minutes = 0
    food_tier = None
    if kind in ("coins", "jackpot"):
        user.coins += amount
        user.save(update_fields=["coins"])
    elif kind == "dna":
        user.dna_fragments += amount
        user.save(update_fields=["dna_fragments"])
    elif kind == "diamonds":
        user.diamonds += amount
        user.save(update_fields=["diamonds"])
    elif kind == "speedup":
        from game.buildings import grant_speedup_card

        minutes = random.choices(
            [m for m, _w in SPEEDUP_CHOICES], weights=[w for _m, w in SPEEDUP_CHOICES], k=1
        )[0]
        grant_speedup_card(user, minutes, count=1)
    elif kind == "food":
        from game.creature import add_capsules

        food_tier = random.choices(
            [t for t, _w in FOOD_TIER_CHOICES], weights=[w for _t, w in FOOD_TIER_CHOICES], k=1
        )[0]
        add_capsules(user, food_tier, 1)
        user.save(update_fields=["xp_capsules"])
        amount = 1
    return kind, amount, minutes, food_tier


@transaction.atomic
def claim(user: User, group: Group | None = None) -> dict:
    """Try to claim the word reward.

    Returns {"ok": False, "seconds_left": int} while on cooldown. Otherwise starts a
    fresh random cooldown and returns {"ok": True, "won": bool, "next_wait": int, ...};
    on a win it also carries kind/amount/minutes/count/lab_up. `group` is accepted
    for call-site compatibility but no longer affects the (now global) cooldown.
    """
    # lock the row so two near-simultaneous messages can't both pass the cooldown
    user = User.objects.select_for_update().get(id=user.id)
    remaining = seconds_left(user)
    if remaining > 0:
        return {"ok": False, "seconds_left": remaining}

    next_wait = random.randint(COOLDOWN_MIN_SECONDS, COOLDOWN_MAX_SECONDS)
    user.reward_ready_at = timezone.now() + datetime.timedelta(seconds=next_wait)

    record_action(user, "word_reward")  # for the admin cheat-finder's daily counts

    # every off-cooldown claim pays out — no empty results
    kind, amount, minutes, food_tier = _roll_prize(user)
    user.reward_total_claims += 1
    user.save(update_fields=["reward_ready_at", "reward_total_claims"])
    lab_up = lab.add_lab_xp(user, 3)
    return {
        "ok": True,
        "won": True,
        "kind": kind,
        "amount": amount,
        "minutes": minutes,
        "food_tier": food_tier,
        "count": user.reward_total_claims,
        "lab_up": lab_up,
        "next_wait": next_wait,
    }

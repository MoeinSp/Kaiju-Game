"""«🧭 مأموریت اعزامی» — send IDLE creatures away on timed missions (2 / 6 / 12 hours)
and come back later to collect the loot.

The design goals, in order:

* **Give the rest of the collection a job.** Hunts, the arena and the tower only ever use
  the active creature; everything else sat in the collection. A mission takes any idle
  creature, so breeding/keeping more than one good kaiju now pays.
* **A reason to come back.** Missions run on real-time timers (lazy — no background job
  resolves them; the reward is frozen at dispatch and paid on collect).
* **Limited, never a second hunt.** A fixed number of offers per day, a couple of slots,
  and rewards sized to a real but secondary share of a day's hunting (see HOURS_SHARE).

Rules:

* Every player gets OFFERS_PER_DAY offers per game day (Asia/Tehran), generated from
  (user id, day) — deterministic, so the board is stable all day with no storage. Each
  offer can be taken once.
* A mission needs ONE idle creature (game.workers.assert_free — the same one-job rule as
  mines and the cave) that meets the offer's minimum rarity. Sending the offer's
  PREFERRED element pays ELEMENT_MATCH_BONUS more — a soft requirement, never a wall.
* The reward scales with the creature's power at dispatch and is FROZEN then, so nothing
  the player does mid-mission changes it. A hidden bonus item may be rolled too.
* The creature is busy until the mission is collected or cancelled (cancel = no reward,
  the offer becomes available again).
"""

from __future__ import annotations

import datetime
import random

from django.db import IntegrityError, transaction
from django.utils import timezone

from bio_lab.models import Creature, DispatchMission, User
from bio_lab.repository import creature_name, lock_row
from game import constants
from game.creature import GameError, add_capsules, add_xp, creature_power
from game.rewards import Calc
from game.daily import today_str
from game.emoji import get_emoji

# ── «🧭 پایگاه اعزام» (building `dispatch_hq`) ─────────────────────────────────
# Dispatch works WITHOUT the building (level 0: one slot, a short board) — the building
# is how a player grows it. Index = building level 0..5.
HQ_BUILDING = "dispatch_hq"
HQ_SLOTS = (1, 2, 2, 3, 3, 4)                 # missions running at once
HQ_OFFERS = (3, 4, 5, 6, 6, 7)                # offers on the daily board
HQ_REWARD_BONUS = (0.0, 0.0, 0.10, 0.20, 0.30, 0.40)  # extra gold/دی‌ان‌ای on every mission
HQ_BONUS_CHANCE_ADD = (0.0, 0.0, 0.0, 0.0, 0.10, 0.10)  # extra chance of the surprise item
HQ_LONG_MISSION_LEVEL = 3                     # the 24-hour mission appears from here
HQ_SPECIAL_LEVEL = 5                          # one «ویژه» mission a day pays double
SPECIAL_REWARD_MULT = 2.0
SLOTS_SUBSCRIBER_EXTRA = 1  # any active subscription adds one slot

OFFERS_PER_DAY = HQ_OFFERS[-1]  # size of the MASTER board (what a level-5 HQ shows)
DURATIONS = (2, 6, 12, 24)
# The master board, by index. A player sees its first HQ_OFFERS[level] entries, so the
# board only ever GROWS when the building is upgraded mid-day and an offer keeps its
# index (the index is what «already taken today» is recorded against). The 24-hour one
# sits at index 5 = the first offer the level-3 HQ adds.
_MASTER_DURATIONS = (2, 6, 12, 2, 6, 24, 12)

# Size of a mission by its hours, as shares of the engine's «dispatch» prize (game/rewards.py: the
# 6-hour gold mission, about 4.4 hunts of the kaiju that is sent). Raised ~2.5-3x on 2026-10-08: at
# the old values a 2-hour mission paid ONE hunt and the whole daily board ~12% of a day's hunting. The
# short missions got the biggest raise: they bring a player back several times a day. A full level-5
# board is roughly 30% of a day's hunting.
HOURS_SHARE = {2: 1.30 / 3, 6: 1.0, 12: 1.5, 24: 6.50 / 3}
MIN_COINS = 50

# what a mission is «about» → (gold share, دی‌ان‌ای share) of the base
_FOCUS = {
    "gold": (1.00, 0.40),
    "dna": (0.40, 1.60),
    "mixed": (0.75, 1.00),
}

ELEMENT_MATCH_BONUS = 0.25
XP_PER_HOUR = 12

# chance of a hidden bonus item, by duration
BONUS_CHANCE = {2: 0.10, 6: 0.25, 12: 0.45, 24: 0.60}
_BONUS_DIAMONDS = {2: (1, 3), 6: (2, 6), 12: (4, 10), 24: (6, 14)}
_BONUS_CAPSULE = {2: ("small", 2), 6: ("medium", 1), 12: ("medium", 2), 24: ("large", 1)}
_BONUS_SPEEDUP = {2: 5, 6: 15, 12: 30, 24: 60}

# (key, emoji, title, flavor, focus)
TEMPLATES = (
    ("ruins", "🏛", "کاوش خرابه‌های باستانی", "زیر ستون‌های شکسته هنوز گنج‌هایی جا مونده.", "gold"),
    ("mine", "⛏", "حفاری رگه‌ی گمشده", "یه رگه‌ی طلای دست‌نخورده توی دل کوه پیدا شده.", "gold"),
    ("caravan", "🐪", "اسکورت کاروان بازرگان", "بازرگان‌ها برای عبور امن از دره پول خوبی می‌دن.", "gold"),
    ("wreck", "⚓", "غواصی در لاشه‌ی کشتی", "یه کشتی غرق‌شده با صندوق‌های سالم، کف دریاچه‌ست.", "gold"),
    ("swamp", "🧪", "نمونه‌برداری از مرداب", "مرداب سمی پر از بافت‌های زنده‌ی کمیابه.", "dna"),
    ("nest", "🪺", "جست‌وجوی لانه‌ی وحشی", "توی لانه‌های رهاشده پوسته و ژن تازه پیدا می‌شه.", "dna"),
    ("fossil", "🦴", "بیرون‌کشیدن فسیل کهن", "فسیل یه غول باستانی زیر یخ‌ها مونده.", "dna"),
    ("patrol", "🛡", "گشت‌زنی مرز پایگاه", "یه دور کامل دور پایگاه؛ هر چی سر راه بود مال تو.", "mixed"),
    ("crater", "☄️", "بررسی دهانه‌ی شهاب‌سنگ", "شهاب‌سنگ تازه‌ای افتاده؛ فلز و نمونه هر دو داره.", "mixed"),
    ("forest", "🌲", "شکار آرام در جنگل مه‌آلود", "یه گشت بی‌سروصدا لای درخت‌های کهن‌سال.", "mixed"),
)
_TEMPLATE_BY_KEY = {t[0]: t for t in TEMPLATES}
# title → the place alone, for its button
SHORT_TITLES = dict(zip((t[2] for t in TEMPLATES), (
    "خرابه‌های باستانی", "رگه‌ی گمشده", "کاروان بازرگان", "لاشه‌ی کشتی", "مرداب", "لانه‌ی وحشی", "فسیل کهن",
    "مرز پایگاه", "شهاب‌سنگ", "جنگل مه‌آلود"), strict=True))

# minimum rarity an offer may ask for, by duration (picked per offer from these)
_MIN_RARITY_OPTIONS = {
    2: ("common",),
    6: ("common", "rare"),
    12: ("rare", "epic"),
    24: ("rare", "epic"),
}


def hq_level(user: User) -> int:
    from game.buildings import building_level

    return max(0, min(len(HQ_SLOTS) - 1, building_level(user, HQ_BUILDING)))


def slots(user: User, level: int | None = None) -> int:
    from game.subscription import is_subscription_active

    level = hq_level(user) if level is None else level
    from game import relics

    return (HQ_SLOTS[level] + (SLOTS_SUBSCRIBER_EXTRA if is_subscription_active(user) else 0)
            + relics.bonus(user, "compass"))  # «قطب‌نمای کهن» (dungeon relic)


def bonus_chance(hours: int, level: int) -> float:
    from game import events

    return min(0.95, (BONUS_CHANCE[hours] + HQ_BONUS_CHANCE_ADD[level]) * events.dispatch_surprise_mult())


def real_seconds(hours: int) -> int:
    """How long an `hours`-hour mission really takes right now («هفته‌ی اعزام سریع» halves it)."""
    from game import events

    return int(hours * 3600 * events.dispatch_time_mult())


def hq_perks_text(level: int) -> str:
    """What the HQ gives at `level`, and what the next level adds — for the building card."""
    def line(lv: int) -> str:
        parts = [f"{HQ_SLOTS[lv]} جایگاه", f"{HQ_OFFERS[lv]} مأموریت در روز"]
        if HQ_REWARD_BONUS[lv]:
            parts.append(f"+{int(HQ_REWARD_BONUS[lv] * 100)}٪ جایزه")
        if lv >= HQ_LONG_MISSION_LEVEL:
            parts.append("مأموریت ۲۴ ساعته")
        if HQ_BONUS_CHANCE_ADD[lv]:
            parts.append(f"+{int(HQ_BONUS_CHANCE_ADD[lv] * 100)}٪ شانس جایزه‌ی شگفتی")
        if lv >= HQ_SPECIAL_LEVEL:
            parts.append("روزی یک مأموریتِ ویژه (جایزه ×۲)")
        return " · ".join(parts)

    level = max(0, min(len(HQ_SLOTS) - 1, level))
    out = [f"🧭 الان: {line(level)}"]
    if level < len(HQ_SLOTS) - 1:
        out.append(f"🔼 سطح بعد: {line(level + 1)}")
    return "\n".join(out)


def hq_perks_brief(level: int) -> list[str]:
    """The same for a group card: only the numbers."""
    def line(lv: int) -> str:
        parts = [f"{HQ_SLOTS[lv]} جایگاه", f"{HQ_OFFERS[lv]} مأموریت"]
        if HQ_REWARD_BONUS[lv]:
            parts.append(f"+{int(HQ_REWARD_BONUS[lv] * 100)}٪ جایزه")
        if lv == HQ_LONG_MISSION_LEVEL:
            parts.append("مأموریت 24 ساعته")
        if lv >= HQ_SPECIAL_LEVEL:
            parts.append("روزی 1 ویژه (×2)")
        return " · ".join(parts)

    level = max(0, min(len(HQ_SLOTS) - 1, level))
    return [f"الان: {line(level)}"] + ([f"بعدی: {line(level + 1)}"] if level < len(HQ_SLOTS) - 1 else [])


def _taken_idxs(user: User, day: str) -> set[int]:
    return set(
        DispatchMission.objects.filter(owner=user, offer_day=day).values_list("offer_idx", flat=True)
    )


def offers_for(user: User, day: str | None = None, level: int | None = None) -> list[dict]:
    """Today's board for this player. Pure function of (user id, day) plus which offers
    were already taken — the same list every time it's opened that day."""
    day = day or today_str()
    level = hq_level(user) if level is None else level
    rng = random.Random(f"dispatch:{user.id}:{day}")
    templates = rng.sample(TEMPLATES, k=OFFERS_PER_DAY)
    special_idx = rng.randrange(OFFERS_PER_DAY)  # today's «ویژه» mission (level-5 HQ only)
    taken = _taken_idxs(user, day)
    out = []
    for idx, (hours, tpl) in enumerate(zip(_MASTER_DURATIONS, templates)):
        key, emoji, title, flavor, focus = tpl
        offer_element = rng.choice(constants.ELEMENTS)
        offer_rarity = rng.choice(_MIN_RARITY_OPTIONS[hours])
        if idx >= HQ_OFFERS[level]:
            continue  # the RNG above is still consumed, so every offer is the same at any level
        out.append({
            "idx": idx,
            "day": day,
            "key": key,
            "emoji": emoji,
            "title": title,
            "flavor": flavor,
            "focus": focus,
            "hours": hours,
            "element": offer_element,
            "min_rarity": offer_rarity,
            "taken": idx in taken,
            "special": level >= HQ_SPECIAL_LEVEL and idx == special_idx,
            "hq_level": level,
        })
    return out


def get_offer(user: User, idx: int, day: str | None = None) -> dict:
    for offer in offers_for(user, day):
        if offer["idx"] == idx:
            return offer
    raise GameError("این مأموریت دیگه توی فهرست امروز نیست.")


def active_missions(user: User) -> list[DispatchMission]:
    return list(
        DispatchMission.objects.filter(owner=user, status=DispatchMission.ACTIVE)
        .select_related("creature")
        .order_by("finishes_at", "id")
    )


def is_ready(mission: DispatchMission) -> bool:
    return mission.finishes_at <= timezone.now()


def seconds_left(mission: DispatchMission) -> int:
    return max(0, int((mission.finishes_at - timezone.now()).total_seconds()))


def meets_rarity(creature: Creature, offer: dict) -> bool:
    order = constants.RARITY_ORDER
    return order.index(creature.rarity) >= order.index(offer["min_rarity"])


def eligible_creatures(user: User, offer: dict) -> list[Creature]:
    """Idle creatures that may take this offer — rarest/strongest first (the order
    game.workers.free_creatures already uses for every picker)."""
    from game.workers import free_creatures

    return [c for c in free_creatures(user) if meets_rarity(c, offer)]


def _power_of(user: User, creature: Creature) -> int:
    from game import research
    from game.equipment import get_equipped_items

    research.attach_research(user, creature)
    return creature_power(creature, get_equipped_items(creature))


def preview_rewards(user: User, offer: dict, creatures: list[Creature]) -> dict[int, dict]:
    """preview_reward() for a whole picker page in TWO queries (research + all the gear)
    instead of two per creature — the picker used to fire 1,600 queries for a big roster."""
    from game import research
    from game.equipment import equipped_items_map

    research.attach_research(user, creatures)
    gear = equipped_items_map(creatures)
    return {c.id: preview_reward(user, offer, c, power=creature_power(c, gear[c.id])) for c in creatures}


def preview_reward(user: User, offer: dict, creature: Creature, power: int | None = None) -> dict:
    """The guaranteed part of the reward if `creature` takes `offer` right now (the
    hidden bonus item is rolled at dispatch and only revealed on collect)."""
    if power is None:
        power = _power_of(user, creature)
    hours = offer["hours"]
    gold_share, dna_share = _FOCUS[offer["focus"]]
    match = creature.element == offer["element"]
    level = offer.get("hq_level", 0)
    mult = (1 + (ELEMENT_MATCH_BONUS if match else 0)) * (1 + HQ_REWARD_BONUS[level])
    if offer.get("special"):
        mult *= SPECIAL_REWARD_MULT
    calc, share = Calc(power), HOURS_SHARE[hours] * mult
    return {
        "coins": max(MIN_COINS, calc.gold("dispatch", share * gold_share)),
        "dna": max(1, calc.dna("dispatch", share * dna_share)),
        "xp": XP_PER_HOUR * hours,
        "power": power,
        "element_match": match,
    }


def _roll_bonus(hours: int, level: int = 0) -> dict:
    if random.random() >= bonus_chance(hours, level):
        return {}
    kind = random.choices(("diamonds", "capsule", "speedup"), weights=(40, 35, 25), k=1)[0]
    if kind == "diamonds":
        return {"diamonds": random.randint(*_BONUS_DIAMONDS[hours])}
    if kind == "capsule":
        tier, count = _BONUS_CAPSULE[hours]
        return {"capsule": tier, "capsule_count": count}
    return {"speedup": _BONUS_SPEEDUP[hours]}


@transaction.atomic
def start(user: User, offer_idx: int, creature_id: int) -> DispatchMission:
    """Dispatch one idle creature on today's offer `offer_idx`."""
    from game.workers import assert_free

    lock_row(user)  # the player row is the mutex for slots + «offer taken once»
    offer = get_offer(user, offer_idx)
    if offer["taken"]:
        raise GameError("این مأموریت رو امروز قبلاً فرستادی.")
    active = DispatchMission.objects.filter(owner=user, status=DispatchMission.ACTIVE).count()
    if active >= slots(user):
        raise GameError(
            f"هر {slots(user)} جایگاه اعزامت پره. صبر کن یکی برگرده یا جایزه‌ی آماده رو بگیر."
        )
    creature = Creature.objects.select_for_update().filter(id=creature_id, owner=user).first()
    if creature is None:
        raise GameError("این هیولا توی کلکسیون تو نیست.")
    assert_free(user, creature, for_action="بفرستی مأموریت")
    if not meets_rarity(creature, offer):
        need = constants.RARITY_LABELS[offer["min_rarity"]]
        raise GameError(f"این مأموریت حداقل یه هیولای {need} می‌خواد.")

    reward = preview_reward(user, offer, creature)
    reward.update(_roll_bonus(offer["hours"], offer["hq_level"]))
    try:
        with transaction.atomic():
            return DispatchMission.objects.create(
                owner=user,
                creature=creature,
                offer_day=offer["day"],
                offer_idx=offer["idx"],
                template_key=offer["key"],
                hours=offer["hours"],
                reward=reward,
                finishes_at=timezone.now() + datetime.timedelta(seconds=real_seconds(offer["hours"])),
            )
    except IntegrityError:
        raise GameError("این مأموریت رو امروز قبلاً فرستادی.")


def _pay(user: User, mission: DispatchMission) -> dict:
    """Apply a finished mission's frozen reward to the (already locked) user."""
    from game.buildings import grant_speedup_card
    from game.ledger import record_gain

    reward = dict(mission.reward or {})
    coins, dna, diamonds = int(reward.get("coins", 0)), int(reward.get("dna", 0)), int(reward.get("diamonds", 0))
    user.coins += coins
    user.dna_fragments += dna
    user.diamonds += diamonds
    fields = ["coins", "dna_fragments", "diamonds"]
    if reward.get("capsule"):
        add_capsules(user, reward["capsule"], int(reward.get("capsule_count", 1)))
        fields.append("xp_capsules")
    user.save(update_fields=fields)
    if reward.get("speedup"):
        grant_speedup_card(user, int(reward["speedup"]), count=1)
    record_gain(user, "dispatch", coins=coins, dna=dna, diamonds=diamonds)
    # the weekly «۱۰ مأموریت اعزامی» counts missions that came back, not ones sent (a send can be cancelled)
    from game.daily import check_missions, record_action

    record_action(user, "dispatch_done")
    done = check_missions(user, "dispatch_done")

    levels = 0
    creature = mission.creature
    if creature is not None and reward.get("xp"):
        creature = Creature.objects.select_for_update().get(id=creature.id)
        levels = add_xp(creature, int(reward["xp"]))
        creature.save()
    mission.status = DispatchMission.COLLECTED
    mission.save(update_fields=["status"])
    return {"mission": mission, "reward": reward, "levels": levels, "creature": creature, "missions": done}


@transaction.atomic
def collect(user: User, mission_id: int) -> dict:
    lock_row(user)
    mission = (
        DispatchMission.objects.select_for_update()
        .filter(id=mission_id, owner=user, status=DispatchMission.ACTIVE)
        .select_related("creature")
        .first()
    )
    if mission is None:
        raise GameError("این مأموریت پیدا نشد یا جایزه‌ش قبلاً گرفته شده.")
    if not is_ready(mission):
        raise GameError("این مأموریت هنوز تموم نشده.")
    return _pay(user, mission)


@transaction.atomic
def collect_all(user: User) -> list[dict]:
    lock_row(user)
    ready = list(
        DispatchMission.objects.select_for_update()
        .filter(owner=user, status=DispatchMission.ACTIVE, finishes_at__lte=timezone.now())
        .select_related("creature")
        .order_by("finishes_at", "id")
    )
    return [_pay(user, m) for m in ready]


@transaction.atomic
def cancel(user: User, mission_id: int) -> None:
    """Call the creature back early: no reward, and the offer stays taken for today."""
    mission = (
        DispatchMission.objects.select_for_update()
        .filter(id=mission_id, owner=user, status=DispatchMission.ACTIVE)
        .first()
    )
    if mission is None:
        raise GameError("این مأموریت پیدا نشد.")
    if is_ready(mission):
        raise GameError("این مأموریت تموم شده — جایزه‌ش رو بگیر.")
    mission.status = DispatchMission.CANCELLED
    mission.save(update_fields=["status"])


def prune_old(user: User, keep_days: int = 7) -> None:
    """Finished rows only matter for «offer already taken today»; drop the old ones."""
    cutoff = (timezone.localdate() - datetime.timedelta(days=keep_days)).isoformat()
    DispatchMission.objects.filter(
        owner=user, status__in=(DispatchMission.COLLECTED, DispatchMission.CANCELLED), offer_day__lt=cutoff
    ).delete()


def template(mission_or_key) -> tuple:
    key = mission_or_key if isinstance(mission_or_key, str) else mission_or_key.template_key
    return _TEMPLATE_BY_KEY.get(key, TEMPLATES[0])


def reward_text(reward: dict, *, with_bonus: bool = True) -> str:
    parts = []
    if reward.get("coins"):
        parts.append(f"{get_emoji('coin')} <code>{int(reward['coins']):,}</code> طلا")
    if reward.get("dna"):
        parts.append(f"{get_emoji('dna')} <code>{int(reward['dna']):,}</code> دی‌ان‌ای")
    if reward.get("xp"):
        parts.append(f"{get_emoji('star')} <code>{int(reward['xp']):,}</code> تجربه")
    if with_bonus:
        if reward.get("diamonds"):
            parts.append(f"{get_emoji('diamond')} <code>{int(reward['diamonds'])}</code> الماس")
        if reward.get("capsule"):
            cap = constants.XP_CAPSULES[reward["capsule"]]
            parts.append(f"{cap['emoji']} <code>{int(reward.get('capsule_count', 1))}</code> {cap['label']}")
        if reward.get("speedup"):
            parts.append(f"⏩ کارت سرعت <code>{int(reward['speedup'])}</code> دقیقه‌ای")
    return " ┃ ".join(parts) or "—"


def bonus_text(reward: dict) -> str:
    """Only the «شگفتی» part of a reward (diamonds / food / speed-up card), spelled out."""
    parts = []
    if reward.get("diamonds"):
        parts.append(f"{get_emoji('diamond')} <code>{int(reward['diamonds'])}</code> الماس")
    if reward.get("capsule"):
        cap = constants.XP_CAPSULES[reward["capsule"]]
        parts.append(f"{cap['emoji']} <code>{int(reward.get('capsule_count', 1))}</code> {cap['label']}")
    if reward.get("speedup"):
        parts.append(f"⏩ کارت سرعت <code>{int(reward['speedup'])}</code> دقیقه‌ای")
    return " ┃ ".join(parts)


def has_bonus(reward: dict) -> bool:
    return bool(reward.get("diamonds") or reward.get("capsule") or reward.get("speedup"))


def collect_finished_notifications() -> list[tuple[int, str]]:
    """(user_id, text) for every mission that just finished — each is announced once.
    Called from game.notifications.collect_due (sync)."""
    out = []
    due = DispatchMission.objects.filter(
        status=DispatchMission.ACTIVE, notified=False, finishes_at__lte=timezone.now()
    ).select_related("owner", "creature")
    for mission in due:
        if mission.owner.notifications_on:
            _key, emoji, title, _flavor, _focus = template(mission)
            name = creature_name(mission.creature) if mission.creature_id else "هیولات"
            out.append((
                mission.owner_id,
                f"🧭 <b>{name} از مأموریت برگشت!</b>\n{emoji} {title} تموم شد؛ بیا جایزه‌ش رو بگیر.",
                "dispatch",
            ))
        mission.notified = True
        mission.save(update_fields=["notified"])
    return out

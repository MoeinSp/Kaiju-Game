"""«🎁 تقویم تازه‌وارد» — seven gifts on seven separate days for a new player.

On 2026-11-11, 88% of all players had never passed lab level 5: most stopped in the first
days. The calendar gives a reason to come back on day 2, 3 … 7, growing gifts and a
a guaranteed legendary kaiju on day 3 and a mythic one on day 7. Days don't have to be consecutive (a missed day doesn't
reset anything) — only one gift per game day (game.daily.today_str).

Who gets it: every player created after this shipped (User.newbie_eligible is set at
creation, bio_lab.repository.get_or_create_user), plus — once, by the migration — the
players who were still under lab level 5, so a returning early quitter gets it too.

A daily reminder (collect_reminders, from the 5-minute notification job) tells an eligible
player who played in the last few days that today's gift is waiting.
"""

from __future__ import annotations

import datetime

from django.db import transaction

from bio_lab.models import User
from bio_lab.repository import lock_row
from game.creature import GameError

# day → reward. Same shape as game/referral.py rewards, plus "creature": rarity.
DAYS = [
    {"coins": 20_000, "dna": 1_000, "diamonds": 10, "cards": [(30, 2)]},
    {"coins": 30_000, "dna": 1_500, "diamonds": 15, "cards": [(30, 1)]},
    {"coins": 40_000, "dna": 2_000, "diamonds": 20, "cards": [(60, 1)], "creature": "legendary"},
    {"coins": 50_000, "dna": 2_500, "diamonds": 25, "cards": [(30, 2)]},
    {"coins": 60_000, "dna": 3_000, "diamonds": 30, "cards": [(60, 1)]},
    {"coins": 80_000, "dna": 4_000, "diamonds": 40, "cards": [(60, 2)]},
    {"coins": 100_000, "dna": 5_000, "diamonds": 60, "creature": "mythic"},
]
TOTAL_DAYS = len(DAYS)

REMIND_ACTIVE_DAYS = 3      # remind only players seen in the last few days
REMIND_HOURS = (10, 22)     # local hours a reminder may go out


def _today() -> str:
    from game.daily import today_str

    return today_str()


def _kaiju(rarity: str, bold: bool = False) -> str:
    from game import constants

    label = constants.RARITY_LABELS.get(rarity, rarity)
    icon, _, word = label.partition(" ")
    name = f"کایجوی {word or label}"
    return f"{icon} <b>{name}</b>" if bold else f"{icon} {name}"


def reward_parts(reward: dict) -> tuple[list[str], list[str]]:
    """(resources, extras): «💎 20» «🪙 40 هزار» «🧬 2 هزار» / «⏩ 1 کارت سرعت 60 دقیقه»."""
    from game import ui

    res = []
    if reward.get("diamonds"):
        res.append(f"💎 {ui.short(reward['diamonds'], 10_000)}")
    if reward.get("coins"):
        res.append(f"🪙 {ui.short(reward['coins'], 10_000)}")
    if reward.get("dna"):
        res.append(f"🧬 {ui.short(reward['dna'], 1_000)}")
    extras = [f"⏩ {count} کارت سرعت {minutes} دقیقه" for minutes, count in reward.get("cards", [])]
    return res, extras


def reward_text(reward: dict) -> str:
    """The whole gift on one « · » line (reminders, the claim note)."""
    res, extras = reward_parts(reward)
    head = [_kaiju(reward["creature"])] if reward.get("creature") else []
    return " · ".join(head + res + extras)


def reward_lines(reward: dict) -> list[str]:
    """The gift as at most three short lines for the calendar (mobile width)."""
    res, extras = reward_parts(reward)
    out = []
    if reward.get("creature"):
        out.append(_kaiju(reward["creature"], bold=True))
    out.append(" · ".join(res))
    if extras:
        out.append(" · ".join(extras))
    return out


def state(user: User) -> dict:
    """{eligible, done (gifts taken), can_claim, next_day (1-based) or None, days: [...]}."""
    done = user.newbie_day or 0
    eligible = bool(user.newbie_eligible) and done < TOTAL_DAYS
    claimed_today = (user.newbie_last or "") == _today()
    return {
        "eligible": eligible,
        "done": done,
        "can_claim": eligible and not claimed_today,
        "claimed_today": claimed_today,
        "next_day": done + 1 if done < TOTAL_DAYS else None,
        "days": [{"day": i + 1, "reward": reward_text(r), "lines": reward_lines(r), "taken": i < done,
                  "big": "creature" in r}
                 for i, r in enumerate(DAYS)],
    }


@transaction.atomic
def claim(user: User) -> dict:
    """Take today's gift. Raises GameError when there's nothing to take today."""
    from game import lootbox
    from game.battlepass import _grant
    from game.buildings import grant_speedup_card
    from game.ledger import record_gain

    lock_row(user)
    user.refresh_from_db()
    st = state(user)
    if not st["eligible"]:
        raise GameError("تقویم تازه‌وارد برای تو تموم شده یا فعال نیست.")
    if not st["can_claim"]:
        raise GameError("هدیه‌ی امروز رو گرفتی! فردا برگرد تا هدیه‌ی روز بعد رو بگیری. 🎁")
    day = st["done"] + 1
    reward = DAYS[day - 1]
    claimed = User.objects.filter(id=user.id, newbie_day=st["done"]).exclude(newbie_last=_today()).update(
        newbie_day=day, newbie_last=_today())
    if not claimed:
        raise GameError("هدیه‌ی امروز رو گرفتی! فردا برگرد تا هدیه‌ی روز بعد رو بگیری. 🎁")
    user.refresh_from_db()
    _grant(user, {k: reward[k] for k in ("coins", "dna", "diamonds") if reward.get(k)})
    record_gain(user, "newbie", coins=reward.get("coins", 0), dna=reward.get("dna", 0),
                diamonds=reward.get("diamonds", 0))
    for minutes, count in reward.get("cards", []):
        grant_speedup_card(user, minutes, count=count)
    creature = None
    if reward.get("creature"):
        creature = lootbox._roll_creature(user, reward["creature"])
    return {"day": day, "reward": reward_text(reward), "creature": creature, "finished": day >= TOTAL_DAYS,
            "next": reward_text(DAYS[day]) if day < TOTAL_DAYS else None}


EGG_FROM, EGG_UNTIL, EGG_MAX = datetime.timedelta(hours=1), datetime.timedelta(days=2), 2


def collect_eggs() -> list[tuple]:
    """«Your egg is still waiting»: for whoever passed the start and left before the first egg (17% of the players of
    2026-12-24…29). Not in their first hour, once a day, twice at most. (user_id, text, "egg")."""
    from django.utils import timezone

    from bio_lab.models import DailyActionLog

    now = timezone.now()
    if not (REMIND_HOURS[0] <= timezone.localtime(now).hour < REMIND_HOURS[1]):
        return []
    ids = list(User.objects.filter(created_at__gte=now - EGG_UNTIL, created_at__lte=now - EGG_FROM, started_gate=True,
                                   notifications_on=True, is_banned=False, onboarding_completed=False, creatures__isnull=True)
               .filter(buildings__isnull=False).distinct().values_list("id", flat=True))   # buildings: they saw the egg
    if not ids:
        return []
    told: dict[int, list[str]] = {}
    for uid, day in DailyActionLog.objects.filter(user_id__in=ids, action="egg_nudge").values_list("user_id", "day"):
        told.setdefault(uid, []).append(day)
    today, out = _today(), []
    for uid in ids:
        days = told.get(uid, [])
        if today in days or len(days) >= EGG_MAX:
            continue
        DailyActionLog.objects.get_or_create(user_id=uid, action="egg_nudge", day=today, defaults={"count": 1})
        out.append((uid, "🥚 <b>تخمت هنوز داره می‌تپه…</b>\nیه کایجو پشت پوسته منتظرته. 3 تا ضربه بزن و ببین کدومه!", "egg"))
    return out


def collect_reminders() -> list[tuple]:
    """«today's gift is waiting» DMs — once a day per player, only in the day-time hours and
    only for players seen in the last REMIND_ACTIVE_DAYS days. (user_id, text, "newbie")."""
    from django.utils import timezone

    hour = timezone.localtime().hour
    if not (REMIND_HOURS[0] <= hour < REMIND_HOURS[1]):
        return []
    from game.fairplay import just_started_q

    today = _today()
    since = (timezone.localdate() - datetime.timedelta(days=REMIND_ACTIVE_DAYS)).isoformat()
    rows = (User.objects.filter(newbie_eligible=True, newbie_day__lt=TOTAL_DAYS, notifications_on=True,
                                is_banned=False, last_active_day__gte=since)
            .exclude(newbie_last=today).exclude(newbie_remind_day=today)
            .values_list("id", "newbie_day"))
    out = []
    ids = []
    young = set(User.objects.filter(just_started_q()).values_list("id", flat=True))
    for uid, done in rows:
        if uid in young:
            continue
        day = done + 1
        kaiju = DAYS[done].get("creature")
        if kaiju:
            from game import constants

            name = constants.RARITY_LABELS.get(kaiju, kaiju).split(" ", 1)[-1]   # «🔴 اساطیری» → «اساطیری»
            when = "امروز روز آخره" if day == TOTAL_DAYS else f"هدیه‌ی روز {day}"
            head = f"🦖 <b>{when} — یه کایجوی {name} منتظرته!</b>"
        else:
            head = f"🎁 <b>هدیه‌ی روز {day} تقویم تازه‌وارد منتظرته!</b>"
        out.append((uid, f"{head}\n{reward_text(DAYS[done])}\n<i>یه سر بزن و بگیرش — هر روز یه هدیه‌ی بزرگ‌تر.</i>", "newbie"))
        ids.append(uid)
    if ids:
        User.objects.filter(id__in=ids).update(newbie_remind_day=today)
    return out

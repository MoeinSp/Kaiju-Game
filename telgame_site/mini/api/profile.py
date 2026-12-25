"""Profile, collection, equipment list and the cup leaderboard (read-only)."""

import re
import time

from bio_lab.models import Building, Creature, Equipment, User
from game import constants
from telgame_site.mini.core import clean, creature_dict, creature_list, endpoint, equipment_img, hub_badges, meta

LEADERBOARD_SIZE = 50
PUT_OFF = re.compile(r"p_([a-z0-9_]+?)__([0-9]{1,5})")   # a window hidden until a day (merge_coach)


def _counts(user) -> dict:
    """Hall level, cup rank and collection sizes in one query."""
    from django.db.models import F, Func, IntegerField, OuterRef, Subquery

    def count(queryset):
        return Subquery(queryset.order_by().annotate(n=Func(F("pk"), function="COUNT")).values("n"),
                        output_field=IntegerField())

    row = User.objects.filter(pk=user.pk).values_list(
        count(User.objects.filter(is_banned=False, cup__gt=OuterRef("cup"))),
        count(Creature.objects.filter(owner_id=OuterRef("pk"))),
        count(Equipment.objects.filter(owner_id=OuterRef("pk"))),
        Subquery(Building.objects.filter(owner_id=OuterRef("pk"), building_type=constants.MAIN_BUILDING)
                 .order_by("pk").values("level")[:1]),
    ).first() or (0, 0, 0, 1)
    return {"ahead": row[0] or 0, "creatures": row[1] or 0, "equipment": row[2] or 0, "hall": max(1, row[3] or 1)}


@endpoint()
def me(request, user):
    from bio_lab.repository import get_active_creature
    from game import lab, research, tournament
    from game.subscription import get_subscription_info

    league = constants.league_for_cup(user.cup)
    active = get_active_creature(user)
    if active is not None:
        # same numbers as the collection: without this the card's power depended on whether
        # THIS worker process happened to have the player's research in its memory
        research.attach_research(user, [active])
    progress = lab.lab_progress(user)
    sub = get_subscription_info(user)
    counts = _counts(user)
    out = {
        "id": user.id,
        "lab_name": user.lab_name or "آزمایشگاه",
        "lab_level": lab.lab_level(user), "cup": tournament.open_for(user),
        "lab_progress": {"into": progress["into"], "span": progress["span"], "ratio": round(progress["ratio"], 4)},
        "league": {"name": league["name"], "key": league["key"]},
        "cup_rank": counts["ahead"] + 1,
        "hall_level": counts["hall"],
        "creatures": counts["creatures"],
        "equipment": counts["equipment"],
        "tower_floor": min(max(0, (user.mugen_tower_floor or 1) - 1), 100),  # tower ends at 100
        "streak": user.login_streak,
        "subscription": sub.get("tier_name") if sub.get("is_active") else None,
        "active": creature_dict(active) if active else None,
        "badges": hub_badges(user),
        "coach": list(user.coach_seen or []),   # coach marks already shown (05_fx.js K.coach)
        "fx_off": list(user.fx_off or []),      # animations switched off in «تنظیمات» (game/fx.py)
        "guided": guided_step(user),            # «حالت تازه‌کار»: story steps done, or None = show everything
    }
    from telgame_site.mini.guide import lesson_out

    out["lesson"] = lesson_out(user)   # the current step of the tutorial (98_guide.js), None when it is over
    if active:
        from game.skins import active as equipped_skin
        from telgame_site.mini.core import asset_img
        skin = equipped_skin(active)
        if skin:
            out["active"]["home_skin"] = skin
            out["active"]["serial"] = active.skin_serial or 0
            out["active"]["home_art"] = asset_img(f"kaijus/{skin}.jpg")
    # the label tables are written into the shell page; the app asks for `?meta=0`. They stay
    # the default so a copy of the app that was opened before a deploy keeps working.
    if request.GET.get("meta") != "0":
        out["meta"] = meta()
    return out


def guided_step(user) -> int | None:
    """Completed story steps for a player in «حالت تازه‌کار», else None (game/story.py)."""
    from game import story

    return story.guided_step(user)


@endpoint("POST", new_ok=True)
def first_egg(request, user, data):
    """«اولین تخم» in the app (owner 2026-12-11): the player chose the Mini App right after /start,
    so the starter kaiju hatches here — the same grant as the bot's «شکستن اولین تخم». A second
    call (double tap, a reload) gets the same kaiju back."""
    from django.db import transaction

    from bio_lab.repository import get_active_creature
    from game.buildings import get_or_create_buildings, grant_speedup_card
    from game.creature import create_starter_creature

    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        creature = get_active_creature(user)
        fresh = creature is None
        if fresh:
            creature = create_starter_creature(user)
            for minutes, count in constants.STARTING_SPEEDUP_CARDS.items():
                grant_speedup_card(user, minutes, count=count)
        get_or_create_buildings(user)
        if not user.onboarding_completed:
            user.onboarding_completed = True
            user.save(update_fields=["onboarding_completed"])
    return {"creature": creature_dict(creature), "fresh": fresh}


@endpoint()
def creatures(request, user):
    out = creature_list(user)
    out.sort(key=lambda d: (-int(d["active"]), -d["power"], d["id"]))
    return {"creatures": out}


@endpoint()
def equipment(request, user):
    from bio_lab.repository import creature_name
    from game.equipment import bonus_text, equipment_power

    order = {r: i for i, r in enumerate(constants.RARITY_ORDER)}
    out = []
    for it in Equipment.objects.filter(owner=user).select_related("equipped_on"):
        out.append({
            "id": it.id, "name": it.name, "slot": it.slot, "rarity": it.rarity, "level": it.level,
            "power": equipment_power(it), "bonus": clean(bonus_text(it)),
            "on": creature_name(it.equipped_on, mark=False) if it.equipped_on_id else None,
            "on_id": it.equipped_on_id,
            "img": equipment_img(it),
        })
    out.sort(key=lambda d: (-order.get(d["rarity"], 0), -d["level"], d["id"]))
    return {"equipment": out}


@endpoint()
def leaderboard(request, user):
    top = list(
        User.objects.filter(is_banned=False, cup__gt=0).order_by("-cup", "id")
        .values("id", "lab_name", "cup")[:LEADERBOARD_SIZE]
    )
    rows = []
    for rank, row in enumerate(top, start=1):
        league = constants.league_for_cup(row["cup"])
        rows.append({"rank": rank, "name": row["lab_name"] or "آزمایشگاه", "cup": row["cup"],
                     "league": league["key"], "league_name": league["name"], "me": row["id"] == user.id})
    return {
        "rows": rows,
        "me": {"rank": User.objects.filter(is_banned=False, cup__gt=user.cup).count() + 1, "cup": user.cup,
               "name": user.lab_name or "آزمایشگاه"},
    }


_RECYCLE_ORDER = ("low", "common", "rare", "epic", "legendary", "mythic")
_RECYCLE_LABELS = {"low": "معمولی و نایاب", "common": "معمولی", "rare": "نایاب", "epic": "حماسی",
                   "legendary": "افسانه‌ای", "mythic": "اساطیری"}


def _recycle_view(user) -> dict:
    from game.equipment import recycle_summary

    summary = recycle_summary(user)
    return {
        "groups": [{"key": k, "label": _RECYCLE_LABELS[k], "count": summary[k][0], "gold": summary[k][1]}
                   for k in _RECYCLE_ORDER if summary[k][0]],
        "values": [{"rarity": r, "gold": constants.EQUIP_RECYCLE_GOLD[r]} for r in constants.RARITY_ORDER],
        "level_bonus_pct": int(constants.EQUIP_RECYCLE_LEVEL_BONUS * 100),
    }


@endpoint()
def recycle_gold(request, user):
    """«بازیافت به طلا» (bot: inventory recycle_menu_callback) — what each group would pay."""
    return _recycle_view(user)


@endpoint("POST")
def recycle_gold_do(request, user, data):
    from game.equipment import RECYCLE_GROUPS, recycle_to_gold
    from telgame_site.mini.core import need_str

    group = need_str(data, "group", choices=tuple(RECYCLE_GROUPS))
    res = recycle_to_gold(user, group)
    return {"done": res, "recycle": _recycle_view(User.objects.get(pk=user.pk))}


@endpoint("POST")
def client_error(request, user, data):
    """A script error in the player's webview (core.js reports it once per message per session)."""
    import datetime

    from django.utils import timezone

    from bio_lab.models import MiniAppError
    from telgame_site.mini.core import record_error

    # at most a handful per player per minute — a looping error must not flood the table
    if MiniAppError.objects.filter(kind="client", user_id=user.id,
                                   created_at__gte=timezone.now() - datetime.timedelta(minutes=1)).count() < 5:
        screen = str(data.get("screen") or "")
        if "tgWebAppData" in screen or "hash%3D" in screen or "query_id" in screen:   # an old client sent its URL
            screen = ""
        record_error("client", user.id, screen[:120], str(data.get("message") or "?")[:300],
                     (str(data.get("stack") or "") + "\n" + str(data.get("ua") or ""))[:4000])
    return {"ok": True}


def merge_coach(seen: list, keys: list[str], today: int) -> list:
    """The saved list with `keys` added. A plain key is a lesson that was shown (at most 100 are kept).
    `p_<name>__<day>` is a window the player put off (05_fx.js K.later): hidden until that day
    (days since 1970). One per name, the newest wins; a day that has passed is dropped."""
    lessons = [k for k in seen if not PUT_OFF.fullmatch(k)]
    off = {m[1]: k for k in seen if (m := PUT_OFF.fullmatch(k))}
    for k in dict.fromkeys(keys):
        if m := PUT_OFF.fullmatch(k):
            off.pop(m[1], None)
            off[m[1]] = k
        elif k not in lessons and len(lessons) < 100:
            lessons.append(k)
    live = [k for k in off.values() if int(PUT_OFF.fullmatch(k)[2]) > today]
    return lessons + live[-30:]


@endpoint("POST")
def coach_seen(request, user, data):
    """Remember that a coach mark («راهنما») or the tour was shown, so it never comes back on any
    device. Takes `key` or `keys`. The row is locked: two saves at the same moment used to read the
    same old list and the later one dropped the other's key (the tour then came back)."""
    from django.db import transaction

    raw = data.get("keys") if isinstance(data.get("keys"), list) else [data.get("key")]
    keys = [str(k or "")[:40] for k in raw[:10]]
    keys = [k for k in keys if re.fullmatch(r"[a-z0-9_]{1,40}", k)]
    if not keys:
        return {"ok": False}
    with transaction.atomic():
        seen = list(User.objects.select_for_update().values_list("coach_seen", flat=True).get(pk=user.pk) or [])
        merged = merge_coach(seen, keys, int(time.time() // 86400))
        if merged != seen:
            User.objects.filter(pk=user.pk).update(coach_seen=merged)
    return {"ok": True}


routes = [
    ("me/", me),
    ("first_egg/", first_egg),
    ("coach/", coach_seen),
    ("client_error/", client_error),
    ("creatures/", creatures),
    ("equipment/", equipment),
    ("leaderboard/", leaderboard),
    ("recycle_gold/", recycle_gold),
    ("recycle_gold/do/", recycle_gold_do),
]

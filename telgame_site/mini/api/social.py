"""Alliance (read-mostly), the alliance rankings, the guide and the settings (notification
switches, lab rename). Thin adapters over game.alliance / game.raid / game.guide and the
profile helpers of the bot."""

from __future__ import annotations

import html
import re

from django.db import transaction

from bio_lab.models import Alliance, User
from bio_lab.repository import display_name, lab_name_taken, lock_row
from game import constants, fx
from telgame_site.mini.core import GameError, asset_img, clean, endpoint, need_int, need_str

# Mirrors bot.handlers.private.SECTION_HALL_REQ for the boards of this module (importing
# that module would load every bot handler into the web process).
_HALL_REQ = {"rank": 4, "alliance_league": 5, "raid_rank": 5}

# Mirrors bot.handlers.private.LAB_NAME_MAX_LEN / _INVISIBLE_CHARS / _clean_lab_name.
LAB_NAME_MAX_LEN = 32
_INVISIBLE_CHARS = dict.fromkeys(
    [0x200B, 0x200D, 0x200E, 0x200F, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0xFEFF, 0x00AD, 0x061C,
     0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069, 0x3164, 0x115F, 0x1160]
)


def _flag_img(al: Alliance):
    spec = al.flag if isinstance(al.flag, dict) and al.flag.get("style") else None
    if not spec:
        return None
    from game.alliance_flag import normalize, render_flag

    try:
        return asset_img(render_flag(normalize(spec, al.name)))
    except OSError:
        return None


def _text(value) -> str:
    """Game text (HTML-escaped names with a VIP badge, labels with emoji) → plain text."""
    return html.unescape(clean(value))


def _feature_img(name: str):
    from game.media import get_feature_image_path

    return asset_img(get_feature_image_path(name))


def _unlocked(user, action: str) -> tuple[bool, int]:
    """(open?, required hall level) — same rule as bot.gates.hall_gated."""
    from game import story
    from game.buildings import main_hall_level

    req = _HALL_REQ[action]
    return main_hall_level(user) >= req or story.active_cta_action(user) == action, req


# ── alliance ──────────────────────────────────────────────────────────────────
def _alliance_dict(user, al: Alliance) -> dict:
    from game import alliance as alliance_mod
    from game.raid import RAID_WEEKLY_MEMBERS_REWARDED, _joined_alliance_today, alliance_raid_members, get_active_boss

    info = alliance_mod.alliance_info(al)
    cups = dict(User.objects.filter(alliance_id=al.id).values_list("id", "cup"))
    members = [
        {"id": r["id"], "name": _text(r["name"]), "power": r["power"], "cup": cups.get(r["id"], 0),
         "role": "leader" if r["is_leader"] else "deputy" if r["is_deputy"] else "member", "me": r["id"] == user.id}
        for r in alliance_mod.member_roster(al)
    ]
    from game import alliance_boosts

    binfo = alliance_mod.buildings_info(al)
    buildings = [
        {"key": b["key"], "title": b["title"], "desc": b["desc"], "level": b["level"], "max_level": b["max_level"],
         "maxed": b["maxed"], "cost": b["cost"], "effect": b["effect"], "next_effect": b["next_effect"]}
        for b in binfo["buildings"]
    ]
    boost_panel = alliance_boosts.panel(user) or {}
    boosts = boost_panel.get("boosts", [])
    view = alliance_mod.war_view(user)
    war = None
    if view is not None:
        war = {
            "my_name": view["my_name"], "foe_name": view["foe_name"],
            "my_score": view["my_score"], "foe_score": view["foe_score"],
            "seconds_left": view["remaining_seconds"], "ended": view["ended"],
            "rallied": view["already_rallied"], "my_contribution": view["my_contribution"],
            "my_participants": view["my_participants"], "foe_participants": view["foe_participants"],
            "contributors": [{"name": _text(c["name"]), "power": c["power"], "me": c["user_id"] == user.id}
                             for c in view["contributors"]],
            "roster": {
                "total": view["roster"]["total"],
                "missing": view["roster"]["missing"],
                "participants": [{"name": _text(r["name"]), "power": r["power"], "me": r["user_id"] == user.id}
                                 for r in view["roster"]["participants"]],
                "non_participants": [{"name": _text(r["name"]), "power": r["power"], "me": r["user_id"] == user.id}
                                     for r in view["roster"]["non_participants"]],
            },
        }
    boss = get_active_boss(al.id)
    others = len(members) - 1
    return {
        "id": al.id,
        "name": info["name"],
        "role": alliance_mod._role_of(al, user.id),
        "leader": _text(display_name(info["leader"])) if info["leader"] else None,
        "deputy": _text(display_name(info["deputy"])) if info["deputy"] else None,
        "deputies": [_text(display_name(d)) for d in (info.get("deputies") or [])],
        "member_count": info["member_count"],
        "capacity": info["capacity"],
        "power": info["power"],
        "treasury": info["treasury_gold"],
        "members": members,
        "buildings": buildings,
        "vault_income": binfo["vault_income"],
        "boosts": boosts,
        "boost_cost": boost_panel.get("cost", alliance_boosts.BOOST_COST),
        "boost_members": boost_panel.get("members", info["member_count"]),
        "boost_tiers": boost_panel.get("tiers", []),
        "boost_hours": alliance_boosts.BOOST_HOURS,
        "boost_max_days": alliance_boosts.BOOST_MAX_DAYS,
        "boost_eligible": bool(boost_panel.get("eligible", True)),
        "boost_joined_today": bool(boost_panel.get("joined_today", False)),
        "can_buy_boost": bool(boost_panel.get("is_manager", False)),
        "war": war,
        "war_points": alliance_mod.perks_info(al)["war_points"],
        "war_week_bonus": alliance_mod.WAR_WINNER_TREASURY_BONUS,
        "war_member_gold": alliance_mod.war_member_gold(user),
        "war_active_min": alliance_mod.WAR_ACTIVE_MIN_POINTS,
        "war_chests": alliance_mod.unopened_war_chests(user),
        "war_chest_rule": {k: clean(alliance_mod.war_chest_text(*v)) for k, v in alliance_mod.WAR_CHESTS.items()},
        "raid": {
            "level": al.raid_level,
            "boss": ({"name": boss.name, "level": boss.level, "element": boss.element,
                      "hp": max(0, boss.current_hp), "max_hp": boss.max_hp} if boss else None),
            "top": [{"rank": m["rank"], "name": _text(m.get("lab") or m["name"]), "damage": m["damage"], "me": m["user_id"] == user.id}
                    for m in alliance_raid_members(al.id, RAID_WEEKLY_MEMBERS_REWARDED)],
        },
        "joined_today": _joined_alliance_today(user),
        "flag": al.flag or None,
        "flag_img": _flag_img(al),
        "can_edit_flag": alliance_mod._is_manager(user, al),
        "can_rename": al.leader_id == user.id,   # leader-only, like the bot's button
        "rename_cost": alliance_mod.ALLIANCE_RENAME_COST,
        # what leaving does (same cases as the bot's confirm screen)
        "leave": {
            "last_member": others <= 0,
            "is_leader": al.leader_id == user.id,
            "heir": "deputy" if alliance_mod.has_any_deputy(al) else "member",
        },
    }


@endpoint()
def alliance_panel(request, user):
    from config import get_bot_username
    from game import alliance as alliance_mod

    al = Alliance.objects.filter(id=user.alliance_id).first() if user.alliance_id else None
    from game.alliance_flag import catalog

    return {
        "banner": _feature_img("alliance"),
        "alliance": _alliance_dict(user, al) if al is not None else None,
        "flag_options": catalog(),
        "create_cost": alliance_mod.ALLIANCE_CREATE_COST,
        "bot": get_bot_username() or None,
        "coins": user.coins,
    }


def _flag_body(data, name: str) -> dict:
    from game.alliance_flag import CLOTHS, EMBLEMS, METALS, PATTERNS, STYLES, normalize

    return normalize({
        "style": need_str(data, "style", STYLES),
        "cloth": need_str(data, "cloth", CLOTHS),
        "metal": need_str(data, "metal", METALS),
        "emblem": need_str(data, "emblem", EMBLEMS),
        "pattern": need_str(data, "pattern", PATTERNS),
    }, name)


@endpoint("POST")
def alliance_flag_preview(request, user, data):
    from game.alliance_flag import catalog, render_flag

    al = Alliance.objects.filter(id=user.alliance_id).first() if user.alliance_id else None
    if al is None:
        raise GameError("اول باید عضو یه اتحاد باشی.")
    spec = _flag_body(data, al.name)
    return {"flag": spec, "img": asset_img(render_flag(spec)), "options": catalog()}


@endpoint("POST")
def alliance_flag_save(request, user, data):
    from game.alliance_flag import set_flag

    al = set_flag(user, _flag_body(data, ""))
    return {"flag": al.flag, "img": _flag_img(al)}


@endpoint("POST")
def alliance_deposit(request, user, data):
    from game.alliance import deposit_treasury

    amount = need_int(data, "amount", minimum=1, maximum=2_000_000_000)
    al = deposit_treasury(user, amount)
    return {"amount": amount, "treasury": al.treasury_gold, "name": al.name}


@endpoint("POST")
def alliance_boost_buy(request, user, data):
    """Leader/deputy buys a 24h alliance boost from the treasury (bot: ally_boost_ok)."""
    from game import alliance_boosts

    key = need_str(data, "key", alliance_boosts.BOOSTS)
    result = alliance_boosts.buy(user, key)
    panel = alliance_boosts.panel(user) or {}
    return {
        "key": result["key"],
        "title": result["title"],
        "treasury": result["treasury"],
        "extended": bool(result.get("extended")),
        "seconds_left": int(result.get("seconds_left") or alliance_boosts.BOOST_HOURS * 3600),
        "boosts": panel.get("boosts", []),
    }


@endpoint("POST")
def alliance_war_preview(request, user, data):
    """«شرکت در جنگ» confirm step — the kaiju rally_war would use (bot: war_rally_callback)."""
    from game import alliance as alliance_mod

    return alliance_mod.rally_preview(user)


@endpoint("POST")
def alliance_war_rally(request, user, data):
    """Join the one-day war with the strongest usable kaiju (bot: war_rally_go_callback)."""
    from game import alliance as alliance_mod

    result = alliance_mod.rally_war(user)
    return {
        "contribution": result["contribution"],
        "creature_name": _text(result["creature_name"]),
        "creature_power": result["creature_power"],
    }


@endpoint("POST")
def alliance_war_open(request, user, data):
    """«باز کردن جعبه‌های جنگ» — one-day war reward chests (bot: alliancewar.war_open_callback)."""
    from game import alliance as alliance_mod, worldboss
    from telgame_site.mini.core import creature_dict

    from game.arena_chests import mat_totals

    results = alliance_mod.open_war_chests(user)
    return {"count": len(results), "unopened": alliance_mod.unopened_war_chests(user),
            "coins": sum(r["coins"] for r in results), "dna": sum(r["dna"] for r in results),
            "diamonds": sum(r["diamonds"] for r in results), **mat_totals(results),
            "lines": [html.unescape(clean(worldboss._chest_line(r))) for r in results],
            "creatures": [creature_dict(r["creature"]) for r in results if r.get("creature") is not None]}


@endpoint("POST")
def alliance_leave(request, user, data):
    from game.alliance import leave_alliance

    leave_alliance(user)
    return {"left": True}


@endpoint("POST")
def alliance_rename(request, user, data):
    """«تغییر اسم اتحاد» — the bot's alliance_rename_start / _alliance_rename_check_sync
    rules; the same game.alliance.rename_alliance charges the diamonds.

    {name, dry: true} only validates and returns the cleaned name + the price (the confirm
    sheet); {name, cost} performs it (`cost` = the price the player confirmed)."""
    from game.alliance import ALLIANCE_RENAME_COST, rename_alliance

    raw = data.get("name")
    if not isinstance(raw, str):
        raise GameError("اسم جدید رو بفرست.")
    dry = data.get("dry") is True
    if dry:
        result = rename_alliance(user, raw, dry=True)
        return {"dry": True, "name": result["new_name"], "old_name": result["old_name"],
                "cost": result["cost"], "diamonds": user.diamonds}
    if "cost" in data and data.get("cost") != ALLIANCE_RENAME_COST:
        raise GameError("هزینه‌ی تغییر اسم عوض شده؛ دوباره امتحان کن.")
    result = rename_alliance(user, raw)
    return {"dry": False, "name": result["new_name"], "old_name": result["old_name"],
            "cost": result["cost"], "diamonds": user.diamonds}


# ── alliance rankings ─────────────────────────────────────────────────────────
_BOARDS = ("power", "treasury", "raid", "war")


def _grant_dict(reward: dict | None) -> dict | None:
    return {k: v for k, v in reward.items() if v} if reward else None


@endpoint()
def ranks(request, user):
    """One board per request (`?board=`): power/league, treasury, raid level, weekly war."""
    from game import alliance as alliance_mod

    board = request.GET.get("board") or "power"
    if board not in _BOARDS:
        raise GameError("درخواست ناقصه.")
    mine = user.alliance_id
    out = {"board": board, "boards": list(_BOARDS), "in_alliance": mine is not None, "locked": False, "rows": []}

    if board == "power":
        # «برترین اتحادها» is open to everyone; the league rewards belong to the gated
        # «لیگ اتحادها» panel, so they are attached only when that panel is unlocked.
        league_open, req = _unlocked(user, "alliance_league")
        out.update({"banner": _feature_img("alliance_league"), "league_open": league_open, "league_hall": req})
        for i, r in enumerate(alliance_mod.top_alliances(10), start=1):
            out["rows"].append({
                "rank": i, "name": r["alliance"].name, "value": r["power"], "members": r["member_count"],
                "flag": _flag_img(r["alliance"]),
                "me": r["alliance"].id == mine,
                "reward": _grant_dict(alliance_mod.ALLIANCE_LEAGUE_REWARD_BY_RANK.get(i)) if league_open else None,
            })
        return out

    if board == "treasury":
        is_open, req = _unlocked(user, "rank")
        out.update({"banner": _feature_img("rank"), "hall": req})
        if not is_open:
            out["locked"] = True
            return out
        for i, r in enumerate(alliance_mod.top_alliances_by_treasury(limit=10), start=1):
            out["rows"].append({
                "rank": i, "name": r["alliance"].name, "value": r["treasury"], "members": r["member_count"],
                "me": r["alliance"].id == mine,
                "reward": ({"coins": alliance_mod.DAILY_TREASURY_REWARD_BY_RANK[i]}
                           if i in alliance_mod.DAILY_TREASURY_REWARD_BY_RANK else None),
            })
        out["daily_rewards"] = [{"rank": k, "coins": v} for k, v in sorted(alliance_mod.DAILY_TREASURY_REWARD_BY_RANK.items())]
        # «رتبه‌ی اتحاد تو» exactly as the bot's /rank computes it
        if mine:
            ids = list(Alliance.objects.order_by("-treasury_gold", "id").values_list("id", flat=True))
            out["total"] = len(ids)
            out["my_rank"] = next((i for i, aid in enumerate(ids, start=1) if aid == mine), None)
        else:
            out["total"] = Alliance.objects.count()
        return out

    if board == "raid":
        from game.raid import RAID_WEEKLY_REWARD_BY_RANK, alliance_raid_ranking

        is_open, req = _unlocked(user, "raid_rank")
        out.update({"banner": _feature_img("raid_rank"), "hall": req})
        if not is_open:
            out["locked"] = True
            return out
        for r in alliance_raid_ranking(limit=10):
            out["rows"].append({
                "rank": r["rank"], "name": r["alliance"].name, "value": r["raid_level"], "members": r["member_count"],
                "me": r["alliance"].id == mine,
                "reward": _grant_dict(RAID_WEEKLY_REWARD_BY_RANK.get(r["rank"])),
            })
        return out

    # weekly war points (the «جنگ هفتگی» board inside the alliance menu — not gated)
    out.update({"banner": _feature_img("alliance"), "bonus": alliance_mod.WAR_WINNER_TREASURY_BONUS,
                "member_gold": alliance_mod.war_member_gold(user)})
    for i, r in enumerate(alliance_mod.war_leaderboard(), start=1):
        out["rows"].append({"rank": i, "name": r["name"], "value": r["war_points"], "members": None,
                            "me": r["id"] == mine, "reward": None})
    return out


# ── guide ─────────────────────────────────────────────────────────────────────
_ARROWS = re.compile("[➔⟵⟶]")
_ARROW_MARK = "@@arrow@@"


def _guide_text(value) -> str:
    """clean() drops every emoji and arrow; the guide's «a ⟵ b» arrows carry meaning, so
    they are kept as a plain arrow."""
    out = clean(_ARROWS.sub(f" {_ARROW_MARK} ", str(value or "")))
    out = re.sub(rf"(?m)^\s*{_ARROW_MARK}\s*|\s*{_ARROW_MARK}\s*$", "", out)
    return re.sub(rf"\s*{_ARROW_MARK}\s*", " ← ", out)


_GUIDE: list | None = None


def _guide_topics() -> list[dict]:
    """The whole guide as plain text. It is game text — the same for every player and fixed
    while the process lives — so it is cleaned once per worker, not on every request."""
    global _GUIDE
    if _GUIDE is None:
        from game import guide

        topics = []
        for group, table in (("concepts", guide.CONCEPTS), ("dm", guide.DM_SECTIONS)):
            for key, (kind, title, blurb, rows) in table.items():
                topics.append({
                    "id": f"{group}:{key}", "key": key, "group": group, "kind": kind,
                    "title": _guide_text(title), "blurb": _guide_text(blurb),
                    "rows": [{"h": _guide_text(h), "b": _guide_text(b)} for h, b in rows],
                })
        _GUIDE = topics
    return _GUIDE


def _guide_norm(text) -> str:
    """Search key: no half-space / diacritics, Arabic and Persian letter forms folded together."""
    out = re.sub("[\u200c\u064b-\u0652]", "", str(text or "").casefold())
    return out.replace("ي", "ی").replace("ك", "ک")


@endpoint()
def guide_panel(request, user):
    """The index only (titles, blurbs, section headings — about a tenth of the text); a
    topic's body is fetched when it is opened (guide/topic/)."""
    return {"banner": _feature_img("guide"), "topics": [
        {"id": t["id"], "key": t["key"], "group": t["group"], "kind": t["kind"], "title": t["title"],
         "blurb": t["blurb"], "heads": [r["h"] for r in t["rows"]]}
        for t in _guide_topics()
    ]}


@endpoint()
def guide_topic(request, user):
    """?id=<group>:<key> — one topic with its text."""
    topic_id = request.GET.get("id") or ""
    topic = next((t for t in _guide_topics() if t["id"] == topic_id), None)
    if topic is None:
        raise GameError("این موضوع پیدا نشد.")
    return {"topic": topic}


@endpoint()
def guide_search(request, user):
    """?q=<text> — topics whose TEXT mentions it (titles and headings are searched on the
    device from the index; this covers the bodies it does not have)."""
    needle = _guide_norm((request.GET.get("q") or "").strip()[:40])
    hits = []
    if len(needle) >= 2:
        for t in _guide_topics():
            row = next((r for r in t["rows"] if needle in _guide_norm(r["b"]) or needle in _guide_norm(r["h"])), None)
            if row is not None:
                hits.append({"id": t["id"], "h": row["h"]})
    return {"q": needle, "hits": hits}


# ── settings ──────────────────────────────────────────────────────────────────
def _notify_categories() -> dict:
    """{key: (title, description)} — the bot's own table; mirrored only if the bot package
    cannot be imported in this process."""
    try:
        from bot.handlers.notify import NOTIFY_CATEGORIES

        return NOTIFY_CATEGORIES
    except Exception:  # noqa: BLE001 — python-telegram-bot missing in a web-only image
        return {
            "timers": ("تایمرها", "تخم، ساختمان، اعزام، جعبه و پر شدن انرژی"),
            "attacks": ("حمله‌ها", "وقتی به آزمایشگاهت حمله می‌شه"),
            "events": ("رویدادها", "غول سرگردان، جام، جشنواره و رویداد هفته"),
            "reminders": ("یادآوری‌ها", "باکس رایگان، جایزه‌ی روزانه و باکس مأموریت"),
            "comeback": ("هدیه‌ی برگشت", "وقتی یه هفته سر نزدی، خبر هدیه‌ای که منتظرته"),
        }


def _settings_dict(user) -> dict:
    cats = _notify_categories()
    off = {c for c in (user.notify_off or "").split(",") if c in cats}
    cost = constants.lab_rename_cost(user.lab_renames)
    return {
        "notifications_on": user.notifications_on,
        "categories": [{"key": k, "title": clean(t), "desc": clean(d), "on": k not in off} for k, (t, d) in cats.items()],
        "fx": fx.view(user),
        "fx_off": list(user.fx_off or []),
        "lab_name": user.lab_name,
        "rename_cost": cost,
        "rename_free": cost == 0,
        "name_max": LAB_NAME_MAX_LEN,
        "diamonds": user.diamonds,
    }


@endpoint()
def settings_panel(request, user):
    return _settings_dict(user)


@endpoint("POST")
def settings_notify(request, user, data):
    """{key: "all" | <category>, on: bool} — the switches of the bot's «اعلان‌ها» screen."""
    cats = _notify_categories()
    key = need_str(data, "key", choices=("all", *cats))
    on = data.get("on")
    if not isinstance(on, bool):
        raise GameError("درخواست ناقصه.")
    with transaction.atomic():
        lock_row(user)
        if key == "all":
            user.notifications_on = on
            user.save(update_fields=["notifications_on"])
        else:
            off = {c for c in (user.notify_off or "").split(",") if c in cats}
            (off.discard if on else off.add)(key)
            user.notify_off = ",".join(sorted(off))
            user.save(update_fields=["notify_off"])
    return _settings_dict(user)


@endpoint("POST")
def settings_fx(request, user, data):
    """{key: a switch of game/fx.py or "bot" / "app" for all of that place, on: bool}"""
    on = data.get("on")
    if not isinstance(on, bool):
        raise GameError("درخواست ناقصه.")
    fx.change(user, need_str(data, "key", choices=(*fx.PLACES, *fx.SWITCHES)), on)
    return _settings_dict(user)


def _clean_lab_name(name) -> str:
    from game.profanity import assert_clean

    text = " ".join(str(name).translate(_INVISIBLE_CHARS).split())
    text = re.sub(r"(?<![^\W\d_])‌|‌(?![^\W\d_])", "", text).strip()
    text = text[:LAB_NAME_MAX_LEN]
    if text:
        assert_clean(text, what="اسم آزمایشگاه")
    return text


@endpoint("POST")
def settings_rename(request, user, data):
    """Rename the lab — the bot's _rename_lab_check_sync / _rename_lab_sync rules.
    {name, dry: true} only validates and returns the cleaned name and the price;
    {name, cost} performs it (`cost` = the price the player confirmed)."""
    raw = data.get("name")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > LAB_NAME_MAX_LEN:
        raise GameError(f"اسم باید بین ۱ تا {LAB_NAME_MAX_LEN} کاراکتر باشه.")
    dry = data.get("dry") is True
    with transaction.atomic():
        if not dry:
            lock_row(user)
        cleaned = _clean_lab_name(raw)
        if not cleaned:
            raise GameError("اسم نمی‌تونه خالی باشه")
        if user.lab_name is None:
            raise GameError("اول با /start اسم آزمایشگاهت رو بذار")
        if cleaned.casefold() == user.lab_name.casefold():
            raise GameError("این همون اسم فعلیته")
        if lab_name_taken(cleaned, exclude_user_id=user.id):
            raise GameError("این اسم آزمایشگاه قبلاً گرفته شده")
        cost = constants.lab_rename_cost(user.lab_renames)
        if user.diamonds < cost:
            raise GameError(f"الماس کافی نداری! تغییر اسم {cost} الماس می‌خواد")
        if dry:
            return {"dry": True, "name": cleaned, "cost": cost}
        if "cost" in data and data.get("cost") != cost:
            raise GameError("هزینه‌ی تغییر اسم عوض شده؛ دوباره امتحان کن.")
        user.diamonds -= cost
        user.lab_name = cleaned
        user.lab_renames += 1
        user.save(update_fields=["diamonds", "lab_name", "lab_renames"])
    out = _settings_dict(user)
    out.update({"renamed": True, "name": cleaned, "cost": cost})
    return out


routes = [
    ("alliance/", alliance_panel),
    ("alliance/flag/preview/", alliance_flag_preview),
    ("alliance/flag/", alliance_flag_save),
    ("alliance/deposit/", alliance_deposit),
    ("alliance/boost/", alliance_boost_buy),
    ("alliance/rename/", alliance_rename),
    ("alliance/leave/", alliance_leave),
    ("alliance/war/preview/", alliance_war_preview),
    ("alliance/war/rally/", alliance_war_rally),
    ("alliance/war/open/", alliance_war_open),
    ("ranks/", ranks),
    ("guide/", guide_panel),
    ("guide/topic/", guide_topic),
    ("guide/search/", guide_search),
    ("settings/", settings_panel),
    ("settings/notify/", settings_notify),
    ("settings/fx/", settings_fx),
    ("settings/rename/", settings_rename),
]

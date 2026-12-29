from django.utils import timezone
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.utils import alert_text
from bio_lab.models import Building, Creature, User
from bio_lab.repository import creature_name, get_or_create_user
from bot import brief, live
from bot.buttons import BUILD, CONFIRM, DANGER, LIST, NAV, PRIMARY, SHOP, back_btn, back_only_keyboard, btn
from bot.utils import mission_reward_text, run_db, safe_edit_message_text, send_screen
from game import constants
from game.workers import (assign, assigned_creatures, creature_mine_influence,
                          free_creatures, unassign, worker_bonus, worker_slots)
from game.buildings import (
    active_upgrade,
    active_upgrades,
    active_upgrade_count,
    apply_speedup,
    builder_slots,
    buy_second_builder,
    cancel_refund,
    cancel_upgrade,
    collect,
    diamond_finish_price,
    finish_with_diamonds,
    get_or_create_buildings,
    list_speedup_cards,
    main_hall_level,
    is_unlocked,
    max_level_for,
    pending_amount,
    production_rate,
    storage_cap,
    unlock_level_for,
    produces,
    start_upgrade,
    upgrade_cost_and_minutes,
    upgrade_seconds,
    upgrade_for_building,
)

# English subtitle per producing building, for the "🏭 … | Gold Collector" header
_COLLECTOR_EN = {
    "gold_collector": "Gold Collector",
    "dna_lab": "دی‌ان‌ای Lab",
    "diamond_collector": "Diamond Mine",
    "dust_mine": "Dust Mine",
}
from game.creature import GameError
from game.daily import check_missions, record_action
from game.emoji import get_emoji

_RESOURCE_EMOJI_KEY = {
    "coins": "coin", "diamonds": "diamond", "dna_fragments": "dna", "metal_dust": "metal_dust",
}
_RESOURCE_NAMES = {
    "coins": "طلا", "diamonds": "الماس", "dna_fragments": "دی‌ان‌ای", "metal_dust": "خاکه‌ی فلز",
}


def _format_remaining(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} ساعت و {minutes} دقیقه"
    if minutes:
        return f"{minutes} دقیقه"
    return f"{max(1, secs)} ثانیه"


QUICK = 15   # seconds: a step this short is watched, nobody has to speed it up


def _left(upgrade) -> float:
    return (upgrade.finishes_at - timezone.now()).total_seconds() if upgrade is not None else 0.0


def _timer_line(upgrade, ticking: str | None) -> str:
    left = _left(upgrade)
    return f"⏱ زمان باقیمانده: <code>{ticking or _format_remaining(left)}</code>" + ("" if left <= QUICK else f" · ساعت {live.at(left)}")


def _buildings_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    alert_txt = ""
    if (user.plundered_alert_gold or 0) > 0 or (user.plundered_alert_dna or 0) > 0:
        alert_txt = (
            f"⚠️ <b>هشدار غارت معدن</b>\n"
            f"در حمله اخیر آرنا به شما، بخشی از منابع ذخیره‌شده به غارت رفت:\n"
            f"💰 طلا: <code>{user.plundered_alert_gold:,}</code>\n"
            f"🧬 دی‌ان‌ای: <code>{user.plundered_alert_dna:,}</code>\n\n"
        )
        user.plundered_alert_gold = 0
        user.plundered_alert_dna = 0
        user.save(update_fields=["plundered_alert_gold", "plundered_alert_dna"])
    buildings = get_or_create_buildings(user)
    upgrades = active_upgrades(user)  # lazily finishes due upgrades first
    upgrading_ids = {u.building_id for u in upgrades}
    slots = builder_slots(user)
    # main hall first, then the rest — it's the gate everything else waits on
    buildings.sort(key=lambda b: (b.building_type != constants.MAIN_BUILDING, b.building_type))
    # pending_amount() reads the building's stationed workers, so it must be
    # resolved HERE, in sync context — the keyboard builder runs on the event loop
    # and a lazy query there raises SynchronousOnlyOperation
    rows = [(b, pending_amount(b), is_unlocked(user, b.building_type)) for b in buildings]
    from game import story

    story.ensure_ready(user)   # «اولین کارگر» needs an idle kaiju
    return (*_rows_for(user, rows), upgrading_ids, main_hall_level(user), len(upgrades), slots, user.diamonds, alert_txt)


def _rows_for(user, rows) -> tuple[list, dict | None]:
    """(the rows to list, the newcomer's view or None). Owner 2026-12-24: a beginner sees only the building
    the current step needs, or the open ones; everybody else gets the locked ones last, by hall level."""
    from game import lessons, story

    guided = story.bot_guided_step(user)
    if guided is None:
        return sorted(rows, key=lambda r: (not r[2], 0 if r[2] else unlock_level_for(r[0].building_type))), None
    wanted = lessons.BUILDINGS.get(story.STORY_QUESTS[guided]["title"])
    if wanted:
        shown = sorted((r for r in rows if r[0].building_type in wanted), key=lambda r: wanted.index(r[0].building_type))
    else:
        shown = [r for r in rows if r[2]]
    return shown, {"step": bool(wanted), "hidden": len(rows) - len(shown)}


def _buildings_keyboard(building_rows, newcomer, upgrading_ids, busy_count, slots, diamonds) -> InlineKeyboardMarkup:
    """`building_rows` is [(Building, pending_amount, is_unlocked)] — precomputed
    by _buildings_sync, because working any of it out needs the database."""
    rows = []
    for b, pending, unlocked in building_rows:
        label = constants.BUILDING_LABELS[b.building_type]
        if b.level == 0:
            state = "ساخته‌نشده" if unlocked else f"تالار سطح {unlock_level_for(b.building_type)}"
        else:
            state = f"سطح {b.level}" + (f" (+{pending:,})" if pending else "")
        busy_tag = " (ارتقا)" if b.id in upgrading_ids else ""
        rows.append([btn(f"{label} — {state}{busy_tag}", emoji_key=f"btn_bld_{b.building_type}" if unlocked else "btn_locked",
                         style=LIST if unlocked else NAV, callback_data=f"bld_pick:{b.id}")])
    if slots < constants.MAX_BUILDER_SLOTS and newcomer is None:
        rows.append([btn(
            "کارگر دوم (دو ارتقا با هم)" if brief.on() else "خرید کارگر دوم",
            emoji_key="btn_workers",
            style=SHOP, callback_data="bld_buy_builder",
        )])
    if newcomer is None:
        rows.append([btn("پایگاه زنده", emoji_key="btn_today", style=PRIMARY, callback_data="base:live")])
    rows.append([back_btn("menu:hub_base", "بازگشت به پایگاه")])
    return InlineKeyboardMarkup(rows)


def _buildings_text(busy_count, slots, hall_level: int, newcomer: dict | None = None) -> str:
    hall = constants.BUILDING_LABELS[constants.MAIN_BUILDING]
    if newcomer is not None:
        return "\n".join([
            f"{get_emoji('building')} <b>ساختمون‌های تو</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            "برای این قدم فقط همین لازمه؛ بزن روش:" if newcomer["step"] else "ساختمون‌های بازت اینان؛ بزن روشون:",
        ] + ([f"\n🔒 {newcomer['hidden']} ساختمون دیگه کم‌کم و با بالا رفتن سطح تالار مِهر باز می‌شن."]
             if newcomer["hidden"] else []))
    if brief.on():
        return (f"{get_emoji('building')} <b>ساختمون‌های تو</b>\n"
                f"{hall}: <code>{hall_level}</code>/<code>{constants.building_max_level(constants.MAIN_BUILDING)}</code>"
                f" · 👷 کارگر آزاد: <code>{max(0, slots - busy_count)}</code>")
    lines = [
        f"{get_emoji('building')} <b>ساختمون‌های تو</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{hall}: سطح <code>{hall_level}</code> / <code>{constants.building_max_level(constants.MAIN_BUILDING)}</code>",
        f"👷‍♂️ کارگران: <code>{busy_count}</code> / <code>{slots}</code> مشغول",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if slots < constants.MAX_BUILDER_SLOTS:
        lines.append(
            f"<i>با خرید کارگر دوم می‌تونی هم‌زمان دو ساختمون رو ارتقا بدی و زمان ساخت‌وساز رو نصف کنی.</i>\n"
        )
    lines.append("رو هرکدوم بزن تا جزئیاتش رو ببینی:")
    lines.append(
        f"\nهیچ ساختمونی نمی‌تونه از سطح <code>{hall_level}</code> جلو بزنه — "
        "برای باز شدن بقیه، اول اون رو ارتقا بده."
    )
    return "\n".join(lines)


async def buildings_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    building_rows, newcomer, upgrading_ids, hall_level, busy_count, slots, diamonds, alert_txt = await run_db(
        _buildings_sync, update.effective_user
    )
    from game.media import get_building_image_path
    hall_photo = get_building_image_path("main_hall", hall_level)
    await send_screen(update,
        alert_txt + _buildings_text(busy_count, slots, hall_level, newcomer),
        photo=hall_photo,
        parse_mode="HTML",
        reply_markup=_buildings_keyboard(building_rows, newcomer, upgrading_ids, busy_count, slots, diamonds),
    )


def _building_detail_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    return _detail_view(user, building)


def _detail_view(user, building: Building) -> dict:
    """Everything the detail screen renders, gathered in one sync call.

    Returned as a dict rather than a tuple because five different actions
    (collect, upgrade, speed-up, diamond-finish, plain view) all re-render this
    screen afterwards, and threading seven positional values through each of them
    is how a wrong-order bug gets in."""
    active_upgrade(user)  # finish any due upgrades before we count/inspect
    building.refresh_from_db()   # …and this may be the one that just finished
    is_producer = produces(building.building_type) and building.level > 0
    workers = assigned_creatures(building)
    hall = next((b for b in get_or_create_buildings(user) if b.building_type == constants.MAIN_BUILDING), None)
    view = {
        "building": building,
        "upgrade": upgrade_for_building(user, building),
        "busy_count": active_upgrade_count(user),
        "builder_slots": builder_slots(user),
        "pending": pending_amount(building),
        "cap": max_level_for(user, building.building_type),
        "workers": workers,
        "slots": worker_slots(building),
        "bonus": worker_bonus(building),
        # per-worker influence (queries gear) — resolve HERE in sync, never in the async
        # text builder (SynchronousOnlyOperation crash otherwise)
        "worker_influence": _influence_map(workers, building),
        "unlocked": is_unlocked(user, building.building_type),
        "owner_id": user.id,
        "hall_id": hall.id if hall is not None else None,
        "hall_level": hall.level if hall is not None else 0,
        # rate/storage query the DB (worker_bonus) — resolve them HERE in sync context,
        # never inside the async text builder (that was the "mines won't open" crash)
        "rate": production_rate(building) if is_producer else 0.0,
        "store_cap": storage_cap(building) if is_producer else 0,
        "bank": None,
    }
    if building.building_type == "trade_hall" and building.level > 0:
        from game.bank import snapshot, take_interest_notice

        view["bank"] = snapshot(user, building.level)
        view["bank"]["notice"], view["bank"]["notice_days"] = take_interest_notice(user)
    return view


def _detail_view_by_type(user, building_type: str) -> dict:
    buildings = get_or_create_buildings(user)
    building = next((b for b in buildings if b.building_type == building_type), None)
    if building is None:
        raise GameError("این ساختمون پیدا نشد.")
    return _detail_view(user, building)


def _grpa(action: str, owner_id: int, arg: str = "") -> str:
    return f"grpa:{action}:{owner_id}" + (f":{arg}" if arg else "")


def group_building_keyboard(view: dict, owner_id: int) -> InlineKeyboardMarkup:
    """Owner-locked group buttons: bank ops + build/upgrade or hall prereq."""
    building = view["building"]
    upgrade = view["upgrade"]
    cap = view["cap"]
    unlocked = view["unlocked"]
    busy = view["busy_count"] >= view["builder_slots"] and upgrade is None
    rows = []
    bank = view.get("bank")
    if bank:
        rows.extend(_bank_button_rows(bank, owner_id))
    if produces(building.building_type) and building.level > 0:
        if view["pending"] > 0:
            rows.append([btn(
                "جمع‌آوری",
                emoji_key="btn_collect",
                style=BUILD,
                callback_data=_grpa("bldcol", owner_id, str(building.id)),
            )])
        workers, slots = view["workers"], view["slots"]
        rows.append([btn(
            f"کارگران ({len(workers)}/{slots})",
            emoji_key="btn_workers",
            style=PRIMARY,
            callback_data=_grpa("wrk", owner_id, f"bld:{building.id}"),
        )])
    if upgrade is not None:
        rows.append([btn(
            "اتمام با الماس",
            emoji_key="btn_instant",
            style=SHOP,
            callback_data=_grpa("bldfin", owner_id, str(building.id)),
        )])
    elif building.level == 0 and not unlocked:
        hall_id = view.get("hall_id")
        need = unlock_level_for(building.building_type)
        if hall_id and view.get("hall_level", 0) < constants.building_max_level(constants.MAIN_BUILDING):
            rows.append([btn(
                f"ارتقای تالار مِهر (نیاز سطح {need})",
                emoji_key="btn_bld_main_hall",
                style=BUILD,
                callback_data=_grpa("bldup", owner_id, str(hall_id)),
            )])
    elif building.level >= constants.building_max_level(building.building_type):
        pass
    elif building.level >= cap and building.building_type != constants.MAIN_BUILDING:
        hall_id = view.get("hall_id")
        if hall_id and view.get("hall_level", 0) < constants.building_max_level(constants.MAIN_BUILDING):
            rows.append([btn(
                "ارتقای تالار مِهر",
                emoji_key="btn_bld_main_hall",
                style=BUILD,
                callback_data=_grpa("bldup", owner_id, str(hall_id)),
            )])
    elif not busy and building.level < min(cap, constants.building_max_level(building.building_type)):
        label = "شروع ساخت" if building.level == 0 else f"ارتقا به {building.level + 1}"
        rows.append([btn(
            label,
            emoji_key="btn_build",
            style=BUILD,
            callback_data=_grpa("bldup", owner_id, str(building.id)),
        )])
    if bank:   # the bank's rules: beside its upgrade when it has one
        if len(rows) > 2:
            rows[-1].append(brief.help_button("bank"))
        else:
            rows.append([brief.help_button("bank")])
    return InlineKeyboardMarkup(rows) if rows else None


def _group_building_card_sync(tg_user, building_type: str):
    user, _ = get_or_create_user(tg_user)
    return _detail_view_by_type(user, building_type)


async def group_building_card(update: Update, context: ContextTypes.DEFAULT_TYPE, building_type: str) -> None:
    """Reply in-group with one building's card + build/upgrade/hall-prereq buttons."""
    from game.media import get_building_image_path

    message = update.effective_message
    user = update.effective_user
    try:
        view = await run_db(_group_building_card_sync, user, building_type)
    except GameError as exc:
        await message.reply_text(alert_text(exc))
        return
    building = view["building"]
    photo = get_building_image_path(building.building_type, max(building.level, 1))
    await send_screen(
        update,
        _building_detail_text(view),
        photo=photo,
        parse_mode="HTML",
        reply_markup=group_building_keyboard(view, user.id),
    )


async def _edit_group_building(query, view: dict, note: str = "") -> None:
    """Edit the group building card in place.

    Never pass a fresh ``photo`` here: if the message was text-only (e.g. «معدن»
    overview → workers → back), injecting a photo makes ``safe_edit`` delete the
    message and send a new one — noisy in a shared chat. DM building screens keep
    their own photo transitions; groups only caption/text-edit.
    """
    text = (note + _building_detail_text(view)) if note else _building_detail_text(view)
    await safe_edit_message_text(
        query,
        text,
        parse_mode="HTML",
        reply_markup=group_building_keyboard(view, query.from_user.id),
    )


def _pbar(current, total, width: int = 10) -> str:
    total = max(int(total), 1)
    pct = max(0, min(100, round(current / total * 100)))
    filled = min(width, max(0, round(width * max(current, 0) / total)))
    return f"[{'■' * filled}{'□' * (width - filled)}] <code>{pct}٪</code>"


def _effective_worker_gains(workers, influence: dict, bonus: float) -> dict[int, float]:
    """Per-worker display % after ``worker_bonus_cap`` — raw influence can exceed the
    mine's ceiling (dust/diamond), which made the card look broken (+900٪ each but
    total +350٪). Scale shares so they sum to the real applied bonus."""
    raw = {c.id: float(influence.get(c.id, 0.0) or 0.0) for c in workers}
    total_raw = sum(raw.values())
    if total_raw <= 0 or bonus <= 0:
        return {cid: 0.0 for cid in raw}
    if total_raw <= bonus + 1e-9:
        return raw
    scale = bonus / total_raw
    return {cid: v * scale for cid, v in raw.items()}


# what a building is for, before it is built (group card)
_WHY = {
    "gold_collector": "خودش طلا می‌سازه.", "diamond_collector": "خودش الماس می‌سازه.",
    "dna_lab": "دی‌ان‌ای می‌سازه؛ برای پرورش و ادغام.", "dust_mine": "خاکه برای ارتقای تایتان و کیهانی لازمه.",
    "blacksmith": "تجهیزاتت رو قوی‌تر می‌کنه.", "fusion_lab": "هیولاهای تکراری رو یکی می‌کنه تا ستاره بگیرن.",
    "trade_hall": f"طلات امنه و روزی {constants.BANK_INTEREST_PERCENT}٪ سود می‌ده.",
    "research_lab": "قدرت دائمی برای همه‌ی هیولاها.", "dispatch_hq": "هیولاهای بیشتری می‌ره مأموریت.",
    "serum_lab": "سرم می‌سازه برای نبرد، شکار و دفاع.",
}
_HALL_OPENS = {
    2: "ادغام، غار، دی‌ان‌ای، بانک، پاس، ترکیب 2 ستاره",
    3: "آهنگری، تیم 3 نفره، معدن الماس و خاکه، لیگ، ترکیب 3 ستاره",
    4: "دانجن، کیمیاگری، گردونه، ترکیب 4 ستاره",
    5: "برج موگن، پژوهش، لیگ اتحادها، ترکیب 5 ستاره",
    6: "آهنگری تا <code>+30</code>",
}


def _brief_step(view: dict, ticking: str | None = None) -> str:
    """The last line of a building's group card: what its next level costs, or why it can't go up."""
    building, upgrade = view["building"], view["upgrade"]
    hall = constants.BUILDING_LABELS[constants.MAIN_BUILDING]
    if upgrade is not None:
        left = _left(upgrade)
        clock = f"<code>{ticking}</code>" if ticking else brief.span(left, exact=True)
        return f"⏳ تا سطح <code>{upgrade.target_level}</code>: {clock}" + ("" if left <= QUICK else f" · ساعت {live.at(left)}")
    if building.level == 0 and not view["unlocked"]:
        return f"🔒 با {hall} سطح <code>{unlock_level_for(building.building_type)}</code> باز می‌شه."
    if building.level >= constants.building_max_level(building.building_type):
        return f"{get_emoji('trophy')} آخرین سطحه!"
    if building.level >= view["cap"]:
        return f"🔒 اول {hall} رو ارتقا بده."
    if view["busy_count"] >= view["builder_slots"]:
        return f"👷 کارگرهات مشغولن (<code>{view['busy_count']}</code>/<code>{view['builder_slots']}</code>)"
    cost, _minutes = upgrade_cost_and_minutes(building)
    what = "🏗 ساخت" if building.level == 0 else f"🔧 سطح <code>{building.level + 1}</code>"
    return f"{what}: <code>{cost:,}</code> طلا · {brief.span(upgrade_seconds(building))}"


def _brief_bank(info: dict) -> list[str]:
    lines = [f"{brief.bar(info['gold'], info['cap'])} <code>{info['gold']:,}</code>/<code>{info['cap']:,}</code>",
             "",
             f"{get_emoji('coin')} طلای آزاد: <code>{info['wallet']:,}</code>",
             f"📤 قابل برداشت امروز: <code>{info['withdraw_now']:,}</code>"]
    if info["gold"] > 0 and info["left"] <= 0:
        lines.append("🔒 سقف برداشت ساعت 12 شب از نو باز می‌شه.")
    rate, notice, days = constants.BANK_INTEREST_PERCENT, int(info.get("notice") or 0), int(info.get("notice_days") or 0)
    if notice > 0:
        lines.append(f"💰 سود {f'{days} روز' if days > 1 else 'امروز'}: <b>+{notice:,}</b> (روزی {rate}٪)")
    else:
        lines.append(f"💰 سود: روزی {rate}٪")
    if info["young"]:
        lines.append(f"🆕 دریافت از بقیه: <code>{info['receive_left']:,}</code> مونده (تا یک هفته)")
    return lines


def _brief_building(view: dict, ticking: str | None = None) -> str:
    building = view["building"]
    btype, level = building.building_type, building.level
    top = constants.building_max_level(btype)
    if level == 0:
        state = "🔒 ساخته‌نشده" if view["unlocked"] else "🔒 قفل"
    else:
        state = f"سطح <code>{level}</code>/<code>{top}</code>"
    lines = [f"<b>{constants.BUILDING_LABELS[btype]}</b> · {state}"]
    more = level < top
    if level == 0:
        if btype in _WHY:
            lines.append(_WHY[btype])
    elif produces(btype):
        cfg = constants.BUILDING_PRODUCTION[btype]
        pending, store, rate = view["pending"], view["store_cap"], view["rate"]
        full = " (پر شده!)" if store and pending >= store else ""
        lines += [f"{get_emoji(_RESOURCE_EMOJI_KEY[cfg['resource']])} آماده: <b>{pending:,}</b>/<code>{store:,}</code>{full}",
                  f"📈 <code>{f'{rate:,.0f}' if rate >= 10 else f'{rate:.1f}'}</code> در ساعت · "
                  f"👷 <code>{len(view['workers'])}</code>/<code>{view['slots']}</code>"]
    elif view.get("bank"):
        lines += _brief_bank(view["bank"])
    elif btype == constants.MAIN_BUILDING:
        if more and level + 1 in _HALL_OPENS:
            lines.append(f"🔓 سطح <code>{level + 1}</code>: {_HALL_OPENS[level + 1]}")
    elif btype == "dispatch_hq":
        from game.dispatch import hq_perks_brief

        lines += hq_perks_brief(level)
    else:
        step = constants.EQUIPMENT_LEVELS_PER_BLACKSMITH_LEVEL
        name, now, then = {
            "blacksmith": ("🔨 سقف تجهیزات", f"+{level * step}", f"+{(level + 1) * step}"),
            "fusion_lab": (f"{get_emoji('star')} سقف ستاره", level, level + 1),
            "research_lab": ("🔬 سقف پژوهش: سطح", level, level + 1),
            "serum_lab": ("🧪 سقف سرم‌ها: سطح", level, level + 1),
        }.get(btype, ("", 0, 0))
        if name:
            sep = " " if name.endswith("سطح") else ": "
            lines.append(f"{name}{sep}" + (f"{now} ← <b>{then}</b>" if more else f"<b>{now}</b>"))
    return "\n".join(lines + ["", _brief_step(view, ticking)])


def _building_detail_text(view: dict, ticking: str | None = None) -> str:
    if brief.on():
        return _brief_building(view, ticking)
    building, upgrade = view["building"], view["upgrade"]
    pending, cap = view["pending"], view["cap"]
    workers, slots, bonus = view["workers"], view["slots"], view["bonus"]
    busy_count, builder_slots_n = view["busy_count"], view["builder_slots"]
    all_builders_busy = upgrade is None and busy_count >= builder_slots_n
    btype = building.building_type
    label = constants.BUILDING_LABELS[btype]
    unlocked = view["unlocked"]
    div = "━━━━━━━━━━━━━━━━━━━━"

    # ── producing buildings get the rich "collector" dashboard ────────────────
    if produces(btype) and building.level > 0:
        cfg = constants.BUILDING_PRODUCTION[btype]
        resource_emoji = get_emoji(_RESOURCE_EMOJI_KEY[cfg["resource"]])
        rate = view["rate"]
        base_rate = cfg["rate_per_hour"] * building.level
        cap_store = view["store_cap"]
        en = _COLLECTOR_EN.get(btype, "")
        bonus_cap = cfg.get("worker_bonus_cap")
        bonus_line = f"▫️ بونوس کارگران: <code>+{bonus * 100:.0f}٪</code>"
        if bonus_cap is not None:
            bonus_line += f" <i>(سقف +{float(bonus_cap) * 100:.0f}٪)</i>"
        lines = [
            f"<b>{label}</b>" + (f"\n<i>{en}</i>" if en else ""),
            div,
            f"🎖 سطح سازه: <code>{building.level}</code> / <code>{cap}</code>",
            f"📦 وضعیت مخزن: {_pbar(pending, cap_store)}",
            f"📊 ظرفیت ذخیره: <code>{pending:,}</code> / <code>{cap_store:,}</code>",
            f"{resource_emoji} آماده برداشت: <code>+{pending:,}</code>",
            div,
            f"📈 نرخ کل تولید: <code>{rate:.1f}</code> در ساعت",
            f"▫️ تولید پایه: <code>{base_rate:g}</code> در ساعت",
            bonus_line,
            div,
            f"👷‍♂️ کارگران مستقر (<code>{len(workers)}</code> / <code>{slots}</code>):",
        ]
        if workers:
            influence = view.get("worker_influence", {})
            gains = _effective_worker_gains(workers, influence, bonus)
            w_lines = []
            for c in workers:
                gain = gains.get(c.id, 0.0) * 100
                w_lines.append(f"▫️ {creature_name(c)} (<code>+{gain:.0f}٪</code>)")
            lines.append("\n".join(w_lines))
        else:
            lines.append("<i>خالیه — کایجو بذار تا تولید بیشتر بشه.</i>")
        lines.append(div)
        # upgrade / status block for producers
        if upgrade is not None:
            lines.append(f"⏳ در حال ارتقا تا سطح <code>{upgrade.target_level}</code>")
            lines.append(_timer_line(upgrade, ticking))
            if _left(upgrade) > QUICK:
                lines.append(f"<i>با کارت سرعت یا <code>{diamond_finish_price(upgrade)} 💎</code> تمومش کن.</i>")
        elif all_builders_busy:
            lines.append(f"⏳ بنّاهات مشغول ساختمون‌های دیگه‌ان (<code>{busy_count}</code> / <code>{builder_slots_n}</code>).")
        elif building.level >= constants.building_max_level(building.building_type):
            lines.append(f"{get_emoji('trophy')} این سازه به سقف سطح رسیده.")
        elif building.level >= cap:
            hall = constants.BUILDING_LABELS[constants.MAIN_BUILDING]
            lines.append(f"🔒 برای ادامه اول باید {hall} رو ارتقا بدی.")
        else:
            cost, _minutes = upgrade_cost_and_minutes(building)
            lines.append(f"🔧 ارتقا به سطح <code>{building.level + 1}</code>:")
            lines.append(f"💰 هزینه: <code>{cost:,} طلا</code>")
            lines.append(f"⏱ زمان ساخت: <code>{_format_remaining(upgrade_seconds(building))}</code>")
        return "\n".join(lines)

    # ── non-producing / not-yet-built buildings: a clean, consistent "info card" ─────
    hall = constants.BUILDING_LABELS[constants.MAIN_BUILDING]
    # header status tag
    if building.level == 0:
        status_tag = "🔒 <i>(قفل)</i>" if not unlocked else "🔒 <i>(ساخته‌نشده)</i>"
    else:
        status_tag = f"سطح <code>{building.level}</code> / <code>{cap}</code>"
        if btype != constants.MAIN_BUILDING and cap < constants.building_max_level(btype):
            status_tag += " <i>(سقف با تالار مِهر)</i>"
    lines = [
        f"<b>{label}</b>",
        f"📌 وضعیت: {status_tag}",
        div,
        f"<i>{constants.BUILDING_DESCRIPTIONS[btype]}</i>",
        div,
    ]

    # info bullets
    if building.level == 0 and not unlocked:
        lines.append(f"🔓 پیش‌نیاز باز شدن: {hall} (سطح <code>{unlock_level_for(btype)}</code>)")
    benefit = constants.BUILDING_UPGRADE_BENEFIT.get(btype)
    if benefit:
        lines.append(f"📈 مزیت ارتقا: {benefit}")
    note = constants.BUILDING_RULE_NOTE.get(btype)
    if note:
        lines.append(note)
    # live built-state extras
    if btype == "dispatch_hq":
        from game import dispatch

        lines += ["", dispatch.hq_perks_text(building.level)]
    bank = view.get("bank")
    if bank:
        lines.append("")
        from game.bank import withdraw_lines

        lines.append(
            f"🏦 موجودی بانک: <code>{bank['gold']:,}</code> / <code>{bank['cap']:,}</code>\n"
            f"طلای آزاد: <code>{bank['wallet']:,}</code>\n"
            f"قابل واریز: <code>{bank['deposit_left']:,}</code>\n"
            + "\n".join(withdraw_lines(bank)) + "\n"
        )
        if bank["young"]:
            lines.append(f"🆕 سقف دریافت بانک تا یک هفته: <code>{bank['receive_left']:,}</code> طلای مانده‌ی امروز")
        from game.bank import interest_notice_text

        notice = interest_notice_text(bank.get("notice") or 0, bank.get("notice_days") or 0)
        if notice:
            lines.append(f"💰 {notice}")
        lines.append(
            f"روزانه <b>{constants.BANK_INTEREST_PERCENT}٪</b> از مبلغ بانک به عنوان سود به موجودی شما اضافه می‌شود."
        )
    if btype == "blacksmith" and building.level > 0:
        lines.append(f"🔨 سقفِ فعلیِ سطحِ تجهیزات: <code>+{building.level * constants.EQUIPMENT_LEVELS_PER_BLACKSMITH_LEVEL}</code>")
    if btype == constants.MAIN_BUILDING and building.level > 0:
        next_lvl = building.level + 1
        if next_lvl <= constants.building_max_level(constants.MAIN_BUILDING):
            _UNLOCKS_BY_HALL = {
                2: [
                    f"{get_emoji('chest_magical')} تالار ادغام و غار هیولا",
                    f"{get_emoji('dna')} ساخت آزمایشگاه دی‌ان‌ای و بانک طلا",
                    f"{get_emoji('ticket')} دسترسی به پاس ماهانه و صرافی طلا/دی‌ان‌ای",
                    f"{get_emoji('star')} افزایش سقف ترکیب به ۲ ستاره",
                ],
                3: [
                    "⚒ ساخت و بازگشایی آهنگری تجهیزات",
                    "👥 چیدمان تیم ۳ نفره مبارزات",
                    f"{get_emoji('diamond')} ساخت معدن جمع‌کننده الماس",
                    f"{get_emoji('metal_dust')} ساخت معدن خاکه",
                    f"{get_emoji('trophy')} ورود به لیگ رتبه‌بندی و رویدادها",
                    f"{get_emoji('def')} فروشگاه سپر و مبادله تجهیزات",
                    f"{get_emoji('star')} افزایش سقف ترکیب به ۳ ستاره",
                ],
                4: [
                    "🗺 نبردهای کمپین و دانجن داستانی",
                    "⚗ دسترسی به کیمیاگری",
                    f"{get_emoji('casino')} گردونه و بازی‌های کازینو",
                    "🎖 کسب عناوین افتخاری و رتبه‌بندی خزانه",
                    f"{get_emoji('star')} افزایش سقف ترکیب به ۴ ستاره",
                ],
                5: [
                    f"{get_emoji('dungeon')} صعود به ۱۰۰ طبقه برج موگن",
                    "🔬 ساخت آزمایشگاه تحقیقات ژنتیک",
                    f"{get_emoji('sub_vip')} شرکت در لیگ اتحادها و رتبه‌بندی رید",
                    f"{get_emoji('shop_item')} گردونه بنر ویژه و شاپ آیتم‌های خاص",
                    f"{get_emoji('star')} افزایش سقف ترکیب به ۵ ستاره (نهایی)",
                ],
                6: [
                    "⚒ آهنگری سطح ۶ — ارتقای تجهیزات تا +۳۰",
                ],
            }
            unlock_items = _UNLOCKS_BY_HALL.get(next_lvl, [])
            if unlock_items:
                lines.append(f"\n✨ <b>امکانات بازشونده در سطح <code>{next_lvl}</code>:</b>")
                quote_text = "\n".join(f"▫️ {item}" for item in unlock_items)
                lines.append(f"{quote_text}")

    lines += [div]
    # footer: current build/upgrade state
    if upgrade is not None:
        verb = "ساخت" if building.level == 0 else "ارتقا"
        lines.append(f"⏳ در حال {verb} تا سطح <code>{upgrade.target_level}</code>")
        lines.append(_timer_line(upgrade, ticking))
        if _left(upgrade) > QUICK:
            lines.append(
                f"<i>می‌تونی با کارت سرعت یا <code>{diamond_finish_price(upgrade)} 💎</code> همین الان تمومش کنی.</i>"
            )
    elif building.level == 0 and not unlocked:
        lines.append(f"🔒 هنوز قفله — از سطح <code>{unlock_level_for(btype)}</code> {hall} باز می‌شه.")
    elif all_builders_busy:
        lines.append(f"⏳ کارگرها: هر دو کارگرت مشغول ساختمون‌های دیگه‌ان (<code>{busy_count}</code> / <code>{builder_slots_n}</code>).")
    elif building.level >= constants.building_max_level(building.building_type):
        lines.append(f"{get_emoji('trophy')} این ساختمون به سقف سطح رسیده.")
    elif building.level >= cap:
        lines.append(f"🔒 برای ادامه اول باید {hall} رو ارتقا بدی.")
    else:
        cost, _minutes = upgrade_cost_and_minutes(building)
        verb = f"{get_emoji('building')} هزینه ساخت" if building.level == 0 else f"🔧 هزینه ارتقا به سطح <code>{building.level + 1}</code>"
        lines.append(f"{verb}: <code>{cost:,} طلا</code>")
        lines.append(f"⏱ مدت زمان: <code>{_format_remaining(upgrade_seconds(building))}</code>")
    return "\n".join(lines)


def _building_detail_keyboard(view: dict) -> InlineKeyboardMarkup:
    building, upgrade, cap = view["building"], view["upgrade"], view["cap"]
    workers, slots = view["workers"], view["slots"]
    all_builders_busy = upgrade is None and view["busy_count"] >= view["builder_slots"]
    rows = []
    if produces(building.building_type) and building.level > 0:
        res_name = _RESOURCE_NAMES.get(constants.BUILDING_PRODUCTION[building.building_type]["resource"], "")
        rows.append([btn(f"جمع‌آوری {res_name}", emoji_key="btn_collect", style=BUILD, callback_data=f"bld_collect:{building.id}")])
        rows.append(
            [
                btn(
                    f"کارگران ({len(workers)}/{slots})",
                    emoji_key="btn_workers",
                    style=PRIMARY,
                    callback_data=f"bld_workers:{building.id}",
                )
            ]
        )
    if upgrade is not None and _left(upgrade) > QUICK:
        rows.append([
            btn("تسریع با کارت", emoji_key="btn_speedup", style=SHOP, callback_data=f"bld_speedup_list:{building.id}"),
            btn("اتمام فوری", emoji_key="btn_instant", style=SHOP, callback_data=f"bld_finish_ask:{building.id}"),
        ])
        rows.append(
            [
                btn(
                    "لغو ارتقا",
                    emoji_key="btn_cancel",
                    style=DANGER,
                    callback_data=f"bld_cancel_ask:{building.id}",
                )
            ]
        )
    elif upgrade is not None:
        pass  # done in seconds: the screen counts them
    elif building.level == 0 and not view["unlocked"]:
        pass  # locked: no build button until the hall catches up
    elif all_builders_busy:
        pass  # both builders are working other buildings — text explains it
    elif building.level < min(cap, constants.building_max_level(building.building_type)):
        label = "شروع ساخت" if building.level == 0 else "شروع ارتقا"
        rows.append([btn(label, emoji_key="btn_build", style=BUILD, callback_data=f"bld_upgrade:{building.id}")])
    bank = view.get("bank")
    if bank:
        rows.extend(_bank_button_rows(bank, view.get("owner_id")))
        rows.append([btn("صفحه بانک", emoji_key="btn_buildings", style=NAV, callback_data="menu:bank")])
    if building.building_type == "dispatch_hq":
        rows.append([btn("مأموریت‌های اعزامی", emoji_key="btn_dispatch", style=PRIMARY, callback_data="menu:dispatch")])
    if building.building_type == "research_lab" and building.level > 0:
        rows.append([btn("پژوهش‌ها", emoji_key="btn_research", style=PRIMARY, callback_data="menu:research")])
    if building.building_type == "blacksmith" and building.level > 0:
        rows.append([btn("آهنگری", emoji_key="btn_forge", style=PRIMARY, callback_data="menu:blacksmith")])
    if building.building_type == "fusion_lab" and building.level > 0:
        rows.append([btn("تالار ادغام", emoji_key="btn_fusion", style=PRIMARY, callback_data="menu:fusion")])
    if building.building_type == "serum_lab" and building.level > 0:
        rows.append([btn("آزمایشگاه سرم", emoji_key="btn_serums", style=PRIMARY, callback_data="sr:home:b"),
                     btn("انبار", emoji_key="btn_backpack", style=SHOP, callback_data="bp:home:b")])
    rows.append([back_btn("menu:buildings")])
    return InlineKeyboardMarkup(rows)


async def open_site(update: Update, context: ContextTypes.DEFAULT_TYPE, building_type: str, workers: bool = False) -> None:
    """One building's page (or its workers' page) straight from a lesson."""
    from game.media import get_building_image_path

    view = await run_db(_group_building_card_sync, update.effective_user, building_type)
    building = view["building"]
    photo = get_building_image_path(building_type, building.level)
    if workers and building.level > 0:
        _user, building, on, slots, free, influence = await run_db(_workers_sync, update.effective_user, building.id)
        await send_screen(update, _workers_text(building, on, slots, free, influence), photo=photo, parse_mode="HTML",
                          reply_markup=_workers_keyboard(building, on, slots, free, influence))
        return
    sent = await send_screen(update, _building_detail_text(view), photo=photo, parse_mode="HTML",
                             reply_markup=_building_detail_keyboard(view))
    _tick_building(update, sent, view)


async def building_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        view = await run_db(_building_detail_sync, update.effective_user, building_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    from game.media import get_building_image_path
    photo_path = get_building_image_path(view["building"].building_type, view["building"].level)
    sent = await send_screen(
        update,
        _building_detail_text(view),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )
    _tick_building(update, sent, view)


def _collect_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    amount, resource = collect(user, building)
    record_action(user, "collect")
    completed_missions = check_missions(user, "collect")
    return _detail_view(user, building), amount, resource, completed_missions


def _bank_withdraw_sync(tg_user, building_id):
    from django.db import transaction

    from game.bank import withdraw_to_wallet

    user, _ = get_or_create_user(tg_user)
    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        building = Building.objects.filter(id=building_id, owner=user, building_type="trade_hall").first()
        if building is None or building.level < 1:
            raise GameError("بانک پیدا نشد.")
        moved = withdraw_to_wallet(user, building.level)
    return _detail_view(user, building), moved


async def building_bank_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        view, moved = await run_db(_bank_withdraw_sync, update.effective_user, building_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"{moved:,} طلا به موجودی آزاد آمد.")
    from game.media import get_building_image_path
    photo_path = get_building_image_path(view["building"].building_type, view["building"].level)
    await send_screen(
        update,
        _building_detail_text(view),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )


async def building_collect_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        view, amount, resource, completed_missions = await run_db(
            _collect_sync, update.effective_user, building_id
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"+{amount} {_RESOURCE_NAMES[resource]}!")
    text = _building_detail_text(view)
    if completed_missions:
        text += "\n\n" + "\n".join(
            f"{get_emoji('mission')} مأموریت «{m['label']}» تکمیل شد! {mission_reward_text(m)}"
            for m in completed_missions
        )
    from game.media import get_building_image_path
    photo_path = get_building_image_path(view["building"].building_type, view["building"].level)
    await send_screen(
        update,
        text,
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )


def _start_upgrade_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    start_upgrade(user, building)
    return _detail_view(user, building)


async def building_upgrade_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        view = await run_db(_start_upgrade_sync, update.effective_user, building_id)
    except GameError as exc:
        from bot.handlers.shop import show_gold_error

        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🏗 ساخت شروع شد!" if view["building"].level == 0 else "🔧 ارتقا شروع شد!")
    from game.media import get_building_image_path

    note, upgrade = "", view["upgrade"]
    if 0 < _left(upgrade) <= QUICK and live.possible(update):
        # it stands in seconds: they watch it go up instead of guessing when it is done
        label, level, total = constants.BUILDING_LABELS[view["building"].building_type], upgrade.target_level, round(_left(upgrade))
        if not await live.countdown(update, _left(upgrade) + 0.2, lambda left: (live.building_frame(label, level, left, total), None)):
            return
        view = await run_db(_building_detail_sync, update.effective_user, building_id)
        if view["upgrade"] is None:
            note = (f"🎉 <b>{label} ساخته شد!</b>" if level == 1 else f"🎉 <b>{label} رسید به سطح <code>{level}</code>!</b>") + "\n\n"
    photo_path = get_building_image_path(view["building"].building_type, view["building"].level)
    sent = await safe_edit_message_text(
        query,
        note + _building_detail_text(view),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )
    _tick_building(update, sent, view)


def _tick_building(update, sent, view: dict) -> None:
    """The timer of an opened building runs in front of the player for a while."""
    if view["upgrade"] is None:
        return

    building, level = view["building"], view["upgrade"].target_level

    def finished():
        return (f"🎉 <b>{constants.BUILDING_LABELS[building.building_type]} رسید به سطح <code>{level}</code>!</b>", InlineKeyboardMarkup([
            [btn("دیدن ساختمون", emoji_key="btn_buildings", style=PRIMARY, callback_data=f"bld_pick:{building.id}")]]))

    live.tick(update, sent, _left(view["upgrade"]),
              lambda ticking: (_building_detail_text(view, ticking), _building_detail_keyboard(view)), finished)


def _speedup_list_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    cards = list_speedup_cards(user)
    return cards


async def building_speedup_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    cards = await run_db(_speedup_list_sync, update.effective_user, building_id)
    if not cards:
        await query.answer("هیچ کارت سرعتی نداری.", show_alert=True)
        return
    await query.answer()
    rows = []
    for c in cards:
        row = [btn(
            f"{constants.speedup_label(c.minutes)} (۱×)",
            emoji_key="btn_speedup",
            style=BUILD, callback_data=f"bld_speedup_do:{building_id}:{c.minutes}",
        )]
        if c.count > 1:
            row.append(btn(
                f"همه ({c.count}×)",
                emoji_key="btn_speedup",
                style=SHOP,
                callback_data=f"bld_speedup_all:{building_id}:{c.minutes}",
            ))
        rows.append(row)
    rows.append([back_btn(f"bld_pick:{building_id}")])
    await safe_edit_message_text(
        query,
        f"{get_emoji('speedup')} <b>انتخاب کارت سرعت</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "کارت مورد نظر را برای کاهش زمان ارتقا انتخاب کنید.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


def _finish_with_diamonds_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    _, cost = finish_with_diamonds(user, building_id)
    building.refresh_from_db()
    return _detail_view(user, building), cost


def _finish_price_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    upgrade = upgrade_for_building(user, Building.objects.get(id=building_id, owner=user))
    if upgrade is None:
        raise GameError("این ساختمون در حال ارتقا نیست.")
    return diamond_finish_price(upgrade)


async def building_finish_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Confirm step before spending diamonds — so nobody finishes an upgrade by a
    mis-tap and loses diamonds without meaning to."""
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        cost = await run_db(_finish_price_sync, update.effective_user, building_id)
    except (GameError, Building.DoesNotExist):
        await query.answer("این ساختمون در حال ارتقا نیست.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        f"💎 <b>تمام‌کردن فوری با الماس</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"هزینه اتمام فوری: <code>{cost:,} الماس</code>\n\n"
        f"آیا برای پایان ساختمون اطمینان داری؟",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            btn("تأیید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"bld_finish:{building_id}"),
            btn("انصراف", emoji_key="btn_cancel", style=DANGER, callback_data=f"bld_pick:{building_id}"),
        ]]),
    )


async def building_finish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        view, cost = await run_db(_finish_with_diamonds_sync, update.effective_user, building_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"💎 −{cost} — تموم شد!")
    from game.media import get_building_image_path
    photo_path = get_building_image_path(view["building"].building_type, view["building"].level)
    await safe_edit_message_text(
        query,
        f"💎 <b>ارتقا با موفقیت انجام شد!</b>\n"
        f"هزینه پرداختی: <code>{cost} الماس</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n" + _building_detail_text(view),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )


def _cancel_price_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    upgrade = upgrade_for_building(user, Building.objects.get(id=building_id, owner=user))
    if upgrade is None:
        raise GameError("این ساختمون در حال ارتقا نیست.")
    return cancel_refund(upgrade), upgrade.target_level


async def building_cancel_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Confirm step before cancelling an upgrade — half the gold is refunded and the
    build progress is lost, so it must be a deliberate choice, not a mis-tap."""
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        refund, target = await run_db(_cancel_price_sync, update.effective_user, building_id)
    except (GameError, Building.DoesNotExist):
        await query.answer("این ساختمون در حال ارتقا نیست.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        f"❌ <b>لغو ارتقا</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"در صورت لغو ارتقا (تا سطح <code>{target}</code>)، پیشرفت ساخت از بین رفته و "
        f"تنها نصف طلای پرداختی (<code>+{refund:,} طلا</code>) برگشت داده می‌شود.\n\n"
        f"آیا برای لغو ارتقا اطمینان داری؟",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            btn("تأیید لغو", emoji_key="btn_confirm", style=DANGER, callback_data=f"bld_cancel:{building_id}"),
            btn("انصراف", emoji_key="btn_cancel", style=CONFIRM, callback_data=f"bld_pick:{building_id}"),
        ]]),
    )


def _cancel_do_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    _, refund = cancel_upgrade(user, building_id)
    building.refresh_from_db()
    return _detail_view(user, building), refund


async def building_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    building_id = int(query.data.split(":")[1])
    try:
        view, refund = await run_db(_cancel_do_sync, update.effective_user, building_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"❌ ارتقا لغو شد — {refund:,} طلا برگشت.")
    await safe_edit_message_text(
        query,
        f"❌ <b>ارتقا لغو شد</b>\n"
        f"مبلغ برگشتی: <code>{refund:,} طلا</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        + _building_detail_text(view),
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )


def _speedup_do_sync(tg_user, building_id, minutes):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    _, completed = apply_speedup(user, minutes, building_id)
    building.refresh_from_db()
    return _detail_view(user, building), completed, 1


def _speedup_all_sync(tg_user, building_id, minutes):
    from game.buildings import apply_speedup_bulk

    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    # a big count — bulk clamps it to what's available and to what's needed to finish
    _, completed, used = apply_speedup_bulk(user, minutes, 9999, building_id)
    building.refresh_from_db()
    return _detail_view(user, building), completed, used


def _influence_map(creatures, building) -> dict:
    """{creature_id: mine_influence} precomputed in SYNC context — the workers screens
    render in async handlers where a per-creature gear query would crash. Building-aware
    so the diamond collector's scaled-down influence shows correctly. One gear query for
    the whole list (the free-worker list is the player's whole roster — 13k for one)."""
    from game.equipment import equipped_items_map

    gear = equipped_items_map(creatures)
    return {c.id: creature_mine_influence(c, building, gear.get(c.pk, [])) for c in creatures}


def _workers_sync(tg_user, building_id):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    workers = assigned_creatures(building)
    free = free_creatures(user)
    return user, building, workers, worker_slots(building), free, _influence_map([*workers, *free], building)


def _workers_text(building: Building, workers, slots: int, free, influence: dict) -> str:
    label = constants.BUILDING_LABELS[building.building_type]
    raw = sum(influence.get(c.id, 0.0) for c in workers)
    cap = constants.BUILDING_PRODUCTION.get(building.building_type, {}).get("worker_bonus_cap")
    bonus = raw if cap is None else min(cap, raw)
    cap_note = f" · سقف <code>+{float(cap) * 100:.0f}٪</code>" if cap is not None else ""
    lines = [
        f"👷 <b>کارگرهای {label}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"جایگاه‌های پر: <code>{len(workers)}</code> از <code>{slots}</code>\n"
        f"بونوس تولید: <code>+{bonus * 100:.0f}٪</code>{cap_note}",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if workers:
        lines.append("<b>سر کار:</b>")
        gains = _effective_worker_gains(workers, influence, bonus)
        for creature in workers:
            gain = gains.get(creature.id, 0.0) * 100
            lines.append(f"⛏ <b>{creature_name(creature)}</b> (سطح <code>{creature.level}</code>): <code>+{gain:.0f}٪</code>")
        lines.append("")
    if len(workers) >= slots:
        lines.append("<i>جایگاه خالی نداری. برای جای بیشتر ساختمون رو ارتقا بده.</i>")
    elif free:
        lines.append("<b>آماده‌ی کار:</b> یکی رو انتخاب کن:")
    else:
        lines.append(
            "<i>هیچ هیولای آزادی نداری. موجود فعال و هیولاهایی که توی غار هیولا تخم گذاشتن نمی‌تونن کار کنن.</i>"
        )
    return "\n".join(lines)


_WORKER_PAGE = 8


def _workers_keyboard(building: Building, workers, slots: int, free, influence: dict, filt: str = "all", page: int = 0) -> InlineKeyboardMarkup:
    from bot.handlers.private import creature_picker_frame

    # already-stationed workers (tap to remove) sit at the top
    rows = [
        [btn(f"ترک کار: {creature_name(c)} (سطح {c.level})", emoji_key="btn_delete", style=DANGER, callback_data=f"bld_unassign:{building.id}:{c.id}")]
        for c in workers
    ]
    if len(workers) < slots and free:
        # same rarity-tab + pagination frame as the collection screen
        tab_rows, chunk, nav_rows, _tp, page, _n = creature_picker_frame(
            free, filt, page, _WORKER_PAGE,
            tab_cb=lambda f: f"bld_wpage:{building.id}:{f}:0",
            nav_cb=lambda f, p: f"bld_wpage:{building.id}:{f}:{p}",
        )
        rows += tab_rows
        for c in chunk:
            gain = influence.get(c.id, 0.0) * 100
            rows.append([btn(
                f"{creature_name(c)} (سطح {c.level}) — +{gain:.0f}٪",
                emoji_key="btn_workers",
                style=BUILD, callback_data=f"bld_assign:{building.id}:{c.id}",
            )])
        rows += nav_rows
    rows.append([back_btn(f"bld_pick:{building.id}")])
    return InlineKeyboardMarkup(rows)


def group_workers_keyboard(
    building: Building, workers, slots: int, free, influence: dict,
    owner_id: int, filt: str = "all", page: int = 0,
) -> InlineKeyboardMarkup:
    """Same worker UI as the DM, but every button is owner-scoped for the group."""
    from bot.handlers.private import creature_picker_frame

    rows = [
        [btn(
            f"ترک کار: {creature_name(c)} (سطح {c.level})",
            emoji_key="btn_delete", style=DANGER,
            callback_data=_grpa("wrku", owner_id, f"{building.id}:{c.id}"),
        )]
        for c in workers
    ]
    if len(workers) < slots and free:
        tab_rows, chunk, nav_rows, _tp, page, _n = creature_picker_frame(
            free, filt, page, _WORKER_PAGE,
            tab_cb=lambda f: _grpa("wrkp", owner_id, f"{building.id}:{f}:0"),
            nav_cb=lambda f, p: _grpa("wrkp", owner_id, f"{building.id}:{f}:{p}"),
        )
        rows += tab_rows
        for c in chunk:
            gain = influence.get(c.id, 0.0) * 100
            rows.append([btn(
                f"{creature_name(c)} (سطح {c.level}) — +{gain:.0f}٪",
                emoji_key="btn_workers", style=BUILD,
                callback_data=_grpa("wrka", owner_id, f"{building.id}:{c.id}"),
            )])
        rows += nav_rows
    # ``origin`` is baked into the open callback (``wrk:mine:id`` / ``wrk:bld:id``);
    # wrkback keeps the same tag so back lands on the mine overview or the building card.
    origin = getattr(building, "_group_wrk_origin", "mine")
    rows.append([btn(
        "بازگشت", emoji_key="btn_back", style=NAV,
        callback_data=_grpa("wrkback", owner_id, f"{origin}:{building.id}"),
    )])
    return InlineKeyboardMarkup(rows)


async def building_workers_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    building_id = int(parts[1])
    # bld_workers:<id>  OR  bld_wpage:<id>:<filt>:<page>
    filt = parts[2] if len(parts) > 3 else "all"
    page = int(parts[3]) if len(parts) > 3 else 0
    try:
        _user, building, workers, slots, free, influence = await run_db(
            _workers_sync, update.effective_user, building_id
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        _workers_text(building, workers, slots, free, influence),
        parse_mode="HTML",
        reply_markup=_workers_keyboard(building, workers, slots, free, influence, filt, page),
    )


def _assign_sync(tg_user, building_id, creature_id, attach: bool):
    user, _ = get_or_create_user(tg_user)
    try:
        building = Building.objects.get(id=building_id, owner=user)
    except Building.DoesNotExist:
        raise GameError("این ساختمون پیدا نشد.")
    try:
        creature = Creature.objects.get(id=creature_id, owner=user)
    except Creature.DoesNotExist:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    if attach:
        assign(user, building, creature)
    else:
        unassign(user, creature)
    building.refresh_from_db()  # pick up the re-locked banked_pending for the re-render
    workers = assigned_creatures(building)
    free = free_creatures(user)
    return (
        creature,
        building,
        workers,
        worker_slots(building),
        free,
        _influence_map([*workers, *free], building),
    )


async def building_assign_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, building_id, creature_id = query.data.split(":")
    attach = action == "bld_assign"
    try:
        creature, building, workers, slots, free, influence = await run_db(
            _assign_sync, update.effective_user, int(building_id), int(creature_id), attach
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    verb = "سر کار رفت" if attach else "برگشت"
    await query.answer(f"{creature_name(creature)} {verb} · تولیدِ جمع‌شده سر جاشه ✅")
    await safe_edit_message_text(
        query,
        _workers_text(building, workers, slots, free, influence),
        parse_mode="HTML",
        reply_markup=_workers_keyboard(building, workers, slots, free, influence),
    )


async def building_speedup_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, building_id, minutes = query.data.split(":")
    sync = _speedup_all_sync if query.data.startswith("bld_speedup_all:") else _speedup_do_sync
    try:
        view, completed, used = await run_db(sync, update.effective_user, int(building_id), int(minutes))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    if completed:
        await query.answer("🏆 ارتقا تموم شد!")
    else:
        await query.answer(f"⚡ {used} کارت استفاده شد!" if used > 1 else "⚡ سرعت گرفت!")
    await safe_edit_message_text(
        query,
        _building_detail_text(view),
        parse_mode="HTML",
        reply_markup=_building_detail_keyboard(view),
    )


def _buy_builder_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    buy_second_builder(user)
    buildings = get_or_create_buildings(user)
    upgrades = active_upgrades(user)
    upgrading_ids = {u.building_id for u in upgrades}
    slots = builder_slots(user)
    buildings.sort(key=lambda b: (b.building_type != constants.MAIN_BUILDING, b.building_type))
    rows = [(b, pending_amount(b), is_unlocked(user, b.building_type)) for b in buildings]
    return (*_rows_for(user, rows), upgrading_ids, main_hall_level(user), len(upgrades), slots, user.diamonds)


async def building_buy_builder_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«خرید کارگر دوم» — confirm first (it costs diamonds), then buy on «تأیید»."""
    query = update.callback_query
    await query.answer()
    cost = constants.SECOND_BUILDER_DIAMONDS
    keyboard = InlineKeyboardMarkup([
        [btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data="bld_buy_builder_do"),
         btn("انصراف", emoji_key="btn_cancel", style=DANGER, callback_data="menu:buildings")],
    ])
    await safe_edit_message_text(
        query,
        f"👷‍♂️ <b>خرید کارگر دوم</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>با خرید کارگر دوم می‌تونی هم‌زمان دو ساختمون رو ارتقا بدی و سرعت ساخت‌وسازت دو برابر شه.</i>\n\n"
        f"💰 هزینه: <code>{cost:,} الماس</code> (دائمی)\n\n"
        f"آیا برای خرید کارگر دوم اطمینان داری؟",
        parse_mode="HTML", reply_markup=keyboard,
    )


async def building_buy_builder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        building_rows, newcomer, upgrading_ids, hall_level, busy_count, slots, diamonds = await run_db(
            _buy_builder_sync, update.effective_user
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("👷‍♂️ کارگر دوم فعال شد! حالا می‌تونی هم‌زمان دو ساختمون رو ارتقا بدی.", show_alert=True)
    await safe_edit_message_text(
        query,
        _buildings_text(busy_count, slots, hall_level, newcomer),
        parse_mode="HTML",
        reply_markup=_buildings_keyboard(building_rows, newcomer, upgrading_ids, busy_count, slots, diamonds),
    )


def _bank_state_sync(tg_user, take_notice: bool = True):
    """`take_notice=False`: only look — the interest receipt stays for the screen that shows it."""
    from game.bank import snapshot

    from game.bank import take_interest_notice

    user, _ = get_or_create_user(tg_user)
    building = Building.objects.filter(owner=user, building_type="trade_hall").first()
    level = building.level if building is not None else 0
    info = snapshot(user, level) if level else None
    if info is not None and take_notice:
        info["notice"], info["notice_days"] = take_interest_notice(user)
    return level, info


def _bank_text(level, info) -> str:
    if not level:
        return (
            "🏦 <b>بانک طلا</b>\n\n"
            "هنوز ساخته نشده. از «ساختمان‌ها» بسازش؛ با تالار مِهر سطح ۲ باز می‌شود."
        )
    if brief.on():
        return "\n".join([f"🏦 <b>بانک طلا</b> · سطح <code>{level}</code>", *_brief_bank(info)])
    from game.bank import withdraw_lines

    lines = [
        "🏦 <b>بانک طلا</b>",
        f"موجودی بانک: <code>{info['gold']:,}</code> / <code>{info['cap']:,}</code>",
        f"طلای آزاد: <code>{info['wallet']:,}</code>",
        f"قابل واریز: <code>{info['deposit_left']:,}</code>",
        *withdraw_lines(info),
        "",
    ]
    from game.bank import interest_notice_text

    notice = interest_notice_text(info.get("notice") or 0, info.get("notice_days") or 0)
    if notice:
        lines.append(f"💰 {notice}")
    lines.append(
        f"روزانه <b>{constants.BANK_INTEREST_PERCENT}٪</b> از مبلغ بانک به عنوان سود به موجودی شما اضافه می‌شود."
    )
    lines.append("واریز از طلای آزاد است و سقف روزانه‌ی حساب تازه را کم نمی‌کند.")
    if info["young"]:
        lines.append(f"🆕 دریافت از دیگران تا یک هفته: <code>{info['receive_left']:,}</code> مانده‌ی امروز")
    return "\n".join(lines)


def _bank_button_rows(info: dict, owner_id: int | None) -> list:
    """Deposit and withdraw, plus one tap for the most that fits right now."""
    tail = f":{owner_id}" if owner_id else ""
    return [
        [
            btn("واریز", emoji_key="btn_deposit", style=CONFIRM, callback_data=f"bank_move:in{tail}"),
            btn("برداشت", emoji_key="btn_collect", style=PRIMARY, callback_data=f"bank_move:out{tail}"),
        ],
        [
            btn(
                "حداکثر واریز" if brief.on() else f"حداکثر واریز {info['deposit_left']:,}",
                emoji_key="btn_deposit",
                style=CONFIRM,
                callback_data=f"bank_max:in{tail}",
            ),
            btn(
                "حداکثر برداشت" if brief.on() else f"حداکثر برداشت {info['withdraw_now']:,}",
                emoji_key="btn_collect",
                style=BUILD,
                callback_data=f"bank_max:out{tail}",
            ),
        ],
    ]


def _bank_keyboard(level, info, owner_id: int | None = None, in_group: bool = False) -> InlineKeyboardMarkup:
    rows = []
    if level and info:
        rows.extend(_bank_button_rows(info, owner_id))
    elif not in_group:
        rows.append([btn("ساختمان‌ها", emoji_key="btn_buildings", style=BUILD, callback_data="menu:buildings")])
    if not in_group:
        rows.append([back_btn("menu:hub_base", "پایگاه")])
    return InlineKeyboardMarkup(rows)


_BANK_AMOUNTS = (1_000, 5_000, 10_000, 50_000, 100_000, 500_000, 1_000_000, 5_000_000, 10_000_000)


def _bank_amount_keyboard(direction: str, limit: int, owner_id: int) -> InlineKeyboardMarkup:
    """A group's answer to «واریز» / «برداشت»: ready amounts. (In the DM the player types one;
    waiting for a number in a group made the bot answer everyone's chatter.)"""
    style = CONFIRM if direction == "in" else PRIMARY
    amounts = [a for a in _BANK_AMOUNTS if a < limit][-4:]
    cells = [btn(f"{a:,}", emoji_key="btn_deposit" if direction == "in" else "btn_collect", style=style,
                 callback_data=f"bank_amt:{direction}:{owner_id}:{a}") for a in amounts]
    rows = [cells[i:i + 2] for i in range(0, len(cells), 2)]
    label = "حداکثر"
    rows.append([btn(f"{label} {limit:,}", emoji_key="btn_deposit" if direction == "in" else "btn_collect",
                     style=BUILD, callback_data=f"bank_max:{direction}:{owner_id}")])
    rows.append([back_btn(f"bank_move:home:{owner_id}")])
    return InlineKeyboardMarkup(rows)


def _bank_nothing_left(info: dict | None, direction: str) -> str | None:
    """Why nothing can be moved right now, or None when something can."""
    if not info:
        return "بانک ساخته نشده. از ساختمان‌ها «بانک طلا» را بساز."
    if direction == "in":
        if info["deposit_left"] > 0:
            return None
        return "طلای آزادی برای واریز نداری." if info["wallet"] <= 0 else "بانک پر است و جای خالی ندارد."
    if info["withdraw_now"] > 0:
        return None
    return "بانکت خالی است." if info["gold"] <= 0 else "سقف برداشت امروزت پر شده. طلات توی بانک امنه و از 12 شب دوباره می‌تونی برداری."


def _in_group(update) -> bool:
    chat = update.effective_chat
    return chat is not None and chat.type in ("group", "supergroup")


async def bank_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None,
                     pick: str | None = None) -> None:
    """`pick` ("in" | "out"): show the group's ready amounts instead of the normal buttons."""
    level, info = await run_db(_bank_state_sync, update.effective_user)
    user = update.effective_user
    grouped = _in_group(update)
    text = _bank_text(level, info)
    markup = _bank_keyboard(level, info, user.id if user else None, grouped)
    if pick and user is not None:
        stuck = _bank_nothing_left(info, pick)
        if stuck is None:
            limit = info["deposit_left"] if pick == "in" else info["withdraw_now"]
            markup = _bank_amount_keyboard(pick, limit, user.id)
            if grouped:
                text = _bank_pick_text(info, pick)
        else:
            note = f"⚠️ {stuck}"
    if note:
        text += "\n\n" + note
    from game.media import get_building_image_path

    photo = get_building_image_path("trade_hall", level or 1)
    return await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=markup)


_BANK_FILLER = frozenset(("بانک", "طلا", "طلای", "طلاهام", "طلام", "از", "به", "تو", "توی", "داخل", "رو", "را", "کن"))


def _bank_pick_text(info: dict, direction: str) -> str:
    """A group's «واریز» / «برداشت»: what is there, what can move, and how to say how much."""
    if direction == "in":
        lines = ["📥 <b>واریز به بانک</b>", f"طلای آزاد: <code>{info['wallet']:,}</code>",
                 f"قابل واریز: <b>{info['deposit_left']:,}</b>"]
    else:
        lines = ["📤 <b>برداشت از بانک</b>", f"موجودی: <code>{info['gold']:,}</code>",
                 f"قابل برداشت امروز: <b>{info['withdraw_now']:,}</b>"]
    return "\n".join(lines + ["", "مبلغ رو بزن، یا ریپلای کن و عدد بفرست."])



def parse_group_bank(norm: str):
    """Group text → ("in"|"out", amount|"max"|None). None means not a bank word.

    Bare «بانک» opens the trade_hall building card (keywords.building_type_for_word), and bare
    «برداشت» / «برداشت همه» stay the mine collect words: a withdrawal has an amount or says
    «بانک». The words may come in any natural order: «برداشت 5000», «برداشت طلا از بانک»,
    «برداشت 5000 طلا از بانک», «بانک برداشت 5000». Anything else in the message = not a bank word.
    """
    import re

    words = re.sub(r"\b(از|به)(?=بانک)", r"\1 ", norm).split()   # «ازبانک»
    if words[:1] == ["بانک"]:
        words = words[1:] + ["بانک"]
    if not words or words[0] not in ("واریز", "برداشت"):
        return None
    direction = "in" if words[0] == "واریز" else "out"
    says_bank = direction == "in" or "بانک" in words
    raw = " ".join(w for w in words[1:] if w not in _BANK_FILLER)
    if not raw:
        return (direction, None) if says_bank else None
    if raw in ("همه", "حداکثر", "کل"):
        return (direction, "max") if says_bank else None
    plain = re.sub("[,٬،_]", "", raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")))
    if not re.fullmatch(r"[\d.]+(?: \d{3})*(?: ?(?:هزار|میلیون|k|m))?", plain):   # «5 10» isn't 510
        return None
    amount = _parse_gold(raw)
    if amount is None or amount <= 0:
        return None
    # Amounts are unambiguous («برداشت ۵۰۰۰۰») — don't require the word «بانک»
    # (that word is only needed for bare «برداشت» / «برداشت همه» so mine-collect wins).
    return direction, amount


async def group_bank(update, context, kind: str, amount) -> None:
    from bot.handlers.group_panels import _remember

    message = update.effective_message
    user = update.effective_user
    if user is not None and user.id == 1087968824:
        await message.reply_text("این پیام با ادمین ناشناس آمده و طلای خودت را نمی‌بیند. ناشناس بودن را خاموش کن.")
        return
    _remember(message.chat_id, message.message_id, user.id)
    if kind == "panel" or amount is None:
        if kind in ("in", "out"):
            import time

            # Arm awaiting so a reply-to-bot with a bare number works; without a
            # reply, chatter is ignored (_maybe_capture_group_reply).
            action = "bank_in" if kind == "in" else "bank_out"
            context.user_data["awaiting_player_input"] = {
                "action": action, "started_at": time.time(),
            }
            await bank_panel(update, context, pick=kind)
            return
        await bank_panel(update, context)
        return
    if amount == "max":
        try:
            moved = await run_db(_max_sync, user, kind)
        except GameError as exc:
            await message.reply_text(f"⚠️ {exc}")
            return
    else:
        try:
            moved = await run_db(_move_sync, user, kind, amount)
        except GameError as exc:
            await message.reply_text(f"⚠️ {exc}")
            return
    verb = "واریز شد" if kind == "in" else "به موجودی آزاد آمد"
    await message.reply_text(f"✅ <code>{moved:,}</code> طلا {verb}.", parse_mode="HTML")


def _parse_gold(text: str) -> int | None:
    import re

    raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    raw = raw.replace(",", "").replace("٬", "").replace("،", "").replace(" ", "").replace("_", "")
    mult = 1
    if raw.endswith("میلیون"):
        raw, mult = raw[:-6], 1_000_000
    elif raw.endswith("هزار"):
        raw, mult = raw[:-4], 1_000
    elif raw.endswith("m"):
        raw, mult = raw[:-1], 1_000_000
    elif raw.endswith("k"):
        raw, mult = raw[:-1], 1_000
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "")
    if not raw.isdigit():
        return None
    return int(raw) * mult


def _move_sync(tg_user, direction: str, amount: int) -> int:
    from django.db import transaction

    from game.bank import deposit_from_wallet, withdraw_amount

    user, _ = get_or_create_user(tg_user)
    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        building = Building.objects.filter(owner=user, building_type="trade_hall").first()
        level = building.level if building is not None else 0
        if level < 1:
            raise GameError("بانک ساخته نشده. از ساختمان‌ها «بانک طلا» را بساز.")
        if direction == "in":
            return deposit_from_wallet(user, level, amount)
        return withdraw_amount(user, level, amount)


def _max_sync(tg_user, direction: str) -> int:
    from game.bank import snapshot, sync_wallet

    user, _ = get_or_create_user(tg_user)
    sync_wallet(user)
    building = Building.objects.filter(owner=user, building_type="trade_hall").first()
    level = building.level if building is not None else 0
    info = snapshot(user, level) if level else None
    stuck = _bank_nothing_left(info, direction)
    if stuck:
        raise GameError(stuck)
    return _move_sync(tg_user, direction, info["deposit_left"] if direction == "in" else info["withdraw_now"])


async def apply_bank_text(update, context, action: str, text: str) -> None:
    message = update.effective_message
    chat = update.effective_chat
    in_group = chat is not None and chat.type in ("group", "supergroup")
    amount = _parse_gold(text)
    if amount is None or amount <= 0:
        if in_group:
            # Don't nag the group — treat junk/chatter as cancel and stay quiet.
            context.user_data.pop("awaiting_player_input", None)
            return
        import time

        context.user_data["awaiting_player_input"] = {"action": action, "started_at": time.time()}
        await message.reply_text("⚠️ فقط یه عدد بفرست. مثلاً ۵۰۰۰۰")
        return
    direction = "in" if action == "bank_in" else "out"
    try:
        moved = await run_db(_move_sync, update.effective_user, direction, amount)
    except GameError as exc:
        if in_group:
            # One short error is enough; don't re-arm awaiting (avoids reply-spam).
            context.user_data.pop("awaiting_player_input", None)
        await message.reply_text(f"⚠️ {exc}")
        return
    verb = "واریز شد" if direction == "in" else "به موجودی آزاد آمد"
    await message.reply_text(f"✅ <code>{moved:,}</code> طلا {verb}.", parse_mode="HTML")
    await bank_panel(update, context)


def _own_bank_tap(query) -> bool:
    parts = query.data.split(":")
    if len(parts) < 3:
        return True
    return query.from_user is not None and str(query.from_user.id) == parts[2]


async def _refuse_bank_tap(query) -> bool:
    if not _own_bank_tap(query):
        await query.answer("این پنل مال تو نیست — خودت «بانک» را بفرست.", show_alert=True)
        return True
    if query.from_user is not None and query.from_user.id == 1087968824:
        await query.answer("ادمین ناشناس طلای خودش را ندارد. ناشناس بودن را خاموش کن.", show_alert=True)
        return True
    return False


async def bank_move_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if await _refuse_bank_tap(query):
        return
    direction = query.data.split(":")[1]
    if direction == "home":   # «بازگشت» from the ready amounts
        await query.answer()
        await bank_panel(update, context)
        return
    import time

    action = "bank_in" if direction == "in" else "bank_out"
    # Groups: arm awaiting so a *reply-to-this-message* with a bare amount works
    # (_maybe_capture_group_reply only accepts bank_in/bank_out). Ready-amount
    # buttons stay the primary path; free-text without reply is still ignored.
    context.user_data["awaiting_player_input"] = {"action": action, "started_at": time.time()}
    if _in_group(update):
        _level, info = await run_db(_bank_state_sync, update.effective_user, False)
        stuck = _bank_nothing_left(info, direction)
        if stuck:
            context.user_data.pop("awaiting_player_input", None)
            await query.answer(stuck, show_alert=True)
            return
        await query.answer()
        await bank_panel(update, context, pick=direction)
        return

    await query.answer()
    await bank_panel(update, context, note="عدد را بفرست، یا حداکثر را بزن.")


async def bank_amount_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """One of the group's ready amounts: bank_amt:<in|out>:<owner>:<amount>."""
    query = update.callback_query
    if await _refuse_bank_tap(query):
        return
    _, direction, _owner, amount = query.data.split(":")
    try:
        moved = await run_db(_move_sync, update.effective_user, direction, int(amount))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    verb = "واریز شد" if direction == "in" else "برداشت شد"
    await query.answer(f"{moved:,} طلا {verb}.", show_alert=True)
    await bank_panel(update, context)


async def bank_max_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if await _refuse_bank_tap(query):
        return
    direction = query.data.split(":")[1]
    try:
        moved = await run_db(_max_sync, update.effective_user, direction)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    verb = "واریز شد" if direction == "in" else "برداشت شد"
    await query.answer(f"{moved:,} طلا {verb}.", show_alert=True)
    await bank_panel(update, context)


async def _bank_interest_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    from game.bank import pay_all_interest

    await run_db(pay_all_interest)


def register(application) -> None:
    application.add_handler(CommandHandler("buildings", buildings_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(building_buy_builder_prompt, pattern=r"^bld_buy_builder$"))
    application.add_handler(CallbackQueryHandler(building_buy_builder_callback, pattern=r"^bld_buy_builder_do$"))
    application.add_handler(CallbackQueryHandler(building_pick_callback, pattern=r"^bld_pick:"))
    application.add_handler(CallbackQueryHandler(building_collect_callback, pattern=r"^bld_collect:"))
    application.add_handler(CallbackQueryHandler(building_bank_callback, pattern=r"^bld_bank:"))
    application.add_handler(CallbackQueryHandler(bank_move_callback, pattern=r"^bank_move:"))
    application.add_handler(CallbackQueryHandler(bank_max_callback, pattern=r"^bank_max:"))
    application.add_handler(CallbackQueryHandler(bank_amount_callback, pattern=r"^bank_amt:(?:in|out):\d+:\d+$"))
    if application.job_queue:
        import datetime
        from zoneinfo import ZoneInfo

        application.job_queue.run_daily(
            _bank_interest_job,
            time=datetime.time(0, 0, tzinfo=ZoneInfo("Asia/Tehran")),
            name="bank_interest",
            job_kwargs={"misfire_grace_time": 15 * 60},
        )
    application.add_handler(CallbackQueryHandler(building_upgrade_callback, pattern=r"^bld_upgrade:"))
    application.add_handler(CallbackQueryHandler(building_finish_ask_callback, pattern=r"^bld_finish_ask:"))
    application.add_handler(CallbackQueryHandler(building_finish_callback, pattern=r"^bld_finish:"))
    application.add_handler(CallbackQueryHandler(building_cancel_ask_callback, pattern=r"^bld_cancel_ask:"))
    application.add_handler(CallbackQueryHandler(building_cancel_callback, pattern=r"^bld_cancel:"))
    application.add_handler(
        CallbackQueryHandler(building_speedup_list_callback, pattern=r"^bld_speedup_list:")
    )
    application.add_handler(CallbackQueryHandler(building_speedup_do_callback, pattern=r"^bld_speedup_(do|all):"))
    application.add_handler(CallbackQueryHandler(building_workers_callback, pattern=r"^bld_(workers|wpage):"))
    application.add_handler(
        CallbackQueryHandler(building_assign_callback, pattern=r"^bld_(assign|unassign):")
    )

"""«🕳 غار هیولا» — the Monster Cave (propagation) screens.

Two creatures go into the cave and lay a mystery egg that hatches over real
time. The whole point is the surprise: while the egg incubates, NOTHING about
what's inside is shown — not the species, not the rarity — because the child
isn't even rolled until the moment it hatches (see game/breeding.collect). The
reveal only happens on hatch, under a Telegram spoiler.

Three states, one screen each: nothing running (send two parents in), an egg
ticking down (wait / abandon), and a ready egg (hatch). The panel always
re-renders into whichever state applies, so a player can leave and come back
without the bot needing to remember where they were.
"""

import asyncio

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.gates import hall_gated
from bot.utils import alert_text
from bio_lab.models import Creature
from bio_lab.repository import creature_name, get_or_create_user
from bot import live
from bot.buttons import BUILD, CONFIRM, DANGER, LIST, NAV, PRIMARY, back_btn, back_only_keyboard, btn
from bot.utils import _lock_group_personal_panel, run_db, safe_edit_message_text, send_screen
from game import breeding, constants
from game.buildings import is_built
from game.creature import GameError
from game.emoji import get_emoji
from game.media import get_cave_image_path, get_creature_image_path

_AWAIT_KEY = "breeding_parent_a"
# the colour of the light leaking from a cracking egg — the newborn's rarity, one beat early
_GLOW = {"common": "⚪ سفید", "rare": "🔵 آبی", "epic": "🟣 بنفش", "legendary": "🟡 طلایی", "mythic": "🔴 سرخ"}


def _format_remaining(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} ساعت" + (f" و {minutes} دقیقه" if minutes else "")
    if minutes:
        return f"{minutes} دقیقه"
    return f"{max(1, secs)} ثانیه"


def _panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    jobs = breeding.active_jobs(user)
    eggs = breeding.active_eggs(user)
    max_jobs = breeding.max_cave_jobs(user)
    job_views = [
        {
            "id": j.id,
            "parent_a_name": j.parent_a.name,
            "parent_b_name": j.parent_b.name,
            "ready": breeding.ready(j),
            "seconds_left": breeding.seconds_left(j),
            "finish_price": breeding.cave_finish_price(j),
            "pity": breeding.pair_pity(user, j.parent_a, j.parent_b),
        }
        for j in jobs
    ]
    return {
        "user": user,
        "built": is_built(user, breeding.BREEDING_BUILDING),
        "jobs": job_views,
        "job": jobs[0] if jobs else None,
        "max_jobs": max_jobs,
        "eggs": [
            {
                "id": e.id,
                "ready": breeding.egg_ready(e),
                "seconds_left": breeding.egg_seconds_left(e),
                "finish_price": breeding.egg_finish_price(e),
                "sure": e.same_rarity and breeding.pity_count(user, e.base_rarity) >= constants.CAVE_PITY_MISSES,
            }
            for e in eggs
        ],
        "free_count": len(breeding.parent_candidates(user)),
        "warm": breeding.warm_status(user),
    }


_CAVE_PER_PAGE = 8


def _rarity_counts(cands: list) -> dict:
    counts: dict = {}
    for c in cands:
        counts[c.rarity] = counts.get(c.rarity, 0) + 1
    return counts


def _filter_sort(cands: list, filt: str) -> list:
    """Filter to one rarity (or 'all') and sort rarest-and-strongest first, so the
    list is fully separated by نایابی and the best pairs are easiest to reach."""
    order = {r: i for i, r in enumerate(constants.RARITY_ORDER)}
    if filt != "all":
        cands = [c for c in cands if c.rarity == filt]
    return sorted(cands, key=lambda c: (order.get(c.rarity, 0), c.level), reverse=True)


def _tab_rows(cands: list, filt: str, cb) -> list:
    """A row (or two) of rarity-filter tabs — only rarities the player actually has,
    plus «همه». `cb(filter_value)` builds each tab's callback_data."""
    counts = _rarity_counts(cands)
    tabs = [btn(("• " if filt == "all" else "") + f"همه ({len(cands)})", style=NAV, callback_data=cb("all"))]
    for r in reversed(constants.RARITY_ORDER):
        if counts.get(r):
            mark = "• " if filt == r else ""
            tabs.append(btn(f"{mark}{constants.RARITY_LABELS[r].split()[-1]} ({counts[r]})", emoji_key=f"btn_rarity_{r}", style=NAV, callback_data=cb(r)))
    return [tabs[i:i + 3] for i in range(0, len(tabs), 3)]


def _page_slice(items: list, page: int) -> tuple[list, int, int]:
    total_pages = max(1, (len(items) + _CAVE_PER_PAGE - 1) // _CAVE_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start = page * _CAVE_PER_PAGE
    return items[start:start + _CAVE_PER_PAGE], page, total_pages


def _nav_row(page: int, total_pages: int, cb) -> list:
    """Prev/next page buttons; `cb(page_index)` builds each callback_data."""
    row = []
    if page > 0:
        row.append(btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=cb(page - 1)))
    if total_pages > 1:
        row.append(btn(f"صفحه {page + 1}/{total_pages}", style=NAV, callback_data="brd_noop"))
    if page < total_pages - 1:
        row.append(btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=cb(page + 1)))
    return [row] if row else []


def _parent_a_render(candidates: list, filt: str = "all", page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "🕳 <b>غار هیولا — جفت بفرست</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<blockquote>دو هیولای آزاد رو بفرست توی غار. اول جفت‌گیری می‌کنن، بعد یه <b>تخم</b> "
        "می‌ذارن و آزاد می‌شن؛ تخم جدا رشد می‌کنه تا سر باز کنه.\n\n"
        "قوانین رده‌ی تخم:\n"
        "▫️ هم‌رده: <code>۶۰٪</code> همان رده / <code>۴۰٪</code> پایین‌تر\n"
        "▫️ متفاوت‌رده: شانس رده‌ی بالاتر <code>۲۵٪</code> تا <code>۶٪</code> (هرچی فاصله بیشتر، کمتر)\n"
        "▫️ نوزاد کریستال/پلاسما: شانس رده‌ی بالاتر نصف\n"
        "رده هرگز بالاتر از والدین نمی‌رود.</blockquote>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>والد اول رو انتخاب کن:</b> <i>(با تب نایابی جدا کن)</i>"
    )
    rows = _tab_rows(candidates, filt, lambda f: f"brd_ap:{f}:0")
    shown, page, total_pages = _page_slice(_filter_sort(candidates, filt), page)
    rows += [
        [btn(
            f"{creature_name(c)} {'⭐' * c.star_level} · {constants.RARITY_LABELS[c.rarity]} · Lv{c.level}",
            style=LIST, callback_data=f"brd_a:{c.id}",
        )]
        for c in shown
    ]
    rows += _nav_row(page, total_pages, lambda p: f"brd_ap:{filt}:{p}")
    rows.append([back_btn("menu:breeding")])
    return text, InlineKeyboardMarkup(rows)


def _parent_b_render(parent_a, candidates: list, filt: str = "all", page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"{get_emoji('lab')} والد اول: <b>{parent_a.name}</b>\n"
        f"✨ نایابی: <b>{constants.RARITY_LABELS[parent_a.rarity]}</b>\n"
        f"📦 سطح: <code>{parent_a.level}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>حالا والد دوم رو انتخاب کن:</b> <i>(با تب نایابی جدا کن)</i>"
    )
    rows = _tab_rows(candidates, filt, lambda f: f"brd_bp:{parent_a.id}:{f}:0")
    shown, page, total_pages = _page_slice(_filter_sort(candidates, filt), page)
    rows += [
        [btn(
            f"{creature_name(c)} {'⭐' * c.star_level} · {constants.RARITY_LABELS[c.rarity]} · Lv{c.level}",
            style=LIST, callback_data=f"brd_b:{parent_a.id}:{c.id}",
        )]
        for c in shown
    ]
    rows += _nav_row(page, total_pages, lambda p: f"brd_bp:{parent_a.id}:{filt}:{p}")
    rows.append([back_btn("menu:breeding")])
    return text, InlineKeyboardMarkup(rows)


def _pity_line(p: dict) -> str:
    """«شمارنده‌ی شانس» of a same-rarity pair: ●●○ and what it means."""
    label = constants.RARITY_LABELS[p["rarity"]]
    pips = "●" * p["count"] + "○" * (p["need"] - p["count"])
    if p["sure"]:
        return f"🌟 <b>شمارنده‌ی شانس پره:</b> تخم بعدیِ {label} تضمینیه!"
    return f"🎯 شمارنده‌ی شانس {label}: {pips} <i>(پر که بشه، بعدی تضمینیه)</i>"


def _panel_render(view: dict) -> tuple[str, InlineKeyboardMarkup]:
    hall = constants.BUILDING_LABELS[breeding.BREEDING_BUILDING]

    if not view["built"]:
        text = (
            f"🕳 <b>غار هیولا</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"🔒 اول باید <b>{hall}</b> رو از «🏗 ساختمون‌ها» بسازی تا غار باز شه."
        )
        rows = [
            [btn("ساختمون‌ها", emoji_key="btn_buildings", style=PRIMARY, callback_data="menu:buildings")],
            [back_btn("menu:hub_creature", "بازگشت به هیولا")],
        ]
        return text, InlineKeyboardMarkup(rows)

    lines = ["🕳 <b>غار هیولا</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    rows: list = []

    # ── cave (phase 1: mating) ────────────────────────────────────────────────
    jobs = view.get("jobs", [])
    max_jobs = view.get("max_jobs", 1)

    if jobs:
        for idx, j in enumerate(jobs, 1):
            job_num = f" #{idx}" if max_jobs > 1 or len(jobs) > 1 else ""
            lines.append(f"💞 <b>جفت‌گیری در غار{job_num}</b>")
            lines.append(f"<blockquote>والد اول: <b>{j['parent_a_name']}</b>\nوالد دوم: <b>{j['parent_b_name']}</b></blockquote>")
            if j.get("pity"):
                lines.append(_pity_line(j["pity"]))
            if j["ready"]:
                lines.append("✅ <b>جفت‌گیری تموم شد!</b> بزن تا تخم بذارن و آزاد شن.\n")
                rows.append([btn(f"تخم بذار{job_num}", emoji_key="btn_hatch", style=CONFIRM, callback_data=f"brd_lay:{j['id']}")])
            else:
                lines.append(f"⏱ زمان باقیمانده: <code>{_format_remaining(j['seconds_left'])}</code> · ساعت {live.at(j['seconds_left'])}")
                w = view["warm"]
                if w["left"] <= 0:
                    lines.append(f"🔥 گرم کردن امروز تموم شد (<code>{w['daily']}</code> از <code>{w['daily']}</code>)\n")
                elif w["wait"] > 0:
                    lines.append(f"🔥 غار هنوز گرمه؛ <code>{_format_remaining(w['wait'])}</code> دیگه دوباره گرمش کن "
                                 f"(امروز <code>{w['left']}</code> بار دیگه)\n")
                else:
                    lines.append(f"🔥 گرمش کن تا <code>{w['minutes'] // 60}</code> ساعت زودتر تخم بذارن · رایگان "
                                 f"(امروز <code>{w['left']}</code> بار دیگه)\n")
                    rows.append([btn(f"گرم کن{job_num} · {w['minutes'] // 60} ساعت کمتر", emoji_key="btn_cave_warm",
                                     style=CONFIRM, callback_data=f"brd_warm:{j['id']}")])
                rows.append(
                    [
                        btn(f"فوری‌کن{job_num} ({j['finish_price']} الماس)", emoji_key="btn_instant", style=PRIMARY, callback_data=f"brd_cave_finish_ask:{j['id']}"),
                        btn(f"لغو{job_num}", emoji_key="btn_cancel", style=DANGER, callback_data=f"brd_cancel:{j['id']}"),
                    ]
                )
        if len(jobs) < max_jobs:
            lines.append(f"✨ ظرفیت غار: <code>{len(jobs)}</code> / <code>{max_jobs}</code>")
            if view["free_count"] >= 2:
                rows.append([btn(f"جفت بعدی ({len(jobs) + 1}/{max_jobs})", emoji_key="btn_breeding", style=CONFIRM, callback_data="brd_new")])
            else:
                lines.append("<i>برای فرستادن جفت بعدی حداقل ۲ هیولای آزاد لازم داری.</i>")
    else:
        if view["free_count"] >= 2:
            lines.append("🕳 غار خالیه — یه جفت بفرست تا جفت‌گیری کنن و تخم بذارن.")
            rows.append([btn("جفت بفرست غار", emoji_key="btn_breeding", style=CONFIRM, callback_data="brd_new")])
        else:
            lines.append("🕳 غار خالیه. برای جفت‌گیری حداقل <b>دو</b> هیولای آزاد لازم داری.")
            lines.append("<i>موجود فعال و هیولاهایی که سر کارن حساب نمی‌شن.</i>")

    # ── eggs (phase 2: incubating, decoupled from the cave) ───────────────────
    eggs = view["eggs"]
    if eggs:
        lines.append("")
        lines.append(f"{get_emoji('egg')} <b>تخم‌های در حال رشد (<code>{len(eggs)}</code>):</b>")
        for i, e in enumerate(eggs, 1):
            if e["ready"]:
                sure = " · 🌟 <b>تضمینی!</b>" if e.get("sure") else ""
                lines.append(f"🐣 تخم <code>#{i}</code> — <b>آماده‌ی شکستنه!</b>{sure}")
                rows.append([btn(f"بشکن تخم #{i}", emoji_key="btn_hatch", style=CONFIRM, callback_data=f"brd_hatch:{e['id']}")])
            else:
                lines.append(f"🥚 تخم <code>#{i}</code> — ⏱ <code>{_format_remaining(e['seconds_left'])}</code>")
                rows.append(
                    [btn(f"فوری {i} · {e['finish_price']} الماس", emoji_key="btn_instant", style=PRIMARY, callback_data=f"brd_egg_finish_ask:{e['id']}")]
                )
        lines.append("\n<i>چی توی تخم‌هاست؟ تا نشکنیشون هیچ‌کس نمی‌دونه. هر تخم یه کم خاکه‌ی فلز هم از پوسته‌اش می‌ده.</i>")

    lines.append(f"\n{get_emoji('diamond')} موجودی الماس: <code>{view['user'].diamonds:,}</code>")
    rows.append([btn("راهنمای کامل غار", emoji_key="btn_help", style=NAV, callback_data="brd_guide")])
    rows.append([back_btn("menu:hub_creature", "بازگشت به هیولا")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _cave_guide_text() -> str:
    """A short, formatted rundown of the cave — shown from the «راهنمای کامل غار»
    button on the cave home screen. Every number comes from constants (English digits)."""
    lo = constants.CAVE_MATING_HOURS_BY_RARITY_SUM[0]
    hi = constants.CAVE_MATING_HOURS_BY_RARITY_SUM[8]
    gem_rate = constants.DIAMOND_FINISH_PER_HOUR * constants.CAVE_FINISH_MULTIPLIER
    lab = constants.RARITY_LABELS
    div = "━━━━━━━━━━━━━━━━━━━━"
    pairs = sorted(constants.BREEDING_DNA_COST_BY_PAIR.items(), key=lambda kv: -kv[1])
    dna_lines = "\n".join(
        f"▫️ {lab[a]} + {lab[b]}: <code>{cost:,}</code> دی‌ان‌ای" for (a, b), cost in pairs
    )
    shell = "، ".join(f"{lab[r]} <code>{d}</code>" for r, d in constants.CAVE_SHELL_DUST.items())
    warm_h = constants.CAVE_WARM_MINUTES // 60
    gap_h = constants.CAVE_WARM_COOLDOWN_MINUTES // 60
    return "\n".join([
        "📖 <b>راهنمای غار هیولا</b>",
        div,
        "🥚 <b>فرایند جفت‌گیری</b>",
        "<blockquote>دو هیولای آزاد رو انتخاب می‌کنی؛ جفت‌گیری انجام می‌شه (والدین بعد از تخم‌گذاری آزاد می‌شن) و یک تخم جدید به دست میاد که بعد از رشد، می‌شکنیش.</blockquote>",
        "",
        "🎲 <b>فرمول رده‌ی تخم</b>",
        "<blockquote>رده‌ی نوزاد هیچ‌وقت بالاتر از والدین نمی‌ره:\n"
        "▫️ والدین هم‌رده: <code>60%</code> همان رده / <code>40%</code> یک رده پایین‌تر\n"
        "▫️ والدین متفاوت‌رده: شانس رده‌ی بالاتر به فاصله‌ی دو والد بستگی داره — "
        "1 رده فاصله <code>25%</code>، 2 رده <code>15%</code>، 3 رده <code>10%</code>، 4 رده <code>6%</code>؛ "
        "وگرنه رده‌ی پایین‌تر.\n"
        "▫️ نوزاد کریستال یا پلاسما: شانس رده‌ی بالاتر <b>نصف</b> می‌شه (مثلاً <code>60%</code> ← <code>30%</code>).\n"
        "▫️ نژاد نوزاد: 50/50 نژاد یکی از والدین.</blockquote>",
        "",
        "🎯 <b>شمارنده‌ی شانس</b>",
        "<blockquote>▫️ فقط برای والدین هم‌رده: هر بار تخم رده‌ی بالا درنیاد، شمارنده‌ی همون رده یکی پر می‌شه.\n"
        f"▫️ وقتی <code>{constants.CAVE_PITY_MISSES}</code> بار پشت‌هم درنیومد، تخم بعدیِ همون رده <b>حتماً</b> رده‌ی بالا درمیاد.\n"
        "▫️ هر رده شمارنده‌ی خودش رو داره.</blockquote>",
        "",
        "⏱ <b>زمان‌بندی و محدودیت‌ها</b>",
        f"<blockquote>▫️ مدت جفت‌گیری: <code>{lo}</code> تا <code>{hi}</code> ساعت (بسته به نایابی)\n"
        "▫️ ظرفیت: 1 جفت همزمان (با اشتراک طلایی 2 جفت)\n"
        "▫️ مدت رشد تخم: <code>10 دقیقه</code> تا <code>1 ساعت</code></blockquote>",
        "",
        "🔥 <b>گرم کردن غار</b>",
        f"<blockquote>▫️ هر بار <code>{warm_h}</code> ساعت از زمان جفت‌گیری کم می‌کنه و رایگانه.\n"
        f"▫️ روزی <code>{constants.CAVE_WARM_DAILY}</code> بار، با <code>{gap_h}</code> ساعت فاصله بین هر دو بار.</blockquote>",
        "",
        "🧬 <b>هزینه دی‌ان‌ای</b> <i>(بر اساس ترکیب نایابی والدین)</i>",
        f"<blockquote>{dna_lines}</blockquote>",
        "",
        "💎 <b>فوری‌کردن</b>",
        f"<blockquote>▫️ نرخ پایه: حدود <code>{gem_rate}</code> الماس برای هر ساعت.\n"
        "هرچی زمان کمتری مونده باشه، ارزون‌تر حساب می‌شه.</blockquote>",
        "",
        "⚙️ <b>پوسته‌ی تخم</b>",
        f"<blockquote>هر تخمی که بشکنه خاکه‌ی فلز هم می‌ده: {shell}</blockquote>",
        "",
        "🐣 <b>مشخصات نوزاد</b>",
        "<blockquote>▫️ سطح اولیه: <code>سطح 1</code> و <code>1⭐</code>\n"
        "▫️ نوزاد هیچ قابلیتی به ارث نمی‌بره و رشدش از صفره.\n"
        "▫️ لغو جفت‌گیری دی‌ان‌ای رو برنمی‌گردونه.</blockquote>",
        div,
    ])


async def breeding_guide_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    keyboard = InlineKeyboardMarkup([[back_btn("menu:breeding", "بازگشت به غار")]])
    msg = query.message
    if msg is not None and getattr(msg, "photo", None):
        # the cave panel is a photo and a caption stops at 1024 chars — the guide is ~2K, so it
        # goes out as a plain text message instead (the back button brings the photo panel back)
        try:
            await msg.delete()
        except Exception:
            pass
        sent = await msg.chat.send_message(_cave_guide_text(), parse_mode="HTML", reply_markup=keyboard)
        _lock_group_personal_panel(update, sent, reply_markup=keyboard, callback_data=query.data)
        return
    await safe_edit_message_text(query, _cave_guide_text(), parse_mode="HTML", reply_markup=keyboard)


async def breeding_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    view = await run_db(_panel_sync, update.effective_user)
    text, keyboard = _panel_render(view)
    await send_screen(update, text, reply_markup=keyboard, photo=get_cave_image_path())


def _pick_b_sync(tg_user, parent_a_id):
    user, _ = get_or_create_user(tg_user)
    try:
        parent_a = Creature.objects.get(id=parent_a_id, owner=user)
    except Creature.DoesNotExist:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    return parent_a, breeding.parent_candidates(user, exclude_id=parent_a.id)


async def breeding_pick_a_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parent_a_id = int(query.data.split(":")[1])
    try:
        parent_a, candidates = await run_db(_pick_b_sync, update.effective_user, parent_a_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    if not candidates:
        await safe_edit_message_text(
            query,
            "⚠️ هیولای آزاد دیگه‌ای برای والد دوم نداری.",
            parse_mode="HTML",
            reply_markup=back_only_keyboard("menu:breeding"),
        )
        return
    text, keyboard = _parent_b_render(parent_a, candidates)
    photo = get_creature_image_path(parent_a)
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def breeding_a_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Rarity-tab / page navigation for the parent-A picker."""
    query = update.callback_query
    _, filt, page = query.data.split(":")
    candidates = await run_db(_new_pair_sync, update.effective_user)
    await query.answer()
    if len(candidates) < 2:
        await safe_edit_message_text(
            query, "⚠️ حداقل <b>دو</b> هیولای آزاد لازم داری.",
            parse_mode="HTML", reply_markup=back_only_keyboard("menu:breeding"),
        )
        return
    text, keyboard = _parent_a_render(candidates, filt, int(page))
    photo = get_cave_image_path()
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def breeding_b_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Rarity-tab / page navigation for the parent-B picker."""
    query = update.callback_query
    _, parent_a_id, filt, page = query.data.split(":")
    try:
        parent_a, candidates = await run_db(_pick_b_sync, update.effective_user, int(parent_a_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    if not candidates:
        await safe_edit_message_text(
            query, "⚠️ هیولای آزاد دیگه‌ای برای والد دوم نداری.",
            parse_mode="HTML", reply_markup=back_only_keyboard("menu:breeding"),
        )
        return
    text, keyboard = _parent_b_render(parent_a, candidates, filt, int(page))
    photo = get_creature_image_path(parent_a)
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def breeding_noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer()


def _preview_sync(tg_user, id_a, id_b):
    user, _ = get_or_create_user(tg_user)
    try:
        parent_a = Creature.objects.get(id=id_a, owner=user)
        parent_b = Creature.objects.get(id=id_b, owner=user)
    except Creature.DoesNotExist:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    return user, parent_a, parent_b, breeding.preview(user, parent_a, parent_b)


async def breeding_pick_b_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, id_a, id_b = query.data.split(":")
    try:
        user, parent_a, parent_b, info = await run_db(
            _preview_sync, update.effective_user, int(id_a), int(id_b)
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()

    top_label = constants.RARITY_LABELS[info["top_rarity"]]
    fb_label = constants.RARITY_LABELS[info["fallback_rarity"]]
    pct = round(info["top_chance"] * 100)
    if info["top_rarity"] == info["fallback_rarity"]:
        odds_lines = f"🎲 رده‌ی تخم: حتماً <b>{top_label}</b> (<code>100٪</code>)"
    else:
        odds_lines = (
            f"🎲 شانس رده‌ی تخم:\n"
            f"▫️ <b>{top_label}</b>: <code>{pct}٪</code>\n"
            f"▫️ <b>{fb_label}</b>: <code>{100 - pct}٪</code>"
        )

    text = (
        f"🕳 <b>فرستادن به غار هیولا</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>🧬 والدین انتخابی:\n"
        f"▫️ {parent_a.name} ({constants.RARITY_LABELS[parent_a.rarity]})\n"
        f"▫️ {parent_b.name} ({constants.RARITY_LABELS[parent_b.rarity]})</blockquote>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{odds_lines}\n\n"
        f"⏱ زمان جفت‌گیری: <code>{_format_remaining(info['mating_minutes'] * 60)}</code>\n"
        f"🥚 زمان رشد تخم: <code>{_format_remaining(info['hatch_minutes'] * 60)}</code>\n"
        f"{get_emoji('dna')} هزینه: <code>{info['dna']:,} دی‌ان‌ای</code>\n"
        f"💼 موجودی شما: <code>{user.dna_fragments:,} دی‌ان‌ای</code>\n\n"
        f"<blockquote>{get_emoji('egg')} <i>رده‌ی تخم فقط به رده‌ی والدین بستگی داره و هیچ‌وقت ازشون بالاتر نمی‌ره.</i></blockquote>"
    )
    pair = f"{parent_a.id}:{parent_b.id}"
    rows = [
        [btn(f"شانس رده ({pct}٪)", emoji_key="btn_cave_info", style=NAV, callback_data=f"brd_info:chance:{pair}"),
         btn("زمان‌ها", emoji_key="btn_time_info", style=NAV, callback_data=f"brd_info:time:{pair}")],
        [
            btn("بذارش توی غار", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"brd_go:{parent_a.id}:{parent_b.id}"),
            btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data="menu:breeding"),
        ],
    ]
    photo = get_creature_image_path(parent_b) or get_creature_image_path(parent_a)
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))


async def breeding_info_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The 2-3 «جزییات» buttons under the pairing preview — each pops an alert with
    the chances / times / gem costs, recomputed for this exact pair."""
    query = update.callback_query
    _, kind, id_a, id_b = query.data.split(":")
    try:
        user, parent_a, parent_b, info = await run_db(
            _preview_sync, update.effective_user, int(id_a), int(id_b)
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return

    lbl = constants.RARITY_LABELS
    if kind == "chance":
        top, fb = lbl[info["top_rarity"]], lbl[info["fallback_rarity"]]
        pct = round(info["top_chance"] * 100)
        if info["top_rarity"] == info["fallback_rarity"]:
            msg = f"🎲 این تخم حتماً {top} می‌شه.\nرده از والدین بالاتر نمی‌ره."
        elif parent_a.rarity == parent_b.rarity:
            msg = (
                f"🎲 شانس رده (والدین هم‌رده):\n"
                f"• {top}: {pct}٪\n• {fb}: {100 - pct}٪\n"
                f"رده از والدین بالاتر نمی‌ره."
            )
        else:
            msg = (
                f"🎲 شانس رده (والدین متفاوت):\n"
                f"• {top}: {pct}٪\n• {fb}: {100 - pct}٪\n"
                f"رده از والدین بالاتر نمی‌ره."
            )
    else:  # time
        msg = (
            f"⏱ زمان جفت‌گیری: {_format_remaining(info['mating_minutes'] * 60)}\n"
            f"🐣 زمان تخم: {_format_remaining(info['hatch_minutes'] * 60)}\n\n"
            "می‌تونی از داخل غار با الماس فوری‌ش کنی."
        )
    if len(msg) > 200:
        msg = msg[:197] + "..."
    await query.answer(msg, show_alert=True)


def _start_sync(tg_user, id_a, id_b):
    user, _ = get_or_create_user(tg_user)
    try:
        parent_a = Creature.objects.get(id=id_a, owner=user)
        parent_b = Creature.objects.get(id=id_b, owner=user)
    except Creature.DoesNotExist:
        raise GameError("این موجود توی کلکسیون تو نیست.")
    breeding.start(user, parent_a, parent_b)
    return _panel_sync(tg_user)


async def breeding_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, id_a, id_b = query.data.split(":")
    try:
        view = await run_db(_start_sync, update.effective_user, int(id_a), int(id_b))
    except Exception as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("💞 رفتن توی غار!")
    text, keyboard = _panel_render(view)
    photo = get_cave_image_path()
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _new_pair_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return breeding.parent_candidates(user)


async def breeding_new_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«جفت بفرست غار» — open the parent picker."""
    query = update.callback_query
    candidates = await run_db(_new_pair_sync, update.effective_user)
    await query.answer()
    if len(candidates) < 2:
        await safe_edit_message_text(
            query,
            "⚠️ حداقل <b>دو</b> هیولای آزاد لازم داری.",
            parse_mode="HTML",
            reply_markup=back_only_keyboard("menu:breeding"),
        )
        return
    text, keyboard = _parent_a_render(candidates)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _lay_sync(tg_user, job_id=None):
    user, _ = get_or_create_user(tg_user)
    breeding.lay_egg(user, job_id=job_id)
    return _panel_sync(tg_user)


async def breeding_lay_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mating done → lay the egg and free the parents."""
    query = update.callback_query
    parts = query.data.split(":")
    job_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    try:
        view = await run_db(_lay_sync, update.effective_user, job_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🥚 تخم گذاشته شد! والدها آزاد شدن.")
    text, keyboard = _panel_render(view)
    photo = get_cave_image_path()
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _hatch_sync(tg_user, egg_id):
    user, _ = get_or_create_user(tg_user)
    child, info = breeding.hatch(user, egg_id)
    return child, info, _panel_sync(tg_user)


async def breeding_hatch_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    egg_id = int(query.data.split(":")[1])
    try:
        child, info, view = await run_db(_hatch_sync, update.effective_user, egg_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🥚 تخم داره تکون می‌خوره…")
    # «لحظه‌ی شکستن تخم»: the creature is already rolled and saved; the caption cracks the egg in
    # three beats (no buttons meanwhile, so nothing can be double-tapped), then the reveal
    label = constants.RARITY_LABELS[child.rarity]
    from bot import live

    for beat in () if await live.off(update, "hatch") else (
        "🥚 <b>تخم داره تکون می‌خوره…</b>",
        "🐣 <b>ترک برداشت!</b>\n<i>یه چیزی داره از توش بیرون میاد…</i>",
        f"🐣💥 <b>داره می‌شکنه!</b>\nیه نور {_GLOW.get(child.rarity, '✨')} از ترک‌ها بیرون می‌زنه…",
    ):
        await safe_edit_message_text(query, beat, parse_mode="HTML")
        await asyncio.sleep(1.1)

    if info.get("pity_used"):
        head, note = "🌟 <b>شانس تضمینی!</b>", f"\n🎯 شمارنده‌ی شانس پر بود و این تخم حتماً {label} درومد!"
    elif info["rarity"] == info["base_rarity"]:
        head, note = "✨ <b>شانس آوردی!</b>", "\n✨ <b>به بالاترین رده‌ی ممکنِ این جفت رسید!</b>"
    else:
        head, note = "🐣 <b>تخم شکست!</b>", "\n<i>این‌بار نایابیِ پایین‌تری دراومد.</i>"
        top = constants.RARITY_LABELS[info["base_rarity"]]
        if info.get("pity_left") == 0:
            note += f"\n🌟 شمارنده‌ی شانس پر شد: تخم بعدیِ {top} تضمینیه!"
        elif info.get("pity_left") is not None:
            note += f"\n🎯 شمارنده‌ی شانس: <code>{info['pity_left']}</code> بار دیگه تا {top}ِ تضمینی."
    shell = f"\n⚙️ پوسته‌ی تخم: <code>{info['shell_dust']}</code> خاکه‌ی فلز" if info.get("shell_dust") else ""
    text, keyboard = _panel_render(view)
    photo = get_creature_image_path(child)
    await safe_edit_message_text(
        query,
        f"{head}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🦖 نام: <b>{child.name}</b>\n"
        f"✨ نایابی: <b>{label}</b>\n"
        f"📦 سطح: <code>{child.level}</code>"
        f"{note}{shell}\n\n"
        f"<i>والدین: {info['parents'][0]} و {info['parents'][1]}</i>\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n" + text,
        photo=photo,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


def _warm_sync(tg_user, job_id):
    user, _ = get_or_create_user(tg_user)
    breeding.warm(user, job_id)
    return _panel_sync(tg_user)


async def breeding_warm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«گرم کن»: an hour off the running mating (free, 3 a day, 2 h apart)."""
    query = update.callback_query
    job_id = int(query.data.split(":")[1])
    try:
        view = await run_db(_warm_sync, update.effective_user, job_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"🔥 غار گرم شد! {constants.CAVE_WARM_MINUTES // 60} ساعت زودتر تخم می‌ذارن.")
    text, keyboard = _panel_render(view)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def breeding_cave_finish_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Confirm before spending diamonds to finish the mating — no accidental spends."""
    query = update.callback_query
    parts = query.data.split(":")
    job_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None

    def _get_price(tg):
        from bio_lab.models import BreedingJob
        user, _ = get_or_create_user(tg)
        if job_id:
            job = BreedingJob.objects.filter(id=job_id, owner=user).first()
        else:
            job = breeding.active_job(user)
        if job is None:
            raise GameError("الان این جفت توی غار نیست.")
        return breeding.cave_finish_price(job)

    try:
        price = await run_db(_get_price, update.effective_user)
    except Exception:  # noqa: BLE001
        await query.answer("الان جفتی توی غار نیست.", show_alert=True)
        return
    await query.answer()
    cb_finish = f"brd_cave_finish:{job_id}" if job_id else "brd_cave_finish"
    await safe_edit_message_text(
        query,
        f"💎 <b>فوری‌کردن جفت‌گیری</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>با <code>{price} الماس</code> همین الان تخم گذاشته می‌شه.</blockquote>\n\n"
        f"آیا تأیید می‌کنی؟",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            btn(f"بله ({price} 💎)", emoji_key="btn_confirm", style=PRIMARY, callback_data=cb_finish),
            btn("نه", emoji_key="btn_cancel", style=NAV, callback_data="menu:breeding"),
        ]]),
    )


async def breeding_egg_finish_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    egg_id = int(query.data.split(":")[1])

    def _price(tg):
        from bio_lab.models import Egg
        user, _ = get_or_create_user(tg)
        egg = Egg.objects.filter(id=egg_id, owner=user).first()
        if egg is None:
            raise GameError("این تخم پیدا نشد.")
        return breeding.egg_finish_price(egg)

    try:
        price = await run_db(_price, update.effective_user)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        f"💎 <b>فوری‌کردن تخم</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>با <code>{price} الماس</code> همین الان آماده‌ی سر باز کردن می‌شه.</blockquote>\n\n"
        f"آیا تأیید می‌کنی؟",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            btn(f"بله ({price} 💎)", emoji_key="btn_confirm", style=PRIMARY, callback_data=f"brd_egg_finish:{egg_id}"),
            btn("نه", emoji_key="btn_cancel", style=NAV, callback_data="menu:breeding"),
        ]]),
    )


def _cave_finish_sync(tg_user, job_id=None):
    user, _ = get_or_create_user(tg_user)
    breeding.finish_cave_with_diamonds(user, job_id=job_id)
    return _panel_sync(tg_user)


async def breeding_cave_finish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    job_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    try:
        view = await run_db(_cave_finish_sync, update.effective_user, job_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("💎 فوری شد — تخم گذاشته شد!")
    text, keyboard = _panel_render(view)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _egg_finish_sync(tg_user, egg_id):
    user, _ = get_or_create_user(tg_user)
    breeding.finish_egg_with_diamonds(user, egg_id)
    return _panel_sync(tg_user)


async def breeding_egg_finish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    egg_id = int(query.data.split(":")[1])
    try:
        view = await run_db(_egg_finish_sync, update.effective_user, egg_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("💎 فوری شد — آماده‌ی سر باز کردنه!")
    text, keyboard = _panel_render(view)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _cancel_sync(tg_user, job_id=None):
    user, _ = get_or_create_user(tg_user)
    breeding.cancel(user, job_id=job_id)
    return _panel_sync(tg_user)


async def breeding_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """First step: ask for confirmation, since cancelling burns the دی‌ان‌ای."""
    query = update.callback_query
    parts = query.data.split(":")
    job_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    await query.answer()
    cb_yes = f"brd_cancel_yes:{job_id}" if job_id else "brd_cancel_yes"
    keyboard = InlineKeyboardMarkup([[
        btn("بله، لغو کن", emoji_key="btn_confirm", style=DANGER, callback_data=cb_yes),
        btn("انصراف", emoji_key="btn_cancel", style=NAV, callback_data="menu:breeding"),
    ]])
    await safe_edit_message_text(
        query,
        "⚠️ <b>لغو جفت‌گیری غار</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<blockquote>دی‌ان‌ایای که خرج کردی <b>برنمی‌گرده</b>. آیا مطمئنی؟</blockquote>",
        parse_mode="HTML", reply_markup=keyboard,
    )


async def breeding_cancel_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    job_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    try:
        view = await run_db(_cancel_sync, update.effective_user, job_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("لغو شد — دی‌ان‌ای برنمی‌گرده.")
    text, keyboard = _panel_render(view)
    photo = get_cave_image_path()
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def register(application) -> None:
    application.add_handler(CommandHandler("breeding", hall_gated("breeding", breeding_panel), filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(breeding_new_callback, pattern=r"^brd_new$"))
    application.add_handler(CallbackQueryHandler(breeding_pick_a_callback, pattern=r"^brd_a:"))
    application.add_handler(CallbackQueryHandler(breeding_pick_b_callback, pattern=r"^brd_b:"))
    application.add_handler(CallbackQueryHandler(breeding_a_page_callback, pattern=r"^brd_ap:"))
    application.add_handler(CallbackQueryHandler(breeding_b_page_callback, pattern=r"^brd_bp:"))
    application.add_handler(CallbackQueryHandler(breeding_noop_callback, pattern=r"^brd_noop$"))
    application.add_handler(CallbackQueryHandler(breeding_info_callback, pattern=r"^brd_info:"))
    application.add_handler(CallbackQueryHandler(breeding_guide_callback, pattern=r"^brd_guide$"))
    application.add_handler(CallbackQueryHandler(breeding_start_callback, pattern=r"^brd_go:"))
    application.add_handler(CallbackQueryHandler(breeding_lay_callback, pattern=r"^brd_lay(:.*)?$"))
    application.add_handler(CallbackQueryHandler(breeding_hatch_callback, pattern=r"^brd_hatch:"))
    application.add_handler(CallbackQueryHandler(breeding_warm_callback, pattern=r"^brd_warm:\d+$"))
    application.add_handler(CallbackQueryHandler(breeding_cave_finish_ask_callback, pattern=r"^brd_cave_finish_ask(:.*)?$"))
    application.add_handler(CallbackQueryHandler(breeding_cave_finish_callback, pattern=r"^brd_cave_finish(:.*)?$"))
    application.add_handler(CallbackQueryHandler(breeding_egg_finish_ask_callback, pattern=r"^brd_egg_finish_ask:"))
    application.add_handler(CallbackQueryHandler(breeding_egg_finish_callback, pattern=r"^brd_egg_finish:"))
    application.add_handler(CallbackQueryHandler(breeding_cancel_callback, pattern=r"^brd_cancel(:.*)?$"))
    application.add_handler(CallbackQueryHandler(breeding_cancel_confirm_callback, pattern=r"^brd_cancel_yes(:.*)?$"))

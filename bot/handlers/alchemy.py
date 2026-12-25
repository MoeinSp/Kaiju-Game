"""«کیمیاگری» — player UI replacing the black-market hub slot."""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, DANGER, LIST, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game import alchemy as alch
from game.creature import GameError

_SIZE_KEY = "alchemy_size"
_PICKS_KEY = "alchemy_picks"  # list[{"kind","id"}]
_TAB_KEY = "alchemy_tab"  # creature | equipment
_PAGE_KEY = "alchemy_page"
_PAGE = 8

BAND_LABEL = {
    "D": "D · معمولی",
    "C": "C · خوب",
    "B": "B · کمیاب",
    "A": "A · ارزشمند",
    "S": "S · ویژه",
    "SS": "SS · افسانه‌ای",
}


def _picks(context) -> list[dict]:
    raw = context.user_data.get(_PICKS_KEY)
    if not isinstance(raw, list):
        raw = []
        context.user_data[_PICKS_KEY] = raw
    return raw


def _pick_set(context) -> set[tuple[str, int]]:
    return {(p["kind"], int(p["id"])) for p in _picks(context)}


def _home_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    from game import alchemy_buffs

    return {
        "tickets": alch.ticket_balance(user),
        "dna": int(user.dna_fragments or 0),
        "buffs": alchemy_buffs.snapshot(user),
        "pity": int(user.alchemy_pity or 0), "diamonds_left": alch.diamonds_left(user),
    }


def _home_text(data: dict) -> str:
    t = data["tickets"]
    lines = [
        f"⚗ <b>کیمیاگری</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "هیولا و تجهیز آزاد رو قربانی کن. امتیاز پر → جایزه بهتر "
        "(هیولا/تجهیز، خرده‌وخاکه، بوست ۱روزه، یا الماس).",
        f"🧬 دی‌ان‌ای: <code>{data['dna']:,}</code>",
        "",
    ]
    for size in alch.TICKET_SIZES:
        cost = alch.dna_cost_for(size)
        lines.append(
            f"🎟 {alch.TICKET_LABEL[size]}: <code>{t[size]}</code> / <code>{alch.TICKET_CAP[size]}</code>"
        )
        lines.append(f"   <i>{alch.TICKET_BLURB[size]} · هزینه {cost:,} دی‌ان‌ای</i>")
    lines.extend([
        "",
        f"🌟 <b>صبر طلایی:</b> <code>{data['pity']}/{alch.PITY_GOAL}</code>",
        f"<i>فقط مُهر سیمرغ با کوره‌ی حداقل {alch.PITY_MIN_FILL:.0%} پر: {alch.PITY_GOAL} بار پشت‌سرهم اساطیری نیاد، یکی به انتخاب خودت می‌گیری.</i>",
        "💎 الماس امروز: " + ("هنوز نگرفتی" if data["diamonds_left"] else "گرفتی؛ تا فردا سهمش رفته روی بقیه‌ی جایزه‌ها"),
        "<i>اگه همه‌ی قربانی‌ها هیولای هم‌عنصر باشن، هیولای جایزه هم از همون عنصره.</i>",
        "",
        "<i>مُهرها از باکس حماسی و افسانه‌ای و جعبه‌ی جادویی و امگا می‌آن. اگه جات پر باشه، مُهر اضافه طلا می‌شه: "
        + " · ".join(f"{alch.TICKET_LABEL[n]} {alch.OVERFLOW_GOLD[n]:,}" for n in alch.TICKET_SIZES) + ".</i>",
    ])
    if data["buffs"]:
        lines.append("")
        lines.append("<b>بوست‌های فعال:</b>")
        for b in data["buffs"]:
            extra = f" · {b['charges']} بار" if b["charges"] else ""
            lines.append(f"• {b['label']}{extra}")
    return "\n".join(lines)


def _home_kb(data: dict) -> InlineKeyboardMarkup:
    t = data["tickets"]
    rows = []
    for size in alch.TICKET_SIZES:
        label = f"{alch.TICKET_LABEL[size]} ×{t[size]}"
        style = PRIMARY if t[size] > 0 else NAV
        rows.append([btn(label, emoji_key="btn_alchemy", style=style, callback_data=f"alch:start:{size}")])
    rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return InlineKeyboardMarkup(rows)


async def alchemy_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop(_PICKS_KEY, None)
    context.user_data.pop(_SIZE_KEY, None)
    if not alch.ALCHEMY_ENABLED:
        # No back/nav keyboard — in groups there is no hub to return to, and a
        # dead «بازگشت» button is worse than a plain notice.
        await send_screen(
            update,
            "⚗ <b>کیمیاگری</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            "<b>فعلاً خاموشه.</b>\n"
            "<i>تا بالانس امتیاز و جوایز قفل بشه از منو در دسترس نیست.</i>",
            parse_mode="HTML",
            reply_markup=None,
        )
        return
    data = await run_db(_home_sync, update.effective_user)
    await send_screen(update, _home_text(data), parse_mode="HTML", reply_markup=_home_kb(data))


def _picker_sync(tg_user, tab: str):
    user, _ = get_or_create_user(tg_user)
    if tab == "equipment":
        items = alch.candidates_equipment(user)
    else:
        items = alch.candidates_creatures(user)
    return user, items, alch.ticket_balance(user), int(user.dna_fragments or 0)


def _picker_text(size: int, tab: str, items, picks: list[dict], page: int, dna: int) -> str:
    selected = _pick_set_from(picks)
    need = size
    have = len(picks)
    raw = sum(
        next((i.raw_score for i in items if i.kind == k and i.obj_id == oid), 0.0)
        for k, oid in selected
    )
    score_est = alch.normalize_score(raw, size) if have else 0.0
    cost = alch.dna_cost_for(size)
    lines = [
        f"⚗ <b>کیمیاگری — {alch.TICKET_LABEL[size]}</b>",
        f"انتخاب: <code>{have}</code> / <code>{need}</code>",
        f"امتیاز تقریبی این تب: <code>{score_est:.1f}</code> / <code>{alch.TICKET_SCORE_CAP[size]:.0f}</code>",
        f"🧬 هزینه: <code>{cost:,}</code> (موجودی <code>{dna:,}</code>)",
        "━━━━━━━━━━━━━━━━━━━━",
        "<i>روی هر آیتم بزن تا انتخاب بشه. امتیاز کنار اسمش نوشته شده.</i>",
        *(["<i>هر 6 قربانی هیولای اساطیری باشن، جایزه حتماً هیولای اساطیریه.</i>"] if size == alch.SURE_SIZE else []),
    ]
    if not items:
        lines.append("")
        lines.append("<i>چیزی برای قربانی توی این تب نیست (فعال/مشغول/پوشیده رد می‌شن).</i>")
    return "\n".join(lines)


def _pick_set_from(picks: list[dict]) -> set[tuple[str, int]]:
    return {(p["kind"], int(p["id"])) for p in picks}


def _picker_kb(size: int, tab: str, items, picks: list[dict], page: int) -> InlineKeyboardMarkup:
    selected = _pick_set_from(picks)
    pages = max(1, (len(items) + _PAGE - 1) // _PAGE)
    page = max(0, min(page, pages - 1))
    chunk = items[page * _PAGE:(page + 1) * _PAGE]
    rows = [[
        btn("هیولا", emoji_key="btn_collection", style=PRIMARY if tab == "creature" else NAV,
            callback_data=f"alch:tab:creature:0"),
        btn("تجهیزات", emoji_key="btn_inventory", style=PRIMARY if tab == "equipment" else NAV,
            callback_data=f"alch:tab:equipment:0"),
    ]]
    for it in chunk:
        mark = "✅" if (it.kind, it.obj_id) in selected else "☐"
        label = f"{mark} +{it.raw_score:.1f} {it.label}" + (f" · {it.guarded}" if it.guarded else "")
        label = label[:64]
        rows.append([btn(
            label, emoji_key="btn_alchemy", style=CONFIRM if (it.kind, it.obj_id) in selected else LIST,
            callback_data=f"alch:tog:{it.kind}:{it.obj_id}",
        )])
    nav = []
    if page > 0:
        nav.append(btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"alch:tab:{tab}:{page - 1}"))
    if page + 1 < pages:
        nav.append(btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"alch:tab:{tab}:{page + 1}"))
    if nav:
        rows.append(nav)
    if len(picks) == size:
        rows.append([btn("پیش‌نمایش و اجرا", emoji_key="btn_confirm", style=SHOP, callback_data="alch:preview")])
    rows.append([btn("پاک کردن انتخاب", emoji_key="btn_cancel", style=DANGER, callback_data="alch:clear")])
    rows.append([back_btn("menu:blackmarket", "بازگشت به کیمیاگری")])
    return InlineKeyboardMarkup(rows)


async def _show_picker(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    size = int(context.user_data.get(_SIZE_KEY) or 0)
    if size not in alch.TICKET_SIZES:
        await alchemy_panel(update, context)
        return
    tab = context.user_data.get(_TAB_KEY) or "creature"
    page = int(context.user_data.get(_PAGE_KEY) or 0)
    _user, items, _tickets, dna = await run_db(_picker_sync, update.effective_user, tab)
    picks = _picks(context)
    text = _picker_text(size, tab, items, picks, page, dna)
    kb = _picker_kb(size, tab, items, picks, page)
    q = update.callback_query
    if q:
        await safe_edit_message_text(q, text, parse_mode="HTML", reply_markup=kb)
    else:
        await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


async def alchemy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data or ""
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""

    if action == "home":
        await query.answer()
        await alchemy_panel(update, context)
        return

    if action == "start":
        size = int(parts[2])

        def _bal(tg_user):
            user, _ = get_or_create_user(tg_user)
            return alch.ticket_balance(user)

        bal = await run_db(_bal, update.effective_user)
        if bal.get(size, 0) < 1:
            await query.answer(f"{alch.TICKET_LABEL[size]} نداری", show_alert=True)
            return
        context.user_data[_SIZE_KEY] = size
        context.user_data[_PICKS_KEY] = []
        context.user_data[_TAB_KEY] = "creature"
        context.user_data[_PAGE_KEY] = 0
        await query.answer()
        await _show_picker(update, context)
        return

    if action == "tab":
        context.user_data[_TAB_KEY] = parts[2]
        context.user_data[_PAGE_KEY] = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        await query.answer()
        await _show_picker(update, context)
        return

    if action == "clear":
        context.user_data[_PICKS_KEY] = []
        await query.answer("انتخاب‌ها پاک شد")
        await _show_picker(update, context)
        return

    if action == "tog":
        kind, oid = parts[2], int(parts[3])
        size = int(context.user_data.get(_SIZE_KEY) or 0)
        picks = _picks(context)
        key = (kind, oid)
        existing = _pick_set_from(picks)
        if key in existing:
            context.user_data[_PICKS_KEY] = [p for p in picks if not (p["kind"] == kind and int(p["id"]) == oid)]
            await query.answer("برداشته شد")
        else:
            if len(picks) >= size:
                await query.answer(f"حداکثر {size} ورودی", show_alert=True)
                return
            picks.append({"kind": kind, "id": oid})
            context.user_data[_PICKS_KEY] = picks
            await query.answer(f"+1 ({len(picks)}/{size})")
        await _show_picker(update, context)
        return

    if action == "preview":
        await query.answer()
        await _show_preview(update, context)
        return

    if action == "go":
        await _do_perform(update, context)
        return

    await query.answer()


def _preview_sync(tg_user, size: int, picks: list[dict]):
    user, _ = get_or_create_user(tg_user)
    return alch.preview(user, size, picks)


def _odds_lines(loot: dict) -> list[str]:
    sure = loot.get("sure")
    if sure:
        return ["<b>جایزه‌ی قطعی: یه هیولای اساطیری</b>",
                f"⭐️ 1 ستاره: <code>{sure['stars1']}%</code>", f"⭐️ 2 ستاره: <code>{sure['stars2']}%</code>"]
    return [
        "<b>شانس تقریبی جایزه (همین پرشدگی):</b>",
        f"🎁 {loot.get('unit_tip', 'هیولا/تجهیز')}: <code>{loot.get('unit_chance_pct', 0)}%</code>",
        *([f"🥚 هیولا یا تجهیز ضعیف‌تر: <code>{loot['weak_chance_pct']}%</code>"] if loot.get("weak_chance_pct") else []),
        f"🪙 خرده/خاکه: <code>{loot.get('mats_chance_pct', 0)}%</code>",
        f"✨ بوست ۱روزه: <code>{loot.get('buff_chance_pct', 0)}%</code>",
        ("💎 الماس: امروز گرفتی، از فردا دوباره" if loot.get("diamonds_today") else
         f"💎 الماس ({loot['diamonds_range'][0]} تا {loot['diamonds_range'][1]}): <code>{loot.get('diamonds_chance_pct', 0)}%</code>"),
    ]


async def _show_preview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    size = int(context.user_data.get(_SIZE_KEY) or 0)
    picks = list(_picks(context))
    try:
        prev = await run_db(_preview_sync, update.effective_user, size, picks)
    except GameError as exc:
        await update.callback_query.answer(str(exc)[:180], show_alert=True)
        return
    loot = prev.get("loot") or {}
    fill_pct = int(round(float(prev.get("fill") or 0) * 100))
    lines = [
        f"⚗ <b>تأیید کیمیاگری</b>",
        f"مُهر: {alch.TICKET_LABEL[size]} ({alch.TICKET_BLURB[size]})",
        f"امتیاز: <code>{prev['score']:.1f}</code> / <code>{prev['score_cap']:.0f}</code> "
        f"(پرشدگی <code>{fill_pct}%</code>)",
        f"برچسب: <b>{BAND_LABEL.get(prev['band'], prev['band'])}</b>",
        f"🧬 هزینه: <code>{prev['dna_cost']:,}</code> دی‌ان‌ای "
        f"(موجودی <code>{prev['dna_have']:,}</code>)",
        "━━━━━━━━━━━━━━━━━━━━",
        *_odds_lines(loot),
        "━━━━━━━━━━━━━━━━━━━━",
        "<b>ورودی‌ها (می‌سوزند):</b>",
    ]
    for inp in prev["inputs"]:
        lines.append(f"• +{inp.raw_score:.1f} {inp.label} <i>({inp.detail})</i>")
    if size == alch.PITY_SIZE and not prev["sure"]:
        lines.append("\n🌟 " + ("این آیین برای صبر طلایی حساب می‌شه." if prev["pity_counts"] else
                                f"برای صبر طلایی حساب نمی‌شه؛ کوره باید حداقل <code>{alch.PITY_MIN_FILL:.0%}</code> پر باشه."))
    if prev.get("element"):
        from game import constants

        lines.append(f"\n✨ همه هم‌عنصرن: هیولای جایزه {constants.element_label(prev['element'])} می‌شه.")
    keep = [f"{i.label} ({i.guarded})" for i in prev["inputs"] if i.guarded]
    if keep:
        lines.append("\n❗️ <b>مطمئنی؟ این‌ها رو معمولاً نگه می‌دارن:</b> " + "، ".join(keep))
    lines.append("")
    lines.append("<blockquote>⚠️ این کار برگشت‌ناپذیره. هیولا/تجهیزات انتخابی حذف می‌شن.</blockquote>")
    kb = InlineKeyboardMarkup([
        [btn("🔥 اجرا کن", emoji_key="btn_confirm", style=DANGER, callback_data="alch:go")],
        [btn("بازگشت به انتخاب", emoji_key="btn_back", style=NAV, callback_data=f"alch:tab:{context.user_data.get(_TAB_KEY) or 'creature'}:0")],
        [back_btn("menu:blackmarket", "انصراف")],
    ])
    await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=kb)


def _perform_sync(tg_user, size: int, picks: list[dict]):
    user, _ = get_or_create_user(tg_user)
    return alch.perform(user, size, picks)


def _prize_lines(reward: dict) -> list[str]:
    """What exactly came out: the kaiju or piece by name, amounts, or the boost."""
    from bot.loot_text import drop_line, loot_lines
    from game import constants
    from game.emoji import get_emoji

    creature, item, mats = reward.get("creature"), reward.get("equipment"), reward.get("mats") or {}
    if creature is not None:
        lines = [drop_line(creature.rarity, creature),
                 f"{constants.element_label(creature.element)} · ⭐️ {creature.star_level} ستاره · سطح <code>1</code>"]
    elif item is not None:
        slot = constants.EQUIPMENT_SLOT_LABELS.get(item.slot, item.slot)
        lines = [drop_line(item.rarity, item=item), f"{slot} · سطح <code>1</code>"]
    elif reward.get("buff"):
        lines = [f"✨ بوست: <b>{reward['buff']['label']}</b>"]
    else:
        lines = loot_lines(diamonds=reward.get("diamonds", 0))
        if mats.get("dust"):
            lines.append(f"{get_emoji('metal_dust')} خاکه‌ی فلز: <code>+{mats['dust']:,}</code>")
        if mats.get("shards"):
            lines.append(f"{get_emoji('star_shard')} خرده‌ی ستاره: <code>+{mats['shards']:,}</code>")
    if reward.get("pity"):
        lines.append("🌟 صبر طلایی پر شد: یه هیولای اساطیری به انتخاب خودت")
    return lines


def _prize_photo(reward: dict) -> str | None:
    from game.media import get_creature_image_path, get_equipment_image_path

    if reward.get("creature") is not None:
        return get_creature_image_path(reward["creature"])
    return get_equipment_image_path(reward["equipment"]) if reward.get("equipment") is not None else None


async def _do_perform(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    size = int(context.user_data.get(_SIZE_KEY) or 0)
    picks = list(_picks(context))
    try:
        result = await run_db(_perform_sync, update.effective_user, size, picks)
    except GameError as exc:
        await query.answer(str(exc)[:180], show_alert=True)
        return
    context.user_data.pop(_PICKS_KEY, None)
    context.user_data.pop(_SIZE_KEY, None)
    reward = result["reward"]
    lines = [
        f"⚗ <b>کیمیاگری انجام شد!</b>",
        f"امتیاز: <code>{result['score']:.1f}</code> · رتبه <b>{BAND_LABEL.get(result['band'], result['band'])}</b>",
        f"🧬 مصرف‌شده: <code>{result.get('dna_cost', 0):,}</code> دی‌ان‌ای",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🎁 جایزه:",
        *_prize_lines(reward),
        *(["", f"🌟 صبر طلایی: <code>{result['pity']}/{alch.PITY_GOAL}</code>"] if result["pity_counts"] else []),
    ]
    kb = InlineKeyboardMarkup([
        *([[btn("انتخاب اساطیری دلخواه", emoji_key="btn_confirm", style=CONFIRM, callback_data="cpick:open")]]
          if reward.get("pity") else []),
        *([[btn("دیدن هیولا", emoji_key="btn_hub_creature", style=CONFIRM, callback_data=f"upg_pick:{reward['creature'].id}")]]
          if reward.get("creature") is not None else []),
        *([[btn("دیدن تجهیز", emoji_key="btn_inventory", style=CONFIRM, callback_data=f"inv_pick:{reward['equipment'].id}")]]
          if reward.get("equipment") is not None else []),
        [btn("دوباره", emoji_key="btn_alchemy", style=PRIMARY, callback_data="alch:home")],
        [back_btn("menu:hub_shop", "فروشگاه")],
    ])
    await query.answer("انجام شد!")
    await send_screen(update, "\n".join(lines), photo=_prize_photo(reward), parse_mode="HTML", reply_markup=kb)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(alchemy_callback, pattern=r"^alch:"))

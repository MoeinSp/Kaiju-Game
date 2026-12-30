import html

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot import brief
from bot.gates import hall_gated
from bot.utils import alert_text
from bio_lab.models import Equipment
from bio_lab.repository import get_active_creature, get_or_create_user
from bot.buttons import BUILD, CONFIRM, DANGER, LIST, NAV, PRIMARY, SHOP, back_btn, back_only_keyboard, btn
from bot.utils import RichHtml, html_table, rich_page, run_db, safe_edit_message_text, send_screen
from game import constants
from game.blacksmith import forge, forge_preview
from game.creature import GameError
from game.emoji import get_emoji
from game.equipment import (
    equip_item,
    same_slot_candidates,
    unequip_item,
    upgrade_item,
)


def _item_line(item: Equipment) -> str:
    from game.equipment import bonus_text, equipment_power

    status = " <i>(تجهیز شده)</i>" if item.equipped_on_id else ""
    cap = constants.equip_level_cap(item.rarity)
    ascended = " · <i>تکامل‌یافته</i>" if item.rarity in constants.EQUIP_ASCENDED_RARITIES else ""
    return (
        f"{constants.EQUIPMENT_SLOT_LABELS[item.slot]} <b>{item.name}</b> <code>#{item.id}</code>{status}\n"
        f"✨ نایابی: {constants.equip_rarity_label(item.rarity)}{ascended}\n"
        f"🎖 سطح: <code>+{item.level}/{cap}</code>\n"
        f"💪 توان: <code>+{equipment_power(item):,}</code>\n"
        f"✨ اثر: {bonus_text(item)}"
    )


def _item_detail_text(item: Equipment) -> str:
    from bio_lab.repository import creature_name
    from game.equipment import bonus_text, equipment_power

    if item.equipped_on_id and item.equipped_on is not None:
        status = f"🟢 <i>تجهیز شده روی <b>{html.escape(creature_name(item.equipped_on))}</b></i>"
    elif item.equipped_on_id:
        status = "🟢 <i>تجهیز شده</i>"
    else:
        status = "⚪️ <i>در کوله‌پشتی</i>"
    cap = constants.equip_level_cap(item.rarity)
    lines = [
        "🎒 <b>مشخصات تجهیزات</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🏷 <b>نام:</b> {item.name}",
        f"🆔 <b>کد تجهیز:</b> <code>#{item.id}</code>",
        f"📦 <b>جایگاه:</b> {constants.EQUIPMENT_SLOT_LABELS[item.slot]}",
        f"✨ <b>نایابی:</b> {constants.equip_rarity_label(item.rarity)}",
        f"🎖 <b>سطح ارتقا:</b> <code>+{item.level}</code> / <code>{cap}</code>",
        f"💪 <b>قدرت افزوده:</b> <code>+{equipment_power(item):,}</code> توان",
        f"✨ <b>اثر:</b> {html.escape(bonus_text(item)) or '—'}",
    ]
    if item.rarity in constants.EQUIP_ASCENDED_RARITIES:
        lines.append("<i>تکامل‌یافته — فقط با مواد کوره ارتقا می‌شه.</i>")
    from game.perks import format_item_perk_lines, slot_count

    if slot_count(item.rarity):
        lines.append("━━━━━━━━━━━━━━━━━━━━")
        lines.append("<b>قدرت‌ها:</b>")
        lines.extend(format_item_perk_lines(item))
    lines += ["━━━━━━━━━━━━━━━━━━━━", f"📌 <b>وضعیت:</b> {status}"]
    return "\n".join(lines)


PAGE_SIZE = 10

_RARITY_RANK = {r: i for i, r in enumerate(constants.EQUIP_RARITY_ORDER)}


def _slot_counts(qs) -> dict:
    """{slot: n} counted in the DB."""
    from django.db.models import Count

    counts = {slot: 0 for slot in constants.EQUIPMENT_SLOTS}
    for slot, n in qs.order_by().values("slot").annotate(n=Count("id")).values_list("slot", "n"):
        counts[slot] = n
    return counts


def _gear_page(qs, filt: str, page) -> tuple[dict, list, int, int]:
    """({rarity: n}, one page of items best-first, page, total_pages) — all in the DB.
    These screens used to load the player's whole bag; one player has 76k pieces and
    every open pinned the bot at 100% CPU (2026-11-13)."""
    from django.db.models import Case, Count, IntegerField, Value, When

    counts = dict(qs.order_by().values("rarity").annotate(n=Count("id")).values_list("rarity", "n"))
    n = sum(counts.values()) if filt == "all" else counts.get(filt, 0)
    total_pages = max(1, (n + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(int(page), total_pages - 1))
    shown = qs if filt == "all" else qs.filter(rarity=filt)
    rank = Case(*[When(rarity=r, then=Value(i)) for r, i in _RARITY_RANK.items()],
                default=Value(0), output_field=IntegerField())
    chunk = list(shown.annotate(_rk=rank).order_by("-_rk", "-level", "id")
                 [page * PAGE_SIZE:(page + 1) * PAGE_SIZE])
    return counts, chunk, page, total_pages


def _forgeable_qs(user):
    from django.db.models import Q

    from game.blacksmith import equipment_cap
    from game.buildings import building_level

    cap = equipment_cap(user)
    normal = Q(level__lt=cap) & ~Q(rarity__in=constants.EQUIP_ASCENDED_RARITIES)
    ascended_q = Q(pk__in=[])  # empty
    if building_level(user, "blacksmith") >= constants.EQUIP_BLACKSMITH_ASCEND_LEVEL:
        for rarity, (_s, _g, max_lvl) in constants.EQUIP_ASCENDED_CURVE.items():
            ascended_q |= Q(rarity=rarity, level__lt=max_lvl)
    return Equipment.objects.filter(owner=user).filter(normal | ascended_q)


def _inv_home_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return _slot_counts(Equipment.objects.filter(owner=user))


def _inv_home_render(counts: dict, is_group: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"{get_emoji('collection')} <b>کوله‌پشتی تجهیزات</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "بر اساس نوع دسته‌بندی شده — یک دسته را انتخاب کنید:"
    )
    slots = constants.EQUIPMENT_SLOTS
    rows = []
    for i in range(0, len(slots), 2):
        row = [
            btn(f"{constants.EQUIPMENT_SLOT_LABELS[s]} ({counts.get(s, 0)})", style=NAV, callback_data=f"inv_cat:{s}:all:0")
            for s in slots[i : i + 2]
        ]
        rows.append(row)
    rows.append([btn("آهنگری", emoji_key="btn_forge", style=SHOP, callback_data="menu:blacksmith")])
    if not is_group:
        rows.append([
            btn("بازیافت", emoji_key="btn_recycle", style=SHOP, callback_data="rcy:menu"),
            btn("ذوب در کوره", emoji_key="btn_forge", style=BUILD, callback_data="melt:menu"),
        ])
        rows.append([back_btn("menu:hub_creature", "بازگشت به هیولا")])
    return text, InlineKeyboardMarkup(rows)


# ── «بازیافت به طلا» ────────────────────────────────────────────────────────────
_RCY_LABELS = {
    "low": "معمولی و نایاب", "common": "⚪ معمولی", "rare": "🔵 نایاب", "epic": "🟣 حماسی",
    "legendary": "🟡 افسانه‌ای", "mythic": "🔴 اساطیری",
}
_RCY_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _rcy_summary_sync(tg_user):
    from game.equipment import recycle_summary

    user, _ = get_or_create_user(tg_user)
    return recycle_summary(user)


def _rcy_menu_render(summary: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    lines = ([note, ""] if note else []) + [
        f"♻️ <b>بازیافت به طلا</b>", _RCY_DIV,
        "تجهیزاتی که لازم نداری رو یک‌جا به طلا تبدیل کن. فقط تجهیزاتِ <b>پوشیده‌نشده</b> "
        "بازیافت می‌شن؛ هر چی تن هیولاهاته دست نمی‌خوره. هر سطحِ بالاتر از +۱، طلای بیشتری می‌ده.",
        _RCY_DIV,
        "<b>طلای هر تجهیزات (+۱):</b>",
    ]
    for rarity in constants.RARITY_ORDER:
        lines.append(f"{constants.RARITY_LABELS[rarity]}: <code>{constants.EQUIP_RECYCLE_GOLD[rarity]:,}</code> طلا")
    lines.append(_RCY_DIV)
    rows = []
    for key in ("low", "common", "rare", "epic", "legendary", "mythic"):
        count, gold = summary.get(key, (0, 0))
        if count:
            rows.append([btn(f"{_RCY_LABELS[key]} ({count}) · {gold:,} طلا", style=SHOP, callback_data=f"rcy:ask:{key}")])
    if not rows:
        lines.append("<i>تجهیزات پوشیده‌نشده‌ای برای بازیافت نداری.</i>")
    rows.append([back_btn("menu:inventory", "بازگشت به تجهیزات")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def recycle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    summary = await run_db(_rcy_summary_sync, update.effective_user)
    text, keyboard = _rcy_menu_render(summary)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def recycle_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    key = query.data.split(":")[2]
    summary = await run_db(_rcy_summary_sync, update.effective_user)
    count, gold = summary.get(key, (0, 0))
    if not count:
        await query.answer("تجهیزات پوشیده‌نشده‌ای از این دسته نداری.", show_alert=True)
        return
    await query.answer()
    text = "\n".join([
        "♻️ <b>بازیافت به طلا</b>", _RCY_DIV,
        f"دسته: <b>{_RCY_LABELS.get(key, key)}</b>",
        f"🛡 تعداد: <code>{count:,}</code> تجهیزات پوشیده‌نشده",
        f"{get_emoji('coin')} طلایی که می‌گیری: <code>{gold:,}</code>",
        _RCY_DIV,
        "⚠️ این کار برگشت‌پذیر نیست؛ تجهیزات بازیافت‌شده پاک می‌شن.",
    ])
    keyboard = InlineKeyboardMarkup([
        [btn(f"بازیافت ({gold:,} طلا)", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"rcy:do:{key}")],
        [back_btn("rcy:menu", "انصراف")],
    ])
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _rcy_do_sync(tg_user, key):
    from game.equipment import recycle_summary, recycle_to_gold

    user, _ = get_or_create_user(tg_user)
    res = recycle_to_gold(user, key)
    return res, recycle_summary(user)


async def recycle_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    key = query.data.split(":")[2]
    try:
        res, summary = await run_db(_rcy_do_sync, update.effective_user, key)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ بازیافت شد!")
    note = (f"✅ <b>{res['count']:,}</b> تجهیزات بازیافت شد و <code>+{res['gold']:,}</code> طلا گرفتی. "
            f"موجودی: <code>{res['coins']:,}</code>")
    text, keyboard = _rcy_menu_render(summary, note)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _inv_cat_sync(tg_user, slot, filt, page):
    user, _ = get_or_create_user(tg_user)
    return _gear_page(
        Equipment.objects.filter(owner=user, slot=slot).select_related("equipped_on"),
        filt, page,
    )


def _equipped_on_cell(item: Equipment) -> str:
    """Short creature label for the inventory table's «روی» column."""
    from bio_lab.repository import creature_name

    c = item.equipped_on
    if c is None:
        return "—"
    name = creature_name(c)
    if len(name) > 12:
        name = name[:11] + "…"
    return html.escape(name)


def _rarity_tab_rows(slot, counts, filt):
    """Rarity filter tabs for one equipment slot — only rarities the player owns here,
    plus «همه», exactly like the collection picker so gear is split by نایابی."""
    tabs = [btn(("• " if filt == "all" else "") + f"همه {sum(counts.values())}",
                style=NAV, callback_data=f"inv_cat:{slot}:all:0")]
    for r in reversed(constants.EQUIP_RARITY_ORDER):
        if counts.get(r):
            mark = "• " if filt == r else ""
            label = constants.equip_rarity_label(r).split()[-1]
            tabs.append(btn(f"{mark}{label} {counts[r]}", emoji_key=f"btn_rarity_{r}",
                            style=NAV, callback_data=f"inv_cat:{slot}:{r}:0"))
    return [tabs[i:i + 3] for i in range(0, len(tabs), 3)]


def _inv_cat_render(slot, counts: dict, chunk: list[Equipment], filt: str, page: int,
                    total_pages: int) -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    from game.equipment import bonus_text

    label = constants.EQUIPMENT_SLOT_LABELS[slot]
    back_kb = InlineKeyboardMarkup([[back_btn("menu:inventory", "بازگشت به دسته‌ها")]])
    if not counts:
        return rich_page(
            f"🎒 <b>{label}</b>",
            "<p><i>هیچ تجهیزاتی در این جایگاه نداری.</i></p>",
        ), back_kb

    table_rows = []
    for item in chunk:
        cap = constants.equip_level_cap(item.rarity)
        table_rows.append([
            f"<b>{html.escape(item.name)}</b>",
            constants.equip_rarity_label(item.rarity).split()[-1],
            f"{item.level}/{cap}",
            html.escape(bonus_text(item)) or "—",
            _equipped_on_cell(item),
        ])
    caption = f"🎒 <b>{label}</b>"
    if total_pages > 1:
        caption += f" · صفحه <code>{page + 1}/{total_pages}</code>"
    text = rich_page(caption, html_table(["آیتم", "رده", "سطح", "اثر", "روی"], table_rows))

    tab_rows = _rarity_tab_rows(slot, counts, filt)
    pick_rows = [
        [btn(f"{item.name} +{item.level}", style=NAV, callback_data=f"inv_pick:{item.id}")]
        for item in chunk
    ]
    nav_row = []
    if page > 0:
        nav_row.append(btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"inv_cat:{slot}:{filt}:{page - 1}"))
    if total_pages > 1:
        nav_row.append(btn(f"{page + 1}/{total_pages}", style=NAV, callback_data="noop"))
    if page + 1 < total_pages:
        nav_row.append(btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"inv_cat:{slot}:{filt}:{page + 1}"))

    rows = list(tab_rows) + pick_rows
    if nav_row:
        rows.append(nav_row)
    rows.append([back_btn("menu:inventory", "بازگشت به دسته‌ها")])
    return text, InlineKeyboardMarkup(rows)


async def inventory_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    counts = await run_db(_inv_home_sync, update.effective_user)
    if sum(counts.values()) == 0:
        await send_screen(update,
            f"{get_emoji('lab')} کوله‌پشتی‌ات خالیه! از باکس‌های ژنتیکی (📦 باکس ژنتیکی) تجهیزات به‌دست بیار.",
            parse_mode="HTML",
            reply_markup=back_only_keyboard("menu:hub_creature", "بازگشت به هیولا") if not is_group else None,
        )
        return
    text, keyboard = _inv_home_render(counts, is_group=is_group)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("inventory")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def inventory_cat_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    # new form: inv_cat:<slot>:<filter>:<page> ; old form (stale keyboard): inv_cat:<slot>:<page>
    if len(parts) == 4:
        _, slot, filt, page = parts
    else:
        _, slot, page = parts
        filt = "all"
    counts, chunk, page, total_pages = await run_db(_inv_cat_sync, update.effective_user, slot, filt, int(page))
    await query.answer()
    text, keyboard = _inv_cat_render(slot, counts, chunk, filt, page, total_pages)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _item_detail_sync(tg_user, item_id):
    user, _ = get_or_create_user(tg_user)
    try:
        item = Equipment.objects.select_related("equipped_on").get(id=item_id, owner=user)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات دیگه توی کوله‌پشتیت نیست.")
    dupes = list(
        Equipment.objects.filter(owner=user, slot=item.slot, template_key=item.template_key, rarity=item.rarity)
        .exclude(id=item.id)
    )
    return item, dupes


def _item_detail_keyboard(item: Equipment, dupe_count: int) -> InlineKeyboardMarkup:
    rows = []
    if item.equipped_on_id:
        rows.append([btn("خروج از تجهیز", emoji_key="btn_cancel", style=DANGER, callback_data=f"inv_unequip:{item.id}")])
    else:
        rows.append([btn("تجهیز روی موجود", emoji_key="btn_attack", style=BUILD, callback_data=f"inv_equip:{item.id}")])
    cap = constants.equip_level_cap(item.rarity)
    if item.rarity not in constants.EQUIP_ASCENDED_RARITIES and item.level < cap and dupe_count > 0:
        rows.append([btn("ارتقا با مشابه", emoji_key="btn_upgrade", style=BUILD, callback_data=f"inv_upgrade:{item.id}")])
    if item.rarity in constants.EQUIP_ASCENDED_RARITIES and item.level < cap:
        rows.append([btn("ارتقا در آهنگری", emoji_key="btn_forge", style=BUILD, callback_data=f"forge_pick:{item.id}")])
    rows.append([back_btn("menu:inventory", "بازگشت به کوله‌پشتی")])
    return InlineKeyboardMarkup(rows)


async def inventory_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        item, dupes = await run_db(_item_detail_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    from game.media import get_equipment_image_path
    photo_path = get_equipment_image_path(item)
    await safe_edit_message_text(query,
        _item_detail_text(item),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_item_detail_keyboard(item, len(dupes)),
    )


def _equip_sync(tg_user, item_id):
    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    if creature is None:
        raise GameError("اول یه موجود فعال انتخاب کن.")
    from game import gear_note

    item, note = gear_note.swap(user, creature, lambda: equip_item(user, creature, item_id))
    return item, gear_note.lines(note)


async def inventory_equip_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        item, note = await run_db(_equip_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("⚔️ تجهیز شد!")
    from game.media import get_equipment_image_path
    photo_path = get_equipment_image_path(item)
    await safe_edit_message_text(query,
        f"⚔️ <b>{item.name}</b> روی موجود فعالت تجهیز شد!\n{note}\n\n"
        + _item_detail_text(item),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_item_detail_keyboard(item, 0),
    )


def _unequip_sync(tg_user, item_id):
    user, _ = get_or_create_user(tg_user)
    return unequip_item(user, item_id)


async def inventory_unequip_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        item = await run_db(_unequip_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    _, dupes = await run_db(_item_detail_sync, update.effective_user, item_id)
    await query.answer("🎒 خارج شد.")
    from game.media import get_equipment_image_path
    photo_path = get_equipment_image_path(item)
    await safe_edit_message_text(query,
        f"🎒 <b>{item.name}</b> به کوله‌پشتی برگشت.\n\n" + _item_detail_text(item),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_item_detail_keyboard(item, len(dupes)),
    )


async def inventory_upgrade_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        item, dupes = await run_db(_item_detail_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    if not dupes:
        await query.answer("هیچ نمونه‌ی مشابهی نداری.", show_alert=True)
        return
    await query.answer()
    rows = [
        [btn(f"{d.name} +{d.level} (#{d.id})", style=CONFIRM, callback_data=f"inv_up_do:{item.id}:{d.id}")]
        for d in dupes
    ]
    rows.append([back_btn(f"inv_pick:{item.id}")])
    await safe_edit_message_text(query,
        f"✨ کدام نمونه را مصرف کنم تا <b>{item.name}</b> (سطح <code>+{item.level}</code>) ارتقا پیدا کند؟",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


def _upgrade_item_sync(tg_user, item_id, dupe_id):
    user, _ = get_or_create_user(tg_user)
    return upgrade_item(user, item_id, dupe_id)


async def inventory_upgrade_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, item_id, dupe_id = query.data.split(":")
    try:
        result = await run_db(_upgrade_item_sync, update.effective_user, int(item_id), int(dupe_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    item = result["item"]
    _, dupes = await run_db(_item_detail_sync, update.effective_user, int(item_id))
    from game.media import get_equipment_image_path
    photo_path = get_equipment_image_path(item)
    if result["success"]:
        await query.answer("✨ ارتقا یافت!")
        head = f"✨ <b>{item.name}</b> به سطح <code>+{item.level}</code> ارتقا یافت!"
    else:
        fail_pct = round(result.get("fail_chance", 0) * 100)
        await query.answer("ارتقای سخت شکست خورد — تجهیزات سالم موند.", show_alert=True)
        head = (
            f"💥 ارتقا به <code>+{result.get('cost') and item.level + 1}</code> شکست خورد "
            f"(شانس شکست {fail_pct}٪).\n"
            f"طلا و خرده سوخت، ولی <b>{item.name}</b> و نمونه‌ی تکراری سالم موندن."
        )
    await safe_edit_message_text(query,
        f"{head}\n\n━━━━━━━━━━━━━━━━━━━━\n" + _item_line(item),
        photo=photo_path,
        parse_mode="HTML",
        reply_markup=_item_detail_keyboard(item, len(dupes)),
    )


async def equip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut — the advertised path is /inventory's buttons."""
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(f"{get_emoji('collection')} برای تجهیز از /inventory استفاده کن.", parse_mode="HTML")
        return
    try:
        item, note = await run_db(_equip_sync, update.effective_user, int(context.args[0]))
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    await update.message.reply_text(
        f"⚔️ <b>تجهیزات روی موجود فعال قرار گرفت:</b>\n"
        f"📦 جایگاه: {constants.EQUIPMENT_SLOT_LABELS[item.slot]}\n"
        f"🏷 نام: <b>{item.name}</b>\n"
        f"🎖 سطح: <code>+{item.level}</code>\n{note}",
        parse_mode="HTML",
    )


async def unequip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut — the advertised path is /inventory's buttons."""
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(f"{get_emoji('collection')} برای خارج کردن از /inventory استفاده کن.", parse_mode="HTML")
        return
    try:
        item = await run_db(_unequip_sync, update.effective_user, int(context.args[0]))
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    await update.message.reply_text(f"🎒 <b>{item.name}</b> به کوله‌پشتی برگشت.", parse_mode="HTML")


async def upgrade_item_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut — the advertised path is /inventory's buttons."""
    if len(context.args) != 2 or not all(a.isdigit() for a in context.args):
        await update.message.reply_text(f"{get_emoji('collection')} برای ارتقا از /inventory استفاده کن.", parse_mode="HTML")
        return
    try:
        result = await run_db(
            _upgrade_item_sync, update.effective_user, int(context.args[0]), int(context.args[1])
        )
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    item = result["item"]
    if result["success"]:
        await update.message.reply_text(
            f"✨ <b>{item.name}</b> به سطح <code>+{item.level}</code> ارتقا یافت!", parse_mode="HTML",
        )
    else:
        await update.message.reply_text(
            f"💥 ارتقا شکست خورد — <b>{item.name}</b> و تکراری سالم موندن.", parse_mode="HTML",
        )


def _forge_home_sync(tg_user):
    from game import forge_mats

    user, _ = get_or_create_user(tg_user)
    return user, _slot_counts(_forgeable_qs(user)), forge_mats.snapshot(user)


def _dust_hint(mats: dict) -> str:
    """One line for whoever sits on dust: what it can become today."""
    n = mats["dust_ready"]
    return f"💡 با خاکه‌ت همین الان می‌تونی <code>{n}</code> خرده بگیری.\n" if n else ""


def _forge_home_render(user, counts: dict, mats: dict) -> tuple[str, InlineKeyboardMarkup]:
    # mats comes from _forge_home_sync: this runs in the async handler, so no ORM here
    text = (
        "⚒ <b>آهنگری</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "با <b>طلا</b> سطح تجهیزات را ارتقا دهید، یا با «🔗 ترکیب هم‌نوع» یک تجهیزات را "
        "قربانی دیگری کنید (ریسک شکست دارد). از +21 خردهٔ ستاره هم لازم است. "
        "بعد از اساطیری +30: «تکامل» به 🔱 تایتان و 🌌 کیهانی.\n\n"
        f"💰 طلا: <code>{user.coins:,}</code>\n"
        f"{get_emoji('metal_dust')} خاکه: <code>{mats['metal_dust']:,}</code> · "
        f"{get_emoji('star_shard')} خرده: <code>{mats['star_shards']:,}</code>\n"
        f"{get_emoji('star_core')} هسته: <code>{mats['star_cores']:,}</code> · "
        f"{get_emoji('cosmic_fragment')} تکه کیهان: <code>{mats['cosmic_fragments']:,}</code>\n"
        f"{_dust_hint(mats)}"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "یک دسته را انتخاب کنید:"
    )
    if brief.on():
        text = (
            "⚒ <b>آهنگری</b>\n"
            f"💰 <code>{user.coins:,}</code> · {get_emoji('metal_dust')} خاکه <code>{mats['metal_dust']:,}</code> · "
            f"{get_emoji('star_shard')} خرده <code>{mats['star_shards']:,}</code>\n"
            f"{get_emoji('star_core')} هسته <code>{mats['star_cores']:,}</code> · "
            f"{get_emoji('cosmic_fragment')} تکه کیهان <code>{mats['cosmic_fragments']:,}</code>\n\n"
            "کدوم دسته؟"
        )
    slots = constants.EQUIPMENT_SLOTS
    rows = []
    for i in range(0, len(slots), 2):
        row = []
        for slot in slots[i : i + 2]:
            row.append(btn(
                f"{constants.EQUIPMENT_SLOT_LABELS[slot]} ({counts.get(slot, 0)})",
                style=NAV, callback_data=f"forge_cat:{slot}:all:0",
            ))
        rows.append(row)
    rows.append([
        btn("ذوب در کوره", emoji_key="btn_forge", style=BUILD, callback_data="melt:menu"),
        btn("تکامل", emoji_key="btn_rarity_titan", style=CONFIRM, callback_data="asc:home"),
    ])
    rows.append([
        btn("قدرت‌ها", emoji_key="btn_perk", style=PRIMARY, callback_data="perk:home"),
        btn("تبدیل مواد",
            emoji_key="btn_forge", style=SHOP, callback_data="melt:craft"),
    ])
    rows.append([btn("راهنمای تایتان و کیهانی", emoji_key="btn_help", style=NAV, callback_data="guide:c_gear")])
    rows.append([back_btn("menu:hub_creature", "بازگشت به هیولا")])
    return text, InlineKeyboardMarkup(rows)


def _forge_cat_sync(tg_user, slot, filt, page):
    user, _ = get_or_create_user(tg_user)
    return (user, *_gear_page(_forgeable_qs(user).filter(slot=slot), filt, page))


def _forge_cat_render(user, slot, counts: dict, chunk: list, filt: str, page: int,
                      total_pages: int) -> tuple[str, InlineKeyboardMarkup]:
    label = constants.EQUIPMENT_SLOT_LABELS[slot]
    if not counts:
        return (
            f"⚒ <b>آهنگری — {label}</b>\n\nهیچ موردی برای ارتقا توی این دسته نداری.",
            InlineKeyboardMarkup([[back_btn("menu:blacksmith", "بازگشت به آهنگری")]]),
        )
    # rarity tabs (only what the player owns in this slot) + «همه», like the collection
    tabs = [btn(("• " if filt == "all" else "") + f"همه {sum(counts.values())}",
                style=NAV, callback_data=f"forge_cat:{slot}:all:0")]
    for r in reversed(constants.EQUIP_RARITY_ORDER):
        if counts.get(r):
            mark = "• " if filt == r else ""
            label = constants.equip_rarity_label(r).split()[-1]
            tabs.append(btn(f"{mark}{label} {counts[r]}", emoji_key=f"btn_rarity_{r}",
                            style=NAV, callback_data=f"forge_cat:{slot}:{r}:0"))
    rows = [tabs[i:i + 3] for i in range(0, len(tabs), 3)]
    for i in chunk:
        rows.append([btn(
            f"{constants.equip_rarity_label(i.rarity)} {i.name} +{i.level}",
            style=LIST, callback_data=f"forge_pick:{i.id}",
        )])
    nav = []
    if page > 0:
        nav.append(btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"forge_cat:{slot}:{filt}:{page - 1}"))
    if page < total_pages - 1:
        nav.append(btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"forge_cat:{slot}:{filt}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([back_btn("menu:blacksmith", "بازگشت به دسته‌ها")])
    page_note = f"  (صفحه {page + 1}/{total_pages})" if total_pages > 1 else ""
    rarity_note = "" if filt == "all" else f" · {constants.equip_rarity_label(filt)}"
    text = f"⚒ <b>آهنگری — {label}</b>{rarity_note}{page_note}\nنایابی رو انتخاب کن، بعد رو آیتم بزن:"
    return text, InlineKeyboardMarkup(rows)


async def blacksmith_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user, counts, mats = await run_db(_forge_home_sync, update.effective_user)
    text, keyboard = _forge_home_render(user, counts, mats)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("blacksmith")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def forge_cat_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    if len(parts) == 4:
        _, slot, filt, page = parts
    else:  # old form from a stale keyboard: forge_cat:<slot>:<page>
        _, slot, page = parts
        filt = "all"
    user, counts, chunk, page, total_pages = await run_db(_forge_cat_sync, update.effective_user, slot, filt, int(page))
    await query.answer()
    text, keyboard = _forge_cat_render(user, slot, counts, chunk, filt, page, total_pages)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _forge_detail_sync(tg_user, item_id):
    from game import forge_mats

    user, _ = get_or_create_user(tg_user)
    try:
        item = Equipment.objects.get(id=item_id, owner=user)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    return user, item, forge_preview(item, user), forge_mats.snapshot(user)


def _pct(x: float) -> str:
    return f"{round(x * 100, 1):g}"


def _forge_detail_text(user, item, preview, mats) -> str:
    fail_pct = _pct(preview["fail_chance"])
    risk = "بدون ریسک ✅" if fail_pct == "0" else f"شانس شکست: <code>{fail_pct}٪</code> ⚠️"
    mat_bits = []
    if preview.get("shards"):
        mat_bits.append(f"{get_emoji('star_shard')} خرده: <code>{preview['shards']}</code>")
    if preview.get("dust"):
        mat_bits.append(f"{get_emoji('metal_dust')} خاکه: <code>{preview['dust']:,}</code>")
    if preview.get("cores"):
        mat_bits.append(f"{get_emoji('star_core')} هسته: <code>{preview['cores']}</code>")
    mats_line = ("\n" + " · ".join(mat_bits)) if mat_bits else ""
    tip = (
        "در صورت شکست، طلا و مواد می‌سوزه ولی سطح بالا نمی‌ره."
        if preview.get("ascended") or preview.get("shards")
        else "در صورت شکست، طلا خرج می‌شه ولی سطح بالا نمی‌ره.\nراه بی‌ریسک، ارتقا با نمونه‌ی تکراری از «🎒 تجهیزات» است."
    )
    guard = preview.get("guard")
    guard_line = (
        f"\n🛡 <b>محافظ کوره</b>: شکست <code>{_pct(guard['fail_chance'])}٪</code> به جای <code>{fail_pct}٪</code>\n"
        f"{get_emoji('metal_dust')} قیمت محافظ: <code>{guard['dust']:,}</code> خاکه (داری <code>{mats['metal_dust']:,}</code>)\n"
        "محافظ فقط برای همین یه تلاشه و خاکه‌ش در هر صورت خرج می‌شه.\n"
    ) if guard else ""
    return (
        f"⚒ <b>آهنگری</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{_item_line(item)}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 ارتقا به سطح: <code>+{preview['target_level']}</code>\n"
        f"💰 هزینه: <code>{preview['cost']:,} طلا</code>{mats_line}\n"
        f"💼 طلای شما: <code>{user.coins:,}</code>\n"
        f"🎲 وضعیت ریسک: {risk}\n"
        f"{guard_line}\n"
        f"{tip}"
    )


def _forge_detail_keyboard(item_id: int, preview: dict) -> InlineKeyboardMarkup:
    guard = preview.get("guard")
    return InlineKeyboardMarkup(
        [
            [btn("ارتقا با طلا", emoji_key="btn_forge", style=BUILD, callback_data=f"forge_do:{item_id}")],
            *([[btn(f"ارتقا با محافظ ({guard['dust']:,} خاکه)", emoji_key="shield", style=CONFIRM,
                    callback_data=f"forge_guard:{item_id}:{preview['target_level']}")]] if guard else []),
            [btn("ترکیب هم‌نوع", emoji_key="btn_fusion", style=NAV, callback_data=f"efuse_start:{item_id}")],
            [back_btn("menu:blacksmith", "بازگشت به آهنگری")],
        ]
    )


# Multi-select equipment fusion: tick several same-slot sacrifices and feed them
# into the target one roll each. Selection is kept in user_data keyed by target id.
_EFUSE_SEL = "efuse_sel"


def _efuse_selection(context, target_id: int) -> set[int]:
    store = context.user_data.setdefault(_EFUSE_SEL, {})
    return store.setdefault(target_id, set())


def _efuse_scored_sync(tg_user, target_id):
    user, _ = get_or_create_user(tg_user)
    from game.equipment import _fuse_fail_chance

    try:
        target = Equipment.objects.get(id=target_id, owner=user)
    except Equipment.DoesNotExist:
        raise GameError("این تجهیزات پیدا نشد.")
    candidates = same_slot_candidates(user, target_id)
    return target, [(c, _fuse_fail_chance(target, c)) for c in candidates]


def _efuse_pick_render(target, scored, selected: set[int]) -> tuple[str, InlineKeyboardMarkup]:
    if not scored:
        return (
            f"🔗 <b>ترکیب هم‌نوع</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"{_item_line(target)}\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "<i>هیچ تجهیزات هم‌نوع دیگری برای قربانی کردن نداری.</i>",
            InlineKeyboardMarkup([[back_btn(f"forge_pick:{target.id}", "بازگشت")]]),
        )
    shown = scored[:PAGE_SIZE]
    valid_ids = {c.id for c, _ in shown}
    selected = selected & valid_ids
    rows = []
    for c, fail in shown:
        mark = "✅" if c.id in selected else "⬜️"
        used = " (در حال استفاده)" if c.equipped_on_id else ""
        rows.append([btn(
            f"{mark} {c.name} +{c.level} ({round(fail * 100)}٪ خطا){used}",
            style=LIST, callback_data=f"efuse_tog:{target.id}:{c.id}",
        )])
    if len(selected) == len(shown):
        rows.append([btn("لغو همه", emoji_key="btn_cancel", style=NAV, callback_data=f"efuse_none:{target.id}")])
    else:
        rows.append([btn("انتخاب همه", emoji_key="btn_confirm", style=NAV, callback_data=f"efuse_all:{target.id}")])
    if selected:
        rows.append([btn(
            f"ترکیب منتخب ({len(selected)})",
            emoji_key="btn_fusion",
            style=CONFIRM, callback_data=f"efuse_multi:{target.id}",
        )])
    rows.append([back_btn(f"forge_pick:{target.id}", "بازگشت")])
    text = (
        f"🔗 <b>ترکیب هم‌نوع</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 <b>تجهیز هدف:</b>\n{_item_line(target)}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "تجهیزات قربانی را <b>تیک بزن</b> — هر کدام یک شانس جدا برای <code>+۱</code> سطح است.\n"
        "<i>قربانی هرچه نایاب‌تر باشد، شانس موفقیت بیشتر است. در هر صورت قربانی مصرف می‌شود.</i>"
    )
    from game.equipment import fuse_gold

    gold = fuse_gold(target)
    if gold:
        text += f"\n💰 هر تلاش برای <code>+{target.level + 1}</code>: <code>{gold:,}</code> طلا"
    return text, InlineKeyboardMarkup(rows)


async def _efuse_rerender(update, context, target_id: int) -> None:
    query = update.callback_query
    try:
        target, scored = await run_db(_efuse_scored_sync, update.effective_user, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    selected = _efuse_selection(context, target_id)
    text, keyboard = _efuse_pick_render(target, scored, selected)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def efuse_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    target_id = int(query.data.split(":")[1])
    context.user_data.setdefault(_EFUSE_SEL, {})[target_id] = set()
    await query.answer()
    await _efuse_rerender(update, context, target_id)


async def efuse_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, target_id, sac_id = query.data.split(":")
    target_id, sac_id = int(target_id), int(sac_id)
    _efuse_selection(context, target_id).symmetric_difference_update({sac_id})
    await query.answer()
    await _efuse_rerender(update, context, target_id)


async def efuse_select_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, target_id = query.data.split(":")
    target_id = int(target_id)
    if action == "efuse_none":
        context.user_data.setdefault(_EFUSE_SEL, {})[target_id] = set()
    else:
        try:
            _target, scored = await run_db(_efuse_scored_sync, update.effective_user, target_id)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        # only spare items: gear worn by a creature must be ticked by hand (the bulk
        # select used to burn equipped — and rarer — items in two taps)
        spare = [c for c, _ in scored if c.equipped_on_id is None]
        context.user_data.setdefault(_EFUSE_SEL, {})[target_id] = {c.id for c in spare[:PAGE_SIZE]}
        if len(spare) < len(scored[:PAGE_SIZE]):
            await query.answer("تجهیزاتِ روی هیولاها انتخاب نشد؛ اگه می‌خوای، دستی تیک بزن.", show_alert=True)
    await query.answer()
    await _efuse_rerender(update, context, target_id)


def _efuse_multi_sync(tg_user, target_id, sac_ids):
    user, _ = get_or_create_user(tg_user)
    from game.equipment import fuse_equipment_many

    return fuse_equipment_many(user, target_id, sac_ids)


async def efuse_multi_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    target_id = int(query.data.split(":")[1])
    selection = list(_efuse_selection(context, target_id))
    if not selection:
        await query.answer("اول حداقل یه تجهیزات رو تیک بزن.", show_alert=True)
        return
    try:
        result = await run_db(_efuse_multi_sync, update.effective_user, target_id, selection)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    context.user_data.get(_EFUSE_SEL, {}).pop(target_id, None)
    target = result["target"]
    await query.answer(f"🎉 {result['successes']} موفق / 💥 {result['fails']} شکست")
    head = (
        f"🔗 <b>ترکیب چندتایی انجام شد</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎉 موفقیت: <code>{result['successes']}</code>\n"
        f"💥 شکست: <code>{result['fails']}</code>\n"
        f"📦 قربانی مصرف‌شده: <code>{result['consumed']}</code>\n"
        f"🎖 سطح نهایی: <code>+{result['new_level']}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )
    if result["capped"]:
        head += "\n<i>به سقف فعلی آهنگری رسید — برای بالاتر، ⚒ آهنگری را ارتقا دهید.</i>"
    if result.get("gold_short"):
        head += "\n<i>طلا تموم شد — بقیه‌ی انتخاب‌ها دست‌نخورده موندن.</i>"
    await safe_edit_message_text(
        query,
        f"{head}\n\n{_item_line(target)}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("ترکیب دوباره", emoji_key="btn_fusion", style=NAV, callback_data=f"efuse_start:{target.id}")],
            [back_btn("menu:blacksmith", "بازگشت به آهنگری")],
        ]),
    )


async def forge_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[1])
    try:
        user, item, preview, mats = await run_db(_forge_detail_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        _forge_detail_text(user, item, preview, mats),
        parse_mode="HTML",
        reply_markup=_forge_detail_keyboard(item_id, preview),
    )


def _forge_do_sync(tg_user, item_id, guard_target=None):
    from game import forge_mats

    user, _ = get_or_create_user(tg_user)
    result = forge(user, item_id, guard_target=guard_target)
    user.refresh_from_db()
    return user, result, forge_preview(result["item"], user), forge_mats.snapshot(user)


async def forge_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    kind, item_id, *rest = query.data.split(":")
    item_id = int(item_id)
    guard_target = int(rest[0]) if kind == "forge_guard" else None
    try:
        user, result, preview, mats = await run_db(_forge_do_sync, update.effective_user, item_id, guard_target)
    except GameError as exc:
        from bot.handlers.shop import show_gold_error

        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return

    item = result["item"]
    from bot import live

    await query.answer()
    await live.play(update, context, [f"🔨 <b>تق… تق…</b>\n«{item.name}» روی سندانه، جرقه‌ها می‌پرن! 🔥",
                                      "🔥 <b>فلز سرخ شده…</b>\nضربه‌ی آخر!"], key="forge")
    if result["success"]:
        header = f"✨ <b>ارتقای موفق!</b>\nسطح جدید: <code>+{item.level}</code>"
    else:
        header = f"💥 <b>ارتقا شکست خورد!</b>\nهزینه سوخته: <code>{result['cost']:,} طلا</code>"
        if result["dust"]:
            header += f" و <code>{result['dust']:,} خاکه</code>"

    await safe_edit_message_text(
        query,
        f"{header}\n\n" + _forge_detail_text(user, item, preview, mats),
        parse_mode="HTML",
        reply_markup=_forge_detail_keyboard(item.id, preview),
    )


# ── «ذوب در کوره» ─────────────────────────────────────────────────────────────
_MELT_LABELS = _RCY_LABELS


def _melt_summary_sync(tg_user):
    from game.equipment import melt_summary, mythic_melt_status

    user, _ = get_or_create_user(tg_user)
    summary = melt_summary(user)
    summary["_mythic"] = mythic_melt_status(user)
    return summary


def _melt_menu_render(summary: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    lines = ([note, ""] if note else []) + [
        f"🔥 <b>ذوب در کوره</b>", _RCY_DIV,
        "تجهیزاتِ پوشیده‌نشده رو به "
        f"{get_emoji('metal_dust')} خاکه‌ی فلز و {get_emoji('star_shard')} خرده‌ی ستاره تبدیل کن. "
        "تایتان و کیهانی ذوب نمی‌شن.",
        _RCY_DIV,
        "<b>خاکه‌ی هر تجهیزات (+1):</b>",
    ]
    for rarity in constants.RARITY_ORDER:
        lines.append(
            f"{constants.RARITY_LABELS[rarity]}: <code>{constants.EQUIP_MELT_DUST[rarity]}</code> خاکه"
        )
    myth = summary.get("_mythic") or {}
    lines += [
        f"<i>هر سطح خاکه رو بیشتر می‌کنه، ولی فقط تا +{constants.EQUIP_MELT_LEVEL_CAP}.</i>",
        f"اساطیری: هر کدوم <code>{constants.EQUIP_MELT_MYTHIC_SHARDS}</code> خرده · "
        f"روزی حداکثر <code>{constants.EQUIP_MELT_MYTHIC_DAILY}</code> تا (اول سطح پایین‌ترها) · "
        f"امروز <code>{myth.get('left', constants.EQUIP_MELT_MYTHIC_DAILY)}</code> تا مونده",
    ]
    if myth.get("spare") and not myth.get("left"):
        lines.append("⏳ <b>سقف ذوب اساطیری امروز پر شده</b> — فردا دوباره.")
    lines.append(_RCY_DIV)
    rows = []
    for key in ("low", "common", "rare", "epic", "legendary", "mythic"):
        count, dust, shards = summary.get(key, (0, 0, 0))
        if count:
            rows.append([btn(
                f"{_MELT_LABELS[key] if key == 'low' else _MELT_LABELS[key].split()[0]} {count:,} تا · {dust:,} خاکه",
                style=BUILD, callback_data=f"melt:ask:{key}",
            )])
    if not rows:
        lines.append("<i>تجهیزات پوشیده‌نشده‌ای برای ذوب نداری.</i>")
    rows.append([btn("تبدیل مواد", emoji_key="btn_forge", style=SHOP, callback_data="melt:craft")])
    rows.append([back_btn("menu:blacksmith", "بازگشت به آهنگری")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def melt_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    summary = await run_db(_melt_summary_sync, update.effective_user)
    text, keyboard = _melt_menu_render(summary)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def melt_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    key = query.data.split(":")[2]
    summary = await run_db(_melt_summary_sync, update.effective_user)
    count, dust, shards = summary.get(key, (0, 0, 0))
    if not count:
        await query.answer("تجهیزات پوشیده‌نشده‌ای از این دسته نداری.", show_alert=True)
        return
    await query.answer()
    shard_line = f"\n{get_emoji('star_shard')} خرده‌ی تخمینی: <code>~{shards}</code>" if shards else ""
    text = "\n".join([
        "🔥 <b>ذوب در کوره</b>", _RCY_DIV,
        f"دسته: <b>{_MELT_LABELS.get(key, key)}</b>",
        f"🛡 تعداد: <code>{count:,}</code> تجهیزات پوشیده‌نشده",
        f"{get_emoji('metal_dust')} خاکه: <code>{dust:,}</code>{shard_line}",
        _RCY_DIV,
        "⚠️ این کار برگشت‌پذیر نیست؛ تجهیزات ذوب‌شده پاک می‌شن.",
    ])
    keyboard = InlineKeyboardMarkup([
        [btn(f"ذوب ({count:,})", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"melt:do:{key}")],
        [back_btn("melt:menu", "انصراف")],
    ])
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _melt_do_sync(tg_user, key):
    from game.equipment import melt_summary, melt_to_mats

    from game.equipment import mythic_melt_status

    user, _ = get_or_create_user(tg_user)
    res = melt_to_mats(user, key)
    summary = melt_summary(user)
    summary["_mythic"] = mythic_melt_status(user)
    return res, summary


async def melt_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    key = query.data.split(":")[2]
    try:
        res, summary = await run_db(_melt_do_sync, update.effective_user, key)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ ذوب شد!")
    note = (
        f"✅ <b>{res['count']:,}</b> تجهیز ذوب شد → "
        f"<code>{res['dust']:,}</code> خاکه"
        + (f"، <code>{res['shards']}</code> خرده" if res["shards"] else "")
        + "."
    )
    text, keyboard = _melt_menu_render(summary, note)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _melt_craft_sync(tg_user):
    from game import forge_mats

    user, _ = get_or_create_user(tg_user)
    return forge_mats.snapshot(user)


def _melt_craft_render(mats: dict) -> tuple[str, InlineKeyboardMarkup]:
    text = "\n".join([
        f"🧪 <b>تبدیل مواد کوره</b>", _RCY_DIV,
        f"{get_emoji('metal_dust')} خاکه: <code>{mats['metal_dust']:,}</code>",
        f"{get_emoji('star_shard')} خرده: <code>{mats['star_shards']:,}</code>",
        f"{get_emoji('star_core')} هسته: <code>{mats['star_cores']:,}</code>",
        f"{get_emoji('cosmic_fragment')} تکه کیهان: <code>{mats['cosmic_fragments']:,}</code>",
        _RCY_DIV,
        f"{constants.EQUIP_DUST_PER_SHARD} خاکه = 1 خرده (امروز: <code>{mats['dust_converts_left']}</code> باقی)",
        f"{constants.EQUIP_SHARDS_PER_CORE} خرده = 1 هسته (این هفته: <code>{mats['shard_converts_left']}</code> باقی)",
        "",
        f"⏳ ریست سقف خاکه: <code>{mats['day_resets']}</code> دیگه",
        f"⏳ ریست سقف هسته (هر شنبه): <code>{mats['week_resets']}</code> دیگه",
    ])
    ready = mats["dust_ready"]
    rows = [
        *([[btn(f"تبدیل همه ({ready} خرده)", emoji_key="btn_confirm", style=CONFIRM, callback_data="melt:c2a")]]
          if ready > 1 else []),
        [btn("خاکه → خرده", emoji_key="btn_forge", style=BUILD, callback_data="melt:c2s")],
        [btn("خرده → هسته", emoji_key="btn_forge", style=BUILD, callback_data="melt:s2c")],
        [back_btn("melt:menu", "بازگشت")],
    ]
    return text, InlineKeyboardMarkup(rows)


async def melt_craft_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    mats = await run_db(_melt_craft_sync, update.effective_user)
    text, kb = _melt_craft_render(mats)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _melt_convert_sync(tg_user, kind):
    from game import forge_mats

    user, _ = get_or_create_user(tg_user)
    if kind in ("c2s", "c2a"):   # c2a = everything today's cap and the dust allow
        return forge_mats.convert_dust_to_shard(user, constants.EQUIP_DUST_TO_SHARD_DAILY if kind == "c2a" else 1)
    return forge_mats.convert_shard_to_core(user)


async def melt_convert_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    kind = query.data.split(":")[1]
    try:
        res = await run_db(_melt_convert_sync, update.effective_user, kind)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ تبدیل شد!")
    text, kb = _melt_craft_render(res["mats"])
    note = (
        f"✅ {res['dust']:,} خاکه تبدیل شد به {res['shards']} خرده‌ی ستاره."
        if kind != "s2c"
        else f"✅ {res['cores']} هسته ساخته شد."
    )
    await safe_edit_message_text(query, note + "\n\n" + text, parse_mode="HTML", reply_markup=kb)


# ── «تکامل» تایتان / کیهانی ───────────────────────────────────────────────────
_ASC_SEL = "asc_sel"


def _asc_home_sync(tg_user):
    from game.blacksmith import ascend_bases
    from game import forge_mats

    user, _ = get_or_create_user(tg_user)
    return {
        "user": user,
        "mats": forge_mats.snapshot(user),
        "titan_bases": ascend_bases(user, "titan"),
        "cosmic_bases": ascend_bases(user, "cosmic"),
    }


def _asc_home_render(data: dict) -> tuple[str, InlineKeyboardMarkup]:
    mats = data["mats"]
    t_cfg, c_cfg = constants.EQUIP_ASCEND_TITAN, constants.EQUIP_ASCEND_COSMIC
    lines = [
        "🔱 <b>تکامل تجهیزات</b>", _RCY_DIV,
        "🔱 3 اساطیری +30 از یه نوع (مثلاً 3 سلاح) = 1 تایتان +1\n"
        "🌌 3 تایتان +10 از یه نوع + 1 تکه‌ی کیهان = 1 کیهانی +1\n"
        "یکی پایه می‌مونه (با قدرت‌هاش)، دوتای دیگه از بین می‌رن. همیشه موفقه و برگشت نداره.",
        _RCY_DIV,
        f"{get_emoji('metal_dust')} خاکه <code>{mats['metal_dust']:,}</code> · "
        f"{get_emoji('star_core')} هسته <code>{mats['star_cores']:,}</code> · "
        f"{get_emoji('cosmic_fragment')} تکه <code>{mats['cosmic_fragments']:,}</code>",
        f"💰 طلا: <code>{data['user'].coins:,}</code>",
        _RCY_DIV,
        f"تایتان نیاز: {t_cfg['cores']} هسته، {t_cfg['dust']:,} خاکه، {t_cfg['gold']:,} طلا",
        f"کیهانی نیاز: {c_cfg['fragments']} تکه، {c_cfg['cores']} هسته، "
        f"{c_cfg['dust']:,} خاکه، {c_cfg['gold']:,} طلا",
    ]
    rows = [
        [btn(
            f"تکامل به تایتان · {len(data['titan_bases'])}",
            emoji_key="btn_rarity_titan", style=CONFIRM, callback_data="asc:pick:titan",
        )],
        [btn(
            f"تکامل به کیهانی · {len(data['cosmic_bases'])}",
            emoji_key="btn_rarity_cosmic", style=CONFIRM, callback_data="asc:pick:cosmic",
        )],
        [btn("راهنمای تایتان و کیهانی", emoji_key="btn_help", style=NAV, callback_data="guide:c_gear")],
        [back_btn("menu:blacksmith", "بازگشت به آهنگری")],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def asc_home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = await run_db(_asc_home_sync, update.effective_user)
    text, kb = _asc_home_render(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _asc_pick_sync(tg_user, kind):
    from game.blacksmith import ascend_bases

    user, _ = get_or_create_user(tg_user)
    return user, ascend_bases(user, kind)


async def asc_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    kind = query.data.split(":")[2]
    user, bases = await run_db(_asc_pick_sync, update.effective_user, kind)
    if not bases:
        await query.answer(
            "هیچ پایه‌ی مناسبی نداری (اساطیری +۳۰ یا تایتان +۱۰).", show_alert=True,
        )
        return
    await query.answer()
    context.user_data[_ASC_SEL] = {"kind": kind, "base": None, "sacs": []}
    label = "تایتان" if kind == "titan" else "کیهانی"
    rows = [[btn(
        f"{constants.EQUIPMENT_SLOT_LABELS[b.slot]} {b.name} +{b.level}"
        + (" ✓" if b.equipped_on_id else ""),
        style=LIST, callback_data=f"asc:base:{kind}:{b.id}",
    )] for b in bases[:20]]
    rows.append([back_btn("asc:home", "بازگشت")])
    await safe_edit_message_text(
        query,
        f"🔱 پایهٔ تکامل به <b>{label}</b> را انتخاب کن "
        f"(پایه می‌تونه پوشیده باشه):",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


def _asc_sac_page_sync(tg_user, kind, base_id, page):
    from game.blacksmith import ascend_sacrifice_page

    user, _ = get_or_create_user(tg_user)
    base, chunk, total = ascend_sacrifice_page(user, base_id, offset=page * 8, limit=8)
    return user, base, chunk, total, page


async def asc_base_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, kind, base_id = query.data.split(":")
    base_id = int(base_id)
    store = context.user_data.setdefault(_ASC_SEL, {"kind": kind, "base": None, "sacs": []})
    store["kind"] = kind
    store["base"] = base_id
    store["sacs"] = []
    try:
        user, base, chunk, total, page = await run_db(
            _asc_sac_page_sync, update.effective_user, kind, base_id, 0,
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _asc_sac_render(kind, base, chunk, total, page, store["sacs"])
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _asc_sac_render(kind, base, chunk, total, page, selected: list[int]):
    need = 2
    lines = [
        f"🔱 قربانی‌ها برای «{base.name}»",
        f"اسلات: {constants.EQUIPMENT_SLOT_LABELS[base.slot]} · انتخاب‌شده: <code>{len(selected)}/{need}</code>",
        _RCY_DIV,
        "دو تجهیز پوشیده‌نشده‌ی هم‌اسلات را انتخاب کن:",
    ]
    rows = []
    for it in chunk:
        mark = "✅ " if it.id in selected else ""
        rows.append([btn(
            f"{mark}{it.name} +{it.level} #{it.id}",
            style=CONFIRM if it.id in selected else LIST,
            callback_data=f"asc:tog:{kind}:{base.id}:{it.id}:{page}",
        )])
    nav = []
    pages = max(1, (total + 7) // 8)
    if page > 0:
        nav.append(btn("قبلی", emoji_key="btn_prev", style=NAV,
                       callback_data=f"asc:sac:{kind}:{base.id}:{page - 1}"))
    if page + 1 < pages:
        nav.append(btn("بعدی", emoji_key="btn_next", style=NAV,
                       callback_data=f"asc:sac:{kind}:{base.id}:{page + 1}"))
    if nav:
        rows.append(nav)
    if len(selected) == need:
        rows.append([btn("ادامه — تأیید", emoji_key="btn_confirm", style=CONFIRM,
                         callback_data=f"asc:confirm:{kind}:{base.id}")])
    rows.append([back_btn(f"asc:pick:{kind}", "عوض کردن پایه")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def asc_sac_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, kind, base_id, page = query.data.split(":")
    store = context.user_data.get(_ASC_SEL) or {"sacs": []}
    try:
        user, base, chunk, total, page = await run_db(
            _asc_sac_page_sync, update.effective_user, kind, int(base_id), int(page),
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _asc_sac_render(kind, base, chunk, total, page, store.get("sacs", []))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def asc_tog_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, kind, base_id, item_id, page = query.data.split(":")
    item_id, base_id, page = int(item_id), int(base_id), int(page)
    store = context.user_data.setdefault(_ASC_SEL, {"kind": kind, "base": base_id, "sacs": []})
    sacs = store.setdefault("sacs", [])
    if item_id in sacs:
        sacs.remove(item_id)
    elif len(sacs) < 2:
        sacs.append(item_id)
    else:
        await query.answer("فقط ۲ قربانی لازم است.", show_alert=True)
        return
    try:
        user, base, chunk, total, page = await run_db(
            _asc_sac_page_sync, update.effective_user, kind, base_id, page,
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _asc_sac_render(kind, base, chunk, total, page, sacs)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _asc_confirm_sync(tg_user, kind, base_id, sac_ids):
    from game.blacksmith import ascend_preview

    user, _ = get_or_create_user(tg_user)
    return ascend_preview(user, kind, base_id, sac_ids)


async def asc_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, kind, base_id = query.data.split(":")
    store = context.user_data.get(_ASC_SEL) or {}
    sacs = store.get("sacs") or []
    try:
        preview = await run_db(_asc_confirm_sync, update.effective_user, kind, int(base_id), sacs)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    cfg = preview["cfg"]
    label = "تایتان" if kind == "titan" else "کیهانی"
    missing = ("\n❌ کمبود:\n" + "\n".join(preview["missing"])) if preview["missing"] else ""
    text = "\n".join([
        f"⚠️ <b>تأیید تکامل به {label}</b>", _RCY_DIV,
        f"پایه: {_item_line(preview['base'])}",
        f"قربانی‌ها: {', '.join(f'{s.name}#{s.id}' for s in preview['sacrifices'])}",
        _RCY_DIV,
        f"💪 قدرت: <code>{preview['power_before']}</code> → <code>{preview['power_after']}</code>",
        f"💰 طلا: <code>{cfg['gold']:,}</code>",
        f"{get_emoji('metal_dust')} خاکه: <code>{cfg['dust']:,}</code>",
        f"{get_emoji('star_core')} هسته: <code>{cfg['cores']}</code>",
        *(
            [f"{get_emoji('cosmic_fragment')} تکه کیهان: <code>{cfg.get('fragments', 0)}</code>"]
            if kind == "cosmic" else []
        ),
        _RCY_DIV,
        "این کار برگشت‌پذیر نیست." + missing,
    ])
    rows = []
    if preview["ok"]:
        rows.append([btn(
            f"تکامل به {label}", emoji_key="btn_confirm", style=CONFIRM,
            callback_data=f"asc:do:{kind}:{base_id}",
        )])
    rows.append([back_btn(f"asc:base:{kind}:{base_id}", "بازگشت")])
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))


def _asc_do_sync(tg_user, kind, base_id, sac_ids):
    from game.blacksmith import ascend_to_cosmic, ascend_to_titan

    user, _ = get_or_create_user(tg_user)
    if kind == "titan":
        return ascend_to_titan(user, base_id, sac_ids)
    return ascend_to_cosmic(user, base_id, sac_ids)


async def asc_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, kind, base_id = query.data.split(":")
    store = context.user_data.get(_ASC_SEL) or {}
    sacs = store.get("sacs") or []
    try:
        result = await run_db(_asc_do_sync, update.effective_user, kind, int(base_id), sacs)
    except GameError as exc:
        from bot.handlers.shop import show_gold_error

        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    context.user_data.pop(_ASC_SEL, None)
    item = result["item"]
    label = "تایتان" if kind == "titan" else "کیهانی"
    await query.answer(f"🔱 تکامل به {label} موفق!")
    text = "\n".join([
        f"✨ <b>تکامل به {label} موفق!</b>", _RCY_DIV,
        _item_line(item),
        _RCY_DIV,
        f"💪 قدرت: <code>{result['power_before']}</code> → <code>{result['power_after']}</code>",
        ("🟢 همچنان پوشیده است." if result["still_equipped"] else ""),
    ])
    await safe_edit_message_text(
        query, text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[back_btn("asc:home", "تکامل"), back_btn("menu:blacksmith", "آهنگری")]]),
    )


# ── «✒️ قدرت‌ها» (phase 2) ───────────────────────────────────────────────────
def _perk_eligible_qs(user):
    return Equipment.objects.filter(
        owner=user, rarity__in=list(constants.EQUIP_PERK_SLOTS.keys()),
    ).order_by("-rarity", "-level", "id")


def _perk_home_sync(tg_user):
    from game import forge_mats, perks

    user, _ = get_or_create_user(tg_user)
    items = list(_perk_eligible_qs(user)[:20])
    return user, items, forge_mats.snapshot(user), perks.guide_text()


def _perk_home_render(user, items, mats, guide: str) -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        "✒️ <b>قدرت‌های تجهیز</b>", _RCY_DIV,
        "روی تایتان و کیهانی «قدرت» حکاکی کن: حکاکی (قدرت شانسی)، بازحکاکی (عوضش کن)، "
        "تقویت (I تا III) و دورگه (دو قدرت III = یه قدرت مخفی). همه با مواد کوره. "
        f"آهنگری سطح {constants.EQUIP_BLACKSMITH_PERK_LEVEL} لازمه.",
        _RCY_DIV,
        f"{get_emoji('metal_dust')} <code>{mats['metal_dust']:,}</code> · "
        f"{get_emoji('star_shard')} <code>{mats['star_shards']:,}</code> · "
        f"{get_emoji('star_core')} <code>{mats['star_cores']:,}</code>",
        _RCY_DIV, guide, _RCY_DIV,
    ]
    rows = []
    if not items:
        lines.append("<i>تجهیز 🔱 تایتان یا 🌌 کیهانی نداری — قدرت فقط روی این دو رده حکاکی می‌شه. "
                     "3 اساطیری +30 هم‌نوع رو از «تکامل» تایتان کن.</i>")
        rows.append([btn("تکامل به تایتان", emoji_key="btn_rarity_titan", style=BUILD, callback_data="asc:home")])
    for it in items:
        rows.append([btn(
            f"{it.name} +{it.level} · {constants.equip_rarity_label(it.rarity)}",
            style=LIST, callback_data=f"perk:item:{it.id}",
        )])
    rows.append([btn("راهنمای تایتان و کیهانی", emoji_key="btn_help", style=NAV, callback_data="guide:c_gear")])
    rows.append([back_btn("menu:blacksmith", "بازگشت به آهنگری")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def perk_home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    try:
        user, items, mats, guide = await run_db(_perk_home_sync, update.effective_user)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    text, kb = _perk_home_render(user, items, mats, guide)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _perk_item_sync(tg_user, item_id):
    from game import forge_mats, gear_note, perks

    user, _ = get_or_create_user(tg_user)
    item = Equipment.objects.filter(id=item_id, owner=user).first()
    if item is None:
        raise GameError("تجهیز پیدا نشد.")
    perks.ensure_slots(item)
    return user, item, forge_mats.snapshot(user), perks.hybrid_ready(item), gear_note.perk_screen(user, item)


def _perk_item_render(user, item, mats, hybrid_key, worn=None) -> tuple[str, InlineKeyboardMarkup]:
    from game.perks import format_item_perk_lines, HYBRIDS, perk_label

    lines = [
        "✒️ <b>قدرت‌ها</b>", _RCY_DIV, _item_line(item), _RCY_DIV,
        *format_item_perk_lines(item), *_perk_worn_lines(worn), _RCY_DIV,
        f"هزینه حکاکی: {constants.EQUIP_PERK_ENGRAVE['cores']} هسته · "
        f"{constants.EQUIP_PERK_ENGRAVE['shards']} خرده · "
        f"{constants.EQUIP_PERK_ENGRAVE['dust']:,} خاکه",
    ]
    rows = [
        [btn("حکاکی جای خالی", emoji_key="btn_perk", style=BUILD, callback_data=f"perk:eng:{item.id}")],
    ]
    from game.perks import PERKS

    slots = list(item.perks or [])
    for i, entry in enumerate(slots):
        if entry is None:
            continue
        lvl = int(entry.get("lvl", 1))
        if entry["key"] in PERKS and lvl < 3:
            cost = constants.EQUIP_PERK_LEVELUP[lvl]
            # one tap spends it: the price stands in the text, the button has no room for it
            lines.append(f"⬆️ تقویت جای {i + 1}: <code>{cost['cores']}</code> هسته · <code>{cost['shards']}</code> خرده · "
                         f"<code>{cost['dust']:,}</code> خاکه")
            rows.append([btn(
                f"تقویت جای {i + 1} به {'II' if lvl == 1 else 'III'}",
                emoji_key="btn_perk", style=BUILD, callback_data=f"perk:lvl:{item.id}:{i}",
            )])
        rows.append([btn(
            f"بازحکاکی جای {i + 1} ({perk_label(entry['key'], lvl)})",
            style=DANGER, callback_data=f"perk:refask:{item.id}:{i}",
        )])
    if hybrid_key:
        rows.append([btn(
            f"ترکیب قدرت‌ها → {HYBRIDS[hybrid_key]['name']}",
            emoji_key="btn_perk", style=CONFIRM, callback_data=f"perk:hyb:{item.id}",
        )])
    rows.append([btn("ادغام سطح", style=NAV, callback_data=f"perk:merge:{item.id}")])
    rows.append([back_btn("perk:home", "بازگشت")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _perk_worn_lines(worn: dict | None) -> list[str]:
    """How these powers count on the kaiju that wears the piece (game/gear_note.py)."""
    if not worn:
        return ["<i>تن هیچ هیولایی نیست، پس الان قدرتی اضافه نمی‌کنه.</i>"]
    out = [f"💪 هیولاش الان <b>+{worn['pct']:g}٪</b> می‌گیره (سقف {worn['cap_pct']}٪) · قدرت <code>{worn['power']:,}</code>"]
    return out + (["⚠️ <i>سقف پره؛ قدرت بیشتر دیگه اضافه نمی‌شه.</i>"] if worn["full"] else [])


def _perk_note(worn: dict | None, key: str, lvl: int, old_lvl: int = 0) -> str:
    from game import gear_note

    note = gear_note.gain_note(worn, key, lvl, old_lvl)
    return f"⚠️ {note}\n" if note else ""


async def _perk_full_ask(query, tg_user, item_id: int) -> bool:
    """The limit is full and this tap would spend materials for no power: ask first (owner 2026-12-30).
    The way stays open, since a hybrid still needs its two powers. True = the question is on the screen."""
    from game import gear_note

    if query.data.endswith(":go"):
        return False
    worn = (await run_db(_perk_item_sync, tg_user, item_id))[4]
    if not (worn and worn["full"]):
        return False
    await query.answer()
    await safe_edit_message_text(
        query, "⚠️ <b>سقف پره</b>\n" + gear_note.FULL_ASK.format(cap=worn["cap_pct"]) + "\n\nمواد خرج بشه؟", parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[btn("آره، خرج کن", style=DANGER, callback_data=query.data + ":go"),
                                            back_btn(f"perk:item:{item_id}", "انصراف")]]))
    return True


async def perk_item_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[2])
    try:
        user, item, mats, hybrid, worn = await run_db(_perk_item_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _perk_item_render(user, item, mats, hybrid, worn)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _perk_lvl_sync(tg_user, item_id, slot):
    from game import perks

    user, _ = get_or_create_user(tg_user)
    return perks.level_up_perk(user, item_id, slot)


async def perk_lvl_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id, slot = query.data.split(":")[2:4]
    try:
        if await _perk_full_ask(query, update.effective_user, int(item_id)):
            return
        res = await run_db(_perk_lvl_sync, update.effective_user, int(item_id), int(slot))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from game.perks import perk_label

    await query.answer(f"⬆️ {perk_label(res['key'], res['lvl'])}")
    user, item, mats, hybrid, worn = await run_db(_perk_item_sync, update.effective_user, int(item_id))
    text, kb = _perk_item_render(user, item, mats, hybrid, worn)
    note = f"⬆️ <b>تقویت شد:</b> {perk_label(res['key'], res['lvl'])}\n{_perk_note(worn, res['key'], res['lvl'], res['lvl'] - 1)}\n"
    await safe_edit_message_text(query, note + text, parse_mode="HTML", reply_markup=kb)


def _perk_eng_sync(tg_user, item_id):
    from game import perks

    user, _ = get_or_create_user(tg_user)
    return perks.engrave(user, item_id)


async def perk_eng_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[2])
    try:
        if await _perk_full_ask(query, update.effective_user, item_id):
            return
        res = await run_db(_perk_eng_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from game.perks import perk_label

    await query.answer(f"⚡ {perk_label(res['key'], 1)}!")
    user, item, mats, hybrid, worn = await run_db(_perk_item_sync, update.effective_user, item_id)
    text, kb = _perk_item_render(user, item, mats, hybrid, worn)
    note = f"✨ <b>حکاکی شد:</b> {perk_label(res['key'], 1)}\n{_perk_note(worn, res['key'], 1)}\n"
    await safe_edit_message_text(query, note + text, parse_mode="HTML", reply_markup=kb)


async def perk_refask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, item_id, slot = query.data.split(":")
    try:
        worn = (await run_db(_perk_item_sync, update.effective_user, int(item_id)))[4]
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text = (
        "⚠️ <b>بازحکاکی</b>\n"
        "قدرت فعلی این جا پاک می‌شه و یه قدرت تصادفی سطح I جاش می‌آد."
    )
    if worn and worn["full"]:
        text += f"\n\nℹ️ <i>سقف {worn['cap_pct']}٪ این هیولا پره، پس بازحکاکی قدرتش رو بیشتر نمی‌کنه.</i>"
    rows = [[
        btn("تأیید بازحکاکی", style=DANGER, callback_data=f"perk:ref:{item_id}:{slot}"),
        back_btn(f"perk:item:{item_id}", "انصراف"),
    ]]
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))


def _perk_ref_sync(tg_user, item_id, slot):
    from game import perks

    user, _ = get_or_create_user(tg_user)
    return perks.reforge(user, item_id, int(slot))


async def perk_ref_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, item_id, slot = query.data.split(":")
    try:
        res = await run_db(_perk_ref_sync, update.effective_user, int(item_id), int(slot))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from game.perks import perk_label

    await query.answer(f"🔄 {perk_label(res['key'], 1)}")
    user, item, mats, hybrid, worn = await run_db(_perk_item_sync, update.effective_user, int(item_id))
    text, kb = _perk_item_render(user, item, mats, hybrid, worn)
    note = f"🔄 قدرت جدید: <b>{perk_label(res['key'], 1)}</b>\n{_perk_note(worn, res['key'], 1)}\n"
    await safe_edit_message_text(query, note + text, parse_mode="HTML", reply_markup=kb)


def _perk_hyb_sync(tg_user, item_id):
    from game import perks

    user, _ = get_or_create_user(tg_user)
    return perks.craft_hybrid(user, item_id)


async def perk_hyb_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item_id = int(query.data.split(":")[2])
    try:
        res = await run_db(_perk_hyb_sync, update.effective_user, item_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from game.perks import HYBRIDS

    name = HYBRIDS[res["hybrid"]]["name"]
    await query.answer(f"🧬 {name}!")
    user, item, mats, hybrid, worn = await run_db(_perk_item_sync, update.effective_user, item_id)
    text, kb = _perk_item_render(user, item, mats, hybrid, worn)
    note = f"🧬 <b>{name}</b> ساخته شد!" + (" (اولین کشف سرور!)" if res["first_ever"] else "") + "\n\n"
    await safe_edit_message_text(query, note + text, parse_mode="HTML", reply_markup=kb)


def _perk_merge_list_sync(tg_user, target_id):
    from game import perks

    user, _ = get_or_create_user(tg_user)
    target = Equipment.objects.filter(id=target_id, owner=user).first()
    if target is None:
        raise GameError("تجهیز پیدا نشد.")
    keys = {
        e["key"]: int(e.get("lvl", 1))
        for e in (target.perks or [])
        if isinstance(e, dict) and e.get("key") and int(e.get("lvl", 1)) < 3
    }
    donors = []
    if keys:
        for d in Equipment.objects.filter(
            owner=user, equipped_on__isnull=True, rarity__in=list(constants.EQUIP_PERK_SLOTS.keys()),
        ).exclude(id=target_id)[:40]:
            for e in (d.perks or []):
                if not isinstance(e, dict):
                    continue
                k, lvl = e.get("key"), int(e.get("lvl", 1))
                if k in keys and lvl == keys[k]:
                    donors.append((d, k, lvl))
                    break
    return user, target, donors


async def perk_merge_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    target_id = int(query.data.split(":")[2])
    try:
        user, target, donors = await run_db(_perk_merge_list_sync, update.effective_user, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    from game.perks import perk_label

    lines = [
        "⬆️ <b>ادغام سطح قدرت</b>", _RCY_DIV,
        f"هدف: <b>{target.name}</b> +{target.level}",
        "اهداکننده باید همان قدرت با همان سطح را داشته باشد و پوشیده نباشد. "
        "کل اهداکننده مصرف می‌شود.",
    ]
    rows = []
    for d, key, lvl in donors:
        dust = constants.EQUIP_PERK_MERGE_DUST_PER_LEVEL * lvl
        rows.append([btn(
            f"{d.name} +{d.level} · {perk_label(key, lvl)} → {lvl + 1} ({dust:,} خاکه)",
            style=DANGER, callback_data=f"perk:mergedo:{target.id}:{d.id}:{key}",
        )])
    if not rows:
        lines.append("<i>اهداکننده‌ی هم‌سطح پیدا نشد.</i>")
    rows.append([back_btn(f"perk:item:{target_id}", "بازگشت")])
    await safe_edit_message_text(
        query, "\n".join(lines), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )


def _perk_mergedo_sync(tg_user, target_id, donor_id, key):
    from game import perks

    user, _ = get_or_create_user(tg_user)
    return perks.merge_perk_level(user, int(target_id), int(donor_id), key)


async def perk_mergedo_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    target_id, donor_id, key = query.data.split(":")[2:5]
    try:
        if await _perk_full_ask(query, update.effective_user, int(target_id)):
            return
        res = await run_db(_perk_mergedo_sync, update.effective_user, target_id, donor_id, key)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from game.perks import perk_label

    await query.answer(f"⬆️ {perk_label(key, res['lvl'])}")
    user, item, mats, hybrid, worn = await run_db(_perk_item_sync, update.effective_user, int(target_id))
    text, kb = _perk_item_render(user, item, mats, hybrid, worn)
    note = (
        f"⬆️ <b>{perk_label(key, res['lvl'])}</b> — اهداکننده «{res['donor_name']}» مصرف شد.\n{_perk_note(worn, key, res['lvl'], res['lvl'] - 1)}\n"
    )
    await safe_edit_message_text(query, note + text, parse_mode="HTML", reply_markup=kb)


def register(application) -> None:
    application.add_handler(CommandHandler("inventory", inventory_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("blacksmith", hall_gated("blacksmith", blacksmith_panel), filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(recycle_menu_callback, pattern=r"^rcy:menu$"))
    application.add_handler(CallbackQueryHandler(recycle_ask_callback, pattern=r"^rcy:ask:[a-z]+$"))
    application.add_handler(CallbackQueryHandler(recycle_do_callback, pattern=r"^rcy:do:[a-z]+$"))
    application.add_handler(CallbackQueryHandler(melt_menu_callback, pattern=r"^melt:menu$"))
    application.add_handler(CallbackQueryHandler(melt_ask_callback, pattern=r"^melt:ask:[a-z]+$"))
    application.add_handler(CallbackQueryHandler(melt_do_callback, pattern=r"^melt:do:[a-z]+$"))
    application.add_handler(CallbackQueryHandler(melt_craft_callback, pattern=r"^melt:craft$"))
    application.add_handler(CallbackQueryHandler(melt_convert_callback, pattern=r"^melt:(c2s|c2a|s2c)$"))
    application.add_handler(CallbackQueryHandler(asc_home_callback, pattern=r"^asc:home$"))
    application.add_handler(CallbackQueryHandler(asc_pick_callback, pattern=r"^asc:pick:(titan|cosmic)$"))
    application.add_handler(CallbackQueryHandler(asc_base_callback, pattern=r"^asc:base:(titan|cosmic):\d+$"))
    application.add_handler(CallbackQueryHandler(asc_sac_page_callback, pattern=r"^asc:sac:(titan|cosmic):\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(asc_tog_callback, pattern=r"^asc:tog:(titan|cosmic):\d+:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(asc_confirm_callback, pattern=r"^asc:confirm:(titan|cosmic):\d+$"))
    application.add_handler(CallbackQueryHandler(asc_do_callback, pattern=r"^asc:do:(titan|cosmic):\d+$"))
    application.add_handler(CallbackQueryHandler(perk_home_callback, pattern=r"^perk:home$"))
    application.add_handler(CallbackQueryHandler(perk_item_callback, pattern=r"^perk:item:\d+$"))
    application.add_handler(CallbackQueryHandler(perk_eng_callback, pattern=r"^perk:eng:\d+(?::go)?$"))
    application.add_handler(CallbackQueryHandler(perk_lvl_callback, pattern=r"^perk:lvl:\d+:\d+(?::go)?$"))
    application.add_handler(CallbackQueryHandler(perk_refask_callback, pattern=r"^perk:refask:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(perk_ref_callback, pattern=r"^perk:ref:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(perk_hyb_callback, pattern=r"^perk:hyb:\d+$"))
    application.add_handler(CallbackQueryHandler(perk_merge_callback, pattern=r"^perk:merge:\d+$"))
    application.add_handler(CallbackQueryHandler(perk_mergedo_callback, pattern=r"^perk:mergedo:\d+:\d+:[a-z_]+(?::go)?$"))
    application.add_handler(CallbackQueryHandler(forge_pick_callback, pattern=r"^forge_pick:"))
    application.add_handler(CallbackQueryHandler(forge_cat_callback, pattern=r"^forge_cat:"))
    application.add_handler(CallbackQueryHandler(forge_do_callback, pattern=r"^forge_do:|^forge_guard:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(efuse_start_callback, pattern=r"^efuse_start:\d+$"))
    application.add_handler(CallbackQueryHandler(efuse_toggle_callback, pattern=r"^efuse_tog:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(efuse_select_all_callback, pattern=r"^efuse_(all|none):\d+$"))
    application.add_handler(CallbackQueryHandler(efuse_multi_callback, pattern=r"^efuse_multi:\d+$"))
    application.add_handler(CommandHandler("equip", equip_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("unequip", unequip_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("upgrade_item", upgrade_item_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(inventory_pick_callback, pattern=r"^inv_pick:"))
    application.add_handler(CallbackQueryHandler(inventory_cat_callback, pattern=r"^inv_cat:"))
    application.add_handler(CallbackQueryHandler(inventory_equip_callback, pattern=r"^inv_equip:"))
    application.add_handler(CallbackQueryHandler(inventory_unequip_callback, pattern=r"^inv_unequip:"))
    application.add_handler(CallbackQueryHandler(inventory_upgrade_do_callback, pattern=r"^inv_up_do:"))
    application.add_handler(CallbackQueryHandler(inventory_upgrade_list_callback, pattern=r"^inv_upgrade:"))

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.utils import alert_text
from bio_lab.repository import get_or_create_user
from bot import live
from bot.buttons import CONFIRM, NAV, SHOP, back_btn, btn
from bot.utils import RichHtml, html_table, rich_page, run_db, safe_edit_message_text, send_screen
from game import constants
from game.creature import GameError
from game.emoji import get_emoji
from game.lootbox import (
    BULK_OPEN,
    BULK_PAY,
    open_biocrate,
    open_biocrate_bulk,
    open_diamond_box,
    open_diamond_box_bulk,
)
from game.media import (
    composite_lootbox_batch_image,
    get_creature_image_path,
    get_equipment_image_path,
)


def _bulk_summary_text(header: str, summary: dict, pay: bool = False) -> str:
    """A ×10 / ×11 batch (bot.loot_text.boxes_text) — kept as the name the group cards import."""
    from bot.loot_text import boxes_text

    return boxes_text(header, summary, pay=pay)


def _biocrate_buy_sync(tg_user, tier):
    user, _ = get_or_create_user(tg_user)
    return open_biocrate(user, tier)


def _biocrate_bulk_sync(tg_user, tier):
    from game.equipment import melt_unlocked

    user, _ = get_or_create_user(tg_user)
    summary = open_biocrate_bulk(user, tier)
    summary["melt_ok"] = melt_unlocked(user)
    summary["seal_ok"] = _alchemy_open(user)
    return summary


def _user_coins_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return user.coins, user.dna_fragments, user.biocrate_tickets


def _biocrate_list_keyboard(tickets: int = 0) -> InlineKeyboardMarkup:
    rows = []
    for tier in constants.BIOCRATE_TIER_ORDER:
        cfg = constants.BIOCRATE_TIERS[tier]
        rows.append([btn(
            cfg['label'],
            style=SHOP, callback_data=f"bc_pick:{tier}",
        )])
    rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return InlineKeyboardMarkup(rows)


async def biocrate_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    coins, dna, tickets = await run_db(_user_coins_sync, update.effective_user)
    ticket_line = f"\n🎟 موجودی بلیط: <code>{tickets:,}</code>" if tickets else ""
    lines = [
        f"{get_emoji('biocrate')} <b>باکس ژنتیکی</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 طلا: <code>{coins:,}</code> · 🧬 دی‌ان‌ای: <code>{dna:,}</code>{ticket_line}",
        "",
        "<i>باکس رو انتخاب کن — درصدها توی راهنمای هر باکسه.</i>",
    ]
    text = "\n".join(lines)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("biocrate")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=_biocrate_list_keyboard(tickets))


def _biocrate_open_sync(tg_user, tier, count):
    from game.equipment import melt_unlocked
    from game.lootbox import open_biocrate_batch

    user, _ = get_or_create_user(tg_user)
    summary = open_biocrate_batch(user, tier, count)
    summary["melt_ok"] = melt_unlocked(user)
    summary["seal_ok"] = _alchemy_open(user)
    return summary


def _user_tickets_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return user.biocrate_tickets


def _side_labels() -> dict[str, str]:
    from game import alchemy as alchemy_mod

    return {
        "coins": "طلا", "dna": "دی‌ان‌ای", "dust": "خاکه‌ی فلز",
        "shards": "خرده‌ی ستاره", "ticket": "بلیط باکس رایگان",
        "speedup": "کارت سرعت",
        "alchemy_t2": alchemy_mod.TICKET_LABEL[2],
        "alchemy_t4": alchemy_mod.TICKET_LABEL[4],
        "alchemy_t6": alchemy_mod.TICKET_LABEL[6],
    }


def _side_prize_table(cfg: dict) -> str:
    side = cfg.get("side_prizes")
    if not side:
        return ""
    share = 1 - cfg["creature_chance"] - cfg.get("equip_chance", 1.0)
    total = sum(side.values())
    lo, hi = cfg.get("gold_range", constants.BIOCRATE_SIDE_GOLD)
    dlo, dhi = cfg.get("dna_range", constants.BIOCRATE_SIDE_DNA)
    slo, shi = cfg.get("shards", (1, 1))
    su = cfg.get("speedup_choices", ((5, 55), (15, 35), (30, 10)))
    su_label = "/".join(str(m) for m, _w in su) + " دقیقه"
    amounts = {
        "coins": f"{int(cfg['gold'] * lo):,} تا {int(cfg['gold'] * hi):,}",
        "dna": f"{int(cfg['dna'] * dlo):,} تا {int(cfg['dna'] * dhi):,}",
        "dust": "{} تا {}".format(*cfg.get("dust", (2, 6))),
        "shards": f"{slo} تا {shi}" if shi > slo else str(slo), "ticket": "1",
        "speedup": su_label,
        "alchemy_t2": "۱–۳", "alchemy_t4": "۱–۳", "alchemy_t6": "۱–۳",
    }
    labels = _side_labels()
    rows = [
        [labels.get(key, key), amounts.get(key, "1"), f"{share * weight / total * 100:.2g}٪"]
        for key, weight in side.items()
    ]
    return (
        f"<p>🎁 <b>سایر جوایز</b> · مجموعاً <code>{share * 100:g}٪</code></p>"
        + html_table(["جایزه", "مقدار", "شانس"], rows)
    )


def _side_prize_lines(cfg: dict) -> list[str]:
    """Plain-text fallback kept for any non-rich callers."""
    side = cfg.get("side_prizes")
    if not side:
        return []
    share = 1 - cfg["creature_chance"] - cfg.get("equip_chance", 1.0)
    total = sum(side.values())
    lo, hi = cfg.get("gold_range", constants.BIOCRATE_SIDE_GOLD)
    dlo, dhi = cfg.get("dna_range", constants.BIOCRATE_SIDE_DNA)
    slo, shi = cfg.get("shards", (1, 1))
    su = cfg.get("speedup_choices", ((5, 55), (15, 35), (30, 10)))
    su_label = "/".join(str(m) for m, _w in su) + " دقیقه"
    amounts = {
        "coins": f"{int(cfg['gold'] * lo):,} تا {int(cfg['gold'] * hi):,}",
        "dna": f"{int(cfg['dna'] * dlo):,} تا {int(cfg['dna'] * dhi):,}",
        "dust": "{} تا {}".format(*cfg.get("dust", (2, 6))),
        "shards": f"{slo} تا {shi}" if shi > slo else str(slo), "ticket": "1",
        "speedup": su_label,
        "alchemy_t2": "۱–۳", "alchemy_t4": "۱–۳", "alchemy_t6": "۱–۳",
    }
    labels = _side_labels()
    lines = [
        "",
        f"{get_emoji('gift')} <b>سایر جوایز</b> "
        f"(کارت سرعت، کیمیاگری، طلا/دی‌ان‌ای، … — مجموعاً <code>{share * 100:g}٪</code>):",
    ]
    for key, weight in side.items():
        lines.append(
            f"  • {labels.get(key, key)} ({amounts.get(key, '1')}): "
            f"<code>{share * weight / total * 100:.2g}٪</code>"
        )
    return lines


def _alchemy_open(user) -> bool:
    from bot.handlers.private import SECTION_HALL_REQ
    from game.alchemy import ALCHEMY_ENABLED
    from game.buildings import main_hall_level

    return ALCHEMY_ENABLED and main_hall_level(user) >= SECTION_HALL_REQ["blackmarket"]


def _seal_row(summary: dict) -> list | None:
    """«برو سر کوره» under a box result that brought alchemy seals."""
    from bot.loot_text import _ALCHEMY_PRIZE

    prizes = summary.get("prizes") or {}
    got = sum(int(prizes.get(k, 0)) - int(prizes.get("over_" + k, 0)) for k in _ALCHEMY_PRIZE)   # the ones that became gold are not seals
    if not got or not summary.get("seal_ok"):
        return None
    return [btn(f"{got} مُهر گرفتی؛ برو سر کوره", emoji_key="btn_alchemy", style=SHOP, callback_data="menu:blackmarket")]


def _quick_melt_row(context, summary: dict) -> list | None:
    """«🔥 ذوب تجهیزات (N)» under a box result (from lab level 10). The pieces and the ticks live in
    user_data — callback_data is too short for ids. N = pieces ticked by default."""
    from game.equipment import melt_choices

    items = melt_choices(summary["rolls"]) if summary.get("melt_ok") else []
    if not items:
        context.user_data.pop("bc_melt", None)
        return None
    import secrets

    tok = secrets.token_hex(3)   # ties the list to THIS message (a group card can be pressed by anyone)
    context.user_data["bc_melt"] = {"tok": tok, "items": items, "sel": [d["id"] for d in items if d["on"]]}
    if len(items) == 1 and items[0]["on"]:
        # a single box gave one piece: melt it in one tap (a mythic still goes through the list, unticked)
        return [btn(f"ذوب همین تجهیز · {items[0]['dust']:,} خاکه", emoji_key="btn_forge", style=SHOP,
                    callback_data=f"bc_mdo:{tok}")]
    return [btn(f"ذوب تجهیزات ({len(items)})", emoji_key="btn_forge", style=SHOP, callback_data=f"bc_melt:{tok}")]


def _melt_pick_markup(state: dict) -> InlineKeyboardMarkup:
    sel = set(state["sel"])
    rows = []
    for i, d in enumerate(state["items"][:20]):
        mark = "✅" if d["id"] in sel else "⬜"
        lvl = f" +{d['level']}" if d["level"] > 1 else ""
        rows.append([InlineKeyboardButton(
            f"{mark} {d['name']}{lvl} · {constants.EQUIP_RARITY_LABELS.get(d['rarity'], d['rarity'])}",
            callback_data=f"bc_mt:{state['tok']}:{i}")])
    dust = sum(d["dust"] for d in state["items"] if d["id"] in sel)
    rows.append([btn(f"ذوب {len(sel)} تا · {dust:,} خاکه", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"bc_mdo:{state['tok']}")])
    rows.append([back_btn(f"bc_mback:{state['tok']}", "بازگشت")])
    return InlineKeyboardMarkup(rows)


def _quick_melt_sync(tg_user, ids):
    from game.equipment import melt_selected

    user, _ = get_or_create_user(tg_user)
    return melt_selected(user, ids)


async def _melt_restore(query, state: dict, drop_melt: bool) -> None:
    base = state.get("base")
    if not base:
        return
    rows = [[InlineKeyboardButton.de_json(b, query.get_bot()) for b in row] for row in base]
    if drop_melt:
        rows = [row for row in rows if not any(str(b.callback_data or "").startswith(("bc_melt:", "bc_mdo:")) for b in row)]
    try:
        await query.edit_message_reply_markup(InlineKeyboardMarkup(rows))
    except Exception:
        pass


async def biocrate_melt_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«ذوب تجهیزات» tick list under a genetic-box result: bc_melt opens it, bc_mt:i ticks,
    bc_mdo melts the ticked pieces, bc_mback goes back to the result buttons."""
    query = update.callback_query
    state = context.user_data.get("bc_melt")
    parts = query.data.split(":")
    if not state or len(parts) < 2 or parts[1] != state.get("tok"):
        await query.answer("این لیست مال تو نیست یا قبلاً ذوب شده.", show_alert=True)
        return
    data = parts[0]
    if data == "bc_melt":
        markup = query.message.reply_markup if query.message else None
        if markup:
            state["base"] = [[b.to_dict() for b in row] for row in markup.inline_keyboard]
        await query.answer()
    elif data == "bc_mt":
        i = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else -1
        if 0 <= i < len(state["items"]):
            iid = state["items"][i]["id"]
            if iid in state["sel"]:
                state["sel"].remove(iid)
            else:
                state["sel"].append(iid)
        await query.answer()
    elif data == "bc_mback":
        await query.answer()
        await _melt_restore(query, state, drop_melt=False)
        return
    elif data == "bc_mdo":
        if not state["sel"]:
            await query.answer("هیچ تجهیزی تیک نخورده.", show_alert=True)
            return
        if not state.get("base") and query.message and query.message.reply_markup:
            # one-tap melt (single box) — the result buttons are still on the message
            state["base"] = [[b.to_dict() for b in row] for row in query.message.reply_markup.inline_keyboard]
        try:
            res = await run_db(_quick_melt_sync, update.effective_user, list(state["sel"]))
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        context.user_data.pop("bc_melt", None)
        msg = f"🔥 {res['count']} تجهیز ذوب شد ← {res['dust']:,} خاکه‌ی فلز"
        if res.get("shards"):
            msg += f" و {res['shards']} خرده‌ی ستاره"
        if res.get("mythic_skipped"):
            msg += f" ({res['mythic_skipped']} اساطیری به خاطر سقف روزانه موند)"
        await query.answer(msg, show_alert=True)
        await _melt_restore(query, state, drop_melt=True)
        return
    try:
        await query.edit_message_reply_markup(_melt_pick_markup(state))
    except Exception:
        pass


def _biocrate_detail_text(tier: str, cfg: dict | None = None) -> str:
    """Short open screen: cost + one-liner. Odds live in ``_biocrate_help_text``."""
    cfg = cfg or constants.BIOCRATE_TIERS[tier]
    hall_note = ""
    if cfg.get("hall") is not None and cfg["gold"] < cfg.get("full_gold", 0):
        hall_note = (
            f"\n<i>قیمت با سطح تالار مِهر ({cfg['hall']}) — "
            f"لیست کامل: {cfg['full_gold']:,} طلا / {cfg['full_dna']:,} دی‌ان‌ای</i>"
        )
    return "\n".join([
        f"{cfg['label']}",
        "━━━━━━━━━━━━━━━━━━━━",
        f"<blockquote>💰 هزینه طلا: <code>{cfg['gold']:,}</code> {get_emoji('coin')}\n"
        f"🧬 هزینه دی‌ان‌ای: <code>{cfg['dna']:,}</code> {get_emoji('dna')}{hall_note}</blockquote>",
        "",
        "<i>برای دیدن درصدها و جزئیات، دکمهٔ راهنما رو بزن.</i>",
    ])


def _biocrate_help_text(tier: str, cfg: dict | None = None) -> RichHtml:
    """Odds / side-prize breakdown for the genetic box help button."""
    cfg = cfg or constants.BIOCRATE_TIERS[tier]
    cc = cfg["creature_chance"]
    gear_share = cfg.get("equip_chance", 1 - cc)
    weights = cfg["weights"]
    total = sum(weights.values())
    ew = cfg.get("equip_weights", constants.LOOTBOX_RARITY_WEIGHTS)
    et = sum(ew.values())
    gear_rows = [
        [constants.RARITY_LABELS[r], f"{gear_share * w / et * 100:.2g}٪"]
        for r, w in ew.items()
    ]
    creature_rows = [
        [constants.RARITY_LABELS[r], f"{cc * w / total * 100:.2g}٪"]
        for r, w in weights.items()
    ]
    blocks = [
        f"<p>🎒 <b>تجهیزات</b> · مجموعاً <code>{gear_share * 100:g}٪</code></p>",
        html_table(["رده", "شانس"], gear_rows),
        f"<p>🧬 <b>هیولا</b> · مجموعاً <code>{cc * 100:g}٪</code></p>",
        html_table(["رده", "شانس"], creature_rows),
    ]
    side_block = _side_prize_table(cfg)
    if side_block:
        blocks.append(side_block)
    return rich_page(f"📖 <b>راهنمای {cfg['label']}</b>", *blocks)


def _biocrate_detail_keyboard(tier: str, tickets: int = 0) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            btn("باز کردن (۱×)", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"bc_open:{tier}:1"),
            btn("باز کردن (۱۰×)", emoji_key="btn_biocrate", style=SHOP, callback_data=f"bc_open:{tier}:10"),
        ],
        [btn("راهنما · درصدها", emoji_key="btn_report", style=NAV, callback_data=f"bc_help:{tier}")],
        [back_btn("menu:biocrate", "بازگشت به لیست")],
    ])


def _biocrate_help_keyboard(tier: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [back_btn(f"bc_pick:{tier}", "بازگشت به باکس")],
    ])


def _biocrate_ticket_note(tier: str, tickets: int) -> str:
    if tickets <= 0:
        return ""
    return (
        f"\n\n<blockquote>🎟 موجودی بلیط: <code>{tickets:,}</code>\n"
        "در ابتدا بلیط‌ها مصرف می‌شوند و برای باقیمانده طلا و دی‌ان‌ای کسر خواهد شد.</blockquote>"
    )


def _biocrate_detail_sync(tg_user, tier: str):
    from game.lootbox import priced_biocrate_cfg

    user, _ = get_or_create_user(tg_user)
    return priced_biocrate_cfg(user, tier), user.biocrate_tickets


async def biocrate_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.BIOCRATE_TIERS:
        await query.answer("این باکس پیدا نشد.", show_alert=True)
        return
    cfg, tickets = await run_db(_biocrate_detail_sync, update.effective_user, tier)
    await query.answer()
    await safe_edit_message_text(
        query,
        _biocrate_detail_text(tier, cfg) + _biocrate_ticket_note(tier, tickets),
        parse_mode="HTML", reply_markup=_biocrate_detail_keyboard(tier, tickets),
    )


async def biocrate_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.BIOCRATE_TIERS:
        await query.answer("این باکس پیدا نشد.", show_alert=True)
        return
    cfg, _tickets = await run_db(_biocrate_detail_sync, update.effective_user, tier)
    await query.answer()
    await safe_edit_message_text(
        query,
        _biocrate_help_text(tier, cfg),
        parse_mode="HTML",
        reply_markup=_biocrate_help_keyboard(tier),
    )


async def biocrate_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, tier, count = query.data.split(":")
    count = int(count)
    try:
        summary = await run_db(_biocrate_open_sync, update.effective_user, tier, count)
    except GameError as exc:
        from bot.handlers.shop import show_gold_error

        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return

    label = constants.BIOCRATE_TIERS[tier]["label"]
    tickets_left = summary.get("tickets_left", 0)
    keyboard = _biocrate_detail_keyboard(tier, tickets_left)
    if count == 1:
        from bot.loot_text import box_reveal

        result = summary["single"]
        if result["kind"] == "creature":
            photo = get_creature_image_path(result["creature"])
        elif result["kind"] == "equipment":
            photo = get_equipment_image_path(result["item"])
        else:
            from game.media import get_feature_image_path
            photo = get_feature_image_path("biocrate")
        await query.answer("🎟 با بلیط باز شد" if summary.get("from_tickets") else None)
        got = result.get("creature") or result.get("item")
        await live.play(update, context, live.box_open(label, getattr(got, "rarity", None)), key="box")
        text = box_reveal(label, result, pay=summary)
    else:
        await query.answer("🎉 باز شد!")
        text = _bulk_summary_text(label, summary, pay=True)
        photo = composite_lootbox_batch_image(summary["rolls"], label)
        if photo is None:
            from game.media import get_feature_image_path
            photo = get_feature_image_path("biocrate")
    melt_row = _quick_melt_row(context, summary)
    top = [row for row in (_seal_row(summary), melt_row) if row]
    if top:
        keyboard = InlineKeyboardMarkup(top + list(keyboard.inline_keyboard))
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def biocrate_bulk_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    try:
        summary = await run_db(_biocrate_bulk_sync, update.effective_user, tier)
    except GameError as exc:
        from bot.handlers.shop import show_gold_error

        if await show_gold_error(query, exc):
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🎉 باز شد!")
    label = constants.BIOCRATE_TIERS[tier]["label"]
    rows = [
        [btn(f"باز کردن ×{BULK_PAY} دیگر", emoji_key="btn_biocrate", style=SHOP, callback_data=f"bc_bulk:{tier}")],
        [back_btn("menu:biocrate", "لیست باکس‌ها")],
    ]
    melt_row = _quick_melt_row(context, summary)   # «ذوب تجهیزات» here too, not only 1×/10×
    keyboard = InlineKeyboardMarkup([row for row in (_seal_row(summary), melt_row) if row] + rows)
    photo = composite_lootbox_batch_image(summary["rolls"], label)
    if photo is None:
        from game.media import get_feature_image_path
        photo = get_feature_image_path("biocrate")
    await send_screen(
        update, _bulk_summary_text(label, summary),
        photo=photo, parse_mode="HTML", reply_markup=keyboard,
    )


def _can_claim_free_diamond_sync(tg_user, tier: str) -> bool:
    from game.lootbox import can_claim_free_diamond_box

    user, _ = get_or_create_user(tg_user)
    return can_claim_free_diamond_box(user, tier)


def _pity_left_sync(tg_user, tier: str) -> int:
    from game.lootbox import pity_left

    user, _ = get_or_create_user(tg_user)
    return pity_left(user, tier)


def _free_diamond_boxes_sync(tg_user) -> set[str]:
    from game.lootbox import can_claim_free_diamond_box

    user, _ = get_or_create_user(tg_user)
    free = set()
    for t in ("bronze", "silver"):
        if can_claim_free_diamond_box(user, t):
            free.add(t)
    return free


def _diamond_box_list_keyboard(free_tiers: set[str] | None = None) -> InlineKeyboardMarkup:
    free_tiers = free_tiers or set()
    rows = []
    for tier, cfg in constants.DIAMOND_BOX_TIERS.items():
        if tier in free_tiers:
            label = f"{cfg['label']} (رایگان)"
        else:
            label = f"{cfg['label']}"
        rows.append([btn(label, style=SHOP, callback_data=f"dbox_pick:{tier}")])
    rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return InlineKeyboardMarkup(rows)


async def diamond_box_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from game.media import get_feature_image_path

    photo = get_feature_image_path("diamond_box")
    free_tiers = await run_db(_free_diamond_boxes_sync, update.effective_user)
    free_banner = ""
    if free_tiers:
        names = []
        if "bronze" in free_tiers:
            names.append("برنزی")
        if "silver" in free_tiers:
            names.append("نقره‌ای")
        free_banner = f"🎁 <b>باکس هیولا رایگان امروز ({' و '.join(names)}) آماده باز کردن!</b>\n\n"

    lines = [
        f"{get_emoji('diamond_box')} <b>باکس هیولا</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{free_banner}<i>باکس رو انتخاب کن — درصدها توی راهنمای هر باکسه.</i>",
    ]
    await send_screen(
        update,
        "\n".join(lines),
        photo=photo,
        parse_mode="HTML",
        reply_markup=_diamond_box_list_keyboard(free_tiers),
    )


def _diamond_box_cost_line(tier: str, is_free: bool = False) -> str:
    cfg = constants.DIAMOND_BOX_TIERS[tier]
    if tier in ("bronze", "silver"):
        if is_free:
            return (
                f"<blockquote>{get_emoji('diamond')} هزینه: <b>رایگان! 🎁</b> "
                "(۱ بار در روز — آماده باز کردن)</blockquote>"
            )
        return (
            f"<blockquote>{get_emoji('diamond')} هزینه: <code>{cfg['cost_diamonds']:,}</code> الماس "
            "<i>(رایگان امروز مصرف شده)</i></blockquote>"
        )
    return f"<blockquote>{get_emoji('diamond')} هزینه: <code>{cfg['cost_diamonds']:,}</code> الماس</blockquote>"


def _diamond_box_detail_text(tier: str, is_free: bool = False, pity_left: int | None = None) -> str:
    """Short open screen. Odds / pity live in ``_diamond_box_help_text``."""
    cfg = constants.DIAMOND_BOX_TIERS[tier]
    lines = [
        f"{cfg['label']}",
        "━━━━━━━━━━━━━━━━━━━━",
        _diamond_box_cost_line(tier, is_free),
        "",
        "<i>برای دیدن درصدها و تضمین، دکمهٔ راهنما رو بزن.</i>",
    ]
    if pity_left is not None and pity_left <= 1 and cfg.get("pity"):
        target = constants.RARITY_LABELS[cfg["pity"]]
        lines.append(f"\n✨ باکس بعدی حتماً {target} یا بهتره!")
    return "\n".join(lines)


def _diamond_box_help_text(tier: str, pity_left: int | None = None) -> RichHtml:
    cfg = constants.DIAMOND_BOX_TIERS[tier]
    rows = [
        [constants.RARITY_LABELS[rarity], f"{weight:g}٪"]
        for rarity, weight in cfg["weights"].items()
    ]
    caption = f"📖 <b>راهنمای {cfg['label']}</b>"
    footer_parts = ["<p>این باکس همیشه یه هیولای جدید می‌ده — نه تجهیزات.</p>"]
    if cfg.get("pity"):
        target = constants.RARITY_LABELS[cfg["pity"]]
        pity = (
            f"<p>🎯 <b>تضمین:</b> از هر <code>{constants.DIAMOND_BOX_PITY}</code> باکس "
            f"حداقل یکی {target} یا بهتره."
        )
        if pity_left is not None:
            if pity_left <= 1:
                pity += f"<br/>✨ باکس بعدی حتماً {target} یا بهتره!"
            else:
                pity += f"<br/>⏳ حداکثر <code>{pity_left}</code> باکس دیگه تا {target} تضمینی."
        pity += "</p>"
        footer_parts.insert(0, pity)
    return rich_page(caption, html_table(["رده", "شانس"], rows), *footer_parts)


def _diamond_box_detail_keyboard(tier: str, is_free: bool = False) -> InlineKeyboardMarkup:
    if tier in ("bronze", "silver") and is_free:
        open_label = "باز کردن رایگان"
    else:
        open_label = "خرید و باز کردن"
    return InlineKeyboardMarkup(
        [
            [
                btn(open_label, emoji_key="btn_confirm", style=CONFIRM, callback_data=f"dbox_buy:{tier}"),
                btn("بسته‌ی 10+1", emoji_key="btn_diamond_box", style=SHOP, callback_data=f"dbox_bulk:{tier}"),
            ],
            [btn("راهنما · درصدها", emoji_key="btn_report", style=NAV, callback_data=f"dbox_help:{tier}")],
            [back_btn("menu:diamond_box", "بازگشت به لیست")],
        ]
    )


def _diamond_box_help_keyboard(tier: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [back_btn(f"dbox_pick:{tier}", "بازگشت به باکس")],
    ])


async def diamond_box_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.DIAMOND_BOX_TIERS:
        await query.answer("این جعبه دیگه پیدا نشد.", show_alert=True)
        return
    await query.answer()
    is_free = False
    if tier in ("bronze", "silver"):
        is_free = await run_db(_can_claim_free_diamond_sync, update.effective_user, tier)
    left = await run_db(_pity_left_sync, update.effective_user, tier)
    await safe_edit_message_text(
        query, _diamond_box_detail_text(tier, is_free, left), parse_mode="HTML", reply_markup=_diamond_box_detail_keyboard(tier, is_free)
    )


async def diamond_box_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.DIAMOND_BOX_TIERS:
        await query.answer("این جعبه پیدا نشد.", show_alert=True)
        return
    left = await run_db(_pity_left_sync, update.effective_user, tier)
    await query.answer()
    await safe_edit_message_text(
        query,
        _diamond_box_help_text(tier, left),
        parse_mode="HTML",
        reply_markup=_diamond_box_help_keyboard(tier),
    )


def _diamond_box_buy_sync(tg_user, tier, require_free=False):
    user, _ = get_or_create_user(tg_user)
    return open_diamond_box(user, tier, require_free=require_free)


def _diamond_box_bulk_sync(tg_user, tier):
    user, _ = get_or_create_user(tg_user)
    return open_diamond_box_bulk(user, tier)


async def _do_diamond_box_buy(update: Update, context: ContextTypes.DEFAULT_TYPE, tier: str, is_free: bool = False) -> None:
    query = update.callback_query
    try:
        result = await run_db(_diamond_box_buy_sync, update.effective_user, tier, is_free)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return

    creature = result["creature"]
    is_free = result.get("is_free", is_free)
    await query.answer("🎁 باکس رایگان امروز" if is_free else None)
    await live.play(update, context, live.box_open(constants.DIAMOND_BOX_TIERS[tier]["label"], creature.rarity), key="box")
    keyboard = InlineKeyboardMarkup(
        [
            [btn("یکی دیگه باز کن", emoji_key="btn_diamond_box", style=SHOP, callback_data=f"dbox_pick:{tier}")],
            [back_btn("menu:diamond_box")],
        ]
    )
    from bot.loot_text import box_reveal

    photo = get_creature_image_path(creature)
    await send_screen(
        update,
        box_reveal(constants.DIAMOND_BOX_TIERS[tier]["label"], result, free=is_free),
        photo=photo,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def diamond_box_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.DIAMOND_BOX_TIERS:
        await query.answer("این جعبه پیدا نشد.", show_alert=True)
        return
    is_free = False
    if tier in ("bronze", "silver"):
        is_free = await run_db(_can_claim_free_diamond_sync, update.effective_user, tier)
    if is_free:
        return await _do_diamond_box_buy(update, context, tier, is_free=True)

    cfg = constants.DIAMOND_BOX_TIERS[tier]
    cost = cfg["cost_diamonds"]
    await query.answer()
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و باز کردن", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"dbox_do_buy:{tier}"),
            back_btn(f"dbox_pick:{tier}", "انصراف"),
        ],
    ])
    lines = [
        f"{get_emoji('diamond_box')} <b>خرید و باز کردن {cfg['label']}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"<blockquote>💰 هزینه: <code>{cost:,}</code> الماس {get_emoji('diamond')}</blockquote>",
        "",
        "آیا از خرید و باز کردن این جعبه مطمئن هستید؟",
    ]
    await safe_edit_message_text(
        query,
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def diamond_box_do_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.DIAMOND_BOX_TIERS:
        await query.answer("این جعبه پیدا نشد.", show_alert=True)
        return
    await _do_diamond_box_buy(update, context, tier, is_free=False)


async def diamond_box_bulk_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    if tier not in constants.DIAMOND_BOX_TIERS:
        await query.answer("این جعبه پیدا نشد.", show_alert=True)
        return
    cfg = constants.DIAMOND_BOX_TIERS[tier]
    cost = BULK_PAY * cfg["cost_diamonds"]
    await query.answer()
    keyboard = InlineKeyboardMarkup([
        [
            btn("تأیید و خرید", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"dbox_do_bulk:{tier}"),
            back_btn(f"dbox_pick:{tier}", "انصراف"),
        ],
    ])
    lines = [
        f"{get_emoji('diamond_box')} <b>خرید بسته‌ای {cfg['label']}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"<blockquote>📦 تعداد: <code>{BULK_PAY} + ۱ رایگان 🎁</code> (۱۱ جعبه)\n"
        f"💰 مجموع هزینه: <code>{cost:,}</code> الماس {get_emoji('diamond')}</blockquote>",
        "",
        "آیا از خرید بسته‌ای این جعبه مطمئن هستید؟",
    ]
    await safe_edit_message_text(
        query,
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def diamond_box_do_bulk_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    tier = query.data.split(":")[1]
    try:
        summary = await run_db(_diamond_box_bulk_sync, update.effective_user, tier)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🎉 باز شد!")
    label = constants.DIAMOND_BOX_TIERS[tier]["label"]
    keyboard = InlineKeyboardMarkup([
        [btn("باز کردن دوباره", emoji_key="btn_diamond_box", style=SHOP, callback_data=f"dbox_bulk:{tier}")],
        [back_btn("menu:diamond_box", "لیست جعبه‌ها")],
    ])
    photo = composite_lootbox_batch_image(summary["rolls"], label)
    await send_screen(
        update, _bulk_summary_text(label, summary),
        photo=photo, parse_mode="HTML", reply_markup=keyboard,
    )


def register(application) -> None:
    application.add_handler(CommandHandler("biocrate", biocrate_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(biocrate_pick_callback, pattern=r"^bc_pick:"))
    application.add_handler(CallbackQueryHandler(biocrate_help_callback, pattern=r"^bc_help:"))
    application.add_handler(CallbackQueryHandler(biocrate_open_callback, pattern=r"^bc_open:"))
    application.add_handler(CallbackQueryHandler(biocrate_melt_callback, pattern=r"^(bc_melt|bc_mt|bc_mdo|bc_mback):"))
    application.add_handler(CommandHandler("diamondbox", diamond_box_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(diamond_box_pick_callback, pattern=r"^dbox_pick:"))
    application.add_handler(CallbackQueryHandler(diamond_box_help_callback, pattern=r"^dbox_help:"))
    application.add_handler(CallbackQueryHandler(diamond_box_buy_callback, pattern=r"^dbox_buy:"))
    application.add_handler(CallbackQueryHandler(diamond_box_do_buy_callback, pattern=r"^dbox_do_buy:"))
    application.add_handler(CallbackQueryHandler(diamond_box_bulk_callback, pattern=r"^dbox_bulk:"))
    application.add_handler(CallbackQueryHandler(diamond_box_do_bulk_callback, pattern=r"^dbox_do_bulk:"))

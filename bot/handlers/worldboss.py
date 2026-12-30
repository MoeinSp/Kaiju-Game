"""«👹 غول سرگردان» — the private-chat screen for game/worldboss.py.

Screens are kept short on purpose: they may be shown as a photo caption (~1,000 chars)."""

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot import brief
from bot.buttons import BATTLE, NAV, back_btn, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from django.utils import timezone
from game import constants, worldboss
from game.creature import GameError
from game.emoji import get_emoji

_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _fmt(seconds: int) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} ساعت" + (f" و {m} دقیقه" if m else "")
    if m:
        return f"{m} دقیقه"
    return f"{max(1, s)} ثانیه"


def _panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return worldboss.panel_state(user)


def _render(data: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    boss = data["boss"]
    short = brief.on()
    lines = ["👹 <b>غول سرگردان</b>"] + ([] if short else [_DIV])
    if note:
        lines = [note, ""] + lines
    rows = []
    if boss is None:
        if not short:
            lines.append(f"هر روز ساعت {data['times']} یه غول برای کل سرور ظاهر می‌شه و "
                         f"{worldboss.DURATION_MINUTES} دقیقه می‌مونه. "
                         f"هر نفر {worldboss.HITS_PER_PLAYER} ضربه داره؛ هر چی سرور بیشتر از جونش بزنه، جعبه‌ی بهتری به همه می‌رسه.\n")
        nxt = data["next_spawn_at"]
        if nxt is not None and nxt > timezone.now():
            local = timezone.localtime(nxt)
            day = "امروز" if local.date() == timezone.localdate() else "فردا"
            left = int((nxt - timezone.now()).total_seconds())
            lines.append(f"⏳ غول بعدی: <b>{day} ساعت {local:%H:%M}</b> ({_fmt(left)} دیگه)")
        last = data.get("last")
        if last:
            how = "از پا دراومد 🏆" if last["status"] == "dead" else "فرار کرد 💨"
            if not short:
                lines.append(f"📜 آخرین غول: {last['name']} — {how} ({last['fighters']} مبارز)")
        if short:
            lines.append(f"هر نفر <code>{worldboss.HITS_PER_PLAYER}</code> ضربه، جایزه برای همه!")
    else:
        pct = round(100 * boss.current_hp / max(1, boss.max_hp))
        # the exact numbers in groups too, never a bare percent (owner 2026-12-30); their own line, so a phone doesn't break them
        hp = [f"❤️ {constants.render_bar(boss.current_hp, boss.max_hp, width=10)} <code>{pct}٪</code>",
              f"جون: <code>{boss.current_hp:,}</code> از <code>{boss.max_hp:,}</code>"]
        lines += [
            f"<b>{boss.name}</b> · {constants.element_label(boss.element)}",
            *hp,
            f"⏳ <b>{_fmt(data['seconds_left'])}</b> مونده · 👥 <code>{data['fighters']}</code>",
            f"🗡 ضربه‌های تو: <code>{data['hits_left']}/{worldboss.HITS_PER_PLAYER}</code> · آسیبت: <code>{data['my_damage']:,}</code>",
            f"{get_emoji('energy')} هر ضربه <code>{worldboss.ENERGY_COST}</code> انرژی (داری <code>{data['energy']}</code>)",
        ] if short else [
            f"<b>{boss.name}</b> — {constants.element_label(boss.element)}",
            *hp,
            f"⏳ <b>{_fmt(data['seconds_left'])}</b> مونده · 👥 {data['fighters']} مبارز",
            "",
            f"🗡 ضربه‌های تو: <code>{data['hits_left']}/{worldboss.HITS_PER_PLAYER}</code> · آسیب تو: <code>{data['my_damage']:,}</code>",
            f"{get_emoji('energy')} انرژی: <code>{data['energy']}/{data['max_energy']}</code> (هر ضربه {worldboss.ENERGY_COST})",
        ]
        if data["advantage"]:
            lines.append("✅ برتری با تو: +۲۰٪ آسیب")
        if data["top"] and short:
            lines.append("🏅 " + " · ".join(f"{r['rank']}. {r['name']}" for r in data["top"][:3]))
        elif data["top"]:
            lines.append("")
            lines.append("🏅 <b>بیشترین آسیب:</b>")
            for r in data["top"]:
                lines.append(f"{r['rank']}. {r['name']} — <code>{r['damage']:,}</code>")
        from bot.handlers.serums import moment_btn, moment_lines

        if data.get("serum") and data["hits_left"] > 0:
            lines += [""] + moment_lines(data["serum"])
        if data["hits_left"] > 0 and data["has_creature"]:
            rows.append([btn("ضربه بزن", emoji_key="btn_attack", style=BATTLE, callback_data="wboss:hit")])
            sbtn = moment_btn(data.get("serum"), "wboss:srm")
            if sbtn:
                rows.append([sbtn])
    if data.get("unopened"):
        lines += ["", f"🎁 <b>{data['unopened']}</b> جعبه‌ی جایزه‌ی باز نشده داری!"]
        rows.append([btn(f"جعبه‌ها ({data['unopened']})", emoji_key="btn_chest_open", style=BATTLE,
                         callback_data="wboss:open:all")])
    rows.append([btn("بروزرسانی", emoji_key="btn_recheck", style=NAV, callback_data="wboss:home")]
                + ([brief.help_button("boss")] if short else []))
    if not brief.on():   # nothing stands behind a card opened by a group word
        rows.append([back_btn("menu:hub_battle", "بازگشت به نبرد")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def worldboss_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    data = await run_db(_panel_sync, update.effective_user)
    text, keyboard = _render(data)
    from game.media import get_feature_image_path

    await send_screen(update, text, photo=get_feature_image_path("worldboss"), parse_mode="HTML", reply_markup=keyboard)


async def worldboss_home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = await run_db(_panel_sync, update.effective_user)
    await query.answer()
    text, keyboard = _render(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _hit_sync(tg_user):
    from game.daily import check_missions, record_action

    user, _ = get_or_create_user(tg_user)
    res = worldboss.hit(user)
    record_action(user, "worldboss_hit")  # festival coins (and any future mission)
    check_missions(user, "worldboss_hit")
    note = (f"🗡 <b>{res['damage']:,}</b> آسیب زدی"
            + (" (با برتری عنصری)" if res["advantage"] else "")
            + f" · {get_emoji('coin')} <code>+{res['coins']:,}</code> · {get_emoji('dna')} <code>+{res['dna']:,}</code>")
    if res["killed"]:
        note += "\n🏆 <b>ضربه‌ی آخر مال تو بود! غول از پا دراومد.</b> جایزه‌ها تا چند دقیقه‌ی دیگه می‌رسه."
    return note, worldboss.panel_state(user)


async def worldboss_hit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        note, data = await run_db(_hit_sync, update.effective_user)
    except GameError as exc:
        from bot.handlers.energy import show_energy_error

        if not await show_energy_error(query, exc):
            await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    from bot import live

    await live.play(update, context, ["🏃 <b>کایجوت داره می‌دوه سمت غول…</b>", "💥 <b>خورد!</b>\nزمین لرزید و غول یه نعره زد!"], key="boss")
    text, keyboard = _render(data, note)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _serum_sync(tg_user):
    from game import serums

    user, _ = get_or_create_user(tg_user)
    m = serums.toggle(user, "slayer")
    return m, worldboss.panel_state(user)


async def worldboss_serum_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«استفاده از سرم غول‌کش»: choose it for the next hit, or put it back."""
    from bot.handlers.serums import moment_toast

    query = update.callback_query
    try:
        m, data = await run_db(_serum_sync, update.effective_user)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(moment_toast(m, "slayer"))
    text, keyboard = _render(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _open_sync(tg_user, ref):
    from game import reward_chests

    user, _ = get_or_create_user(tg_user)
    results = reward_chests.open_all(user, "worldboss", None if ref == "all" else int(ref))
    return results, worldboss.panel_state(user)


async def _refresh_after_open(update: Update, context: ContextTypes.DEFAULT_TYPE, from_backpack: bool) -> None:
    """Redraw the screen that offered the boxes, from the database, so a stale «N باز نشده» goes away."""
    query = update.callback_query
    if from_backpack:
        from bot.handlers.serums import backpack

        await backpack(update, context)
        return
    data = await run_db(_panel_sync, update.effective_user)
    text, keyboard = _render(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def worldboss_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«باز کردن جعبه‌ها» — from the end-of-fight message or the boss screen."""
    query = update.callback_query
    ref = query.data.split(":")[2]
    from_backpack = query.data.endswith(":bp")   # «جعبه‌های غول» in «انبار» → back to «انبار»
    try:
        results, data = await run_db(_open_sync, update.effective_user, ref)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        # The caption is a snapshot. Opening the same boxes from the mini app (or an older
        # message) leaves this one saying «۲ جعبه باز نشده» — and a second tap only raised
        # the error, so the lie stayed on screen. Re-read and redraw.
        await _refresh_after_open(update, context, from_backpack)
        return
    await query.answer("🎁 باز شد!")
    from bot.loot_text import chests_text

    if from_backpack:
        from telegram import InlineKeyboardMarkup

        from bot.buttons import back_btn

        await safe_edit_message_text(query, chests_text(results), parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup([[back_btn("bp:home", "انبار")]]))
        return
    text, keyboard = _render(data, chests_text(results))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def worldboss_spawn_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Puts the boss up on its fixed minute and DMs recently-active players."""
    import logging

    try:
        boss = await run_db(worldboss.spawn_due)
    except Exception:  # noqa: BLE001 — the 5-minute tick spawns it as a fallback
        logging.getLogger(__name__).exception("world boss spawn failed")
        return
    if boss is None:
        return
    try:
        pending = await run_db(worldboss.spawn_announce, boss)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("world boss announce build failed")
        return
    if not pending:
        return
    try:
        from bot.handlers.notify import _deliver

        await _deliver(context, pending)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("world boss announce send failed")


def register(application) -> None:
    if application.job_queue:
        application.job_queue.run_repeating(worldboss_spawn_job, interval=20, first=25, name="worldboss_spawn")
    application.add_handler(CallbackQueryHandler(worldboss_open_callback, pattern=r"^wboss:open:(all|\d+)(?::bp)?$"))
    application.add_handler(CommandHandler("boss", worldboss_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(worldboss_home_callback, pattern=r"^wboss:home$"))
    application.add_handler(CallbackQueryHandler(worldboss_hit_callback, pattern=r"^wboss:hit$"))
    application.add_handler(CallbackQueryHandler(worldboss_serum_callback, pattern=r"^wboss:srm$"))

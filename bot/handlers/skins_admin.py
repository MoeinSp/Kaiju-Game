"""Admin «اسکین‌های انحصاری»: the sale (game/skin_sales.py, game/skin_wheel.py) and the skin
at the end of every season pass (game/battlepass.py)."""
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.buttons import ADMIN, CONFIRM, DANGER, PRIMARY, btn
from bot.utils import alert_text, run_db, safe_edit_message_text
from game import battlepass, skin_sales, skin_wheel, skins
from game.creature import GameError

_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _panel_sync(action: str | None = None) -> tuple[str, bool]:
    if action:
        skin_sales.set_open(action == "on")
    st, copies, gifts = skin_sales.state(), skin_sales.sold(), skin_sales.from_pass()
    spins = skin_wheel.report()
    sold = {k: n - gifts.get(k, 0) for k, n in copies.items()}
    lines = ["🎭 <b>اسکین‌های انحصاری</b>", _DIV,
             "وضعیت فروش: " + ("✅ <b>باز</b>" if st["on"] else "⛔️ <b>بسته</b>"),
             f"💳 فقط با گردونه: چرخش <b>{skin_wheel.PRICES[0]:,}</b> تا <b>{skin_wheel.PRICES[-1]:,}</b> الماس",
             f"🛒 داده‌شده در کل: <b>{sum(sold.values()):,}</b> (پاس و خرید قدیمی: <b>{max(0, sum(sold.values()) - spins['done']):,}</b>، گردونه: <b>{spins['done']:,}</b>)",
             f"🌀 گردونه: <b>{spins['players']:,}</b> نفر، <b>{spins['diamonds']:,}</b> الماس چرخش (قبلاً <b>{spins['paid']:,}</b> تومان)، <b>{spins['n'] - spins['done']:,}</b> نیمه‌کاره"]
    if gifts:
        lines.append(f"🎟 داده‌شده از پاس: <b>{sum(gifts.values()):,}</b>")
    if st["on"]:
        lines += [_DIV, "🆕 <b>این هفته:</b>"]
        for key in st["fresh"]:
            lines.append(f"• {_name(key)} — {sold.get(key, 0):,} نفر گرفتن")
        lines.append(f"عرضه‌شده: <code>{len(st['released'])}/{len(skin_sales.ORDER)}</code>")
        if st["next_in"] is not None:
            lines.append(f"⏳ 3 اسکین بعدی: {st['next_in'] // 86400} روز و {st['next_in'] % 86400 // 3600} ساعت دیگه")
    elif st["start"] is None:
        lines += [_DIV, "<i>با باز کردن فروش، 3 اسکین اول عرضه می‌شه و هر هفته 3 تا اضافه می‌شه.</i>"]
    else:
        lines += [_DIV, "<i>تقویم عرضه از قبل شروع شده و با باز کردن ادامه پیدا می‌کنه.</i>"]
    return "\n".join(lines), st["on"]


def _kb(on: bool) -> InlineKeyboardMarkup:
    switch = (btn("بستن فروش", emoji_key="btn_cancel", style=DANGER, callback_data="skadm:off") if on
              else btn("باز کردن فروش", emoji_key="btn_confirm", style=CONFIRM, callback_data="skadm:on"))
    return InlineKeyboardMarkup([
        [switch],
        [btn("اسکین پایان پاس", emoji_key="btn_battlepass", style=PRIMARY, callback_data="skadm:pass")],
        [btn("بازگشت", emoji_key="btn_back", style=ADMIN, callback_data="menu:admin")],
    ])


def _name(key: str) -> str:
    slug = skin_sales.slug_of(key)
    return f"{skins.EXCLUSIVES[slug]} ({skins.NAMES[slug]})"


def _month(key: str) -> str:
    return f"{battlepass.SHAMSI_MONTH_NAMES[int(key[8:10])]} {key[3:7]}"


def _seasons(cfg: dict) -> list[str]:
    """The seasons the owner may set: the running one (once the rule is on) and the next with a skin."""
    now = battlepass.season_key()
    nxt = max(battlepass.next_season_key(), cfg["pass_timed_from"])
    return [k for k in (now, nxt) if battlepass.is_timed(k, cfg)]


# ── the pass's skin ──────────────────────────────────────────────────────────
def _pass_sync(parts: list[str]) -> tuple[str, InlineKeyboardMarkup]:
    """skadm:pass · who · slot:<season> (list) · set:<season>:<index in PASS_ORDER>"""
    cfg = battlepass._config()
    act = parts[0]
    if act == "who":
        order = list(battlepass.SKIN_FOR)
        battlepass.set_skin_for(order[(order.index(cfg["pass_skin_for"]) + 1) % len(order)])
    elif act in ("slot", "set"):
        season = parts[1]
        if season not in _seasons(cfg):
            raise GameError("این ماه دیگه قابل تنظیم نیست.")
        if act == "slot":
            return _slot_view(season, battlepass.season_skin(season, cfg))
        battlepass.set_season_skin(season, skin_sales.key_of(skin_sales.PASS_ORDER[int(parts[2])]))
    return _pass_view()


def _pass_view() -> tuple[str, InlineKeyboardMarkup]:
    cfg = battlepass._config()
    lines = ["🎟 <b>اسکین پایان پاس</b>", _DIV,
             f"هر کی پاس رو کامل کنه، از روز {battlepass.OPEN_DAYS} ماه اسکین همون ماه رو می‌گیره. این اسکین‌ها هیچ‌وقت فروخته نمی‌شن.",
             f"👥 برای: <b>{battlepass.SKIN_FOR[cfg['pass_skin_for']]}</b>"]
    if not battlepass.is_timed(battlepass.season_key(), cfg):
        lines.append(f"⏳ از پاس <b>{_month(cfg['pass_timed_from'])}</b> شروع می‌شه؛ پاس فعلی عوض نمی‌شه.")
    rows = []
    for season in _seasons(cfg):
        lines += ["", f"📅 <b>{_month(season)}</b>: {_name(battlepass.season_skin(season, cfg))}"]
        rows.append([btn(f"تغییر اسکین {_month(season)}", emoji_key="btn_settings", style=ADMIN, callback_data=f"skadm:slot:{season}")])
    rows.append([btn(f"برای: {battlepass.SKIN_FOR[cfg['pass_skin_for']]} (بزن عوض شه)", emoji_key="btn_confirm", style=ADMIN, callback_data="skadm:who")])
    rows.append([btn("بازگشت", emoji_key="btn_back", style=ADMIN, callback_data="admin_menu:skin_sale")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _slot_view(season: str, key: str) -> tuple[str, InlineKeyboardMarkup]:
    text = f"🎟 <b>اسکین پاس {_month(season)}</b>\n{_DIV}\nالان: <b>{_name(key)}</b>\n\nاسکین جایگزین رو انتخاب کن:"
    rows = [[btn(_name(skin_sales.key_of(s)), emoji_key="btn_skin", callback_data=f"skadm:set:{season}:{i}")]
            for i, s in enumerate(skin_sales.PASS_ORDER) if skin_sales.key_of(s) != key]
    rows.append([btn("بازگشت", emoji_key="btn_back", style=ADMIN, callback_data="skadm:pass")])
    return text, InlineKeyboardMarkup(rows)


async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.owner import _is_admin

    query = update.callback_query
    if not _is_admin(update):
        await query.answer("⛔ فقط برای سازنده.", show_alert=True)
        return
    parts = (query.data or "").split(":")[1:] if (query.data or "").startswith("skadm:") else []
    if parts and parts[0] not in ("on", "off"):
        try:
            text, kb = await run_db(_pass_sync, parts)
        except (GameError, IndexError, ValueError) as exc:
            await query.answer(alert_text(exc) if isinstance(exc, GameError) else "این دکمه قدیمیه.", show_alert=True)
            return
        await query.answer("ذخیره شد" if parts[0] in ("who", "set") else None)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)
        return
    action = parts[0] if parts else None
    text, on = await run_db(_panel_sync, action)
    if action:
        await query.answer("فروش باز شد" if on else "فروش بسته شد")
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=_kb(on))


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(
        panel, pattern=r"^skadm:(on|off|pass|who|slot:sh_\d{4}_\d\d|set:sh_\d{4}_\d\d:\d)$"))

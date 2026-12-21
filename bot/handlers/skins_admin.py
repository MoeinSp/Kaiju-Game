"""Admin «اسکین‌های انحصاری»: the real-money sale (game/skin_sales.py) and the three skins at the end
of every season pass (game/battlepass.py)."""
import random

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.buttons import ADMIN, CONFIRM, DANGER, PRIMARY, btn
from bot.utils import alert_text, run_db, safe_edit_message_text
from game import battlepass, skin_sales, skins
from game.creature import GameError

_DIV = "━━━━━━━━━━━━━━━━━━━━"
_SLUGS = sorted(skin_sales.ORDER, key=lambda s: skins.NAMES[s])


def _panel_sync(action: str | None = None) -> tuple[str, bool]:
    if action:
        skin_sales.set_open(action == "on")
    st, copies, gifts = skin_sales.state(), skin_sales.sold(), skin_sales.from_pass()
    sold = {k: n - gifts.get(k, 0) for k, n in copies.items()}
    lines = ["🎭 <b>اسکین‌های انحصاری</b>", _DIV,
             "وضعیت فروش: " + ("✅ <b>باز</b>" if st["on"] else "⛔️ <b>بسته</b>"),
             f"💳 قیمت: <b>{skin_sales.PRICE:,}</b> تومان",
             f"🛒 فروش کل: <b>{sum(sold.values()):,}</b>"]
    if gifts:
        lines.append(f"🎟 داده‌شده از پاس: <b>{sum(gifts.values()):,}</b>")
    if st["on"]:
        lines += [_DIV, "🆕 <b>این هفته:</b>"]
        for key in st["fresh"]:
            lines.append(f"• {_name(key)} — {sold.get(key, 0):,} فروش")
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
        [btn("اسکین‌های پایان پاس", emoji_key="btn_battlepass", style=PRIMARY, callback_data="skadm:pass")],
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


# ── the pass's skins ─────────────────────────────────────────────────────────
def _pass_sync(parts: list[str]) -> tuple[str, InlineKeyboardMarkup]:
    """skadm:pass · who:<key> · draw:<season> · slot:<season>:<n> (list) · set:<season>:<n>:<index>"""
    cfg = battlepass._config()
    act = parts[0]
    if act == "who":
        order = list(battlepass.SKIN_FOR)
        battlepass.set_skin_for(order[(order.index(cfg["pass_skin_for"]) + 1) % len(order)])
    elif act in ("draw", "slot", "set"):
        season = parts[1]
        if season not in _seasons(cfg):
            raise GameError("این ماه دیگه قابل تنظیم نیست.")
        keys = battlepass.season_skins(season, cfg)
        if act == "draw":
            battlepass.set_season_skins(season, [skin_sales.key_of(s) for s in random.sample(_SLUGS, battlepass.SKIN_CHOICES)])
        elif act == "slot":
            return _slot_view(season, int(parts[2]), keys)
        else:
            keys[int(parts[2])] = skin_sales.key_of(_SLUGS[int(parts[3])])
            battlepass.set_season_skins(season, keys)
    return _pass_view()


def _pass_view() -> tuple[str, InlineKeyboardMarkup]:
    cfg = battlepass._config()
    lines = ["🎟 <b>اسکین‌های پایان پاس</b>", _DIV,
             f"هر کی پاس رو کامل کنه، از روز {battlepass.OPEN_DAYS} ماه یکی از 3 اسکین اون ماه رو انتخاب می‌کنه.",
             f"👥 برای: <b>{battlepass.SKIN_FOR[cfg['pass_skin_for']]}</b>"]
    if not battlepass.is_timed(battlepass.season_key(), cfg):
        lines.append(f"⏳ از پاس <b>{_month(cfg['pass_timed_from'])}</b> شروع می‌شه؛ پاس فعلی عوض نمی‌شه.")
    rows = []
    for season in _seasons(cfg):
        own = season in (cfg["pass_skins"] or {})
        lines += ["", f"📅 <b>{_month(season)}</b> · " + ("انتخاب خودت" if own else "انتخاب شانسی ربات")]
        for n, key in enumerate(battlepass.season_skins(season, cfg)):
            lines.append(f"{n + 1}. {_name(key)}")
            rows.append([btn(f"تغییر {n + 1} · {_month(season)}: {skins.NAMES[skin_sales.slug_of(key)]}", emoji_key="btn_settings",
                             style=ADMIN, callback_data=f"skadm:slot:{season}:{n}")])
        rows.append([btn(f"قرعه‌ی دوباره برای {_month(season)}", emoji_key="btn_wheel", style=PRIMARY, callback_data=f"skadm:draw:{season}")])
    rows.append([btn(f"برای: {battlepass.SKIN_FOR[cfg['pass_skin_for']]} (بزن عوض شه)", emoji_key="btn_confirm", style=ADMIN, callback_data="skadm:who")])
    rows.append([btn("بازگشت", emoji_key="btn_back", style=ADMIN, callback_data="admin_menu:skin_sale")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _slot_view(season: str, slot: int, keys: list[str]) -> tuple[str, InlineKeyboardMarkup]:
    text = (f"🎟 <b>اسکین {slot + 1} · {_month(season)}</b>\n{_DIV}\nالان: <b>{_name(keys[slot])}</b>\n\n"
            "هیولای جایگزین رو انتخاب کن:")
    # the other two of the month are left out: the three must differ
    free = [(i, s) for i, s in enumerate(_SLUGS) if skin_sales.key_of(s) not in keys]
    cells = [btn(skins.NAMES[s], callback_data=f"skadm:set:{season}:{slot}:{i}") for i, s in free]
    rows = [cells[i:i + 3] for i in range(0, len(cells), 3)]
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
        await query.answer("ذخیره شد" if parts[0] in ("who", "draw", "set") else None)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)
        return
    action = parts[0] if parts else None
    text, on = await run_db(_panel_sync, action)
    if action:
        await query.answer("فروش باز شد" if on else "فروش بسته شد")
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=_kb(on))


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(
        panel, pattern=r"^skadm:(on|off|pass|who|draw:sh_\d{4}_\d\d|slot:sh_\d{4}_\d\d:[0-2]|set:sh_\d{4}_\d\d:[0-2]:\d+)$"))

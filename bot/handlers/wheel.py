"""«گردونه‌ی شانس»: the daily wheel and the golden one for gold subscribers (game/wheel.py)."""
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, SHOP, back_btn, btn
from bot.utils import alert_text, mission_reward_text, run_db, send_screen
from game import wheel
from game.creature import GameError
from game.emoji import get_emoji

_KIND_EMOJI_KEY = {
    "coins": "coin", "dna": "dna", "diamonds": "diamond", "speedup": "speedup",
    "creature": "creature", "equipment": "equipment", "jackpot": "wheel",
}


def _view_sync(tg_user, which: str | None = None) -> tuple[dict, dict | None]:
    user, _ = get_or_create_user(tg_user)
    prize = wheel.spin(user, which) if which else None
    return wheel.view(user), prize


def _odds(slices: list[dict]) -> str:
    rows = [f"{s['label']} · {s['pct']:g}%" for s in sorted(slices, key=lambda s: -s["pct"]) if s["pct"]]
    return "<blockquote expandable>" + "\n".join(rows) + "</blockquote>"


def _render(v: dict, prize: dict | None) -> tuple[str, InlineKeyboardMarkup]:
    daily, gold = v["daily"], v["gold"]
    lines = [f"{get_emoji('wheel')} <b>گردونه‌ی شانس</b>", ""]
    if prize:
        emoji = get_emoji(_KIND_EMOJI_KEY.get(prize["kind"], "gift"))
        lines += [f"<b>{wheel.NAMES[prize['wheel']]}" + (" · چرخش بزرگ" if prize["big_spin"] else "") + ":</b>",
                  f"<tg-spoiler>{emoji} {prize['label']}</tg-spoiler>"]
        lines += [f"{get_emoji('mission')} مأموریت «{m['label']}» تکمیل شد! {mission_reward_text(m)}" for m in prize["missions"]]
        lines += ["", "━━━━━━━━━━━━━━━━━━━━", ""]
    if daily["big"]:
        lines.append("🔥 <b>امروز چرخش بزرگه!</b> جایزه‌های کوچیک از گردونه حذف شدن.")
    else:
        lines.append(f"🔥 روزهای پشت‌سرهم: <code>{daily['streak']}/{daily['streak_need']}</code>")
        lines.append("<i>روز هفتم چرخش بزرگه: فقط جایزه‌های درشت.</i>")
    if v["newcomer_days"]:
        lines.append(f"🎁 هدیه‌ی تازه‌وارد: الماس‌های گردونه تا <code>{v['newcomer_days']}</code> روز دیگه بیشتره.")
    lines += ["", f"<b>{wheel.NAMES['daily']}</b>" + ("" if daily["available"] else " · امروز چرخوندی"), _odds(daily["slices"]),
              "", f"👑 <b>{wheel.NAMES['gold']}</b>" + (" · فقط اشتراک طلایی" if not gold["member"] else "" if gold["available"] else " · امروز چرخوندی"),
              _odds(gold["slices"])]
    rows = []
    if daily["available"]:
        rows.append([btn("چرخوندن گردونه‌ی روزانه", emoji_key="btn_wheel", style=CONFIRM, callback_data="wheel:spin:daily")])
    if gold["available"]:
        rows.append([btn("چرخوندن گردونه‌ی طلایی", emoji_key="btn_sub_gold", style=CONFIRM, callback_data="wheel:spin:gold")])
    elif not gold["member"]:
        rows.append([btn("باز کردن گردونه‌ی طلایی (اشتراک طلایی)", emoji_key="btn_sub_gold", style=SHOP, callback_data="sub_pick:gold")])
    rows.append([back_btn("menu:hub_city", "بازگشت به شهر")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def _show(update: Update, v: dict, prize: dict | None = None) -> None:
    from game.media import get_feature_image_path

    text, keyboard = _render(v, prize)
    await send_screen(update, text, photo=get_feature_image_path("wheel"), parse_mode="HTML", reply_markup=keyboard)


async def wheel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    v, _ = await run_db(_view_sync, update.effective_user)
    await _show(update, v)


async def wheel_spin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        v, prize = await run_db(_view_sync, update.effective_user, query.data.split(":")[2])
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await _show(update, v, prize)


def register(application) -> None:
    application.add_handler(CommandHandler("wheel", wheel_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(wheel_spin, pattern=r"^wheel:spin:(daily|gold)$"))

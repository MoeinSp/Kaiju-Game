"""«گردونه‌ی شانس»: the daily wheel and the golden one for gold subscribers (game/wheel.py)."""
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot import live
from bot.buttons import CONFIRM, SHOP, back_btn, btn
from bot.utils import alert_text, mission_reward_text, run_db, send_screen
from game import wheel
from game.creature import GameError
from game.emoji import get_emoji

_KIND_EMOJI_KEY = {
    "coins": "coin", "dna": "dna", "diamonds": "diamond", "speedup": "speedup",
    "creature": "creature", "food": "feed", "equipment": "equipment", "jackpot": "wheel",
}


def _view_sync(tg_user, which: str | None = None) -> tuple[dict, dict | None, bool]:
    """(the wheels, the prize of this spin, does the player's app draw widgets)"""
    from bot.widgets import supported

    user, _ = get_or_create_user(tg_user)
    prize = wheel.spin(user, which) if which else None
    return wheel.view(user), prize, supported(user)


def _prizes(slices: list[dict]) -> str:
    """What is on the wheel, the big ones first; never how likely each is (owner 2026-12-24)."""
    rows = [f"{get_emoji(_KIND_EMOJI_KEY.get(s['kind'], 'gift'))} {s['label']}" for s in sorted(slices, key=lambda s: not s.get("big")) if not s["off"]]
    return "\n".join(" · ".join(rows[i:i + 2]) for i in range(0, len(rows), 2))


def _render(v: dict, prize: dict | None) -> tuple[str, InlineKeyboardMarkup]:
    daily, gold = v["daily"], v["gold"]
    lines = [f"{get_emoji('wheel')} <b>گردونه‌ی شانس</b>", ""]
    if prize:
        emoji = get_emoji(_KIND_EMOJI_KEY.get(prize["kind"], "gift"))
        lines += [f"<b>{wheel.NAMES[prize['wheel']]}" + (" · چرخش بزرگ" if prize["big_spin"] else "") + ":</b>",
                  f"🎉 {emoji} <b>{prize['label']}</b>"]
        lines += [f"{get_emoji('mission')} مأموریت «{m['label']}» تکمیل شد! {mission_reward_text(m)}" for m in prize["missions"]]
        lines += ["", "━━━━━━━━━━━━━━━━━━━━", ""]
    if daily["big"]:
        lines.append("🔥 <b>امروز چرخش بزرگه!</b> جایزه‌های کوچیک از گردونه حذف شدن.")
    else:
        lines.append(f"🔥 روزهای پشت‌سرهم: <code>{daily['streak']}/{daily['streak_need']}</code>")
        lines.append("<i>روز هفتم چرخش بزرگه: فقط جایزه‌های درشت.</i>")
    if v["newcomer_days"]:
        lines.append(f"🎁 هدیه‌ی تازه‌وارد: الماس‌های گردونه تا <code>{v['newcomer_days']}</code> روز دیگه بیشتره.")
    lines += ["", f"<b>{wheel.NAMES['daily']}</b>" + ("" if daily["available"] else " · امروز چرخوندی"), _prizes(daily["slices"])]
    if not v["gold_hidden"]:
        lines += ["", f"👑 <b>{wheel.NAMES['gold']}</b>" + (" · فقط اشتراک طلایی" if not gold["member"] else "" if gold["available"] else " · امروز چرخوندی"),
                  _prizes(gold["slices"])]
    rows = []
    if daily["available"]:
        rows.append([btn("چرخوندن گردونه‌ی روزانه", emoji_key="btn_wheel", style=CONFIRM, callback_data="wheel:spin:daily")])
    if gold["available"]:
        rows.append([btn("چرخوندن گردونه‌ی طلایی", emoji_key="btn_sub_gold", style=CONFIRM, callback_data="wheel:spin:gold")])
    elif not gold["member"] and not v["gold_hidden"]:
        rows.append([btn("باز کردن گردونه‌ی طلایی (اشتراک طلایی)", emoji_key="btn_sub_gold", style=SHOP, callback_data="sub_pick:gold")])
    rows.append([back_btn("menu:hub_city", "بازگشت به شهر")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def _show(update: Update, v: dict, prize: dict | None = None) -> None:
    from game.media import get_feature_image_path

    text, keyboard = _render(v, prize)
    await send_screen(update, text, photo=get_feature_image_path("wheel"), parse_mode="HTML", reply_markup=keyboard)


async def wheel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    v, _, _ = await run_db(_view_sync, update.effective_user)
    await _show(update, v)


async def wheel_spin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        v, prize, widgets_ok = await run_db(_view_sync, update.effective_user, query.data.split(":")[2])
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    on = [s for s in v[prize["wheel"]]["slices"] if not s["off"]]
    if widgets_ok and live.possible(update) and not await live.off(update, "wheel") and prize["label"] in [s["label"] for s in on]:
        from bot import widgets

        text, keyboard = _render(v, prize)
        if await widgets.spin(update, context, on, [s["label"] for s in on].index(prize["label"]), prize, text, keyboard):
            return
    labels = [s["label"] for s in on]
    # v is the wheel AFTER the spin (its amounts are the same, its «off» slices may not be): find the prize by name
    if prize["label"] not in labels:
        labels.append(prize["label"])
    await live.play(update, context, live.wheel(labels, labels.index(prize["label"])), fx="wheel")
    if prize["big"] and live.possible(update):
        from bot.handlers.first_fight import burst
        from game.media import get_feature_image_path

        await burst(update, *_with_photo(_render(v, prize), get_feature_image_path("wheel")))
        return
    await _show(update, v, prize)


def _with_photo(card, photo):
    return card[0], photo, card[1]


def register(application) -> None:
    application.add_handler(CommandHandler("wheel", wheel_cmd, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(wheel_spin, pattern=r"^wheel:spin:(daily|gold)$"))

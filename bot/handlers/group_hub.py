"""«پایگاه» / «آزمایشگاه» / «کایجو» in a group: the ten things people do most, on one card (owner 2026-12-30).

Everything opens in place, on the same message: the group gets one card, not one per section. While a
section stands on that message every keyboard gets a «منوی پایگاه» row (bot/gates.py keeps which
messages are hubs; bot/utils.py adds the row), so the way back is never lost."""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import get_active_creature, get_or_create_user, lab_display
from bot import gates
from bot.buttons import BATTLE, BUILD, NAV, SHOP, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from game import constants
from game.creature import GameError
from game.emoji import get_emoji

# key → (label, icon, colour); two in a row, in this order
BUTTONS = {
    "creature": ("هیولای من", "btn_creature", NAV), "upgrade": ("ارتقا و غذا", "btn_upgrade", NAV),
    "hunt": ("شکار", "btn_hunt", BATTLE), "arena": ("آرنا", "btn_arena", BATTLE),
    "mine": ("معدن‌ها و برداشت", "btn_buildings", BUILD), "bank": ("بانک", "btn_bld_trade_hall", BUILD),
    "box": ("باکس‌ها", "btn_biocrate", SHOP), "mission": ("مأموریت‌ها", "btn_missions", NAV),
    "today": ("پاداش امروز", "btn_today", SHOP), "alliance": ("اتحاد", "btn_alliance", NAV),
}
_CARDS = ("creature", "upgrade", "hunt", "arena", "mine", "box")   # drawn by group_words._render


def _claim_sync(tg_user, chat) -> tuple[dict, str]:
    """«کایجو» still hands over the 5-minute reward, as one line on the card."""
    from bot.handlers import group_words

    _sync(tg_user)   # raises for a player without a kaiju, before anything is paid
    _user, result = group_words._reward_sync(tg_user, chat)
    if not result["ok"]:
        line = f"🎁 جایزه‌ی بعدی: <code>{group_words._format_mmss(result['seconds_left'])}</code> دیگه"
    elif not result.get("won"):
        line = "🎁 این‌بار جایزه‌ای نبود!"
    else:
        line = f"🎁 {group_words._prize_text(result)}"
    return _sync(tg_user), line


def _sync(tg_user) -> dict:
    from bot.handlers.group import creature_powers
    from game.arena import group_shield_remaining_seconds, shield_remaining_seconds
    from game.energy import get_max_energy, sync_energy
    from game.lab import lab_level

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    if creature is None:
        raise GameError(constants.NO_KAIJU)
    from game.buildings import main_hall_level

    return {"id": user.id, "name": lab_display(user), "lab": lab_level(user), "cup": user.cup, "coins": user.coins,
            "dna": user.dna_fragments, "diamonds": user.diamonds, "energy": sync_energy(user), "max": get_max_energy(user),
            "creature": creature, "power": creature_powers([creature])[creature.id], "hall": main_hall_level(user),
            "shields": (shield_remaining_seconds(user), group_shield_remaining_seconds(user))}


def _hours(seconds: int) -> str:
    return f"<code>{seconds // 3600}</code> ساعت" if seconds >= 3600 else f"<code>{max(1, seconds // 60)}</code> دقیقه"


def card(d: dict, reward: str = "") -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        f"🏰 <b>{d['name']}</b>",
        f"🔬 سطح <code>{d['lab']}</code> · {get_emoji('trophy')} کاپ <code>{d['cup']:,}</code>",
        f"🦖 {d['creature'].name} · 💪 <code>{d['power']:,}</code>",
        "",
        f"{get_emoji('coin')} <code>{d['coins']:,}</code> · {get_emoji('dna')} <code>{d['dna']:,}</code>",
        f"{get_emoji('diamond')} <code>{d['diamonds']:,}</code> · {get_emoji('energy')} <code>{d['energy']}</code>/<code>{d['max']}</code>",
    ]
    shields = [f"{name} {_hours(left)}" for name, left in zip(("آرنا", "گروه"), d["shields"]) if left > 0]
    if shields:
        lines.append(f"🛡 سپر: {' · '.join(shields)}")
    if reward:
        lines += ["", reward]
    keys = list(BUTTONS)
    rows = [[btn(BUTTONS[k][0], emoji_key=BUTTONS[k][1], style=BUTTONS[k][2], callback_data=f"ghub:{k}:{d['id']}") for k in keys[i:i + 2]]
            for i in range(0, len(keys), 2)]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _photo(d: dict) -> str | None:
    from game.media import get_building_image_path

    return get_building_image_path(constants.MAIN_BUILDING, max(d["hall"], 1))


async def word(update: Update, context: ContextTypes.DEFAULT_TYPE, reward: bool = False) -> None:
    line = ""
    try:
        if reward:
            data, line = await run_db(_claim_sync, update.effective_user, update.effective_chat)
        else:
            data = await run_db(_sync, update.effective_user)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    text, keyboard = card(data, line)
    sent = await send_screen(update, text, photo=_photo(data), parse_mode="HTML", reply_markup=keyboard)
    gates.remember_hub(update.effective_chat.id, getattr(sent, "message_id", None), update.effective_user.id)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, key, owner_id = query.data.split(":")
    if update.effective_user.id != int(owner_id):
        await query.answer("این پایگاه مال تو نیست. خودت بنویس «پایگاه» تا مال خودت بیاد.", show_alert=True)
        return
    chat_id, message_id = query.message.chat.id, query.message.message_id
    if key == "home":
        gates.forget_hub(chat_id, message_id)   # its own keyboard has no way back to itself
        try:
            data = await run_db(_sync, update.effective_user)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer()
        text, keyboard = card(data)
        sent = await safe_edit_message_text(query, text, photo=_photo(data), parse_mode="HTML", reply_markup=keyboard)
        gates.remember_hub(chat_id, getattr(sent, "message_id", None) or message_id, int(owner_id))
        return
    gates.remember_hub(chat_id, message_id, int(owner_id))   # after a restart too
    try:
        await _open(update, context, key)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    if gates.hub_owner(query.message) is None:   # a table can't stand on a photo: it came as a new message
        try:
            await query.message.delete()
        except TelegramError:
            pass   # the photo screens have already deleted it


async def _open(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str) -> None:
    from bot.handlers import group_words, private
    from bot.handlers.buildings import group_building_card
    from bot.handlers.today import today_panel

    query, user = update.callback_query, update.effective_user
    if key in _CARDS:
        if key == "hunt":   # finding an opponent costs a little gold, like the word «شکار»
            await run_db(group_words._charge_hunt_scout_sync, user)
        data = await run_db(group_words._card_sync, user, query.message.chat, key)
        text, keyboard = group_words._render(key, data)
        photo = None
        if key in ("creature", "upgrade"):
            from game.media import get_creature_image_path

            photo = get_creature_image_path(data["creature"])
        await query.answer()
        await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)
        return
    await query.answer()
    if key == "bank":
        await group_building_card(update, context, "trade_hall")
    elif key == "mission":
        await private.missions(update, context)
    elif key == "today":
        await today_panel(update, context)
    elif key == "alliance":
        await private._show_group_alliance(update, edit=True)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(callback, pattern=rf"^ghub:(?:home|{'|'.join(BUTTONS)}):\d+$"))

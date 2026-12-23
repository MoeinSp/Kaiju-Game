"""Group skin words: «اسکین» shows the wardrobe, buttons wear or take a skin off.

The mini app stays the shop. This card only changes a skin the player already owns,
and only for the person who typed the word.
"""
from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.models import Creature
from bio_lab.repository import creature_name, get_active_creature, get_or_create_user
from bot.buttons import CONFIRM, NAV, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from game import skins
from game.creature import GameError
from game.emoji import get_emoji

_PAGE = 8


def parse(norm: str) -> str | None:
    """Whole-message skin word, or None. Spaces are ignored so «اسکین‌ها» matches."""
    word = (norm or "").replace(" ", "")
    if word in {"اسکین", "اسکینها", "اسکینهام", "skin", "skins"}:
        return "show"
    if word in {"اسکینبردار", "برداشتنسکین", "دراوردنسکین", "اسکینخاموش"}:
        return "off"
    return None


def _card(user, creature) -> tuple[str, InlineKeyboardMarkup, str | None]:
    from game.media import get_creature_image_path

    if creature is None or not skins.species(creature):
        raise GameError("اول یه هیولا لازم داری.")
    bag = skins.wardrobe(user, creature)
    current = bag["current"]
    lines = [
        f"{get_emoji('creature')} <b>اسکین {creature_name(creature)}</b>",
        f"نژاد: <b>{bag['species']}</b>",
        "الان: <b>" + (_worn_name(bag, current) if current else "بدون اسکین") + "</b>",
        "",
    ]
    rows = []
    wear = []
    for item in bag["items"]:
        if item.get("hidden"):
            lines.append("▫️ انحصاری: به‌زودی")
            continue
        mark = "✅ " if item["key"] == current else ""
        if item["owned"]:
            serial = f" · شماره {item['serial']}" if item["exclusive"] and item["serial"] else ""
            lines.append(f"{mark}🎭 {item['name']}{serial}")
            if item["key"] != current and creature.level >= skins.wear_level(creature, item["key"]):
                label = item["name"] if len(item["name"]) <= 16 else item["name"][:15] + "…"
                wear.append(btn(label, emoji_key="btn_confirm", style=CONFIRM,
                                callback_data=f"grps:w:{user.id}:{creature.id}:{item['key']}"))
        elif item["exclusive"]:
            lines.append(f"▫️ {item['name']} — انحصاری، از گالری اسکین‌ها")
        else:
            need = skins.wear_level(creature, item["key"])
            lock = "" if creature.level >= need else f" · از سطح {need}"
            lines.append(f"▫️ {item['name']}{lock}")
    rows += [wear[i:i + 2] for i in range(0, len(wear), 2)]
    nav = []
    if current:
        nav.append(btn("برداشتن اسکین", emoji_key="btn_cancel", style=NAV,
                       callback_data=f"grps:x:{user.id}:{creature.id}"))
    nav.append(btn("هیولای دیگه", emoji_key="btn_creature", style=NAV,
                   callback_data=f"grps:p:{user.id}:0"))
    rows.append(nav)
    lines += ["", "<i>خرید اسکین از گالری مینی‌اپه. اینجا فقط مال خودت رو می‌پوشی.</i>"]
    return "\n".join(lines), InlineKeyboardMarkup(rows), get_creature_image_path(creature)


def _worn_name(bag, key: str) -> str:
    for item in bag["items"]:
        if item["key"] == key:
            return item["name"]
    return key


def _best_of_each(user) -> list:
    seen, out = set(), []
    for creature in Creature.objects.filter(owner=user).order_by("-is_active", "-star_level", "-level", "id"):
        slug = skins.species(creature)
        if not slug or slug in seen:
            continue
        seen.add(slug)
        out.append(creature)
    return out


def _picker(user, page: int) -> tuple[str, InlineKeyboardMarkup]:
    rows_c = _best_of_each(user)
    if not rows_c:
        raise GameError("هنوز هیولایی نداری.")
    pages = max(1, (len(rows_c) + _PAGE - 1) // _PAGE)
    page = max(0, min(page, pages - 1))
    chunk = rows_c[page * _PAGE:(page + 1) * _PAGE]
    lines = [f"{get_emoji('creature')} <b>اسکین کدوم هیولا؟</b>", ""]
    buttons = []
    for creature in chunk:
        worn = skins.active(creature)
        title = creature_name(creature)
        extra = ""
        if worn:
            extra = " · " + skins.CATALOGS[skins.species(creature)][worn][0]
        lines.append(f"• <b>{title}</b> ({creature.name}){extra}")
        label = title if len(title) <= 14 else title[:13] + "…"
        buttons.append(btn(label, emoji_key="btn_creature", style=NAV,
                           callback_data=f"grps:c:{user.id}:{creature.id}"))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if pages > 1:
        rows.append([
            btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"grps:p:{user.id}:{max(0, page - 1)}"),
            btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"grps:p:{user.id}:{min(pages - 1, page + 1)}"),
        ])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _show_sync(tg_user, creature_id: int | None = None):
    user, _ = get_or_create_user(tg_user)
    if creature_id:
        creature = Creature.objects.filter(pk=creature_id, owner=user).first()
        if creature is None:
            raise GameError("این هیولا مال تو نیست.")
    else:
        creature = get_active_creature(user)
    return _card(user, creature)


def _off_sync(tg_user, creature_id: int | None = None):
    user, _ = get_or_create_user(tg_user)
    creature = (Creature.objects.filter(pk=creature_id, owner=user).first() if creature_id
                else get_active_creature(user))
    if creature is None:
        raise GameError("اول یه هیولا لازم داری.")
    skins.change(user, creature.id, {"action": "reset"})
    creature.refresh_from_db()
    return _card(user, creature)


def _wear_sync(tg_user, creature_id: int, key: str):
    user, _ = get_or_create_user(tg_user)
    skins.change(user, creature_id, {"action": "equip", "key": key})
    creature = Creature.objects.get(pk=creature_id, owner=user)
    return _card(user, creature)


def _pick_sync(tg_user, page: int):
    user, _ = get_or_create_user(tg_user)
    return _picker(user, page)


async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> None:
    message = update.effective_message
    try:
        if action == "off":
            text, keyboard, photo = await run_db(_off_sync, update.effective_user)
        else:
            text, keyboard, photo = await run_db(_show_sync, update.effective_user)
    except GameError as exc:
        await message.reply_text(alert_text(exc, 3500))
        return
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = (query.data or "").split(":")
    if len(parts) < 3 or update.effective_user.id != int(parts[2]):
        await query.answer("این کارت مال تو نیست — خودت «اسکین» رو بفرست.", show_alert=True)
        return
    kind = parts[1]
    try:
        if kind == "p":
            text, keyboard = await run_db(_pick_sync, update.effective_user, int(parts[3]))
            photo = None
        elif kind == "c":
            text, keyboard, photo = await run_db(_show_sync, update.effective_user, int(parts[3]))
        elif kind == "x":
            text, keyboard, photo = await run_db(_off_sync, update.effective_user, int(parts[3]))
        elif kind == "w" and len(parts) == 5:
            text, keyboard, photo = await run_db(_wear_sync, update.effective_user, int(parts[3]), parts[4])
        else:
            await query.answer("دکمه نامعتبره.", show_alert=True)
            return
    except (GameError, ValueError) as exc:
        await query.answer(alert_text(exc) if isinstance(exc, GameError) else "دکمه نامعتبره.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(callback, pattern=r"^grps:"))

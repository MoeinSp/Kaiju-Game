"""«گردونه‌ی اسکین» in the bot's private chat: the same circle as the Mini App (game/skin_wheel.py).

skw:l the skins one can spin for · skw:h:<slug> a circle · skw:d:<slug>:<n> one spin · skw:a:<slug> asks,
skw:r:<slug> spins on until the skin · skw:o:<slug> opens the chests won here · skw:p:<slug> the skins to choose from,
skw:k:<slug>:<theme> takes one. Buttons of the days it cost Tomans (skw:s, g, f, c) only open the circle.
"""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

from telegram import InlineKeyboardMarkup, InputMediaAnimation, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.models import SkinUnlock, User
from bio_lab.repository import get_or_create_user, lab_plain
from bot.buttons import CONFIRM, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import alert_text, get_cached_file_id, run_db, send_screen, store_cached_file_id
from game import skin_card, skin_sales, skin_wheel, skins
from game.creature import GameError
from game.emoji import get_emoji
logger = logging.getLogger(__name__)
SPIN_WAIT = skin_card.SPIN_SECONDS + 1.8   # a phone needs a moment to load the video; the wheel then stands on the prize
_drawing = asyncio.Semaphore(1)            # one video at a time: the server has two cores for everything
CONFETTI = "5046509860389126442"            # Telegram's free «party» effect (private chats only)


def _button(key: str, text: str = ""):
    return btn(text or skins.EXCLUSIVES[skin_sales.slug_of(key)], emoji_key="btn_skin_wheel", style=PRIMARY, callback_data=f"skw:h:{skin_sales.slug_of(key)}")


def resume_rows(key: str) -> list:
    """Under «خریدت تأیید شد» of a wallet order: back to the circle it was for."""
    from bot.handlers.skins_group import app_link

    slug = skin_sales.slug_of(key)
    return [[btn("چرخوندن گردونه", emoji_key="btn_skin_wheel", style=CONFIRM, callback_data=f"skw:h:{slug}")],
            [btn("ادامه توی مینی‌اپ", emoji_key="btn_skin", style=PRIMARY, url=app_link(f"summon_{key}", True))]] if slug else []


# ── screens (DB thread) → text, keyboard, picture ────────────────────────────
def _list(user):
    st = skin_sales.state()
    going, mine = skin_wheel.started(user), set(SkinUnlock.objects.filter(user=user).values_list("key", flat=True))
    keys = going + [k for k in st["released"] if k not in going and k not in mine]
    if not keys:
        raise GameError("همه‌ی اسکین‌های این هفته رو داری!" if st["released"] else "ویترین اسکین‌های انحصاری هنوز باز نشده.")
    show = (going + [k for k in st["fresh"] if k not in going])[:3] or keys[:3]
    cards = [{"key": k, "name": skins.EXCLUSIVES[skin_sales.slug_of(k)], "species": skins.NAMES[skin_sales.slug_of(k)],
              "line": "مال توئه" if k in mine else "نیمه‌کاره" if k in going else f"از {skin_wheel.PRICES[0]:,} الماس"} for k in show]
    text = (f"{get_emoji('crown')} <b>گردونه‌ی اسکین</b>\n"
            f"گردونه‌ی طلایی رو بچرخون: هر بار یه جایزه درمیاد، و حداکثر با چرخش <code>{len(skin_wheel.PRICES)}</code> خود اسکین قطعاً مال توئه.\n"
            f"چرخش اول فقط <code>{skin_wheel.PRICES[0]}</code> الماس.\n\n"
            "گردونه‌ی کدوم اسکین؟")
    cells = [_button(k) for k in keys]
    rows = [cells[i:i + 2] for i in range(0, len(cells), 2)]
    rows.append([back_btn("menu:hub_shop", "بازگشت به فروشگاه")])
    return text, InlineKeyboardMarkup(rows), skin_card.render_week(cards, "گردونه‌ی اسکین")


def _circle(user, key: str):
    st = skin_wheel.state(user, key)
    lines = [f"{get_emoji('crown')} <b>گردونه‌ی «{st['name']}»</b> · {st['species']}"]
    if st["owned"]:
        lines.append("این اسکین مال توئه.")
    else:
        prizes = "\n".join(("✅ <s>" if c["won"] else "• ") + (f"<b>خود اسکین «{st['name']}»</b>" if c["skin"] else c["text"]) + ("</s>" if c["won"] else "") for c in st["cells"])
        lines += ["این چرخش قطعاً خود اسکینه!" if st["sure"] else f"حداکثر با <code>{st['of'] - st['n']}</code> چرخش، خود اسکین قطعاً مال توئه.",
                  f"الماس تو: <code>{st['balance']:,}</code>", "", "<b>جایزه‌های گردونه:</b>", f"{prizes}"]
    return "\n".join(lines), InlineKeyboardMarkup(_chest_rows(st) + _spin_rows(st) + [_foot()]), skin_card.render_wheel(st)


def _foot() -> list:
    return [btn("اسکین‌های دیگه", emoji_key="btn_skin_shop", style=NAV, callback_data="skw:l"), back_btn("menu:hub_shop", "فروشگاه")]


def _chest_rows(st: dict) -> list:
    n = st["chests"]
    pick = [[btn("انتخاب اسکین جایزه", emoji_key="btn_skin", style=CONFIRM, callback_data=f"skw:p:{st['slug']}")]] if st["pick"] else []
    return pick + [[btn(f"باز کردن {n} جعبه", emoji_key="btn_chest_open", style=CONFIRM, callback_data=f"skw:o:{st['slug']}")]] if n else pick


def _chests(user, key: str):
    from bot.loot_text import chests_text

    text = chests_text(skin_wheel.open_chests(user, key))
    st = skin_wheel.state(User.objects.get(pk=user.pk), key)
    back = [[btn("برگشت به گردونه", emoji_key="btn_skin_wheel", style=PRIMARY, callback_data=f"skw:h:{st['slug']}")]]
    return text, InlineKeyboardMarkup(back + [_foot()]), None


def _spin_rows(st: dict) -> list:
    rows, slug = [], st["slug"]
    if st["going"] and st["balance"] >= st["price"]:
        rows.append([btn(f"بچرخون · {st['price']:,} الماس", emoji_key="btn_skin_wheel", style=CONFIRM, callback_data=f"skw:d:{slug}:{st['n']}")])
        if st["balance"] >= st["rest"] and not st["sure"]:
            rows.append([btn("پشت سر هم، تا خود اسکین", emoji_key="btn_skin", style=PRIMARY, callback_data=f"skw:a:{slug}")])
    elif st["going"]:
        rows.append([btn("خرید الماس", emoji_key="btn_buy", style=SHOP, callback_data="menu:buy_open")])
    return rows


def _options(user, key: str):
    """The prize «به انتخاب خودت»: one of the regular skins still missing."""
    st = skin_wheel.state(user, key)
    if not st["pick"]:
        return _circle(user, key)
    cells = [btn(o["name"], emoji_key="btn_skin", style=PRIMARY, callback_data=f"skw:k:{st['slug']}:{o['key'].rsplit('_', 1)[-1] or 'none'}") for o in st["pick"]]
    rows = [cells[i:i + 2] for i in range(0, len(cells), 2)] + [[back_btn(f"skw:h:{st['slug']}", "بازگشت به گردونه")]]
    return (f"{get_emoji('gift')} <b>یکی رو انتخاب کن</b>\nاسکین‌های معمولی {st['species']} که هنوز نداری. هر کدوم رو بزنی، همون لحظه مال تو می‌شه."), InlineKeyboardMarkup(rows), skin_card.render_prize("pick", "به انتخاب خودت")


def _take(user, key: str, theme: str):
    skin = next((o["key"] for o in skin_wheel.state(user, key)["pick"] if (o["key"].rsplit("_", 1)[-1] or "none") == theme), "?")
    got = skin_wheel.pick(user, key, skin)
    st = skin_wheel.state(user, key)
    photo = skin_card.render_share(got["text"], st["species"], skins.CATALOGS[st["slug"]][got["regular"]][0], got["regular"], rare="از گردونه دراومد!") if got["regular"] else skin_card.render_prize("shard2", got["text"])
    rows = [[btn("برگشت به گردونه", emoji_key="btn_skin_wheel", style=PRIMARY, callback_data=f"skw:h:{st['slug']}")], _foot()]
    return f"{get_emoji('gift')} <b>{got['text']} مال تو شد!</b>", InlineKeyboardMarkup(rows), photo


def _ask(user, key: str):
    st = skin_wheel.state(user, key)
    text = (f"{get_emoji('crown')} <b>تا خود «{st['name']}»؟</b>\nپشت سر هم می‌چرخه تا اسکین دربیاد.\n"
            f"حداکثر <code>{st['rest']:,}</code> الماس کم می‌شه؛ زودتر دربیاد، کمتر.")
    return text, InlineKeyboardMarkup([[btn("بزن بریم", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"skw:r:{st['slug']}")],
                                       [back_btn(f"skw:h:{st['slug']}", "نه، برگرد")]]), skin_card.render_wheel(st)


def _spin(user, key: str, n: int | None):
    """One spin (`n`), or on and on until the skin (`n` None)."""
    got, one = [], n is not None
    n = n if one else skin_wheel.state(user, key)["n"]
    while True:
        try:
            got.append(skin_wheel.spin(user, key, n + len(got)))
        except GameError:
            if not got:
                raise
            break   # what came out so far is the player's; the circle shows where it stands
        if one or got[-1]["skin"]:
            break
    return got


def _result(user, key: str, got: list[dict]):
    """The prize that just came out, in golden light."""
    last, st = got[-1], skin_wheel.state(User.objects.get(pk=user.pk), key)
    side = "\n".join(f"• {g['text']}" for g in got if not g["skin"])
    if last["skin"]:
        text = f"{get_emoji('trophy')} <b>«{st['name']}» مال تو شد!</b>\nنسخه‌ی شماره <code>{last['serial']}</code>" + (f"\n\nتوی راه اینا رو هم گرفتی:\n{side}" if side else "")
        photo = skin_card.render_share(st["name"], st["species"], st["name"], key, serial=last["serial"], lab=lab_plain(user), rare="از گردونه‌ی اسکین")
    else:
        text = (f"{get_emoji('gift')} <b>از گردونه دراومد:</b>\n{side}\n\n"
                + ("چرخش بعدی قطعاً خود اسکینه!" if st["sure"] else f"حداکثر <code>{st['of'] - st['n']}</code> چرخش دیگه تا خود اسکین.") + f"\nالماس تو: <code>{st['balance']:,}</code>")
        if last["regular"]:
            photo = skin_card.render_share(last["text"], st["species"], skins.CATALOGS[st["slug"]][last["regular"]][0], last["regular"], rare="از گردونه دراومد!")
        else:
            photo = skin_card.render_prize(st["cells"][last["cell"]]["art"], last["text"])
    rows = _chest_rows(st) + _spin_rows(st) + [[btn("دیدن گردونه", emoji_key="btn_skin", style=NAV, callback_data=f"skw:h:{st['slug']}")]] if st["going"] else []
    return text, InlineKeyboardMarkup((rows or _chest_rows(st)) + [_foot()]), photo


def _build(tg_user, action: str, key: str, n):
    user, _ = get_or_create_user(tg_user)
    if user.is_banned:
        raise GameError("دسترسی نداری.")
    if action == "l":
        return _list(user)
    if action == "k":
        return _take(user, key, n)
    if action in "haop":
        return {"h": _circle, "a": _ask, "o": _chests, "p": _options}[action](user, key)
    return user, _spin(user, key, n if action == "d" else None)


# ── handlers ──────────────────────────────────────────────────────────────────
async def _show(update: Update, action: str, key: str = "", n=0) -> None:
    text, keyboard, photo = await run_db(_build, update.effective_user, action, key, n)
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _video(user, key: str, last: dict) -> tuple:
    """What the video of the last spin shows: the wheel as it was before it, stopping on what came out."""
    st = skin_wheel.state(User.objects.get(pk=user.pk), key)
    arts = [c["art"] for c in st["cells"]]
    if last["cell"] in (skin_wheel.REGULAR, skin_wheel.PICK) and not (last["regular"] or last["pick"]):
        arts[last["cell"]] = "shard2"
    won = {c["i"] for c in st["cells"] if c["won"] and not c["skin"] and c["i"] != last["cell"]}
    return arts, won, last["cell"], f"«{st['name']}»" if last["skin"] else last["text"]


async def _turn(update: Update, user, key: str, last: dict) -> bool:
    """The turning wheel, for as long as it needs → was it shown? Only decoration: if it can't be shown (or the player switched it off), the result comes at once."""
    from bot import live

    if await live.off(update, "wheel"):
        return False
    try:
        async with asyncio.timeout(8):
            async with _drawing:
                video = await asyncio.to_thread(skin_card.render_spin, *await run_db(_video, user, key, last))   # not on the database's thread
    except TimeoutError:
        return False
    if not video:
        return False
    query = update.callback_query
    keyboard = InlineKeyboardMarkup([[btn("دیدن گردونه", emoji_key="btn_skin", style=NAV, callback_data=f"skw:h:{skin_sales.slug_of(key)}")]])
    known = get_cached_file_id(video)
    for media in ([known, None] if known else [None]):
        try:
            with open(video, "rb") as file:
                sent = await query.edit_message_media(InputMediaAnimation(media or file, caption="گردونه داره می‌چرخه…"), reply_markup=keyboard)
            if media is None and getattr(sent, "animation", None):
                store_cached_file_id(video, sent.animation.file_id)
            await asyncio.sleep(SPIN_WAIT)
            return True
        except TelegramError as exc:
            logger.info("summon animation: %s", exc)
    return False


async def _spin_show(update: Update, action: str, key: str, n: int) -> None:
    """Pay and draw first, then the show: nothing is lost if it is cut short."""
    user, got = await run_db(_build, update.effective_user, action, key, n)
    try:
        await update.callback_query.answer()
    except TelegramError:
        pass
    turned, (text, keyboard, photo) = await asyncio.gather(_turn(update, user, key, got[-1]), run_db(_result, user, key, got))
    if turned:   # a new message: only those can carry Telegram's confetti
        message = update.callback_query.message
        fresh = SimpleNamespace(callback_query=None, effective_message=message, effective_chat=update.effective_chat, effective_user=update.effective_user)
        try:
            if await send_screen(fresh, text, photo=photo, parse_mode="HTML", reply_markup=keyboard, message_effect_id=CONFETTI):
                await message.delete()
                return
        except TelegramError as exc:
            logger.info("summon result: %s", exc)
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«گردونه‌ی اسکین» of the shop menu. In a group only the way in."""
    from bot.handlers.skins_group import app_link

    if update.effective_chat.type != "private":
        await send_screen(update, f"{get_emoji('crown')} <b>گردونه‌ی اسکین</b>\nتوی پیوی ربات یا مینی‌اپ بازش کن.", parse_mode="HTML",
                          reply_markup=InlineKeyboardMarkup([[btn("باز کردن", emoji_key="btn_skin_wheel", style=PRIMARY, url=app_link("summon"))],
                                                                             [back_btn("menu:hub_shop", "فروشگاه")]]))
        return
    try:
        await _show(update, "l")
    except GameError as exc:
        await send_screen(update, alert_text(exc, 3500), reply_markup=InlineKeyboardMarkup([[back_btn("menu:hub_shop", "بازگشت به فروشگاه")]]))


async def start_link(update: Update, context: ContextTypes.DEFAULT_TYPE, param: str) -> bool:
    key = param.removeprefix("summon").removeprefix("_")
    try:
        await _show(update, "h" if key else "l", key)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
    return True


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    action, key = parts[1], skin_sales.key_of(parts[2]) if len(parts) > 2 else ""
    n = parts[3] if len(parts) > 3 else 0
    if update.effective_chat.type != "private":
        await query.answer("توی پیوی ربات بازش کن.", show_alert=True)
        return
    try:
        if action in "dr":
            await _spin_show(update, action, key, int(n))
            return
        if action in "sgfc":   # a button that still names a price in Tomans
            await _show(update, "h", key)
            await query.answer("گردونه الماسی شده؛ قیمت‌ها رو ببین.", show_alert=True)
            return
        await _show(update, action, key, n)
        await query.answer()
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(callback, pattern=r"^skw:(?:l|[haoprgf]:[a-z_]{3,24}|[dsc]:[a-z_]{3,24}:\d|k:[a-z_]{3,24}:[a-z]{3,10})$"))

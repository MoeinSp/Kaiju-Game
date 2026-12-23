"""Showing a skin off in a group (rules and rows: game/skin_show.py).

«رونمایی» · «رونمایی هما» · «رونمایی تاخت مردگان» the player's skin with its real number of owners · «اسکینش» (a reply)
somebody else's · «نبرد اسکین» (a reply) two skins and the group's vote · «تالار اسکین» the group's
exclusives. The buttons under these cards (`skp:`) are for everybody in the group.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

from telegram import InlineKeyboardMarkup, InputMediaPhoto, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.models import SkinShow, SkinUnlock, User
from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, NAV, PRIMARY, btn
from bot.utils import alert_text, run_db, send_screen
from game import skin_card, skin_sales, skin_show, skins
from game.creature import GameError
from game.emoji import get_emoji, premiumize_html

_GAP = {"brag": 20.0, "his": 20.0, "hall": 30.0, "duel": 60.0}   # seconds between two such cards of one player here
_last: dict[tuple[int, int, str], float] = {}
_EDIT_GAP = 2.5            # the counts on a card are redrawn at most this often: edits count against the group's limit
_edited: dict[int, float] = {}

_WORDS = {
    "brag": {"رونمایی", "رونماییاسکین", "رونماییاسکینم", "نمایشاسکین"},
    "his": {"اسکینش", "اسکینشو", "اسکینشوببینم", "اسکینشون"},
    "duel": {"نبرداسکین", "جنگاسکین", "دوئلاسکین", "دویلاسکین", "رقابتاسکین"},
    "hall": {"تالاراسکین", "تالاراسکینها", "اسکینگروه", "اسکینهایگروه", "کلکسیونگروه"},
}


def parse(norm: str) -> str | None:
    """"brag", "his", "duel", "hall", "brag:<name>" (as in skins_group._names) or None."""
    from bot.handlers.skins_group import _fold, _names

    word = (norm or "").replace(" ", "")
    for action, words in _WORDS.items():
        if word in words:
            return action
    if (norm or "").startswith("رونمایی "):
        name = _names().get(_fold(word[len("رونمایی"):]))
        return f"brag:{name}" if name else None
    return None


def _wait(chat_id: int, user_id: int, action: str) -> int:
    """Seconds this player still has to wait before another such card (0 = go on, and it counts)."""
    slot, now = (chat_id, user_id, action), time.monotonic()
    left = _GAP[action] - (now - _last.get(slot, -1e9))
    if left > 0:
        return int(left) + 1
    _last[slot] = now
    if len(_last) > 5000:
        for old in [k for k, at in _last.items() if now - at > 60]:
            del _last[old]
    return 0


# ── the cards (DB thread) ─────────────────────────────────────────────────────
def _rare(look: dict) -> str:
    from game import battlepass

    n, month = look["holders"], battlepass.pass_months().get(look["key"])
    if month:
        return f"اسکین پاس {month}؛ هیچ‌وقت فروخته نمی‌شه"
    if n > skin_card.FIRST_COPIES >= look["serial"] > 0:
        return f"یکی از {skin_card.FIRST_COPIES} نفر اول"
    return "تنها دارنده‌ش توی کل بازی" if n <= 1 else f"فقط {n:,} نفر توی کل بازی دارنش" if n <= 100 else f"{n:,} نفر توی کل بازی دارنش"


def _link(look: dict, main_app: bool) -> str:
    from bot.handlers.skins_group import app_link

    return app_link(f"skins_{look['key']}" if look["public"] else "skins", main_app)


def _brag_keyboard(show_id: int, look: dict, votes: int, main_app: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("خفنه" + (f" · {votes}" if votes else ""), emoji_key="btn_skin_fire", style=CONFIRM, callback_data=f"skp:v:{show_id}:0")],
        [btn("منم می‌خوام", emoji_key="btn_skin_want", style=PRIMARY, url=_link(look, main_app)),
         btn("نبرد با این", emoji_key="btn_skin_duel", style=NAV, callback_data=f"skp:d:{show_id}")],
    ])


def _brag_card(user, chat_id: int, want: str, main_app: bool):
    show_id, look = skin_show.brag(user, chat_id, want)
    photo = skin_card.render_share(look["kaiju"], look["species"], look["name"], look["key"], serial=look["serial"], lab=look["lab"], level=look["level"], rare=_rare(look))
    kind = "اسکین انحصاری" if look["exclusive"] else "اسکین"
    lines = [f"{get_emoji('crown' if look['exclusive'] else 'creature')} <b>{look['name']}</b>", f"{kind} {look['species']} · {look['mention']}"]
    if look["serial"]:
        lines.append(f"نسخه‌ی شماره <code>{look['serial']}</code>")
    return show_id, "\n".join(lines), _brag_keyboard(show_id, look, 0, main_app), photo


def _duel_keyboard(show_id: int, names: list[str], votes: list[int], main_app: bool) -> InlineKeyboardMarkup:
    from bot.handlers.skins_group import app_link

    return InlineKeyboardMarkup([
        [btn(f"{name if len(name) <= 14 else name[:13] + '…'} · {votes[side]}", emoji_key="btn_skin_fire", style=(CONFIRM, PRIMARY)[side], callback_data=f"skp:v:{show_id}:{side}")
         for side, name in enumerate(names)],
        [btn("منم اسکین می‌خوام", emoji_key="btn_skin_want", style=NAV, url=app_link("skins", main_app))],
    ])


def _drawn(sides: list[dict]) -> list[dict]:
    return [{k: s[k] for k in ("key", "name", "lab", "serial")} for s in sides]


def _duel_card(user, foe, chat_id: int, foe_want: str, main_app: bool):
    show_id, sides = skin_show.duel(user, foe, chat_id, foe_want)
    names = [s["name"] for s in sides]
    if names[0] == names[1]:   # the same skin twice: the labs tell them apart
        names = [s["lab"] for s in sides]
    text = (f"{get_emoji('atk')} <b>نبرد اسکین</b>\n{sides[0]['mention']}: <b>{sides[0]['name']}</b>\n{sides[1]['mention']}: <b>{sides[1]['name']}</b>\n\n"
            f"کدوم خفن‌تره؟ رأی با گروهه، تا <code>{skin_show.DUEL_MINUTES}</code> دقیقه.")
    return show_id, text, _duel_keyboard(show_id, names, [0, 0], main_app), skin_card.render_duel(_drawn(sides))


def _hall_card(user, chat_id: int, title: str, main_app: bool):
    from bot.handlers.skins_group import app_link

    wall = skin_show.hall(chat_id)
    shop = [btn("ویترین هفته", emoji_key="btn_skin_shop", style=PRIMARY, url=app_link("skins", main_app))]
    if not wall["cells"]:
        return (f"{get_emoji('crown')} <b>تالار اسکین</b>\nهنوز هیچ‌کس توی این گروه اسکین انحصاری نداره.\nاولین اسمی که میاد این بالا، مال کیه؟",
                InlineKeyboardMarkup([shop]), None)
    lines = [f"{get_emoji('crown')} <b>تالار اسکین</b>", f"<code>{wall['owners']}</code> نفر با <code>{wall['skins']}</code> اسکین انحصاری"]
    if wall["star"]:
        star = wall["star"]
        lines.append(f"محبوب‌ترین این هفته: <b>{star['name']}</b> · {star['mention']} با <code>{star['votes']}</code> «خفنه»")
    lines.append("\n<i>می‌خوای اسمت بیاد اینجا؟ «رونمایی» رو بفرست تا بقیه رأی بدن.</i>")
    cells = [{k: c[k] for k in ("key", "name", "lab", "serial", "count")} for c in wall["cells"]]
    return "\n".join(lines), InlineKeyboardMarkup([shop]), skin_card.render_hall(cells, title)


def _want(name: str | None, user) -> str | None:
    """The look a name asks for, "" for any. None: an exclusive nobody may know about yet."""
    if not name:
        return ""
    kind, value = name.split(":", 1)
    if kind == "x" and not skins.public(value, SkinUnlock.objects.filter(user=user, key=value).values_list("key", flat=True)):
        return None
    return value


def _no_skin(main_app: bool, text: str):
    from bot.handlers.skins_group import app_link

    return None, text, InlineKeyboardMarkup([[btn("ببین چی هست", emoji_key="btn_skin_shop", style=PRIMARY, url=app_link("skins", main_app))]]), None


def _build(action: str, name: str | None, tg_user, foe_id: int | None, chat, main_app: bool):
    """→ (show id | None, text, keyboard, picture | None), or None when the word is not ours after all.
    `name`: which look (see parse); for a duel, the foe's skin key."""
    user, _ = get_or_create_user(tg_user)
    if user.is_banned:
        return None
    if action == "hall":
        return None, *_hall_card(user, chat.id, chat.title or "", main_app)
    foe = User.objects.filter(pk=foe_id).first() if foe_id else None
    if action in ("his", "duel") and foe is None:
        raise GameError("این بازیکن هنوز بازی رو شروع نکرده.")
    try:
        if action == "duel":
            return _duel_card(user, foe, chat.id, name or "", main_app)
        want = _want(name, user)
        if want is None:
            return None
        return _brag_card(foe if action == "his" else user, chat.id, want, main_app)
    except GameError as exc:
        if str(exc) == "foe_no_skin" or (str(exc) == "no_skin" and action == "his"):
            return _no_skin(main_app, "این بازیکن هنوز هیچ اسکینی نداره.")
        if str(exc) == "no_skin":
            return _no_skin(main_app, "این اسکین رو هنوز نداری." if name else "هنوز اسکینی برای رونمایی نداری.\nبا شکار و آرنا کپسول اسکین پر می‌شه؛ انحصاری‌ها هم توی ویترین‌ان.")
        raise


# ── sending ───────────────────────────────────────────────────────────────────
def _main_app(context) -> bool:
    from bot.handlers.skins_group import _main_app as has

    return has(context.bot)


async def _reply_player(update: Update) -> int | None:
    """Who the word was a reply to: that person, or the player a card of ours is about."""
    replied = update.effective_message.reply_to_message
    who = replied.from_user if replied else None
    if who is None:
        return None
    if not who.is_bot:
        return who.id
    return await run_db(lambda: SkinShow.objects.filter(chat_id=update.effective_chat.id, message_id=replied.message_id).values_list("user_id", flat=True).first())


async def _send(target, context, built, action: str) -> None:
    show_id, text, keyboard, photo = built
    sent = await send_screen(target, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)
    if show_id is None:
        return
    message_id = getattr(sent, "message_id", None)
    if message_id:
        await run_db(lambda: SkinShow.objects.filter(pk=show_id).update(message_id=message_id))
    if action == "duel" and context.job_queue is not None:
        context.job_queue.run_once(_duel_over_job, skin_show.DUEL_MINUTES * 60 + 1, data=show_id, name=f"skin_duel_{show_id}")


async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> bool:
    """False: the word meant nothing to us after all."""
    action, _, name = action.partition(":")
    foe_id = None
    if action in ("his", "duel"):
        foe_id = await _reply_player(update)
        if foe_id is None:
            if action == "his":
                return False
            await update.effective_message.reply_text("روی پیام کسی که می‌خوای باهاش رقابت کنی ریپلای کن و بنویس «نبرد اسکین».")
            return True
    chat, who = update.effective_chat, update.effective_user
    if left := _wait(chat.id, who.id, action):
        await update.effective_message.reply_text(f"یه کم صبر کن؛ {left} ثانیه دیگه دوباره بفرست.")
        return True
    try:
        built = await run_db(_build, action, name, who, foe_id, chat, _main_app(context))
    except GameError as exc:
        _last.pop((chat.id, who.id, action), None)
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return True
    if built is None or built[0] is None and action != "hall":   # no card came out: the next try may follow at once
        _last.pop((chat.id, who.id, action), None)
    if built is None:
        return False
    await _send(update, context, built, action)
    return True


async def brag_from_wardrobe(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str) -> str | None:
    """The «رونمایی» button of the player's own «اسکین» card → a line to say, None when the card is out."""
    chat, who = update.effective_chat, update.effective_user
    if left := _wait(chat.id, who.id, "brag"):
        return f"یه کم صبر کن؛ {left} ثانیه دیگه."
    built = await run_db(_build, "brag", f"x:{key}", who, None, chat, _main_app(context))
    if built is None or built[0] is None:
        return "این اسکین رو نداری."
    await _send(_fresh(update), context, built, "brag")
    return None


def _fresh(update: Update) -> SimpleNamespace:
    """A button's answer as a new message: send_screen would redraw the card itself."""
    return SimpleNamespace(effective_message=update.callback_query.message, effective_chat=update.effective_chat, effective_user=update.effective_user)


# ── the public buttons ────────────────────────────────────────────────────────
def _counts_sync(show_id: int, main_app: bool) -> tuple[SkinShow, InlineKeyboardMarkup] | None:
    row = SkinShow.objects.select_related("user", "foe").filter(pk=show_id).first()
    if row is None or row.closed:
        return None
    if row.foe_id is None:
        return row, _brag_keyboard(show_id, {"key": row.key, "public": skins.public(row.key)}, row.votes, main_app)
    names = [skins.CATALOGS[skins.slug_of(k)][k][0] for k in (row.key, row.foe_key)]
    if names[0] == names[1]:
        names = [row.user.lab_name or str(row.user_id), row.foe.lab_name or str(row.foe_id)]
    return row, _duel_keyboard(show_id, names, [row.votes, row.foe_votes], main_app)


async def _redraw(context, chat_id: int, message_id: int, show_id: int) -> None:
    _edited[show_id] = time.monotonic()
    found = await run_db(_counts_sync, show_id, _main_app(context))
    if found is None:
        return
    try:
        await context.bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=found[1])
    except TelegramError:   # nothing changed, too fast or the card is gone: the next press draws it
        pass


async def _redraw_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await _redraw(context, *context.job.data)


async def _show_counts(update: Update, context, show_id: int) -> None:
    """At once, or (when it was just drawn) once more a moment later with whatever came in."""
    message = update.callback_query.message
    where, gap = (message.chat_id, message.message_id, show_id), time.monotonic() - _edited.get(show_id, -1e9)
    if gap >= _EDIT_GAP or context.job_queue is None:
        await _redraw(context, *where)
    elif not context.job_queue.get_jobs_by_name(f"skin_votes_{show_id}"):
        context.job_queue.run_once(_redraw_job, _EDIT_GAP - gap, data=where, name=f"skin_votes_{show_id}")
    if len(_edited) > 2000:
        now = time.monotonic()
        for old in [k for k, at in _edited.items() if now - at > 60]:
            del _edited[old]


def _over_sync(show_id: int, main_app: bool):
    from bot.handlers.skins_group import app_link

    end = skin_show.close(show_id)
    if end is None or not end["message_id"]:
        return None
    a, b = end["sides"]
    if not any(end["votes"]):
        text = f"{get_emoji('atk')} <b>نبرد اسکین تموم شد</b>\nکسی رأی نداد؛ {a['mention']} و {b['mention']} مساوی."
    elif end["winner"] is None:
        text = f"{get_emoji('atk')} <b>نبرد اسکین مساوی شد</b>\n{a['mention']} و {b['mention']}، هر کدوم <code>{end['votes'][0]}</code> رأی."
    else:
        win, lose = end["sides"][end["winner"]], end["sides"][1 - end["winner"]]
        text = (f"{get_emoji('trophy')} <b>{win['name']}</b> برنده شد!\n{win['mention']} با <code>{end['votes'][end['winner']]}</code> رأی، "
                f"{lose['mention']} با <code>{end['votes'][1 - end['winner']]}</code> رأی.")
    look = end["sides"][end["winner"] or 0]
    keyboard = InlineKeyboardMarkup([[btn("منم می‌خوام", emoji_key="btn_skin_want", style=PRIMARY, url=_link(look, main_app) if end["winner"] is not None else app_link("skins", main_app))]])
    return end, text, keyboard, skin_card.render_duel(_drawn(end["sides"]), end["votes"], end["winner"])


async def _finish(context, show_id: int) -> None:
    done = await run_db(_over_sync, show_id, _main_app(context))
    if done is None:
        return
    end, text, keyboard, photo = done
    try:
        with open(photo, "rb") as f:
            await context.bot.edit_message_media(chat_id=end["chat_id"], message_id=end["message_id"], reply_markup=keyboard,
                                                 media=InputMediaPhoto(f, caption=premiumize_html(text), parse_mode="HTML"))
    except TelegramError:   # the card was deleted
        pass


async def _duel_over_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await _finish(context, context.job.data)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, who = update.callback_query, update.effective_user
    parts = (query.data or "").split(":")
    try:
        kind, show_id = parts[1], int(parts[2])
        if query.message is None:
            raise GameError("این کارت قدیمی شده.")
        if kind == "v":
            got = await run_db(skin_show.vote, show_id, who.id, 1 if parts[3] == "1" else 0)
            if got["result"] == "over":   # the bot was restarted while the vote was on
                await query.answer("رأی‌گیری تموم شده.")
                await _finish(context, show_id)
                return
            await query.answer({"on": "ثبت شد!", "off": "رأیت برداشته شد.", "moved": "رأیت عوض شد."}[got["result"]])
            await _show_counts(update, context, show_id)
        elif kind == "d":
            shown = await run_db(lambda: SkinShow.objects.filter(pk=show_id).values_list("user_id", "key").first())
            if shown is None:
                raise GameError("این کارت قدیمی شده.")
            if left := _wait(query.message.chat_id, who.id, "duel"):
                raise GameError(f"یه کم صبر کن؛ {left} ثانیه دیگه.")
            try:
                built = await run_db(_build, "duel", shown[1], who, shown[0], update.effective_chat, _main_app(context))
            except GameError:
                _last.pop((query.message.chat_id, who.id, "duel"), None)
                raise
            if built is None or built[0] is None:
                _last.pop((query.message.chat_id, who.id, "duel"), None)
                raise GameError("برای نبرد هر دو نفر باید اسکین داشته باشن. «منم می‌خوام» رو بزن و یکی انتخاب کن!")
            await query.answer("نبرد شروع شد!")
            await _send(_fresh(update), context, built, "duel")
        else:
            raise ValueError(kind)
    except (GameError, ValueError, IndexError) as exc:
        await query.answer(alert_text(exc) if isinstance(exc, GameError) else "دکمه نامعتبره.", show_alert=True)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(callback, pattern=r"^skp:"))

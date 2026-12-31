"""Record contests in chats, shared by inline, guest and group handlers: ONE photo card per contest.

It starts as an invitation for two («تبدیل به چندنفره» makes it a room for ten); nothing is saved
until somebody accepts. From then on its caption is the live table (`push`): the players' scores,
then the winner and the prize. The game itself is in the Mini App (telgame_site/mini/contests.py).
"""
import html
import logging
import secrets
import time

from django.core.signing import Signer
from django.db.models import Prefetch
from django.utils import timezone
from telegram import InlineKeyboardMarkup, InlineQueryResultPhoto
from telegram.error import BadRequest, ChatMigrated, Forbidden, RetryAfter, TelegramError

from bio_lab.models import SkillContest, User
from bot.buttons import BATTLE, CONFIRM, NAV
from bot.utils import run_db
from config import BOT_USERNAME
from game import keywords, spitgame
from game.creature import GameError
from telgame_site.mini import contests
from . import spit

logger = logging.getLogger(__name__)

JOB_SECONDS = 4
CARD_GAP = 8.0          # seconds between two redraws of a card while its contest is running
MAX_FAILS = 5
_NEVER = 2**31 - 1      # `shown` of a card Telegram won't let us edit any more

_drawn_at: dict[int, float] = {}
_fails: dict[int, int] = {}
_pushing: set[int] = set()

GAMES = {
    "aim": ("نشانه‌گیری", "مرکز هدف متحرک رو بزن", "🎯"),
    "orbit": ("قفل مداری", "عقربه رو روی قوس طلایی قفل کن", "🌀"),
    "slash": ("برش شهاب", "شهاب رو در جهت فلش ببر", "☄️"),
}


def game_of(text):
    key = keywords.normalize(text).replace(" ", "")
    for game, aliases in (("aim", ("نشانه", "تیراندازی", "هدفگیری")),
                          ("orbit", ("مدار", "قفل")), ("slash", ("شهاب", "برش"))):
        if game in key or any(word in key for word in aliases):
            return game
    return ""


def choices():
    keys = [spit._key(False, name, emoji, "btn_spit_app", BATTLE, switch_inline_query_current_chat=name)
            for name, _, emoji in GAMES.values()]
    return [keys[:2], keys[2:]]


def _signature(payload):
    return Signer(salt="kaiju.trial.invite").signature(payload)[:12]


def _data(verb, uid, game, stamp, rich, many):
    payload = f"spit:{verb}:{uid}:{game}:{stamp}:{int(rich)}{int(many)}"
    return payload+":"+_signature(payload)


def _read(data):
    """A signed invitation button → (host id, game, stamp, rich, many)."""
    payload, signature = data.rsplit(":", 1)
    if not secrets.compare_digest(_signature(payload), signature):
        raise GameError("دعوت نامعتبره.")
    _, _, uid, game, stamp, flags = payload.split(":")
    if not 0 <= spit._stamp()-int(stamp) <= spitgame.INLINE_SECONDS//60:
        raise GameError("دعوت قدیمی شده. یه دعوت تازه بفرست.")
    # (one flag = a card sent before 2026-12-31: always a room for ten)
    return int(uid), game, int(stamp), flags[0] == "1", len(flags) == 1 or flags[1] == "1"


def _size(capacity):
    return "دو نفره" if capacity == 2 else f"تا {capacity} نفر"


def invite(user, game, rich=False, many=False, stamp=None):
    """The card before anybody accepts."""
    title, hint, emoji = GAMES[game]
    stamp = spit._stamp() if stamp is None else stamp
    capacity = contests.MAX_PLAYERS if many else 2
    text = (f"{emoji} <b>{title}</b> · {_size(capacity)}\n\n"
            f"{spit._who(user)} " + ("همه رو به نبرد رکوردی دعوت کرده!" if many else "دنبال یه حریف می‌گرده!") + f"\n{hint}.\n\n"
            "❤️ 3 جان داری و هر موج سخت‌تر می‌شه.\n"
            "🏆 بیشترین امتیاز می‌بره و مثل تف‌بازی جایزه می‌گیره.\n"
            "📊 جدول امتیازها توی همین پیام به‌روز می‌شه.")
    rows = [[spit._key(rich, "من هستم، بزن بریم!" if many else "قبول می‌کنم، بزن بریم!", "🎮", "btn_spit_app", CONFIRM,
                       callback_data=_data("rc", user.pk, game, stamp, rich, many))],
            [spit._key(rich, "تبدیل به دو نفره" if many else "تبدیل به چندنفره", "👤" if many else "👥", "btn_friends", BATTLE,
                       callback_data=_data("rt", user.pk, game, stamp, rich, not many))]]
    return spit._rich_text(rich, text), InlineKeyboardMarkup(rows)


def _status(p):
    if p["done"]:
        return "تموم کرد"
    return f"موج {p['wave']+1} · {p['lives']} جان" if p["started"] else "هنوز شروع نکرده"


def _table(players, final):
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = []
    for p in players:
        name = html.escape(p["name"][:24])
        lines.append(f"{medals.get(p['rank'], '▫️') if final else str(p['rank'])+'.'} <b>{name}</b>: <code>{p['score']}</code> امتیاز"
                     + ("" if final else f" · {_status(p)}"))
    return "\n".join(lines)


def room_card(m, main_app=True, rich=None):
    """The card of an open or finished contest: the live table, then the winner and the prize."""
    title, _, emoji = GAMES[m.game]
    rich = m.rich if rich is None else rich
    players, waiting, over = contests.board(m)
    head = f"{emoji} <b>{title}</b> · {_size(m.capacity)}"
    again = [spit._key(rich, "یه دست دیگه", "🔁", "btn_spit_again", BATTLE, switch_inline_query_current_chat=title)]
    if m.done and (len(players) < 2 or not over):
        return spit._rich_text(rich, f"{head}\n\nاین دعوت بسته شد."), InlineKeyboardMarkup([again])
    if over:
        first = [p for p in players if p["rank"] == 1]
        if len(first) == 1:
            text = f"🏆 <b>{html.escape(first[0]['name'][:24])}</b> برد!"
        else:
            text = "🤝 " + " و ".join(f"<b>{html.escape(p['name'][:24])}</b>" for p in first) + " مساوی شدن!"
        parts = [head, text, _table(players, True)]
        got = m.prize or {}
        if got.get("prize"):
            parts.append(spit._prize_line(got))
        if got.get("rival_cap"):
            parts.append(spit._rival_cap_line(got))
        if got.get("newbie"):
            bonus = got["newbie"]
            guest = next((html.escape(p["name"][:24]) for p in players if p["id"] == bonus["guest"]), "بازیکن تازه")
            parts.append(f"💎 اولین بازی <b>{guest}</b> بود! " + ("هر دو نفر" if bonus["host"] else "خودش")
                         + f" <b>{bonus['n']}</b> الماس گرفت" + ("ن." if bonus["host"] else "."))
        return spit._rich_text(rich, "\n\n".join(parts)), InlineKeyboardMarkup([again])
    if waiting:
        note = "کی حریفش می‌شه؟" if m.capacity == 2 else f"{len(players)} نفر اومدن، هنوز {m.capacity-len(players)} جا هست."
    elif not any(p["done"] for p in players):
        note = "همه اومدن! بیشترین امتیاز می‌بره."
    else:
        late = [p["name"][:24] for p in players if not p["done"]]
        note = "⏳ منتظر: " + "، ".join(f"<b>{html.escape(name)}</b>" for name in late)
    text = f"{head}\n\n{_table(players, False)}\n\n{note}\n📊 جدول همین‌جا خودش به‌روز می‌شه."
    url = f"https://t.me/{BOT_USERNAME}?startapp=trial_{m.code}" if main_app else spit._link("t"+m.code)
    rows = [[spit._key(rich, "ورود به بازی", "🎮", "btn_spit_app", CONFIRM, url=url)]]
    if waiting and m.capacity == 2:
        rows.append([spit._key(rich, "تبدیل به چندنفره", "👥", "btn_friends", BATTLE, callback_data=f"spit:rw:{m.code}")])
    elif waiting and len(players) > 1:
        rows.append([spit._key(rich, f"بستن ورود با {len(players)} نفر", "🔒", "btn_confirm", NAV, callback_data=f"spit:rx:{m.code}")])
    return spit._rich_text(rich, text), InlineKeyboardMarkup(rows)


def _photo(rid, game, description, text, markup):
    return InlineQueryResultPhoto(
        id=rid, photo_url=spit._pic(game), thumbnail_url=spit._pic(game, True), photo_width=1280, photo_height=720,
        title=GAMES[game][0], description=description, caption=text, parse_mode="HTML", reply_markup=markup)


def photo(user, game, rich=False):
    return _photo("trial_"+game, game, GAMES[game][1]+" · دو نفره یا چندنفره", *invite(user, game, rich))


def shared(user, code):
    """The Mini App's «دعوت در تلگرام»: a card for a room that is already there. Its button comes
    back to the bot, so this message becomes the room's live table too."""
    room = SkillContest.objects.filter(code=code, entries__user=user, done=False, expires__gt=timezone.now()).first()
    if not room or room.entries.count() >= room.capacity:
        return []
    title, hint, emoji = GAMES[room.game]
    text = (f"{emoji} <b>{title}</b> · {_size(room.capacity)}\n\n{spit._who(user)} به نبرد رکوردی دعوتت کرده!\n{hint}.\n\n"
            "🏆 بیشترین امتیاز می‌بره و مثل تف‌بازی جایزه می‌گیره.\n"
            "📊 جدول امتیازها توی همین پیام به‌روز می‌شه.")
    button = spit._key(False, "قبول می‌کنم، بزن بریم!", "🎮", "btn_spit_app", CONFIRM, callback_data=f"spit:rj:{room.code}")
    return [_photo("trial_"+room.code, room.game, hint+" · "+_size(room.capacity), text, InlineKeyboardMarkup([[button]]))]


# ── the buttons ───────────────────────────────────────────────────────────────
def _enter(user, room):
    """A tap on the card is an acceptance: take a seat (the host already has one)."""
    if room.host_id != user.pk:
        contests.manage(user, "join", room.code)


def _toggle(tg_user, data):
    uid, game, stamp, rich, many = _read(data)
    if tg_user.id != uid:
        raise GameError("فقط کسی که دعوت کرده می‌تونه تعداد رو عوض کنه.")
    host = User.objects.filter(pk=uid, is_banned=False).first()
    if not host:
        raise GameError("این دعوت در دسترس نیست.")
    return invite(host, game, rich, many, stamp)


def activate(data, card_id, tg_user):
    """The first tap makes the room; every tap of a new player takes a seat. → the room's pk."""
    uid, game, _, rich, many = _read(data)
    host = User.objects.filter(pk=uid, is_banned=False).first()
    if not host:
        raise GameError("این دعوت در دسترس نیست.")
    user, _ = spit.get_or_create_user(tg_user)
    if user.is_banned:
        raise GameError("این دعوت در دسترس نیست.")
    room = contests.create(host, game, contests.MAX_PLAYERS if many else 2, card_id=card_id, rich=rich)
    _enter(user, room)
    return room.pk


def _room_tap(verb, code, card_id, tg_user):
    room = SkillContest.objects.filter(code=code, expires__gt=timezone.now()).first()
    if not room:
        raise GameError("این دعوت دیگه باز نیست.")
    if not room.card_id:   # the first card of a room made in the app: its table lives here from now on
        SkillContest.objects.filter(pk=room.pk, card_id__isnull=True).update(card_id=card_id, rich=False)
    user, _ = spit.get_or_create_user(tg_user)
    if user.is_banned:
        raise GameError("این دعوت در دسترس نیست.")
    if verb == "rj":
        _enter(user, room)
    elif user.pk != room.host_id:
        raise GameError("فقط کسی که دعوت کرده می‌تونه این کار رو بکنه.")
    elif verb == "rw":
        contests.manage(user, "resize", code, capacity=contests.MAX_PLAYERS)
    else:
        contests.manage(user, "seal", code)
    return room.pk


async def _open(q, code, main_app):
    """Telegram may refuse a startapp link here: then the private chat, which has the button."""
    links = [f"https://t.me/{BOT_USERNAME}?startapp=trial_{code}"] if main_app else []
    for url in links + [spit._link("t"+code)]:
        try:
            await q.answer(url=url)
            return
        except TelegramError:
            continue
    try:
        await q.answer("آماده‌ست! «ورود به بازی» رو بزن.")
    except TelegramError:
        pass


async def tap(update, context):
    q = update.callback_query
    verb, bot = q.data.split(":")[1], context.bot
    card = q.inline_message_id
    if not card and q.message:
        card = spit._card_id(q.message.chat_id, q.message.message_id)
    if not card:
        await q.answer("دعوت پیدا نشد.")
        return
    try:
        started = await run_db(lambda: SkillContest.objects.filter(card_id=card).values_list("code", flat=True).first())
        if verb == "rt" and not started:
            text, markup = await run_db(_toggle, q.from_user, q.data)
            await spit._edit_inline(bot, card, text, markup)
            await q.answer("شد!")
            return
        if verb == "rt":   # a room was opened while this button was on its way
            raise GameError("بازی روی این دعوت شروع شده.")
        if verb == "rc":
            pk = await run_db(activate, q.data, card, q.from_user)
        else:
            pk = await run_db(_room_tap, verb, q.data.rsplit(":", 1)[1], card, q.from_user)
    except GameError as exc:
        await q.answer(str(exc), show_alert=True)
        return
    except TelegramError:
        await q.answer("کارت به‌روز نشد. دوباره بزن.", show_alert=True)
        return
    # Only the caption and the buttons change; the picture stays.
    room = await run_db(_card_sync, pk, spit._main_app(bot))
    if verb in ("rc", "rj"):
        await _open(q, room["code"], spit._main_app(bot))
    else:
        await q.answer("تا 10 نفر می‌تونن بیان." if verb == "rw" else "ورود بسته شد.")
    if room["card_id"] == card:
        await push(bot, pk, tapped=True)
    else:   # a second card of the same room: it shows the table of this moment
        try:
            await spit._edit_inline(bot, card, room["text"], room["markup"])
        except TelegramError:
            pass


# ── the live table ────────────────────────────────────────────────────────────
def _card_sync(pk, main_app):
    m = (SkillContest.objects.prefetch_related(Prefetch("entries", queryset=contests._members())).filter(pk=pk).first())
    if m is None:
        return None
    text, markup = room_card(m, main_app)
    return dict(card_id=m.card_id, code=m.code, rev=m.rev, shown=m.shown, done=m.done, text=text, markup=markup)


def _mark(pk, rev):
    SkillContest.objects.filter(pk=pk, shown__lt=rev).update(shown=rev)


async def push(bot, pk, tapped=False):
    """Redraw a card that is out of date. A running contest changes with every wave, so its table is
    drawn at most once in CARD_GAP seconds and leaves part of the group's budget to others; the
    job comes back for whatever is skipped here."""
    if pk in _pushing:
        return
    _pushing.add(pk)
    try:
        room = await run_db(_card_sync, pk, spit._main_app(bot))
        if room is None or not room["card_id"] or room["shown"] >= room["rev"]:
            return
        card, now = room["card_id"], time.monotonic()
        chat = int(card[1:].rsplit("_", 1)[0]) if card.startswith("@") else card
        if not tapped and not room["done"] and now - _drawn_at.get(pk, -CARD_GAP) < CARD_GAP:
            return
        if not spit._may_send(chat, spit.CHAT_LIMIT if tapped or room["done"] else spit.WORD_LIMIT):
            return
        _drawn_at[pk] = now
        try:
            await spit._edit_inline(bot, card, room["text"], room["markup"])
        except RetryAfter as exc:
            spit._pause(chat, exc)
            return
        except (Forbidden, ChatMigrated, BadRequest) as exc:
            logger.info("record contest %s: its card can't be drawn any more: %s", pk, exc)
            await run_db(_mark, pk, _NEVER)
            return
        except TelegramError as exc:   # a timeout: the job tries again, but not for ever
            _fails[pk] = _fails.get(pk, 0) + 1
            if _fails[pk] >= MAX_FAILS:
                logger.warning("record contest %s: giving up on its card: %s", pk, exc)
                _fails.pop(pk, None)
                await run_db(_mark, pk, _NEVER)
            return
        _fails.pop(pk, None)
        await run_db(_mark, pk, room["rev"])
        if room["done"]:
            _drawn_at.pop(pk, None)
    finally:
        _pushing.discard(pk)


async def job(context):
    try:
        stale = await run_db(contests.tick)
    except Exception:  # noqa: BLE001 — a failed look must not stop the job
        logger.exception("record contest tick failed")
        return
    for pk in stale:
        await push(context.bot, pk)
    if len(_drawn_at) > 500:
        old = time.monotonic() - 600
        for pk in [k for k, at in _drawn_at.items() if at < old]:
            del _drawn_at[pk]

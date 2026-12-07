"""«تف‌بازی» in groups (game/spitgame.py): the invite, the match and its result are ONE message.

A choice never changes that message; it is confirmed in a private toast, so it stays secret. The
message is edited once per round, and all of «تف‌بازی» together sends or edits at most
CHAT_LIMIT times a minute in one group. Whatever doesn't fit (or was played in the Mini App) is
drawn by `spit_job` a few seconds later.

Every button starts with `spit:` and is shared (bot/gates.py): game/spitgame.py checks who may
press it. The round number rides in the data, so a tap on an old keyboard can't count for the
next round.
"""

from __future__ import annotations

import datetime
import html
import logging
import time
from collections import deque

from django.utils import timezone
from telegram import (
    InlineKeyboardMarkup, InlineQueryResultsButton, Update, WebAppInfo,
)
from telegram.error import BadRequest, ChatMigrated, Forbidden, RetryAfter, TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes, InlineQueryHandler

from bio_lab.models import Creature, SpitMatch
from bio_lab.repository import get_or_create_user, lab_mention, lab_plain
from bot.buttons import BATTLE, CONFIRM, DANGER, LIST, NAV, PRIMARY, SHOP, btn
from bot.utils import alert_text, run_db
from config import BOT_USERNAME
from game import constants, spit_texts, spitgame
from game.creature import GameError
from game.emoji import get_emoji
from game.spit_rules import Hide

logger = logging.getLogger(__name__)

_ANON = 1087968824          # «GroupAnonymousBot»: an admin writing as the group
CHAT_LIMIT, CHAT_WINDOW = 10, 60.0
WORD_LIMIT = 7              # …of which the word may use this many: the rest is kept for running matches
INVITE_GAP = 15.0
JOB_SECONDS = 3
MAX_FAILS = 5

_sent_at: dict[int, deque] = {}        # chat → when «تف‌بازی» last sent or edited something there
_paused: dict[int, float] = {}         # chat → Telegram asked us to wait until then
_invited_at: dict[int, float] = {}
_pushing: set[int] = set()
_fails: dict[int, int] = {}


# ── the group's message budget ────────────────────────────────────────────────
def _may_send(chat_id: int, limit: int = CHAT_LIMIT) -> bool:
    """Take one place in the group's budget, if there is one."""
    now = time.monotonic()
    if now < _paused.get(chat_id, 0):
        return False
    times = _sent_at.setdefault(chat_id, deque())
    while times and now - times[0] > CHAT_WINDOW:
        times.popleft()
    if len(times) >= limit:
        return False
    times.append(now)
    return True


def _pause(chat_id: int, exc: RetryAfter) -> float:
    wait = exc.retry_after
    if isinstance(wait, datetime.timedelta):
        wait = wait.total_seconds()
    _paused[chat_id] = time.monotonic() + float(wait) + 1
    return float(wait) + 1


def _tidy() -> None:
    now = time.monotonic()
    for chat_id in [c for c, t in _sent_at.items() if not t or now - t[-1] > CHAT_WINDOW]:
        del _sent_at[chat_id]
    for store, keep in ((_paused, 0.0), (_invited_at, INVITE_GAP)):
        for key in [k for k, t in store.items() if now > t + keep]:
            del store[key]


# ── the card (built in the DB thread) ─────────────────────────────────────────
def _link(param: str, main_app: bool = False) -> str:
    """A link out of the group: straight into the Mini App when the bot has one set up in
    BotFather, else to the private chat, which answers with a button that opens it."""
    return f"https://t.me/{BOT_USERNAME}?{'startapp' if main_app else 'start'}=spit_{param}"


# (a row of emoji never starts a line: the polish hook would push its first one away)
def _hearts(hp: int, full: int) -> str:
    return "❤️" * hp + "🤍" * (full - hp)


def _grid(wet) -> str:
    """The 16 cells as numbers, «~~» = wet. The numbers are also on the buttons, so a client that
    mirrors the keyboard (Telegram Desktop in Persian) can't mix the cells up."""
    rows = []
    for r in range(Hide.SIZE):
        cells = range(r * Hide.SIZE, (r + 1) * Hide.SIZE)
        rows.append("  ".join("~~" if c in wet else f"{c + 1:2}" for c in cells))
    return "<pre>" + "\n".join(rows) + "</pre>"


def _clues(log: list[dict], side: int) -> str:
    """Every answer about `side`'s field since it last hid, as «cell:steps»."""
    out: list[str] = []
    for row in log:
        shot = row["s"][1 - side]
        if shot.get("hit"):
            out = []
        elif shot["shot"] is not None:
            out.append(f"{shot['shot'] + 1}:{shot['ans']}")
    return "   ".join(out)


def _player(snap: dict, users, i: int) -> str:
    return f"<b>{html.escape(snap['who'][i]['name'])}</b>\n{lab_mention(users[i])}"


def _last_round(snap: dict) -> list[str]:
    log = snap["view"]["log"]
    if not log:
        return []
    row, names = log[-1], [html.escape(w["name"]) for w in snap["who"]]
    lines = [f"{get_emoji('spit')} <b>دور {row['r']}</b>"]
    lines += [html.escape(s) for s in row["say"]]
    if snap["game"] == "hide":
        for i, s in enumerate(row["s"]):
            if s["shot"] is not None:
                got = "خورد!" if s.get("hit") else f"<b>{s['ans']}</b> قدم فاصله"
                lines.append(f"تف {names[i]} به خونه‌ی <b>{s['shot'] + 1}</b>: {got}")
    elif snap["game"] == "luck":
        for i in (0, 1):
            lines.append(f"{names[i]}: جعبه‌ی <b>{row['box'][i]}</b>")
    else:
        for i in (0, 1):
            wind = " + باد مخالف" if row["wind"][i] else ""
            lines.append(f"{names[i]}: زور <b>{row['n'][i]}</b> ({spit_texts.SPITS[row['n'][i]]}){wind}")
    return lines


def _hide_board(snap: dict, users) -> list[str]:
    view, out = snap["view"], []
    for i, side in enumerate(view["sides"]):
        out.append(f"زمین {_player(snap, users, i)}\nقلب: {_hearts(side['hp'], view['hearts'])}\n{_grid(side['wet'])}")
        clues = _clues(view["log"], i)
        if clues:
            out[-1] += f"\nسرنخ‌ها (خونه:قدم)\n<code>{clues}</code>"
    return out


def _far_board(snap: dict, users) -> list[str]:
    view, out = snap["view"], []
    if view["target"]:
        pot = view["target"] + view["pot"]
        extra = f"\n{view['pot']} امتیازش از دور قبل مونده" if view["pot"] else ""
        out.append(f"🎯 هدف: <b>{spit_texts.TARGETS[view['target']]}</b>\nامتیاز: <b>{pot}</b>{extra}")
    for i, side in enumerate(view["sides"]):
        out.append(f"{_player(snap, users, i)}\nامتیاز: <b>{side['pts']}</b>")
        if snap["status"] == SpitMatch.LIVE:
            left = "  ".join(str(n) for n in side["left"])
            out[-1] += f"\nزورهای مونده: <code>{left}</code>\nباد مخالف: {'داره' if side['wind'] else 'خرج شده'}"
    return out


def _luck_board(snap: dict, users) -> list[str]:
    full = snap["view"]["full"]
    return [f"{_player(snap, users, i)}\nخیسی: {'💧' * side.get('total', side['wet'])}{'▫️' * (full - side['wet'])}"
            for i, side in enumerate(snap["view"]["sides"])]


_BOARDS = {"hide": _hide_board, "far": _far_board, "luck": _luck_board}


_NTH = {1: "اولین", 2: "دومین", 3: "سومین", 4: "چهارمین", 5: "پنجمین", 6: "ششمین", 7: "هفتمین", 8: "هشتمین",
        9: "نهمین", 10: "دهمین"}


def _prize_line(snap: dict) -> str:
    prize = snap["prize"]
    icon, label = {"coins": ("coin", "طلا"), "dna": ("dna", "دی‌ان‌ای"), "diamonds": ("diamond", "الماس"),
                   "energy": ("energy", "انرژی"), "dust": ("metal_dust", "خاکه‌ی فلز"),
                   "speedup": ("speedup", f"کارت سرعت {prize.get('min', 30)} دقیقه‌ای")}[prize["kind"]]
    nth = prize.get("nth", 1)
    hall = f" (تالار مهر سطح {prize['hall']})" if prize.get("hall") else ""
    return (f"{get_emoji('gift')} جایزه‌ی {_NTH.get(nth, f'{nth}مین')} برد امروز: "
            f"{get_emoji(icon)} <b>{prize['n']:,}</b> {label}{hall}")


def _rival_cap_line(snap: dict) -> str | None:
    """Shown when this rival's prize pool is used up (or this was the last one)."""
    cap = snap.get("rival_cap")
    if not cap:
        return None
    n = int(cap.get("n") or spitgame.RIVAL_PRIZE_MAX)
    if cap.get("last"):
        return (f"⚠️ این آخرین جایزه با این حریف بود (<b>{n}</b> تا). "
                f"از حالا باهاش جایزه نداره — یکی دیگه پیدا کن.")
    return (f"⚠️ با این شخص دیگه جایزه نمی‌گیری؛ فقط <b>{n}</b> تا می‌تونی. "
            f"یکی دیگه پیدا کن.")


def _crowd_line(snap: dict) -> str:
    """Spectator count + the last few cheers (shown at the top of every live/done card)."""
    n = int(snap.get("watchers") or 0)
    line = f"👁 تماشاگر: <b>{n}</b>"
    cheers = snap.get("cheers") or []
    if cheers:
        bits = [f"{html.escape(c['name'])} {c['glyph']}" for c in cheers[-3:]]
        line += "\n📣 " + " · ".join(bits)
    return line


def _match_text(snap: dict, users) -> str:
    title = f"{get_emoji('spit')} <b>{spit_texts.GAMES[snap['game']]['title']}</b>"
    crowd = _crowd_line(snap)
    board = _BOARDS[snap["game"]](snap, users)
    if snap["status"] == SpitMatch.DONE:
        end = snap["end"]
        parts = [f"{title}\n{crowd}"] + board + ["\n".join(_last_round(snap))]
        if end["winner"] is None:
            parts.append(f"🤝 <b>{html.escape(end['say'])}</b>")
        else:
            parts.append(f"{get_emoji('trophy')} <b>{html.escape(end['say'])}</b>\nبرنده: {lab_mention(users[end['winner']])}")
        if end["lies"]:
            parts.append("🤥 <b>دروغ‌ها لو رفت</b>\n" + "\n".join(html.escape(s) for s in end["lies"]))
        if snap["prize"]:
            parts.append(_prize_line(snap))
        cap_line = _rival_cap_line(snap)
        if cap_line:
            parts.append(cap_line)
        if snap.get("newbie"):
            nb = snap["newbie"]
            host, guest = users[nb["side"]], users[1 - nb["side"]]
            who = f"هر دو نفر <b>{nb['n']}</b> الماس گرفتن!" if nb.get("host", True) else f"{lab_mention(guest)} <b>{nb['n']}</b> الماس گرفت!"
            parts.append(f"{get_emoji('diamond')} اولین تف‌بازی {lab_mention(guest)} بود، با {lab_mention(host)}. {who}")
        return "\n\n".join(p for p in parts if p)
    parts = [f"{title}\n{crowd}\nدور <code>{snap['round']}/{snap['view']['rounds']}</code>"] + board
    parts.append("\n".join(_last_round(snap)))
    if snap["round"] > 1:       # the first round already explained the buttons
        todo = spit_texts.pick_line(snap["id"], "todo", spit_texts.TODO[snap["game"]], snap["round"] - 2)
    elif snap["game"] == "hide":
        todo = "هر دو مخفیانه انتخاب کنین:\n1. خونه‌ای که خودت توشی یا می‌ری\n2. خونه‌ای که بهش تف می‌کنی\n3. «ثبت»"
    elif snap["game"] == "luck":
        todo = "هر کی یه جعبه رو بزنه. همون انتخاب اول حسابه!"
    else:
        todo = "هر دو مخفیانه یه زور انتخاب کنین و «ثبت» رو بزنین."
    parts.append(f"{todo}\n⏳ {spitgame.ROUND_SECONDS} ثانیه")
    return "\n\n".join(p for p in parts if p)


def _app_row(match_id: int, main_app: bool) -> list:
    return [
        btn("راهنما", emoji_key="btn_help", style=NAV, url=_link("how")),
        btn("توی مینی‌اپ", emoji_key="btn_spit_app", style=PRIMARY, url=_link(f"m{match_id}", main_app)),
    ]


def _crowd_rows(snap: dict) -> list[list]:
    """Watch + cheer buttons under every live/done group card (anyone in the chat)."""
    mid = snap["id"]
    n = int(snap.get("watchers") or 0)
    watch_label = f"تماشا ({n})" if n else "تماشا"
    rows = [[btn(watch_label, emoji_key="btn_spit_me", style=NAV, callback_data=f"spit:watch:{mid}")]]
    cheers = list(spit_texts.CHEERS.items())
    rows.append([
        btn(glyph, style=LIST, callback_data=f"spit:cheer:{mid}:{key}")
        for key, glyph in cheers[:4]
    ])
    rows.append([
        btn(glyph, style=LIST, callback_data=f"spit:cheer:{mid}:{key}")
        for key, glyph in cheers[4:]
    ])
    return rows


def _match_keyboard(snap: dict, main_app: bool) -> InlineKeyboardMarkup:
    mid, rnd = snap["id"], snap["round"]
    crowd = _crowd_rows(snap)
    if snap["status"] == SpitMatch.DONE:
        rows = [] if snap["why"] == "asleep" else [
            [btn("دوباره", emoji_key="btn_spit_again", style=BATTLE, callback_data=f"spit:again:{mid}")]]
        return InlineKeyboardMarkup(rows + crowd + [_app_row(mid, main_app)])
    if snap["game"] == "luck":          # one tap is the whole choice: no «ثبت», nothing to look up
        keys = [btn(str(n), emoji_key="btn_spit_box", style=LIST, callback_data=f"spit:b:{mid}:{rnd}:{n}")
                for n in range(1, snap["view"]["boxes"] + 1)]
        return InlineKeyboardMarkup([keys[:3], keys[3:]] + crowd + [_app_row(mid, main_app)])
    if snap["game"] == "hide":
        rows = [[btn(str(c + 1), style=LIST, callback_data=f"spit:c:{mid}:{rnd}:{c}")
                 for c in range(r * Hide.SIZE, (r + 1) * Hide.SIZE)] for r in range(Hide.SIZE)]
        trick = btn("دروغ", emoji_key="btn_spit_lie", style=SHOP, callback_data=f"spit:lie:{mid}:{rnd}")
    else:
        keys = [btn(str(n), style=LIST, callback_data=f"spit:n:{mid}:{rnd}:{n}") for n in range(1, snap["view"]["top"] + 1)]
        rows = [keys[:4], keys[4:]]
        trick = btn("باد مخالف", emoji_key="btn_spit_wind", style=SHOP, callback_data=f"spit:wind:{mid}:{rnd}")
    rows.append([trick, btn("وضعیت من", emoji_key="btn_spit_me", style=NAV, callback_data=f"spit:me:{mid}")])
    rows.append([btn("از نو", emoji_key="btn_cancel", style=DANGER, callback_data=f"spit:redo:{mid}:{rnd}"),
                 btn("ثبت", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"spit:ok:{mid}:{rnd}")])
    return InlineKeyboardMarkup(rows + crowd + [_app_row(mid, main_app)])


_CLOSED = {
    "late": "کسی این دعوت رو قبول نکرد و وقتش تموم شد.",
    "cancel": "این دعوت لغو شد.",
    "no": "حریف الان حوصله‌ی خیس شدن نداره.",
    "gone": "این دعوت بسته شد؛ دعوت‌کننده رفت سراغ یه بازی دیگه.",
}


def _invite_card(m: SpitMatch) -> tuple[str, InlineKeyboardMarkup | None]:
    title = f"{get_emoji('spit')} <b>تف‌بازی</b>"
    if m.status == SpitMatch.OFF:
        return f"{title}\n{_CLOSED.get(m.why, _CLOSED['gone'])}", None
    games = [m.game] if m.game else list(spit_texts.GAMES)
    who = lab_mention(m.a)
    ask = (spit_texts.pick_line(m.id, "ask", spit_texts.ASK_ONE).format(a=who, b=lab_mention(m.b)) if m.b_id
           else spit_texts.pick_line(m.id, "ask", spit_texts.ASK_ALL).format(a=who))
    lines = [f"{title}\n{ask}"]
    lines += [f"<b>{spit_texts.GAMES[g]['title']}</b>\n{spit_texts.GAMES[g]['tag']}" for g in games]
    if len(games) > 1:
        lines.append("هر بازی رو بزنی، همون شروع می‌شه.")
    keys = [btn(spit_texts.GAMES[g]["title"], emoji_key=f"btn_spit_{g}", style=BATTLE, callback_data=f"spit:go:{m.id}:{g}")
            for g in games]
    rows = [keys[:2], keys[2:]] if len(keys) > 2 else [keys]
    rows.append([btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data=f"spit:no:{m.id}"),
                 btn("راهنما", emoji_key="btn_help", style=NAV, url=_link("how"))])
    return "\n\n".join(lines), InlineKeyboardMarkup(rows)


def _card_sync(match_id: int, main_app: bool) -> dict | None:
    m = SpitMatch.objects.select_related("a", "b").filter(id=match_id).first()
    inline_id = m.inline_id if m is not None and m.inline_id and not m.inline_id.startswith("~") else None
    if m is None or (m.chat_id is None and inline_id is None):
        return None
    if m.chat_id is None:   # an inline invite's card: who plays, then who won (the game is in the Mini App)
        text, markup = _inline_card(m, main_app)
    elif m.status in (SpitMatch.LIVE, SpitMatch.DONE):
        snap = spitgame.snapshot(m, None)
        text, markup = _match_text(snap, (m.a, m.b)), _match_keyboard(snap, main_app)
    else:
        text, markup = _invite_card(m)
    return {"text": text, "markup": markup, "chat_id": m.chat_id, "message_id": m.message_id, "rev": m.rev, "shown": m.shown,
            "inline_id": None if m.chat_id is not None else inline_id}


def _main_app(bot) -> bool:
    try:
        return bool(bot.bot.has_main_web_app)
    except Exception:  # noqa: BLE001 — not asked Telegram who we are yet
        return False


async def push(bot, match_id: int) -> None:
    """Draw the match's group message if it's out of date and the group's budget allows it.
    Otherwise `spit_job` does it a few seconds later."""
    if match_id in _pushing:
        return
    _pushing.add(match_id)
    try:
        card = await run_db(_card_sync, match_id, _main_app(bot))
        # (an inline message has no chat we know: its own id takes the chat's place in the budget)
        chat_id = card["inline_id"] or card["chat_id"] if card else None
        if card is None or card["shown"] >= card["rev"] or not _may_send(chat_id):
            return
        options = {"parse_mode": "HTML", "reply_markup": card["markup"]}
        try:
            if card["inline_id"]:
                await _edit_inline(bot, card["inline_id"], card["text"], card["markup"])
                await run_db(spitgame.mark_seen, match_id, card["rev"])
                return
            elif card["message_id"] is None:
                sent = await bot.send_message(chat_id=chat_id, text=card["text"], **options)
                await run_db(spitgame.set_message, match_id, sent.message_id, 0)
            else:
                await bot.edit_message_text(chat_id=chat_id, message_id=card["message_id"], text=card["text"], **options)
        except RetryAfter as exc:
            await run_db(spitgame.hold, match_id, _pause(chat_id, exc))
            return
        except (Forbidden, ChatMigrated):
            await run_db(spitgame.drop_message, match_id)
            return
        except BadRequest as exc:
            if "not modified" not in str(exc).lower():
                logger.warning("spit match %s: its message can't be drawn: %s", match_id, exc)
                await run_db(spitgame.drop_message, match_id)
                return
        except TelegramError as exc:   # a timeout: the job tries again, but not for ever
            _fails[match_id] = _fails.get(match_id, 0) + 1
            if _fails[match_id] >= MAX_FAILS:
                logger.warning("spit match %s: giving up on its message: %s", match_id, exc)
                _fails.pop(match_id, None)
                await run_db(spitgame.drop_message, match_id)
            return
        _fails.pop(match_id, None)
        await run_db(spitgame.mark_shown, match_id, card["rev"])
    finally:
        _pushing.discard(match_id)


# ── the word ──────────────────────────────────────────────────────────────────
def game_of(norm: str) -> str:
    """The game named in the (normalized) message, or "" when it's just «تف‌بازی»."""
    return "far" if "دوربرد" in norm else "hide" if "قایم" in norm else "luck" if "شانسی" in norm else ""


def _invite_sync(tg_user, chat_id: int, target_id: int | None, game: str):
    user, _ = get_or_create_user(tg_user)
    m = spitgame.invite_in_group(user, chat_id, target_id, game)
    m = SpitMatch.objects.select_related("a", "b").get(id=m.id)
    return m.id, m.rev, _invite_card(m)


async def group_word(update: Update, context: ContextTypes.DEFAULT_TYPE, norm: str) -> None:
    """«تف‌بازی»: as a reply it invites that player, on its own it invites the whole group."""
    from bot.handlers.friends import _aim

    message, user = update.effective_message, update.effective_user
    if message is None or user is None or user.is_bot:
        return
    chat_id, now = message.chat_id, time.monotonic()
    if user.id == _ANON:
        if _may_send(chat_id, WORD_LIMIT):
            await message.reply_text("از حساب خودت بفرست.")
        return
    if now - _invited_at.get(user.id, -INVITE_GAP) < INVITE_GAP or not _may_send(chat_id, WORD_LIMIT):
        return
    rep, target_id = message.reply_to_message, None
    # (in a forum topic, a message that replies to nothing «replies» to the topic's first one)
    if rep is not None and getattr(rep, "forum_topic_created", None) is None:
        target_id, why = _aim(message, context.bot)
        if why:
            await message.reply_text("روی پیام یه بازیکن ریپلای کن، یا بدون ریپلای بنویس «تف‌بازی» تا هر کی خواست بیاد.")
            return
    try:
        match_id, rev, (text, markup) = await run_db(_invite_sync, user, chat_id, target_id, game_of(norm))
    except GameError as exc:
        await message.reply_text(alert_text(exc, 3500))
        return
    _invited_at[user.id] = now
    try:
        sent = await message.reply_text(text, parse_mode="HTML", reply_markup=markup, allow_sending_without_reply=True)
    except TelegramError:
        await run_db(spitgame.cancel_unsent, match_id)
        raise
    await run_db(spitgame.set_message, match_id, sent.message_id, rev)


# ── the buttons ───────────────────────────────────────────────────────────────
def _accept_sync(tg_user, match_id: int, game: str, message_id: int) -> None:
    user, _ = get_or_create_user(tg_user)
    spitgame.accept(match_id, user, game)
    # a tap faster than the handler that sent the invite: its message isn't saved yet
    SpitMatch.objects.filter(id=match_id, message_id__isnull=True).update(message_id=message_id)


def _again_sync(tg_user, match_id: int) -> int:
    user, _ = get_or_create_user(tg_user)
    return spitgame.again(match_id, user).id


def _cells(cells) -> str:
    return "، ".join(str(c + 1) for c in cells)


def _hide_status(mine: dict) -> list[str]:
    pick = mine["pick"]
    out = [f"جات: {mine['pos'] + 1}" if mine["pos"] is not None else "هنوز قایم نشدی: هر خونه‌ی خشکی می‌شه."]
    if mine["pos"] is not None:
        out.append(f"می‌تونی باشی: {_cells(mine['spots'])}")
    out.append(f"جای این دور: {pick['to'] + 1 if pick['to'] is not None else '؟'}")
    out.append(f"تف به: {pick['shot'] + 1 if pick['shot'] is not None else '؟'}")
    out.append("دروغ: " + ("خرج شده" if not mine["lie"] else "روشنه" if pick["lie"] else "داری"))
    return out


def _far_status(mine: dict) -> list[str]:
    pick = mine["pick"]
    return [
        f"زور این دور: {pick['n'] or '؟'}",
        "زورهای مونده: " + "، ".join(str(n) for n in mine["left"]),
        "باد مخالف: " + ("خرج شده" if not mine["wind"] else "روشنه" if pick["wind"] else "داری"),
    ]


def _luck_status(mine: dict) -> list[str]:
    return [f"جعبه‌ی این دور: {mine['pick']['box'] or '؟'}"]


_STATUS = {"hide": _hide_status, "far": _far_status, "luck": _luck_status}
_VERB_GAME = {"c": "hide", "lie": "hide", "n": "far", "wind": "far", "b": "luck"}


def _status_sync(match_id: int, user_id: int) -> str:
    m = spitgame.look(match_id, user_id)
    snap = spitgame.snapshot(m, user_id)
    if snap["status"] != SpitMatch.LIVE:
        raise GameError(spitgame.GONE if snap["status"] != SpitMatch.DONE else "این بازی تموم شده.")
    mine = snap["view"]["mine"]
    lines = _STATUS[snap["game"]](mine)
    lines.append("ثبت شده؛ منتظر حریفیم." if mine["pick"]["ok"] else f"وقت: {snap['left']} ثانیه")
    return "\n".join(lines)


def _pick_sync(match_id: int, user_id: int, rnd: int, verb: str, arg: int) -> tuple[str, bool]:
    """Returns (toast, whether the round was played)."""
    def choose(game: str, state: dict, side: int) -> dict:
        if _VERB_GAME.get(verb, game) != game:
            raise GameError("این دکمه مال یه بازی دیگه‌ست.")
        now = state["pick"][side] or {}
        if verb == "c":     # the first cell is where I am, every later one is where I spit
            return {"to": arg} if now.get("to") is None else {"shot": arg}
        return {"n": {"n": arg}, "b": {"box": arg, "ok": True}, "lie": {"lie": not now.get("lie")}, "wind": {"wind": not now.get("wind")},
                "redo": {"to": None, "shot": None, "lie": False, "n": None, "wind": False}, "ok": {"ok": True}}[verb]

    m = spitgame.pick(match_id, user_id, rnd, choose)
    if len(m.state["log"]) >= rnd:
        return ("جعبه‌ها باز شد!" if verb == "b" else "تف‌ها پرید!"), True
    now = m.state["pick"][spitgame.side_of(m, user_id)]
    if verb == "ok":
        return "ثبت شد! منتظر حریفیم.", False
    if verb == "b":
        return f"جعبه‌ی {arg} مال توئه! منتظر حریفیم.", False
    if verb == "redo":
        return "پاک شد. از اول انتخاب کن.", False
    if verb == "lie":
        return ("این دور دروغ می‌گی. اگه بهت بخوره، دروغت خرج نمی‌شه." if now["lie"] else "این دور راستش رو می‌گی."), False
    if verb == "wind":
        return ("باد مخالف روشن شد: این دور زور کمتر می‌بره!" if now["wind"] else "باد مخالف خاموش شد."), False
    if verb == "n":
        return f"زور {arg} ({spit_texts.SPITS[arg]}). اگه مطمئنی «ثبت» رو بزن.", False
    if now["shot"] is None:
        return f"مخفیگاهت خونه‌ی {now['to'] + 1}. حالا بزن به کدوم خونه‌ی حریف تف کنی.", False
    return f"مخفیگاه: {now['to'] + 1}\nتف به: {now['shot'] + 1}\nاگه مطمئنی «ثبت» رو بزن.", False


async def on_tap(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = update.callback_query, update.effective_user
    if query is None or user is None or not query.data:
        return
    parts = query.data.split(":")
    verb, numbers = parts[1], [int(p) for p in parts[2:] if p.isdigit()]
    if verb in ("iv", "ix"):
        await _inline_tap(update, context, verb, parts)
        return
    if query.message is None and verb == "go":
        return
    match_id = numbers[0]
    try:
        if verb == "go":
            await run_db(_accept_sync, user, match_id, parts[3], query.message.message_id)
            await query.answer("بازی شروع شد! انتخاب‌هات رو فقط خودت می‌بینی.")
            await push(context.bot, match_id)
        elif verb == "no":
            await run_db(spitgame.decline, match_id, user.id)
            await query.answer("دعوت بسته شد.")
            await push(context.bot, match_id)
        elif verb == "again":
            new_id = await run_db(_again_sync, user, match_id)
            await query.answer("بازی بعدی شروع شد!" if new_id != match_id else "حله! حریفت هم باید «دوباره» رو بزنه.")
            if new_id != match_id:
                await push(context.bot, new_id)
        elif verb == "me":
            await query.answer(alert_text(await run_db(_status_sync, match_id, user.id)), show_alert=True)
        elif verb == "watch":
            def _watch(tg_user, mid):
                u, _ = get_or_create_user(tg_user)
                return spitgame.watch(mid, u)

            res = await run_db(_watch, user, match_id)
            if res["joined"]:
                await query.answer(f"👁 اومدی تماشا! ({res['count']} نفر)")
                await push(context.bot, match_id)
            else:
                await query.answer(f"👁 داری تماشا می‌کنی ({res['count']} نفر)")
        elif verb == "cheer":
            key = parts[3] if len(parts) > 3 else ""

            def _cheer(tg_user, mid, k):
                u, _ = get_or_create_user(tg_user)
                return spitgame.cheer(mid, u, k)

            res = await run_db(_cheer, user, match_id, key)
            toast = f"{res['glyph']} تشویق شد!"
            if res["joined"]:
                toast = f"👁 اومدی تماشا · {toast}"
            await query.answer(toast)
            await push(context.bot, match_id)
        else:
            toast, played = await run_db(_pick_sync, match_id, user.id, numbers[1], verb, numbers[2] if len(numbers) > 2 else 0)
            await query.answer(alert_text(toast))
            if played:
                await push(context.bot, match_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)


# ── the private chat ──────────────────────────────────────────────────────────
def _open_button(label: str, go: str):
    from bot.handlers.miniapp import base_url

    origin = base_url()
    return btn(label, emoji_key="btn_spit_app", style=PRIMARY, web_app=WebAppInfo(url=f"{origin}/app/?go={go}")) if origin else None


def _how_text() -> str:
    parts = [f"{get_emoji('spit')} <b>تف‌بازی</b>\nسه تا بازی دونفره: دو تا فکری و یکی فقط برای خنده."]
    for g in spit_texts.GAMES.values():
        parts.append(f"<b>{g['title']}</b>\n" + "\n".join(f"• {line}" for line in g["how"]))
    parts.append(
        f"⏳ {spit_texts.TIMING}\n"
        f"{get_emoji('gift')} هر برد جلوی بازیکن واقعی جایزه داره: ۳ برد اول روز قوی‌ترن، از چهارم به بعد جایزه‌ی شانسی "
        f"({spitgame.EXTRA_DIAMONDS} الماس تا {constants.ENERGY_CAPS[spitgame.EXTRA_DIAMOND]} بار در روز، "
        f"{spitgame.EXTRA_ENERGY_N} انرژی تا {constants.ENERGY_CAPS[spitgame.EXTRA_ENERGY]} بار، خاکه‌ی فلز، "
        f"یا سطح تالار مهر × {spitgame.EXTRA_COINS_PER_HALL:,} طلا / × {spitgame.EXTRA_DNA_PER_HALL} دی‌ان‌ای).\n"
        f"{get_emoji('gift')} با هر حریف حداکثر <b>{spitgame.RIVAL_PRIZE_MAX}</b> جایزه می‌گیری؛ بعدش باید یکی دیگه پیدا کنی. "
        f"بعد از {spitgame.DAY_WINS} برد در روز هم دیگه جایزه‌ای نیست.\n"
        f"{get_emoji('trophy')} آخر هر هفته 3 نفری که بیشترین برد رو داشتن، جایزه‌ی هفتگی می‌گیرن.\n"
        f"{get_emoji('diamond')} با یه عضو جدید بازی کنی (اولین تف‌بازیش)، برد یا باخت، هر دوتون <b>{spitgame.NEWBIE_DIAMONDS}</b> الماس می‌گیرین.\n"
        "👥 توی گروه روی پیام حریف ریپلای کن و بنویس «تف‌بازی». بدون ریپلای، هر کی خواست میاد.\n"
        "👁 بقیه هم می‌تونن «تماشا» کنن و با ایموجی تشویق کنن."
    )
    return "\n\n".join(parts)


def _link_sync(tg_user, param: str) -> dict:
    out = {"ready": Creature.objects.filter(owner_id=tg_user.id).exists(), "open": False}
    if param[0] == "m":
        out["open"] = param[1:].isdecimal() and SpitMatch.objects.filter(id=int(param[1:]), status=SpitMatch.LIVE).exists()
        return out
    m = spitgame.by_code(param[1:])
    if m is not None:
        out.update({"from": lab_plain(m.a), "game": m.game, "mine": m.a_id == tg_user.id,
                    "open": m.status == SpitMatch.INVITE and bool(m.deadline and m.deadline > timezone.now())})
    return out


async def private_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«تف‌بازی» in the private chat, and the group's «راهنما» button."""
    button = _open_button("باز کردن تف‌بازی", "spit")
    rows = [[button]] if button else []
    rows.append([btn("دعوت رفیق توی هر چتی", emoji_key="btn_friends", style=BATTLE, switch_inline_query="")])
    rows.append([btn("آموزش: بازی با آیدی توی هر چتی", emoji_key="btn_tutorial", style=NAV, callback_data="tut:o:spit_inline")])
    week = await run_db(_week_text_sync, update.effective_user)
    await update.effective_message.reply_text(_how_text() + week, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))


def _week_text_sync(tg_user) -> str:
    """The weekly table under the help: the top 5, this player's place, the prizes, time left."""
    info = spitgame.week_info(tg_user.id)
    lines = [f"\n\n{get_emoji('trophy')} <b>جدول هفتگی تف‌بازی</b>"]
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for row in info["top"]:
        lines.append(f"{medals.get(row['rank'], str(row['rank']) + '.')} {html.escape(row['name'])}: {row['wins']} برد")
    if not info["top"]:
        lines.append("هنوز کسی این هفته نبرده. اولین نفر باش!")
    lines.append(f"تو: {info['wins']} برد" + (f" (رتبه‌ی {info['rank']})" if info["rank"] else ""))
    lines.append("جایزه‌ها:")
    for p in info["prizes"]:
        lines.append(f"{medals[p['rank']]} {p['coins']:,} طلا + {p['dna']:,} دی‌ان‌ای + {p['cards']} کارت سرعت {p['min']} دقیقه‌ای")
    left = info["left"]
    lines.append(f"⏳ {left // 86400} روز و {left % 86400 // 3600} ساعت تا آخر هفته · حداقل {info['min']} برد لازمه")
    return "\n".join(lines)


async def start_link(update: Update, context: ContextTypes.DEFAULT_TYPE, param: str, late: bool = False) -> bool:
    """`/start spit_<param>` (game.spitgame.parse_link). True = handled. `late` = a link whose
    first /start was stopped by the join gate or the first egg: only worth showing if it's
    still open."""
    if param == "how":
        await private_panel(update, context)
        return True
    info = await run_db(_link_sync, update.effective_user, param)
    message = update.effective_message
    if not info["ready"]:
        # no kaiju yet, so the Mini App would turn them away: they hatch one first
        context.user_data["pending_spit"] = param
        return False
    if late and not info["open"]:
        return False
    if param[0] == "m":
        text, button = f"{get_emoji('spit')} <b>تف‌بازی</b>\nبازیت آماده‌ست.", _open_button("رفتن به بازی", f"spit_{param}")
    elif not info["open"]:
        text, button = "این دعوت دیگه باز نیست. خودت یه تف‌بازی شروع کن!", _open_button("باز کردن تف‌بازی", "spit")
    else:
        title = spit_texts.GAMES[info["game"]]["title"]
        line = "این لینک دعوت خودته. برای رفیقت بفرستش." if info["mine"] else f"<b>{html.escape(info['from'])}</b> می‌خواد خیست کنه!"
        text = f"{get_emoji('spit')} <b>{title}</b>\n{line}\n{spit_texts.GAMES[info['game']]['tag']}"
        button = _open_button("باز کردن بازی", f"spit_{param}")
    if button is None:
        text += "\n\nمینی‌اپ الان در دسترس نیست. توی گروه بنویس «تف‌بازی»."
    await message.reply_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[button]]) if button else None)
    return True


async def send_started(context: ContextTypes.DEFAULT_TYPE, payload: dict) -> None:
    """A friend opened this player's invite link (the Mini App asked for it through the outbox)."""
    button = _open_button("رفتن به بازی", f"spit_m{payload['match_id']}")
    try:
        await context.bot.send_message(
            chat_id=payload["user_id"], parse_mode="HTML",
            text=f"{get_emoji('spit')} <b>{html.escape(payload['name'])} اومد!</b>\nتف‌بازی منتظر توئه؛ وقتی وارد بشی شروع می‌شه.",
            reply_markup=InlineKeyboardMarkup([[button]]) if button else None)
    except TelegramError:
        pass


# ── inline mode: «@bot» in any chat → the three games ─────────────────────────
# The invite is a picture card; the game itself is played in the Mini App (owner 2026-12-04: the
# match drawn as a chat message didn't look good). A message sent through inline mode belongs to
# the sender, not the bot, so Telegram shows neither premium emoji nor coloured buttons on it:
# the card carries its look in the picture and uses plain emoji.
# Nothing is saved when an invite is sent (the bot may not even be in that chat). The button
# carries the inviter, the game and when it was offered; the first tap of somebody else starts
# the match, and the card then only changes when the match starts and ends.
_INLINE_SHOWN: dict[str, str] = {}     # inline message → the caption it shows (skip equal edits)


def _stamp() -> int:
    return int(time.time() // 60)


def _pic(game: str, thumb: bool = False) -> str | None:
    from bot.handlers.miniapp import base_url

    from pathlib import Path

    origin = base_url()
    name = f"spit_inv_{game or 'all'}{'_t' if thumb else ''}.jpg"
    try:   # Telegram keeps a picture by its URL: a new file needs a new URL
        ver = int((Path(__file__).resolve().parents[2] / "telgame_site/mini/static/img" / name).stat().st_mtime)
    except OSError:
        ver = 0
    return f"{origin}/app/s/img/{name}?v={ver}" if origin else None


def _who(user) -> str:
    return f"<b>{html.escape(lab_plain(user))}</b>"


def _play_link(match_id: int, main_app: bool) -> str:
    return _link(f"m{match_id}", main_app)


def _key(rich: bool, label: str, glyph: str, emoji_key: str, role: str, **kw):
    """A button for the chat card. `rich` = the bot sends the message itself (guest mode): the
    owner's Premium icon and colour. Otherwise (inline mode, the sender's own message) Telegram
    drops the icon, so the glyph goes into the label; the colour still works."""
    if rich:
        return btn(label, emoji_key=emoji_key, style=role, **kw)
    from telegram import InlineKeyboardButton

    from game.button_style import resolve_style

    style = resolve_style(role, emoji_key)
    return InlineKeyboardButton(f"{glyph} {label}", **({"style": style} if style else {}), **kw)


def _rich_text(rich: bool, text: str) -> str:
    """Plain emoji → the owner's Premium ones, when the bot itself sends the card."""
    if not rich:
        return text
    from game.emoji import premiumize_html

    return premiumize_html(text)


def _inline_invite(user, game: str, rich: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    games = [game] if game else list(spit_texts.GAMES)
    stamp, tail = _stamp(), ":g" if rich else ""
    ask = spit_texts.pick_line(user.id + stamp, "ask", spit_texts.ASK_ALL).format(a=_who(user))
    lines = [f"💦 {ask}"]
    if game:
        lines.append(f"🎮 <b>{spit_texts.GAMES[game]['title']}</b>\n{spit_texts.GAMES[game]['tag']}")
    else:
        lines.append("\n".join(f"🎮 <b>{spit_texts.GAMES[g]['title']}</b>" for g in games) + "\nهر بازی رو بزنی، همون شروع می‌شه.")
    lines.append("📱 بازی توی مینی‌اپ انجام می‌شه.")
    keys = [_key(rich, spit_texts.GAMES[g]["title"] if len(games) > 1 else "قبول می‌کنم، بزن بریم!", "🎮", f"btn_spit_{g}", BATTLE,
                 callback_data=f"spit:iv:{user.id}:{g}:{stamp}{tail}") for g in games]
    rows = [[k] for k in keys]
    rows.append([_key(rich, "راهنما", "❓", "btn_help", NAV, url=_link("how")),
                 _key(rich, "بی‌خیال", "✖️", "btn_cancel", DANGER, callback_data=f"spit:ix:{user.id}{tail}")])
    return _rich_text(rich, "\n\n".join(lines)), InlineKeyboardMarkup(rows)


def _inline_card(m: SpitMatch, main_app: bool) -> tuple[str, InlineKeyboardMarkup]:
    """The card of a match that started on an inline invite: who plays, then who won."""
    text, markup = _inline_card_plain(m, main_app, bool(m.state.get("rich")))
    return _rich_text(bool(m.state.get("rich")), text), markup


def _inline_crowd_block(m: SpitMatch, rich: bool) -> tuple[str, list[list]]:
    """Spectator line + watch/cheer rows for an inline (or bot-posted guest) card."""
    n = spitgame.watcher_count(m)
    raw = (m.state or {}).get("cheers") if isinstance((m.state or {}).get("cheers"), list) else []
    cheers = [
        {"name": c.get("n") or "؟", "glyph": spit_texts.CHEERS.get(c.get("e"), "👏")}
        for c in raw if isinstance(c, dict)
    ]
    line = f"👁 تماشاگر: <b>{n}</b>"
    if cheers:
        bits = [f"{html.escape(c['name'])} {c['glyph']}" for c in cheers[-3:]]
        line += "\n📣 " + " · ".join(bits)
    mid = m.id
    watch_label = f"تماشا ({n})" if n else "تماشا"
    rows = [[_key(rich, watch_label, "👁", "btn_spit_me", NAV, callback_data=f"spit:watch:{mid}")]]
    items = list(spit_texts.CHEERS.items())
    # label empty when not rich so the button is just the emoji (not «🔥 🔥»)
    rows.append([
        _key(rich, glyph if rich else "", glyph, "btn_spit_box", LIST,
             callback_data=f"spit:cheer:{mid}:{key}")
        for key, glyph in items[:4]
    ])
    rows.append([
        _key(rich, glyph if rich else "", glyph, "btn_spit_box", LIST,
             callback_data=f"spit:cheer:{mid}:{key}")
        for key, glyph in items[4:]
    ])
    return line, rows


def _inline_card_plain(m: SpitMatch, main_app: bool, rich: bool) -> tuple[str, InlineKeyboardMarkup]:
    def B(label, **kw):   # «🎮 ورود به بازی» → the glyph, the words and a matching key/colour
        glyph, words = label.split(" ", 1)
        key, role = {"🎮": ("btn_spit_app", CONFIRM), "🔁": ("btn_spit_again", BATTLE), "❓": ("btn_help", NAV)}[glyph]
        return _key(rich, words, glyph, key, role, **kw)

    title = spit_texts.GAMES[m.game]["title"]
    if m.status == SpitMatch.OFF:
        text = f"💦 <b>{title}</b>\n" + ("یکی از شما به موقع نیومد؛ بازی شروع نشد." if m.why == "absent" else "این بازی لغو شد.")
        return text, InlineKeyboardMarkup([[B("🔁 یه دعوت دیگه", switch_inline_query_current_chat="")]])
    if spitgame.waiting(m):
        here = m.state["here"]
        late = [_who(u) for u, ok in ((m.a, here[0]), (m.b, here[1])) if not ok]
        crowd_line, crowd_rows = _inline_crowd_block(m, rich)
        text = (f"💦 <b>{title}</b>\n{crowd_line}\n\n{_who(m.b)} دعوت {_who(m.a)} رو قبول کرد 😈\n"
                "آب دهن‌ها آماده‌ست، کی اول خیس می‌شه؟\n\n"
                f"⏳ بازی با ورود هر دو نفر شروع می‌شه\nمنتظر: {' و '.join(late)}")
        return text, InlineKeyboardMarkup([[B("🎮 ورود به بازی", url=_play_link(m.id, main_app))]] + crowd_rows)
    if m.status == SpitMatch.LIVE:
        crowd_line, crowd_rows = _inline_crowd_block(m, rich)
        text = (f"💦 <b>{title}</b>\n{crowd_line}\n"
                f"{_who(m.a)} و {_who(m.b)} دارن توی مینی‌اپ همدیگه رو خیس می‌کنن!")
        return text, InlineKeyboardMarkup([[B("🎮 ورود به بازی", url=_play_link(m.id, main_app))]] + crowd_rows)
    crowd_line, crowd_rows = _inline_crowd_block(m, rich)
    bits = [f"🏆 <b>{title}</b>\n{crowd_line}" if m.winner_id else f"🤝 <b>{title}</b>\n{crowd_line}"]
    if m.winner_id:
        winner, loser = (m.a, m.b) if m.winner_id == m.a_id else (m.b, m.a)
        bits.append(f"{_who(winner)} برد و {_who(loser)} خیس خالی شد!")
    else:
        bits.append(f"{_who(m.a)} و {_who(m.b)} مساوی شدن. هر دو خیس!")
    prize = (m.state or {}).get("prize")
    if prize and m.winner_id:
        snap = {"prize": prize}
        bits.append(_prize_line(snap))
    cap = (m.state or {}).get("rival_cap")
    if cap:
        bits.append(_rival_cap_line({"rival_cap": cap}))
    text = "\n".join(bits)
    rows = [[B("🔁 یه دست دیگه", switch_inline_query_current_chat="")], [B("❓ راهنما", url=_link("how"))]]
    return text, InlineKeyboardMarkup(rows + crowd_rows)


def _inline_results_sync(tg_user) -> list | None:
    from telegram import InlineQueryResultPhoto

    user, _ = get_or_create_user(tg_user)
    if user.is_banned or _pic("") is None:
        return None
    out = []
    for g in [*spit_texts.GAMES, ""]:
        text, markup = _inline_invite(user, g)
        info = spit_texts.GAMES.get(g) or {"title": "هر سه بازی", "tag": "حریفت خودش انتخاب کنه کدوم بازی"}
        out.append(InlineQueryResultPhoto(
            id=g or "all", photo_url=_pic(g), thumbnail_url=_pic(g, thumb=True), photo_width=1280, photo_height=720,
            title=info["title"], description=info["tag"], caption=text, parse_mode="HTML", reply_markup=markup))
    return out


def _guest_result_sync(tg_user, game: str):
    from telegram import InlineQueryResultPhoto

    user, _ = get_or_create_user(tg_user)
    if user.is_banned or _pic(game) is None:
        return None
    text, markup = _inline_invite(user, game, rich=True)
    return InlineQueryResultPhoto(id=f"g{game or 'all'}", photo_url=_pic(game), thumbnail_url=_pic(game, thumb=True),
                                  photo_width=1280, photo_height=720, caption=text, parse_mode="HTML", reply_markup=markup)


async def on_guest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Guest mode (Bot API 10.0): somebody wrote the bot's @username in a chat it isn't in — a
    private chat between two friends, a group. The bot answers ONCE with the «تف‌بازی» invite,
    sent as ITSELF, so the owner's Premium emoji, icons and colours show (an inline-mode message
    is the sender's and loses them). Nothing else may see this update: every message handler
    would take it for an ordinary message in a chat the bot can't write to."""
    from telegram.ext import ApplicationHandlerStop

    msg = update.guest_message
    if msg is None:
        return
    try:
        if msg.guest_query_id and msg.from_user is not None and not msg.from_user.is_bot:
            result = await run_db(_guest_result_sync, msg.from_user, game_of(msg.text or msg.caption or ""))
            if result is not None:
                await context.bot.answer_guest_query(msg.guest_query_id, result)
    except TelegramError as exc:
        logger.warning("spit guest answer failed: %s", exc)
    raise ApplicationHandlerStop


async def on_inline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.inline_query
    if query is None or query.from_user is None or query.from_user.is_bot:
        return
    results = await run_db(_inline_results_sync, query.from_user)
    try:
        await query.answer(
            results or [], cache_time=30, is_personal=True,
            button=InlineQueryResultsButton(text="راهنمای تف‌بازی", start_parameter="spit_how"))
    except TelegramError as exc:   # a query older than ~10 s can't be answered any more
        logger.info("spit inline answer failed: %s", exc)


def _card_id(chat_id: int, message_id: int) -> str:
    """The «inline id» of a card the bot posted itself in a group (on_group_card): the same flow as
    a real inline message, edited by chat + message instead."""
    return f"@{chat_id}_{message_id}"   # (a real inline id is base64url: never starts with «@»)


async def _edit_inline(bot, inline_id: str, text: str, markup=None) -> None:
    """Change the card's caption (the picture stays). Raises TelegramError like any edit."""
    # Same caption can still need a keyboard refresh (watcher count on «تماشا»).
    if _INLINE_SHOWN.get(inline_id) == text and markup is None:
        return
    try:
        if inline_id.startswith("@"):
            chat_id, message_id = inline_id[1:].rsplit("_", 1)
            await bot.edit_message_caption(chat_id=int(chat_id), message_id=int(message_id), caption=text,
                                           parse_mode="HTML", reply_markup=markup)
        else:
            await bot.edit_message_caption(inline_message_id=inline_id, caption=text, parse_mode="HTML", reply_markup=markup)
    except BadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise
    _INLINE_SHOWN[inline_id] = text
    while len(_INLINE_SHOWN) > 5000:
        _INLINE_SHOWN.pop(next(iter(_INLINE_SHOWN)))


def _closed_text(why: str) -> str:
    return f"💦 <b>تف‌بازی</b>\n{_CLOSED[why]}"


async def _inline_tap(update: Update, context: ContextTypes.DEFAULT_TYPE, verb: str, parts: list[str]) -> None:
    query, user = update.callback_query, update.effective_user
    inline_id, inviter_id, rich = query.inline_message_id, int(parts[2]), parts[-1] == "g"
    if not inline_id and query.message is not None:   # a card the bot posted itself (on_group_card)
        inline_id = _card_id(query.message.chat_id, query.message.message_id)
    if not inline_id:
        logger.warning("spit %s tap without an inline message id: %s", verb, query.data)
        await query.answer()
        return
    if verb == "ix":
        if user.id != inviter_id:
            await query.answer("فقط کسی که دعوت کرده می‌تونه لغوش کنه.", show_alert=True)
            return
        if await run_db(lambda: SpitMatch.objects.filter(inline_id=inline_id).exists()):   # a stale button
            await query.answer("بازی روی این دعوت شروع شده.", show_alert=True)
            return
        await query.answer("دعوت بسته شد.")
        try:
            await _edit_inline(context.bot, inline_id, _rich_text(rich, _closed_text("cancel")))
        except TelegramError:
            pass
        return
    game, stamp = parts[3], int(parts[4])
    if _stamp() - stamp > spitgame.INLINE_SECONDS // 60:
        await query.answer("این دعوت قدیمی شده. خودت یه تف‌بازی تازه بفرست!", show_alert=True)
        if user.id != inviter_id:
            try:
                await _edit_inline(context.bot, inline_id, _rich_text(rich, _closed_text("late")))
            except TelegramError:
                pass
        return
    try:
        match_id, my_name = await run_db(_inline_accept_sync, user, inviter_id, game, inline_id, rich)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    # straight into the match when the bot has a main Mini App (BotFather), else to the private
    # chat, which answers with the button that opens it (two more steps for the guest)
    urls = [_link(f"m{match_id}", True)] if _main_app(context.bot) else []
    for url in urls + [_link(f"m{match_id}")]:   # (Telegram may refuse a startapp link here)
        try:
            await query.answer(url=url)
            break
        except TelegramError:
            continue
    else:
        try:
            await query.answer("بازی شروع شد! «ورود به بازی» رو بزن.")
        except TelegramError:
            pass
    await push(context.bot, match_id)
    await send_started(context, {"user_id": inviter_id, "match_id": match_id, "name": my_name})


def _group_card_sync(tg_user, game: str):
    user, _ = get_or_create_user(tg_user)
    if user.is_banned or _pic(game) is None:
        return None
    return _inline_invite(user, game, rich=True)


async def on_group_card(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A «@bot» invite in a group the bot is in (owner 2026-12-06: «نه دکمه نه متنش ایموجی پرمیوم
    نیست»). An inline message is the sender's, so Telegram drops the Premium emoji, icons and
    colours, and guest mode only answers where the bot isn't a member. So here the bot posts the
    same card ITSELF, with the Premium look, and it plays exactly like the inline one (_card_id):
    - the sender's inline card (via this bot): replaced, if the bot may delete it (else it stays);
    - «@bot» or «@bot دوربرد» sent as a plain message: answered with the card."""
    message, user, bot = update.effective_message, update.effective_user, context.bot
    if message is None or user is None or user.is_bot or user.id == _ANON:
        return
    if message.via_bot is not None:
        if message.via_bot.id != bot.id or message.reply_markup is None:
            return
        datas = [b.callback_data or "" for row in message.reply_markup.inline_keyboard for b in row]
        games = [d.split(":")[3] for d in datas if d.startswith(f"spit:iv:{user.id}:")]
        if not games:
            return
        game = games[0] if len(games) == 1 else ""
        replace = True
    else:
        text = (message.text or "").strip()
        head, _sep, rest = text.partition(" ")
        if not bot.username or head.lower() != f"@{bot.username.lower()}":
            return
        game, replace = game_of(rest), False
    now = time.monotonic()
    if now - _invited_at.get(user.id, -INVITE_GAP) < INVITE_GAP / 3 or not _may_send(message.chat_id, WORD_LIMIT):
        return
    card = await run_db(_group_card_sync, user, game)
    if card is None:
        return
    if replace:
        try:
            await message.delete()
        except TelegramError:   # no right to delete it: the sender's own card keeps working
            return
    _invited_at[user.id] = now
    caption, markup = card
    try:
        await bot.send_photo(message.chat_id, _pic(game), caption=caption, parse_mode="HTML", reply_markup=markup,
                             message_thread_id=message.message_thread_id if message.is_topic_message else None,
                             reply_to_message_id=None if replace else message.message_id,
                             allow_sending_without_reply=True)
    except TelegramError as exc:
        logger.warning("spit group card failed: %s", exc)
        return
    if not replace:   # «@bot تف‌بازی» must not also start a group invite through the group words
        from telegram.ext import ApplicationHandlerStop

        raise ApplicationHandlerStop


def _inline_accept_sync(tg_user, inviter_id: int, game: str, inline_id: str, rich: bool = False) -> tuple[int, str]:
    user, _ = get_or_create_user(tg_user)
    m = spitgame.accept_inline(inviter_id, user, game, inline_id, rich)
    return m.id, lab_plain(user)


# ── jobs ──────────────────────────────────────────────────────────────────────
async def spit_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        stale = await run_db(spitgame.tick)
    except Exception:  # noqa: BLE001 — a failed look must not stop the job
        logger.exception("spit tick failed")
        return
    for match_id in stale:
        await push(context.bot, match_id)
    _tidy()


async def prune_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_db(spitgame.prune)


async def week_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pays last week's top 3 once the week has turned, and tells them."""
    import asyncio

    try:
        paid = await run_db(spitgame.settle_due_week)
    except Exception:  # noqa: BLE001 — a settle hiccup must not stop the job queue
        logger.exception("spit week settle failed")
        return
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for uid, rank, wins, p in paid:
        text = (f"{get_emoji('spit')} <b>جدول هفتگی تف‌بازی</b>\n\n"
                f"{medals[rank]} با {wins} برد، نفر {_NTH_RANK[rank]} هفته شدی!\n"
                f"{get_emoji('gift')} جایزه‌ت: {get_emoji('coin')} <b>{p['coins']:,}</b> طلا · {get_emoji('dna')} <b>{p['dna']:,}</b> دی‌ان‌ای"
                f" · {get_emoji('speedup')} <b>{p['cards']}</b> کارت سرعت {p['min']} دقیقه‌ای")
        try:
            await context.bot.send_message(chat_id=uid, text=text, parse_mode="HTML")
        except TelegramError:
            pass
        await asyncio.sleep(0.05)


_NTH_RANK = {1: "اول", 2: "دوم", 3: "سوم"}


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(
        on_tap, pattern=r"^spit:(?:go:\d{1,15}:(?:hide|far|luck)|(?:no|again|me):\d{1,15}|(?:lie|wind|redo|ok):\d{1,15}:\d{1,2}|"
                r"[cnb]:\d{1,15}:\d{1,2}:\d{1,2}|iv:\d{1,15}:(?:hide|far|luck):\d{1,10}(?::g)?|ix:\d{1,15}(?::g)?)$"))
    application.add_handler(InlineQueryHandler(on_inline))
    # before everything, metrics included: a guest message must reach no other handler
    from telegram.ext import TypeHandler

    application.add_handler(TypeHandler(Update, on_guest), group=-90)
    # a «@bot» invite in a group the bot is in: its own Premium card instead (no catch-all in -8)
    from telegram.ext import MessageHandler, filters

    application.add_handler(MessageHandler(filters.ChatType.GROUPS & (filters.VIA_BOT | filters.Regex(r"^@\w+")), on_group_card),
                            group=-8)
    if application.job_queue is not None:
        application.job_queue.run_repeating(spit_job, interval=JOB_SECONDS, first=15, name="spit_job")
        application.job_queue.run_repeating(prune_job, interval=86400, first=1800, name="spit_prune")
        application.job_queue.run_repeating(week_job, interval=1800, first=120, name="spit_week")

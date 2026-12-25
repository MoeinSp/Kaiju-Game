"""Live messages (owner 2026-12-24: «تایمرهای زنده، پیام‌های ادیت شوند … همه‌ی پیامای ربات زنده‌تر»).

A message that changes in front of the player: a countdown, a spinning wheel, a fight round by round. It is
done by editing the tapped message, so it works in EVERY Telegram, old and unofficial ones too; nothing here
is needed for the game itself. The rules:
  • the result is already saved before the first frame: a frame may fail, the result may not be lost;
  • private chats only (a group would be flooded);
  • one show per message: any tap on it ends the show at once (`touched`), and a frame that is on its way is
    waited for, so an old frame never lands on top of the screen the player just opened;
  • somebody who does the same thing again and again gets one short frame, not the whole show;
  • when the whole bot is busy the frames are left out."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque

from telegram import Update
from telegram.error import RetryAfter, TelegramError
from telegram.ext import ContextTypes, TypeHandler

from bot.focus import decorate

logger = logging.getLogger(__name__)
ENABLED = True           # the tests switch it off: nothing sleeps there
PER_SECOND = 12          # frames of the whole bot (Telegram allows about 30 calls a second)
AGAIN = 60               # the same show within this many seconds is cut to its last frame
TICK_FOR = 45            # how long an opened timer keeps ticking
MAX_TICKERS = 25

_shows: dict[tuple[int, int], "Show"] = {}
_sent: deque[float] = deque()
_quiet_until = 0.0
_tickers: set[asyncio.Task] = set()


class Show:
    def __init__(self, message):
        self.message, self.key = message, (message.chat_id, message.message_id)
        self.alive, self.lock = True, asyncio.Lock()
        old = _shows.get(self.key)
        if old is not None:
            old.alive = False
        _shows[self.key] = self

    def end(self) -> None:
        self.alive = False
        if _shows.get(self.key) is self:
            del _shows[self.key]

    async def frame(self, text: str, markup=None) -> bool:
        """One edit. False = the show is over (tapped, refused, or the bot is busy)."""
        from bot.utils import premiumize_html, safe_truncate_html

        async with self.lock:
            if not self.alive or not _room():
                return False
            text = premiumize_html(text)
            try:
                if getattr(self.message, "photo", None):
                    await self.message.edit_caption(caption=safe_truncate_html(text, 1024), parse_mode="HTML", reply_markup=markup)
                else:
                    await self.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
            except RetryAfter as exc:
                _hush(exc.retry_after)
                return False
            except TelegramError as exc:
                if "not modified" not in str(exc).lower():
                    logger.debug("live frame: %s", exc)
                    return False
            return True


def _seconds(value) -> float:
    return value.total_seconds() if hasattr(value, "total_seconds") else float(value)


def _hush(retry_after) -> None:
    global _quiet_until
    _quiet_until = time.monotonic() + min(60.0, _seconds(retry_after) + 1)


def _room() -> bool:
    now = time.monotonic()
    while _sent and now - _sent[0] > 1:
        _sent.popleft()
    if now < _quiet_until or len(_sent) >= PER_SECOND:
        return False
    _sent.append(now)
    return True


_FX = {"chest": "box", "mugen": "tower"}   # a show's key → its switch in «تنظیمات» (game/fx.py), where they differ


async def off(update, name: str) -> bool:
    """The player switched this animation (or long message) off."""
    return await _off_for(getattr(getattr(update, "effective_user", None), "id", None), name)


async def _off_for(user_id, name: str) -> bool:
    from bot.utils import run_db
    from game import fx

    name = _FX.get(name, name)
    if user_id is None or name not in fx.SWITCHES:
        return False
    try:
        return await run_db(fx.is_off, user_id, name)
    except Exception:  # noqa: BLE001 — a preference that can't be read never stops the game
        logger.warning("animation switch", exc_info=True)
        return False


def message_of(update):
    query = getattr(update, "callback_query", None)
    return getattr(query, "message", None)


def possible(update) -> bool:
    """A tapped message of a private chat that can be edited."""
    message = message_of(update)
    return bool(ENABLED and message is not None and hasattr(message, "edit_text")
                and getattr(getattr(message, "chat", None), "type", None) == "private")


async def play(update, context, frames: list[str], *, step: float = 0.9, key: str = "", fx: str = "") -> None:
    """Show `frames` one after another on the tapped message. The caller then sends the result. `fx` = the switch
    of a show without a `key`."""
    if not frames or not possible(update) or await off(update, fx or key):
        return
    if key:
        seen = context.user_data.setdefault("live_seen", {})
        now, last = time.monotonic(), seen.get(key)
        seen[key] = now
        if last is not None and now - last < AGAIN:
            frames, step = frames[-1:], min(step, 0.6)
    show = Show(message_of(update))
    try:
        for text in frames:
            if not await show.frame(text):
                return
            await asyncio.sleep(step)
    finally:
        show.end()


async def countdown(update, seconds: float, render) -> bool:
    """Second by second to zero on the tapped message; `render(left)` → (text, keyboard). True = ran to the
    end (or switched off), False = the player tapped something on it meanwhile (their screen is already there)."""
    if not possible(update) or await off(update, "timer"):
        return True
    show, end = Show(message_of(update)), time.monotonic() + seconds
    try:
        while (left := end - time.monotonic()) > 0:
            text, markup = render(max(1, round(left)))
            await show.frame(text, decorate(markup))
            await asyncio.sleep(max(0.05, min(1.0, left)))
            if not show.alive:
                return False
        return True
    finally:
        show.end()


def tick(update, sent, seconds: float, render, done=None) -> None:
    """Let an opened timer run for a while without keeping the handler: `render(clock)` → (text, keyboard)
    with the clock as text; clock None = the resting text. `done` gives the card for the moment it reaches zero."""
    message = sent if hasattr(sent, "edit_text") else message_of(update)
    if (not ENABLED or seconds <= 0 or message is None or len(_tickers) >= MAX_TICKERS
            or getattr(getattr(message, "chat", None), "type", None) != "private"):
        return
    task = asyncio.create_task(_tick(message, seconds, render, done, getattr(getattr(update, "effective_user", None), "id", None)))
    _tickers.add(task)
    task.add_done_callback(_tickers.discard)


async def _tick(message, seconds, render, done, user_id=None) -> None:
    if await _off_for(user_id, "timer"):
        return
    show, now = Show(message), time.monotonic()
    end, stop = now + seconds, now + TICK_FOR
    try:
        while show.alive:
            left = end - time.monotonic()
            if left <= 0:
                if done is not None:
                    text, markup = done()
                    await show.frame(text, decorate(markup))
                return
            if time.monotonic() >= stop and left > 15:
                text, markup = render(None)
                await show.frame(text, decorate(markup))
                return
            await asyncio.sleep(1 if left <= 15 else 3)
            text, markup = render(clock(end - time.monotonic()))
            await show.frame(text, decorate(markup))
    except Exception:  # noqa: BLE001 — a ticking clock is decoration
        logger.debug("ticker stopped", exc_info=True)
    finally:
        show.end()


def stop(message) -> None:
    show = _shows.get((message.chat_id, message.message_id))
    if show is not None:
        show.end()


async def touched(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Before every tap: whatever is playing on that message is over."""
    message = message_of(update)
    show = _shows.get((message.chat_id, message.message_id)) if hasattr(message, "chat_id") else None
    if show is not None:
        show.end()
        async with show.lock:   # a frame that is already on its way lands first
            pass


# ── pieces ───────────────────────────────────────────────────────────────────
def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def at(seconds: float) -> str:
    """When a timer ends, in the reader's own time zone (Telegram draws it; an old app shows our text)."""
    import datetime

    from django.utils import timezone

    when = timezone.localtime(timezone.now() + datetime.timedelta(seconds=max(0, seconds)))
    return f'<tg-time unix="{int(when.timestamp())}" format="{"wt" if seconds > 72000 else "t"}">{when:%H:%M}</tg-time>'


def bar(share: float, width: int = 10) -> str:
    full = max(0, min(width, round(share * width)))
    return "▰" * full + "▱" * (width - full)


_BUILD = ("پی‌ریزی…", "دیوارها داره بالا میاد…", "سقفش رفت بالا…", "دستگاه‌ها دارن وصل می‌شن…", "آخرین پیچ‌ها…")


def building_frame(label: str, level: int, left: int, total: int) -> str:
    share = max(0.0, min(1.0, 1 - left / max(1, total)))
    verb = "داره ساخته می‌شه" if level <= 1 else f"داره می‌ره سطح <code>{level}</code>"
    return (f"🏗 <b>{label}</b> {verb}\n\n<code>{bar(share)}</code> <code>{round(share * 100)}%</code>\n"
            f"🔨 {_BUILD[min(len(_BUILD) - 1, int(share * len(_BUILD)))]}\n\n⏱ <b><code>{left}</code> ثانیه</b>")


def chest_frame(name: str, left: int, total: int) -> str:
    return (f"🔐 <b>قفل «{name}» داره باز می‌شه…</b>\n\n<code>{bar(1 - left / max(1, total))}</code>\n"
            f"⏱ <b><code>{left}</code> ثانیه</b>")


def chest_open(name: str) -> list[str]:
    return [f"📦 <b>«{name}» داره می‌لرزه…</b>", "💥 <b>قفلش شکست!</b>\n✨ یه نور از لای درش بیرون می‌زنه…"]


_GLOW = {"common": "سفید ⚪️", "rare": "آبی 🔵", "epic": "بنفش 🟣", "legendary": "طلایی 🟡", "mythic": "سرخ 🔴"}


def box_open(label: str, rarity: str | None = None) -> list[str]:
    light = f"یه نور {_GLOW[rarity]} از توش می‌زنه بیرون!" if rarity in _GLOW else "یه چیزی اون تو برق می‌زنه!"
    return [f"📦 <b>{label}</b>\n\nدرش داره باز می‌شه…", f"✨ <b>{light}</b>"]


_HITS = ("پنجه کشید", "با تمام وزنش پرید", "دندون نشون داد و گاز گرفت", "با دمش کوبید", "یه مشت سنگین زد", "ضربه‌ی دو تیکه زد")


def fight(me: str, rival: str, mine: float, theirs: float, rng: random.Random | None = None) -> list[str]:
    """Three moments of a fight that is already decided; `mine` / `theirs` = health left at the end, percent."""
    rng = rng or random.Random()
    mine, theirs = max(0, min(100, mine)), max(0, min(100, theirs))

    def card(a: float, b: float, line: str) -> str:
        return (f"⚔️ <b>{me}</b> در برابر <b>{rival}</b>\n\n🟢 {me}\n<code>{bar(a / 100)}</code> <code>{round(a)}%</code>\n"
                f"🔴 {rival}\n<code>{bar(b / 100)}</code> <code>{round(b)}%</code>\n\n{line}")

    first, second = rng.sample(_HITS, 2)
    a1, b1 = 100 - (100 - mine) * .3, 100 - (100 - theirs) * .4
    a2, b2 = 100 - (100 - mine) * .75, 100 - (100 - theirs) * .7
    return [card(100, 100, "🔔 <b>نبرد شروع شد!</b>"), card(a1, b1, f"💥 <b>{me}</b> {first}!"),
            card(a2, b2, f"🩸 <b>{rival}</b> {second}! ضربه‌ی آخر…")]


def wheel(labels: list[str], index: int) -> list[str]:
    """The strip of slices running past the pointer, slower and slower, one before the prize at the end."""
    n = len(labels)

    def card(i: int, line: str) -> str:
        return (f"🎡 <b>{line}</b>\n\n▫️ {labels[(i - 1) % n]}\n👉 <b>{labels[i % n]}</b>\n▫️ {labels[(i + 1) % n]}")

    return [card(index - 11, "بچرخ بچرخ!"), card(index - 6, "داره می‌چرخه…"), card(index - 3, "داره آروم می‌شه…"),
            card(index - 1, "یه خونه‌ی دیگه…")]


def register(application) -> None:
    application.add_handler(TypeHandler(Update, touched), group=-88)

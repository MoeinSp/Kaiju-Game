from __future__ import annotations

import html
from dataclasses import dataclass

from asgiref.sync import sync_to_async
from telegram.error import BadRequest, RetryAfter

from game import constants
from game.emoji import get_emoji, premiumize_html


@dataclass(frozen=True)
class RichHtml:
    """Body for Telegram ``sendRichMessage`` / ``editMessageText(rich_message=...)``.

    Ordinary ``parse_mode=HTML`` cannot render ``<table>``; rich messages can.
    """

    html: str

    def __str__(self) -> str:
        return self.html

    def __radd__(self, note: str) -> RichHtml:
        """``note + card`` works for a rich card too: many handlers write it that way."""
        return prepend_to_body(note, self)


def prepend_to_body(prefix: str, body: str | RichHtml) -> str | RichHtml:
    """Stick an HTML note in front of a normal or rich card body."""
    if not prefix:
        return body
    if isinstance(body, RichHtml):
        frag = prefix.strip().replace("\n", "<br/>")
        return RichHtml(f"<p>{frag}</p>\n{body.html}")
    return prefix + body


async def bot_send_rich(
    bot, chat_id: int, rich: RichHtml, *, reply_markup=None, reply_to_message_id: int | None = None,
):
    data: dict = {
        "chat_id": chat_id,
        "rich_message": {"html": rich.html, "is_rtl": True},
    }
    if reply_markup is not None:
        data["reply_markup"] = reply_markup
    if reply_to_message_id:
        data["reply_parameters"] = {"message_id": reply_to_message_id}
    return await bot._post("sendRichMessage", data)


async def bot_edit_rich(
    bot, chat_id: int, message_id: int, rich: RichHtml, *, reply_markup=None,
):
    data: dict = {
        "chat_id": chat_id,
        "message_id": message_id,
        "rich_message": {"html": rich.html, "is_rtl": True},
    }
    if reply_markup is not None:
        data["reply_markup"] = reply_markup
    return await bot._post("editMessageText", data)


def html_table(headers: list[str], rows: list[list[str]], *, compact: bool = True) -> str:
    """Build a Rich Message ``<table>``. Cell contents may already contain inline HTML."""
    attrs = " bordered striped" + (" compact" if compact else "")
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
        for row in rows
    )
    return f"<table{attrs}><tr>{head}</tr>{body}</table>"


def rich_page(caption_html: str, *blocks: str) -> RichHtml:
    """Caption paragraph + zero or more blocks (usually ``html_table``)."""
    parts = [f"<p>{caption_html}</p>"] if caption_html else []
    parts.extend(b for b in blocks if b)
    return RichHtml("\n".join(parts))


def mission_reward_text(m: dict) -> str:
    """One mission's payout, formatted. Lives here rather than in a handler so
    every screen that shows missions (private/group/battle) renders the same
    thing — a mission can pay coins, دی‌ان‌ای and a speed-up card, and it's easy to
    forget one of them when each screen formats its own."""
    parts = [f"{get_emoji('coin')} {m['coins']:,}"]
    if m.get("dna"):
        parts.append(f"{get_emoji('dna')} {m['dna']:,}")
    if m.get("diamonds"):
        parts.append(f"{get_emoji('diamond')} {m['diamonds']:,}")
    if m.get("capsule"):
        tier, count = m["capsule"]
        cap = constants.XP_CAPSULES[tier]
        parts.append(f"{cap['emoji']} {count} {cap['label']}")
    if m.get("speedup"):
        # "+⏱ ۳۰ دقیقه" read as "this mission takes 30 minutes" or "you have 30
        # minutes left". Naming the item and what it does removes both readings.
        parts.append(f"⏱ 1 کارت سرعت {constants.speedup_plain_label(m['speedup'])}")
    if m.get("points"):
        parts.append(f"⭐ {m['points']} امتیاز هفتگی")
    return " · ".join(parts)


def _run_db_sync(func, args, kwargs):
    # Each pool thread keeps its own Django DB connection; drop any that Postgres
    # has since closed (idle-timeout) so a reused thread never hits a stale socket.
    from django.db import close_old_connections

    close_old_connections()
    try:
        return func(*args, **kwargs)
    finally:
        close_old_connections()


_QUIET_BAD_REQUEST = (
    "query is too old",
    "message is not modified",
    "not enough rights",
    "need administrator rights",
    "have no rights to send",
    "chat not found",
    "bot was kicked",
    "bot is not a member",
    "message to edit not found",
    "message can't be edited",
    "message to delete not found",
    "message can't be deleted",
    "group chat was upgraded",
    "topic_closed",
    "chat_write_forbidden",
)


def quiet_telegram_error(err: BaseException) -> bool:
    """True for Telegram delivery failures that are not a game bug."""
    from telegram.error import BadRequest, Forbidden

    if isinstance(err, Forbidden):
        return True
    if isinstance(err, BadRequest):
        low = str(err).lower()
        return any(bit in low for bit in _QUIET_BAD_REQUEST)
    return False


async def run_db(func, *args, **kwargs):
    """Runs a synchronous Django-ORM function off the event loop and awaits its result.

    thread_sensitive=False deliberately: it runs on a real thread POOL so many
    players' DB work executes in parallel. The old thread_sensitive=True funnelled
    EVERY query bot-wide onto one worker thread (a leftover from the SQLite dev DB) —
    on the Postgres production DB that just serialised everyone and made the bot feel
    slow under load. Postgres handles concurrent connections fine; per-transaction
    locking (select_for_update in the money paths) keeps writes correct."""
    return await sync_to_async(_run_db_sync, thread_sensitive=False)(func, args, kwargs)


import asyncio
import atexit
import json
import logging
import os
import re
import threading
from contextvars import ContextVar
from pathlib import Path
from telegram import InlineKeyboardMarkup, InputMediaPhoto

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets" / "images"
FILE_ID_CACHE_FILE = ASSETS_DIR / "telegram_file_ids.json"

_FILE_ID_CACHE: dict[str, str] = {}
_CACHE_LOADED = False


def _get_cache_token_prefix() -> str:
    try:
        from config import BOT_TOKEN
        return BOT_TOKEN.split(":")[0] if ":" in str(BOT_TOKEN) else "default"
    except Exception:
        return "default"


def _load_file_id_cache():
    global _FILE_ID_CACHE, _CACHE_LOADED
    if _CACHE_LOADED:
        return
    try:
        if FILE_ID_CACHE_FILE.exists():
            with open(FILE_ID_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                prefix = _get_cache_token_prefix()
                if isinstance(data, dict):
                    if prefix in data and isinstance(data[prefix], dict):
                        _FILE_ID_CACHE = data[prefix]
                    elif all(isinstance(v, str) for v in data.values()):
                        # Backward compatibility if root is a flat dict
                        _FILE_ID_CACHE = data
                    else:
                        _FILE_ID_CACHE = {}
    except Exception as e:
        logger.warning("Failed to load telegram_file_ids.json: %s", e)
        _FILE_ID_CACHE = {}
    _CACHE_LOADED = True


def _save_file_id_cache():
    try:
        FILE_ID_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if FILE_ID_CACHE_FILE.exists():
            try:
                with open(FILE_ID_CACHE_FILE, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    if isinstance(raw, dict):
                        data = raw
            except Exception:
                data = {}
        prefix = _get_cache_token_prefix()
        data[prefix] = _FILE_ID_CACHE
        with open(FILE_ID_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning("Failed to save telegram_file_ids.json: %s", e)


def _to_rel_asset_key(path: str) -> str:
    try:
        p = Path(path).resolve()
        assets_p = ASSETS_DIR.resolve()
        return str(p.relative_to(assets_p)).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


# ── persistent runtime layer ─────────────────────────────────────────────────
# The JSON above ships INSIDE the image, so every file_id the bot learned at runtime was
# thrown away on each deploy and every picture had to be re-uploaded (300–450KB each)
# the first time anyone opened that screen again — the "bot is slow after an update"
# effect. This second layer lives on the mounted backups volume, so it survives deploys.
# Each entry also remembers the file's size: if the artwork at that path is regenerated,
# the size no longer matches and the stale file_id is ignored instead of showing old art.
#
# Production stall 2026-11-13: the file had grown to 42k entries / 6MB (one-off loot-box
# composites never reused) and EVERY store/invalidate re-read and re-wrote all of it on the
# event loop — the bot sat at 100% CPU and replied minutes late. Now: the file is read once,
# writes are batched on a background timer (at most every _RUNTIME_SAVE_EVERY seconds),
# one-off pictures aren't remembered, and the map is an LRU capped at _RUNTIME_MAX.
_RUNTIME_IDS: dict[str, list] = {}
_RUNTIME_OTHER: dict = {}          # other bots' sections of the shared file, written back as-is
_RUNTIME_LOADED = False
_RUNTIME_MAX = 8000
_RUNTIME_SAVE_EVERY = 30.0
_RUNTIME_LOCK = threading.Lock()
_RUNTIME_TIMER: threading.Timer | None = None
# composites made for one moment (a loot-box opening): their file_id is never asked for again
_RUNTIME_SKIP = ("cache/loot_batch_",)


def _runtime_cache_file() -> Path | None:
    base = os.environ.get("BACKUP_DIR")
    if not base:
        return None
    d = Path(base)
    return d / "telegram_file_ids_runtime.json" if d.is_dir() else None


def _trim_runtime_locked() -> None:
    overflow = len(_RUNTIME_IDS) - _RUNTIME_MAX
    if overflow > 0:
        for key in list(_RUNTIME_IDS)[:overflow]:   # oldest first (insertion order = LRU order)
            _RUNTIME_IDS.pop(key, None)


def _load_runtime_ids() -> None:
    global _RUNTIME_IDS, _RUNTIME_OTHER, _RUNTIME_LOADED
    if _RUNTIME_LOADED:
        return
    _RUNTIME_LOADED = True
    f = _runtime_cache_file()
    if f is None or not f.exists():
        return
    try:
        with open(f, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return
        prefix = _get_cache_token_prefix()
        mine = data.pop(prefix, None)
        _RUNTIME_OTHER = data
        if isinstance(mine, dict):
            kept = {k: v for k, v in mine.items()
                    if isinstance(v, list) and len(v) == 2 and not k.startswith(_RUNTIME_SKIP)}
            with _RUNTIME_LOCK:
                _RUNTIME_IDS = kept
                _trim_runtime_locked()
            if len(_RUNTIME_IDS) != len(mine):
                _save_runtime_ids()   # write the slimmed file once
    except Exception as e:  # noqa: BLE001 — a corrupt cache must never break sending
        logger.warning("Failed to load runtime file_id cache: %s", e)
        _RUNTIME_IDS = {}


def _flush_runtime_ids() -> None:
    """Write the runtime cache now (timer thread / exit). Never on the event loop."""
    global _RUNTIME_TIMER
    f = _runtime_cache_file()
    with _RUNTIME_LOCK:
        _RUNTIME_TIMER = None
        snapshot = dict(_RUNTIME_IDS)
    if f is None:
        return
    try:
        data = dict(_RUNTIME_OTHER)
        data[_get_cache_token_prefix()] = snapshot
        tmp = f.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, f)  # atomic: a crash mid-write can't leave a half file
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to save runtime file_id cache: %s", e)


def _save_runtime_ids() -> None:
    """Schedule a write; many stores within the window cost one write."""
    global _RUNTIME_TIMER
    if _runtime_cache_file() is None:
        return
    with _RUNTIME_LOCK:
        if _RUNTIME_TIMER is not None:
            return
        _RUNTIME_TIMER = threading.Timer(_RUNTIME_SAVE_EVERY, _flush_runtime_ids)
        _RUNTIME_TIMER.daemon = True
        _RUNTIME_TIMER.start()


def _flush_runtime_at_exit() -> None:
    if _RUNTIME_TIMER is not None:
        _RUNTIME_TIMER.cancel()
        _flush_runtime_ids()


atexit.register(_flush_runtime_at_exit)


def _file_sig(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def get_cached_file_id(path: str) -> str | None:
    _load_file_id_cache()
    _load_runtime_ids()
    key = _to_rel_asset_key(path)
    entry = _RUNTIME_IDS.get(key)
    if entry is not None:
        with _RUNTIME_LOCK:   # LRU: a used picture moves to the young end
            if _RUNTIME_IDS.pop(key, None) is not None:
                _RUNTIME_IDS[key] = entry
        # a size mismatch means the picture at this path was replaced — re-upload it
        # (and don't fall back to the bundled id either, which would be just as stale)
        return entry[0] if entry[1] == _file_sig(path) else None
    return _FILE_ID_CACHE.get(key)


def store_cached_file_id(path: str, file_id: str) -> None:
    if not path or not file_id:
        return
    _load_file_id_cache()
    _load_runtime_ids()
    key = _to_rel_asset_key(path)
    if _runtime_cache_file() is not None:
        if key.startswith(_RUNTIME_SKIP):
            return
        entry = [file_id, _file_sig(path)]
        if _RUNTIME_IDS.get(key) != entry:
            with _RUNTIME_LOCK:
                _RUNTIME_IDS.pop(key, None)
                _RUNTIME_IDS[key] = entry
                _trim_runtime_locked()
            _save_runtime_ids()
        return
    # no persistent volume (local dev) → the original in-image cache
    if _FILE_ID_CACHE.get(key) != file_id:
        _FILE_ID_CACHE[key] = file_id
        _save_file_id_cache()


def invalidate_cached_file_id(path: str) -> None:
    _load_file_id_cache()
    _load_runtime_ids()
    key = _to_rel_asset_key(path)
    if key in _RUNTIME_IDS:
        with _RUNTIME_LOCK:
            _RUNTIME_IDS.pop(key, None)
        _save_runtime_ids()
    if key in _FILE_ID_CACHE:
        del _FILE_ID_CACHE[key]
        _save_file_id_cache()


_TAG_RE = re.compile(r"<[^>]+>")


def alert_text(exc_or_text, limit: int = 200) -> str:
    """Text safe for `query.answer(..., show_alert=True)`: a callback alert is plain
    text capped at 200 chars. GameError messages are written for HTML screens, so they
    may carry <b>/<tg-emoji> tags or run long — Telegram then REJECTS the answer and the
    button looks dead. Strip the tags, unescape entities, and trim."""
    text = html.unescape(_TAG_RE.sub("", str(exc_or_text))).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


_ANSWERED_QUERIES: dict[str, None] = {}  # insertion-ordered, trimmed below


def install_answer_guard() -> None:
    """Telegram shows only the FIRST answer to a callback query. Many handlers answer
    early (to stop the spinner) and then, on a GameError, answer AGAIN with an alert —
    which the client silently drops, so the button just looked dead (no «طلا کافی نداری»,
    no «این انتقام دیگه در دسترس نیست», …). With this guard a second answer that carries
    an alert is delivered as a normal message in the chat instead; a second plain toast
    is skipped. Patched on the class: PTB objects are frozen per instance."""
    from telegram import CallbackQuery

    if getattr(CallbackQuery.answer, "_guarded", False):
        return
    original = CallbackQuery.answer

    async def answer(self, text=None, show_alert=None, *args, **kwargs):
        if self.id in _ANSWERED_QUERIES:
            if text and show_alert and self.message is not None:
                try:
                    await self.get_bot().send_message(self.message.chat.id, alert_text(text, 600))
                except Exception:  # noqa: BLE001 — best effort, never break the handler
                    pass
            return True
        _ANSWERED_QUERIES[self.id] = None
        while len(_ANSWERED_QUERIES) > 2000:
            _ANSWERED_QUERIES.pop(next(iter(_ANSWERED_QUERIES)))
        return await original(self, text, show_alert, *args, **kwargs)

    answer._guarded = True
    CallbackQuery.answer = answer


def safe_truncate_html(text: str, max_chars: int = 1000) -> str:
    """Truncates HTML text so that the visible (parsed) character count does not exceed
    max_chars, preserving well-formed HTML tags and closing any unclosed tags.
    Telegram Bot API caption limit (1024) is strictly based on characters after entities parsing,
    so HTML tags like <tg-emoji> and <b> must not count toward the truncation limit."""
    if not text:
        return ""
    plain = re.sub(r"<[^>]+>", "", text)
    if len(plain) <= max_chars:
        return text

    target_vis = max(10, max_chars - 30)
    visible_count = 0
    cutoff = len(text)
    in_tag = False

    for i, c in enumerate(text):
        if c == "<":
            in_tag = True
        elif c == ">" and in_tag:
            in_tag = False
        elif not in_tag:
            visible_count += 1
            if visible_count >= target_vis:
                cutoff = i + 1
                break

    truncated = text[:cutoff]
    last_nl = truncated.rfind("\n")
    if last_nl > len(truncated) // 2:
        truncated = truncated[:last_nl]

    last_open = truncated.rfind("<")
    last_close = truncated.rfind(">")
    if last_open > last_close:
        truncated = truncated[:last_open]

    tag_pattern = re.compile(r"<(/?[a-zA-Z0-9_-]+)(?:\s+[^>]*?)?>")
    open_tags = []
    for match in tag_pattern.finditer(truncated):
        tag_name = match.group(1)
        if tag_name.startswith("/"):
            name = tag_name[1:].lower()
            if name in [t.lower() for t in open_tags]:
                while open_tags and open_tags[-1].lower() != name:
                    open_tags.pop()
                if open_tags:
                    open_tags.pop()
        else:
            if not match.group(0).endswith("/>"):
                open_tags.append(tag_name)

    for tag in reversed(open_tags):
        truncated += f"</{tag}>"

    return truncated


# ── Telegram's limit on a busy group (about 20 calls a minute) ────────────────────────────────
# A refused edit used to fall through to «send it again as a new message», which made the group busier and
# left two cards. The edit waits its turn instead (bot/main.py wraps the edit methods with `patiently`).
PATIENT: ContextVar[bool] = ContextVar("kaiju_patient_edit", default=False)
MAX_WAIT = 30
_edits: dict[tuple, int] = {}   # message → how many edits wait for it (only the last one is made)


async def patiently(edit, key: tuple):
    """`edit()`; when Telegram asks for a break, once more after it. A newer edit of the same message wins."""
    try:
        return await edit()
    except RetryAfter as exc:
        left = exc.retry_after.total_seconds() if hasattr(exc.retry_after, "total_seconds") else float(exc.retry_after)
        if left > MAX_WAIT or not PATIENT.get():
            raise
        mine = _edits[key] = _edits.get(key, 0) + 1
        await asyncio.sleep(left + 0.5)
        if _edits.get(key) != mine:
            raise BadRequest("Message is not modified") from exc   # every caller takes that as «already fine»
        _edits.pop(key, None)
        return await edit()


async def _send_screen_impl(update, text, *, photo=None, reply_markup=None, parse_mode="HTML", **kwargs):
    """Render a screen the right way for however the player got here.
    Supports optional `photo` path. Uses Telegram file_id caching for instant CDN delivery.
    Handles transitions between photo and text messages smoothly and cleanly."""
    query = getattr(update, "callback_query", None)
    if query is None and hasattr(update, "data") and hasattr(update, "message"):
        query = update

    message = getattr(update, "effective_message", None) or getattr(query, "message", None)
    valid_photo = photo if (photo and os.path.exists(photo)) else None

    if parse_mode == "HTML" and isinstance(text, str):
        text = premiumize_html(text)

    def _strip_tg_emoji(s: str) -> str:
        return re.sub(r"</?tg-emoji[^>]*>", "", s) if s else ""

    def _strip_html(s: str) -> str:
        return html.unescape(re.sub(r"<[^>]+>", "", s)).strip() if s else ""

    if valid_photo:
        if parse_mode == "HTML":
            caption = safe_truncate_html(text, 1000)
        else:
            caption = text[:1000] if text else ""
        plain_caption = _strip_html(caption)
        cached_fid = get_cached_file_id(valid_photo)
        try:
            if query is not None and getattr(query, "message", None):
                has_photo = bool(getattr(query.message, "photo", None))
                if has_photo:
                    # Fast path 1: edit existing photo message with cached file_id
                    if cached_fid:
                        try:
                            res = await query.edit_message_media(
                                media=InputMediaPhoto(media=cached_fid, caption=caption, parse_mode=parse_mode),
                                reply_markup=reply_markup,
                            )
                            return res
                        except BadRequest as ex:
                            if "Message is not modified" in str(ex):
                                return getattr(query, "message", None)
                            if any(k in str(ex).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                                try:
                                    res = await query.edit_message_media(
                                        media=InputMediaPhoto(media=cached_fid, caption=_strip_tg_emoji(caption), parse_mode=parse_mode),
                                        reply_markup=reply_markup,
                                    )
                                    return res
                                except BadRequest as inner_ex:
                                    if "Message is not modified" in str(inner_ex):
                                        return getattr(query, "message", None)
                                    try:
                                        res = await query.edit_message_media(
                                            media=InputMediaPhoto(media=cached_fid, caption=plain_caption, parse_mode=None),
                                            reply_markup=reply_markup,
                                        )
                                        return res
                                    except Exception:
                                        pass
                                except Exception:
                                    pass
                            logger.debug("edit_message_media with file_id failed, falling back: %s", ex)
                            invalidate_cached_file_id(valid_photo)
                            cached_fid = None
                        except RetryAfter:
                            raise
                        except Exception:
                            invalidate_cached_file_id(valid_photo)
                            cached_fid = None

                    # Cold path 1: upload file from disk and cache returned file_id
                    try:
                        with open(valid_photo, "rb") as f:
                            res = await query.edit_message_media(
                                media=InputMediaPhoto(media=f, caption=caption, parse_mode=parse_mode),
                                reply_markup=reply_markup,
                            )
                        if res and hasattr(res, "photo") and res.photo:
                            store_cached_file_id(valid_photo, res.photo[-1].file_id)
                        return res
                    except BadRequest as ex:
                        if "Message is not modified" in str(ex):
                            return getattr(query, "message", None)
                        if any(k in str(ex).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                            try:
                                with open(valid_photo, "rb") as f:
                                    res = await query.edit_message_media(
                                        media=InputMediaPhoto(media=f, caption=_strip_tg_emoji(caption), parse_mode=parse_mode),
                                        reply_markup=reply_markup,
                                    )
                                if res and hasattr(res, "photo") and res.photo:
                                    store_cached_file_id(valid_photo, res.photo[-1].file_id)
                                return res
                            except Exception:
                                try:
                                    with open(valid_photo, "rb") as f:
                                        res = await query.edit_message_media(
                                            media=InputMediaPhoto(media=f, caption=plain_caption, parse_mode=None),
                                            reply_markup=reply_markup,
                                        )
                                    if res and hasattr(res, "photo") and res.photo:
                                        store_cached_file_id(valid_photo, res.photo[-1].file_id)
                                    return res
                                except Exception:
                                    pass
                    except RetryAfter:
                        raise
                    except Exception:
                        pass

                # Send replacement first, then delete the old card. Delete-then-send used to
                # wipe dungeon/group panels when the follow-up send failed (rate limit / HTML /
                # network) — the run looked like it "vanished" mid-floor.
                async def _deliver_photo(media, cap, mode):
                    sent = await query.message.chat.send_photo(
                        photo=media, caption=cap, reply_markup=reply_markup, parse_mode=mode, **kwargs
                    )
                    try:
                        await query.message.delete()
                    except Exception:
                        pass
                    return sent

                if cached_fid:
                    try:
                        return await _deliver_photo(cached_fid, caption, parse_mode)
                    except BadRequest as ex:
                        if any(k in str(ex).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                            try:
                                return await _deliver_photo(cached_fid, _strip_tg_emoji(caption), parse_mode)
                            except Exception:
                                try:
                                    return await _deliver_photo(cached_fid, plain_caption, None)
                                except Exception:
                                    pass
                        logger.debug("send_photo with file_id failed, falling back: %s", ex)
                        invalidate_cached_file_id(valid_photo)
                        cached_fid = None
                    except Exception:
                        invalidate_cached_file_id(valid_photo)
                        cached_fid = None

                try:
                    with open(valid_photo, "rb") as f:
                        res = await _deliver_photo(f, caption, parse_mode)
                    if res and hasattr(res, "photo") and res.photo:
                        store_cached_file_id(valid_photo, res.photo[-1].file_id)
                    return res
                except BadRequest as ex:
                    if any(k in str(ex).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                        try:
                            with open(valid_photo, "rb") as f:
                                res = await _deliver_photo(f, _strip_tg_emoji(caption), parse_mode)
                            if res and hasattr(res, "photo") and res.photo:
                                store_cached_file_id(valid_photo, res.photo[-1].file_id)
                            return res
                        except Exception:
                            try:
                                with open(valid_photo, "rb") as f:
                                    res = await _deliver_photo(f, plain_caption, None)
                                if res and hasattr(res, "photo") and res.photo:
                                    store_cached_file_id(valid_photo, res.photo[-1].file_id)
                                return res
                            except Exception:
                                pass
                except Exception:
                    pass

            elif message is not None:
                # Fast path 3: reply photo using cached file_id
                if cached_fid:
                    try:
                        res = await message.reply_photo(
                            photo=cached_fid, caption=caption, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                        )
                        return res
                    except BadRequest as ex:
                        if any(k in str(ex).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                            try:
                                res = await message.reply_photo(
                                    photo=cached_fid, caption=_strip_tg_emoji(caption), reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                                )
                                return res
                            except Exception:
                                try:
                                    res = await message.reply_photo(
                                        photo=cached_fid, caption=plain_caption, reply_markup=reply_markup, parse_mode=None, **kwargs
                                    )
                                    return res
                                except Exception:
                                    pass
                        logger.debug("reply_photo with file_id failed, falling back: %s", ex)
                        invalidate_cached_file_id(valid_photo)
                        cached_fid = None
                    except Exception:
                        invalidate_cached_file_id(valid_photo)
                        cached_fid = None

                # Cold path 3: upload photo via reply and cache returned file_id
                try:
                    with open(valid_photo, "rb") as f:
                        res = await message.reply_photo(
                            photo=f, caption=caption, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                        )
                    if res and hasattr(res, "photo") and res.photo:
                        store_cached_file_id(valid_photo, res.photo[-1].file_id)
                    return res
                except BadRequest as ex:
                    if any(k in str(ex).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                        try:
                            with open(valid_photo, "rb") as f:
                                res = await message.reply_photo(
                                    photo=f, caption=_strip_tg_emoji(caption), reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                                )
                            if res and hasattr(res, "photo") and res.photo:
                                store_cached_file_id(valid_photo, res.photo[-1].file_id)
                            return res
                        except Exception:
                            try:
                                with open(valid_photo, "rb") as f:
                                    res = await message.reply_photo(
                                        photo=f, caption=plain_caption, reply_markup=reply_markup, parse_mode=None, **kwargs
                                    )
                                if res and hasattr(res, "photo") and res.photo:
                                    store_cached_file_id(valid_photo, res.photo[-1].file_id)
                                return res
                            except Exception:
                                pass
                except Exception:
                    pass
        except RetryAfter:
            raise
        except Exception as e:
            logger.warning("Error in send_screen with photo: %s", e)
            pass

    if query is not None and getattr(query, "message", None):
        has_photo = bool(getattr(query.message, "photo", None))
        if has_photo:
            caption = safe_truncate_html(text, 1024) if parse_mode == "HTML" else (text[:1024] if text else "")
            plain_caption = _strip_html(caption)
            try:
                return await query.edit_message_caption(
                    caption=caption, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                )
            except BadRequest as exc:
                if "Message is not modified" in str(exc):
                    return getattr(query, "message", None)
                if any(k in str(exc).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                    try:
                        return await query.edit_message_caption(
                            caption=_strip_tg_emoji(caption), reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                        )
                    except Exception:
                        try:
                            return await query.edit_message_caption(
                                caption=plain_caption, reply_markup=reply_markup, parse_mode=None, **kwargs
                            )
                        except BadRequest as inner_ex:
                            if "Message is not modified" in str(inner_ex):
                                return getattr(query, "message", None)
                        except Exception:
                            pass
                async def _deliver_text(body, mode):
                    sent = await query.message.chat.send_message(
                        body, reply_markup=reply_markup, parse_mode=mode, **kwargs
                    )
                    try:
                        await query.message.delete()
                    except Exception:
                        pass
                    return sent

                try:
                    return await _deliver_text(text, parse_mode)
                except Exception:
                    return await _deliver_text(plain_caption, None)
            except RetryAfter:
                raise
            except Exception:
                async def _deliver_text2(body, mode):
                    sent = await query.message.chat.send_message(
                        body, reply_markup=reply_markup, parse_mode=mode, **kwargs
                    )
                    try:
                        await query.message.delete()
                    except Exception:
                        pass
                    return sent

                try:
                    return await _deliver_text2(text, parse_mode)
                except Exception:
                    return await _deliver_text2(plain_caption, None)
        try:
            return await query.edit_message_text(
                text, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
            )
        except BadRequest as exc:
            if "Message is not modified" in str(exc):
                return getattr(query, "message", None)
            if any(k in str(exc).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                try:
                    return await query.edit_message_text(
                        _strip_tg_emoji(text), reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                    )
                except BadRequest as exc2:
                    if "Message is not modified" in str(exc2):
                        return getattr(query, "message", None)
                    try:
                        return await query.edit_message_text(
                            _strip_html(text), reply_markup=reply_markup, parse_mode=None, **kwargs
                        )
                    except BadRequest as exc3:
                        if "Message is not modified" in str(exc3):
                            return getattr(query, "message", None)
                    except Exception:
                        pass
                except Exception:
                    pass
            # If edit failed (e.g. message too old or cannot be edited), fallback to sending new message
            try:
                return await query.message.chat.send_message(
                    text, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                )
            except Exception:
                pass
            raise
        return getattr(query, "message", None)

    if message is not None:
        try:
            return await message.reply_text(
                text, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
            )
        except BadRequest as exc:
            if any(k in str(exc).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                try:
                    return await message.reply_text(
                        _strip_tg_emoji(text), reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                    )
                except Exception:
                    try:
                        return await message.reply_text(
                            _strip_html(text), reply_markup=reply_markup, parse_mode=None, **kwargs
                        )
                    except Exception:
                        pass
            # If reply fails (e.g. reply message not found), fallback to sending directly in the chat
            try:
                chat = getattr(message, "chat", None)
                if chat:
                    return await chat.send_message(
                        text, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
                    )
            except Exception:
                try:
                    chat = getattr(message, "chat", None)
                    if chat:
                        return await chat.send_message(
                            _strip_html(text), reply_markup=reply_markup, parse_mode=None, **kwargs
                        )
                except Exception:
                    pass
            raise
    return None


async def _safe_edit_message_text_impl(query, text, **kwargs):
    """query.edit_message_text(), but handles messages with existing photos (edits caption in-place),
    optional photo attachments, and swallows Telegram's 'Message is not modified' BadRequest."""
    photo = kwargs.pop("photo", None)
    parse_mode = kwargs.setdefault("parse_mode", "HTML")
    if parse_mode == "HTML" and isinstance(text, str):
        text = premiumize_html(text)
    if photo:
        return await send_screen(query, text, photo=photo, **kwargs)

    def _strip_tg_emoji(s: str) -> str:
        return re.sub(r"</?tg-emoji[^>]*>", "", s) if s else ""

    def _strip_html(s: str) -> str:
        return html.unescape(re.sub(r"<[^>]+>", "", s)).strip() if s else ""

    if getattr(query, "message", None) and getattr(query.message, "photo", None):
        caption = safe_truncate_html(text, 1024) if parse_mode == "HTML" else (text[:1024] if text else "")
        plain_caption = _strip_html(caption)
        try:
            return await query.edit_message_caption(caption=caption, **kwargs)
        except BadRequest as exc:
            if "Message is not modified" in str(exc):
                return getattr(query, "message", None)
            if any(k in str(exc).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
                try:
                    clean_kwargs = dict(kwargs)
                    return await query.edit_message_caption(caption=_strip_tg_emoji(caption), **clean_kwargs)
                except Exception:
                    try:
                        clean_kwargs = dict(kwargs)
                        clean_kwargs["parse_mode"] = None
                        return await query.edit_message_caption(caption=plain_caption, **clean_kwargs)
                    except BadRequest as inner_ex:
                        if "Message is not modified" in str(inner_ex):
                            return getattr(query, "message", None)
                    except Exception:
                        pass
            sent = await query.message.chat.send_message(text, **kwargs)
            try:
                await query.message.delete()
            except Exception:
                pass
            return sent
        except RetryAfter:
            raise
        except Exception:
            sent = await query.message.chat.send_message(text, **kwargs)
            try:
                await query.message.delete()
            except Exception:
                pass
            return sent

    try:
        return await query.edit_message_text(text, **kwargs)
    except BadRequest as exc:
        if "Message is not modified" in str(exc):
            return getattr(query, "message", None)
        if any(k in str(exc).lower() for k in ("document_invalid", "parse", "entity", "tag", "start tag")):
            try:
                clean_kwargs = dict(kwargs)
                return await query.edit_message_text(_strip_tg_emoji(text), **clean_kwargs)
            except Exception:
                try:
                    clean_kwargs = dict(kwargs)
                    clean_kwargs["parse_mode"] = None
                    plain_text = _strip_html(text)
                    return await query.edit_message_text(plain_text, **clean_kwargs)
                except BadRequest as inner_ex:
                    if "Message is not modified" in str(inner_ex):
                        return getattr(query, "message", None)
                except Exception:
                    pass
        raise
    return getattr(query, "message", None)


def _lock_group_personal_panel(update, sent, reply_markup=None, callback_data=None) -> None:
    """Lock a personal panel posted/edited in a group to the player who opened it. The new
    message may reply to nothing (a text screen that became a photo is sent again), so this
    map is the only thing that still knows its owner."""
    from bot.gates import forget_hub, hub_owner, is_personal_callback, keyboard_is_personal, remember_card_owner, remember_hub

    if update is None:
        return
    chat = getattr(update, "effective_chat", None)
    q = getattr(update, "callback_query", None)
    # send_screen is sometimes called with the CallbackQuery itself as `update`
    if chat is None and hasattr(update, "message") and hasattr(update, "data"):
        q = update
        chat = getattr(getattr(update, "message", None), "chat", None)
    if chat is None and q is not None:
        chat = getattr(getattr(q, "message", None), "chat", None)
    if chat is None or getattr(chat, "type", None) not in ("group", "supergroup"):
        return
    user = getattr(update, "effective_user", None) or getattr(update, "from_user", None)
    if user is None and q is not None:
        user = getattr(q, "from_user", None)
    uid = getattr(user, "id", None)
    mid = getattr(sent, "message_id", None) or getattr(getattr(q, "message", None), "message_id", None)
    if not uid or not mid:
        return
    old = getattr(q, "message", None)
    if old is not None and old.message_id != mid and hub_owner(old) is not None:   # the card was sent again (text ↔ photo)
        remember_hub(chat.id, mid, hub_owner(old))
        forget_hub(chat.id, old.message_id)
    data = callback_data or getattr(q, "data", None)
    if (reply_markup is not None and keyboard_is_personal(reply_markup)) or is_personal_callback(data):
        remember_card_owner(chat.id, mid, uid)


def _update_bot(update):
    if hasattr(update, "get_bot"):
        try:
            return update.get_bot()
        except Exception:
            pass
    q = getattr(update, "callback_query", None)
    if q is not None and hasattr(q, "get_bot"):
        return q.get_bot()
    msg = getattr(update, "effective_message", None) or getattr(q, "message", None)
    if msg is not None and hasattr(msg, "get_bot"):
        return msg.get_bot()
    return None


def _group_keyboard(update, markup):
    """In a group, a «بازگشت به شهر / منو» button only answers «the menu opens in the DM»: a panel
    opened by a group word is shown without it."""
    if not isinstance(markup, InlineKeyboardMarkup):
        return markup
    q = getattr(update, "callback_query", None)
    chat = getattr(update, "effective_chat", None) or getattr(getattr(q, "message", None), "chat", None)
    if getattr(chat, "type", None) not in ("group", "supergroup"):
        return markup
    dead = ("menu:hub_city", "menu:hub_shop", "menu:hub_base", "menu:hub_growth", "menu:me")
    rows = [[b for b in row if b.callback_data not in dead] for row in markup.inline_keyboard]
    return InlineKeyboardMarkup([r for r in rows if r]) if any(rows) else None


def _hub_keyboard(query, markup):
    """A section opened from a group's «پایگاه» card keeps the way back to it."""
    from bot.buttons import BACK, btn
    from bot.gates import hub_owner

    owner = hub_owner(getattr(query, "message", None)) if query is not None else None
    if owner is None or (markup is not None and not isinstance(markup, InlineKeyboardMarkup)):
        return markup
    rows = list(markup.inline_keyboard) if markup is not None else []
    if any((b.callback_data or "").startswith("ghub:") for row in rows for b in row):
        return markup   # the base card itself
    return InlineKeyboardMarkup([*rows, [btn("منوی پایگاه", emoji_key="btn_buildings", style=BACK, callback_data=f"ghub:home:{owner}")]])


def _rich_to_text(rich: RichHtml) -> str:
    """A table as plain lines («1 · علی · 611»): it has to stand under the base card's picture."""
    text = re.sub(r"<tr>(?:<th>.*?</th>)+</tr>", "", rich.html, flags=re.S)
    text = re.sub(r"</t[dh]>\s*<t[dh]>", " · ", text)
    text = re.sub(r"<br\s*/?>|</(?:tr|p|h\d|li|summary)>", "\n", text)
    text = re.sub(r"</?(?:table|tr|td|th|p|h\d|ul|ol|li|details|summary)\b[^>]*>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


async def _hub_edit(query, text, reply_markup):
    """A section of a group's «پایگاه» card (owner, 2026-12-30): always the SAME message with the SAME picture.
    A new picture, or a table, made Telegram want a new message in the group; here only the words change."""
    message = query.message
    body = premiumize_html(_rich_to_text(text) if isinstance(text, RichHtml) else str(text))
    photo = bool(getattr(message, "photo", None))
    body = safe_truncate_html(body, 1024 if photo else 4096)
    last = None
    for tried in (body, re.sub(r"</?tg-emoji[^>]*>", "", body), None):
        plain = tried is None
        words = html.unescape(re.sub(r"<[^>]+>", "", body)).strip() if plain else tried
        kw = {"reply_markup": reply_markup, "parse_mode": None if plain else "HTML"}
        try:
            sent = await (query.edit_message_caption(caption=words, **kw) if photo else query.edit_message_text(words, **kw))
            return sent if hasattr(sent, "message_id") else message
        except BadRequest as exc:
            if "not modified" in str(exc).lower():
                return message
            last = exc
    raise last


async def send_screen(update, text, *, photo=None, reply_markup=None, parse_mode="HTML", **kwargs):
    token = PATIENT.set(True)
    try:
        return await _send_screen(update, text, photo=photo, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs)
    finally:
        PATIENT.reset(token)


async def safe_edit_message_text(query, text, **kwargs):
    token = PATIENT.set(True)
    try:
        return await _safe_edit_message_text(query, text, **kwargs)
    finally:
        PATIENT.reset(token)


async def _send_screen(update, text, *, photo=None, reply_markup=None, parse_mode="HTML", **kwargs):
    from bot.focus import decorate, remember
    from bot.gates import hub_owner

    tapped = getattr(update, "callback_query", None) or (update if hasattr(update, "data") else None)
    if tapped is not None and hub_owner(getattr(tapped, "message", None)) is not None:
        markup = _hub_keyboard(tapped, decorate(_group_keyboard(update, reply_markup)))
        sent = await _hub_edit(tapped, text, markup)
        _lock_group_personal_panel(update, sent, reply_markup=markup, callback_data=tapped.data)
        remember(sent, markup)
        return sent

    reply_markup = _hub_keyboard(getattr(update, "callback_query", None), decorate(_group_keyboard(update, reply_markup)))
    if isinstance(text, RichHtml):
        q = getattr(update, "callback_query", None)
        msg = getattr(update, "effective_message", None) or getattr(q, "message", None)
        chat = getattr(update, "effective_chat", None) or getattr(msg, "chat", None)
        bot = _update_bot(update)
        if q is not None and getattr(q, "message", None) is not None:
            try:
                sent = await bot_edit_rich(
                    bot, q.message.chat_id, q.message.message_id, text, reply_markup=reply_markup,
                )
            except Exception:
                sent = await bot_send_rich(
                    bot, q.message.chat_id, text, reply_markup=reply_markup,
                    reply_to_message_id=q.message.message_id,
                )
        else:
            reply_to = getattr(msg, "message_id", None)
            sent = await bot_send_rich(
                bot, chat.id, text, reply_markup=reply_markup, reply_to_message_id=reply_to,
            )
        _lock_group_personal_panel(
            update, sent, reply_markup=reply_markup, callback_data=getattr(q, "data", None),
        )
        return sent

    sent = await _send_screen_impl(
        update, text, photo=photo, reply_markup=reply_markup, parse_mode=parse_mode, **kwargs
    )
    data = getattr(getattr(update, "callback_query", None), "data", None)
    _lock_group_personal_panel(update, sent, reply_markup=reply_markup, callback_data=data)
    remember(sent, reply_markup)
    return sent


async def _safe_edit_message_text(query, text, **kwargs):
    from bot.focus import decorate, remember
    from bot.gates import hub_owner

    if hub_owner(getattr(query, "message", None)) is not None:
        return await _send_screen(query, text, reply_markup=kwargs.get("reply_markup"))
    reply_markup = _hub_keyboard(query, decorate(kwargs.get("reply_markup")))
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if isinstance(text, RichHtml):
        bot = query.get_bot()
        msg = getattr(query, "message", None)
        try:
            sent = await bot_edit_rich(
                bot, msg.chat_id, msg.message_id, text, reply_markup=reply_markup,
            )
        except BadRequest as exc:
            if "Message is not modified" in str(exc):
                sent = msg
            else:
                # Fallback: send a fresh rich message if the old one wasn't rich-editable.
                sent = await bot_send_rich(
                    bot, msg.chat_id, text, reply_markup=reply_markup,
                    reply_to_message_id=msg.message_id,
                )
        except Exception:
            sent = await bot_send_rich(
                bot, msg.chat_id, text, reply_markup=reply_markup,
                reply_to_message_id=getattr(msg, "message_id", None),
            )
        class _U:
            callback_query = query
            effective_chat = getattr(msg, "chat", None)
            effective_user = getattr(query, "from_user", None) or getattr(msg, "from_user", None)
        _lock_group_personal_panel(_U(), sent or msg,
                                   reply_markup=reply_markup, callback_data=getattr(query, "data", None))
        return sent

    sent = await _safe_edit_message_text_impl(query, text, **kwargs)
    remember(sent if hasattr(sent, "message_id") else getattr(query, "message", None), reply_markup)
    # fabricate a tiny update-like object so lock helpers can read chat/user/query
    class _U:
        callback_query = query
        effective_chat = getattr(getattr(query, "message", None), "chat", None)
        effective_user = getattr(query, "from_user", None) or getattr(getattr(query, "message", None), "from_user", None)
    _lock_group_personal_panel(_U(), sent or getattr(query, "message", None),
                               reply_markup=reply_markup, callback_data=getattr(query, "data", None))
    return sent

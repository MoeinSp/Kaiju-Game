"""Telegram's own live messages: widgets (Bot API 10.4, November 2026), small pages drawn inside a message.

They are an extra, never the only way: an old or unofficial app cannot draw them. So
  • «پایگاه زنده» is opened by its own button, and its caption says what to do when nothing is drawn;
  • the wheel is sent as a widget only to somebody whose app has already PROVED it draws them (a widget asked
    the bot something: `KEY` in User.coach_seen). Everybody else gets the edited messages of bot/live.py.
A widget has no network: it shows the state the bot sent, counts on its own, and may ask (`widget_query`)."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from pathlib import Path

from django.utils import timezone
from telegram import InlineKeyboardMarkup, Message, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes, TypeHandler

from bio_lab.repository import get_or_create_user
from bot.buttons import PRIMARY, back_btn, btn
from bot.utils import run_db
from game.emoji import premiumize_html

logger = logging.getLogger(__name__)
KEY = "widgets"
UPDATES = ("widget_query", "shared_widget_query")   # PTB 22.8 does not know them: they arrive in Update.api_kwargs
_DIR = Path(__file__).with_name("widget_html")
HTML = {name: (_DIR / f"{name}.html").read_text(encoding="utf-8") for name in ("base", "wheel")}
SPIN = 5.8   # seconds the wheel turns


def allowed_updates() -> list[str]:
    return [*Update.ALL_TYPES, *UPDATES]


async def send(bot, chat_id: int, name: str, data: str, caption: str, markup=None, queries: bool = False) -> Message:
    kwargs = {"chat_id": chat_id, "html": HTML[name], "chat_data": data, "caption": premiumize_html(caption), "parse_mode": "HTML",
              "allow_queries": queries}
    if markup is not None:
        kwargs["reply_markup"] = markup
    return await bot.do_api_request("sendWidget", api_kwargs=kwargs, return_type=Message)


def _pack(state: dict, limit: int = 1024) -> str:
    """JSON within the limit: Persian takes two bytes a letter, so the last timers go first."""
    while True:
        text = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode()) <= limit or not state.get("q"):
            return text
        state["q"] = state["q"][:-1]


# ── «پایگاه زنده» ─────────────────────────────────────────────────────────────
_PRODUCT = {"coins": "g", "dna_fragments": "d", "diamonds": "m"}


def base_state(user, note: str = "") -> dict:
    """What the widget counts from: t = now; p = [kind, pending, cap, per hour]; e = [energy, max, seconds to the
    next point, seconds per point]; q = [name, seconds left, whole length]; c = gold; o = the last collect."""
    from bio_lab.models import Building
    from game import buildings, constants, dispatch
    from game.arena_chests import ARENA_CHEST_TIERS, get_user_chests, seconds_until_ready
    from game.energy import get_max_energy, seconds_until_next_point, sync_energy

    now, timers = timezone.now(), []
    for up in buildings.active_upgrades(user):
        timers.append([constants.BUILDING_LABELS[up.building.building_type].split(" ", 1)[-1],
                       (up.finishes_at - now).total_seconds(), up.finishes_at, getattr(up, "started_at", None)])
    for m in dispatch.active_missions(user):
        timers.append([f"اعزام {m.creature.name}", dispatch.seconds_left(m), m.finishes_at, getattr(m, "started_at", None)])
    for chest in get_user_chests(user):
        if chest.status == "unlocking":
            timers.append([ARENA_CHEST_TIERS.get(chest.chest_type, {}).get("name", "جعبه"), seconds_until_ready(chest, user=user),
                           chest.unlock_finishes_at, chest.unlock_starts_at])
    timers.sort(key=lambda row: row[1])
    produced = {}
    for b in Building.objects.filter(owner=user, level__gt=0, building_type__in=list(constants.BUILDING_PRODUCTION)):
        kind = _PRODUCT.get(constants.BUILDING_PRODUCTION[b.building_type]["resource"])
        if kind:
            produced[kind] = [kind, buildings.pending_amount(b), buildings.storage_cap(b), round(buildings.production_rate(b), 2)]
    energy = sync_energy(user)
    state = {
        "t": int(now.timestamp()), "c": user.coins, "p": [produced[k] for k in "gdm" if k in produced],
        "e": [energy, get_max_energy(user), seconds_until_next_point(user), constants.ENERGY_REGEN_MINUTES * 60],
        "q": [[name, max(0, int(left)), max(1, int((end - start).total_seconds())) if start else max(1, int(left))]
              for name, left, end, start in timers[:5]],
    }
    if note:
        state["o"] = note
    return state


def _collect_all(user) -> str:
    """«جمع‌آوری همه» of the widget: the same collect as the building's own button → «+1,200 طلا · …»."""
    from bio_lab.models import Building
    from game import buildings, constants
    from game.daily import check_missions, record_action

    names, got = {"coins": "طلا", "dna_fragments": "دی‌ان‌ای", "diamonds": "الماس"}, []
    for b in Building.objects.filter(owner=user, level__gt=0, building_type__in=list(constants.BUILDING_PRODUCTION)):
        if constants.BUILDING_PRODUCTION[b.building_type]["resource"] in names and buildings.pending_amount(b) > 0:
            amount, resource = buildings.collect(user, b)
            if amount:
                got.append(f"+{amount:,} {names[resource]}")
    if got:
        record_action(user, "collect")
        check_missions(user, "collect")
        user.refresh_from_db()
    return " · ".join(got)


def _state_sync(tg_user, collect: bool = False) -> str:
    user, _ = get_or_create_user(tg_user)
    note = _collect_all(user) if collect else ""
    return _pack(base_state(user, note))


def _supported_sync(tg_user) -> None:
    from django.db import transaction

    from bio_lab.models import User

    with transaction.atomic():
        row = User.objects.select_for_update().filter(pk=tg_user.id).values_list("coach_seen", flat=True).first()
        if row is not None and KEY not in (row or []):
            User.objects.filter(pk=tg_user.id).update(coach_seen=[*(row or []), KEY])


def supported(user) -> bool:
    return KEY in (user.coach_seen or [])


async def open_base(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat = update.effective_chat
    if chat is None or chat.type != "private":
        await query.answer("پایگاه زنده فقط توی پیوی ربات باز می‌شه.", show_alert=True)
        return
    data = await run_db(_state_sync, update.effective_user)
    keyboard = InlineKeyboardMarkup([[btn("ساختمون‌ها", emoji_key="btn_buildings", style=PRIMARY, callback_data="menu:buildings"),
                                      back_btn("menu:me", "منوی اصلی")]])
    try:
        await send(context.bot, chat.id, "base", data, "📟 <b>پایگاه زنده</b>\n<i>عددها خودشون جلوی چشمت جلو می‌رن. اگه فقط همین نوشته رو "
                   "می‌بینی، تلگرامت این پیام رو نمی‌شناسه؛ همه‌ش از «ساختمون‌ها» هم در دسترسه.</i>", keyboard, queries=True)
    except TelegramError as exc:
        logger.warning("base widget refused: %s", exc)
        await query.answer("الان باز نشد؛ همه‌ی اینا از «ساختمون‌ها» هم در دسترسه.", show_alert=True)
        return
    await query.answer()


async def on_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A widget asks something. Only its own player's data is ever answered: `from` cannot be forged."""
    from telegram import User as TgUser

    raw = update.api_kwargs.get("widget_query")
    if not isinstance(raw, dict) or not raw.get("id"):
        return
    who = TgUser.de_json(raw.get("from") or {}, context.bot)
    collect = raw.get("data") == "collect"
    answer = {"widget_query_id": raw["id"]}
    try:
        await run_db(_supported_sync, who)
        if raw.get("data") in ("hi", "collect") and not await run_db(_banned_sync, who):
            answer["data"] = await run_db(_state_sync, who, collect)
    finally:
        await context.bot.do_api_request("answerWidgetQuery", api_kwargs=answer)
    if collect and answer.get("data") and raw.get("chat") and raw.get("message_id"):   # what the message shows when it is opened again
        try:
            await context.bot.do_api_request("editMessageWidgetData", api_kwargs={
                "chat_id": raw["chat"]["id"], "message_id": raw["message_id"], "chat_data": answer["data"]})
        except TelegramError as exc:
            logger.debug("widget state: %s", exc)


def _banned_sync(tg_user) -> bool:
    user, _ = get_or_create_user(tg_user)
    return bool(user.is_banned)


# ── the wheel ────────────────────────────────────────────────────────────────
_ICON = {"coins": "💰", "dna": "🧬", "diamonds": "💎", "speedup": "⏱", "creature": "🦖", "equipment": "⚔️", "jackpot": "👑",
         "dust": "⚙️", "skin_shards": "🎭", "food": "🍖"}
_WORD = {"creature": "هیولا", "equipment": "تجهیز", "jackpot": "جک‌پات", "speedup": "سرعت"}


def _short(s: dict) -> str:
    n = int(s.get("amount") or 0)
    word = _WORD.get(s["kind"]) or (s["label"] if s["kind"] == "food" else f"{n / 1e6:.1f}M" if n >= 1_000_000 else f"{n // 1000}K" if n >= 10_000 else f"{n:,}")
    return f"{_ICON.get(s['kind'], '🎁')}|{word}"


async def spin(update: Update, context, slices: list[dict], index: int, prize: dict, text: str, keyboard) -> bool:
    """The real turning wheel, then its result in the caption. False = could not be sent: use the edited one."""
    data = _pack({"s": [_short(s) for s in slices], "i": index, "j": random.randrange(101), "w": prize["label"]})
    chat = update.effective_chat
    try:
        sent = await send(context.bot, chat.id, "wheel", data, "🎡 <b>گردونه داره می‌چرخه…</b>")
    except TelegramError as exc:
        logger.info("wheel widget refused: %s", exc)
        return False
    try:
        await update.callback_query.message.delete()
    except TelegramError:
        pass
    await asyncio.sleep(SPIN)
    from bot.focus import decorate, remember
    from bot.utils import safe_truncate_html

    keyboard = decorate(keyboard)
    try:
        await sent.edit_caption(caption=safe_truncate_html(premiumize_html(text), 1024), parse_mode="HTML", reply_markup=keyboard)
    except TelegramError as exc:
        logger.info("wheel caption: %s", exc)
        await chat.send_message(premiumize_html(text), parse_mode="HTML", reply_markup=keyboard)
        return True
    remember(sent, keyboard)
    return True


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(open_base, pattern=r"^base:live$"))
    application.add_handler(TypeHandler(Update, _maybe_query), group=-87)


async def _maybe_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.api_kwargs and "widget_query" in update.api_kwargs:
        await on_query(update, context)

"""«قدم بعدی» as a lesson (owner 2026-12-23: «آموزش اول بازی رو بهتر کنیم … راحت‌تر»).

The loop a newcomer lives in:
  «قدم بعدی» → `step:card` (what to do, in one or two lines) → `step:go` opens the real section with the
  right button marked 👈 → the moment the step is done, «آفرین!» arrives with the prize, what just
  opened and the next lesson, whose button goes straight on.
The steps are game/story.py's quests, their words are in game/lessons.py. `user_data["lesson"]` only says
that the player is following one (memory only: after a restart the main card still pays the step).
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes, TypeHandler

from bio_lab.repository import creature_name, get_active_creature, get_or_create_user
from bot import focus
from bot.buttons import CONFIRM, NAV, PRIMARY, btn
from bot.utils import run_db, send_screen
from game import lessons
from game.emoji import get_emoji

logger = logging.getLogger(__name__)
KEY = "lesson"
MAX_CHAIN = 6   # steps already done before their lesson came up are paid together


def _bar(done: int, total: int, width: int = 10) -> str:
    full = min(width, round(width * done / max(1, total)))
    return "▰" * full + "▱" * (width - full)


def _advance_sync(tg_user) -> dict:
    """Pay every finished step (one after another) and read what comes next."""
    from game import story
    from game.buildings import active_upgrades

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    claimed, before, helpers = [], user.story_step, []
    if creature is not None:
        active_upgrades(user)   # a building whose timer ran out counts from now, not from the next visit
        while len(claimed) < MAX_CHAIN:
            res = story.claim_active_quest(user)
            if not res.get("success"):
                break
            claimed.append(res["claimed_quest"])
            helpers += res["claimed_quest"]["helpers"]
            user.refresh_from_db()
        helpers += story.ensure_helper(user)
    from game.media import get_creature_image_path

    return {
        "helpers": [(c.name, c.element) for c in helpers], "claimed": claimed, "before": before, "after": user.story_step,
        "guided": story.bot_guided_step(user), "quest": story.get_active_quest(user),
        "creature": creature_name(creature, mark=False) if creature else None,
        "photo": get_creature_image_path(creature) if creature else None,
    }


def _how(quest: dict) -> str:
    steps = lessons.lesson(quest["title"])["how"] or [quest["desc"]]
    if len(steps) == 1:
        return f"👉 {steps[0]}"
    return "\n".join(f"{n}\N{VARIATION SELECTOR-16}\N{COMBINING ENCLOSING KEYCAP} {s}" for n, s in enumerate(steps, 1))


def helpers_text(helpers) -> str:
    """The kaijus that just joined, by name: [(name, element)]."""
    from game import constants

    names = "\n".join(f"• <b>{name}</b> {constants.element_label(element)}" for name, element in helpers)
    if len(helpers) == 1:
        return f"🦖 <b>یه کایجوی تازه بهت پیوست!</b>\n{names}"
    return f"🔓 <b>{len(helpers)} کایجوی زندانی رو آزاد کردی و حالا توی تیمتن!</b>\n{names}"


def _count(quest: dict) -> str:
    return f" <code>{quest['cur']}/{quest['target']}</code>" if quest["target"] > 1 else ""


def _go_row(quest: dict, label: str = "بزن بریم") -> list:
    return [btn(f"{label}: {quest['cta_label']}", emoji_key="btn_next", style=CONFIRM, callback_data="step:go")]


def card(state: dict) -> tuple[str, str | None, InlineKeyboardMarkup]:
    """The lesson of the current step."""
    from game.media import get_feature_image_path

    quest = state["quest"]
    text = (
        f"🎓 <b>قدم {quest['step_num']} از {quest['total_steps']} · {quest['title']}</b>{_count(quest)}\n"
        f"<code>{_bar(quest['step_num'] - 1, quest['total_steps'])}</code>\n\n"
        f"{quest['desc']}\n\n"
        f"<blockquote>{_how(quest)}</blockquote>\n"
        f"🎁 جایزه: {quest['reward_text']}"
    )
    if state.get("helpers"):
        text = helpers_text(state["helpers"]) + "\n\n" + text
    rows = [_go_row(quest), [btn("منوی اصلی", emoji_key="btn_back", style=NAV, callback_data="menu:me")]]
    if state["guided"] is not None:
        rows.append([btn("بلدم؛ همه‌ی بخش‌ها رو باز کن", emoji_key="btn_confirm", style=NAV, callback_data="step:all")])
    return text, get_feature_image_path(lessons.lesson(quest["title"])["pic"]), InlineKeyboardMarkup(rows)


def praise(state: dict, header: str = "") -> tuple[str, str | None, InlineKeyboardMarkup]:
    """«آفرین!»: what was learned, the prize, what opened, and the next lesson under it."""
    claimed, quest = state["claimed"], state["quest"]
    parts = []
    if header:
        parts.append(header)
    if claimed:
        first = claimed[0]
        learned = lessons.lesson(first["title"])["learned"]
        parts.append(f"{get_emoji('celebrate')} <b>آفرین! «{first['title']}» رو یاد گرفتی.</b>"
                     + (f"\n<blockquote>💡 {learned}</blockquote>" if learned else ""))
        parts.append(f"🎁 جایزه‌ت: {first['reward_text']}")
        if claimed[1:]:
            parts.append("✅ اینا رو هم انجام داده بودی:\n"
                         + "\n".join(f"• {q['title']}: {q['reward_text']}" for q in claimed[1:]))
    if state.get("helpers"):
        parts.append(helpers_text(state["helpers"]))
    if state["guided"] is not None or state["after"] == lessons.ALL_OPEN:
        opened = lessons.opened_between(state["before"], state["after"])
        if opened:
            parts.append("\n".join(f"🔓 <b>باز شد: {name}</b>\n<i>{line}</i>" for _, name, line in opened))
    rows = []
    if quest:
        parts.append(f"<code>{_bar(quest['step_num'] - 1, quest['total_steps'])}</code>\n"
                     f"👣 <b>قدم بعدی: {quest['title']}</b>{_count(quest)}\n{_how(quest)}")
        rows.append(_go_row(quest))
    elif claimed:
        parts.append("🏆 <b>همه‌ی قدم‌های آموزش رو تموم کردی!</b> از اینجا به بعد خودت فرمانده‌ای.")
    rows.append([btn("منوی اصلی", emoji_key="btn_back", style=NAV, callback_data="menu:me")])
    return "\n\n".join(parts), state["photo"], InlineKeyboardMarkup(rows)


def _follow(context, quest: dict | None, on: bool) -> None:
    if quest is None:
        context.user_data.pop(KEY, None)
        focus.turn_off()
        return
    context.user_data[KEY] = {"title": quest["title"], "focus": on}
    if on:
        focus.turn_on(lessons.lesson(quest["title"])["point"])
    else:
        focus.turn_off()


async def open_lesson(update: Update, context: ContextTypes.DEFAULT_TYPE, header: str = "") -> None:
    """The current lesson in the tapped message (or «آفرین» when its step is already done)."""
    state = await run_db(_advance_sync, update.effective_user)
    focus.turn_off()   # this card's own buttons stay as they are
    if state["creature"] is None or (state["quest"] is None and not state["claimed"]):
        from bot.handlers.private import me

        context.user_data.pop(KEY, None)
        await me(update, context)
        return
    text, photo, keyboard = praise(state, header) if state["claimed"] or header else card(state)
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)
    _follow(context, state["quest"], False)


def _open_all_sync(tg_user) -> None:
    from django.db import transaction

    from bio_lab.models import User
    from game.story import SHOW_ALL_KEY

    user, _ = get_or_create_user(tg_user)
    with transaction.atomic():   # locked: the Mini App may save its own keys at the same moment
        seen = list(User.objects.select_for_update().values_list("coach_seen", flat=True).get(pk=user.pk) or [])
        if SHOW_ALL_KEY not in seen:
            User.objects.filter(pk=user.pk).update(coach_seen=seen + [SHOW_ALL_KEY])


async def step_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    what = query.data.split(":", 1)[1]
    from bot.handlers import private

    if what == "all":
        focus.turn_off()
        await run_db(_open_all_sync, update.effective_user)
        await query.answer("🔓 همه‌ی بخش‌ها باز شدن. «قدم بعدی» هم سر جاشه.", show_alert=True)
        await private.me(update, context)
        return
    if what == "card":
        await query.answer()
        await open_lesson(update, context)
        return
    # go: straight into the section of the current step
    state = await run_db(_advance_sync, update.effective_user)
    quest = state["quest"]
    action = (quest or {}).get("cta_callback", "")
    handler = private._MENU_ACTIONS.get(action[5:]) if action.startswith("menu:") else None
    if state["claimed"] or handler is None:
        await query.answer()
        if state["claimed"]:
            text, photo, keyboard = praise(state)
            await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)
            _follow(context, quest, False)
        else:
            await private.me(update, context)
        return
    toast = lessons.lesson(quest["title"])["toast"]
    await query.answer(f"👈 {toast}" if toast else None)
    _follow(context, quest, True)
    await handler(update, context)


# ── before and after every update of a player who is following a lesson ──
async def _before(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    focus.turn_off()
    following = (context.user_data or {}).get(KEY)
    chat = update.effective_chat
    if not following or chat is None or chat.type != "private":
        return
    data = getattr(update.callback_query, "data", None)
    if data is None or data.startswith(("menu:me", "menu:hub_", "menu:today", "tdy:", "tour:", "guide:")):
        following["focus"] = False   # walked off on their own: the sections look normal again
    if following["focus"]:
        focus.turn_on(lessons.lesson(following["title"])["point"])


async def _after(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The step may have just been finished by this tap → «آفرین!» under the result."""
    if not (context.user_data or {}).get(KEY):
        return
    chat = update.effective_chat
    data = getattr(update.callback_query, "data", None) or ""
    if chat is None or chat.type != "private" or data.startswith("step:"):
        return
    await _congratulate(update, context)
    if data.startswith("bld_upgrade:") and context.user_data.get(KEY):   # a first building stands in seconds
        context.application.create_task(_later(update, context), update=update)


async def _later(update, context, seconds: float = 7) -> None:
    await asyncio.sleep(seconds)
    if context.user_data.get(KEY):
        await _congratulate(update, context)


async def _congratulate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        state = await run_db(_advance_sync, update.effective_user)
        if not state["claimed"]:
            return
        text, photo, keyboard = praise(state)
        focus.turn_off()
        # a new message under the result, never over it: the player still wants to see their loot
        here = SimpleNamespace(callback_query=None, effective_message=update.effective_message,
                               effective_chat=update.effective_chat, effective_user=update.effective_user)
        await send_screen(here, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)
        following = context.user_data.get(KEY) or {}
        _follow(context, state["quest"], bool(following.get("focus")))
    except Exception:  # noqa: BLE001 — praise is a nicety; the step itself is already paid
        logger.exception("lesson praise failed")


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(step_callback, pattern=r"^step:(card|go|all)$"))
    application.add_handler(TypeHandler(Update, _before), group=-89)   # -90 is the spit guest's: one «everything» handler per group
    application.add_handler(TypeHandler(Update, _after), group=101)

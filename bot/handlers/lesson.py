"""«قدم بعدی» as a lesson (owner 2026-12-23: «آموزش اول بازی رو بهتر کنیم … راحت‌تر»).

The loop a newcomer lives in:
  «قدم بعدی» → `step:card` (what to do, in one or two lines) → `step:go` opens the real section with the
  right button marked 👈 → the moment the step is done, the result the player is looking at gets a prize
  button on top (never a new message over it: owner 2026-12-24 «قبل اینکه کاربر بفهمه چیکار کرده») → they
  tap it when they are ready: «آفرین!», the prize, what just opened and the next lesson.
The steps are game/story.py's quests, their words are in game/lessons.py. `user_data["lesson"]` only says
that the player is following one (memory only: after a restart the main card still pays the step).
"""

from __future__ import annotations

import asyncio
import logging
from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes, TypeHandler

from bio_lab.repository import creature_name, get_active_creature, get_or_create_user
from bot import focus, live
from bot.buttons import CONFIRM, NAV, btn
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
    claimed, before, helpers, gear, lab_level = [], user.story_step, [], [], None
    if creature is not None:
        active_upgrades(user)   # a building whose timer ran out counts from now, not from the next visit
        while len(claimed) < MAX_CHAIN:
            res = story.claim_active_quest(user)
            if not res.get("success"):
                break
            claimed.append(res["claimed_quest"])
            helpers += res["claimed_quest"]["helpers"]
            gear += res["claimed_quest"]["gear"]
            user.refresh_from_db()
        ready = story.ensure_ready(user)
        helpers += ready["helpers"]
        gear += ready["gear"]
        if claimed and story.bot_guided_step(user) is not None:   # no message of its own during the tutorial
            from game.notifications import lab_level_news

            lab_level = lab_level_news(user)
    from game.media import get_creature_image_path

    return {
        "ended": story.ended_chapter(claimed),
        "menu": _menu_sync(user) if claimed and story.bot_guided_step(user) is not None else None,
        "gear": [(i.name, i.slot) for i in gear], "lab_level": lab_level,
        "hall_tip": story.hall_tip(user) if creature else None,
        "helpers": [(c.name, c.element) for c in helpers], "claimed": claimed, "before": before, "after": user.story_step,
        "slots": story.gear_slots(user), "guided": story.bot_guided_step(user), "quest": story.get_active_quest(user),
        "creature": creature_name(creature, mark=False) if creature else None,
        "photo": get_creature_image_path(creature) if creature else None,
    }


def _menu_sync(user) -> dict:
    """What the short main menu needs (it stands under «آفرین»)."""
    from bot.handlers import private
    from game.buildings import main_hall_level

    return {"locked": private._locked_actions_for(main_hall_level(user)), "today_state": private._today_state_safe(user),
            "is_owner": private._is_admin_user(user.id)}


def _home_keyboard(state: dict) -> InlineKeyboardMarkup:
    """The newcomer's own main menu, one section longer after most steps; its first button goes straight on
    (the next step is explained in the text above it)."""
    from bot.handlers import private

    markup = private.creature_keyboard(state["quest"], **state["menu"])
    rows = [[_go_row(state["quest"])[0] if b.callback_data == focus.LESSON_CB else b for b in row] for row in markup.inline_keyboard]
    return InlineKeyboardMarkup(rows)


def _how(quest: dict) -> str:
    steps = quest.get("how") or lessons.lesson(quest["title"])["how"] or [quest["desc"]]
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


def gear_text(gear) -> str:
    """The items given because the next step needs them: [(name, slot)]."""
    from game import constants

    return "🎁 <b>اینم هدیه‌ی ما برای قدم بعدی:</b>\n" + "\n".join(
        f"• <b>{name}</b> {constants.EQUIPMENT_SLOT_LABELS[slot]}" for name, slot in gear)


def chapter_bar(quest: dict) -> str:
    return f"<code>{_bar(quest['ch_step'] - 1, quest['ch_total'], quest['ch_total'])}</code>"


def prize_text(claimed: list[dict]) -> str:
    """One line for the prizes of all the steps paid together (it used to be a list with a sum per step)."""
    from game.story import format_reward_text

    total, foods = {}, {}
    for quest in claimed:
        for key, value in quest["reward"].items():
            if key == "food":
                foods[value[0]] = foods.get(value[0], 0) + value[1]
            else:
                total[key] = total.get(key, 0) + value
    return " · ".join(t for t in (format_reward_text(total), *(format_reward_text({"food": f}) for f in foods.items())) if t)


def _hall_rows(state: dict) -> list[list]:
    return [[btn("ارتقای تالار مِهر، همین حالا", emoji_key="btn_buildings", style=NAV, callback_data=f"bld_pick:{state['hall_tip']}")]] if state.get("hall_tip") else []


HALL_TIP = "⏳ <b>هم‌زمان جلو بیفت:</b> تالار مِهر رو همین حالا بذار برای ارتقا. ساختش نزدیک یه روز طول می‌کشه و تا قدمش برسه، آماده‌ست."


def _gifts(state: dict) -> list[str]:
    return [make(state[key]) for key, make in (("helpers", helpers_text), ("gear", gear_text)) if state.get(key)]


def _count(quest: dict) -> str:
    return f" <code>{quest['cur']}/{quest['target']}</code>" if quest["target"] > 1 else ""


def _go_row(quest: dict, label: str = "بزن بریم") -> list:
    return [btn(f"{label}: {quest['cta_label']}", emoji_key="btn_next", style=CONFIRM, callback_data="step:go")]


def card(state: dict) -> tuple[str, str | None, InlineKeyboardMarkup]:
    """The lesson of the current step."""
    from game.media import get_feature_image_path

    from game import story

    quest = state["quest"]
    intro = ""
    if story.starts_chapter(quest):
        intro = (f"📖 <b>{quest['chapter_name']}</b>\n<i>توی این فصل یاد می‌گیری: "
                 f"{story.CHAPTERS[quest['chapter']][1]}.</i>\n\n")
    text = (
        f"{intro}🎓 <b>فصل {quest['chapter']} · قدم {quest['ch_step']} از {quest['ch_total']}: {quest['title']}</b>{_count(quest)}\n"
        f"{chapter_bar(quest)}\n\n"
        f"{quest['desc']}\n\n"
        f"<blockquote>{_how(quest)}</blockquote>\n"
        f"🎁 جایزه: {quest['reward_text']}"
    )
    text = "\n\n".join(_gifts(state) + [text] + ([HALL_TIP] if state.get("hall_tip") else []))
    rows = [_go_row(quest), *_hall_rows(state), [focus.home()]]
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
        more = " و ".join(f"«{q['title']}»" for q in claimed[1:])
        prize = f"🎁 جایزه‌ت: {prize_text(claimed)}" + (f"\n✅ <i>{more} رو هم انجام داده بودی و جایزه‌ش توی همین حسابه.</i>" if more else "")
        if header:   # the header has just told what they did
            parts.append(prize)
        else:
            parts.append(f"{get_emoji('celebrate')} <b>آفرین! «{first['title']}» رو یاد گرفتی.</b>"
                         + (f"\n<blockquote>💡 {learned}</blockquote>" if learned else ""))
            parts.append(prize)
    if state.get("lab_level"):
        parts.append(f"🔬 <b>آزمایشگاهت هم رسید به سطح <code>{state['lab_level']}</code>!</b>")
    if state["ended"]:
        return _chapter_end(state, parts)
    parts += _gifts(state)
    if state["guided"] is not None or state["after"] == lessons.ALL_OPEN:
        opened = lessons.opened_between(state["before"], state["after"])
        if len(opened) == 1:
            parts.append(f"🔓 <b>باز شد: {opened[0][1]}</b>\n<i>{opened[0][2]}</i>")
        elif opened:
            parts.append(f"🔓 <b>باز شد: {' و '.join(name for _, name, _ in opened)}</b>")
    rows = []
    if quest:
        parts.append(f"{chapter_bar(quest)}\n👣 <b>قدم بعدی: {quest['title']}</b>{_count(quest)}\n{_how(quest)}")
        rows.append(_go_row(quest))
    rows.append([focus.home()])
    keyboard = _home_keyboard(state) if quest and state.get("menu") else InlineKeyboardMarkup(rows)
    if state.get("hall_tip"):   # most of the way goes from one «آفرین» to the next: the card alone was hardly seen
        parts.append(HALL_TIP)
        first, *others = keyboard.inline_keyboard
        keyboard = InlineKeyboardMarkup([first, *_hall_rows(state), *others])
    return "\n\n".join(parts), state["photo"], keyboard


def _chapter_end(state: dict, parts: list[str]) -> tuple[str, str | None, InlineKeyboardMarkup]:
    """A chapter is over: a real pause with a choice, nothing pushes the player on (owner 2026-12-24)."""
    from game import story

    ended, quest = state["ended"], state["quest"]
    name, _, can = story.CHAPTERS[ended]
    parts.append(f"🎓 <b>فصل {ended} تموم شد؛ {name} رو پشت سر گذاشتی!</b>\n{can}")
    if state["guided"] is not None or state["after"] == lessons.ALL_OPEN:
        parts += [f"🔓 <b>باز شد: {title}</b>\n<i>{line}</i>"
                  for _, title, line in lessons.opened_between(state["before"], state["after"])[-1:]]
    parts += _gifts(state)
    rows = []
    if quest:
        parts.append(f"📖 <b>{quest['chapter_name']}</b> · <code>{quest['ch_total']}</code> قدم\n"
                     f"<i>{story.CHAPTERS[quest['chapter']][1]}</i>\n\n"
                     "همین حالا ادامه می‌دی یا اول یه گشتی توی بازی می‌زنی؟ عجله‌ای نیست؛ این فصل بالای منوی اصلی منتظرت می‌مونه.")
        rows.append([btn(chapter_label(quest), emoji_key="btn_next", style=CONFIRM, callback_data=focus.LESSON_CB)])
    rows.append([focus.home()])
    return "\n\n".join(parts), state["photo"], InlineKeyboardMarkup(rows)


def chapter_label(quest: dict) -> str:
    from game import story

    return f"{'شروع' if story.starts_chapter(quest) else 'ادامه‌ی'} {quest['chapter_name']}"


def _point(quest: dict, slots) -> tuple:
    """What to point at; on an equipment step only the categories that still have something to put on."""
    point = tuple(quest["point"] if "point" in quest else lessons.lesson(quest["title"])["point"])
    if not slots:
        return point
    return tuple(p for p in point if p != r"^inv_cat:") + tuple(rf"^inv_cat:{slot}:all" for slot in slots)


def _follow(context, quest: dict | None, on: bool, slots=()) -> None:
    if quest is None:
        context.user_data.pop(KEY, None)
        focus.turn_off()
        return
    context.user_data[KEY] = {"title": quest["title"], "focus": on, "point": _point(quest, slots), "blocked": quest.get("blocked")}
    if on:
        focus.turn_on(context.user_data[KEY]["point"])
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
    if state["claimed"]:
        await _show_praise(update, context, state, header)
    else:
        text, photo, keyboard = praise(state, header) if header else card(state)
        await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=_with_group(context, keyboard) if header else keyboard)
    _follow(context, state["quest"], False)


def _counting(reward: dict) -> list[str]:
    """The prize rolling in, before the card that says what it was for."""
    from game.story import format_reward_text

    def card(share: float) -> str:
        part = {k: max(1, int(v * share)) for k, v in reward.items() if k in ("coins", "dna", "diamonds")}
        return f"🎁 <b>جایزه‌ت داره میاد…</b>\n<code>{live.bar(share)}</code>\n\n{format_reward_text(part)}"

    return [card(.3), card(.7)]


def _with_group(context, keyboard: InlineKeyboardMarkup) -> InlineKeyboardMarkup:
    """Whoever came from a group finds the way back to it at the two natural pauses: the first fight is won, a
    chapter is over (bot/handlers/group_start.py)."""
    from bot.handlers.group_start import back_row

    row = back_row(context)
    return InlineKeyboardMarkup([*keyboard.inline_keyboard, row]) if row else keyboard


async def _show_praise(update, context, state: dict, header: str = "") -> None:
    from bot.handlers.first_fight import burst

    text, photo, keyboard = praise(state, header)
    if header or state["ended"]:
        keyboard = _with_group(context, keyboard)
    await live.play(update, context, _counting(state["claimed"][0]["reward"]), step=0.6)
    new = state["guided"] is not None and lessons.opened_between(state["before"], state["after"])
    if live.possible(update) and (state["ended"] or new):
        await burst(update, text, photo, keyboard)   # a chapter is over or a new part of the game opened: confetti
    else:
        await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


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
            await _show_praise(update, context, state)
            _follow(context, quest, False)
        else:
            await private.me(update, context)
        return
    toast = quest.get("toast") or lessons.lesson(quest["title"])["toast"]
    await query.answer(f"👈 {toast}" if toast else None)
    # waiting for the lab level is not a lesson: they play as they like, no arrows (owner 2026-12-24: endless hunting)
    _follow(context, quest, not _free_play(quest.get("blocked")), state["slots"])
    if not quest.get("blocked") and quest["title"] in SITES:
        from bot.handlers.buildings import open_site

        await open_site(update, context, *SITES[quest["title"]])   # the building itself, not the list it is in
        return
    await handler(update, context)


# step → (its building, whether to open the workers' page): two taps less on the steps where most newcomers stopped
SITES = {
    "جمع‌کننده‌ی طلا": ("gold_collector", False), "اولین کارگر": ("gold_collector", True),
    "اولین برداشت": ("gold_collector", False), "تالار مِهر سطح ۲": ("main_hall", False), "تالار مِهر سطح ۳": ("main_hall", False),
}


# ── before and after every update of a player who is following a lesson ──
async def _before(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    focus.turn_off()
    focus.forget()
    following = (context.user_data or {}).get(KEY)
    chat = update.effective_chat
    if not following or chat is None or chat.type != "private":
        return
    data = getattr(update.callback_query, "data", None)
    if data is None or data.startswith(("menu:me", "menu:hub_", "menu:today", "tdy:", "tour:", "guide:")):
        following["focus"] = False   # walked off on their own: the sections look normal again
    if following["focus"]:
        focus.turn_on(following["point"])


def _free_play(blocked: str | None) -> bool:
    """Only time and playing help (the lab level, food for a high level): the player goes where they like."""
    return str(blocked or "").startswith(("lab:", "free:"))


def _done_sync(tg_user) -> tuple[bool, str | None, str]:
    """(is the current step done, what still blocks it, the name of its button)"""
    from game import story
    from game.buildings import active_upgrades

    user, _ = get_or_create_user(tg_user)
    if get_active_creature(user) is None:
        return False, None, ""
    active_upgrades(user)   # a building whose timer ran out counts from now, not from the next visit
    quest = story.get_active_quest(user)
    return (quest["is_done"], quest.get("blocked"), quest["cta_label"]) if quest else (False, None, "")


async def _after(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The step may have just been finished by this tap → a prize button on the screen they are looking at. The
    same when what stood in its way is gone (the missing building stands): a button that leads on."""
    following = (context.user_data or {}).get(KEY)
    if not following:
        return
    chat = update.effective_chat
    data = getattr(update.callback_query, "data", None) or ""
    if chat is None or chat.type != "private" or data.startswith("step:"):
        return
    try:
        done, blocked, label = await run_db(_done_sync, update.effective_user)
        if done:
            await _offer_prize(update)
        elif following["focus"] and _free_play(blocked):
            following["blocked"], following["focus"] = blocked, False
        # the next guardian of the tower is too strong now: the arrow must not lead into a lost fight again and again
        elif following["focus"] and blocked != following["blocked"] and (following["blocked"] or blocked == "power"):
            following["blocked"] = blocked
            if blocked == "power":
                following["point"] = ()   # no arrow back into the fight, on the next screens either
            await _offer(update, btn("نگهبان بعدی قوی‌تره؛ بریم سراغ ارتقا" if blocked == "power" else f"آماده شد! بریم سراغ {label}", emoji_key="btn_next", style=CONFIRM, callback_data="step:go"))
    except Exception:  # noqa: BLE001 — a nicety: «قدم بعدی» in the menu pays the step too
        logger.exception("lesson prize button failed")


def _with_prize(markup, button=None) -> InlineKeyboardMarkup | None:
    """The same keyboard with the prize button (or `button`) on top; None = it already leads there."""
    rows = [list(row) for row in markup.inline_keyboard] if isinstance(markup, InlineKeyboardMarkup) else []
    kept = []
    for row in rows:
        new = []
        for b in row:
            if (b.callback_data or "") in ("story_claim", "step:go") or b.callback_data == focus.LESSON_CB and "بازگشت" not in b.text:
                return None
            if button or b.callback_data != focus.LESSON_CB:   # «بازگشت به آموزش»: the prize button is the way there now
                new.append(focus.unmark(b))
        if new:
            kept.append(new)
    return InlineKeyboardMarkup([[button or btn("قدم انجام شد! جایزه‌ت رو بگیر", emoji_key="btn_gift", style=CONFIRM,
                                                callback_data=focus.LESSON_CB)]] + kept)


async def _offer(update: Update, button=None) -> bool:
    """Hang the button on the screen in front of the player. False = there is none to hang it on."""
    screen = focus.last()
    if screen is None:
        return False
    sent, markup = screen
    keyboard = _with_prize(markup, button)
    if keyboard is None:
        return True
    live.stop(sent)
    try:
        await sent.edit_reply_markup(reply_markup=keyboard)
    except TelegramError as exc:
        return "not modified" in str(exc).lower()
    return True


async def _offer_prize(update: Update) -> None:
    if await _offer(update):
        return
    if live.ENABLED:
        await asyncio.sleep(2.5)   # nothing to hang it on: let them read first
    await update.effective_chat.send_message("🎉 <b>آفرین، این قدم رو انجام دادی!</b>", parse_mode="HTML",
                                             reply_markup=_with_prize(None))


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(step_callback, pattern=r"^step:(card|go|all)$"))
    application.add_handler(TypeHandler(Update, _before), group=-89)   # -90 is the spit guest's: one «everything» handler per group
    application.add_handler(TypeHandler(Update, _after), group=101)

"""A newcomer who meets the game in a GROUP (owner 2026-12-29: «روند آموزشی پلیرهای جدید که از گروه شروع می‌کنن»).

They used to get one dead-end line («برو پیوی /start بزن») with no button, and 9 in 10 of them never had a
kaiju. Now the first game word (or a prize won without a kaiju) shows an egg that breaks right there, for
everybody to see. After it come three short steps in the same group: hunt, feed, and then the private chat
for the base. The steps and their prizes are the tutorial's own (game/story.py), so the private chat simply
goes on from where the group stopped; nothing is paid twice.

`user_data["group_start"]` only says that these hints are on (memory only: after a restart the private chat
still pays and teaches everything). `user_data["group_link"]` is the way back to the group."""

from __future__ import annotations

import logging
import re
from types import SimpleNamespace

from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes, TypeHandler

from bio_lab.models import Creature, DailyActionLog
from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, NAV, PRIMARY, btn
from bot.utils import run_db, send_screen
from game import constants, keywords
from game.emoji import get_emoji

logger = logging.getLogger(__name__)
KEY, LINK = "group_start", "group_link"
GROUPS = ("group", "supergroup")
# words that work, or explain something, without a kaiju; every other game word shows the egg instead
FREE_WORDS = {"help", "spit", "friends", "leaderboard", "alliance", "auctions_gone"}
_HAVE: set[int] = set()   # players known to own a kaiju: the check costs one query per player and process
_PAYLOAD = re.compile(r"^g_(\d+)_(\d+)$")


def has_no_kaiju(tg_user) -> bool:
    if tg_user.id in _HAVE:
        return False
    if not Creature.objects.filter(owner_id=tg_user.id).exists():
        return True
    if len(_HAVE) > 50_000:
        _HAVE.clear()
    _HAVE.add(tg_user.id)
    return False


def is_play_word(text: str) -> bool:
    """A word of the game that means nothing without a kaiju."""
    action = keywords.match(text)
    return action not in FREE_WORDS if action else keywords.building_type_for_word(keywords.normalize(text)) is not None


# ── the way to the private chat and back ─────────────────────────────────────
def private_url(chat, message_id: int | None) -> str:
    from config import BOT_USERNAME

    inner = str(chat.id)[4:] if str(chat.id).startswith("-100") else "0"   # only supergroups have links
    return f"https://t.me/{BOT_USERNAME}?start=g_{inner}_{message_id or 0}"


def link_from(payload: str) -> str | None:
    """«/start g_<group>_<message>» → the link back into that group; '' = came from a group without links."""
    found = _PAYLOAD.match(payload)
    if found is None:
        return None
    return f"https://t.me/c/{found[1]}/{found[2]}" if found[1] != "0" and found[2] != "0" else ""


def back_row(context) -> list:
    link = (context.user_data or {}).get(LINK)
    return [btn("برگشت به گروه", emoji_key="btn_back", style=NAV, url=link)] if link else []


def fight_waits(user) -> bool:
    """Hatched, but the private chat's first fight (with two kaijus to free) was not played and no hunt was made."""
    return (not user.onboarding_completed and user.story_step <= 1
            and not DailyActionLog.objects.filter(user=user, action__in=("hunt", "onboarding_loot")).exists())


# ── the egg ──────────────────────────────────────────────────────────────────
def egg_button(owner_id: int = 0, label: str = "شکستن تخم") -> list:
    """`owner_id` 0 = an egg for whoever taps it (the welcome message)."""
    return [btn(label, emoji_key="btn_hatch", style=CONFIRM, callback_data=f"gegg:{owner_id}")]


async def offer(update: Update, context: ContextTypes.DEFAULT_TYPE, prize: bool = False) -> None:
    """«Your egg is waiting», in the group, with the egg itself."""
    from game.media import FEATURES_DIR

    user = update.effective_user
    head = (f"🎁 {user.mention_html()}، جایزه‌ت رو گرفتی، ولی <b>هنوز کایجو نداری!</b>" if prize
            else f"🥚 {user.mention_html()}، <b>یه تخم کایجو منتظرته!</b>")
    text = (f"{head}\n\nاول باید کایجوی خودت رو داشته باشی. همین‌جا بشکنش و ببین چی ازش درمیاد!\n"
            "<i>رایگانه و فقط یه لمس طول می‌کشه.</i>")
    await _post(update, text, str(FEATURES_DIR / "first_hatch.png"), InlineKeyboardMarkup([egg_button(user.id)]))


async def _post(update: Update, text: str, photo: str | None, keyboard: InlineKeyboardMarkup) -> None:
    """A NEW message under the one that was sent or tapped: the tapped one may be everybody's (a prize, the welcome)."""
    fresh = SimpleNamespace(callback_query=None, effective_message=update.effective_message,
                            effective_chat=update.effective_chat, effective_user=update.effective_user)
    await send_screen(fresh, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _hatch_sync(tg_user) -> dict | None:
    """The kaiju, its card and the prize of step 1; None = they already own one."""
    from bot.handlers import private
    from bot.handlers.lesson import _advance_sync
    from game.creature import effective_stats
    from game.media import get_creature_image_path

    user, _ = get_or_create_user(tg_user)
    if Creature.objects.filter(owner=user).exists():
        return None
    if user.lab_name is None:
        private._auto_lab_name(user, tg_user)
    _user, creature, items = private._onboarding_hatch_sync(tg_user)
    state = _advance_sync(tg_user)
    stats = effective_stats(creature, items)
    return {"name": creature.name, "element": creature.element, "hp": stats["hp"], "atk": stats["atk"],
            "power": private._creature_power(creature, items), "photo": get_creature_image_path(creature),
            "prize": state["claimed"][0]["reward_text"] if state["claimed"] else ""}


async def egg_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = update.callback_query, update.effective_user
    owner_id = int(query.data.split(":")[1])
    if owner_id not in (0, user.id):
        await query.answer(f"این تخم یکی دیگه‌ست 🙂 تو هم بنویس «{keywords.word_for('start')}» تا تخم خودت بیاد.", show_alert=True)
        return
    born = await run_db(_hatch_sync, user)
    if born is None:
        await query.answer(f"تو که کایجو داری! بنویس «{keywords.word_for('hunt')}» و بزن به دل شکار.", show_alert=True)
        return
    _HAVE.add(user.id)
    context.user_data[KEY] = 1
    await query.answer("🐣 شکست!")
    chat, hunt = update.effective_chat, keywords.word_for("hunt")
    text = (
        f"🐣 <b>{born['name']} به دنیا اومد!</b>\n"
        f"کایجوی {user.mention_html()} · {constants.element_label(born['element'])}\n\n"
        f"❤️ <code>{born['hp']:,}</code>  ·  ⚔️ <code>{born['atk']:,}</code>  ·  💪 <code>{born['power']:,}</code>\n"
        + (f"🎁 {born['prize']}\n" if born["prize"] else "")
        + f"\n👣 <b>قدم 1 از 3: اولین شکار</b>\n<blockquote>همین‌جا بنویس «{hunt}» و به یه حریف ضعیف‌تر حمله کن.</blockquote>")
    keyboard = InlineKeyboardMarkup([
        [btn("بزن بریم شکار", emoji_key="btn_hunt", style=CONFIRM, callback_data=f"grp:hunt:{user.id}")],
        [btn("ادامه توی پیوی: 2 کایجوی رایگان", emoji_key="btn_gift", style=PRIMARY, url=private_url(chat, query.message.message_id))],
    ])
    await _post(update, text, born["photo"], keyboard)
    if owner_id:   # their own egg card is over; the welcome message stays for the others
        try:
            await query.message.delete()
        except TelegramError:
            pass


# ── the three steps ──────────────────────────────────────────────────────────
def _step_card(state: dict, who: str, chat, message_id) -> tuple[str, InlineKeyboardMarkup, bool]:
    """(text, keyboard, whether the hints are over) after a step was done in the group."""
    from bot.handlers.lesson import helpers_text, prize_text

    parts = [f"{get_emoji('celebrate')} <b>آفرین {who}! «{state['claimed'][0]['title']}» انجام شد.</b>\n🎁 {prize_text(state['claimed'])}"]
    if state["helpers"]:
        parts.append(helpers_text(state["helpers"]))
    url, over = private_url(chat, message_id), state["after"] >= 3
    if not over:
        word = keywords.word_for("upgrade")
        parts.append(f"👣 <b>قدم 2 از 3: غذا بده</b>\n<blockquote>بنویس «{word}» و «تغذیه» رو بزن؛ غذا یعنی تجربه و کایجوی قوی‌تر.</blockquote>")
    else:
        parts.append("👣 <b>قدم 3 از 3: پایگاهت رو بساز</b>\n<blockquote>ساختمون‌ها حتی وقتی نیستی برات طلا درمیارن. "
                     "پایگاهت توی پیوی رباته؛ قدم‌به‌قدم نشونت می‌ده و هر قدم جایزه داره.\n"
                     f"توی گروه هم هر وقت خواستی «{keywords.word_for('help')}» رو بفرست.</blockquote>")
    rows = [[btn("ساختن پایگاه توی پیوی" if over else "ادامه توی پیوی", emoji_key="btn_buildings" if over else "btn_next",
                 style=CONFIRM if over else NAV, url=url)]]
    return "\n\n".join(parts), InlineKeyboardMarkup(rows), over


def _progress_sync(tg_user) -> dict | None:
    from bot.handlers.lesson import _advance_sync

    return _advance_sync(tg_user)


async def _after(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """After every update of a newcomer who hatched in a group: is the next step done?"""
    chat = update.effective_chat
    if chat is None or chat.type not in GROUPS or not (context.user_data or {}).get(KEY):
        return
    if (getattr(update.callback_query, "data", None) or "").startswith("gegg:"):
        return
    try:
        state = await run_db(_progress_sync, update.effective_user)
        if not state["claimed"]:
            if state["after"] >= 3:   # went on in the private chat meanwhile
                context.user_data.pop(KEY, None)
            return
        message = update.effective_message
        text, keyboard, over = _step_card(state, update.effective_user.mention_html(), chat, getattr(message, "message_id", None))
        if over:
            context.user_data.pop(KEY, None)
        await context.bot.send_message(chat.id, text, parse_mode="HTML", reply_markup=keyboard)
    except Exception:  # noqa: BLE001 — a hint; the private chat pays and teaches the step too
        logger.exception("group start step failed")


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(egg_callback, pattern=r"^gegg:\d+$"))
    application.add_handler(TypeHandler(Update, _after), group=102)

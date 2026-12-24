"""The first two minutes in the chat (owner 2026-12-24: «یکم هیجانی‌ترش کن اولشو … ممکنه کاربر سریع منصرف شه»).

Most newcomers play here and not in the Mini App, and the start used to be three taps on plain cards. Now the
egg takes three hits and cracks a bit more with each, the first opponent is a real beast with two caged
kaijus behind it, and the fight has rounds with a choice. Every tap answers at once: nothing waits or sleeps.
The rounds are a show (the newcomer always wins) and keep no state: the round is in the button. What is
given is decided in private.py (`_onboarding_hatch_sync`, `_onboarding_hunt_sync`), once per player."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import get_active_creature, get_or_create_user
from bot.buttons import CONFIRM, DANGER, PRIMARY, btn
from bot.utils import run_db, send_screen
from game import constants

logger = logging.getLogger(__name__)
PARTY, FIRE = "5046509860389126442", "5104841245755180586"   # Telegram's free message effects (private chats only)

# what each element's special attack looks like
_POWER = {
    "fire": "گلوله‌ی آتیش", "water": "موج کوبنده", "earth": "مشت سنگی", "electric": "صاعقه",
    "crystal": "تیغ بلوری", "plasma": "انفجار پلاسما",
}


async def burst(update: Update, text: str, photo: str | None, keyboard: InlineKeyboardMarkup, effect: str = PARTY) -> None:
    """A big moment: a NEW message, because only those carry Telegram's full-screen effect. The tapped one goes
    away after it; if the effect is refused, the same screen is shown the normal way."""
    message = update.effective_message
    fresh = SimpleNamespace(callback_query=None, effective_message=message, effective_chat=update.effective_chat,
                            effective_user=update.effective_user)
    try:
        if await send_screen(fresh, text, photo=photo, parse_mode="HTML", reply_markup=keyboard, message_effect_id=effect):
            try:
                await message.delete()
            except TelegramError:
                pass
            return
    except TelegramError as exc:
        logger.info("first fight effect: %s", exc)
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


# ── the egg ──────────────────────────────────────────────────────────────────
_EGG = {
    1: ("🥚 تَق! یه ترک افتاد", "🥚 <b>تَق! پوسته ترک خورد…</b>\n\nیه چیزی اون تو بیدار شد و داره از داخل می‌کوبه.\n<code>▰▱▱</code>",
        "محکم‌تر بزن"),
    2: ("💥 داره می‌شکنه!", "💥 <b>نور از لای ترک‌ها زد بیرون!</b>\n\nغار داره می‌لرزه… فقط یه ضربه‌ی دیگه!\n<code>▰▰▱</code>",
        "ضربه‌ی آخر"),
}


async def egg_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from game.media import FEATURES_DIR

    query = update.callback_query
    hit = int(query.data.rsplit(":", 1)[1])
    toast, text, label = _EGG[hit]
    await query.answer(toast)
    following = "onboarding:hatch" if hit == 2 else f"onboarding:egg:{hit + 1}"
    await send_screen(update, text, photo=str(FEATURES_DIR / f"first_hatch_{hit}.jpg"), parse_mode="HTML",
                      reply_markup=InlineKeyboardMarkup([[btn(label, emoji_key="btn_hatch", style=CONFIRM, callback_data=following)]]))


# ── the fight ────────────────────────────────────────────────────────────────
def rival_of(creature) -> tuple[str, str]:
    """(name, picture key) of the beast: always the same for one kaiju, and of an element it beats."""
    from game.media import KAIJU_DIR, SPECIES_TO_SLUG

    weak = constants.ELEMENT_STRONG_AGAINST.get(creature.element) or []
    weak = [weak] if isinstance(weak, str) else list(weak)
    names = [n for e in weak for n in constants.SPECIES_NAMES.get(e, []) if (KAIJU_DIR / f"{SPECIES_TO_SLUG.get(n)}_base.jpg").is_file()]
    names = names or [n for n in constants.SPECIES if n != creature.name and n in SPECIES_TO_SLUG]
    name = names[creature.id % len(names)]
    return name, f"{SPECIES_TO_SLUG[name]}_base"


def fight_sync(tg_user) -> dict | None:
    """What the rounds show, or None when the first fight is already over (a kept button)."""
    from bot.handlers.private import _creature_power
    from game.creature import effective_stats
    from game.equipment import get_equipped_items
    from game.media import KAIJU_DIR

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    if creature is None or user.onboarding_completed:
        return None
    items = get_equipped_items(creature)
    name, key = rival_of(creature)
    return {"me": creature.name, "power": _creature_power(creature, items), "hp": effective_stats(creature, items)["hp"],
            "rival": name, "photo": str(KAIJU_DIR / f"{key}.jpg"), "special": _POWER.get(creature.element, "ضربه‌ی ویژه"),
            "element": constants.element_label(creature.element)}


def _bar(share: float) -> str:
    full = max(1, round(share * 10)) if share > 0 else 0
    return "█" * full + "░" * (10 - full)


def _hp(name: str, hp: int, share: float, mark: str) -> str:
    return f"{mark} <b>{name}</b>\n<code>{_bar(share)}</code> <code>{round(hp * share):,}/{hp:,}</code>"


def intro(f: dict) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"🌲 <b>{f['rival']} راهت رو بست!</b>\n"
        "پشت سرش یه قفسه و دو تا کایجوی کوچیک توش گیر افتادن.\n\n"
        f"💪 قدرت تو: <code>{f['power']:,}</code>\n"
        f"👹 قدرت حریف: <code>{max(1, f['power'] * 6 // 10):,}</code>\n\n"
        "<blockquote>💡 قبل از هر حمله این دو تا عدد رو با هم مقایسه کن. الان تو قوی‌تری!</blockquote>"
    )
    return text, InlineKeyboardMarkup([[btn("حمله", emoji_key="btn_attack", style=DANGER, callback_data="onboarding:round:1:s")]])


_BLOWS = {
    "s": ("⚔️ خورد!", "⚔️ <b>{me} جهید و پنجه کشید!</b>\n{rival} چند قدم عقب رفت و نعره زد."),
    "d": ("💨 جاخالی دادی!", "💨 <b>چه جاخالی‌ای!</b>\nضربه‌ی {rival} خورد به صخره و {me} از پشت زدش."),
    "c": ("💥 ضدحمله!", "💥 <b>ضدحمله!</b>\n{me} ضربه رو به جون خرید و دو برابرش رو پس داد."),
}
_MINE = {"s": 1.0, "d": 1.0, "c": .72}   # how much of the newcomer's own HP is left after a move


def round_card(f: dict, number: int, move: str) -> tuple[str, str, InlineKeyboardMarkup]:
    """(toast, text, keyboard) after the player's `move` in round 1 or 2."""
    toast, blow = (t.format(**f) for t in _BLOWS[move])
    rival_hp = max(10, f["hp"] * 6 // 10)
    state = (f"{_hp(f['me'], f['hp'], _MINE[move], '🟢')}\n{_hp(f['rival'], rival_hp, .62 if number == 1 else .14, '🔴')}")
    if number == 1:
        text = f"{blow}\n\n{state}\n\n⚠️ <b>{f['rival']} داره خیز برمی‌داره! چیکار می‌کنی؟</b>"
        rows = [[btn("جاخالی بده", emoji_key="btn_shield", style=PRIMARY, callback_data="onboarding:round:2:d")],
                [btn("ضدحمله بزن", emoji_key="btn_attack", style=DANGER, callback_data="onboarding:round:2:c")]]
    else:
        text = f"{blow}\n\n{state}\n\n🔥 <b>دیگه جون نداره! با «{f['special']}» تمومش کن!</b>"
        rows = [[btn(f"{f['special']}!", emoji_key="btn_skill", style=DANGER, callback_data="onboarding:fight")]]
    return toast, text, InlineKeyboardMarkup(rows)


async def round_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, number, move = query.data.split(":")
    f = await run_db(fight_sync, update.effective_user)
    if f is None:
        from bot.handlers.private import me

        await query.answer()
        await me(update, context)
        return
    toast, text, keyboard = round_card(f, int(number), move)
    await query.answer(toast)
    await send_screen(update, text, photo=f["photo"], parse_mode="HTML", reply_markup=keyboard)


def victory_picture(creature) -> str | None:
    """The group fight's card with these two on it; drawn once per pair and kept."""
    from bot.group_card import fighter_key, render

    try:
        mine, (_, rival) = fighter_key(creature), rival_of(creature)
        folder = Path(tempfile.gettempdir()) / "kaiju_first_win"
        path = folder / f"{rival}__{mine}.jpg"
        if not path.is_file():
            folder.mkdir(exist_ok=True)
            part = path.with_suffix(f".{os.getpid()}.part")
            part.write_bytes(render([rival, mine], True))
            os.replace(part, path)
        return str(path)
    except Exception:  # noqa: BLE001 — the picture is an extra, the prize is already paid
        logger.warning("first win picture failed", exc_info=True)
        return None


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(egg_callback, pattern=r"^onboarding:egg:[12]$"))
    application.add_handler(CallbackQueryHandler(round_callback, pattern=r"^onboarding:round:(?:1:s|2:[dc])$"))

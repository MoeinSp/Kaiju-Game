"""Short cards for groups (owner 2026-12-30: «کارت‌های گروه توضیحات زیاد و خسته‌کننده دارن»).

A group card says what the player needs now: name, numbers, price. The rules stand behind a «❔» button that
answers with an alert, and the private chat keeps its full screens. `on()` tells a renderer which one it draws:
the first handler of every update sets it (bot/middleware.py note_origin), and run_db carries it into the DB thread."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

from telegram import Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.buttons import NAV, btn
from game import constants, festival, worldboss
from game.emoji import get_emoji

_ON: ContextVar[bool] = ContextVar("brief_cards", default=False)

# what a «❔» button answers: plain text, 200 characters at most (Telegram's limit for an alert)
HELP = {
    "bank": (f"هر روز {constants.BANK_INTEREST_PERCENT}٪ موجودی بانک، سود می‌گیری و می‌ره توی طلای آزادت.\n"
             "سقف برداشت هر روز ساعت 12 شب از نو باز می‌شه.\n"
             "برای انتقال هیولا، بانک هر دو نفر باید هم‌سطح ستاره‌هاش باشه."),
    "guardian": ("فقط با «تسخیر» محافظ می‌شی.\nجا خالی باشه: اولین نفر، بدون جنگ.\nپر باشه: باید محافظ رو شکست بدی.\n"
                 "با «استعفا»، رفتن از گروه یا محافظ گروه دیگه شدن، جا خالی می‌شه."),
    "boss": (f"غول برای کل سرور میاد و {worldboss.DURATION_MINUTES} دقیقه می‌مونه.\n"
             f"هر نفر {worldboss.HITS_PER_PLAYER} ضربه داره (هر کدوم {worldboss.ENERGY_COST} انرژی).\n"
             "هر چی همه بیشتر بزنن، جعبه‌ی بهتری به همه می‌رسه."),
    "team": ("تا 3 هیولا انتخاب کن.\nدانجن، سیاه‌چال، برج و شکار: هر 3 تا می‌جنگن.\nآرنا و «اتک»: دو تای قوی‌تر.\n"
             "هر 3 هم‌عنصر باشن: +10٪ حمله."),
    "pass": ("امتیاز پاس: شکار، برد آرنا، ارتقای ساختمان و ورود روزانه.\n"
             "پاس سلطنتی مال اشتراک طلاییه؛ با گرفتنش جایزه‌ی سطح‌هایی که رسیدی هم باز می‌شه."),
    "festival": (f"هر ماه از روز {festival.FESTIVAL_START_DAY} تا {festival.FESTIVAL_END_DAY}.\n"
                 "از همه‌ی کارهات سکه‌ی جشنواره می‌افته و از فروشگاهش خرید می‌کنی.\nسکه‌ها آخر جشنواره باطل می‌شن."),
}


def on() -> bool:
    return _ON.get()


def set_for(chat) -> None:
    _ON.set(chat is not None and chat.type in ("group", "supergroup"))


@contextmanager
def full():
    """The long version of a card, inside a group too («دیدن همه»)."""
    token = _ON.set(False)
    try:
        yield
    finally:
        _ON.reset(token)


def help_button(key: str, label: str = "توضیح"):
    assert key in HELP
    return btn(label, emoji_key="btn_help", style=NAV, callback_data=f"ghelp:{key}")


async def _help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer(HELP.get(query.data.split(":", 1)[1], "این راهنما دیگه نیست."), show_alert=True)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(_help, pattern=r"^ghelp:\w+$"))


# ── small pieces the short cards share ────────────────────────────────────────
def bar(current: int, total: int, width: int = 10) -> str:
    return constants.render_bar(current, total, width=width)


def icon(element: str | None) -> str:
    """The element's emoji alone (empty for things without one)."""
    key = constants.ELEMENT_EMOJI_KEYS.get(element or "")
    return get_emoji(key) if key else ""


def edge(mine: str | None, theirs: str | None) -> str:
    if not mine or not theirs:
        return ""
    mult = constants.element_multiplier(mine, theirs)
    if mult > 1:
        return "✅ عنصر تو برتره (<code>+20٪</code>)"
    if mult < 1:
        return "⚠️ عنصر حریف برتره (<code>+20٪</code>)"
    return "➖ عنصرها برابرن"


def place(i: int) -> str:
    """«🥇 🥈 🥉 4. 5.» for the i-th row (from 0)."""
    return get_emoji(("medal_gold", "medal_silver", "medal_bronze")[i]) if i < 3 else f"{i + 1}."


def span(seconds: float, exact: bool = False) -> str:
    """«5 روز», «19 ساعت», «40 دقیقه»; `exact` adds the next smaller unit."""
    seconds = max(0, int(seconds))
    units = ((86400, "روز"), (3600, "ساعت"), (60, "دقیقه"), (1, "ثانیه"))
    for i, (size, name) in enumerate(units):
        if seconds >= size or size == 1:
            text = f"<code>{seconds // size}</code> {name}"
            if exact and i + 1 < len(units) - 1:
                rest = seconds % size // units[i + 1][0]
                if rest:
                    text += f" و <code>{rest}</code> {units[i + 1][1]}"
            return text
    return ""

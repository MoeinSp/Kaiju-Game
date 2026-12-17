from telegram import Update
from telegram.ext import CommandHandler, ContextTypes, filters

from bio_lab.repository import get_or_create_user
from bot.buttons import back_only_keyboard
from bot.utils import mission_reward_text, run_db, send_screen
from game.creature import GameError
from game.emoji import get_emoji
from game.wheel import spin

_KIND_EMOJI_KEY = {
    "coins": "coin",
    "dna": "dna",
    "diamonds": "diamond",
    "speedup": "speedup",
    "xp_capsule": "potion",
    "creature": "creature",
    "equipment": "equipment",
    "jackpot": "wheel",
}


def _wheel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return spin(user)


async def wheel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        prize = await run_db(_wheel_sync, update.effective_user)
    except GameError as exc:
        await send_screen(update, str(exc), parse_mode=None, reply_markup=back_only_keyboard("menu:hub_city", "بازگشت به شهر"))
        return

    emoji_key = _KIND_EMOJI_KEY.get(prize.get("kind"), "wheel")
    emoji = get_emoji(emoji_key)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("wheel")
    await send_screen(update,
        f"{get_emoji('wheel')} <b>گردونه‌ی شانس روزانه</b>\n\n"
        f"<tg-spoiler>{emoji} {prize['label']}</tg-spoiler>\n\n"
        "<blockquote>فردا دوباره سر بزن، یه چرخش دیگه منتظرته.</blockquote>"
        + "".join(
            f"\n{get_emoji('mission')} مأموریت «{m['label']}» تکمیل شد! {mission_reward_text(m)}"
            for m in prize.get("missions", [])
        ),
        photo=photo,
        parse_mode="HTML",
        reply_markup=back_only_keyboard("menu:hub_city", "بازگشت به شهر"),
    )


def register(application) -> None:
    application.add_handler(CommandHandler("wheel", wheel_cmd, filters.ChatType.PRIVATE))

from telegram import ChatMemberUpdated, InlineKeyboardMarkup, Update
from telegram.ext import ChatMemberHandler, ContextTypes

from game.constants import MIN_GROUP_MEMBERS
from game.emoji import get_emoji

IN_CHAT_STATUSES = ("member", "administrator", "creator")


def _build_welcome_text() -> str:
    """Built fresh per-send (not a module constant) so it reflects the owner's
    current Premium emoji choices.

    Deliberately advertises **one** thing — the word «راهنما» — instead of a list
    of slash commands. The group is played with plain words now, and a welcome
    that opens with six /commands teaches the wrong interface on first contact.
    """
    from game import keywords

    return (
        f"{get_emoji('creature')} <b>سلام! من Kaiju Legends هستم</b> {get_emoji('raid_boss')}\n"
        "بازیِ رشد و ترکیب ژنتیکی هیولا — همینجا توی گروه می‌شه به بقیه حمله کرد، هیولای وحشی احضار کرد، "
        "دسته‌جمعی شکارش کرد و محافظ گروه شد.\n\n"
        f"{get_emoji('book')} <b>بازی با کلمه‌ست، نه دستور.</b>\n"
        f"<blockquote>کافیه کلمه‌ی <b>«{keywords.word_for('help')}»</b> رو بفرستی تا همه‌چیز "
        "دسته‌بندی‌شده برات بیاد.\n"
        f"مثلاً «{keywords.word_for('creature')}» کارت هیولات رو می‌آره و "
        f"«{keywords.word_for('reward')}» بهت جایزه می‌ده.</blockquote>\n\n"
        "🥚 <b>برای شروع:</b> دکمه‌ی پایین رو بزن؛ تخمت همین‌جا می‌شکنه و کایجوی خودت به دنیا میاد. هر کی یه تخم داره!\n\n"
        "🙏 <b>یه خواهش:</b> لطفاً من رو <b>ادمین</b> کن تا بتونم پیام‌های اضافه رو حذف کنم.\n"
        "<blockquote>🔒 فقط «حذف پیام‌ها» رو روشن کن — به هیچ دسترسی حساسی (بن، افزودن ادمین، تنظیمات) "
        "نیاز ندارم. ادمین‌بودن فقط برای اینه که تلگرام کلمه‌های شما رو به من برسونه.</blockquote>"
    )


def _bot_just_added(chat_member_update: ChatMemberUpdated) -> bool:
    was_in = chat_member_update.old_chat_member.status in IN_CHAT_STATUSES
    is_in = chat_member_update.new_chat_member.status in IN_CHAT_STATUSES
    return (not was_in) and is_in


async def on_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    result = update.my_chat_member
    if result is None or result.chat.type not in ("group", "supergroup"):
        return

    # Owner promoted the bot to admin in a Topics group → ops hub (reports/backups).
    from bot.handlers.ops_hub import maybe_activate_on_admin

    try:
        if await maybe_activate_on_admin(update, context):
            return
    except Exception:  # noqa: BLE001 — never break the normal welcome path
        pass

    if not _bot_just_added(result):
        return

    chat_id = result.chat.id
    adder = result.from_user
    from config import OWNER_TELEGRAM_ID

    adder_is_owner = adder is not None and adder.id == OWNER_TELEGRAM_ID

    # Check group member count on activation — skip for the owner's ops hub group
    # (those are often tiny private Topics groups).
    try:
        member_count = await context.bot.get_chat_member_count(chat_id=chat_id)
    except Exception:
        member_count = None

    if (
        member_count is not None
        and member_count < MIN_GROUP_MEMBERS
        and not adder_is_owner
    ):
        try:
            warning_text = (
                f"{get_emoji('warning')} <b>عدم امکان فعالیت در گروه</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚠️ این ربات فقط در گروه‌های دارای <b>حداقل {MIN_GROUP_MEMBERS} عضو</b> فعال می‌شود.\n\n"
                f"👥 تعداد اعضای فعلی این گروه: <code>{member_count}</code> نفر"
            )
            await context.bot.send_message(chat_id=chat_id, text=warning_text, parse_mode="HTML")
        except Exception:
            pass

        try:
            await context.bot.leave_chat(chat_id=chat_id)
        except Exception:
            pass
        return

    if adder is not None and not adder.is_bot:
        from bot.utils import run_db
        from game import group_growth

        try:
            await run_db(group_growth.record_adder, chat_id, result.chat.title, adder.id)
        except Exception:  # noqa: BLE001 — never block the welcome
            pass
    from bot.handlers.group_start import egg_button

    await context.bot.send_message(chat_id=chat_id, text=_build_welcome_text(), parse_mode="HTML",
                                   reply_markup=InlineKeyboardMarkup([egg_button(label="تخم من رو بشکن")]))
    # The welcome text tells the group to type words at the bot. If privacy mode
    # is on those words never reach it, so say so immediately instead of letting
    # them find out by being ignored.
    from bot.handlers.group_words import announce_setup

    await announce_setup(context.bot, chat_id)


def register(application) -> None:
    application.add_handler(ChatMemberHandler(on_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))

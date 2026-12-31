"""Photo invitations for record contests, shared by inline, guest and group handlers."""
import secrets

from django.core.signing import Signer
from telegram import InlineKeyboardMarkup, InlineQueryResultPhoto
from telegram.error import TelegramError

from bio_lab.models import User
from bot.buttons import BATTLE, CONFIRM
from bot.utils import run_db
from config import BOT_USERNAME
from game import keywords, spitgame
from game.creature import GameError
from telgame_site.mini import contests
from . import spit

GAMES = {
    "aim": ("نشانه‌گیری", "مرکز هدف متحرک رو بزن", "🎯"),
    "orbit": ("قفل مداری", "عقربه رو روی قوس طلایی قفل کن", "🌀"),
    "slash": ("برش شهاب", "شهاب رو در جهت فلش ببر", "☄️"),
}


def game_of(text):
    key = keywords.normalize(text).replace(" ", "")
    for game, aliases in (("aim", ("نشانه", "تیراندازی", "هدفگیری")),
                          ("orbit", ("مدار", "قفل")), ("slash", ("شهاب", "برش"))):
        if game in key or any(word in key for word in aliases):
            return game
    return ""


def choices():
    keys = [spit._key(False, name, emoji, "btn_spit_app", BATTLE, switch_inline_query_current_chat=name)
            for name, _, emoji in GAMES.values()]
    return [keys[:2], keys[2:]]


def _signature(payload):
    return Signer(salt="kaiju.trial.invite").signature(payload)[:12]


def invite(user, game, rich=False, room=None, main_app=True):
    title, hint, emoji = GAMES[game]
    size = room.capacity if room else contests.MAX_PLAYERS
    text = (f"{emoji} <b>{title}</b> · تا {size} نفر\n\n"
            f"{spit._who(user)} به نبرد رکوردی دعوتت کرده!\n{hint}.\n"
            "3 جان داری و هر موج سخت‌تر می‌شه. شرایط برای همه برابره. اسکیل‌ها خاموشن.\n"
            "بیشترین امتیاز برنده‌ست. جدول رتبه‌ها توی مینی‌اپه.")
    if room:
        url = f"https://t.me/{BOT_USERNAME}?startapp=trial_{room.code}" if main_app else spit._link("t"+room.code)
        button = spit._key(rich, "ورود و جدول امتیازها", "🏆", "btn_spit_app", CONFIRM, url=url)
        text += f"\n\nکد اتاق  <code>{room.code}</code>"
    else:
        payload = f"spit:rc:{user.pk}:{game}:{spit._stamp()}:{int(rich)}"
        button = spit._key(rich, "باز کردن اتاق", "🎮", "btn_spit_app", CONFIRM,
                           callback_data=payload+":"+_signature(payload))
    return spit._rich_text(rich, text), InlineKeyboardMarkup([[button]])


def photo(user, game, rich=False, room=None, main_app=True):
    title, hint, _ = GAMES[game]
    text, markup = invite(user, game, rich, room, main_app)
    return InlineQueryResultPhoto(
        id="trial_"+(room.code if room else game), photo_url=spit._pic(game), thumbnail_url=spit._pic(game, True),
        photo_width=1280, photo_height=720, title=title, description=hint+" · تا 10 نفر",
        caption=text, parse_mode="HTML", reply_markup=markup)


def shared(user, code, main_app):
    from django.utils import timezone
    from bio_lab.models import SkillContest

    room = SkillContest.objects.filter(code=code, entries__user=user, expires__gt=timezone.now()).first()
    if not room or room.entries.count() >= room.capacity:
        return []
    return [photo(user, room.game, room=room, main_app=main_app)]


def activate(data, card_id, main_app):
    payload, signature = data.rsplit(":", 1)
    if not secrets.compare_digest(_signature(payload), signature):
        raise GameError("دعوت نامعتبره.")
    _, _, uid, game, stamp, flag = payload.split(":")
    if not 0 <= spit._stamp()-int(stamp) <= spitgame.INLINE_SECONDS//60:
        raise GameError("دعوت قدیمی شده. یه دعوت تازه بفرست.")
    host = User.objects.filter(pk=int(uid), is_banned=False).first()
    if not host:
        raise GameError("این دعوت در دسترس نیست.")
    room = contests.create(host, game, contests.MAX_PLAYERS, card_id=card_id)
    return invite(host, room.game, flag=="1", room, main_app)


async def tap(update, context):
    q = update.callback_query
    card = q.inline_message_id
    if not card and q.message:
        card = spit._card_id(q.message.chat_id, q.message.message_id)
    if not card:
        await q.answer("دعوت پیدا نشد.")
        return
    try:
        text, markup = await run_db(activate, q.data, card, spit._main_app(context.bot))
    except GameError as exc:
        await q.answer(str(exc), show_alert=True)
        return
    # Update only the caption and button. Keep the original artwork in the chat.
    try:
        await spit._edit_inline(context.bot, card, text, markup)
    except TelegramError:
        await q.answer("کارت به‌روز نشد. دوباره بزن.", show_alert=True)
        return
    # Telegram may refuse a startapp link here: then the private chat, which has the button.
    link = markup.inline_keyboard[0][0].url
    for url in dict.fromkeys((link, spit._link("t"+link.rsplit("_", 1)[1].removeprefix("t")))):
        try:
            await q.answer(url=url)
            return
        except TelegramError:
            continue
    try:
        await q.answer("اتاق آماده‌ست. ورود و جدول امتیازها رو بزن.")
    except TelegramError:
        pass


"""«آموزش قدم‌به‌قدم» — the first-run tour of the private chat (owner 2026-12-04).

Shown ONCE, right after the scripted onboarding (hatch → first hunt → level 2) ends, in the same
message: one card per step with a picture, «قدم k از N», and بعدی / قبلی / رد کردن. «seen» lives
on the server (User.coach_seen key ``tour_bot``, the same list the Mini App's coach marks use),
so it never comes back; «آموزش قدم‌به‌قدم» on the guide replays it for anyone.

Existing players never get it automatically — only a player who finishes (or skips past) the
onboarding. Telegram caps a photo caption at 1024 characters, so every step stays short.
"""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.models import User
from bio_lab.repository import get_or_create_user
from bot.buttons import BACK, CONFIRM, NAV, PRIMARY, btn
from bot.utils import run_db, send_screen
from game import constants, keywords
from game.emoji import get_emoji

TOUR_KEY = "tour_bot"


def _steps() -> list[tuple[str, str, str]]:
    """(picture, title, body) — body is HTML. Built on call so the group words and numbers
    always match the live config."""
    w = keywords.word_for
    regen = constants.ENERGY_REGEN_MINUTES
    return [
        ("guide", "🦖 خوش اومدی فرمانده!",
         "اینجا یه هیولا (کایجو) داری که قوی‌ترش می‌کنی، باهاش می‌جنگی و آزمایشگاهت رو بزرگ می‌کنی.\n\n"
         "<blockquote>توی چند قدم کوتاه نشونت می‌دم هر دکمه چیکار می‌کنه. هر وقت خواستی می‌تونی رد کنی؛ "
         "از «راهنما» هم همیشه دوباره در دسترسه.</blockquote>"),
        ("missions", "🧭 قدم بعدی: همیشه بدون الان چیکار کنی",
         "بالای منوی اصلی یه دکمه‌ی <b>«قدم بعدی»</b> هست. هر بار یه کار کوچیک ازت می‌خواد "
         "(یه شکار، یه ارتقا، یه ساختمون…) و وقتی انجامش بدی <b>خودکار جایزه‌ش رو می‌گیری</b>.\n\n"
         "<blockquote>اگه نمی‌دونی چیکار کنی، فقط همین دکمه رو دنبال کن — قدم‌به‌قدم کل بازی رو یادت می‌ده.</blockquote>"),
        ("cat_rewards", "🎁 پاداش امروز: همه‌ی جایزه‌ها یه‌جا",
         "دکمه‌ی <b>«پاداش امروز»</b> هر چیزی که آماده‌ست رو یه‌جا نشون می‌ده: تولید معدن‌ها، گردونه‌ی رایگان، "
         "باکس‌های رایگان، جعبه‌های آرنا و هیولاهای برگشته از مأموریت.\n\n"
         "<blockquote>روزی چند بار بزنش و با <b>«دریافت همه»</b> همه رو با یه لمس بگیر. "
         "هر روز که بیای جایزه‌ی ورود هم می‌گیری و هر روز پشت‌سرهم بیشتر می‌شه.</blockquote>"),
        ("hunt", "⚔️ نبرد: طلا، دی‌ان‌ای و تجربه",
         "از دکمه‌ی <b>«نبرد»</b> برو <b>«شکار»</b>: با هیولاهای وحشی می‌جنگی و طلا، دی‌ان‌ای و تجربه (XP) می‌گیری. "
         f"هر شکار {constants.HUNT_ENERGY_COST} انرژی می‌خواد و انرژی هر {regen} دقیقه یکی پر می‌شه.\n\n"
         "<blockquote>بعداً <b>آرنا</b> (جنگ با بازیکن‌ها برای کاپ)، <b>دانجن</b>، <b>برج موگن</b>، <b>غول سرگردان</b> "
         "و <b>جام آخر هفته</b> هم همین‌جا باز می‌شن.</blockquote>"),
        ("upgrade", "🔧 هیولا: قوی‌ترش کن",
         "توی <b>«هیولا ← ارتقا»</b> با غذا دادن سطح هیولات رو بالا می‌بری و بال، زره، نیش و زهرش رو ارتقا می‌دی. "
         "تجهیزات (سلاح، زره و…) هم همین‌جا پوشیده می‌شن.\n\n"
         "<blockquote>توی <b>«کلکسیون»</b> همه‌ی هیولاهات هستن و هیولای فعالت رو عوض می‌کنی. "
         "بعداً <b>ادغام</b> (ستاره‌ی بیشتر) و <b>غار</b> (تخم‌گذاری) هم باز می‌شن.</blockquote>"),
        ("idle", "🏰 پایگاه: تولید خودکار",
         "توی <b>«پایگاه»</b> معدن طلا، دی‌ان‌ای و الماس می‌سازی که حتی وقتی نیستی برات تولید می‌کنن.\n\n"
         "<blockquote><b>تالار مِهر</b> مهم‌ترین ساختمونه: سطحش قفل بقیه‌ی بخش‌های بازی رو باز می‌کنه. "
         "هر وقت یه دکمه قفل بود، یعنی باید تالار رو ارتقا بدی.</blockquote>"),
        ("hub_shop", "🛒 فروشگاه: باکس و پیشنهادها",
         "توی <b>«فروشگاه»</b> باکس ژنتیکی (با طلا و دی‌ان‌ای) هیولا، تجهیزات یا جایزه می‌ده و "
         "باکس الماسی همیشه هیولا می‌ده؛ دو تا از باکس‌های الماسی هر روز یک بار رایگانن.\n\n"
         "<blockquote>فروشگاه روزانه، حفاظ (جلوی غارت) و اشتراک VIP هم همین‌جان.</blockquote>"),
        ("battlepass", "🌐 شهر: مأموریت‌ها و رویدادها",
         "توی <b>«شهر»</b> مأموریت‌های روزانه و هفتگی، گردونه، لیگ، پاس فصلی، رویداد هفته و اتحاد هست.\n\n"
         "<blockquote>مأموریت‌های روزانه رو هر روز انجام بده — بیشترین جایزه‌ی رایگان بازی از اونجاست. "
         "پروفایل و تنظیم اعلان‌ها هم توی شهره.</blockquote>"),
        ("alliance", "👥 بازی توی گروه",
         "ربات رو به گروهت اضافه کن (دکمه‌ی <b>«افزودن به گروه»</b> پایین منو). توی گروه فقط کافیه خود کلمه رو بفرستی، "
         f"مثلاً <code>{w('creature')}</code>، <code>{w('hunt')}</code> یا <code>{w('attack')}</code>.\n\n"
         f"<blockquote>هر گروه می‌تونه اتحاد خودش رو داشته باشه. لیست کامل کلمه‌ها با فرستادن <code>{w('help')}</code> توی گروه میاد.</blockquote>"),
        ("collection", "📱 مینی‌اپ",
         "دکمه‌ی <b>«مینی‌اپ بازی»</b> همه‌ی بازی رو با صفحه‌های تصویری باز می‌کنه — همون حساب، همون هیولاها. "
         "هر جا راحت‌تری بازی کن؛ هر کاری اینجا بکنی اونجا هم هست.\n\n"
         "<blockquote>توی «راهنما»ی مینی‌اپ یه <b>مسیر یادگیری</b> تصویری هست: قدم‌به‌قدم کل بازی رو نشونت می‌ده و "
         "سر هر قدم جایزه می‌گیری. اعلان‌ها هم توی همین چت میان.</blockquote>"),
        ("guide", "🚀 آماده‌ای!",
         "خلاصه‌ش این شد:\n"
         "<blockquote>1️⃣ دکمه‌ی <b>«قدم بعدی»</b> رو دنبال کن\n"
         "2️⃣ هر روز <b>«پاداش امروز»</b> رو بزن\n"
         "3️⃣ شکار کن و هیولات رو ارتقا بده\n"
         "4️⃣ تالار مِهر رو بالا ببر تا بخش‌های تازه باز بشن</blockquote>\n"
         "هر سؤالی داشتی، <b>«راهنما»</b> توی منو کامل توضیح داده. موفق باشی فرمانده!"),
    ]


def app_tour_button(label: str = "آموزش در مینی‌اپ"):
    """A button that opens the Mini App straight into its step-by-step tour (?go=tour).
    Private chats only (Telegram allows web_app buttons there); None without a Mini App host."""
    from telegram import WebAppInfo

    from bot.handlers.miniapp import base_url

    origin = base_url()
    if not origin:
        return None
    return btn(label, emoji_key="btn_collection", style=PRIMARY, web_app=WebAppInfo(url=f"{origin}/app/?go=tour"))


def app_button(label: str = "ادامه توی مینی‌اپ", style=PRIMARY):
    """A plain «open the Mini App» button (its home: a newcomer gets the «اولین ورود» moment and the
    lobby tour there). Private chats only; None without a Mini App host."""
    from telegram import WebAppInfo

    from bot.handlers.miniapp import base_url

    origin = base_url()
    if not origin:
        return None
    return btn(label, emoji_key="btn_collection", style=style, web_app=WebAppInfo(url=f"{origin}/app/"))


def _has_creature_sync(tg_user) -> bool:
    from bio_lab.repository import get_active_creature

    user, _ = get_or_create_user(tg_user)
    return get_active_creature(user) is not None


async def start_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """/start tour — from the «آموزش» button on the group help card (a group can't hold a web_app
    button). A player who hasn't hatched yet goes through the onboarding instead (False)."""
    if not await run_db(_has_creature_sync, update.effective_user):
        return False
    rows = []
    app_btn = app_tour_button("آموزش قدم‌به‌قدم در مینی‌اپ")
    if app_btn:
        rows.append([app_btn])
    rows.append([btn("آموزش همین‌جا توی ربات", emoji_key="btn_help", style=NAV, callback_data="tour:0")])
    await update.effective_message.reply_text(
        f"{get_emoji('book')} <b>آموزش قدم‌به‌قدم</b>\n\n"
        "<blockquote>توی مینی‌اپ روی هر بخش صفحه‌ی اصلی نور می‌افته و توضیح می‌ده چیکار می‌کنه؛ "
        "توی ربات هم یه تور کوتاه از همه‌ی دکمه‌ها هست.</blockquote>",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )
    return True


def tour_seen(user: User) -> bool:
    return TOUR_KEY in (user.coach_seen or [])


def _mark_seen_sync(tg_user) -> None:
    from django.db import transaction

    user, _ = get_or_create_user(tg_user)
    with transaction.atomic():   # locked: the Mini App may save its own keys at the same moment
        seen = list(User.objects.select_for_update().values_list("coach_seen", flat=True).get(pk=user.pk) or [])
        if TOUR_KEY not in seen:
            User.objects.filter(pk=user.pk).update(coach_seen=seen + [TOUR_KEY])


def step_screen(i: int, header: str = "") -> tuple[str, str | None, InlineKeyboardMarkup]:
    """(text, photo path, keyboard) of step i (clamped)."""
    from game.media import get_feature_image_path

    steps = _steps()
    n = len(steps)
    i = max(0, min(i, n - 1))
    pic, title, body = steps[i]
    bar = "▰" * (i + 1) + "▱" * (n - i - 1)
    text = (
        (header + "\n\n" if header else "")
        + f"{get_emoji('book')} <b>آموزش · قدم {i + 1} از {n}</b>\n<code>{bar}</code>\n\n"
        + f"<b>{title}</b>\n\n{body}"
    )
    rows = []
    if i < n - 1:
        nav = [btn("بعدی", emoji_key="btn_next", style=CONFIRM, callback_data=f"tour:{i + 1}")]
        if i > 0:
            nav.append(btn("قبلی", emoji_key="btn_back", style=BACK, callback_data=f"tour:{i - 1}"))
        rows.append(nav)
        if i == 0:
            app_btn = app_button("آموزش تصویری توی مینی‌اپ (پیشنهادی)")
            if app_btn:
                rows.append([app_btn])
        rows.append([btn("رد کردن آموزش", emoji_key="btn_cancel", style=NAV, callback_data="tour:skip")])
    else:
        rows.append([btn("شروع بازی", emoji_key="btn_hunt", style=PRIMARY, callback_data="tour:done")])
        app_btn = app_tour_button()
        if app_btn:
            rows.append([app_btn])
        rows.append([btn("راهنمای کامل", emoji_key="btn_help", style=NAV, callback_data="tour:guide"),
                     btn("قبلی", emoji_key="btn_back", style=BACK, callback_data=f"tour:{i - 1}")])
    return text, get_feature_image_path(pic), InlineKeyboardMarkup(rows)


async def show_step(update: Update, i: int, header: str = "") -> None:
    text, photo, keyboard = step_screen(i, header)
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def tour_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    arg = query.data.split(":", 1)[1]
    if arg.isdigit():
        await query.answer()
        await show_step(update, int(arg))
        return
    # done / skip / guide: the tour counts as seen from here on
    await run_db(_mark_seen_sync, update.effective_user)
    if arg == "skip":
        await query.answer("آموزش رد شد. از «راهنما» هر وقت خواستی دوباره ببینش.", show_alert=True)
    else:
        await query.answer("🚀 بزن بریم!" if arg == "done" else None)
    if arg == "guide":
        from bot.handlers.private import guide_panel

        await guide_panel(update, context)
        return
    from bot.handlers.private import me

    await me(update, context)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(tour_callback, pattern=r"^tour:(\d+|skip|done|guide)$"))

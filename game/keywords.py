"""Persian trigger words for group chat.

Groups are where people actually play together, and `/guardian_challenge` is not
something anyone types mid-conversation. This module maps ordinary words — «اتک»,
«هیولا», «جایزه» — onto the same actions the slash commands run.

**One word per action, no synonyms.** An earlier version registered three or four
aliases each and the result was 84 triggers nobody could hold in their head: with
«رتبه», «برترین», «جدول», «لیدربرد» and «تاپ» all doing the same thing, a player
can't tell whether they're five features or one, and the help screen becomes a
wall. One canonical word means the help is a short list, and every line in it is
something you can act on.

Two rules keep this from firing on normal chatter:

* **Whole-message match only.** A message is a trigger when the entire text, once
  normalised, equals a registered word. Substring matching would make «شانس» fire
  every time someone said «شانسی» or «خوش‌شانس», which in a busy group is
  indistinguishable from a broken bot.
* **Distinctive words.** Everything here is either a game noun or an imperative
  nobody types by accident in the middle of a sentence.

Normalisation matters more than it looks. Persian text arriving from real
keyboards mixes Arabic ي/ك with Persian ی/ک, sprinkles zero-width non-joiners
through compound words, and carries Arabic-Indic digits. Two users typing what
they both read as «هیولا» can send different bytes, so everything goes through
`normalize()` on both sides of the comparison.
"""

from __future__ import annotations

import re

from game import constants

# Concept pages live in game/guide.py — they describe the game, not the group's
# vocabulary, and the DM shows the very same pages. Re-exported here because
# every existing caller reaches them through this module.
from game.guide import CONCEPTS as HELP_TOPICS  # noqa: F401

# Arabic forms -> Persian, plus the invisible characters that survive copy-paste.
_CHAR_MAP = {
    "ي": "ی",  # ARABIC YEH -> FARSI YEH
    "ى": "ی",  # ALEF MAKSURA -> FARSI YEH
    "ك": "ک",  # ARABIC KAF -> KEHEH
    "ة": "ه",  # TEH MARBUTA -> HEH
    "أ": "ا",  # ALEF WITH HAMZA ABOVE
    "إ": "ا",  # ALEF WITH HAMZA BELOW
    "آ": "ا",  # ALEF WITH MADDA
    "‌": " ",       # ZWNJ -> space, so «هم‌نژاد» and «هم نژاد» agree
    "‏": "",        # RTL mark
    "‎": "",        # LTR mark
    "﻿": "",        # BOM
    "\u200d": "",   # ZWJ -> strip
    "\u200b": "",   # ZWSP -> strip
    "\u2060": "",   # Word Joiner -> strip
    "\ufeff": "",   # BOM -> strip
    "\u061c": "",   # ALM -> strip
}
# harakat / tatweel / variation selectors — decorative, never meaningful for a keyword
_STRIP = re.compile(r"[ً-ْـ\ufe0f\ufe0e]")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_EDGE_CHARS = "!?.،؟؛:/\\#-_~()[]{}<>«»\"\'*•⛏💎⚔️🛡️🔥💧⚡🪨🎁👑🐉🦖🏰🛒🌐 "


def normalize(text: str) -> str:
    """Fold a message down to something two keyboards can agree on."""
    if not text:
        return ""
    text = text.strip().lower()
    # Strip @botusername mentions (e.g. @HeroGameZbot or /mine@HeroGameZbot)
    text = re.sub(r"@\w+", "", text).strip()
    for src, dst in _CHAR_MAP.items():
        text = text.replace(src, dst)
    text = _STRIP.sub("", text)
    text = text.translate(_DIGITS)
    # Strip emojis, symbols, and punctuation from outer edges
    text = text.strip(_EDGE_CHARS)
    text = re.sub(r"^[\W\d_]+", "", text) if not any(c.isalnum() for c in text[:1]) else text
    text = re.sub(r"[\W\d_]+$", "", text) if not any(c.isalnum() for c in text[-1:]) else text
    # collapse runs of whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(_EDGE_CHARS)


# action key -> (the ONE word, emoji registry key for the help card, one-line
# description, longer "what actually happens" line for the category page)
#
# Every key is handled in bot/handlers/group_words.py; a key with no handler is
# caught by the test suite rather than failing silently in front of a group.
# action key -> KeywordDef. `word` is the ONE trigger; `emoji` names an entry in
# game/emoji.py so the help honours the owner's Premium choices; `summary` is the
# one-liner beside the word; `how` is the teaching text — the numbered steps and
# rules a player needs to actually learn the feature.
#
# `how` exists because the first help was a table of contents: "🦖 آزمایشگاه من —
# ۴ کلمه" tells a player nothing. A group member has never seen the DM and has no
# idea what a star, a cup or a speed-up card is, so each entry has to teach, not
# just label. Every key is handled in bot/handlers/group_words.py; a key with no
# handler is caught by the test suite rather than failing in front of a group.
KEYWORD_DEFS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    # ── my lab ──────────────────────────────────────────────────────────────
    "creature": (
        "هیولا",
        "creature",
        "کارت هیولای فعالت",
        (
            "هیولای «فعال» همونیه که توی همه‌ی نبردها می‌جنگه — شکار، آرنا و حمله به باس.",
            "کارت، چهار استت اصلی رو نشون می‌ده: ❤️ جان، ⚔️ حمله، 🛡 دفاع، 💨 سرعت.",
            "⭐ ستاره‌ها فقط از «ترکیب» می‌آن و استت‌ها رو ضرب می‌کنن.",
            "درجه‌ی نایابی (معمولی → اساطیری) هم ضریب استت داره؛ از باکس‌ها و غار هیولا می‌آد.",
        ),
    ),
    "equipment": (
        "تجهیزات",
        "battle",
        "چهار جایگاه تجهیزات هیولات",
        (
            "هر هیولا چهار جایگاه داره: ⚔️ سلاح، 🛡 زره، 💍 طلسم، 🧪 غلاف.",
            "هر آیتم بونوس مستقیم روی استت‌ها می‌ده و سطحش (+۱، +۲، …) بونوس رو بیشتر می‌کنه.",
            "آیتم‌ها از باکس‌ها می‌آن و توی «آهنگری» (پیوی) ارتقا پیدا می‌کنن.",
            "جایگاه خالی یعنی قدرت از دست رفته — همیشه هر چهارتا رو پر نگه دار.",
        ),
    ),
    "collection": (
        "کلکسیون",
        "collection",
        "همه‌ی هیولاهات",
        (
            "لیست کامل با ستاره، درجه و سطح. هیولای فعال با 🟢 مشخصه.",
            "هرچی هیولای بیشتری داشته باشی، شانس پیدا کردن جفت هم‌نام برای «ترکیب» بیشتره.",
            "برای عوض کردن هیولای فعال، «انتخاب» رو بفرست.",
        ),
    ),
    "select": (
        "انتخاب",
        "creature",
        "انتخاب هیولای فعال",
        (
            "لیست هیولاهات رو قوی‌ترین‌اول نشون می‌ده و با یه لمس فعالش می‌کنی.",
            "هیولای فعال توی همه‌ی نبردها می‌جنگه: اتک، شکار و نبرد.",
            "همین‌جا توی گروه هم کار می‌کنه — لازم نیست بری پیوی.",
        ),
    ),
    "upgrade": (
        "ارتقا",
        "settings",
        "تغذیه و ارتقای هیولا",
        (
            "🍽 تغذیه: با «غذای هیولا» (موش/مرغ/گربه) به هیولات XP می‌دی — از «فروشگاه روزانه» می‌خری یا از جایزه‌ها می‌گیری.",
            "سه نوع غذا هست (موش/مرغ/گربه) با XP متفاوت؛ می‌تونی «همه» رو یکجا بدی بخوره.",
            "با XP، هیولا سطح می‌گیره و هر سطح استت‌هاش بالا می‌ره.",
            "ارتقای اعضای بدن (بال، زره، نیش، زهر) هم همین‌جا و هم توی پیوی انجام می‌شه.",
        ),
    ),
    "lab": (
        "پایگاه",
        "profile",
        "منوی اصلی توی گروه",
        (
            "«پایگاه»، «آزمایشگاه» یا «کایجو» رو بفرست؛ 10 بخش مهم بازی با دکمه باز می‌شن.",
            "🔬 سطح آزمایشگاه، عددِ پیشرفت کلی توئه — جدا از سطح هیولاها.",
            "با هر کاری که می‌کنی بالا می‌ره: شکار، آرنا، مأموریت، ترکیب و تکمیل ساختمون.",
            "جدول رتبه‌بندی هم بر اساس همین سطحه، نه قدرت هیولا.",
            "دارایی‌هات هم همین‌جاست: 💰 طلا، 🧬 دی‌ان‌ای، 💎 الماس و ⚡ انرژی.",
        ),
    ),
    # ── fighting ────────────────────────────────────────────────────────────
    "hunt": (
        "شکار",
        "hunt",
        "شکار هیولای وحشی (تکی)",
        (
            "یه حریف وحشی پیدا می‌شه؛ می‌تونی بجنگی یا «بعدی» رو بزنی تا یکی دیگه بیاد.",
            "هر شکار ۱ ⚡ انرژی می‌خوره. انرژی خودش پر می‌شه (هر ۱۲ دقیقه یکی).",
            "حریف قوی‌تر جایزه‌ی بیشتری داره ولی شکست هم محتمل‌تره.",
            "بردن، طلا و دی‌ان‌ای می‌ده و به هیولات XP.",
        ),
    ),
    "arena": (
        "آرنا",
        "trophy",
        "آرنای کاپ — حمله به آزمایشگاه بقیه",
        (
            f"حریف بر اساس 🏆 کاپ تو انتخاب می‌شه و قوی‌ترین هیولاش حداقل {round(constants.ARENA_FAIR_RATIO * 100)}% قدرت "
            "قوی‌ترین هیولای توئه. اگه حریف مناسب نباشه، ربات میاد.",
            f"تازه‌واردها {constants.ARENA_NEWCOMER_DAYS} روز سپر دارن: توی آرنا کسی بهشون حمله نمی‌کنه و "
            "حریف‌های خودشون رباتن.",
            "بردن: کاپ می‌گیری و بخشی از طلای حریف رو غارت می‌کنی. باختن: فقط کاپ از دست می‌دی (طلات سالمه).",
            f"اگه ببازی {constants.ARENA_SHIELD_HOURS} ساعت {constants.ARENA_SHIELD_EMOJI} {constants.ARENA_SHIELD_LABEL} می‌گیری "
            f"و اگه دفاع را ببری {constants.ARENA_SHIELD_HOURS // 2} ساعت. "
            f"هر حملهٔ خودت {constants.SHIELD_ATTACK_COST_HOURS} ساعت از {constants.ARENA_SHIELD_LABEL} کم می‌کند "
            f"(جدا از {constants.GROUP_SHIELD_LABEL}).",
            f"آخر هر فصل (هر دو هفته) تا {constants.SEASON_KEEP_BELOW:,} کاپت دست‌نخورده می‌مونه و از بقیه‌ش "
            f"{round(constants.SEASON_KEEP_PCT * 100)}% نگه داشته می‌شه؛ مثلاً 3,000 کاپ می‌شه 2,200. "
            f"جایزه‌ی فصل حداقل {constants.SEASON_REWARD_MIN_WINS} برد آرنا توی همون فصل می‌خواد.",
        ),
    ),
    "raid": (
        "احضار",
        "raid_boss",
        "احضار باس رید اتحاد توی گروه خود اتحاد",
        (
            "باس رید مال اتحاده و فقط توی گروه پایگاه اتحاد («ثبت پایگاه») احضار و زده می‌شه.",
            "همه‌ی اعضا می‌تونن بهش «اتک» بزنن تا جانش تموم شه.",
            "وقتی افتاد، غنیمت بین همه‌ی کسایی که زدن پخش می‌شه.",
            "بهترین کار گروهی بازیه — هرچی بیشتر باشید، سریع‌تر می‌افته.",
        ),
    ),
    "attack": (
        "اتک",
        "attack_action",
        "حمله به باس رید یا به یه بازیکن",
        (
            "بدون ریپلای: به <b>باس رید</b> اتحادت حمله می‌کنه — فقط توی گروه اتحاد (اول با «احضار» بیارش).",
            "با <b>ریپلای</b> روی پیام یه بازیکن: بهش حمله می‌کنی — اول قدرت حریف نشون داده می‌شه و منتظر تأییدت می‌مونه.",
            "هر حمله ۱ ⚡ انرژی می‌خوره.",
            "روی باس: دمیجت سهم غنیمتت رو تعیین می‌کنه. روی بازیکن: اگه ببری ۱۰٪ طلا و دی‌ان‌ای آزادش رو غارت می‌کنی، تا سقف سطح تالار مِهر × ۵۰٬۰۰۰ طلا (و یک‌بیستم همان برای دی‌ان‌ای)؛ اگه ببازی هیچی ازت کم نمی‌شه (اتک گروهی کاپ نداره). بین دو اتک به بازیکن، ۵ دقیقه استراحت لازمه‌ست.",
        ),
    ),
    # ── economy ─────────────────────────────────────────────────────────────
    "mine": (
        "معدن",
        "building",
        "ساختمون‌ها و جمع‌آوری تولید",
        (
            "معدن‌ها به‌مرور 💰 طلا، 🧬 دی‌ان‌ای، 💎 الماس و ⛏ خاکه‌ی فلز تولید می‌کنن؛ باید بیای جمعشون کنی.",
            "می‌تونی هیولا بذاری داخل معدن — هرچی سطحش بالاتر، تولید بیشتر.",
            "هیولای فعال و هیولاهایی که توی غار هیولا تخم گذاشتن نمی‌تونن کار کنن.",
            "ساخت و ارتقای ساختمون توی پیوی انجام می‌شه (فقط یه کارگر داری).",
        ),
    ),
    "box": (
        "باکس",
        "diamond",
        "باکس ژنتیکی — هیولا یا تجهیزات",
        (
            "با 💰 طلا باز می‌شه و شانسی هیولا یا تجهیزات می‌ده.",
            "درجه‌ی نایابی شانسیه: معمولی تا اساطیری.",
            "باکس هیولا (پیوی) گرون‌تره ولی همیشه هیولا می‌ده و شانس بهتری داره.",
        ),
    ),
    "wheel": (
        "گردونه",
        "wheel",
        "گردونه‌ی شانس روزانه",
        (
            "روزی یک‌بار رایگان می‌چرخه.",
            "جایزه‌ها: طلا، دی‌ان‌ای، الماس یا کارت سرعت.",
            "کارت سرعت، زمان ساخت ساختمون رو کم می‌کنه — خیلی به‌دردبخوره.",
        ),
    ),
    "casino": (
        "کازینو",
        "wheel",
        "کازینوی شرطی (پیوی)",
        (
            "چهار میز: یه چرخ رایگان روزانه و سه میز شرطی از ارزون تا گرون.",
            "میز رو انتخاب و تأیید می‌کنی؛ ممکنه ببری یا ببازی.",
            "شرط‌ها با طلا یا الماسن — قماره، پس با حساب‌وکتاب بازی کن.",
        ),
    ),
    "fortune": (
        "فال هیولا",
        "fortune",
        "فال روزانه با جایزه",
        (
            "روزی یک فال توی کل بازی (نه توی هر گروه). ساعت 00:00 به وقت تهران دوباره باز می‌شه.",
            "هر فال حتماً جایزه داره: طلا، دی‌ان‌ای، انرژی، کارت سرعت، خاکه‌ی فلز یا الماس.",
            "هر چی قدرت قوی‌ترین هیولات (با تجهیزات) بیشتر باشه، جایزه بزرگ‌تره؛ لازم نیست فعال باشه.",
            "از هر 100 فال، یکی «فال طلایی» می‌شه و هم طلا می‌ده هم الماس.",
            "اگه انرژی جا نشه، به‌جاش طلا می‌گیری. تا 7 روز اول هم به‌جای الماس و فال طلایی، طلا میاد.",
        ),
    ),
    "reward": (
        "جایزه",
        "gift",
        "جایزه‌ی هر ۵ دقیقه",
        (
            "هر ۵ دقیقه یک‌بار می‌تونی بگیری.",
            "جایزه‌ها: طلا، دی‌ان‌ای، الماس یا کارت سرعت — گاهی هم جکپات.",
            "تایمرش برای هر گروه جداست.",
        ),
    ),
    "mission": (
        "ماموریت",
        "mission",
        "ماموریت‌های روزانه",
        (
            "هر روز چند کار ساده که جایزه دارن.",
            "بیشترشون خودبه‌خود با بازی کردن تیک می‌خورن.",
            "جایزه‌ها شامل کارت سرعت هم می‌شه.",
            "نیمه‌شب به وقت تهران ریست می‌شن.",
        ),
    ),
    "login_cal": (
        "تقویم",
        "mission",
        "تقویم ورود ۳۰ روزه",
        (
            "هر روز که بیای، جایزهٔ همون روز مال توئه.",
            "یه روز نیای از روز ۱ شروع می‌شه؛ بعد از ۳۰ روز دوره از نو.",
            "طلا و دی‌ان‌ای با قدرت هیولات بیشتر می‌شه؛ الماس و بلیت اساطیری برای همه یکسانه.",
            "روزهای ۷ و ۱۴ و ۲۱ و ۳۰ بلیت اساطیری دلخواه دارن (روز ۳۰ دو ستاره).",
        ),
    ),
    "balance": (
        "موجودی",
        "coin",
        "خزانه‌ی دارایی‌هات",
        (
            "طلا، دی‌ان‌ای، الماس و انرژی‌ت رو یکجا و مرتب نشون می‌ده.",
            "همون چیزیه که بالای منوی اصلی هم می‌بینی.",
        ),
    ),
    "exchange": (
        "مبادله",
        "coin",
        "مبادله‌ی طلا و دی‌ان‌ای",
        (
            "اول انتخاب می‌کنی چی می‌خوای بخری: طلا یا دی‌ان‌ای.",
            "بعد مقدار رو با دکمه یا «عدد دلخواه» می‌ذاری و تأیید می‌کنی.",
            "نرخ: هر ۵۰ طلا = ۱ دی‌ان‌ای · هر ۱ دی‌ان‌ای = ۲۵ طلا.",
            "همین‌جا توی گروه هم کار می‌کنه — فقط خودت می‌تونی دکمه‌هاش رو بزنی.",
            "«صرافی» و «تبدیل» هم همینو باز می‌کنن؛ «تبدیل دی‌ان‌ای به طلا» یا «تبدیل طلا به دی‌ان‌ای» مستقیم می‌ره سراغ مقدار.",
            "«تبدیل همه طلا» و «تبدیل همه دی‌ان‌ای» همان لحظه بیشترین مقدار ممکن را برای تأیید می‌آورد.",
        ),
    ),
    "bank": (
        "بانک",
        "coin",
        "بانک طلا",
        (
            "با نوشتن «بانک» کارت ساختمون بانک باز می‌شود: موجودی، واریز/برداشت، و دکمهٔ ساخت یا ارتقا.",
            "«واریز ۵۰۰۰» یا «واریز همه» طلای آزاد را داخل بانک می‌گذارد.",
            "برداشت با «برداشت 5000» یا «برداشت از بانک همه» است («برداشت» خالی مال معدن است).",
            "اگر بانک قفل باشد دکمهٔ ارتقای تالار مِهر می‌آید؛ اگر ساخته‌شده باشد دکمهٔ ارتقای خود بانک.",
            "روزانه ۲٪ از مبلغ بانک سود می‌دهد.",
        ),
    ),
    # ── growing your creatures ──────────────────────────────────────────────
    "fusion": (
        "ترکیب",
        "lab",
        "ترکیب دو هیولای هم‌نام → ⭐ بیشتر",
        (
            "دو هیولای <b>هم‌نام</b> و <b>هم‌ستاره</b> رو ترکیب می‌کنی و یکی با ستاره‌ی بالاتر می‌گیری.",
            "همیشه ۱۰۰٪ موفقه — شکست نداره.",
            "هر دو والد <b>سوزونده می‌شن</b> و XP‌شون به فرزند می‌رسه.",
            "سقف ستاره = سطح «تالار ادغام» توئه (لِوِل ۲ برای ۲⭐، ۳ برای ۳⭐ …). انجامش توی پیویه.",
        ),
    ),
    "breeding": (
        "غار",
        "egg",
        "غار هیولا — تخم بذار، هیولای تازه بگیر",
        (
            "دو هیولای آزاد رو می‌فرستی توی غار تا یه <b>تخم</b> بذارن. والدین <b>سالم می‌مونن</b>.",
            "هرچی والدین نایاب‌تر باشن، تخم دیرتر سر باز می‌کنه (تا یک روز).",
            "<b>تا تخم درنیاد هیچ‌کس نمی‌دونه چیه</b> — عنصر و درجه‌ش رازه تا لحظه‌ی هَچ.",
            "هم‌عنصر یا هم‌نژاد بودن و قدرت بالاتر، شانس تخمِ نایاب‌تر رو زیاد می‌کنه. توی پیویه.",
        ),
    ),
    # ── group standing ──────────────────────────────────────────────────────
    "leaderboard": (
        "جدول",
        "trophy",
        "جدول این گروه",
        (
            "ده آزمایشگاه برتر گروه بر اساس 🔬 سطح آزمایشگاه.",
            "سطح آزمایشگاه از فعالیت می‌آد، نه از شانس باکس — پس جدول، تلاش رو نشون می‌ده.",
        ),
    ),
    "guardian": (
        "محافظ",
        "crown",
        "محافظ فعلی گروه",
        (
            "محافظ کسیه که با «تسخیر» جایگاه رو گرفته؛ تا وقتی کسی شکستش نده می‌مونه و روزی یک‌بار حقوق می‌گیره.",
            "با «تسخیر» می‌تونی بهش چالش بدی و جاش رو بگیری.",
            "هر نفر فقط می‌تونه محافظ یک گروه باشه.",
        ),
    ),
    "guardian_challenge": (
        "تسخیر",
        "attack_action",
        "چالش برای محافظ شدن",
        (
            "با محافظ فعلی می‌جنگی؛ ببری، خودت محافظ می‌شی.",
            "اگه جایگاه خالی باشه، اولین نفری که «تسخیر» بزنه بدون جنگ محافظ می‌شه.",
            "اگه محافظ گروه دیگه‌ای باشی، اون جایگاه خالی می‌شه.",
        ),
    ),
    "guardian_claim": (
        "حقوق",
        "coin",
        "حقوق روزانه‌ی محافظ",
        (
            "واریز خودکار هر روز ساعت ۱۸:۰۰ (۶ عصر) به حساب محافظ گروه.",
            "مبلغش به قدرت هیولای محافظ بستگی داره — محافظ مکس تا ۱۰۰٬۰۰۰ طلا و ۴٬۰۰۰ دی‌ان‌ای می‌گیره.",
            "روزی فقط یک‌بار، و بین همه‌ی گروه‌هات مشترکه (نه هر گروه جدا).",
        ),
    ),
    "guardian_resign": (
        "استعفا",
        "guardian",
        "کناره‌گیری از جایگاه محافظ",
        (
            "اگه محافظ فعلی گروهی، با این کلمه از جایگاه کنار می‌ری.",
            "جایگاه خالی می‌شه و اولین نفری که «تسخیر» بزنه می‌گیردش.",
        ),
    ),
    "alliance": (
        "اتحاد",
        "alliance",
        "اتحاد تو",
        (
            "اتحاد یه تیمه با خزانه‌ی مشترک.",
            "اعضا طلا واریز می‌کنن و اتحادهای دیگه می‌تونن بهش شبیخون بزنن.",
            "ساخت و پیوستن توی پیوی انجام می‌شه.",
        ),
    ),
    "expedition": (
        "اعزام",
        "battle",
        "مأموریت تیمی و اعزام کاروان",
        (
            "اعزام کاروان ۲ تا ۴ نفره برای کاوش مناطق خطرناک و دریافت غنائم مشترک.",
            "سایر بازیکنان با دکمه «پیوستن» ملحق می‌شوند و سرپرست دستور حرکت می‌دهد.",
            "سهمیه: هر بازیکن روزی یک‌بار در تمام گروه‌ها. هر گروه روزی ۳ کاروان.",
        ),
    ),
    "mugen": (
        "برج",
        "campaign",
        "برج بی‌پایان موگن (Mugen Tower)",
        (
            "نبرد در طبقات ۱ تا ۱۰۰ با نگهبانان و باس‌های قدرتمند.",
            "هر نبرد ۳ انرژی مصرف می‌کند و جوایز ارزشمند الماس، طلا، دی‌ان‌ای و بلیط ژنتیک دارد.",
            "امکان مشاهده جدول برترین فاتحان برج در هر زمان.",
        ),
    ),
    "blackmarket": (
        "کیمیاگری",
        "shop",
        "کیمیاگری — قربانی هیولا و تجهیز برای جایزه‌ی پیوسته",
        (
            "سه مُهر: خرد (۲ قربانی)، آذر (۴)، سیمرغ (۶) — از باکس حماسی و افسانه‌ای و جعبه‌ی جادویی و امگا می‌آن.",
            "هر ذره امتیاز طلا/دی‌ان‌ای/الماس رو جابه‌جا می‌کنه؛ باند فقط برچسبه. یه جایزه‌ی ویژه هم روشه.",
            "توی گروه موجودی مُهر و بوست‌هات نشون داده می‌شه؛ آیین قربانی توی پیویه (فروشگاه ← اسکین و کیمیاگری).",
            "جزئیات کامل توی راهنما ← «کیمیاگری».",
        ),
    ),
    "auctions_gone": (
        "مزایده",
        "shop",
        "مزایده‌ی بازار سیاه (موقتاً نیست)",
        (
            "مزایده‌ی بازار سیاه موقتاً از بازی خارج شده.",
            "جاش رو «کیمیاگری» گرفته — بنویس «کیمیاگری».",
        ),
    ),
    "shop": (
        "فروشگاه",
        "shop",
        "فروشگاه بازی و الماس",
        (
            "خرید انواع بسته‌های الماس، طلا، سپر و آیتم‌های ویژه.",
            "مشاهده تخفیف‌ها و پیشنهادهای روزانه.",
        ),
    ),
    "inventory": (
        "کوله",
        "inventory",
        "کوله تجهیزات و آیتم‌ها",
        (
            "مشاهده تجهیزات، کارت‌های تسریع، بلیط‌های ژنتیک و آیتم‌های کسب شده.",
            "مدیریت و استفاده مستقیم از آیتم‌ها.",
        ),
    ),
    "backpack": (
        "انبار",
        "backpack",
        "انبار جعبه‌ها، بلیت‌ها و جایزه‌ها",
        (
            "جعبه‌های آرنا، غول، جام، بلیت انتخاب و بسته‌های ذخیره‌شده اینجان.",
            "همون «انبار» منوی اصلی — جدا از کوله‌ی تجهیزات.",
        ),
    ),
    "subscription": (
        "اشتراک",
        "sub_gold",
        "اشتراک نقره‌ای و طلایی (VIP)",
        (
            "مزایای ویژه: ۲۵٪ تا ۵۰٪ شارژ سریع‌تر انرژی، دسترسی به مزایده‌های VIP، و نشان‌های اختصاصی.",
            "افزایش شانس لوت و غنائم اختصاصی.",
        ),
    ),
    "achievements": (
        "دستاورد",
        "trophy",
        "دستاوردها و افتخارات بازی",
        (
            "تکمیل چالش‌های بازی و دریافت الماس و جوایز ویژه.",
            "ردیابی پیشرفت مأموریت‌های بلندمدت.",
        ),
    ),
    "battlepass": (
        "پاس",
        "book",
        "بتل پس و پاداش‌های فصلی",
        (
            "پیشرفت در رده‌های فصلی با انجام نبردها و مأموریت‌ها.",
            "دریافت جوایز رایگان و مسیر ویژه پریمیوم.",
        ),
    ),
    "titles": (
        "لقب",
        "crown",
        "عناوین و القاب ویژه بازیکن",
        (
            "انتخاب لقب نمایشی در کنار اسم آزمایشگاه.",
            "کسب القاب اساطیری از ایونت‌ها، برج و رتبه‌بندی‌ها.",
        ),
    ),
    "skins": (
        "اسکین",
        "creature",
        "دیدن و عوض کردن اسکین هیولا",
        (
            "«اسکین» کارت کمد هیولای فعالته؛ با قبلی و بعدی ورق بزن و همون‌جا بپوش یا بردار.",
            "«اسکین هما» کمد هما رو باز می‌کنه (اسم هر هیولایی که داری)، «اسکین نبض نئون» همون اسکین رو.",
            "«رونمایی» اسکینت رو با اسم خودت و تعداد دارنده‌هاش به همه نشون می‌ده؛ «رونمایی هما» همون هیولا رو. بقیه «خفنه» می‌زنن.",
            "«نبرد اسکین» (روی پیام یکی ریپلای کن): دو تا اسکین کنار هم، گروه 10 دقیقه رأی می‌ده.",
            "«تالار اسکین» انحصاری‌های اعضای همین گروه و محبوب‌ترین اسکین هفته رو نشون می‌ده.",
            "«اسکینش» (روی پیام یکی ریپلای کن) اسکین اون بازیکن رو نشون می‌ده.",
            "«ویترین اسکین» یا «گردونه اسکین» سه اسکین انحصاری این هفته رو نشون می‌ده؛ با چرخوندن گردونه می‌شه گرفتشون.",
            "«بفرست برای دوستات» عکس اسکینت رو از طرف خودت توی هر چتی که بخوای می‌فرسته.",
            "«اسکین بردار» اسکین هیولای فعال رو درمیاره.",
            "خرید اسکین از گالری مینی‌اپه؛ توی گروه فقط مال خودت عوض می‌شه.",
        ),
    ),
    "team": (
        "تیم",
        "team",
        "تیم ۳ تایی کایجوها",
        (
            "چیدمان تیم اصلی، ذخیره و پشتیبان برای نبردهای پیشرفته.",
            "هم‌افزایی قدرت و بونوس‌های تیمی.",
        ),
    ),
    # ── meta ────────────────────────────────────────────────────────────────
    "start": (
        "شروع",
        "egg",
        "چطور بازی رو شروع کنم؟",
        (
            "1️⃣ اگه هنوز کایجو نداری، همین‌جا بنویس «شروع» تا تخمت بیاد و بشکنیش.",
            "2️⃣ «شکار» بزن تا اولین طلات رو بگیری.",
            "3️⃣ «ارتقا» بزن و بهش غذا بده تا قوی‌تر شه، و «جایزه» رو هر 5 دقیقه بگیر.",
            "4️⃣ برای ساختن پایگاه و آموزش قدم‌به‌قدم بیا پیوی ربات.",
            "۵⃣ توی پیوی ساختمون بساز — بلندمدت‌ترین بخش بازیه.",
        ),
    ),
    "spit": (
        "تف‌بازی",
        "spit",
        "سه بازی دونفره، فکری و خنده‌دار",
        (
            "روی پیام یه بازیکن ریپلای کن و بنویس «تف‌بازی». بدون ریپلای، هر کی توی گروه خواست میاد.",
            "قدرت، سطح و تجهیزات هیچ اثری ندارن. هر دو هم‌زمان و مخفیانه انتخاب می‌کنین.",
            "قایم‌باشک تفی: قایم شو و از روی فاصله‌ها حدس بزن حریفت کجاست.",
            "تف دوربرد: 7 هدف و 7 تف. هر تف فقط یه بار؛ زورت رو سر هدف درست خرج کن.",
            "تف شانسی: فکر نمی‌خواد! یه جعبه بزن و ببین کی خیس می‌شه.",
            "«تف‌بازی قایم‌باشک»، «تف‌بازی دوربرد» یا «تف‌بازی شانسی» دعوت به همون بازیه.",
            "همون بازی رو از مینی‌اپ هم می‌تونی ادامه بدی. اولین برد هر روز جلوی بازیکن واقعی جایزه داره.",
            "اگه «تف خاموش» کرده باشی، کسی نمی‌تونه مستقیم دعوتت کنه.",
        ),
    ),
    "friends": (
        "دوستان",
        "creature",
        "لیست دوستان",
        (
            "توی گروه روی پیام یه بازیکن ریپلای کن و بنویس «تف» یا «تف کردن». درخواست می‌آید و تا دکمه‌ی «دوست شویم» را نزند دوست نمی‌شوید.",
            "«لیس» و «لیسیدن» فقط بین دوست‌هاست. هر نفر را روزی یک بار می‌توانی لیس بزنی؛ روزی تا ۱۵ نفر لیس می‌زنی و هر نفر روزی تا ۱۰ بار لیسیده می‌شود. جایزه را کسی می‌گیرد که لیسیده شده — هر لیس یکی از جوایز عادی را شانسی می‌دهد و لیس دهم جایزه‌ی پر شدن است. «لیسام» نشان می‌دهد امروز چه کسانی تو را لیسیده‌اند. اگر دوست نباشید، دکمه تف پیام را به درخواست دوستی تبدیل می‌کند.",
            "«بستن تف» یا «تف خاموش» دریافت درخواست را می‌بندد و «باز کردن تف» یا «تف روشن» دوباره بازش می‌کند. از پیوی هم می‌شود: شهر ← بیشتر ← دوستان. سقف ۵۰ دوست است و حذف از پیوی هر دو طرف را پاک می‌کند.",
            "آخرین بازی فقط دوست‌ها می‌بینند: امروز، دیروز، یا چند روز پیش.",
        ),
    ),
    "help": (
        "راهنما",
        "book",
        "همین راهنما",
        ("همه‌ی کلمه‌ها، دسته‌بندی‌شده، با توضیح کامل هر کدوم.",),
    ),
}

# Category -> (key, emoji, title, one-line "what this group of features is for",
# action keys). The blurb matters: a category button that just says a count
# teaches nothing, so each section opens by saying what it's *for*.
KEYWORD_SECTIONS: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    (
        "start",
        "egg",
        "شروع بازی",
        "اگه تازه اومدی، از اینجا شروع کن.",
        ("start", "help", "lab", "creature"),
    ),
    (
        "fight",
        "battle",
        "نبرد و درآمد",
        "اینجا طلا و XP در می‌آری — قلب بازی همینه.",
        ("hunt", "arena", "raid", "attack", "expedition", "mugen"),
    ),
    (
        "grow",
        "settings",
        "قوی‌تر کردن هیولا",
        "هیولات رو ارتقا بده، تجهیز کن و ستاره‌ش رو بالا ببر.",
        ("upgrade", "equipment", "collection", "select", "fusion", "breeding", "team", "skins"),
    ),
    (
        "economy",
        "coin",
        "اقتصاد و جایزه",
        "منبع درآمد ثابت و جایزه‌های رایگان.",
        ("mine", "box", "wheel", "fortune", "reward", "mission", "login_cal", "exchange", "bank", "balance", "blackmarket", "auctions_gone", "shop", "inventory", "backpack"),
    ),
    (
        "group",
        "crown",
        "جایگاه در گروه و افتخارات",
        "رقابت با بقیه‌ی اعضای گروه و پیشرفت شخصی.",
        ("leaderboard", "guardian", "guardian_challenge", "guardian_claim", "guardian_resign", "alliance", "friends", "spit", "achievements", "battlepass", "titles", "subscription"),
    ),
)


# Extra brand triggers that map onto an existing action but aren't shown in the
# help list (they'd bloat it). Saying the game's name should always get a friendly
# response: in a group «کایجو»/«kaiju» open the «پایگاه» card and hand over the recurring
# reward with it (BRAND_WORDS), while «ربات» and the full name open the help card.
BRAND_WORDS = {"کایجو", "kaiju"}
ALIASES: dict[str, str] = {
    "کایجو": "reward",
    "kaiju": "reward",
    "help": "help",
    "کایجو لجند": "help",
    "کایجولجند": "help",
    "kaiju legend": "help",
    "kaijulegend": "help",
    # easy synonyms so players reach features by the word that comes to mind
    "قرعه کشی": "wheel",     # normalize() already folds the ZWNJ in «قرعه‌کشی» to a space
    "تقویم روزانه": "login_cal",
    "تقویم ماهانه": "login_cal",
    "تقویم ورود": "login_cal",
    "فال کایجو": "fortune",  # never a bare «فال»: people say it in normal chat
    "تفبازی": "spit",
    "نشانه گیری": "spit",
    "تیراندازی": "spit",
    "قفل مداری": "spit",
    "برش شهاب": "spit",
    "نبرد رکوردی": "spit",
    "تف بازی قایم باشک": "spit",
    "تف بازی قایم باشک تفی": "spit",
    "قایم باشک تفی": "spit",
    "تف بازی دوربرد": "spit",
    "تف بازی تف دوربرد": "spit",
    "تف دوربرد": "spit",
    "تف بازی شانسی": "spit",
    "تف بازی تف شانسی": "spit",
    "تف شانسی": "spit",
    "کازینو": "casino",      # the paid gamble (PV) — distinct from the free daily wheel
    "انتخاب کایجو": "select",
    "انتخاب هیولا": "select",
    "کایجو من": "select",
    # «صرافی» / «تبدیل» — the gold ↔ دی‌ان‌ای exchange; a direction («دی‌ان‌ای به طلا») opens that side
    # bare «بانک» / «بانک طلا» open the building card (upgrade + bank buttons) via
    # building_type_for_word(); deposit/withdraw words stay in parse_group_bank.
    "صرافی": "exchange",
    "تبدیل": "exchange",
    "تبدیل ارز": "exchange",
    "تبدیل طلا و dna": "exchange",
    "صرافی طلا": "exchange",
    "تبدیل dna به طلا": "exchange",
    "dna به طلا": "exchange",
    "تبدیل طلا به dna": "exchange",
    "طلا به dna": "exchange",
    "خرید dna": "exchange",
    "فروش dna": "exchange",
    "تبدیل دی ان ای به طلا": "exchange",
    "دی ان ای به طلا": "exchange",
    "تبدیل طلا به دی ان ای": "exchange",
    "طلا به دی ان ای": "exchange",
    "خرید دی ان ای": "exchange",
    "فروش دی ان ای": "exchange",
    "تبدیل دیانای به طلا": "exchange",
    "دیانای به طلا": "exchange",
    "تبدیل طلا به دیانای": "exchange",
    "طلا به دیانای": "exchange",
    "خرید دیانای": "exchange",
    "فروش دیانای": "exchange",
    "تبدیل دی‌ان‌ای به طلا": "exchange",
    "دی‌ان‌ای به طلا": "exchange",
    "تبدیل طلا به دی‌ان‌ای": "exchange",
    "طلا به دی‌ان‌ای": "exchange",
    "خرید دی‌ان‌ای": "exchange",
    "فروش دی‌ان‌ای": "exchange",
    "خرید طلا با dna": "exchange",
    "فروش طلا": "exchange",
    "کاروان": "expedition",
    "اعزام کاروان": "expedition",
    # Mine
    "معادن": "mine",
    "ماین": "mine",
    "استخراج": "mine",
    "معدن ها": "mine",
    "معدنها": "mine",
    "معدن‌ها": "mine",
    "معدنم": "mine",
    "معادنم": "mine",
    "ماینم": "mine",
    "بخش معدن": "mine",
    # Specific mines open that building's card (building_type_for_word). Bare «معدن»
    # still shows the collect overview.
    "ساختمون": "mine",
    "ساختمون ها": "mine",
    "ساختمون‌ها": "mine",
    "ساختمان": "mine",
    "ساختمان ها": "mine",
    "ساختمان‌ها": "mine",
    "mine": "mine",
    "معدن من": "mine",
    # Mugen
    "برج موگن": "mugen",
    "برج بی پایان": "mugen",
    "برج بی‌پایان": "mugen",
    "موگن": "mugen",
    "mugen": "mugen",
    # Alchemy (hub key still «blackmarket») — auction words are NOT alchemy
    "بازار": "blackmarket",
    "مارکت": "blackmarket",
    "مهر خرد": "blackmarket",
    "مُهر خرد": "blackmarket",
    "مهر آذر": "blackmarket",
    "مُهر آذر": "blackmarket",
    "مهر سیمرغ": "blackmarket",
    "مُهر سیمرغ": "blackmarket",
    "کیمیاگری": "blackmarket",
    "کیمیا": "blackmarket",
    "blackmarket": "blackmarket",
    # Old black-market auctions (hidden) — separate from کیمیاگری
    "بازار سیاه": "auctions_gone",
    "بازارسیاه": "auctions_gone",
    "مزایده": "auctions_gone",
    "حراج": "auctions_gone",
    "حراجی": "auctions_gone",
    "auctions": "auctions_gone",
    # Shop
    "شاپ": "shop",
    "فروشگاه و بازار": "shop",
    # City & Rewards
    "شهر و جوایز": "reward",
    "جوایز": "reward",
    # Inventory (کوله) vs backpack warehouse (انبار) — separate screens
    "آیتم": "inventory",
    "آیتم ها": "inventory",
    "آیتم‌ها": "inventory",
    "تجهیزات من": "inventory",
    "inventory": "inventory",
    "کوله پشتی": "inventory",
    "کوله‌پشتی": "inventory",
    "backpack": "backpack",
    "انبار جوایز": "backpack",
    # Subscription
    "اشتراک نقره ای": "subscription",
    "اشتراک نقره‌ای": "subscription",
    "اشتراک طلایی": "subscription",
    "vip": "subscription",
    "وی آی پی": "subscription",
    "وی‌آی‌پی": "subscription",
    "پریمیوم": "subscription",
    "premium": "subscription",
    "subscription": "subscription",
    # Achievements
    "دستاوردها": "achievements",
    "افتخارات": "achievements",
    "achievements": "achievements",
    # Battle Pass
    "بتل پس": "battlepass",
    "بتل‌پس": "battlepass",
    "battlepass": "battlepass",
    # Titles
    "القاب": "titles",
    "عناوین": "titles",
    "titles": "titles",
    # Team
    "تیم کایجو": "team",
    "تیم من": "team",
    "اسکین ها": "skins",
    "اسکین هام": "skins",
    "skin": "skins",
    "ویترین اسکین": "skins",
    "رونمایی": "skins",
    "رونمایی اسکین": "skins",
    "نبرد اسکین": "skins",
    "تالار اسکین": "skins",
    "گردونه اسکین": "skins",
    # Guide & Lab
    "راهنمای بازی": "help",
    "آزمایشگاه": "lab",
    "آزمایشگاه من": "lab",
    "پایگاهم": "lab",
    "پایگاه من": "lab",
    "پروفایل": "lab",
}


def _build_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for action, (word, _e, _s, _h) in KEYWORD_DEFS.items():
        key = normalize(word)
        # A word must mean exactly one thing. Two actions claiming the same
        # trigger would resolve by dict ordering, which is a coin flip nobody
        # would ever debug — the test suite asserts this stays empty.
        if key in lookup:
            raise ValueError(f"keyword {word!r} claimed by both {lookup[key]} and {action}")
        lookup[key] = action
    for alias, action in ALIASES.items():
        key = normalize(alias)
        if action not in KEYWORD_DEFS:
            raise ValueError(f"alias {alias!r} points at unknown action {action}")
        lookup.setdefault(key, action)  # a real word always wins over an alias
    return lookup


LOOKUP: dict[str, str] = _build_lookup()

ALL_WORDS: tuple[str, ...] = tuple(word for word, _e, _s, _h in KEYWORD_DEFS.values())

SECTION_OF: dict[str, str] = {
    action: cat for cat, _e, _t, _b, actions in KEYWORD_SECTIONS for action in actions
}


# Whole-message words that open a single building's card in the group (upgrade /
# build / hall-prereq buttons). Checked before other group parsers so «آهنگری»
# means the building, not the forge UI, and «بانک» means the vault building.
_BUILDING_WORDS: dict[str, str] = {
    "تالار مهر": "main_hall",
    "تالارمهر": "main_hall",
    "تالار اصلی": "main_hall",
    "تالاراصلی": "main_hall",
    "تالار": "main_hall",
    "معدن طلا": "gold_collector",
    "جمع کننده طلا": "gold_collector",
    "جمعکننده طلا": "gold_collector",
    "معدن الماس": "diamond_collector",
    "جمع کننده الماس": "diamond_collector",
    "جمعکننده الماس": "diamond_collector",
    "معدن دی ان ای": "dna_lab",
    "معدن دیانای": "dna_lab",
    "معدن dna": "dna_lab",
    "آزمایشگاه دی ان ای": "dna_lab",
    "آزمایشگاه دیانای": "dna_lab",
    "آزمایشگاه dna": "dna_lab",
    "معدن خاکه": "dust_mine",
    "معدن خاک": "dust_mine",
    "معدنخاکه": "dust_mine",
    "آهنگری": "blacksmith",
    "اهنگری": "blacksmith",
    "تالار ادغام": "fusion_lab",
    "ادغام": "fusion_lab",
    "بانک": "trade_hall",
    "بانک طلا": "trade_hall",
    "آزمایشگاه پژوهش": "research_lab",
    "آزمایشگاه تحقیقات": "research_lab",
    "پایگاه اعزام": "dispatch_hq",
    "ساختمان اعزام": "dispatch_hq",
}
# the message is normalized (آ → ا), so the words have to be as well; «آزمایشگاه» alone is the menu and
# «آزمایشگاه سرم» its shelves (group_words.py)
_BUILDING_WORDS = {normalize(word): kind for word, kind in _BUILDING_WORDS.items()}


def building_type_for_word(text: str) -> str | None:
    """Building type for a whole group message, or None."""
    return _BUILDING_WORDS.get(normalize(text))


def match(text: str) -> str | None:
    """The action a message triggers, or None. Whole-message match only."""
    return LOOKUP.get(normalize(text))


def word_for(action: str) -> str:
    return KEYWORD_DEFS[action][0]


def emoji_key_for(action: str) -> str:
    return KEYWORD_DEFS[action][1]


def describe(action: str) -> str:
    return KEYWORD_DEFS[action][2]


def how(action: str) -> tuple[str, ...]:
    """The teaching lines for an action — what it does and how to use it."""
    return KEYWORD_DEFS[action][3]


def section(key: str):
    return next((s for s in KEYWORD_SECTIONS if s[0] == key), None)


def topic(key: str):
    return HELP_TOPICS.get(key)

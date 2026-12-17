"""Persian + English profanity filter for player-chosen names.

Used by lab names, creature nicknames, and alliance names. Separators between
letters (spaces, ZWNJ, dots, dashes, underscores, …) are stripped before matching
so «ک.ص»، «ک   ص»، «ک‌ص» and «ک..ص» all hit the same stem. Latin leetspeak
digits (0→o, 1→i, …) only fold when next to a Latin letter (so «۴۵۵» ≠ «ass»).

Allow-list spans forgive a stem ONLY when the whole stem occurrence sits inside
them — so «کسی» stays clean, but «سکسی» / «کسکش» / «خارکسه» still match.
"""

from __future__ import annotations

import random
import re
import unicodedata

# Separators / noise dropped before matching. Letters and digits stay briefly
# for leet folding, then non-alnum is stripped.
_SEP_RE = re.compile(
    r"[\s\u200c\u200d\u200e\u200f\u202a-\u202e\u2066-\u2069"
    r"\.\u2024\u2025\u2026\u00b7\u30fb\u2219\*_\-\+=|/\\,;:`~'^\"!()\[\]{}<>؟?«»]+"
)
_NON_ALNUM_RE = re.compile(r"[^0-9a-zA-Z\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+")

# Arabic / Persian letter folding so ی/ي and ک/ك match the same stem.
_LETTER_MAP = str.maketrans({
    "ي": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "ؤ": "و", "إ": "ا", "أ": "ا", "آ": "ا",
    "ٱ": "ا", "ء": "", "ً": "", "ٌ": "", "ٍ": "", "َ": "", "ُ": "", "ِ": "", "ّ": "", "ْ": "",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7",
    "٨": "8", "٩": "9",
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7",
    "۸": "8", "۹": "9",
})

# Latin leetspeak → letters. Digits only apply next to a Latin letter (see normalize).
_LEET_DIGIT = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t"}
_LEET_SYMBOL = {"@": "a", "$": "s", "!": "i"}

# ── Persian insult stems (substring on collapsed form) ────────────────────────
_BAD_FA: tuple[str, ...] = (
    # core
    "کیر", "کیری", "کیرم", "کیرت", "کص", "کسکش", "کسخل", "کسخور", "کسخوار",
    "کسشعر", "کسشر", "کسپر", "کصکش", "کصخل", "کصخور", "کصخوار", "کصشعر", "کصشر",
    "کصخول", "کسخول", "کصکلک", "کصلیس", "کصتپل", "کصدونی", "کصپولی", "کصمایش",
    "کصخلیم", "کونت", "کونم", "کونی", "کونده", "کونکن", "کونیه", "کونپزی",
    "کونومتر", "کونلقت", "آبکون",
    # «کوس» spelling of کس (seen a lot on server — was slipping the filter)
    "کوسکش", "کوسخل", "کوسخور", "کوسخوار", "کوسشعر", "کوسشر", "کوسپر",
    "کوسخول", "کوسمادر", "کوسننت", "کوسپدر", "خارکسه", "خارکصه", "خاردکوس",
    "گایید", "گاییدن", "گاییده", "بگام", "میگام", "میگامت", "بگامت", "گاییدم",
    "گاییدت", "بگایی", "میگای", "بگای", "گایشگاه", "گایش",
    "جنده", "جندگی", "قحبه", "روسپی", "فاحشه", "لاشی", "هرزه", "مشنگ",
    # relatives / compounds
    "مادرجنده", "ننت", "ننهت", "ننته", "مامانت", "مادرتو",
    "خواهرت", "ابجیت", "آبجیت", "زنپدر",
    "کصمادرت", "کسمادرت", "کصننت", "کسننت", "کزننت", "کیرمادرت", "کسپدر",
    "ننهجنده", "مادر قحبه", "مادرقحبه",
    # misc vulgar seen on server
    "عنتر", "اوبی", "گوه", "گوهی", "گوزی", "جقی", "جقزنی", "جق",
    "سکس", "سکسی", "پورن", "پورنو",
    "داشاق", "غوز", "دلغوز", "چوغوز", "چغوز", "اسپرم",
    "ناموص", "کسگش", "لیسر", "شومبول", "شومبولی",
    "دیوث", "حرومزاده", "حرامزاده", "حرومی",
    "ممه", "ممهاباد", "خایه", "خایهمالی", "بهتخمم", "تخمم", "تخمهسگ",
    "فاک", "فاکر", "فاکینگ", "شیطونک",
)

# ── English / latin / transliteration stems ───────────────────────────────────
_BAD_EN: tuple[str, ...] = (
    # classic
    "fuck", "fucked", "fucking", "fucker", "fck", "fuk", "fuq", "fock", "wtf",
    "shit", "shitty", "bullshit", "bitch", "bitches", "bastard",
    "pussy", "dick", "dildo", "cock", "cocks", "cunt", "twat", "wank", "wanker",
    "asshole", "arsehole", "dumbass", "jackass",
    "whore", "slut", "sluts", "porn", "pornhub", "xxx", "nsfw",
    "blowjob", "handjob", "boobs", "tits", "cumshot", "semen",
    "nigger", "niggers", "nigga", "niggaz", "retard", "retarded",
    "faggot", "faggots", "motherfucker", "mfker", "mfucker",
    "suckmy", "suckdick", "deepthroat",
    # persian swear transliterations (seen on server)
    "jende", "jendeh", "jendekhone", "koskesh", "koskhol", "koskh", "kose",
    "koon", "kooni", "koonet", "kirto", "kirm", "gaeed", "gaeid", "gayeede",
    "madarjende", "madaret", "madarto", "naneet", "mamani",
    "kus", "koos", "kosland", "shombol",
    "kharkos", "kharkose", "kharkosse", "kharkosseh",
    "sexy", "sexual",
    "kosmadar", "koosmadar", "kooskhol", "kooskesh",
)

_BAD_STEMS: tuple[str, ...] = _BAD_FA + _BAD_EN

# Short / ambiguous stems: forgiven only when the whole hit sits inside an allow span.
_SHORT_BAD: tuple[str, ...] = (
    "کس", "کص", "کون", "کیر", "کوس", "شاش", "بکن",
    "kir", "sex", "ass", "cum",
)
_KOS_EXACT_RE = re.compile(r"^kos\d*$")  # Kos, Kos2 — not kokosabzi

# Allow spans: a short/ambiguous stem that sits entirely inside one of these is OK.
_ALLOW_CONTAINS: tuple[str, ...] = (
    # کس / کص / کوس
    "کسی", "کسان", "کسب", "کسر", "کست", "کسل", "کسوف", "کسره", "کسرات", "کسری",
    "اکس", "مکس", "بوکس", "پکس", "تکس", "فکس", "لیکس", "میکس", "باکس",
    "تاکسی", "اکستریم", "اکسپرس", "ایکس", "نکس", "رکس", "تیرکس", "جکسون",
    "بکس", "مکسی", "پیکس", "فینیکس", "فنیکس", "واریکس", "وارنیکس", "تیکس",
    "فلامریکس", "میکسچر", "دکستر", "کسل", "شکسته", "خاکستر", "نواکس",
    "دلقکستان", "لکستان", "شورتکس", "تیلداکس", "هناکسم", "کئوکسر",
    "عکس", "اشکسازی", "کوسه", "دراکوس",
    # بکن across a space: «انتخاب کن» reads «انتخابکن» (the default lab-name prompt)
    "انتخابکن", "حسابکن", "پرتابکن", "خوابکن", "جوابکن",
    # کون
    "کونگفو", "کونگ", "دراکون", "ترکوند", "ترکون", "کونوها", "کونیون",
    "آیکون", "ایکون", "بیکن", "لینکون",
    # شاش
    "حشاشین", "حشاش",
    # residual FA
    "عنکبوت", "عنافچه", "نعنا", "معین", "تعهد", "تعلیق", "اعلان", "عنوان",
    "تخممرغ", "تخمگذار", "تخمهآفتاب",
    # latin short-stem guards (kir / kos / sex / ass / cum)
    "kirito", "kiran", "kirby", "kirk", "kira", "akira", "karaoke", "kiribati",
    "kosovo", "kosher", "kostas", "kostya", "markos", "nikos", "tekkos",
    "sexuality",
    "sussex", "essex", "wessex", "middlesex",
    "assassin", "assault", "assemble", "asset", "assets", "class", "glass",
    "grass", "bass", "pass", "mass", "hassan", "cassandra", "passion",
    "yass", "yasss", "yassss",
    "cumulus", "accumulate", "document", "cucumber",
)

_PROFANITY_MSG = "این اسم مجاز نیست — فحش یا توهین توشه. یه اسم دیگه بفرست."

_SAFE_LAB_PREFIX = (
    "آزمایشگاه", "کارگاه", "پایگاه", "لانه", "آشیانه", "مرکز", "ایستگاه", "کندو",
)
_SAFE_LAB_SUFFIX = (
    "پاک", "آرام", "نور", "مه", "یخ", "سایه", "فولاد", "ژنتیک", "سبز", "آبی",
)
_SAFE_ALLY = (
    "سپیده", "هم‌پیمانان", "نگهبانان", "ستاره‌ها", "راهیان", "پناهگاه",
    "اتحاد نور", "حلقه‌ی فولاد", "لشگر آرام", "گردان سبز",
)
_SAFE_NICK = (
    "آرام", "تندر", "سایه", "رعد", "مه‌آلود", "درخشان", "سنگین", "چابک",
    "کهربا", "یخ‌بسته", "نقره‌ای", "سوزان",
)


def _apply_leet(s: str) -> str:
    """Fold leet digits/symbols only when glued to a Latin letter (f0ck→fuck, not 455→ass)."""
    chars = list(s)
    out: list[str] = []
    for i, ch in enumerate(chars):
        if ch in _LEET_DIGIT:
            prev_lat = out and out[-1].isascii() and out[-1].isalpha()
            next_lat = i + 1 < len(chars) and chars[i + 1].isascii() and chars[i + 1].isalpha()
            if prev_lat or next_lat:
                out.append(_LEET_DIGIT[ch])
            else:
                out.append(ch)
        elif ch in _LEET_SYMBOL:
            out.append(_LEET_SYMBOL[ch])
        else:
            out.append(ch)
    return "".join(out)


def normalize(text: str) -> str:
    """Fold letters/leet, strip separators — for matching only."""
    if not text:
        return ""
    # NFKC folds mathematical bold/italic alphabets (𝕬𝖘𝖘 → Ass) and compat forms.
    s = unicodedata.normalize("NFKC", str(text))
    s = s.translate(_LETTER_MAP)
    s = _SEP_RE.sub("", s)
    s = _NON_ALNUM_RE.sub("", s)
    s = s.casefold()
    s = _apply_leet(s)
    return s


def _allow_spans(collapsed: str) -> list[tuple[int, int]]:
    """Inclusive-exclusive [start, end) spans covered by any allow-list phrase."""
    spans: list[tuple[int, int]] = []
    for allow in _ALLOW_CONTAINS:
        an = normalize(allow)
        if not an:
            continue
        start = 0
        while True:
            i = collapsed.find(an, start)
            if i < 0:
                break
            spans.append((i, i + len(an)))
            start = i + 1
    return spans


def _covered_by_allow(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    """True when [start, end) sits entirely inside at least one allow span."""
    for a, b in spans:
        if a <= start and end <= b:
            return True
    return False


def contains_profanity(text: str) -> bool:
    collapsed = normalize(text)
    if not collapsed:
        return False
    allows = _allow_spans(collapsed)

    for stem in _BAD_STEMS:
        stem_n = normalize(stem)
        if not stem_n:
            continue
        start = 0
        while True:
            i = collapsed.find(stem_n, start)
            if i < 0:
                break
            if not _covered_by_allow(allows, i, i + len(stem_n)):
                return True
            start = i + 1

    for stem in _SHORT_BAD:
        stem_n = normalize(stem)
        if not stem_n:
            continue
        start = 0
        while True:
            i = collapsed.find(stem_n, start)
            if i < 0:
                break
            if not _covered_by_allow(allows, i, i + len(stem_n)):
                return True
            start = i + 1

    # bare latin «kos» / «kos2» only (avoids «koko sabzi»)
    if _KOS_EXACT_RE.match(collapsed):
        return True
    return False


def assert_clean(text: str, *, what: str = "اسم") -> None:
    """Raise a Persian GameError if `text` looks profane after normalization."""
    if contains_profanity(text):
        from game.creature import GameError

        raise GameError(_PROFANITY_MSG if what == "اسم" else _PROFANITY_MSG.replace("اسم", what))


def random_lab_name() -> str:
    from game import constants

    try:
        return constants.random_lab_name()
    except Exception:
        return f"{random.choice(_SAFE_LAB_PREFIX)} {random.choice(_SAFE_LAB_SUFFIX)}"


def random_alliance_name() -> str:
    return f"{random.choice(_SAFE_ALLY)} {random.randint(10, 99)}"


def random_creature_nick() -> str:
    return random.choice(_SAFE_NICK)

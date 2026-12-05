"""Persian + English profanity filter for player-chosen names.

Used by lab names, creature nicknames, and alliance names. Separators between
letters (spaces, ZWNJ, dots, dashes, underscores, …) are stripped before matching
so «ک.ص»، «ک   ص»، «ک‌ص» and «ک..ص» all hit the same stem. Latin leetspeak
digits (0→o, 1→i, …) and NFKC mathematical alphabets are folded too.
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

# Latin leetspeak → letters (applied after casefold).
_LEET_MAP = str.maketrans({
    "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t",
    "@": "a", "$": "s", "!": "i",
})

# ── Persian insult stems (substring on collapsed form) ────────────────────────
_BAD_FA: tuple[str, ...] = (
    # core
    "کیر", "کیری", "کیرم", "کیرت", "کص", "کسکش", "کسخل", "کسخور", "کسخوار",
    "کسشعر", "کسشر", "کسپر", "کصکش", "کصخل", "کصخور", "کصخوار", "کصشعر", "کصشر",
    "کصخول", "کسخول", "کصکلک", "کصلیس", "کصتپل", "کصدونی", "کصپولی", "کصمایش",
    "کصخلیم", "کونت", "کونم", "کونی", "کونده", "کونکن", "کونیه", "کونپزی",
    "کونومتر", "کونلقت", "آبکون",
    "گایید", "گاییدن", "گاییده", "بگام", "میگام", "میگامت", "بگامت", "گاییدم",
    "گاییدت", "بگایی", "بکن",
    "جنده", "جندگی", "قحبه", "روسپی", "فاحشه", "لاشی", "هرزه", "مشنگ",
    # relatives / compounds
    "مادرجنده", "ننت", "ننهت", "ننته", "مامانت", "مادرتو", "مادرت",
    "خواهرت", "ابجیت", "آبجیت", "زنپدر", "عمه",
    "کصمادرت", "کسمادرت", "کصننت", "کسننت", "کزننت", "کیرمادرت", "کسپدر",
    # misc vulgar seen on server
    "عنتر", "اوبی", "گوه", "گوهی", "گوزی", "جقی", "جقزنی", "جق",
    "سکس", "سکسی", "پورن", "پورنو",
    "خارکصه", "خارکسه", "داشاق", "غوز", "دلغوز", "چوغوز", "چغوز", "اسپرم",
    "ناموص", "کسگش", "لیسر", "شومبول", "شومبولی",
)

# ── English / latin / transliteration stems ───────────────────────────────────
_BAD_EN: tuple[str, ...] = (
    # classic
    "fuck", "fucked", "fucking", "fucker", "fck", "fuk", "fuq", "fock", "wtf",
    "shit", "shitty", "bullshit", "bitch", "bitches", "bastard",
    "pussy", "dick", "dildo", "cock", "cocks", "cunt", "twat", "wank", "wanker",
    "asshole", "arsehole", "dumbass", "jackass", "badass",
    "whore", "slut", "sluts", "porn", "pornhub", "xxx", "nsfw",
    "blowjob", "handjob", "boobs", "tits", "cumshot", "semen",
    "nigger", "niggers", "nigga", "niggaz", "retard", "retarded",
    "faggot", "faggots", "motherfucker", "mfker", "mfucker",
    "suckmy", "suckdick", "deepthroat",
    # persian swear transliterations (seen on server)
    "jende", "jendeh", "jendekhone", "koskesh", "koskhol", "koskh", "kose",
    "koon", "kooni", "koonet", "kirto", "kirm", "gaeed", "gaeid", "gayeede",
    "madarjende", "madaret", "madarto", "naneet", "mamani",
    "kir", "kus", "koos", "kosland", "shombol",
    "sex", "sexy", "sexual",
)

_BAD_STEMS: tuple[str, ...] = _BAD_FA + _BAD_EN

# Short stems: only fire after allow-list spans are blanked out.
# Latin «kos» is special-cased below (exact / kos2) so «koko» isn't hit.
_SHORT_BAD = ("کس", "کص", "کون", "کیر", "شاش", "kir", "sex")
_KOS_EXACT_RE = re.compile(r"^kos\d*$")  # Kos, Kos2 — not kokosabzi

# If the collapsed text contains these, overlapping short stems are forgiven.
_ALLOW_CONTAINS: tuple[str, ...] = (
    # کس / کص
    "کسی", "کسان", "کسب", "کسر", "کست", "کسل", "کسوف", "کسره", "کسرات", "کسری",
    "اکس", "مکس", "بوکس", "پکس", "تکس", "فکس", "لیکس", "میکس", "باکس",
    "تاکسی", "اکستریم", "اکسپرس", "ایکس", "نکس", "رکس", "تیرکس", "جکسون",
    "بکس", "مکسی", "پیکس", "فینیکس", "فنیکس", "واریکس", "وارنیکس", "تیکس",
    "فلامریکس", "میکسچر",
    "عکس", "اشک ساز",   # (spaces are dropped before matching: «اشک سازی» reads «اشکسازی»)
    # بکن across a space: «انتخاب کن» reads «انتخابکن» (the default lab-name prompt)
    "انتخاب کن", "حساب کن", "پرتاب کن", "خواب کن", "جواب کن",
    # کون
    "کونگفو", "کونگ", "دراکون", "ترکوند", "ترکون", "کونوها", "کونیون",
    "آیکون", "ایکون", "بیکن", "لینکون",
    # شاش
    "حشاشین", "حشاش",
    # residual FA
    "عنکبوت", "عنافچه", "نعنا", "معین", "تعهد", "تعلیق", "اعلان", "عنوان",
    # latin short-stem guards (kir / kos / sex)
    "kirito", "kiran", "kirby", "kirk", "kira", "akira", "karaoke", "kiribati",
    "kosovo", "kosher", "kostas", "kostya", "markos", "nikos", "tekkos",
    "sexuality",  # rare in names; sex still caught via _BAD_EN "sex" unless allow needed
    "sussex", "essex", "wessex", "middlesex", "sussex",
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


def normalize(text: str) -> str:
    """Fold letters/leet, strip separators — for matching only."""
    if not text:
        return ""
    # NFKC folds mathematical bold/italic alphabets (𝕬𝖘𝖘 → Ass) and compat forms.
    s = unicodedata.normalize("NFKC", str(text))
    s = s.translate(_LETTER_MAP)
    s = _SEP_RE.sub("", s)
    s = _NON_ALNUM_RE.sub("", s)
    s = s.casefold().translate(_LEET_MAP)
    return s


def _masked(collapsed: str) -> str:
    """Blank out allow-list spans so short stems inside them don't fire."""
    out = collapsed
    for allow in sorted(_ALLOW_CONTAINS, key=len, reverse=True):
        allow_n = normalize(allow)
        if allow_n and allow_n in out:
            out = out.replace(allow_n, "·" * len(allow_n))
    return out


def contains_profanity(text: str) -> bool:
    collapsed = normalize(text)
    if not collapsed:
        return False
    masked = _masked(collapsed)
    for stem in _BAD_STEMS:
        stem_n = normalize(stem)
        if stem_n and stem_n in masked:
            return True
    for stem in _SHORT_BAD:
        stem_n = normalize(stem)
        if stem_n and stem_n in masked:
            return True
    # bare latin «kos» / «kos2» only (avoids «koko sabzi»)
    if _KOS_EXACT_RE.match(masked):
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

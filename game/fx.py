"""«تنظیمات»: which animations and long messages a player wants (owner 2026-12-25).

Every switch is on until the player turns it off; User.fx_off keeps the keys that are off. The bot's live
messages and the Mini App's scenes have their own switches, and both panels (the bot's /setting or the word
«تنظیمات», the app's settings screen) change all of them. They only decide what is SHOWN: a result is already saved."""

from __future__ import annotations

from django.db import transaction

from bio_lab.models import User
from bio_lab.repository import lock_row
from game.creature import GameError

BOT, APP = "bot", "app"
PLACES = {BOT: "پیوی ربات", APP: "مینی‌اپ"}

# key → (where, emoji, title, what it does)
SWITCHES: dict[str, tuple[str, str, str, str]] = {
    "hunt": (BOT, "🏹", "شکار", "مرحله‌های نبرد قبل از نتیجه"),
    "arena": (BOT, "⚔️", "آرنا", "مرحله‌های نبرد و انتقام قبل از نتیجه"),
    "tower": (BOT, "🗼", "برج موگن", "نبرد با نگهبان قبل از نتیجه"),
    "boss": (BOT, "👹", "غول سرگردان", "دویدن و ضربه زدن"),
    "log": (BOT, "📜", "گزارش کامل نبرد", "ضربه‌به‌ضربه‌ی شکار و انتقام؛ خاموش باشه پیام کوتاه می‌شه"),
    "box": (BOT, "📦", "جعبه‌ها", "لرزیدن و باز شدن جعبه"),
    "hatch": (BOT, "🥚", "تولد هیولا", "ترک خوردن و شکستن تخم"),
    "wheel": (BOT, "🎡", "گردونه‌ها", "چرخیدن گردونه‌ی روزانه و گردونه‌ی اسکین"),
    "feed": (BOT, "🍖", "تغذیه", "غذا خوردن هیولا"),
    "forge": (BOT, "🔨", "آهنگری", "چکش خوردن تجهیزات"),
    "timer": (BOT, "⏱", "تایمر زنده", "شمارش ثانیه‌ها جلوی چشمت"),
    "a_hunt": (APP, "🏹", "شکار", "صحنه‌ی نبرد و صفحه‌ی برد و باخت"),
    "a_arena": (APP, "⚔️", "آرنا", "صحنه‌ی نبرد و صفحه‌ی برد و باخت"),
    "a_ability": (APP, "💥", "چالش مهارتی", "یکی از سه بازی بعد از نبرد؛ خاموش باشه جایزه‌ی اضافه‌ش رو نمی‌گیری"),
    "a_tower": (APP, "🗼", "برج، سیاه‌چال و کمپین", "صفحه‌ی برد و باخت"),
    "a_box": (APP, "📦", "جعبه‌ها", "لرزیدن و باز شدن جعبه"),
    "a_hatch": (APP, "🥚", "تولد هیولا و اسکین", "شکستن تخم با 3 ضربه"),
    "a_fusion": (APP, "🧬", "ادغام", "فیلم ادغام دو هیولا"),
    "a_forge": (APP, "🔨", "آهنگری", "صحنه‌ی چکش تایتان و کیهانی"),
    "a_wheel": (APP, "🎡", "گردونه‌ها", "چرخیدن گردونه‌ی روزانه و گردونه‌ی اسکین"),
    "a_fly": (APP, "✨", "پرواز جایزه‌ها", "پرواز سکه‌ها و عکس‌ها بین صفحه‌ها"),
}


def keys(place: str) -> list[str]:
    return [k for k, row in SWITCHES.items() if row[0] == place]


def off_set(user: User) -> set[str]:
    return {k for k in (user.fx_off or []) if k in SWITCHES}


def is_off(user_id: int, key: str) -> bool:
    return key in (User.objects.filter(pk=user_id).values_list("fx_off", flat=True).first() or [])


@transaction.atomic
def change(user: User, key: str, on: bool | None = None) -> set[str]:
    """One switch, or a whole place («bot» / «app»). on None = the other way round. → the keys that are off now."""
    if key not in SWITCHES and key not in PLACES:
        raise GameError("این تنظیم وجود نداره.")
    lock_row(user)
    off = set(User.objects.values_list("fx_off", flat=True).get(pk=user.pk) or []) & set(SWITCHES)
    group = set(keys(key)) if key in PLACES else {key}
    if on is None:
        on = bool(off & group)   # something is off: turn all of it on
    off = off - group if on else off | group
    user.fx_off = [k for k in SWITCHES if k in off]
    User.objects.filter(pk=user.pk).update(fx_off=user.fx_off)
    return off


def view(user: User) -> list[dict]:
    off = off_set(user)
    return [{"key": place, "title": title, "on": len([k for k in keys(place) if k not in off]), "of": len(keys(place)),
             "items": [{"key": k, "emoji": SWITCHES[k][1], "title": SWITCHES[k][2], "desc": SWITCHES[k][3], "on": k not in off}
                       for k in keys(place)]}
            for place, title in PLACES.items()]

"""The words of «تف‌بازی», shared by the group message and the Mini App. Plain text: no emoji and
no HTML (the group adds its own). {a} = who spat / won, {b} = the rival.

A line about a miss may only use the ANNOUNCED distance: the real one could be hidden by a lie."""

from __future__ import annotations

import random

GAMES = {
    "hide": {
        "title": "قایم‌باشک تفی",
        "tag": "قایم شو، حدس بزن، خیسش کن",
        "how": (
            "هر کی زمین خودش رو داره: 16 خونه، یه هیولای قایم‌شده و 2 قلب.",
            "هر دور مخفیانه یه قدم برو یا سر جات بمون، بعد به یه خونه از زمین حریف تف کن.",
            "اگه بخوره، یه قلب ازش کم می‌شه و دوباره هر جا خواست قایم می‌شه.",
            "اگه نخوره، عددی که می‌بینی می‌گه حریف چند قدم با اون خونه فاصله داره (اریب حساب نیست).",
            "خونه‌ی خیس تا 2 دور جای پا نیست؛ با تف‌هات راهش رو ببند.",
            "یه بار می‌تونی دروغ بگی: عددی که حریف می‌بینه یکی کم یا زیاد می‌شه.",
            "8 دوره. اگه قلب‌ها برابر شد، کسی می‌بره که تف‌هاش به حریف نزدیک‌تر بوده.",
        ),
    },
    "far": {
        "title": "تف دوربرد",
        "tag": "زورت رو سر هدف درست خرج کن",
        "how": (
            "7 هدف از 1 تا 7 امتیاز، یکی‌یکی و بدون ترتیب میان وسط.",
            "هر کی 7 تا تف داره، از زور 1 تا 7. هر کدوم فقط یه بار استفاده می‌شه.",
            "هر دور هر دو مخفیانه یه تف انتخاب می‌کنین و تف قوی‌تر امتیاز هدف رو می‌گیره.",
            "اگه زورها برابر باشه، تف‌ها وسط هوا به هم می‌خورن و امتیاز می‌مونه برای دور بعد.",
            "یه بار می‌تونی باد مخالف رو صدا بزنی: اون دور تف ضعیف‌تر می‌بره!",
            "اگه هر دو هم‌زمان باد رو صدا بزنین، بادها همدیگه رو خنثی می‌کنن.",
            "تف‌های باقی‌مونده‌ی حریف رو می‌بینی؛ حواست به حسابشون باشه.",
        ),
    },
}
TIMING = "هر دور 60 ثانیه وقت داره. دو بار وقتت تموم بشه، می‌بازی."

SPITS = ("", "نم‌نم", "آب‌پاش", "تف ساده", "تف آبدار", "تف سنگین", "فواره", "سیل")
TARGETS = ("", "قوطی خالی", "سطل زباله", "کلاه نگهبان", "مجسمه‌ی سنگی", "کیک تولد", "عینک آفتابی", "تاج شاه")

# what a player can «say» to the rival during a match, in the Mini App
EMOTES = {
    "laugh": "هه‌هه‌هه!",
    "close": "نزدیک بود!",
    "dry": "من هنوز خشکم!",
    "wet": "وای، خیسم کردی!",
    "tissue": "دستمال بدم؟",
    "think": "صبر کن، دارم فکر می‌کنم…",
}

HIT = (
    "{a} صاف زد توی صورت {b}! الان یه دستمال لازمه.",
    "{b} فکر می‌کرد جاش امنه. حالا خیسِ خیسه.",
    "{a} نشونه گرفت، {b} دوش گرفت.",
    "{b} داشت نفس تازه می‌کرد که تف {a} رسید.",
    "{b} دهنش رو باز کرد بخنده که تف {a} رسید. دیگه نمی‌خنده.",
    "{a} پیداش کرد! از گوش‌های {b} داره آب می‌چکه.",
)
NEAR = (   # announced: 1 step
    "تف {a} بغل دست {b} افتاد؟ عدد که می‌گه فقط یه قدم!",
    "فقط یه قدم! {b} نفسش رو حبس کرده.",
    "داغِ داغه! {a} فقط یه قدم کم آورد.",
)
MID = (    # announced: 2 or 3 steps
    "{a} یه خونه‌ی خالی رو شست.",
    "تف {a} خورد زمین و یه چاله‌ی آب درست شد.",
    "{a} خطا زد، ولی دست‌خالی هم برنگشت.",
    "{b} صدای شلپ رو شنید، ولی خیس نشد.",
)
COLD = (   # announced: 4 steps or more
    "تف {a} رفت یه محله‌ی دیگه.",
    "{a} زحمت کشید و زمین رو آب داد. {b} تشکر می‌کنه.",
    "سردِ سرد! {a} داره اون سر زمین دنبال {b} می‌گرده.",
)
SLEPT = (
    "{a} اون‌قدر فکر کرد که وقتش تموم شد و تف نکرد.",
    "{a} دیر جنبید و آب دهنش خشک شد.",
)

TAKE = (
    "",
    "{a} زد به قوطی خالی. تَق! یه امتیاز هم یه امتیازه.",
    "{a} زد توی سطل زباله. تمیزترین تف امروز!",
    "{a} زد به کلاه نگهبان. نگهبان داره دنبال مقصر می‌گرده.",
    "{a} مجسمه‌ی سنگی رو شست. کبوترها خوشحال شدن.",
    "{a} زد وسط کیک تولد. دیگه کسی کیک نمی‌خواد.",
    "{a} عینک آفتابی رو خیس کرد. صاحبش فکر کرد بارون گرفته.",
    "{a} زد به تاج شاه! شاه هنوز نفهمیده چرا سرش خیسه.",
)
WIND = (
    "باد مخالف! تف {b} برگشت توی صورت خودش و {a} برد.",
    "باد مخالف! {b} هر چی زور زد، همون‌قدر خودش خیس شد. امتیاز مال {a}.",
    "باد مخالف! تف سنگین‌تر برگشت طرف صاحبش. {b} خیس شد و {a} برد.",
)
WINDS = "هر دو باد رو صدا زدن و بادها همدیگه رو خنثی کردن."
TIE = (
    "تف‌ها وسط هوا خوردن به هم! {pot} امتیاز موند برای دور بعد.",
    "زورها برابر بود و وسط زمین بارون گرفت. {pot} امتیاز موند برای دور بعد.",
)
TIE_LAST = "تف‌ها وسط هوا خوردن به هم و {pot} امتیاز به هیچ‌کس نرسید."
LATE = "{a} دیر جنبید و ضعیف‌ترین تفش خرج شد."

END = {
    "ko": "{b} دیگه جای خشک نداره. {a} برد!",
    "hearts": "{a} خشک‌تر موند و برد!",
    "closer": "قلب‌ها برابر شد، ولی تف‌های {a} نزدیک‌تر بود. {a} برد!",
    "points": "{a} با نتیجه‌ی {x} به {y} برد!",
    "targets": "امتیازها برابر شد، ولی {a} هدف‌های بیشتری زد و برد!",
    "timeout": "{b} دو بار وقتش تموم شد. {a} برد.",
    "quit": "{b} بازی رو ول کرد. {a} برد.",
    "draw": "مساوی شد! دستمال رو نصف کنین.",
    "asleep": "هر دو دو بار وقتشون تموم شد. این بازی حساب نمی‌شه.",
}


def _choose(seed: str, lines) -> str:
    """The same line every time the same round is drawn, in the group and in the app."""
    return random.Random(seed).choice(lines)


def round_lines(game: str, match_id: int, row: dict, names: tuple[str, str] | list[str], rounds: int) -> list[str]:
    """What happened in one round of the public log, one sentence per line."""
    out = []
    if game == "hide":
        for i, s in enumerate(row["s"]):
            a, b = names[i], names[1 - i]
            pool = (SLEPT if s["shot"] is None else HIT if s.get("hit") else NEAR if s["ans"] == 1
                    else MID if s["ans"] <= 3 else COLD)
            out.append(_choose(f"{match_id}:{row['r']}:{i}", pool).format(a=a, b=b))
        return out
    seed = f"{match_id}:{row['r']}"
    for i, late in enumerate(row["auto"]):
        if late:
            out.append(LATE.format(a=names[i]))
    if all(row["wind"]):
        out.append(WINDS)
    if row["w"] is None:
        out.append(TIE_LAST.format(pot=row["pot"]) if row["r"] >= rounds else _choose(seed, TIE).format(pot=row["pot"]))
        return out
    a, b = names[row["w"]], names[1 - row["w"]]
    blown = row["wind"][0] != row["wind"][1]
    out.append(_choose(seed, WIND).format(a=a, b=b) if blown else TAKE[row["v"]].format(a=a))
    return out


def end_line(why: str, names, winner: int | None, points: tuple[int, int] | None = None) -> str:
    if winner is None:
        return END.get(why, END["draw"])
    x, y = (points[winner], points[1 - winner]) if points else (0, 0)
    return END[why].format(a=names[winner], b=names[1 - winner], x=x, y=y)


def lie_lines(log: list[dict], names) -> list[str]:
    """The lies, told once the game is over (`log` from the finished view)."""
    out = []
    for row in log:
        for i, s in enumerate(row.get("s", ())):
            if s.get("lie"):
                out.append(f"دور {row['r']}: {names[1 - i]} دروغ گفت. فاصله {s['real']} بود، نه {s['ans']}.")
    return out

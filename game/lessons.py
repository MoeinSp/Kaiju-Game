"""The bot's newcomer path (owner 2026-12-23): what each story step («قدم بعدی») teaches, and which
parts of the private menu are open at which step.

Two things live here, both plain data + pure functions:
  • LESSONS — for every step of game/story.py: how to do it (a few short lines), what the player has
    learned once it is done, and which button to point at on the way (bot/handlers/lesson.py).
  • UNLOCK — the bot's twin of the Mini App's K.GUIDE: a newcomer's menu starts with a couple of
    buttons and grows as the story moves on. Players who are not in the newcomer mode
    (story.bot_guided_step → None) always see everything.
"""

from __future__ import annotations

_FEED = (r"^feedcap:all:", r"^feedcap:one:")
_HUNT = (r"^hunt_go:", r"^henc:\w+:(?:open|fight|drink|crystal)$", r"^hunt_next$")
_LEVEL_UP = _FEED + (r"^menu:hunt$", r"^feedcap:home:", r"^upg_pick:") + _HUNT   # «شکار» stands on the feed screen only when the food is gone
_FIRST_HUNT = _HUNT[:2]   # no arrow on «شکار دوباره»: one hunt is the whole lesson
_HALL = (r"^bld_upgrade:", (r"^bld_pick:", "تالار مِهر"))
_ARENA = (r"^arena_attack:", r"^arena_find$")
_EQUIP = (r"^inv_equip:", r"^inv_pick:", r"^inv_cat:")
_MUGEN = (r"^mugen:fight$", r"^mugen:panel$")


def _l(pic, how, learned, point=(), toast=""):
    return {"pic": pic, "how": how, "learned": learned, "point": point, "toast": toast}


# keyed by the step's title in game/story.py (a test keeps the two in step)
LESSONS: dict[str, dict] = {
    "شکستن اولین تخم کایجو": _l("first_hatch", ["تخم رو بشکن تا اولین کایجوت بیرون بیاد."],
                                "هر کایجو از یه تخم به دنیا میاد و عنصر خودش رو داره."),
    "اولین شکار": _l("hunt", ["قدرت خودت و حریف رو مقایسه کن.", "اگه قوی‌تری «حمله» رو بزن، وگرنه «حریف بعدی»."],
                    "شکار یعنی طلا، دی‌ان‌ای و تجربه. هر حمله چند انرژی می‌خواد و انرژی خودش پر می‌شه.",
                    _FIRST_HUNT, "قدرت‌ها رو مقایسه کن و «حمله» رو بزن"),
    "اولین غذا": _l("upgrade", ["«تغذیه با همه» رو بزن.", "کایجوت غذا رو می‌خوره و تجربه می‌گیره."],
                   "غذا = تجربه، و تجربه = سطح بالاتر و کایجوی قوی‌تر.",
                   _FEED, "«تغذیه با همه» رو بزن"),
    "کایجو سطح ۲": _l("upgrade", ["کایجوت رو انتخاب کن و «تغذیه» رو بزن.", "غذا بده تا به سطح 2 برسه."],
                     "با هر سطح، جون و حمله و دفاع کایجوت بیشتر می‌شه.",
                     _LEVEL_UP, "کایجوت رو انتخاب کن و بهش غذا بده"),
    "تالار مِهر": _l("idle", ["«تالار مِهر» رو باز کن و ببین چه سطحیه."],
                    "تالار مِهر قلب پایگاهته؛ هیچ ساختمونی از اون جلو نمی‌زنه.", _HALL),
    "جمع‌کننده‌ی طلا": _l("idle", ["«جمع‌کننده طلا» رو بزن.", "«شروع ساخت» رو بزن؛ چند ثانیه بیشتر طول نمی‌کشه."],
                         "این ساختمون حتی وقتی خوابی برات طلا درمیاره.",
                         (r"^bld_upgrade:", (r"^bld_pick:", "جمع‌کننده طلا")), "«جمع‌کننده طلا» رو بزن و بسازش"),
    "اولین کارگر": _l("idle", ["«جمع‌کننده طلا» رو بزن و «کارگران» رو باز کن.", "یکی از کایجوهات رو انتخاب کن تا بره سر کار."],
                     "هر کایجویی که توی معدن کار کنه طلا رو بیشتر می‌کنه؛ قوی‌تر باشه، بیشتر.",
                     (r"^bld_assign:", r"^bld_workers:", (r"^bld_pick:", "جمع‌کننده طلا")), "«جمع‌کننده طلا» و بعد «کارگران»"),
    "اولین برداشت": _l("idle", ["«جمع‌کننده طلا» رو بزن.", "«جمع‌آوری» رو بزن تا طلاها بیاد توی جیبت.",
                                "اگه هنوز چیزی جمع نشده، یکی دو تا شکار برو و برگرد."],
                      "هر چند ساعت یه بار سر بزن؛ انبار که پر بشه تولید می‌ایسته.",
                      (r"^bld_collect:", (r"^bld_pick:", "جمع‌کننده طلا")), "«جمع‌کننده طلا» و بعد «جمع‌آوری»"),
    "تالار مِهر سطح ۲": _l("idle", ["«تالار مِهر» رو بزن و «شروع ارتقا» رو انتخاب کن.",
                                   "چند ثانیه صبر کن تا جلوی چشمت ساخته بشه."],
                          "هر سطح تالار مِهر چند بخش تازه از بازی رو باز می‌کنه.", (r"^bld_speedup_do:", r"^bld_speedup_list:") + _HALL,
                          "«تالار مِهر» رو بزن و ارتقاش بده"),
    "گردونه‌ی روزانه": _l("wheel", ["«چرخوندن گردونه» رو بزن و جایزه‌ت رو ببین."],
                         "هر روز یه چرخش رایگان داری؛ یادت نره!", (r"^wheel:spin:daily$",), "گردونه رو بچرخون"),
    "اولین مأموریت روزانه": _l("missions", ["لیست رو ببین و ساده‌ترین مأموریت رو انتخاب کن.",
                                          "انجامش بده؛ جایزه‌ش خودکار میاد."],
                              "بیشترین جایزه‌ی رایگان هر روز از همین مأموریت‌هاست."),
    "اولین اعزام": _l("dispatch", ["یه مأموریت رو انتخاب کن.", "یه هیولای بیکار بهش بده و «بفرستش» رو بزن."],
                     "هیولاهای بیکار هم می‌تونن کار کنن؛ چند ساعت بعد جایزه‌شون رو بگیر.",
                     (r"^dsp:go:", r"^dsp:pick:", r"^dsp:offer:"), "یه مأموریت رو انتخاب کن"),
    "۵ بار شکار": _l("hunt", ["مثل دفعه‌ی قبل شکار کن تا بشه 5 بار.", "اگه حریف قوی بود «حریف بعدی» رو بزن."],
                    "با «شکار خودکار» می‌تونی انرژیت رو یه‌جا خرج کنی.", _HUNT, "5 بار شکار کن"),
    "ورود به آرنا": _l("arena", ["«جستجوی حریف» رو بزن.", "اگه قدرتش بهت می‌خوره «حمله» رو بزن."],
                      "توی آرنا با بازیکن‌های واقعی می‌جنگی و کاپ می‌گیری.", _ARENA, "«جستجوی حریف» رو بزن"),
    "اولین جعبه‌ی آرنا": _l("arena_chests", ["با هر برد توی آرنا یه جعبه می‌گیری.",
                                            "روی جعبه بزن و «شروع بازگشایی» رو انتخاب کن؛ اولین جعبه‌ت فقط 5 ثانیه طول می‌کشه."],
                           "جعبه‌ها طلا، دی‌ان‌ای و گاهی هیولا دارن. بعدی‌ها چند ساعت طول می‌کشن؛ همیشه یکی رو در حال باز شدن بذار.",
                           (r"^arena_chest_open:", r"^arena_chest_start:", r"^arena_chest_detail:")),
    "کایجو سطح ۳": _l("upgrade", ["کایجوت رو انتخاب کن و بهش غذا بده.", "شکار هم بهش تجربه می‌ده."],
                     "شکار و غذا با هم سریع‌ترین راه بالا رفتن سطحه.", _LEVEL_UP),
    "۵۰ کاپ": _l("arena", ["توی آرنا ببر تا کاپت به 50 برسه.", "با عنصر برتر حمله کن: 20% قدرت بیشتر."],
                "هر چی کاپت بیشتر باشه، جعبه‌ها و جایزه‌ی آخر فصلت بهتره.", _ARENA),
    "اولین تجهیزات": _l("inventory", ["یه دسته رو باز کن و یه تجهیزات رو انتخاب کن.", "«تجهیز روی موجود» رو بزن."],
                       "سلاح و زره قدرت کایجوت رو خیلی بالا می‌بره.", _EQUIP),
    "دو تجهیزات پوشیده": _l("inventory", ["یه جایگاه خالی دیگه رو هم پر کن.", "تجهیزات بیشتر از جعبه‌های آرنا و باکس ژنتیکی درمیاد."],
                           "هر جایگاه خالی یعنی قدرتی که از دست می‌دی.", _EQUIP),
    "کایجو سطح ۵": _l("upgrade", ["با غذا و شکار سطحش رو به 5 برسون."], "کایجوت دیگه تازه‌کار نیست!", _LEVEL_UP),
    "طبقه‌ی ۱ برج موگن": _l("mugen_tower", ["وارد برج شو و با نگهبان طبقه‌ی اول بجنگ."],
                           "هر طبقه نگهبان قوی‌تر و جایزه‌ی بهتری داره.", _MUGEN),
    "تالار مِهر سطح ۳": _l("idle", ["«تالار مِهر» رو بزن و ارتقاش بده."],
                          "آهنگری و تالار ادغام از همین سطح باز می‌شن.", _HALL),
    "اولین آهنگری": _l("blacksmith", ["یه تجهیزات رو انتخاب کن.", "«ارتقا با طلا» رو بزن."],
                      "تجهیزات هم مثل کایجوت سطح داره و قوی‌تر می‌شه.",
                      (r"^forge_do:", r"^forge_pick:", r"^forge_cat:")),
    "اولین پژوهش": _l("idle", ["یه پژوهش رو انتخاب کن.", "«شروع پژوهش» رو بزن."],
                     "پژوهش همه‌ی کایجوهات رو برای همیشه قوی‌تر می‌کنه. آموزش هم تموم شد؛ حالا یه فرمانده‌ی واقعی هستی!", (r"^rsch:start:", r"^rsch:pick:")),
    "طبقه‌ی ۵ برج موگن": _l("mugen_tower", ["طبقه‌به‌طبقه بالا برو تا به 5 برسی."],
                           "هر وقت گیر کردی، کایجوت رو قوی‌تر کن و برگرد.", _MUGEN),
    "غول سرگردان": _l("worldboss", ["غول هر روز سر ساعت‌های ثابت میاد؛ ساعت بعدی توی همین صفحه‌ست.", "اون موقع بیا و بهش ضربه بزن؛ تا اون‌وقت بقیه‌ی بازی سر جاشه."],
                     "همه‌ی بازیکن‌ها با هم می‌زننش و همه جایزه می‌گیرن.", (r"^wboss:hit$",)),
    "دو کایجو": _l("biocrate", ["یه باکس باز کن یا توی غار تخم بگیر."],
                  "چند کایجو یعنی تیم، ادغام و مأموریت بیشتر."),
    "اولین ادغام": _l("fusion", ["دو کایجوی هم‌نام و هم‌ستاره رو انتخاب کن و ادغامشون کن."],
                     "ادغام ستاره‌ی کایجو رو بالا می‌بره و سقف سطحش بیشتر می‌شه.",
                     (r"^fus_confirm:", r"^fus_b:", r"^fus_a:"), "جفت آماده رو انتخاب کن"),
    "اتحاد": _l("alliance", ["به یه اتحاد بپیوند یا اتحاد خودت رو بساز."],
               "با هم‌تیمی‌ها رید و جنگ اتحاد می‌ری و جایزه‌ی بیشتری می‌گیری."),
    "کایجو سطح ۱۰": _l("upgrade", ["با غذا و شکار یکی از کایجوهات رو به سطح 10 برسون."],
                      "کایجوت دیگه حریف جدی‌ها هم می‌شه.", _LEVEL_UP),
}


# what each element's special attack looks like: the end of the newcomer's first fight (bot and Mini App)
SPECIAL_ATTACK = {
    "fire": "گلوله‌ی آتیش", "water": "موج کوبنده", "earth": "مشت سنگی", "electric": "صاعقه",
    "crystal": "تیغ بلوری", "plasma": "انفجار پلاسما",
}


def lesson(title: str) -> dict:
    return LESSONS.get(title) or _l("guide", [], "")


# ── what is open when (steps already done → menu actions). Anything not listed opens with the last one.
ALL_OPEN = 17   # = constants.GUIDED_UNTIL_STEP (a test checks it)
UNLOCK: dict[str, int] = {
    "hunt": 2, "upgrade": 2, "guide": 2,
    "buildings": 4, "collection": 4,
    "today": 5,
    # chapter 1 done (story.CHAPTERS): the everyday sections, all at once; the rest after chapter 2
    "wheel": 9, "shop": 9, "biocrate": 9, "diamond_box": 9, "buy_open": 9, "backpack": 9,
    "missions": 9, "login_cal": 9, "profile": 9, "dispatch": 9, "arena": 9, "arena_chests": 9, "inventory": 9,
    "social": 9,   # not a menu action: the invite / add-to-group row
}
# the only buildings a newcomer sees while a step is about buildings (owner 2026-12-24: the whole list, most
# of it locked, was confusing). On the other steps: the ones that are open.
BUILDINGS: dict[str, tuple[str, ...]] = {
    "تالار مِهر": ("main_hall",),
    "جمع‌کننده‌ی طلا": ("gold_collector",),
    "اولین کارگر": ("gold_collector",),
    "اولین برداشت": ("gold_collector",),
    "تالار مِهر سطح ۲": ("main_hall", "gold_collector"),
}
# the news line when a step opens something: (step, name, one short line)
OPENS: list[tuple[int, str, str]] = [
    (4, "پایگاه", "ساختمون‌هات اینجان؛ حتی وقتی نیستی برات طلا می‌سازن."),
    (5, "پاداش امروز", "هر جایزه‌ای که آماده‌ست رو یه‌جا بگیر."),
    (9, "بخش‌های اصلی بازی", "آرنا، تجهیزات، فروشگاه، گردونه و مأموریت‌ها توی منوی اصلی منتظرتن."),
    (ALL_OPEN, "همه‌ی بخش‌ها", "رویدادها، اتحاد و بقیه‌ی بازی مال توئه."),
]


def is_open(action: str, guided: int | None) -> bool:
    """`guided` = steps done for a player in newcomer mode, None = not a newcomer (all open)."""
    return guided is None or guided >= UNLOCK.get(action, ALL_OPEN)


def opened_between(before: int, after: int) -> list[tuple[int, str, str]]:
    return [o for o in OPENS if before < o[0] <= after]


def next_open(guided: int | None) -> tuple[str, int] | None:
    """(name, steps left) of the next part that will open, for the small teaser."""
    if guided is None:
        return None
    for step, name, _ in OPENS:
        if step > guided:
            return name, step - guided
    return None

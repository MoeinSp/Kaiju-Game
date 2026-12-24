"""The Mini App's lesson of the current story step (owner 2026-12-24: «کل آموزش رو توی مینی‌اپ پله‌به‌پله با توضیحات
فارسی و فلش کن»). The words (how / learned) are the bot's own (game/lessons.py); here is only where it happens in the
app: `go` = the screen the step starts on, `path` = the buttons to point at, most specific first. The app
(static/screens/98_guide.js) points at the first one it can see on the screen that is open.

A row is (screen, css selector, words[, "wait" | "hunt"]). Screen "sheet" = a bottom sheet over whatever is open.
"wait" = nothing to press now, only the words; "hunt" = the bar offers a hunt first (gold is missing).
"""

from __future__ import annotations

_YES = ("sheet", "[data-yes]", "تأییدش کن")
_PICK = ("sheet", "[data-pick]", "یکی رو انتخاب کن")
_TIRED = "انرژیت تموم شده؛ خودش پر می‌شه. یه کم دیگه برگرد"
_HUNT = [
    ("hu_hunt", ".hu-cbtn", _TIRED, "wait"),
    ("hu_hunt", '[data-act="enc"]', "یه رویداد پیدا کردی! انتخاب کن"),
    ("hu_hunt", '[data-act="attack"][data-ok="1"]', "تو قوی‌تری؛ حمله کن!"),
    ("hu_hunt", '.btns [data-act="scout"]', "این یکی قویه؛ حریف بعدی"),
    ("hu_hunt", '[data-act="scout"]', "یه حریف پیدا کن"),
]
_FEED = [
    ("cr_feed", '[data-act="feed"][data-kind="all"]', "همه‌ی غذاها رو بهش بده"),
    ("cr_feed", '[data-act="feed"]', "بهش غذا بده"),
]
_BUILD = [
    _YES,
    ("bs_building", ".bs-up .timer:not(.done)", "چند ثانیه صبر کن تا ساخته بشه", "wait"),
]


def _site(kind: str, act: str, words: str) -> list[tuple[str, str, str]]:
    """Build / raise one building, from the list or from its own page."""
    poor = "طلات کمه؛ یه شکار برو و برگرد"
    return _BUILD + [
        ("bs_buildings", f'.bs-card[data-b="{kind}"] .bs-off', poor, "hunt"),
        ("bs_building", f'.bs-off[data-act="{act}"]', poor, "hunt"),
        ("bs_buildings", f'.bs-card[data-b="{kind}"] .timer:not(.done)', "داره ساخته می‌شه؛ چند ثانیه صبر کن", "wait"),
        ("bs_buildings", f'.bs-card[data-b="{kind}"] [data-act="{act}"]', words),
        ("bs_building", f'[data-act="{act}"]', words),
    ]


_ARENA = [
    ("ar_opponent", '[data-act="attack"][data-ok="1"]', "با این حریف می‌بری؛ حمله کن!"),
    ("ar_opponent", '[data-act="next"]', "یه حریف دیگه پیدا کن"),
    ("ar_home", '[data-act="find"]', "یه حریف پیدا کن"),
]
_GEAR = [
    ("sheet", "[data-pick]", "این رو بپوشون"),
    ("cr_gear", '[data-act="slot"].primary', "این جایگاه خالیه؛ پُرش کن"),
]
_TOWER = [("tw_tower", '[data-act="fight"]', "با نگهبان این طبقه بجنگ")]

# the step's title in game/story.py → (screen to open, path). «active» in the params = the active kaiju's id.
APP: dict[str, dict] = {
    "شکستن اولین تخم کایجو": {"go": "home", "path": []},
    "اولین شکار": {"go": "hu_hunt", "path": _HUNT},
    "اولین غذا": {"go": "cr_feed", "path": _FEED},
    "کایجو سطح ۲": {"go": "cr_feed", "path": _FEED},
    # already true for everybody: the lesson is to see it, so the prize waits until the page was open
    "تالار مِهر": {"go": "bs_buildings", "visit": True, "path": [
        ("bs_buildings", '.bs-card[data-b="main_hall"]', "این تالار مِهره؛ قلب پایگاهت")]},
    "جمع‌کننده‌ی طلا": {"go": "bs_buildings", "path": _site("gold_collector", "upgrade", "جمع‌کننده‌ی طلا رو بساز")},
    "اولین کارگر": {"go": "bs_buildings", "path": [
        ("sheet", "[data-pick]", "این کایجو بره سر کار"),
        ("bs_building", '[data-act="assign"]', "یه کایجو بفرست سر کار"),
        ("bs_buildings", '.bs-card[data-b="gold_collector"] .bs-pic', "جمع‌کننده‌ی طلا رو باز کن")]},
    "اولین برداشت": {"go": "bs_buildings", "path": [
        ("bs_buildings", '.bs-card[data-b="gold_collector"] [data-act="collect"]', "طلاهات رو بردار"),
        ("bs_building", '[data-act="collect"]:not([disabled])', "طلاهات رو بردار"),
        ("bs_buildings", '.bs-card[data-b="gold_collector"] .bs-pic', "طلا داره جمع می‌شه؛ چند لحظه صبر کن")]},
    "تالار مِهر سطح ۲": {"go": "bs_buildings", "path": _site("main_hall", "upgrade", "تالار مِهر رو ارتقا بده")},
    "گردونه‌ی روزانه": {"go": "dy_wheel", "path": [("dy_wheel", '[data-act="dy-spin"]', "گردونه رو بچرخون")]},
    "اولین مأموریت روزانه": {"go": "dy_missions", "free": True, "path": []},   # any of them: the player picks
    "اولین اعزام": {"go": "dp_home", "path": [
        ("sheet", "[data-yes]", "بفرستش مأموریت"),
        ("dp_offer", '[data-act="dp-pick"]', "این کایجو رو بفرست"),
        ("dp_home", '[data-act="dp-offer"][data-free="1"]', "این مأموریت رو باز کن")]},
    "۵ بار شکار": {"go": "hu_hunt", "path": _HUNT},
    "ورود به آرنا": {"go": "ar_home", "path": _ARENA},
    "اولین جعبه‌ی آرنا": {"go": "ar_chests", "path": [
        ("sheet", '[data-do="open"]', "جعبه رو باز کن"),
        ("sheet", '[data-do="start"]', "بازش کن؛ اولی فقط 5 ثانیه‌ست"),
        ("sheet", '[data-do="free"]', "همین الان رایگان تمومش کن"),
        ("ar_chests", ".ar-chest.ready", "آماده‌ست؛ بازش کن!"),
        ("ar_chests", ".ar-chest.unlocking", "داره باز می‌شه؛ چند ثانیه صبر کن", "wait"),
        ("ar_chests", ".ar-chest.locked", "روی جعبه‌ت بزن")] + _ARENA},
    "کایجو سطح ۳": {"go": "cr_feed", "path": _FEED},
    "۵۰ کاپ": {"go": "ar_home", "path": _ARENA},
    "اولین تجهیزات": {"go": "cr_gear", "path": _GEAR},
    "دو تجهیزات پوشیده": {"go": "cr_gear", "path": _GEAR},
    "کایجو سطح ۵": {"go": "cr_feed", "path": _FEED},
    "طبقه‌ی ۱ برج موگن": {"go": "tw_tower", "path": _TOWER},
    "تالار مِهر سطح ۳": {"go": "bs_buildings", "path": _site("main_hall", "upgrade", "تالار مِهر رو ارتقا بده")},
    "اولین آهنگری": {"go": "cr_forge", "path": [
        ("cr_item", '[data-act="forge"]', "با طلا ارتقاش بده"),
        ("cr_forge", '[data-act="open"]', "یه تجهیزات انتخاب کن")]},
    "طبقه‌ی ۵ برج موگن": {"go": "tw_tower", "path": _TOWER},
    "غول سرگردان": {"go": "wb_boss", "path": [("wb_boss", '[data-act="hit"]:not([disabled])', "به غول ضربه بزن!")]},
    "دو کایجو": {"go": "sh_boxes", "path": [("sh_boxes", '[data-act="open"]', "یه باکس باز کن")]},
    "اولین ادغام": {"go": "br_fusion", "path": [
        _YES, _PICK,
        ("br_fuse", '[data-act="fuse"]:not([disabled])', "ادغامشون کن"),
        ("br_fusion", '[data-act="open"]', "این جفت آماده‌ست")]},
    "اتحاد": {"go": "so_alliance", "path": [
        _YES, ("so_alliance", '[data-act="rjoin"]:not([disabled])', "به این اتحاد بپیوند"),
        ("so_alliance", '[data-act="rcreate"]:not([disabled])', "یا اتحاد خودت رو بساز")]},
    "کایجو سطح ۱۰": {"go": "cr_feed", "path": _FEED},
    "اولین پژوهش": {"go": "bs_research", "path": [
        ("sheet", '[data-go="start"]', "پژوهش رو شروع کن"),
        ("bs_research", '.bs-track.s-ready', "یه رشته انتخاب کن")]},
}
CHEST_TITLE = "اولین جعبه‌ی آرنا"
_PARTS = [("cr_parts", '[data-act="up"][data-part="fangs"]', "«نیش» رو ارتقا بده")]


_RAISES = {"جمع‌کننده‌ی طلا": "gold_collector", "تالار مِهر سطح ۲": "main_hall", "تالار مِهر سطح ۳": "main_hall"}
LONG_WAIT = 90   # seconds; a shorter one is simply waited for


def _building_now(user, kind: str) -> dict | None:
    """The building this step needs is on its way (or the builders are busy elsewhere) for longer than one waits
    for: speed-up cards, or playing on and coming back. None = nothing long is running."""
    from django.utils import timezone

    from bio_lab.models import BuildingUpgrade, SpeedupCard
    from game import constants

    jobs = list(BuildingUpgrade.objects.filter(owner=user).select_related("building").order_by("finishes_at"))
    job = next((j for j in jobs if j.building.building_type == kind), None) or (jobs[0] if jobs and len(jobs) >= user.builder_slots else None)
    left = (job.finishes_at - timezone.now()).total_seconds() if job else 0
    if left <= LONG_WAIT:
        return None
    on, hours, minutes = job.building.building_type, int(left // 3600), int(left % 3600 // 60)
    if hours >= 48:
        span = f"{hours // 24} روز" + (f" و {hours % 24} ساعت" if hours % 24 else "")
    else:
        span = " و ".join(x for x in (f"{hours} ساعت" if hours else "", f"{minutes} دقیقه" if minutes else "") if x)
    name = constants.BUILDING_LABELS[on].split(" ", 1)[-1]
    out = {"blocked": f"wait:{on}", "quiet": True, "go": "bs_buildings", "path": []}
    if SpeedupCard.objects.filter(owner=user, count__gt=0).exists():
        out["desc"] = f"«{name}» داره ساخته می‌شه و {span} دیگه آماده‌ست. کارت سرعت داری؛ می‌تونی زودترش کنی!"
        out["how"] = ["دکمه‌ی «تسریع» رو بزن.", "کارت‌هات رو خرج کن، یا صبر کن و تا اون موقع آزاد بازی کن."]
        out["path"] = [("sheet", '[data-m][data-all]', "همه‌ی این کارت‌ها رو خرج کن"), ("sheet", "[data-m]", "با این کارت زودترش کن"),
                       ("bs_buildings", f'.bs-card[data-b="{on}"] [data-act="speed"]', "با کارت سرعت زودترش کن"),
                       ("bs_building", '[data-act="speed"]', "با کارت سرعت زودترش کن")]
    else:
        out["free"] = True
        out["desc"] = f"«{name}» داره ساخته می‌شه و {span} دیگه آماده‌ست."
        out["how"] = ["عجله‌ای نیست؛ تا اون موقع آزاد بازی کن. وقتی آماده شد، راهنما از همین‌جا ادامه می‌ده."]
    return out


def _boss_at() -> str:
    """«امروز ساعت 17:00» while no boss is here; empty = it is here."""
    from django.utils import timezone

    from game import worldboss

    if worldboss.current_boss() is not None:
        return ""
    at = worldboss.next_spawn_at()
    if at is None or at <= timezone.now():
        return ""
    local = timezone.localtime(at)
    return f"{'امروز' if local.date() == timezone.localdate() else 'فردا'} ساعت {local:%H:%M}"


def lesson_out(user) -> dict | None:
    """The whole lesson of the current step for the app, None once the tutorial is over."""
    from game import lessons, story
    from game.media import get_feature_image_path
    from telgame_site.mini.api.daily import quest_dict
    from telgame_site.mini.core import asset_img, clean

    from game import buildings

    quest = story.get_active_quest(user)
    if quest and not quest["is_done"]:
        # a building whose time is up counts from now, and nobody is asked to wear or fuse what they do not have
        if buildings.check_and_apply_upgrade(user) or any((story.ensure_gear(user), story.ensure_pair(user))):
            quest = story.get_active_quest(user)
    out = quest_dict(quest)
    if out is None:
        return None
    lesson, app = lessons.lesson(quest["title"]), APP.get(quest["title"]) or {"go": "home", "path": []}
    en = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
    go, path, free = app["go"], app["path"], bool(app.get("free"))
    params: dict = {}
    blocked = quest.get("blocked") or ""
    cta = quest["cta_callback"].removeprefix("menu:")
    if quest["title"] == CHEST_TITLE and not user.arena_chests.exists():   # they come from arena wins
        go = "ar_home"
    if blocked.startswith("build:"):
        kind = blocked.split(":", 1)[1]
        go, path = "bs_buildings", _site(kind, "upgrade", "اینجا رو بساز یا ارتقا بده")
    elif blocked == "power":
        go, path, free = ("cr_parts", _PARTS, False) if quest.get("point") else ("hu_hunt", [], True)
    elif blocked == "pair":
        go = {"dispatch": "dp_home", "breeding": "br_cave", "biocrate": "sh_boxes"}.get(cta, "bs_buildings")
        path, free = [], True
    elif cta == "hunt" and go != "hu_hunt":   # the food is gone, or only playing helps
        free = blocked.startswith(("lab:", "free:"))
        go, path = "hu_hunt", [] if free else _HUNT
    if go in ("cr_feed", "cr_gear", "cr_parts"):
        params = {"id": "active"}
        if go == "cr_feed":   # «کایجو سطح N»: the food goes to the one that is nearest to it, not to a new weak one
            from bio_lab.models import Creature

            best = Creature.objects.filter(owner=user).order_by("-level", "-is_active", "id").values_list("id", flat=True).first()
            params = {"id": best or "active"}
    kind = blocked.split(":", 1)[1] if blocked.startswith("build:") else "" if blocked else _RAISES.get(quest["title"], "")
    now = _building_now(user, kind) if kind and not out["done"] else None
    if now:
        blocked, go, path, free = now["blocked"], now["go"], now["path"], now.get("free", False)
        quest = {**quest, "desc": now["desc"], "how": now["how"]}
    elif quest["title"] == "غول سرگردان" and not out["done"]:
        when = _boss_at()
        if when:
            blocked, free, path = "wait:boss", True, []
            quest = {**quest, "desc": f"غول سرگردان هر روز سر ساعت‌های ثابت میاد. بعدی: {when}.",
                     "how": ["تا اون موقع آزاد بازی کن.", "وقتی غول اومد، راهنما از همین‌جا ادامه می‌ده."]}
    step = int(user.story_step or 0)
    chapter = story.CHAPTERS[quest["chapter"]]
    pic = get_feature_image_path(lesson["pic"]) if lesson.get("pic") else None
    out.update({
        "title": clean(quest["title"]).translate(en), "desc": clean(quest["desc"]).translate(en),
        "auto": story.guided_step(user) is not None,   # a newcomer is led from step to step; others when they ask
        "how": [clean(h) for h in (quest.get("how") or lesson["how"])], "learned": clean(lesson["learned"]),
        "img": asset_img(pic) if pic else "", "go": go, "params": params, "path": [list(p) for p in path],
        "free": free, "quiet": bool(now), "visit": bool(app.get("visit")), "blocked": blocked,
        "new_chapter": story.starts_chapter(quest), "teaches": clean(chapter[1]),
        "opens": [{"name": clean(n), "text": clean(t)} for _, n, t in lessons.opened_between(step - 1, step)] if step else [],
    })
    if story.on_first_hunt(user) and not out["done"]:
        out["first"] = _first_fight(user)
    return out


def _first_fight(user) -> dict | None:
    """What the newcomer's first fight shows (50_hunt.js K.firstHunt): the special attack and the two in the cage."""
    from bio_lab.repository import get_active_creature
    from game import constants, lessons
    from telgame_site.mini.core import species_img

    creature = get_active_creature(user)
    if creature is None:
        return None
    others = [e for e in constants.ELEMENTS if e != creature.element][:2]
    return {"special": lessons.SPECIAL_ATTACK.get(creature.element, "ضربه‌ی ویژه"),
            "caged": [species_img(constants.SPECIES_NAMES[e][0], e) for e in others]}

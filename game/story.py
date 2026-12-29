"""«خط داستانی فصلی» — Story Chapters and Step-by-Step Quests.
Drives the top-of-dashboard active quest banner and guides players seamlessly
through the game's core progression loop.
"""

from typing import Any
from django.db import transaction

from bio_lab.models import Creature, CreatureAssignment, DispatchMission, User
from game import constants
from game.emoji import get_emoji


# ── STORY CHAPTER DEFINITIONS ───────────────────────────────────────────────

def _check_creature_level(user: User, target_lvl: int) -> tuple[int, int, bool]:
    c = Creature.objects.filter(owner=user, is_active=True).first()
    if not c:
        c = Creature.objects.filter(owner=user).order_by("-level").first()
    cur = c.level if c else 0
    return cur, target_lvl, cur >= target_lvl


def _check_hall_level(user: User, target_lvl: int) -> tuple[int, int, bool]:
    from game.buildings import main_hall_level
    cur = main_hall_level(user)
    return cur, target_lvl, cur >= target_lvl


def _check_hunts(user: User, target_count: int) -> tuple[int, int, bool]:
    from bio_lab.models import DailyActionLog
    from django.db.models import Sum
    cur = DailyActionLog.objects.filter(user=user, action="hunt").aggregate(t=Sum("count"))["t"] or 0
    return cur, target_count, cur >= target_count


def _check_arena_battles(user: User, target_count: int) -> tuple[int, int, bool]:
    from bio_lab.models import AttackLog
    cur = AttackLog.objects.filter(attacker=user).count()
    return cur, target_count, cur >= target_count


def _check_arena_cups(user: User, target_cups: int) -> tuple[int, int, bool]:
    cur = user.cup
    return cur, target_cups, cur >= target_cups


def _check_mugen_floor(user: User, target_floor: int) -> tuple[int, int, bool]:
    cur = user.mugen_tower_floor
    return cur, target_floor, cur >= target_floor


def _check_campaign_stage(user: User, target_stage: int) -> tuple[int, int, bool]:
    cur = user.campaign_stage
    return cur, target_stage, cur >= target_stage


def _check_builder_slots(user: User, target_slots: int) -> tuple[int, int, bool]:
    cur = user.builder_slots
    return cur, target_slots, cur >= target_slots


def _check_alliance(user: User, _target: int = 1) -> tuple[int, int, bool]:
    cur = 1 if user.alliance_id else 0
    return cur, 1, bool(user.alliance_id)


def _check_creatures_count(user: User, target_count: int) -> tuple[int, int, bool]:
    cur = Creature.objects.filter(owner=user).count()
    return cur, target_count, cur >= target_count


def _sum_action(user: User, action: str) -> int:
    from bio_lab.models import DailyActionLog
    from django.db.models import Sum
    return DailyActionLog.objects.filter(user=user, action=action).aggregate(t=Sum("count"))["t"] or 0


def _check_action(user: User, action: str, target: int) -> tuple[int, int, bool]:
    cur = _sum_action(user, action)
    return cur, target, cur >= target


def _check_building(user: User, building_type: str, target_lvl: int) -> tuple[int, int, bool]:
    from game.buildings import building_level
    cur = building_level(user, building_type)
    return cur, target_lvl, cur >= target_lvl


def _check_worker(user: User, _target: int = 1) -> tuple[int, int, bool]:
    from bio_lab.models import CreatureAssignment
    done = CreatureAssignment.objects.filter(building__owner=user).exists()
    return int(done), 1, done


def _check_equipped(user: User, target: int) -> tuple[int, int, bool]:
    from bio_lab.models import Equipment
    cur = Equipment.objects.filter(owner=user, equipped_on__isnull=False).count()
    return cur, target, cur >= target


def _check_forged(user: User, target_lvl: int = 2) -> tuple[int, int, bool]:
    from bio_lab.models import Equipment
    done = Equipment.objects.filter(owner=user, level__gte=target_lvl).exists()
    return int(done), 1, done


def _check_research(user: User, _target: int = 1) -> tuple[int, int, bool]:
    from bio_lab.models import Research, ResearchUpgrade
    done = (Research.objects.filter(owner=user, level__gt=0).exists()
            or ResearchUpgrade.objects.filter(owner=user).exists())
    return int(done), 1, done


def _check_daily_missions(user: User, target: int) -> tuple[int, int, bool]:
    from bio_lab.models import MissionClaim
    cur = MissionClaim.objects.filter(user=user, mission_key__in=list(constants.MISSION_DEFS)).count()
    return cur, target, cur >= target


def _check_arena_chest(user: User, _target: int = 1) -> tuple[int, int, bool]:
    from bio_lab.models import DailyResourceGain
    done = DailyResourceGain.objects.filter(user=user, source="arena_chest").exists()
    return int(done), 1, done


def _check_worldboss(user: User, _target: int = 1) -> tuple[int, int, bool]:
    from bio_lab.models import WorldBossHit
    done = WorldBossHit.objects.filter(user=user, hits__gt=0).exists()
    return int(done), 1, done


def _check_star(user: User, target_star: int) -> tuple[int, int, bool]:
    best = Creature.objects.filter(owner=user).order_by("-star_level").values_list("star_level", flat=True).first() or 0
    return best, target_star, best >= target_star


# The tutorial in four chapters (owner 2026-12-24: 30 steps in one go were tiring). A chapter ends with a choice: the
# next one, or the main menu, where «شروع فصل …» waits on top. (name, what it teaches, what the player can do after it)
CHAPTERS: dict[int, tuple[str, str, str]] = {
    1: ("آموزش مقدماتی", "شکار، غذا دادن و اولین ساختمون‌ها",
        "شکار کردن رو بلدی، کایجوت داره بزرگ می‌شه و پایگاهت حتی وقتی نیستی برات طلا درمیاره."),
    2: ("آموزش متوسط", "جایزه‌های روزانه، اعزام و جنگ با بازیکن‌های واقعی توی آرنا",
        "می‌دونی هر روز از کجا جایزه بگیری و توی آرنا هم حریف بقیه می‌شی."),
    3: ("آموزش پیشرفته", "تجهیزات و برج موگن",
        "کایجوت مجهزه و توی برج موگن طبقه‌به‌طبقه بالا می‌ری."),
    4: ("آموزش استادی", "اتحاد، غول سرگردان، آهنگری، ادغام و پژوهش",
        "هر چی یه فرمانده لازم داره رو بلدی. از اینجا به بعد داستان این آزمایشگاه رو خودت می‌نویسی."),
}


def _q(chapter, title, desc, checker, reward, cta_label, cta_callback):
    return {"chapter": chapter, "chapter_name": f"فصل {chapter}: {CHAPTERS[chapter][0]}", "title": title, "desc": desc,
            "checker": checker, "reward": reward, "cta_label": cta_label, "cta_callback": cta_callback}


# The tutorial story (rewritten 2026-10-14). ~30 small steps, each teaching ONE part of the
# game in the order a new player meets it. Diamonds were cut from 1,790 to 500 over the
# whole story (players were finishing it with ~1,900 diamonds — enough to buy or receive a
# maxed mythic); the rewards are now mostly what a beginner actually needs: gold, دی‌ان‌ای,
# food, speed-up cards and tickets. The FIRST TWO steps must stay «hatch» and «first hunt»:
# the onboarding flow (bot/handlers/private.py) pays and skips exactly those two.
# Players who were mid-story when this changed were moved by migration 0100.
STORY_QUESTS: list[dict[str, Any]] = [
    # ── فصل 1: مقدماتی ──
    _q(1, "شکستن اولین تخم کایجو", "اولین کایجوی خودت رو از کپسول ژنتیکی متولد کن.",
       lambda u: (1 if Creature.objects.filter(owner=u).exists() else 0, 1, Creature.objects.filter(owner=u).exists()),
       {"coins": 1000, "dna": 200, "diamonds": 20}, "🥚 شکستن تخم", "onboarding:hatch"),
    _q(1, "اولین شکار", "با کایجوت برو شکار و غنیمت جمع کن. قبل از حمله قدرت حریف رو ببین.",
       lambda u: _check_hunts(u, 1), {"coins": 1500, "dna": 300, "diamonds": 10, "food": ("small", 3)}, "🎯 شکار", "menu:hunt"),
    _q(1, "اولین غذا", "به کایجوت غذا بده تا تجربه بگیره و سطحش بالا بره.",
       lambda u: _check_action(u, "feed", 1), {"coins": 1000, "food": ("small", 3)}, "🍖 تغذیه", "menu:feed"),
    _q(1, "کایجو سطح ۲", "به کایجوت غذا بده تا به سطح ۲ برسه.",
       lambda u: _check_creature_level(u, 2), {"coins": 2000, "dna": 400, "speedup": 15}, "🍖 تغذیه", "menu:feed"),
    _q(1, "تالار مِهر", "تالار مِهر قلبِ پایگاهته؛ سطحش سقفِ بقیه‌ی ساختمون‌هاست.",
       lambda u: _check_hall_level(u, 1), {"coins": 2500, "dna": 500, "diamonds": 20}, "🏛 ساختمان‌ها", "menu:buildings"),
    # built before it is harvested: a newcomer owns nothing that produces until this one stands
    _q(1, "جمع‌کننده‌ی طلا", "ساختمون «جمع‌کننده‌ی طلا» رو بساز تا حتی وقتی نیستی طلا جمع بشه.",
       lambda u: _check_building(u, "gold_collector", 1), {"coins": 3000, "dna": 500, "diamonds": 10}, "💰 ساخت جمع‌کننده‌ی طلا", "menu:buildings"),
    # with one of the two kaijus freed in the first hunt (rescue_helpers); added 2026-12-24, migration 0188
    _q(1, "اولین کارگر", "معدنت خالیه! یکی از کایجوهایی که آزاد کردی رو بذار سر کار تا طلای بیشتری دربیاد.",
       lambda u: _check_worker(u), {"coins": 2000, "dna": 300}, "👷 انتخاب کارگر", "menu:buildings"),
    _q(1, "اولین برداشت", "ساختمون‌ها خودشون منابع می‌سازن؛ یه بار ازشون برداشت کن.",
       lambda u: _check_action(u, "collect", 1), {"coins": 2000, "dna": 300, "speedup": 15}, "💰 برداشت طلا", "menu:buildings"),
    _q(1, "تالار مِهر سطح ۲", "تالار مِهر رو به سطح ۲ برسون تا ادغام، غار، اعزام و پاس فصلی باز بشن. فقط چند ثانیه طول می‌کشه.",
       lambda u: _check_hall_level(u, 2), {"coins": 5000, "dna": 1000, "diamonds": 30, "speedup": 30}, "🏛 ارتقای تالار مِهر", "menu:buildings"),
    # ── فصل 2: متوسط ──
    _q(2, "گردونه‌ی روزانه", "هر روز یه چرخش رایگان داری؛ امروز بچرخونش.",
       lambda u: _check_action(u, "wheel_spin", 1), {"coins": 2000, "dna": 300, "food": ("medium", 1)}, "🎡 گردونه", "menu:wheel"),
    _q(2, "اولین مأموریت روزانه", "هر روز چند مأموریت ساده داری که جایزه می‌دن؛ یکیش رو کامل کن.",
       lambda u: _check_daily_missions(u, 1), {"coins": 3000, "dna": 500, "diamonds": 10}, "📋 مأموریت‌ها", "menu:missions"),
    _q(2, "اولین اعزام", "یه هیولای بیکار رو بفرست مأموریت اعزامی و چند ساعت بعد جایزه‌اش رو بگیر.",
       lambda u: _check_action(u, "dispatch", 1), {"coins": 3000, "dna": 500, "speedup": 15}, "🧭 اعزام", "menu:dispatch"),
    _q(2, "۵ بار شکار", "شکار اصلی‌ترین راه طلا و دی‌ان‌ایه؛ ۵ بار شکار برو.",
       lambda u: _check_hunts(u, 5), {"coins": 4000, "dna": 800, "diamonds": 20}, "🎯 شکار", "menu:hunt"),
    _q(2, "ورود به آرنا", "به یه بازیکن واقعی حمله کن؛ برنده بیشتر کاپ و غنیمت می‌بره.",
       lambda u: _check_arena_battles(u, 1), {"coins": 3000, "dna": 600, "diamonds": 10}, "⚔️ آرنا", "menu:arena"),
    _q(2, "اولین جعبه‌ی آرنا", "با هر برد توی آرنا یه جعبه می‌گیری؛ یکی رو باز کن.",
       lambda u: _check_arena_chest(u), {"coins": 3500, "dna": 700, "speedup": 30}, "📦 جعبه‌های آرنا", "menu:arena_chests"),
    _q(2, "کایجو سطح ۳", "کایجوت رو به سطح ۳ برسون.",
       lambda u: _check_creature_level(u, 3), {"coins": 3500, "dna": 700, "food": ("medium", 2)}, "⬆️ ارتقا", "menu:upgrade"),
    _q(2, "۵۰ کاپ", "توی آرنا ببر تا به ۵۰ کاپ برسی. عنصری رو انتخاب کن که بر حریف برتری داره.",
       lambda u: _check_arena_cups(u, 50), {"coins": 5000, "dna": 1000, "diamonds": 30}, "⚔️ آرنا", "menu:arena"),
    # ── فصل 3: پیشرفته ──
    _q(3, "اولین تجهیزات", "یه تجهیزات (سلاح، زره، طلسم یا غلاف) به کایجوت بپوشون.",
       lambda u: _check_equipped(u, 1), {"coins": 4000, "dna": 800, "diamonds": 10}, "🛡 تجهیزات", "menu:inventory"),
    _q(3, "دو تجهیزات پوشیده", "هر جایگاه خالی یعنی قدرتی که از دست می‌دی؛ دو تجهیزات بپوشون.",
       lambda u: _check_equipped(u, 2), {"coins": 5000, "dna": 1000, "speedup": 30}, "🛡 تجهیزات", "menu:inventory"),
    _q(3, "کایجو سطح ۵", "کایجوت رو به سطح ۵ برسون.",
       lambda u: _check_creature_level(u, 5), {"coins": 7500, "dna": 1500, "diamonds": 20, "biocrate_tickets": 1}, "⬆️ ارتقا", "menu:upgrade"),
    _q(3, "طبقه‌ی ۱ برج موگن", "وارد برج موگن شو و نگهبان طبقه‌ی اول رو شکست بده.",
       lambda u: _check_mugen_floor(u, 2), {"coins": 8000, "dna": 1500, "diamonds": 20}, "🗼 برج موگن", "menu:mugen_tower"),
    _q(3, "طبقه‌ی ۵ برج موگن", "تا طبقه‌ی ۵ برج موگن بالا برو.",
       lambda u: _check_mugen_floor(u, 6), {"coins": 12000, "dna": 2000, "diamonds": 30, "biocrate_tickets": 2}, "🗼 برج موگن", "menu:mugen_tower"),
    _q(3, "دو کایجو", "با باکس‌ها، تخم یا گردونه، حداقل ۲ کایجو داشته باش.",
       lambda u: _check_creatures_count(u, 2), {"coins": 12000, "dna": 2500, "food": ("large", 1)}, "📦 باکس‌ها", "menu:biocrate"),
    # ── فصل 4: استادی ──
    _q(4, "اتحاد", "به یه اتحاد بپیوند یا اتحاد خودت رو بساز؛ رید و جنگ اتحادها منتظرته.",
       lambda u: _check_alliance(u), {"coins": 20000, "dna": 3000, "diamonds": 50, "biocrate_tickets": 3}, "🤝 اتحاد", "menu:alliance_info"),
    _q(4, "غول سرگردان", "هر روز سر ساعت‌های ثابت یه غول برای کل سرور پیدا می‌شه؛ حداقل یه ضربه بهش بزن.",
       lambda u: _check_worldboss(u), {"coins": 10000, "dna": 2000, "diamonds": 20}, "👹 غول سرگردان", "menu:worldboss"),
    # it stood in the middle of chapter 3 with 19 hours of building, and half of the players stopped there. It takes
    # 5 seconds and comes later now, and hall_tip() asks for it while the steps before it are played (migration 0195)
    _q(4, "تالار مِهر سطح ۳", "تالار مِهر رو به سطح ۳ برسون تا آهنگری، تالار ادغام و بخش‌های بیشتری باز بشن.",
       lambda u: _check_hall_level(u, 3), {"coins": 10000, "dna": 2000, "diamonds": 40, "speedup": 60}, "🏛 ارتقای تالار مِهر", "menu:buildings"),
    _q(4, "اولین آهنگری", "توی آهنگری یه تجهیزات رو ارتقا بده (حداقل +۲).",
       lambda u: _check_forged(u, 2), {"coins": 8000, "dna": 1500, "diamonds": 10}, "🔨 آهنگری", "menu:blacksmith"),
    _q(4, "اولین ادغام", "دو کایجوی هم‌نام و هم‌ستاره رو ادغام کن تا یه کایجوی ۲ ستاره بگیری.",
       lambda u: _check_star(u, 2), {"coins": 15000, "dna": 3000, "diamonds": 40}, "🔮 ادغام", "menu:fusion"),
    # needs the main hall at level 5: it used to stand right after level 3 and blocked everybody (migration 0189)
    _q(4, "کایجو سطح ۱۰", "یکی از کایجوهات رو به سطح ۱۰ برسون.",
       lambda u: _check_creature_level(u, 10), {"coins": 30000, "dna": 5000, "diamonds": 80, "biocrate_tickets": 5}, "⬆️ ارتقا", "menu:upgrade"),
    _q(4, "اولین پژوهش", "توی آزمایشگاه یه پژوهش شروع کن؛ پژوهش‌ها همه‌ی کایجوهات رو برای همیشه قوی‌تر می‌کنن.",
       lambda u: _check_research(u), {"coins": 9000, "dna": 1800, "diamonds": 20}, "🔬 پژوهش", "menu:research"),
]
for _i, _q_ in enumerate(STORY_QUESTS):
    _q_["id"] = _i
    _mates = [i for i, other in enumerate(STORY_QUESTS) if other["chapter"] == _q_["chapter"]]
    _q_["ch_step"], _q_["ch_total"] = _i - _mates[0] + 1, len(_mates)
FIRST_CHEST_STEP = next(q["id"] for q in STORY_QUESTS if q["title"] == "اولین جعبه‌ی آرنا")


def format_reward_text(reward: dict[str, Any]) -> str:
    """«🎁 1,000 طلا · 3 موش 🐭» — icon before each amount, no glued «+», « · » between."""
    parts = []
    if reward.get("coins"):
        parts.append(f"{get_emoji('coin')} {reward['coins']:,} طلا")
    if reward.get("dna"):
        parts.append(f"{get_emoji('dna')} {reward['dna']:,} دی‌ان‌ای")
    if reward.get("diamonds"):
        parts.append(f"{get_emoji('diamond')} {reward['diamonds']:,} الماس")
    if reward.get("speedup"):
        parts.append(f"⏱ {reward['speedup']} دقیقه سرعت")
    if reward.get("biocrate_tickets"):
        parts.append(f"🎟 {reward['biocrate_tickets']} بلیط")
    if reward.get("food"):
        tier, count = reward["food"]
        cfg = constants.XP_CAPSULES.get(tier, {})
        parts.append(f"{cfg.get('emoji', '🍖')} {count} {cfg.get('label', 'غذا')}")
    return " · ".join(parts)


def starts_chapter(quest: dict[str, Any] | None) -> bool:
    """The first step of chapter 2, 3 or 4: the player chooses when to begin it."""
    return bool(quest) and quest["chapter"] > 1 and quest["ch_step"] == 1


def ended_chapter(claimed: list[dict[str, Any]]) -> int | None:
    """The last chapter that these just-paid steps finished."""
    return max((q["chapter"] for q in claimed if q["ch_step"] == q["ch_total"]), default=None)


NEWS_KEY = "news_chapters"   # in User.coach_seen, set by migrations 0190 and 0195


def chapters_news(user: User) -> str:
    """Once, for whoever was in the middle of the tutorial when it became chapters: where they are now."""
    if NEWS_KEY not in (user.coach_seen or []):
        return ""
    with transaction.atomic():   # locked: the Mini App may save its own keys at the same moment
        seen = list(User.objects.select_for_update().values_list("coach_seen", flat=True).get(pk=user.pk) or [])
        user.coach_seen = [k for k in seen if k != NEWS_KEY]
        User.objects.filter(pk=user.pk).update(coach_seen=user.coach_seen)
    if user.story_step >= len(STORY_QUESTS):
        return ""
    q = STORY_QUESTS[user.story_step]
    name = f"فصل {q['chapter']}: {CHAPTERS[q['chapter']][0]}"
    where = (f"فصل {q['chapter'] - 1} رو تموم کردی و <b>{name}</b> آماده‌ته." if starts_chapter(q)
             else f"تو الان توی <b>{name}</b>، قدم {q['ch_step']} از {q['ch_total']} هستی.")
    return f"✨ <b>قدم‌های آموزش مرتب‌تر و کوتاه‌تر شدن!</b>\n{where} هر چی گرفتی سر جاشه و از همین‌جا ادامه می‌دی."


def active_cta_action(user: User) -> str | None:
    """The menu action the player's CURRENT story quest points at («mugen_tower» for
    «فتح طبقه ۱ برج موگن»), or None. The main-hall unlock gate lets this one section
    through — otherwise the story asked for something the menu refused to open (the
    Mugen quests come long before the hall level that unlocks the tower), and every
    later quest was stuck behind it. No query: reads only user.story_step."""
    step = getattr(user, "story_step", 0)
    if step >= len(STORY_QUESTS):
        return None
    cb = STORY_QUESTS[step]["cta_callback"]
    return cb[5:] if cb.startswith("menu:") else None


# in User.coach_seen: the player asked to see every section at once («بلدم؛ همه‌ی بخش‌ها رو باز کن»)
SHOW_ALL_KEY = "show_all"


def guided_step(user: User, since: tuple[int, int, int] = constants.GUIDED_SINCE) -> int | None:
    """Completed story steps for a player in «حالت تازه‌کار» (sections open one by one), else None =
    show everything. No query."""
    import datetime

    from django.utils import timezone

    step = int(getattr(user, "story_step", 0) or 0)
    if step >= constants.GUIDED_UNTIL_STEP or not user.created_at or SHOW_ALL_KEY in (user.coach_seen or []):
        return None
    from game.lab import lab_level

    if lab_level(user) >= constants.GUIDED_UNTIL_LAB:   # plays freely and leaves chapter 2 for later: nothing stays hidden
        return None
    return step if user.created_at >= timezone.make_aware(datetime.datetime(*since)) else None


def bot_guided_step(user: User) -> int | None:
    """The same for the bot's private menu; a later start date, so nobody loses buttons they had."""
    return guided_step(user, constants.BOT_GUIDED_SINCE)


# step → the building it cannot be done without, and its level (a test compares them with the game's own gates)
_TOWER = ("طبقه‌ی ۱ برج موگن", "طبقه‌ی ۵ برج موگن")
_NEEDS_BUILDING = {"تالار مِهر سطح ۳": (constants.MAIN_BUILDING, 3), "اولین آهنگری": ("blacksmith", 1),
                   "اولین ادغام": ("fusion_lab", 2), "اولین پژوهش": ("research_lab", 1)}


def _no_free_pair(user: User) -> dict[str, Any]:
    """The fusion screen would be empty: a pair of the player is busy, or there is none."""
    from game.fusion import ready_pairs
    from game.workers import busy_creature_ids

    if ready_pairs(user):
        return {}
    busy, groups = busy_creature_ids(user), {}
    for c in Creature.objects.filter(owner=user, star_level=1):
        groups.setdefault((c.name, c.rarity), []).append(c)
    pair = next((g for g in groups.values() if len(g) >= 2), None)
    if pair is None:
        return {"blocked": "pair", "point": (), "toast": "دو کایجوی هم‌نام لازم داری",
                "desc": "برای ادغام دو کایجوی هم‌نام و هم‌نایابی لازم داری و الان جفتی نداری.",
                "how": ["از باکس‌ها یا غار کایجوی بیشتری بگیر.", "هر وقت دو تا هم‌نام داشتی، ادغام همین‌جا باز می‌شه."],
                "cta_label": "📦 باکس‌ها", "cta_callback": "menu:biocrate"}
    away = [c.id for c in pair if c.id in busy]
    base = {"blocked": "pair", "toast": "اول جفتش رو آزاد کن",
            "desc": f"یه جفت «{pair[0].name}» داری، ولی یکیشون الان مشغوله و نمی‌شه ادغامش کرد."}
    if DispatchMission.objects.filter(owner=user, status=DispatchMission.ACTIVE, creature_id__in=away).exists():
        return {**base, "how": ["رفته مأموریت اعزامی؛ وقتی برگشت جایزه‌ش رو بگیر تا آزاد بشه.", "عجله‌ای نیست؛ این قدم منتظرت می‌مونه."],
                "point": (r"^dsp:collect",), "cta_label": "🧭 اعزام", "cta_callback": "menu:dispatch"}
    job = CreatureAssignment.objects.filter(creature_id__in=away).select_related("building").first()
    if job is None:
        return {**base, "how": ["توی غاره؛ کارش که تموم شد آزاد می‌شه.", "عجله‌ای نیست؛ این قدم منتظرت می‌مونه."],
                "point": (), "cta_label": "🥚 غار", "cta_callback": "menu:breeding"}
    place = constants.BUILDING_LABELS[job.building.building_type].split(" ", 1)[-1]
    return {**base, "how": [f"توی «{place}» کار می‌کنه؛ از اونجا آزادش کن.", "بعدش ادغام همین‌جا باز می‌شه."],
            "point": (r"^bld_unassign:", r"^bld_workers:", (r"^bld_pick:", f"{place} —")), "cta_label": "🏗 ساختمان‌ها", "cta_callback": "menu:buildings"}


def _guardian_ahead(user: User) -> dict[str, Any]:
    """The next guardian of the tower would win: make the kaiju stronger first, by the organ that adds the most power."""
    from bio_lab.repository import get_active_creature
    from game.creature import part_bulk_cost
    from game.mugen_tower import too_strong

    strong = too_strong(user)
    if strong is None:
        return {}
    floor, guardian, mine = strong
    creature = get_active_creature(user)
    poor = user.coins < part_bulk_cost(creature.fangs_lvl, 1, creature.rarity)
    desc = f"نگهبان طبقه‌ی {floor} فعلاً از کایجوت قوی‌تره (قدرت اون {guardian:,}، قدرت کایجوت {mine:,})."
    if mine >= guardian:
        desc = f"قدرتت به نگهبان طبقه‌ی {floor} می‌خوره، ولی عنصرش به ضرر کایجوته؛ باید یه کم قوی‌تر بشی."
    how = ["کایجوت رو انتخاب کن و «نیش» رو چند بار بزن؛ قدرتش سریع بالا می‌ره.", "به‌اندازه‌ی کافی که قوی شد، راه برج همین‌جا باز می‌شه."]
    if poor:
        how = ["برای ارتقا طلا لازم داری؛ شکار کن یا از ساختمون‌هات برداشت کن. عجله‌ای نیست، این قدم منتظرت می‌مونه."]
    return {"blocked": "power", "desc": desc, "how": how, "toast": "اول یه کم طلا جمع کن" if poor else "«نیش» رو چند بار ارتقا بده",
            "point": () if poor else (r"^lab:up_fangs:", r"^upg_pick:"), "cta_label": "⬆️ ارتقا", "cta_callback": "menu:upgrade"}


def _not_yet(user: User, title: str) -> dict[str, Any]:
    """What to say (and where to lead) instead, while the game itself would refuse the step: nobody is sent to a
    button that only answers «اول تالار ادغام رو بساز» or «آزمایشگاهت باید سطح 7 باشه» (owner 2026-12-24).
    `blocked` names what is missing: bot/handlers/lesson.py leads on when it changes."""
    hunt = {"point": (r"^hunt_go:", r"^hunt_next"), "cta_label": "🎯 شکار", "cta_callback": "menu:hunt"}
    if title.startswith("کایجو سطح"):
        from game.creature import total_capsules

        if total_capsules(user):
            return {}
        if title != "کایجو سطح ۲" and title != "کایجو سطح ۳":   # days of play, not a lesson: no arrow from hunt to hunt
            return {**hunt, "blocked": "free:food", "toast": "آزاد بازی کن؛ تجربه خودش جمع می‌شه",
                    "how": ["عجله‌ای نیست؛ از اینجا آزاد بازی کن. شکار، آرنا و جعبه‌ها هم تجربه می‌دن هم غذا.",
                            "به سطحش که رسید، جایزه‌ت همون‌جا آماده می‌شه."]}
        return {**hunt, "blocked": "food", "toast": "شکار هم به کایجوت تجربه می‌ده",
                "how": ["الان غذا نداری؛ شکار کن، هر شکار هم به کایجوت تجربه می‌ده.",
                        "هر وقت غذا گیرت اومد، از «ارتقا» بهش بده."]}
    if title in _TOWER:
        return _guardian_ahead(user)
    if title not in _NEEDS_BUILDING:
        return {}
    from game import lab
    from game.buildings import building_level, main_hall_level, unlock_level_for

    kind, level = _NEEDS_BUILDING[title]
    have, hall = building_level(user, kind), main_hall_level(user)
    if have >= level:
        return _no_free_pair(user) if title == NEEDS_PAIR else {}
    if kind != constants.MAIN_BUILDING and hall < max(level, unlock_level_for(kind)):
        kind, level, have = constants.MAIN_BUILDING, max(level, unlock_level_for(kind)), hall
    name, target = constants.BUILDING_LABELS[kind].split(" ", 1)[-1], have + 1
    need, now = constants.building_lab_req(kind, target), lab.lab_level(user)
    if now < need:
        return {
            **hunt, "blocked": f"lab:{need}", "toast": f"سطح آزمایشگاه: {now} از {need}",
            "desc": f"برای این قدم «{name}» سطح {level} لازمه و سطح {target} اون آزمایشگاه سطح {need} می‌خواد (الان سطح {now}).",
            "how": [f"عجله‌ای نیست؛ از اینجا آزاد بازی کن. هر کاری توی بازی سطح آزمایشگاهت رو بالا می‌بره. به سطح {need} که رسیدی، "
                    "از «قدم بعدی» توی منوی اصلی ادامه بده."],
        }
    if title == "تالار مِهر سطح ۳":
        return {}
    return {
        "blocked": f"build:{kind}", "toast": f"«{name}» رو بزن",
        "desc": f"این قدم «{name}» سطح {level} لازم داره" + (f" (الان سطح {have})." if have else "؛ هنوز نساختیش."),
        "how": [f"«{name}» رو بزن و " + ("ارتقاش بده." if have else "«شروع ساخت» رو انتخاب کن."),
                f"به سطح {level} که رسید، قدم اصلی همین‌جا باز می‌شه."],
        "point": (r"^bld_upgrade:", (r"^bld_pick:", f"{name} —")),
        "cta_label": "🏗 ساختمان‌ها", "cta_callback": "menu:buildings",
    }


def get_active_quest(user: User) -> dict[str, Any] | None:
    """Returns the current active story quest dictionary with live progress and claim state,
    or None if all story quests are completed."""
    step = getattr(user, "story_step", 0)
    if step >= len(STORY_QUESTS):
        return None
    q = STORY_QUESTS[step]
    cur, target, is_done = q["checker"](user)
    return {
        "id": q["id"],
        "chapter": q["chapter"],
        "chapter_name": q["chapter_name"],
        "title": q["title"],
        "desc": q["desc"],
        "cur": cur,
        "target": target,
        "is_done": is_done,
        "reward": q["reward"],
        "reward_text": format_reward_text(q["reward"]),
        "cta_label": q["cta_label"],
        "cta_callback": q["cta_callback"],
        "ch_step": q["ch_step"], "ch_total": q["ch_total"],   # inside its chapter: what the player is shown
        "step_num": step + 1,
        "total_steps": len(STORY_QUESTS),
        "guided": bot_guided_step(user),
        **({} if is_done else _not_yet(user, q["title"])),
    }


FEED_QUEST_TITLE = "اولین غذا"


def starter_food(user: User) -> bool:
    """«اولین غذا» asks for one feeding, and feeding needs food. The tutorial used to skip the
    steps before it without paying their food, so players reached it with none and could not
    move on (2026-10-22: 92 of 144 players on that step had no food at all). A player on that
    step with an empty pantry gets 3 small foods, once ever. Call it where the feed screen
    opens. Returns True when it gave the food."""
    step = getattr(user, "story_step", 0)
    if step >= len(STORY_QUESTS) or STORY_QUESTS[step]["title"] != FEED_QUEST_TITLE:
        return False
    from game.creature import add_capsules, capsule_counts
    from game.daily import record_action

    with transaction.atomic():
        locked = User.objects.select_for_update().get(id=user.id)
        if sum(capsule_counts(locked).values()) > 0 or _sum_action(locked, "story_food") > 0:
            return False
        add_capsules(locked, "small", 3)
        locked.save(update_fields=["xp_capsules"])
        record_action(locked, "story_food")
    user.xp_capsules = locked.xp_capsules
    return True


# ── the two kaijus of the first hunt (owner 2026-12-24: «بعد اتک و جایزه چندتا کایجو هدیه بدی، یکی معدن، یکی کاوش») ──
FIRST_HUNT_TITLE = "اولین شکار"
HELPER_COUNT = 2


def on_first_hunt(user: User) -> bool:
    """The player's current step is the first hunt. No query."""
    step = getattr(user, "story_step", 0)
    return step < len(STORY_QUESTS) and STORY_QUESTS[step]["title"] == FIRST_HUNT_TITLE


NEEDS_IDLE = ("اولین کارگر", "اولین اعزام")   # the steps that cannot be done without an idle kaiju
_SPARE_HELPERS = 3   # at most this many more, one at a time, for a player who used theirs up before such a step


def _new_helpers(user: User, count: int) -> list[Creature]:
    """Common level-1 kaijus of elements the player does not have; the first one fits today's first
    mission, so the first expedition also shows what a matching element is worth."""
    import random

    from game import dispatch

    have = set(Creature.objects.filter(owner=user).values_list("element", flat=True))
    elements = [e for e in constants.ELEMENTS if e not in have] or list(constants.ELEMENTS)
    random.shuffle(elements)
    wanted = dispatch.offers_for(user)[0]["element"]
    elements.sort(key=lambda e: e != wanted)
    return [Creature.objects.create(owner=user, name=constants.random_species_name(e), element=e, is_active=False)
            for e in (elements * count)[:count]]


def rescue_helpers(user: User) -> list[Creature]:
    """The kaijus freed by winning the first hunt; once per player, [] afterwards."""
    from bio_lab.models import DailyActionLog

    with transaction.atomic():
        User.objects.select_for_update().get(id=user.id)
        _, first = DailyActionLog.objects.get_or_create(user=user, action="story_helpers", day="once", defaults={"count": 1})
        return _new_helpers(user, HELPER_COUNT) if first else []


def ensure_helper(user: User) -> list[Creature]:
    """Nobody may get stuck on a step that needs an idle kaiju (players who started before the gift, or
    fed theirs to another one). Call it where such a screen opens; no query on any other step."""
    step = getattr(user, "story_step", 0)
    if step >= len(STORY_QUESTS) or STORY_QUESTS[step]["title"] not in NEEDS_IDLE:
        return []
    from game.daily import record_action
    from game.workers import free_creatures

    with transaction.atomic():
        locked = User.objects.select_for_update().get(id=user.id)
        quest = STORY_QUESTS[step]
        if locked.story_step != step or quest["checker"](locked)[2] or free_creatures(locked):
            return []
        given = rescue_helpers(locked)
        if given:
            return given
        if _sum_action(locked, "story_helper_spare") >= _SPARE_HELPERS:
            return []
        record_action(locked, "story_helper_spare")
        return _new_helpers(locked, 1)


# ── the other things a step may ask for and a player may not have (owner 2026-12-24: «تجهیز نمیدی و بعد میگی مجهز کن») ──
NEEDS_GEAR = {"اولین تجهیزات": 1, "دو تجهیزات پوشیده": 2, "اولین آهنگری": 1}   # step → slots that must have an item
_GEAR_ORDER = ("weapon", "armor", "rune", "offhand")
_SPARE_GEAR = 4      # in a player's whole life: whoever melts the gift may still get past the steps
NEEDS_PAIR = "اولین ادغام"


def _step_title(user: User) -> str:
    step = getattr(user, "story_step", 0)
    return STORY_QUESTS[step]["title"] if step < len(STORY_QUESTS) else ""


def ensure_gear(user: User) -> list:
    """The common items an equipment step needs and the player lacks, one per empty slot; [] on any other
    step (no query there)."""
    need = NEEDS_GEAR.get(_step_title(user), 0)
    if not need:
        return []
    import random

    from bio_lab.models import Equipment
    from game.daily import record_action

    with transaction.atomic():
        locked = User.objects.select_for_update().get(id=user.id)
        if locked.story_step != user.story_step or STORY_QUESTS[locked.story_step]["checker"](locked)[2]:
            return []
        have = set(Equipment.objects.filter(owner=locked).order_by().values_list("slot", flat=True).distinct())
        left = _SPARE_GEAR - _sum_action(locked, "story_gear")
        given = []
        for slot in [x for x in _GEAR_ORDER if x not in have][:max(0, min(need - len(have), left))]:
            name = random.choice(constants.EQUIPMENT_TEMPLATES[slot])
            given.append(Equipment.objects.create(owner=locked, slot=slot, template_key=name, name=name, rarity="common"))
            record_action(locked, "story_gear")
        return given


def gear_slots(user: User) -> list[str]:
    """The slots an equipment step is about: something for them in the bag, nothing on the active kaiju."""
    if not NEEDS_GEAR.get(_step_title(user)):
        return []
    from bio_lab.models import Equipment

    rows = list(Equipment.objects.filter(owner=user).values_list("slot", "equipped_on__is_active").distinct())
    worn = {slot for slot, active in rows if active}
    return [s for s in _GEAR_ORDER if any(slot == s for slot, _ in rows) and s not in worn]


def ensure_pair(user: User) -> list[Creature]:
    """«اولین ادغام» needs two kaijus of the same name, rarity and star: a twin for the plainest one, once."""
    if _step_title(user) != NEEDS_PAIR:
        return []
    from django.db.models import Count

    from bio_lab.models import DailyActionLog

    with transaction.atomic():
        locked = User.objects.select_for_update().get(id=user.id)
        from game.workers import busy_creature_ids

        # one that is away on a mission or at work cannot be fused: neither a pair with it nor its twin is of use now
        mine = Creature.objects.filter(owner=locked, star_level=1).exclude(id__in=busy_creature_ids(locked))
        if (locked.story_step != user.story_step or STORY_QUESTS[locked.story_step]["checker"](locked)[2]
                or mine.order_by().values("name", "rarity").annotate(n=Count("id")).filter(n__gte=2).exists()):
            return []
        base = mine.filter(rarity="common", is_active=False).order_by("level", "id").first()
        _, first = DailyActionLog.objects.get_or_create(user=locked, action="story_pair", day="once", defaults={"count": 1})
        if not first:
            return []
        if base is None:
            element = random_element()
            base = Creature.objects.create(owner=locked, name=constants.random_species_name(element), element=element, is_active=False)
            return [base, Creature.objects.create(owner=locked, name=base.name, element=base.element, is_active=False)]
        return [Creature.objects.create(owner=locked, name=base.name, element=base.element, is_active=False)]


def random_element() -> str:
    import random

    return random.choice(list(constants.ELEMENTS))


def ensure_ready(user: User) -> dict[str, list]:
    """Whatever the current step needs and the player lacks: {"helpers": kaijus, "gear": items}. No step may
    ask for something the player has no way to have."""
    return {"helpers": ensure_helper(user) + ensure_pair(user), "gear": ensure_gear(user)}


def log_steps(user: User, *steps: int) -> None:
    from bio_lab.models import StoryStep

    StoryStep.objects.bulk_create([StoryStep(user=user, step=s) for s in steps], ignore_conflicts=True)


PAID_KEY = "paid:"   # + a step's title, in User.coach_seen: done and paid before the order changed (migration 0195)


def _skip_paid(user: User) -> None:
    """Pass over the steps this player had already done in the old order. The caller saves."""
    seen = list(user.coach_seen or [])
    while user.story_step < len(STORY_QUESTS) and PAID_KEY + STORY_QUESTS[user.story_step]["title"] in seen:
        seen.remove(PAID_KEY + STORY_QUESTS[user.story_step]["title"])
        user.story_step += 1
    user.coach_seen = seen


HALL_TITLE = "تالار مِهر سطح ۳"


def hall_tip(user: User) -> int | None:
    """The main hall's id while it could already go to level 3: the step that asks for it comes later, but it takes
    5 seconds and opens the forge, so there is no reason to wait (chapters 2 and 3)."""
    from bio_lab.models import Building
    from game import lab
    from game.buildings import active_upgrade_count, builder_slots

    hall_step = next(q["id"] for q in STORY_QUESTS if q["title"] == HALL_TITLE)
    if not (lessons_open_step() <= user.story_step < hall_step) or lab.lab_level(user) < constants.building_lab_req(constants.MAIN_BUILDING, 3):
        return None
    hall = Building.objects.filter(owner=user, building_type=constants.MAIN_BUILDING, level=2).first()
    if hall is None or active_upgrade_count(user) >= builder_slots(user):
        return None
    from game.buildings import upgrade_cost_and_minutes

    return hall.id if user.coins >= upgrade_cost_and_minutes(hall)[0] else None


def lessons_open_step() -> int:
    """The first step of chapter 2: before it nothing may distract from the first lessons."""
    return next(q["id"] for q in STORY_QUESTS if q["chapter"] == 2)


def claim_active_quest(user: User) -> dict[str, Any]:
    """Claims the reward of the active story quest and advances story_step."""
    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        quest = get_active_quest(user)
        if not quest:
            return {"success": False, "msg": "همه مأموریت‌های داستانی تکمیل شدند!"}
        if not quest["is_done"]:
            return {"success": False, "msg": "هنوز شرایط این مأموریت کامل نشده است."}

        reward = quest["reward"]
        if reward.get("coins"):
            user.coins += reward["coins"]
        if reward.get("dna"):
            user.dna_fragments += reward["dna"]
        if reward.get("diamonds"):
            user.diamonds += reward["diamonds"]
        if reward.get("biocrate_tickets"):
            user.biocrate_tickets += reward["biocrate_tickets"]
        if reward.get("speedup"):
            from game.buildings import grant_speedup_card
            grant_speedup_card(user, reward["speedup"], count=1)
        if reward.get("food"):
            from game.creature import add_capsules
            add_capsules(user, *reward["food"])   # saved by user.save() below

        before = user.story_step
        user.story_step += 1
        _skip_paid(user)
        user.save()
        log_steps(user, *range(before + 1, user.story_step + 1))
        # hatched in the Mini App: the bot's scripted first fight, which frees them there, never happened
        quest["helpers"] = rescue_helpers(user) if quest["title"] == FIRST_HUNT_TITLE else []
        ready = ensure_ready(user)   # what the NEXT step needs
        quest["helpers"] += ready["helpers"]
        quest["gear"] = ready["gear"]

        next_q = get_active_quest(user)
        return {
            "success": True,
            "claimed_quest": quest,
            "reward_text": quest["reward_text"],
            "next_quest": next_q,
        }

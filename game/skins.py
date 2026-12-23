"""Account unlocks, individual cosmetic selection. No combat modifiers."""
from django.utils import timezone
from django.db import transaction
from django.db.models import F

from bio_lab.models import Creature, SkinAlbum, SkinUnlock, User
from game.creature import GameError
from game.constants import SPECIES, STAR_MAX, creature_max_level, part_upgrade_cap
from game.media import SPECIES_TO_SLUG

DAILY = 5
CHEST_LEVEL = 20   # the daily shard chest opens long before a skin can be worn (owner, 2026-12-21)
REWARD = 30
CRAFT_COSTS = {"shadow": 80, "cyber": 120, "undead": 120, "divine": 200, "cosmic": 300}


def craft_cost(key):
    return CRAFT_COSTS.get(key.rsplit("_", 1)[-1], 0)


# Owner, 2026-12-21: these are rare too. The usual way is the capsule an active player earns every few
# days (game/skin_capsule.py); buying one outright costs real diamonds, 1,000 to 2,500. The free one is
# for a finished kaiju only: last level and every part at its cap (`free_state`).
THEMES = {
    "royal": ("تاج پارس", 0),
    "shadow": ("شکارچی ماه", 1000),
    "cyber": ("نبض نئون", 1400),
    "undead": ("نگهبان دخمه", 1400),
    "divine": ("فرمانروای سپیده", 1900),
    "cosmic": ("بلعندهٔ ستارگان", 2500),
}


EXCLUSIVES = {
    "simurgh": "پرِ کاشی‌گون",
    "azhdahak": "نخ‌های مرگ",
    "azargashasp": "معبد افرا",
    "zahhak": "فرعون دو مار",
    "farnbagh": "یالِ شفق",
    "apam_napat": "بلعندهٔ ماه سیاه",
    "anahita": "تاجِ نیلوفر",
    "tishtrya": "سوارِ شفق",
    "karkas_darya": "قطار درنده",
    "mahivar": "فانوس شب",
    "karkadann": "متهٔ آتشفشان",
    "alborzkuh": "لنگرهای مغاک",
    "spandarmad": "باغِ انار",
    "gav_barmayeh": "جشن هزار فانوس",
    "sang_div": "زندانبانِ بنفش",
    "bahram": "داور شش‌بال",
    "vayu": "گردبادِ بلور",
    "homa": "شکوفهٔ جاودان",
    "rakhsh": "تاخت مردگان",
    "shahbaz": "تیغِ آسمان",
    "zebarjad": "زمردِ ژرفاب",
    "yashmtan": "غرشِ سفالین",
    "boloorzad": "هزارپَرِ آینه",
    "derakhshandeh": "شاخسارِ خزان",
    "almasgoon": "سلطانِ سکوت",
    "akhgarzad": "پروانهٔ یخبندان",
    "shahabshekan": "شمشیرزن افق رویداد",
    "tondarmehr": "طبلِ توفان",
    "azarakhshtan": "ببرِ مرکّب",
    "sholehsay": "پرواز کاغذی",
}


def collection(slug):
    prefix = "az" if slug == "azargashasp" else slug
    catalog = {f"{prefix}_{theme}": spec for theme, spec in THEMES.items()}
    if slug in EXCLUSIVES:
        catalog[f"{slug}_exclusive"] = (EXCLUSIVES[slug], 0)
    return catalog


def base_keys(catalog):
    return {key for key in catalog if not key.endswith("_exclusive")}


NAMES = {SPECIES_TO_SLUG[name]: name for name in SPECIES}
CATALOGS = {slug: collection(slug) for slug in NAMES}


def species(c):
    name = getattr(c, "name", "")
    return SPECIES_TO_SLUG.get(name, name) if name in SPECIES or name in NAMES else None


def unlock_level(c):
    return min(81, creature_max_level(getattr(c, "rarity", "mythic"), STAR_MAX))


def chest_level(c):
    return min(CHEST_LEVEL, unlock_level(c))


def slug_of(key):
    """The species a skin belongs to, or ""."""
    return next((slug for slug, catalog in CATALOGS.items() if key in catalog), "")


def best_of_each(user) -> dict:
    """{slug: the player's best kaiju of that species}, the active one first."""
    out = {}
    for c in Creature.objects.filter(owner=user).order_by("-is_active", "-star_level", "-level", "id").iterator(500):
        slug = species(c)
        if slug and slug not in out:
            out[slug] = c
            if len(out) == len(CATALOGS):
                break
    return out


def is_exclusive(key):
    return key.endswith("_exclusive")


def wear_level(c, key):
    """An exclusive is paid for: any level may wear it."""
    return 1 if is_exclusive(key) else unlock_level(c)


PART_NAMES = {"fangs": "نیش", "wings": "بال‌ها", "armor": "زره", "poison": "غدد سمی"}


def free_state(c) -> dict:
    """How far this kaiju is from the free skin: 5★, the last level of its rarity, every part at its cap."""
    cap = part_upgrade_cap(c.rarity, STAR_MAX, c.element)
    rows = [("ستاره", c.star_level, STAR_MAX), ("سطح هیولا", c.level, creature_max_level(c.rarity, STAR_MAX)),
            *((name, getattr(c, f"{part}_lvl"), cap) for part, name in PART_NAMES.items())]
    return {"ready": all(have >= need for _n, have, need in rows),
            "rows": [{"name": n, "have": min(have, need), "need": need} for n, have, need in rows]}


def claimed(album, slug):
    return slug in album.claimed_species or (slug == "azargashasp" and album.rewarded)


def active(c):
    key = getattr(c, "skin_key", "")
    if key and key in CATALOGS.get(species(c), {}) and c.level >= wear_level(c, key) and c.skin_owner_id == c.owner_id:
        return key
    return ""


def pass_exclusives():
    """The one the running monthly pass gives (none for the old seasons)."""
    from game import battlepass

    season = battlepass.season_key()
    return {battlepass.season_skin(season)} if battlepass.is_timed(season) else set()


def public_exclusives():
    """Exclusives anyone may look at: those on sale so far, and the passes' up to this month."""
    from game import battlepass, skin_sales

    return {*skin_sales.state()["released"], *battlepass.pass_months()}


def public(key, owned=()) -> bool:
    """May this player see the skin? Exclusives stay a surprise until their week."""
    return not is_exclusive(key) or key in owned or key in public_exclusives()


def wardrobe(user, c, slug=""):
    """Everything the fitting room shows. `c` may be None (a species the player does not have yet: its
    exclusive can be looked at and bought), then `slug` names it."""
    from bio_lab.repository import creature_name
    from telgame_site.mini.core import asset_img
    from game import skin_card
    slug = species(c) or slug
    if not slug:
        raise GameError("برای این هیولا اسکینی پیدا نشد.")
    catalog = CATALOGS[slug]
    from game import battlepass, skin_capsule, skin_sales
    months = battlepass.pass_months()
    fights = min(skin_capsule.DAY_FIGHTS, skin_capsule.fights_today(user))
    serials = dict(SkinUnlock.objects.filter(user=user, key__in=catalog).values_list("key", "serial"))
    owned = set(serials)
    album = SkinAlbum.objects.filter(user=user).first() or SkinAlbum()
    shown, sale, monthly = public_exclusives(), skin_sales.state(), pass_exclusives()
    copies = SkinUnlock.objects.filter(key=skin_sales.key_of(slug), serial__isnull=False).count()
    level = c.level if c else 0

    def item(k, name, price):
        if is_exclusive(k) and k not in owned and k not in shown:   # a surprise until its week: no name, key or picture
            return dict(key="hidden", name="به‌زودی", price=0, craft=0, owned=False, exclusive=True, serial=0, sale=None, img=None, hidden=True)
        return dict(key=k, name=name, price=price, craft=craft_cost(k), owned=k in owned, exclusive=is_exclusive(k), serial=serials.get(k) or 0, sold=copies if is_exclusive(k) else 0,
                    sale=skin_sales.offer(k, sale) if is_exclusive(k) and k not in owned else None, monthly=k in monthly, month=months.get(k, ""),
                    img=asset_img(f"kaijus/{k}.jpg"))

    return dict(id=c.id if c else 0, slug=slug, name=creature_name(c, mark=False) if c else NAMES[slug], level=level, base=asset_img(skin_card.base_path(slug, c)),
                species=NAMES[slug], minimum=unlock_level(c), chest_level=chest_level(c), chest_open=level >= chest_level(c), shards=album.shards, daily=DAILY, reward=REWARD,
                available=album.chest_day != timezone.localdate(), fights=fights, fights_need=skin_capsule.DAY_FIGHTS, rewarded=claimed(album, slug),
                complete=owned.issuperset(base_keys(catalog)), current=active(c) if c else "", unlocked=level >= unlock_level(c), balance=user.diamonds, free=free_state(c) if c else {"ready": False, "rows": []},
                items=[item(k, name, price) for k, (name, price) in catalog.items()])


@transaction.atomic
def change(user, cid, data):
    action, key = data.get("action"), data.get("key")
    if action not in ("buy", "equip", "reset", "craft", "chest", "reward"):
        raise GameError("انتخاب نامعتبره.")
    list(User.objects.select_for_update().filter(pk=user.pk))   # one change at a time per player
    c = Creature.objects.select_for_update().filter(pk=cid, owner=user).first()
    if not c or not species(c):
        raise GameError("هیولای مناسب پیدا نشد.")
    slug = species(c)
    catalog = CATALOGS[slug]
    paid_only = isinstance(key, str) and is_exclusive(key)
    need = chest_level(c) if action == "chest" else 1 if paid_only and action == "equip" else unlock_level(c)
    if action != "reset" and c.level < need:
        raise GameError(f"از سطح {need} باز می‌شه.")
    if action in ("chest", "reward", "craft"):
        album, _ = SkinAlbum.objects.select_for_update().get_or_create(user=user)
        if action == "chest":
            today = timezone.localdate()
            if album.chest_day == today:
                raise GameError("صندوق امروز رو گرفتی.")
            from game.skin_capsule import DAY_FIGHTS, fights_today
            if (fights := fights_today(user)) < DAY_FIGHTS:   # owner, 2026-12-21: for playing, not for a tap
                raise GameError(f"صندوق بعد از {DAY_FIGHTS} شکار یا نبرد آرنا توی همون روز باز می‌شه. امروز: {fights} از {DAY_FIGHTS}.")
            album.chest_day = today
            album.shards += DAILY
            album.save(update_fields=["chest_day", "shards"])
        elif action == "reward":
            required = base_keys(catalog)
            count = SkinUnlock.objects.filter(user=user, key__in=required).count()
            if claimed(album, slug) or count != len(required):
                raise GameError("جایزهٔ مجموعه در دسترس نیست.")
            album.claimed_species.append(slug)
            album.save(update_fields=["claimed_species"])
            User.objects.filter(pk=user.pk).update(diamonds=F("diamonds") + REWARD)
    if action == "reset":
        key = ""
    elif action not in ("chest", "reward"):
        if not isinstance(key, str) or key not in catalog:
            raise GameError("این اسکین برای این گونه نیست.")
        if paid_only and action != "equip":
            raise GameError("اسکین انحصاری فقط از گالری اسکین‌ها خریده می‌شه.")
        owned = SkinUnlock.objects.filter(user=user, key=key).exists()
        if action == "equip" and not owned:
            raise GameError("اول اسکین رو بگیر.")
        if action == "craft":
            cost = craft_cost(key)
            if owned or not cost or album.shards < cost or data.get("cost") != cost:
                raise GameError("تعداد تکه‌ها یا وضعیت اسکین رو بررسی کن.")
            album.shards -= cost
            album.save(update_fields=["shards"])
            SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=key, paid=0, spent_shards=cost)
        elif not owned:
            price = catalog[key][1]
            if not price and not (free := free_state(c))["ready"]:
                short = "، ".join(f"{r['name']} {r['have']} از {r['need']}" for r in free["rows"] if r["have"] < r["need"])
                raise GameError(f"اسکین رایگان فقط برای هیولای کامله (سطح آخر و همه‌ی عضوها مکس). هنوز مونده: {short}.")
            if data.get("price") != price:
                raise GameError("قیمت رو دوباره بررسی کن.")
            if not User.objects.filter(pk=user.pk, diamonds__gte=price).update(diamonds=F("diamonds")-price):
                raise GameError("الماس کافی نداری.")
            SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=key, paid=price)
    if action not in ("reward", "chest"):
        c.skin_key = key
        c.skin_owner_id = user.pk if key else None
        c.skin_serial = (SkinUnlock.objects.filter(user=user, key=key).values_list("serial", flat=True).first() or 0) if key else 0
        c.save(update_fields=["skin_key", "skin_owner_id", "skin_serial"])
    user.refresh_from_db(fields=["diamonds"])
    return wardrobe(user, c)

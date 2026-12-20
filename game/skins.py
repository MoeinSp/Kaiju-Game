"""Account unlocks, individual cosmetic selection. No combat modifiers."""
from django.utils import timezone
from django.db import transaction
from django.db.models import F

from bio_lab.models import Creature, SkinAlbum, SkinUnlock, User
from game.creature import GameError

DAILY = 5
REWARD = 30
CRAFT = 50
CATALOG = {
    "az_royal": ("تاج پارس", 0),
    "az_shadow": ("شکارچی ماه", 80),
    "az_cyber": ("نبض نئون", 100),
    "az_undead": ("نگهبان دخمه", 100),
    "az_divine": ("فرمانروای سپیده", 150),
    "az_cosmic": ("بلعندهٔ ستارگان", 200),
}


def supported(c):
    return getattr(c, "name", "") in ("آذرگشسب", "azargashasp")


def active(c):
    key = getattr(c, "skin_key", "")
    if key in CATALOG and supported(c) and c.level >= 81 and c.skin_owner_id == c.owner_id:
        return key
    return ""


def wardrobe(user, c):
    from telgame_site.mini.core import asset_img
    if not supported(c):
        raise GameError("فعلاً فقط آذرگشسب اسکین داره.")
    owned = set(SkinUnlock.objects.filter(user=user).values_list("key", flat=True))
    album = SkinAlbum.objects.filter(user=user).first() or SkinAlbum()
    return dict(shards=album.shards, daily=DAILY, craft=CRAFT, reward=REWARD,
                available=album.chest_day != timezone.localdate(), rewarded=album.rewarded,
                complete=owned.issuperset(CATALOG), current=active(c), unlocked=c.level >= 81, balance=user.diamonds,
                items=[dict(key=k, name=name, price=price, owned=k in owned,
                            img=asset_img(f"kaijus/{k}.jpg"))
                       for k, (name, price) in CATALOG.items()])


@transaction.atomic
def change(user, cid, data):
    action, key = data.get("action"), data.get("key")
    if action not in ("buy", "equip", "gift", "reset", "craft", "chest", "reward"):
        raise GameError("انتخاب نامعتبره.")
    target = data.get("target") if action == "gift" else user.pk
    if type(target) is not int or not 0 < target < 2**63 or (action == "gift" and target == user.pk):
        raise GameError("شناسهٔ گیرنده معتبر نیست.")
    accounts = {u.pk: u for u in User.objects.select_for_update().filter(
        pk__in=[user.pk, target]).order_by("pk")}
    if target not in accounts:
        raise GameError("بازیکن پیدا نشد.")
    c = Creature.objects.select_for_update().filter(pk=cid, owner=user).first()
    if not c or not supported(c):
        raise GameError("هیولای مناسب پیدا نشد.")
    if action != "reset" and c.level < 81:
        raise GameError("از سطح ۸۱ باز می‌شه.")
    if action in ("chest", "reward", "craft"):
        album, _ = SkinAlbum.objects.select_for_update().get_or_create(user=user)
        if action == "chest":
            today = timezone.localdate()
            if album.chest_day == today:
                raise GameError("صندوق امروز رو گرفتی.")
            album.chest_day = today
            album.shards += DAILY
            album.save(update_fields=["chest_day", "shards"])
        elif action == "reward":
            count = SkinUnlock.objects.filter(user=user, key__in=CATALOG).count()
            if album.rewarded or count != len(CATALOG):
                raise GameError("جایزهٔ مجموعه در دسترس نیست.")
            album.rewarded = True
            album.save(update_fields=["rewarded"])
            User.objects.filter(pk=user.pk).update(diamonds=F("diamonds") + REWARD)
    if action == "reset":
        key = ""
    elif action not in ("chest", "reward"):
        if not isinstance(key, str) or key not in CATALOG or c.level < 81:
            raise GameError("اسکین از سطح ۸۱ آذرگشسب باز می‌شه.")
        owned = SkinUnlock.objects.filter(user_id=target, key=key).exists()
        if action == "equip" and not owned:
            raise GameError("اول اسکین رو بگیر.")
        if action == "gift" and owned:
            raise GameError("گیرنده این اسکین رو داره.")
        if action == "craft":
            if owned or not CATALOG[key][1] or album.shards < CRAFT or data.get("cost") != CRAFT:
                raise GameError("تعداد تکه‌ها یا وضعیت اسکین رو بررسی کن.")
            album.shards -= CRAFT
            album.save(update_fields=["shards"])
            SkinUnlock.objects.create(user=user, buyer_id=user.pk, key=key, paid=0, spent_shards=CRAFT)
        elif not owned:
            price = CATALOG[key][1]
            if data.get("price") != price or (action == "gift" and not price):
                raise GameError("قیمت رو دوباره بررسی کن.")
            if not User.objects.filter(pk=user.pk, diamonds__gte=price).update(diamonds=F("diamonds")-price):
                raise GameError("الماس کافی نداری.")
            SkinUnlock.objects.create(user_id=target, buyer_id=user.pk, key=key, paid=price)
    if action not in ("gift", "reward", "chest"):
        c.skin_key = key
        c.skin_owner_id = user.pk if key else None
        c.save(update_fields=["skin_key", "skin_owner_id"])
    user.refresh_from_db(fields=["diamonds"])
    return wardrobe(user, c)

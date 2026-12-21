"""«گالری اسکین‌ها»: the capsule (game/skin_capsule.py), the exclusives on sale (game/skin_sales.py)
and the player's collection."""
from bio_lab.models import Creature, SkinAlbum, SkinUnlock, User
from game import skin_capsule, skin_sales, skins
from telgame_site.mini.core import GameError, asset_img, clean, creature_img, endpoint, need_int, need_str


def _art(key):
    return asset_img(f"kaijus/{key}.jpg")


def _best(user) -> dict[str, Creature]:
    """The player's best kaiju of every species."""
    out: dict[str, Creature] = {}
    for c in Creature.objects.filter(owner=user).order_by("-is_active", "-star_level", "-level", "id").iterator(500):
        slug = skins.species(c)
        if slug and slug not in out:
            out[slug] = c
            if len(out) == len(skins.CATALOGS):
                break
    return out


def _exclusive(user, key, st, mine, best, sold) -> dict:
    slug = skin_sales.slug_of(key)
    c = best.get(slug)
    return {"key": key, "slug": slug, "name": skins.EXCLUSIVES[slug], "species": skins.NAMES[slug], "img": _art(key),
            "owned": key in mine, "serial": mine.get(key) or 0, "sold": sold.get(key, 0), "kaiju": c.id if c else 0,
            "worn": bool(c and skins.active(c) == key), **skin_sales.offer(user, key, st)}


def _state(user) -> dict:
    from game import botconfig

    botconfig.refresh_cache()
    st, best, sold = skin_sales.state(), _best(user), skin_sales.sold()
    mine = dict(SkinUnlock.objects.filter(user=user).values_list("key", "serial"))
    keys = st["released"] + [k for k in mine if skins.is_exclusive(k) and k not in st["released"]]
    album = SkinAlbum.objects.filter(user=user).first()
    collection = []
    for slug, c in best.items():
        catalog = skins.CATALOGS[slug]
        collection.append({"id": c.id, "species": skins.NAMES[slug], "level": c.level, "need": skins.unlock_level(c),
                           "img": creature_img(c), "owned": sum(k in mine for k in catalog), "total": len(catalog),
                           "current": skins.active(c)})
    collection.sort(key=lambda r: (-r["owned"], r["level"] < r["need"], -r["level"]))
    return {"capsule": skin_capsule.progress(user), "odds": skin_capsule.odds(user), "shards": album.shards if album else 0,
            "sale": {"on": st["on"], "next_in": st["next_in"], "count": len(st["released"]), "total": len(skin_sales.ORDER),
                     "ready": bool(botconfig.get_buy_card()[0]) or botconfig.zibal_ready()},
            "exclusives": [_exclusive(user, k, st, mine, best, sold) for k in keys], "collection": collection}


@endpoint()
def gallery(request, user):
    return _state(user)


@endpoint("POST")
def capsule(request, user, data):
    got = skin_capsule.open_capsule(user)
    key = got.get("key")
    out = {"shards": got.get("shards", 0)}
    if key:
        slug = next(s for s, catalog in skins.CATALOGS.items() if key in catalog)
        c = _best(user)[slug]
        out["skin"] = {"key": key, "theme": got["theme"], "name": skins.CATALOGS[slug][key][0], "species": skins.NAMES[slug],
                       "img": _art(key), "kaiju": c.id, "need": skins.unlock_level(c), "can_wear": c.level >= skins.unlock_level(c)}
    return {**out, "state": _state(user)}


@endpoint("POST")
def wear(request, user, data):
    """Put an owned skin on, or take it off with an empty key."""
    key = data.get("key") or ""
    skins.change(user, need_int(data, "id", 1), {"action": "equip" if key else "reset", "key": key})
    return _state(User.objects.get(pk=user.pk))


@endpoint()
def giftee(request, user):
    """Who the numeric id is, before paying for a gift."""
    other = User.objects.filter(pk=need_int(request.GET, "id", 1)).first()
    if other is None or other.pk == user.pk:
        raise GameError("بازیکنی با این شناسه پیدا نشد.")
    return {"id": other.pk, "name": clean(other.lab_name or other.first_name or str(other.pk)),
            "has": SkinUnlock.objects.filter(user=other, key=need_str(request.GET, "key")).exists()}


@endpoint("POST")
def buy(request, user, data):
    """Order an exclusive (optionally for a friend) → the store's pay sheet."""
    from game import botconfig, purchase
    from telgame_site.mini.api.shop import _pay_info

    botconfig.refresh_cache()
    card, _holder = botconfig.get_buy_card()
    if not card and not botconfig.zibal_ready():
        raise GameError("پرداخت فعلاً فعال نیست — کارت یا درگاه بانکی ثبت نشده.")
    gift_to = None
    if data.get("target"):
        gift_to = User.objects.filter(pk=need_int(data, "target", 1)).first()
        if gift_to is None:
            raise GameError("بازیکنی با این شناسه پیدا نشد.")
    req = skin_sales.order(user, need_str(data, "key"), gift_to)
    if card:
        purchase.deliver_receipt_card(user.id, req)
    return _pay_info(req, user)


def hub_badges(user) -> dict:
    return {"skins": skin_capsule.progress(user)["ready"]}


routes = [("", gallery), ("capsule/", capsule), ("wear/", wear), ("giftee/", giftee), ("buy/", buy)]

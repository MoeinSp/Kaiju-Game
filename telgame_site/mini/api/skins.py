"""«گالری اسکین‌ها»: the capsule (game/skin_capsule.py), the exclusives on sale (game/skin_sales.py)
and the player's collection."""
import time

from django.db import transaction

from bio_lab.models import Creature, SkinAlbum, SkinUnlock, User
from game import skin_capsule, skin_card, skin_sales, skin_wheel, skins
from telgame_site.mini.core import GameError, asset_img, creature_img, endpoint, need_int, need_str


def _art(key):
    return asset_img(f"kaijus/{key}.jpg")


def _exclusive(key, st, mine, best, sold) -> dict:
    slug = skin_sales.slug_of(key)
    c = best.get(slug)
    return {"key": key, "slug": slug, "name": skins.EXCLUSIVES[slug], "species": skins.NAMES[slug], "img": _art(key),
            "owned": key in mine, "serial": mine.get(key) or 0, "sold": sold.get(key, 0), "kaiju": c.id if c else 0,
            "worn": bool(c and skins.active(c) == key), **skin_sales.offer(key, st)}


def _state(user) -> dict:
    from game import botconfig

    botconfig.refresh_cache()
    st, best, sold = skin_sales.state(), skins.best_of_each(user), skin_sales.sold()
    mine = dict(SkinUnlock.objects.filter(user=user).values_list("key", "serial"))
    keys = st["released"] + [k for k in mine if skins.is_exclusive(k) and k not in st["released"]]
    album = SkinAlbum.objects.filter(user=user).first()
    # the album: a page for every kaiju the player has, a sticker for every skin
    collection, shown = [], skins.public_exclusives()
    for slug, c in best.items():
        catalog = skins.CATALOGS[slug]
        collection.append({"id": c.id, "species": skins.NAMES[slug], "level": c.level, "need": skins.unlock_level(c),
                           "img": creature_img(c), "owned": sum(k in mine for k in catalog), "total": len(catalog),
                           "current": skins.active(c), "items": [
                               {"key": k, "own": k in mine, "img": _art(k)} if k in mine or k in shown or not skins.is_exclusive(k) else {"key": "", "own": False}
                               for k in catalog]})
    collection.sort(key=lambda r: (-r["owned"], r["level"] < r["need"], -r["level"]))
    soon = [asset_img(skin_card.silhouette(k)) for k in skin_sales.coming(st)]
    going = [{"key": k, "name": skins.EXCLUSIVES[skin_sales.slug_of(k)], "img": _art(k)} for k in skin_wheel.started(user)]
    return {"spin_from": skin_wheel.PRICES[0], "going": going, "capsule": skin_capsule.progress(user), "odds": skin_capsule.odds(user), "shards": album.shards if album else 0,
            # a fixed moment, not «seconds left»: the same answer twice stays the same answer
            "sale": {"on": st["on"], "next_at": None if st["next_in"] is None else round((time.time() + st["next_in"]) / 60) * 60, "next_in": st["next_in"], "count": len(st["released"]), "total": len(skin_sales.ORDER),
                     "ready": bool(botconfig.get_buy_card()[0]) or botconfig.zibal_ready()},
            "exclusives": [_exclusive(k, st, mine, best, sold) for k in keys], "collection": collection, "soon": soon}


@endpoint()
def gallery(request, user):
    return _state(user)


@endpoint()
def room(request, user):
    """«اتاق پرو»: the wardrobe of one kaiju (`id`), or of the player's best one of the species a skin
    (`key`) belongs to. Without such a kaiju the skins can still be looked at."""
    key, cid = request.GET.get("key") or "", request.GET.get("id") or ""
    if cid.isdecimal() and int(cid):
        c = Creature.objects.filter(pk=int(cid), owner=user).first()
        if c is None:
            raise GameError("این هیولا مال تو نیست.")
        return skins.wardrobe(user, c)
    slug = skins.slug_of(key)
    if not slug:
        raise GameError("این اسکین پیدا نشد.")
    return skins.wardrobe(user, skins.best_of_each(user).get(slug), slug)


@endpoint("POST")
def share(request, user, data):
    """A message with this skin's card, prepared at Telegram: the app then lets the PLAYER pick a chat
    and send it (WebApp.shareMessage). `id` None = the app falls back to the bot's inline search."""
    from bot.handlers.skins_group import share_result
    from game import tg_notify

    key = need_str(data, "key")
    row = SkinUnlock.objects.filter(user=user, key=key).first()
    c = Creature.objects.filter(pk=need_int(data, "id", 1), owner=user).first()
    if row is None or c is None or key not in skins.CATALOGS.get(skins.species(c), {}):
        raise GameError("فقط اسکینی رو می‌تونی بفرستی که مال خودته.")
    result = share_result(user, c, key, row.serial or 0, False)
    made = result and tg_notify.call("savePreparedInlineMessage", {
        "user_id": user.id, "result": result.to_dict(), "allow_user_chats": True, "allow_group_chats": True, "allow_channel_chats": True})
    return {"id": made.get("id") if made else None, "query": f"اسکین {skins.CATALOGS[skins.species(c)][key][0]}"}


@endpoint("POST")
@transaction.atomic
def capsule(request, user, data):
    count = need_int(data, "count", 1, 2) if "count" in data else 1
    rewards, shards = [], 0
    best = skins.best_of_each(user)
    for _ in range(count):
        got = skin_capsule.open_capsule(user)
        shards += got.get("shards", 0)
        key = got.get("key")
        if key:
            slug = next(s for s, catalog in skins.CATALOGS.items() if key in catalog)
            c = best[slug]
            rewards.append({"key": key, "theme": got["theme"], "name": skins.CATALOGS[slug][key][0], "species": skins.NAMES[slug],
                            "img": _art(key), "kaiju": c.id, "need": skins.unlock_level(c), "can_wear": c.level >= skins.unlock_level(c)})
    out = {"skins": rewards, "shards": shards, "state": _state(user)}
    if rewards:
        out["skin"] = rewards[0]
    return out


@endpoint("POST")
def wear(request, user, data):
    """Put an owned skin on, or take it off with an empty key."""
    key = data.get("key") or ""
    skins.change(user, need_int(data, "id", 1), {"action": "equip" if key else "reset", "key": key})
    return _state(User.objects.get(pk=user.pk))


def _wheel(user, key) -> dict:
    from game import botconfig

    botconfig.refresh_cache()
    st = skin_wheel.state(user, key)
    row = SkinUnlock.objects.filter(user=user, key=key).first()
    return {**st, "img": _art(key), "serial": row.serial or 0 if row else 0,
            "ready": bool(botconfig.get_buy_card()[0]) or botconfig.zibal_ready()}


@endpoint()
def wheel(request, user):
    return _wheel(user, request.GET.get("key") or "")


@endpoint("POST")
def wheel_spin(request, user, data):
    key = need_str(data, "key")
    got = skin_wheel.spin(user, key, need_int(data, "n", 0, len(skin_wheel.PRICES)))
    if got["regular"]:
        k = got["regular"]
        got["regular"] = {"key": k, "name": skins.CATALOGS[skins.slug_of(k)][k][0], "species": skins.NAMES[skins.slug_of(k)], "img": _art(k)}
    return {**got, "state": _wheel(User.objects.get(pk=user.pk), key)}


@endpoint("POST")
def wheel_open(request, user, data):
    """Open the chests this wheel gave, right there."""
    import html

    from game import worldboss
    from telgame_site.mini.core import clean, creature_dict

    key = need_str(data, "key")
    got = skin_wheel.open_chests(user, key)
    return {"count": len(got), "coins": sum(r["coins"] for r in got), "dna": sum(r["dna"] for r in got), "diamonds": sum(r["diamonds"] for r in got),
            "lines": [html.unescape(clean(worldboss._chest_line(r))) for r in got],
            "creatures": [creature_dict(r["creature"]) for r in got if r.get("creature") is not None],
            "state": _wheel(User.objects.get(pk=user.pk), key)}


@endpoint("POST")
def wheel_charge(request, user, data):
    """Fill the wallet for the next spins → the store's pay sheet."""
    from game import botconfig, purchase
    from telgame_site.mini.api.shop import _pay_info

    botconfig.refresh_cache()
    card, _holder = botconfig.get_buy_card()
    if not card and not botconfig.zibal_ready():
        raise GameError("پرداخت فعلاً فعال نیست — کارت یا درگاه بانکی ثبت نشده.")
    req = skin_wheel.charge(user, need_str(data, "key"), need_int(data, "spins", 1, len(skin_wheel.PRICES)))
    if card:
        purchase.deliver_receipt_card(user.id, req)
    return _pay_info(req, user)


def hub_badges(user) -> dict:
    return {"skins": skin_capsule.progress(user)["ready"]}


routes = [("", gallery), ("room/", room), ("share/", share), ("capsule/", capsule), ("wear/", wear), ("wheel/", wheel), ("wheel/spin/", wheel_spin), ("wheel/charge/", wheel_charge), ("wheel/open/", wheel_open)]

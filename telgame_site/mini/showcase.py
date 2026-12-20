"""Mini-app presentation only. No writes or battle calculations."""
from game.media import get_creature_stage
from game.skins import active, species, NAMES
from .core import asset_img


def portrait(c, level=None):
    if not c:
        return None
    slug = species(c)
    if not slug:
        return None
    key = active(c) if level is None else ""
    stage = get_creature_stage(c.level if level is None else level)
    path = (asset_img(f"kaijus/{key}.jpg") if key else None) or (
        asset_img(f"kaijus/{slug}_star{c.star_level}.jpg") or
        asset_img(f"kaijus/{slug}_stage{stage}.jpg") or
        asset_img(f"kaijus/{slug}_base.jpg"))
    return {"name": NAMES[slug], "art": path}


def evolution(c, before, after):
    if not c or not before or not after or after <= before:
        return None
    a, b = get_creature_stage(before), get_creature_stage(after)
    if b <= a:
        return None
    first, last = portrait(c, before), portrait(c, after)
    if not first or not first["art"] or not last["art"]:
        return None
    return dict(name=last["name"], old=first["art"], new=last["art"],
                start=a, end=b, level=after, element=c.element)


def history_art(logs, defender):
    from bio_lab.models import Creature
    ids = {log.attacker_id for log in logs}
    attackers = {}
    for c in Creature.objects.filter(owner_id__in=ids, is_active=True).order_by("id"):
        if c.owner_id not in attackers:
            attackers[c.owner_id] = portrait(c)
    return portrait(defender), attackers


def star_evolution(child, before):
    slug = species(child)
    if not slug or child.star_level <= before:
        return None
    old = asset_img(f"kaijus/{slug}_star{before}.jpg")
    new = asset_img(f"kaijus/{slug}_star{child.star_level}.jpg")
    if old and new:
        return dict(name=NAMES[slug], old=old, new=new, start=before, end=child.star_level,
                    level=child.level, element=child.element, star=True)
    return None

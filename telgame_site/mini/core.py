"""Mini App — the shared back-end layer every feature module builds on.

The Mini App is a second FRONT END over the same game. A feature module in
`telgame_site/mini/api/` is a thin adapter: it calls the very functions the bot's handlers
call (game.hunt, game.arena, game.buildings, …) and turns their results into JSON. It never
re-implements a rule, a price or a reward — if the bot and the app could disagree about a
number, the module is wrong.

HOW TO WRITE A FEATURE MODULE  (one file: telgame_site/mini/api/<name>.py)

    from telgame_site.mini.core import endpoint, GameError

    @endpoint()                       # GET  — read-only
    def panel(request, user):
        return {"items": [...]}

    @endpoint("POST")                 # POST — changes game state
    def do_thing(request, user, data):          # `data` = the parsed JSON body (a dict)
        thing_id = need_int(data, "id")
        result = game.something.do(user, thing_id)   # raises GameError on a broken rule
        return {"result": ...}

    routes = [                         # mounted under /app/api/<name>/…
        ("", panel),                   # GET  /app/api/<name>/
        ("do/", do_thing),             # POST /app/api/<name>/do/
    ]

What `endpoint` does for you:
  * authenticates the player from Telegram's signed initData (header X-Tg-Init-Data); 401
    otherwise. `user` is a fresh bio_lab.models.User. Players without a creature get 404.
  * parses the JSON body for POST and passes it as `data`.
  * turns `GameError` into HTTP 400 `{"error": "<plain Persian text>", "code": ...}` with
    code "energy" for EnergyError and "gold" for InsufficientGoldError; everything else is a
    logged 500. So: just let game functions raise.
  * adds `"res": {...}` (the player's CURRENT gold / دی‌ان‌ای / diamonds / energy / cup, re-read
    from the database) to every successful response, so the app's top bar is always right
    without a second request.
  * sends the JSON compact and gzip-compressed (when it is big enough and the client
    accepts it) — nothing to do in the module.

Optional — a badge on your hub tile without a polling endpoint of your own: define

    def hub_badges(user) -> dict:      # {"<hub tile id>": number | "live"}; cheap queries only
        return {"chests": 2}

in your api module. It is merged into `badges` of /app/api/profile/me/ (see `hub_badges`),
which the app re-reads in the background anyway; a tile without its own `badge` function
shows `K.badges[<tile id>]`.

Rules for modules:
  * A view is plain synchronous Django code — call the ORM directly (unlike the bot, there
    is no event loop here). State-changing game functions already lock the rows they touch;
    call them the same way the bot's `*_sync` helpers do (copy their sequence: record_action
    → check_missions etc. — those side effects are part of the action).
  * Never trust an id from the client: always filter by `owner=user` / `user=user`.
  * Text from the game (GameError messages, labels with emoji or <tg-emoji>/<b> tags) must
    go through `clean()` before it is sent — the app renders plain text and draws its own
    icons; it shows NO emoji.
  * Images: use `creature_img(c)` / `equipment_img(e)` / `asset_img("features/x.jpg")`.
  * Serialise creatures with `creature_dict` so every screen shows the same fields.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import logging
import re
import sys
import time
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Exists, OuterRef
from django.http import HttpResponse

from bio_lab.models import Creature, Equipment, User
from config import BOT_TOKEN
from game import constants
from game.creature import GameError, InsufficientGoldError  # noqa: F401 — re-exported for modules
from game.energy import EnergyError
from telgame_site.miniapp_views import verify_init_data

logger = logging.getLogger(__name__)

MINI_DIR = Path(__file__).resolve().parent
STATIC_DIR = MINI_DIR / "static"

_TAG = re.compile(r"<[^>]+>")
# emoji + variation selectors + ZWJ: the app shows none (it has its own icon set)
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U0001F1E6-\U0001F1FF"
    "←-⇿⌀-⏿■-◿⤀-⥿〰〽㊗㊙️‍⃣]+"
)


def clean(text) -> str:
    """Game text → plain text for the app: HTML/<tg-emoji> tags and emoji removed, spaces
    tidied. Use it on GameError messages and on any label that comes from the game."""
    out = _EMOJI.sub("", _TAG.sub("", str(text or "")))
    out = re.sub(r"^[‏ ]+$", "", out, flags=re.M)   # a «6-2» divider line leaves only its RLM
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r" *\n *", "\n", out).strip(" \n·-—:|")
    return out


# ── request helpers ───────────────────────────────────────────────────────────
def need_int(data: dict, key: str, minimum: int | None = None, maximum: int | None = None) -> int:
    """A required integer from the POST body; raises GameError (→ 400) when missing/invalid."""
    try:
        value = int(data.get(key))
    except (TypeError, ValueError):
        raise GameError("درخواست ناقصه.")
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise GameError("مقدار نامعتبره.")
    return value


def need_str(data: dict, key: str, choices=None, max_len: int = 64) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value or len(value) > max_len or (choices is not None and value not in choices):
        raise GameError("درخواست ناقصه.")
    return value


def own_creature(user: User, creature_id: int) -> Creature:
    creature = Creature.objects.filter(id=creature_id, owner=user).first()
    if creature is None:
        raise GameError("این هیولا توی کلکسیون تو نیست.")
    return creature


def own_equipment(user: User, equip_id: int) -> Equipment:
    item = Equipment.objects.filter(id=equip_id, owner=user).first()
    if item is None:
        raise GameError("این تجهیزات توی کوله‌ی تو نیست.")
    return item


# ── auth ──────────────────────────────────────────────────────────────────────
def player(request) -> User | None:
    data = verify_init_data(request.headers.get("X-Tg-Init-Data", ""))
    user_id = None
    tg_profile = None
    if data and isinstance(data.get("user"), dict):
        tg_profile = data["user"]
        user_id = tg_profile.get("id")
    elif settings.DEBUG and request.GET.get("dev_user", "").isdigit():
        host = request.get_host().split(":")[0]
        if host in {"127.0.0.1", "localhost"}:  # never on a public tunnel
            user_id = int(request.GET["dev_user"])
    if not user_id:
        return None
    # `_started` (does the player own a creature?) rides on the same query: the wrapper used
    # to spend a second query on it for every request
    user = (User.objects.filter(id=user_id, is_banned=False)
            .annotate(_started=Exists(Creature.objects.filter(owner_id=OuterRef("pk")))).first())
    if user is None:
        return None
    # initData carries the live @username / first_name — keep the row in sync so bot
    # lookups by handle (@gift / اتک / admin) don't keep the player's old name forever.
    if tg_profile is not None:
        from bio_lab.repository import sync_user_profile

        sync_user_profile(
            user,
            username=tg_profile.get("username"),
            first_name=tg_profile.get("first_name"),
        )
    return user


def resources(user: User) -> dict:
    """The top bar. Always re-read from the DB: the view's `user` may be stale after an action."""
    from game import alchemy
    from game.energy import get_max_energy, seconds_until_next_point, sync_energy

    fresh = User.objects.get(id=user.id)
    energy, max_energy = sync_energy(fresh), get_max_energy(fresh)
    return {
        "coins": fresh.coins, "dna": fresh.dna_fragments, "diamonds": fresh.diamonds,
        "energy": energy, "max_energy": max_energy,
        "energy_in": 0 if energy >= max_energy else seconds_until_next_point(fresh),
        "cup": fresh.cup,
        "seals": alchemy.seals_total(fresh),   # the app notices new alchemy seals by itself (core.js sealGain)
    }


_last_flush = 0.0


def _track(user: User, name: str) -> None:
    """Mini App use counts as activity in the admin stats (game/metrics.py). The web process
    has no job queue, so it flushes its own in-memory counters about once a minute."""
    global _last_flush
    try:
        from game import metrics

        metrics.mark(user.id, True)
        if name:
            metrics.click(f"app:{name}")
        if time.time() - _last_flush > 60:
            _last_flush = time.time()
            metrics.flush()
    except Exception:  # noqa: BLE001 — statistics must never break a request
        logger.exception("mini app metrics failed")


ERROR_KEEP_DAYS = 30


def record_error(kind: str, user_id: int | None, where: str, message: str, detail: str = "") -> None:
    """Keep one Mini App failure for the admin panel. Never raises: a broken error log must
    not turn into a second error."""
    try:
        import datetime

        from django.utils import timezone

        from bio_lab.models import MiniAppError

        MiniAppError.objects.create(kind=kind[:8], user_id=user_id, where=(where or "")[:120],
                                    message=(message or "?")[:300], detail=(detail or "")[-4000:])
        if MiniAppError.objects.count() % 200 == 0:   # cheap, occasional housekeeping
            MiniAppError.objects.filter(created_at__lt=timezone.now() - datetime.timedelta(days=ERROR_KEEP_DAYS)).delete()
    except Exception:  # noqa: BLE001
        logger.exception("could not record a mini app error")


def endpoint(method: str = "GET", track: bool = True, new_ok: bool = False):
    """Decorator for a feature view — see the module docstring. `track=False` keeps a view that
    is called every few seconds out of the click statistics (the player still counts as active).
    `new_ok`: also open to a player with no kaiju yet (the first egg is broken in the app)."""
    method = method.upper()

    def deco(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method != method:
                return _json({"error": "method"}, 405)
            user = player(request)
            if user is None:
                return _json({"error": "unauthorized"}, 401)
            started = getattr(user, "_started", None)
            if started is None:  # a `player()` that did not annotate it
                started = Creature.objects.filter(owner=user).exists()
            if not started and not new_ok:
                return _json({"error": "not_started"}, 404)
            data = {}
            if method == "POST":
                try:
                    data = json.loads(request.body.decode("utf-8") or "{}")
                except (ValueError, UnicodeDecodeError):
                    return _json({"error": "bad body"}, 400)
                if not isinstance(data, dict):
                    return _json({"error": "bad body"}, 400)
            _track(user, f"{view.__module__.rsplit('.', 1)[-1]}.{view.__name__}" if track else "")
            try:
                payload = view(request, user, data, *args, **kwargs) if method == "POST" else view(request, user, *args, **kwargs)
            except GameError as exc:
                code = ("energy" if isinstance(exc, EnergyError) else "gold" if isinstance(exc, InsufficientGoldError)
                        else getattr(exc, "code", None) or "rule")   # e.g. "team": the dungeon's empty attack team
                return _json({"error": clean(exc) or "این کار الان ممکن نیست.", "code": code, "res": _safe_res(user)}, 400, request)
            except Exception as exc:  # noqa: BLE001
                logger.exception("mini app endpoint %s failed", view.__name__)
                import traceback

                record_error("server", user.id, request.path, repr(exc), traceback.format_exc())
                return _json({"error": "یه مشکلی پیش اومد. دوباره امتحان کن.", "code": "server"}, 500)
            payload = dict(payload or {})
            payload.setdefault("res", _safe_res(user))
            return _json(payload, 200, request)

        wrapped.csrf_exempt = True  # authenticated by signed initData, not by a cookie
        return wrapped
    return deco


def _safe_res(user: User) -> dict | None:
    try:
        return resources(user)
    except Exception:  # noqa: BLE001
        return None


GZIP_MIN_BYTES = 1024   # below this the gzip header + CPU cost more than they save
GZIP_LEVEL = 5


def _json(payload: dict, status: int = 200, request=None) -> HttpResponse:
    """Compact UTF-8 JSON, never cached; gzip-compressed when `request` is given, the client
    accepts it and the body is big enough to be worth it (a collection is ~14 KB of very
    repetitive text → ~2 KB, which is what matters on a slow mobile connection)."""
    body = json.dumps(payload, cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    resp = HttpResponse(content_type="application/json")
    if request is not None:
        resp["Vary"] = "Accept-Encoding"
        if len(body) >= GZIP_MIN_BYTES and "gzip" in request.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, GZIP_LEVEL, mtime=0)
            resp["Content-Encoding"] = "gzip"
    resp.content = body
    resp["Cache-Control"] = "no-store"
    resp.status_code = status
    return resp


# ── signed client-held state ──────────────────────────────────────────────────
def pack(user: User, kind: str, data: dict) -> str:
    """Give the client a piece of server state to hold (a scouted hunt target, the arena
    opponent being looked at, …) as an opaque token it cannot alter. The web server runs
    several worker processes, so NOTHING may be kept in a module-level dict between two
    requests — the bot's `context.user_data` has no equivalent here; this is it.

        token = pack(user, "arena_opp", {"id": 5, "power": 1200, "loot": 300})
        …next request…
        opp = unpack(user, "arena_opp", data["token"], max_age=600)   # GameError if forged/expired
    """
    import base64

    body = base64.urlsafe_b64encode(json.dumps({"d": data, "t": int(time.time())}, separators=(",", ":")).encode()).decode()
    mac = hmac.new(BOT_TOKEN.encode(), f"miniapp-state:{user.id}:{kind}:{body}".encode(), hashlib.sha256).hexdigest()[:24]
    return f"{body}.{mac}"


def unpack(user: User, kind: str, token, max_age: int = 900) -> dict:
    import base64

    try:
        body, mac = str(token).rsplit(".", 1)
        expected = hmac.new(BOT_TOKEN.encode(), f"miniapp-state:{user.id}:{kind}:{body}".encode(), hashlib.sha256).hexdigest()[:24]
        if not hmac.compare_digest(mac, expected):
            raise ValueError
        payload = json.loads(base64.urlsafe_b64decode(body.encode()))
        if max_age and time.time() - int(payload["t"]) > max_age:
            raise GameError("این صفحه قدیمی شده؛ دوباره بازش کن.")
        return payload["d"]
    except GameError:
        raise
    except Exception:  # noqa: BLE001
        raise GameError("درخواست نامعتبره؛ صفحه رو دوباره باز کن.")


# ── images ────────────────────────────────────────────────────────────────────
def _sig(*parts) -> str:
    return hmac.new(BOT_TOKEN.encode(), ("miniapp-img:" + ":".join(str(p) for p in parts)).encode(), hashlib.sha256).hexdigest()[:12]


def creature_img(creature) -> str:
    """Thumbnail URL of a creature. `v` names everything its art depends on (growth stage,
    star, rarity), so the URL changes exactly when the picture does and the browser may
    keep it for a month instead of asking again every hour (see urls.object_image)."""
    level = getattr(creature, "level", 1) or 1
    stage = min(6, 1 + max(0, level - 1) // 20)           # same steps as game.media.get_creature_stage
    tier = 1 if level <= 15 else 2 if level <= 35 else 3  # the element-art fallback's steps
    ver = f"{stage}{tier}{getattr(creature, 'star_level', 1)}{str(getattr(creature, 'rarity', ''))[:2]}"
    if getattr(creature, "shadow_level", 0):   # the black-form aura is part of the picture
        ver += f"s{creature.shadow_level}"
    from game.skins import active
    skin = active(creature)
    ver += skin + ("v2" if skin.endswith("_exclusive") else "")
    return f"/app/img/c/{creature.id}.jpg?k={_sig('c', creature.id)}&v={ver}b"   # b: the bare picture, whole


def equipment_img(item) -> str:
    ver = f"{getattr(item, 'level', 1)}{str(getattr(item, 'rarity', ''))[:2]}"   # the card shows both
    if getattr(item, "rarity", "") in ("titan", "cosmic"):
        ver += "-art2"
    else:
        ver += "-cinematic1"
    return f"/app/img/e/{item.id}.jpg?k={_sig('e', item.id)}&v={ver}"


_ASSET_URLS: dict = {}   # path as given -> (checked at, url); static files only, safe per worker
_ASSET_TTL = 300


def asset_img(rel_path: str | None) -> str | None:
    """URL of a thumbnail of a file under assets/images/ (e.g. "features/feat_arena.jpg",
    or an absolute path returned by game.media.get_*_image_path). None if it doesn't exist.
    The URL carries the file's mtime (`v`), so it is served as immutable; the stat() behind
    it is remembered for a few minutes instead of being repeated for every row of a list."""
    from game.media import ASSETS_DIR

    if not rel_path:
        return None
    key = str(rel_path)
    hit = _ASSET_URLS.get(key)
    now = time.monotonic()
    if hit is not None and now - hit[0] < _ASSET_TTL:
        return hit[1]
    path = Path(rel_path)
    url = None
    if path.is_absolute():
        try:
            rel = path.resolve().relative_to(ASSETS_DIR.resolve()).as_posix()
        except ValueError:
            rel = ""
    else:
        rel = path.as_posix()
        path = ASSETS_DIR / rel
    if rel and ".." not in rel:
        try:
            url = f"/app/img/a/{rel}?k={_sig('a', rel)}&v={int(path.stat().st_mtime)}"
        except OSError:
            url = None
    if url is None:               # not remembered: the game may generate the file a moment later
        return None
    if len(_ASSET_URLS) > 4000:   # generated cards can be many; never grow without bound
        _ASSET_URLS.clear()
    _ASSET_URLS[key] = (now, url)
    return url


def skin_share_img(user, creature, key: str) -> str:
    """The picture of an owned skin for a message the player sends (urls.skin_share draws it when it is
    asked for). The address is public and signed; `v` changes with what is written on the card."""
    import hashlib

    v = hashlib.sha1(f"{creature.custom_name}|{creature.level}|{user.lab_name}".encode()).hexdigest()[:8]
    return f"/app/img/k/{creature.id}/{key}.jpg?k={_sig('k', f'{creature.id}:{key}')}&v={v}"


def species_img(name: str, element: str = "fire", rarity: str = "common", star: int = 1, level: int = 1) -> str | None:
    """Art for a creature that doesn't exist as a row (a wild hunt target, a bot's creature,
    an egg's parent): same picture the bot would show for that species/rarity/star."""
    from types import SimpleNamespace

    from game.media import get_creature_image_path

    return asset_img(get_creature_image_path(
        SimpleNamespace(name=name, element=element, rarity=rarity, star_level=star, level=level, species=name), bare=True
    ))


def first_form_img(species: str, element: str = "fire") -> str | None:
    """The bare art of a species' first form (its 1-star / stage-1 picture, no card frame):
    what «تف‌بازی» projects as a hologram. A species without its own art gets its element's."""
    from game.media import KAIJU_DIR, SPECIES_TITLES, SPECIES_TO_SLUG

    slug = SPECIES_TO_SLUG.get(species) or (species if species in SPECIES_TITLES else None)
    names = [f"{slug}_star1.jpg", f"{slug}_stage1.jpg", f"{slug}_base.jpg"] if slug else []
    for name in names + [f"{element}_tier1.jpg", "fire_tier1.jpg"]:
        if (KAIJU_DIR / name).exists():
            return asset_img(f"kaijus/{name}")
    return None


# ── serialisers ───────────────────────────────────────────────────────────────
def gear_dict(g: Equipment) -> dict:
    return {"id": g.id, "name": g.name, "slot": g.slot, "rarity": g.rarity, "level": g.level, "img": equipment_img(g)}


def creature_dict(c: Creature, gear: list | None = None, busy: set[int] | None = None) -> dict:
    """THE creature shape of the app. `gear` = its equipped items (pass it when you already
    have it — e.g. from game.equipment.equipped_items_map — to avoid a query per creature)."""
    from bio_lab.repository import creature_name
    from game.creature import creature_power, effective_stats
    from game.equipment import get_equipped_items

    if gear is None:
        gear = get_equipped_items(c)
    stats = effective_stats(c, gear)
    return {
        "id": c.id, "name": creature_name(c, mark=False), "species": c.name,
        "element": c.element, "rarity": c.rarity, "star": c.star_level, "level": c.level,
        "power": creature_power(c, gear),
        "hp": round(stats["hp"]), "atk": round(stats["atk"]), "def": round(stats["def"]), "spd": round(stats["spd"]),
        "active": c.is_active, "busy": bool(busy and c.id in busy),
        "shadow": c.shadow_level,   # «فرم سیاه» level (0 = none) — drives the animated aura
        "gear": [gear_dict(g) for g in gear],
        "img": creature_img(c),
        **skin_fields(c),
    }


def skin_fields(c) -> dict:
    """{"skin": key, "serial": n} of the worn skin — the exclusive frame and «شماره» of the tiles."""
    from game.skins import active

    key = active(c)
    return {"skin": key, "serial": c.skin_serial or 0} if key else {}


def creature_list(user: User, creatures=None) -> list[dict]:
    """All (or the given) creatures of a player as dicts — research buffs attached and gear
    fetched in ONE query, exactly like the bot's collection screens."""
    from game import research
    from game.equipment import equipped_items_map
    from game.workers import busy_creature_ids

    rows = list(Creature.objects.filter(owner=user)) if creatures is None else list(creatures)
    research.attach_research(user, rows)
    gear = equipped_items_map(rows)
    busy = busy_creature_ids(user)
    return [creature_dict(c, gear[c.id], busy) for c in rows]


def active_creature(user: User) -> Creature:
    from bio_lab.repository import get_active_creature

    creature = get_active_creature(user)
    if creature is None:
        raise GameError("اول یه هیولای فعال انتخاب کن.")
    return creature


_ART: dict | None = None


def art() -> dict:
    """{name: thumbnail URL} for every section picture in assets/images/features/ (the same
    art the bot shows on each screen) — the app uses them as menu-tile backgrounds.
    Built once per process: the files are static."""
    global _ART
    if _ART is None:
        from game.media import FEATURES_DIR

        out = {}
        for f in sorted(FEATURES_DIR.glob("*.jpg")):
            name = f.stem[5:] if f.stem.startswith("feat_") else f.stem
            url = asset_img(f"features/{f.name}")
            if url:
                out[name] = url
        _ART = out
    return _ART


_META: dict | None = None


def meta() -> dict:
    """Label tables for the front end. They are the same for every player and never change
    while the process lives, so they are built once per worker and written INTO the shell
    page (urls.shell) — /app/api/profile/me/ only repeats them when asked (`?meta=1`)."""
    global _META
    if _META is None:
        def word(label: str) -> str:
            return label.split(" ", 1)[1] if " " in label else label

        _META = {
            "art": art(),
            "elements": {k: {"label": constants.ELEMENT_WORDS[k]} for k in constants.ELEMENT_LABELS},
            "rarities": {k: {"label": word(v)} for k, v in constants.RARITY_LABELS.items()},
            "rarity_order": list(constants.RARITY_ORDER),
            "equip_rarities": {k: {"label": word(v)} for k, v in constants.EQUIP_RARITY_LABELS.items()},
            "equip_rarity_order": list(constants.EQUIP_RARITY_ORDER),
            "slots": {k: {"label": word(v)} for k, v in constants.EQUIPMENT_SLOT_LABELS.items()},
            "strong_against": constants.ELEMENT_STRONG_AGAINST,
        }
    return _META


def hub_badges(user: User) -> dict:
    """{hub tile id: number | "live"} collected from every api module that defines
    `hub_badges(user)` (see the module docstring). One broken module never hides the others."""
    out: dict = {}
    prefix = __name__.rsplit(".", 1)[0] + ".api."
    for name, module in list(sys.modules.items()):
        fn = getattr(module, "hub_badges", None) if name.startswith(prefix) else None
        if not callable(fn) or fn is hub_badges or getattr(fn, "csrf_exempt", False):   # not this collector, not a view
            continue
        try:
            for key, value in (fn(user) or {}).items():
                if value:
                    out[str(key)] = value
        except Exception:  # noqa: BLE001 — a badge must never break the profile
            logger.exception("mini app badges of %s failed", name)
    return out

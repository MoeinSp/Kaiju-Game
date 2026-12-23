"""Mini App URLs (mounted under /app/ by telgame_site/urls.py).

Feature modules are DISCOVERED, never listed by hand: every `telgame_site/mini/api/<name>.py`
that defines `routes = [(sub_path, view), ...]` is mounted at /app/api/<name>/<sub_path>, and
every file in static/screens/ is loaded by the shell page. Adding a feature = adding files.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import hmac
import importlib
import json
import logging
import mimetypes
import os
import pkgutil
import queue
import re
import threading
import time
from email.utils import formatdate
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponseNotModified
from django.urls import path
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_GET

from bio_lab.models import Creature, Equipment
from telgame_site.mini import api as api_pkg
from telgame_site.mini.core import MINI_DIR, STATIC_DIR, _sig, meta

log = logging.getLogger(__name__)

THUMB_SIZE = 320          # grid tiles
THUMB_SIZE_LARGE = 720    # detail views (`&s=l`)
THUMB_SIZE_SMALL = 168    # icon tiles (`&s=s`): the lobby's shortcut tiles are 64 px wide
# the quality level of the app (`&q=`, shell.html): Low and Medium ask for smaller copies. 0 = a full picture
LEVEL_SIZES = {
    "l": {0: 320, THUMB_SIZE_LARGE: 320, THUMB_SIZE: 168, THUMB_SIZE_SMALL: 96},
    "m": {0: 480, THUMB_SIZE_LARGE: 480, THUMB_SIZE: 240, THUMB_SIZE_SMALL: 120},
}
_FONTS = {"regular": "Vazirmatn-Regular.ttf", "bold": "Vazirmatn-Bold.ttf", "display": "Lalezar-Regular.ttf"}
# the app's faces since 2026-12: Vazirmatn 33 as WOFF2 (already compressed). The URL names the
# version, so a new font file needs a new name here and in core.css / shell.html.
_WOFF2 = {"vazir16": "Vazir.woff2", "vazir16-bold": "Vazir-Bold.woff2",
          "vazirmatn33": "Vazirmatn-Variable.woff2", "vazirmatn33-xb": "Vazirmatn-ExtraBold.woff2",
          # the kaiju name on the home stage: Noto Nastaliq (OFL), Persian + Latin subset at weight 700
          "nastaliq1": "NotoNastaliq-fa.woff2"}
_SDK = MINI_DIR.parent / "miniapp" / "telegram-web-app.js"
IMMUTABLE = "public, max-age=31536000, immutable"


# ── small helpers ─────────────────────────────────────────────────────────────
def _accepts(request, token: str, header: str = "Accept-Encoding") -> bool:
    return token in request.headers.get(header, "")


def _not_modified(request, etag: str):
    return HttpResponseNotModified() if request.headers.get("If-None-Match") == etag else None


_PACKED: dict = {}   # file path -> (stamp, version, raw, gzipped); static files only, safe to keep per worker


def _packed(target: Path):
    """A static file read once per worker: (version, raw bytes, gzipped bytes). Re-read when
    the file changes. Only for files that never depend on the player (SDK, fonts)."""
    stat = target.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    hit = _PACKED.get(str(target))
    if hit is None or hit[0] != stamp:
        raw = target.read_bytes()
        hit = (stamp, hashlib.sha1(raw).hexdigest()[:12], raw, gzip.compress(raw, 9, mtime=0))
        _PACKED[str(target)] = hit
    return hit[1], hit[2], hit[3]


def _send_packed(request, target: Path, content_type: str, fallback_cache: str):
    """Serve a `_packed` file: gzip when accepted, `immutable` when the URL names its version."""
    version, raw, packed = _packed(target)
    etag = f'"{version}"'
    resp = _not_modified(request, etag)
    if resp is None:
        use_gzip = _accepts(request, "gzip")
        resp = HttpResponse(packed if use_gzip else raw, content_type=content_type)
        if use_gzip:
            resp["Content-Encoding"] = "gzip"
    resp["ETag"] = etag
    resp["Vary"] = "Accept-Encoding"
    resp["Cache-Control"] = IMMUTABLE if request.GET.get("v") == version else fallback_cache
    return resp


# ── shell ─────────────────────────────────────────────────────────────────────
def _versioned(rel: str) -> str:
    f = STATIC_DIR / rel
    return f"/app/s/{rel}?v={int(f.stat().st_mtime)}"


def _inline_json(value) -> str:
    """JSON that is safe inside a <script> block."""
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _static_versions() -> dict:
    """{"img/bg_home.jpg": mtime, …} for the pictures in static/img and the sounds in static/sfx — the app builds versioned
    (= cache-forever) URLs from it with K.asset()."""
    out = {}
    for folder in ("img", "sfx"):   # pictures and the sound effects (05_fx.js K.sfx)
        for f in sorted((STATIC_DIR / folder).glob("*")):
            if f.is_file():
                out[f"{folder}/{f.name}"] = int(f.stat().st_mtime)
    return out


_SPIT = {
    "js": ["screens/75_spit_art.js", "screens/76_spit.js"],
    "css": ["screens/75_spit_art.css", "screens/76_spit.css"],
}


_FEATURES = {
    "breed": ["screens/32_breed.js"],
    "arena": ["screens/55_arena.js"],
    "shop": ["screens/60_shop.js"],
    "quests": ["screens/51_tower.js", "screens/58_campaign.js"],
}
_DEFERRED_JS = frozenset(name for files in _FEATURES.values() for name in files)


def _entry_files(kind):
    names = sorted(p.relative_to(STATIC_DIR).as_posix() for p in (STATIC_DIR / "screens").glob(f"*.{kind}"))
    return [f"core.{kind}", *(n for n in names if n not in _SPIT[kind] and n not in _DEFERRED_JS), *(["boot.js"] if kind == "js" else [])]


# Only the public shell bytes are shared, never a request, response or player profile.
_SHELL_TTL = 3.0
_shell_snapshot = None


def _shell_response(request, raw, packed):
    compressed = _accepts(request, "gzip")
    resp = HttpResponse(packed if compressed else raw, content_type="text/html; charset=utf-8")
    if compressed:
        resp["Content-Encoding"] = "gzip"
    resp["Vary"] = "Accept-Encoding"
    resp["Cache-Control"] = "no-store"
    return resp


@xframe_options_exempt  # Telegram Web / Desktop show Mini Apps inside an iframe
@require_GET
def shell(request):
    """The single page of the app: core css/js first, then every screen module.

    To save round trips on a slow connection the page also carries what every player needs
    anyway: the label tables (`meta`, identical for everyone) and the versions of the static
    pictures. shell.html itself starts the profile request before the bundle has loaded."""
    global _shell_snapshot
    host = request.get_host().split(":")[0]
    snapshot = _shell_snapshot
    if not settings.DEBUG and snapshot and time.monotonic() < snapshot[0]:
        return _shell_response(request, *snapshot[1:])
    css, js = _entry_files("css"), _entry_files("js")
    html = (MINI_DIR / "shell.html").read_text(encoding="utf-8")
    # Separate files only on the machine itself. A phone opening the dev tunnel
    # drops halfway through ~30 scripts and the page never starts.
    if settings.DEBUG and host in {"127.0.0.1", "localhost"} and "bundle" not in request.GET:
        css_html = "\n".join(f'<link rel="stylesheet" href="{_versioned(c)}">' for c in css)
        js_html = "\n".join(f'<script src="{_versioned(j)}"></script>' for j in js)
    else:                                                 # production: two requests instead of ~35
        css_html = f'<link rel="stylesheet" href="/app/bundle.css?v={_bundle("css", css)[0]}">'
        js_url = f'/app/bundle.js?v={_bundle("js", js)[0]}'
        css_html += f'<link rel="preload" as="script" href="{js_url}">'
        js_html = f'<script src="{js_url}"></script>'
    sdk_html = f'<script src="/app/sdk.js?v={_packed(_SDK)[0]}"></script>' if _SDK.exists() else '<script src="/app/tg.js"></script>'
    chunks = {kind: f"/app/spit.{kind}?v={_bundle(kind, files, 'spit')[0]}" for kind, files in _SPIT.items()}
    features = {key: f"/app/{key}.js?v={_bundle('js', files, key)[0]}" for key, files in _FEATURES.items()}
    data_html = "<script>window.__KFEATURES=" + _inline_json(features) + ";window.__KSPIT=" + _inline_json(chunks) + ";window.__KMETA=" + _inline_json(meta()) + ";window.__KV=" + _inline_json(_static_versions()) + ";</script>"
    html = (html.replace("<!--CSS-->", css_html).replace("<!--JS-->", js_html)
            .replace("<!--SDK-->", sdk_html).replace("<!--DATA-->", data_html))
    body = html.encode("utf-8")
    packed = gzip.compress(body, 6, mtime=0)
    if not settings.DEBUG:
        _shell_snapshot = (time.monotonic() + _SHELL_TTL, body, packed)
    return _shell_response(request, body, packed)


_BUNDLES: dict = {}   # kind -> (stamp, version, raw, gzipped); static files only, safe to keep per worker


_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)


def _strip_comments(text: str, kind: str) -> str:
    """The sources are written for people: about a tenth of the shipped bytes were comments.
    CSS: every /* ... */. JS: only WHOLE-line comments (a line starting with // or a /* ... */
    block that starts a line), so nothing inside a string or a regex is touched; blank lines go too."""
    if kind == "css":
        return "\n".join(ln for ln in _CSS_COMMENT.sub("", text).split("\n") if ln.strip())
    out, in_block = [], False
    for line in text.split("\n"):
        s = line.strip()
        if in_block:
            if "*/" in s:
                in_block = False
                rest = s.split("*/", 1)[1].strip()
                if rest:
                    out.append(rest)
            continue
        if not s or s.startswith("//"):
            continue
        if s.startswith("/*"):
            if "*/" in s:
                rest = s.split("*/", 1)[1].strip()
                if rest:
                    out.append(rest)
            else:
                in_block = True
            continue
        out.append(line)
    return "\n".join(out)


def _bundle(kind: str, files: list[str], group="main"):
    """All css (or js) files joined into one body, comments stripped; rebuilt when any file changes."""
    paths = [STATIC_DIR / rel for rel in files]
    stamp = tuple((p.name, p.stat().st_mtime_ns) for p in paths)
    hit = _BUNDLES.get((group, kind))
    if hit is None or hit[0] != stamp:
        sep = "\n;\n" if kind == "js" else "\n"
        raw = sep.join(f"/* {p.name} */\n" + _strip_comments(p.read_text(encoding="utf-8"), kind) for p in paths).encode("utf-8")
        hit = (stamp, hashlib.sha1(raw).hexdigest()[:12], raw, gzip.compress(raw, 9, mtime=0))
        _BUNDLES[group, kind] = hit
    return hit[1], hit[2], hit[3]


@require_GET
def bundle(request, kind: str, group="main"):
    if group == "main":
        files = _entry_files(kind)
    elif group == "spit":
        files = _SPIT[kind]
    else:
        files = _FEATURES[group]
    version, raw, packed = _bundle(kind, files, group)
    use_gzip = _accepts(request, "gzip")
    resp = HttpResponse(packed if use_gzip else raw,
                        content_type=("text/css" if kind == "css" else "application/javascript") + "; charset=utf-8")
    if use_gzip:
        resp["Content-Encoding"] = "gzip"
    resp["Vary"] = "Accept-Encoding"
    resp["Cache-Control"] = IMMUTABLE if request.GET.get("v") == version else "no-cache"
    return resp


@require_GET
def sdk(request):
    """Telegram's telegram-web-app.js from our own domain, gzip-compressed (120 KB → 19 KB) and
    cached for good under its content hash. (/app/tg.js still serves the plain file.)"""
    if not _SDK.exists():
        raise Http404
    return _send_packed(request, _SDK, "application/javascript; charset=utf-8", "public, max-age=86400")


@require_GET
def static_file(request, rel: str):
    target = (STATIC_DIR / rel).resolve()
    if STATIC_DIR.resolve() not in target.parents or not target.is_file():
        raise Http404
    stat = target.stat()
    is_image = target.suffix.lower() in (".png", ".jpg", ".jpeg")
    # pictures go out as WebP when the client takes it (the 135 KB logo PNG shrinks to a fraction);
    # `?s=s` / `?s=m` ask for a small copy (an icon tile does not need the 640 px scene)
    size = {"s": THUMB_SIZE_SMALL, "m": THUMB_SIZE}.get(request.GET.get("s"), 0) if is_image else 0
    if target.suffix.lower() in (".jpg", ".jpeg"):   # not the PNG strips: their icons are cut out by position
        size = _picture_size(request, size)
    converted = None
    if is_image:
        converted = _modern(request, target, size)
    if converted is None and size:
        converted = _thumb(target, size, "jpeg")
    etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}{converted.suffix[1:2] if converted else ""}{size or ""}"'
    resp = _not_modified(request, etag)
    if resp is None:
        if converted is not None:
            resp = FileResponse(open(converted, "rb"), content_type=_IMAGE_TYPE[converted.suffix])
        else:
            ctype = _IMAGE_TYPE.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix in (".js", ".css", ".svg"):
                ctype += "; charset=utf-8"
            resp = FileResponse(open(target, "rb"), content_type=ctype)
        resp["Last-Modified"] = formatdate(stat.st_mtime, usegmt=True)
    resp["ETag"] = etag
    if is_image:
        resp["Vary"] = "Accept"
    # a URL with ?v=<mtime> never changes. Without it: pictures may be reused for a day, code
    # is revalidated (cheaply now: the ETag is answered with an empty 304)
    resp["Cache-Control"] = IMMUTABLE if request.GET.get("v") else "public, max-age=86400" if is_image else "no-cache"
    return resp


@require_GET
def font(request, weight: str):
    """The Persian UI font, from our own domain (font CDNs are unreliable from Iran);
    gzip-compressed on the way (123 KB → 68 KB each)."""
    name = _FONTS.get(weight)
    target = Path(settings.BASE_DIR) / "assets" / "fonts" / name if name else None
    if target is None or not target.exists():
        raise Http404
    return _send_packed(request, target, "font/ttf", "public, max-age=2592000, immutable")


@require_GET
def font_woff2(request, name: str):
    """One WOFF2 face, kept by the browser for good (its URL changes with the file)."""
    file = _WOFF2.get(name)
    target = Path(settings.BASE_DIR) / "assets" / "fonts" / file if file else None
    if target is None or not target.exists():
        raise Http404
    etag = f'"{name}-{target.stat().st_size:x}"'
    resp = _not_modified(request, etag) or FileResponse(open(target, "rb"), content_type="font/woff2")
    resp["ETag"] = etag
    resp["Cache-Control"] = IMMUTABLE
    resp["Access-Control-Allow-Origin"] = "*"
    return resp


# ── images ────────────────────────────────────────────────────────────────────
_IMAGE_TYPE = {".avif": "image/avif", ".webp": "image/webp", ".jpg": "image/jpeg"}
_CODECS: dict[str, bool] = {}


def _codec_ok(fmt: str) -> bool:
    if fmt not in _CODECS:
        try:
            from PIL import features

            _CODECS[fmt] = bool(features.check(fmt))
        except Exception:  # noqa: BLE001
            _CODECS[fmt] = False
    return _CODECS[fmt]


def _modern(request, source, size: int) -> Path | None:
    """The smallest format this client can show: AVIF (about a fifth under WebP at the same look)
    once it is made, then WebP. None = neither is possible, the caller falls back to JPEG.
    Nobody waits for an AVIF: encoding one took 1.8 s and 27 MB on the server (WebP: 0.2 s, 4 MB) and
    a burst after a deploy filled the web container's memory (2026-12-22). The first viewers get WebP
    while one background thread makes the AVIF for the next ones."""
    if _accepts(request, "image/avif", "Accept") and _codec_ok("avif"):
        out = _thumb_path(source, size, "avif")
        if out is not None and out.exists():
            return out
        if out is not None:
            _avif_later(source, size, out)
    return _thumb(source, size, "webp") if _accepts(request, "image/webp", "Accept") else None


_avif_jobs: queue.Queue = queue.Queue(maxsize=300)   # full = skip; a later view asks again
_avif_seen: set[str] = set()
_avif_worker_lock = threading.Lock()
_avif_worker: threading.Thread | None = None


def _avif_later(source, size: int, out: Path) -> None:
    global _avif_worker
    with _avif_worker_lock:
        if out.name in _avif_seen:
            return
        try:
            _avif_jobs.put_nowait((source, size, out.name))
        except queue.Full:
            return
        _avif_seen.add(out.name)
        if _avif_worker is None or not _avif_worker.is_alive():
            _avif_worker = threading.Thread(target=_avif_loop, name="avif", daemon=True)
            _avif_worker.start()


def _avif_loop() -> None:
    while True:
        source, size, name = _avif_jobs.get()
        try:
            with _one_encoder():
                _thumb(source, size, "avif")
        except Exception:  # noqa: BLE001 — the player already has the WebP
            log.exception("avif encode failed")
        finally:
            with _avif_worker_lock:
                _avif_seen.discard(name)
            _avif_jobs.task_done()


@contextlib.contextmanager
def _one_encoder():
    """One AVIF at a time for the whole server: the gunicorn workers share a lock file."""
    try:
        import fcntl
    except ImportError:   # Windows (local run): one process, one thread anyway
        yield
        return
    from game.media import CACHE_DIR

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(CACHE_DIR / ".avif.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)   # released when the file closes, also if the worker dies
        yield


def _thumb_quality(size: int, fmt: str) -> int:
    large = size == 0 or size > THUMB_SIZE
    return 56 if fmt == "avif" else (72 if large else 70) if fmt == "webp" else (76 if large else 74)


def _thumb_path(source, size: int, fmt: str) -> Path | None:
    """Where the cached copy lives (its name changes with the source file); None = no such source."""
    from game.media import CACHE_DIR

    src = Path(source)
    try:
        stat = src.stat()
    except OSError:
        return None
    key = f"{src}:{stat.st_mtime_ns}:{stat.st_size}:{size}:{fmt}:{_thumb_quality(size, fmt)}"
    return CACHE_DIR / "thumbs" / (hashlib.md5(key.encode()).hexdigest()[:20] + (".jpg" if fmt == "jpeg" else f".{fmt}"))


def _thumb(source, size: int, fmt: str = "jpeg") -> Path | None:
    """A cached copy of `source`, at most `size` px on its long side (0 = original size), as
    progressive JPEG, WebP or AVIF (see _modern). Made on the first request; after
    that a request costs two stat() calls. Written to a temp file and renamed, so another
    worker never serves a half-written picture."""
    from PIL import Image

    src = Path(source)
    if fmt != "jpeg" and not _codec_ok(fmt):
        return None
    out = _thumb_path(src, size, fmt)
    if out is None or out.exists():
        return out
    quality = _thumb_quality(size, fmt)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with Image.open(src) as im:
            alpha = fmt != "jpeg" and (im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info)
            if size and not alpha:
                im.draft("RGB", (size, size))        # JPEG sources: decode at a reduced size
            im = im.convert("RGBA" if alpha else "RGB")
            if size:
                im.thumbnail((size, size), Image.LANCZOS)
            if fmt == "avif":
                im.save(tmp, "AVIF", quality=74 if alpha else quality, speed=6)
            elif fmt == "webp":
                im.save(tmp, "WEBP", quality=86 if alpha else quality, method=4)
            else:
                im.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
        os.replace(tmp, out)
    except Exception:  # noqa: BLE001 — a broken source must end as a 404 / the original, not a 500
        try:
            tmp.unlink()
        except OSError:
            pass
        return out if out.exists() else None
    return out


def _picture_size(request, size: int) -> int:
    return LEVEL_SIZES.get(request.GET.get("q"), {}).get(size, size)


def _serve_thumb(request, source, cache: str):
    size = _picture_size(request, {"l": THUMB_SIZE_LARGE, "s": THUMB_SIZE_SMALL}.get(request.GET.get("s"), THUMB_SIZE))
    thumb = None
    if source:
        thumb = _modern(request, source, size)
        if thumb is None:
            thumb = _thumb(source, size, "jpeg")
    if thumb is None:
        raise Http404
    etag = f'"{thumb.stem}"'
    resp = _not_modified(request, etag)
    if resp is None:
        resp = FileResponse(open(thumb, "rb"), content_type=_IMAGE_TYPE[thumb.suffix])
    resp["ETag"] = etag
    resp["Vary"] = "Accept"
    resp["Cache-Control"] = cache
    return resp


@require_GET
def object_image(request, kind: str, obj_id: int):
    """Thumbnail of one creature / equipment piece. An <img> can't send the auth header, so
    the URL carries a short HMAC of the id (see core.creature_img / equipment_img)."""
    from game.media import get_creature_image_path, get_equipment_image_path, prune_cache_soon

    if kind not in ("c", "e") or not hmac.compare_digest(request.GET.get("k", ""), _sig(kind, obj_id)):
        raise Http404
    obj = (Creature if kind == "c" else Equipment).objects.filter(id=obj_id).first()
    if obj is None:
        raise Http404
    source = get_creature_image_path(obj, mini_skin=True, bare=True) if kind == "c" else get_equipment_image_path(obj)
    prune_cache_soon()   # this process has no job queue to do it
    # The art changes when the creature grows / the item is upgraded. URLs made by core.py
    # carry `v` (stage, star, rarity / level) and change with it → the browser may keep them
    # for a month; an old URL without `v` keeps the short cache.
    return _serve_thumb(request, source, "private, max-age=2592000, immutable" if request.GET.get("v") else "private, max-age=3600")


@require_GET
def asset_image(request, rel: str):
    """Thumbnail of a file under assets/images/ (signed by core.asset_img)."""
    from game.media import ASSETS_DIR

    if ".." in rel or not hmac.compare_digest(request.GET.get("k", ""), _sig("a", rel)):
        raise Http404
    return _serve_thumb(request, ASSETS_DIR / rel, IMMUTABLE if request.GET.get("v") else "public, max-age=86400")


@require_GET
def skin_share(request, creature_id: int, key: str):
    """The card of a skin its owner sends to a chat (core.skin_share_img signs the address). Telegram's
    own servers fetch it: always a JPEG, whole for the message and small (`s=m`) for the list."""
    from bio_lab.models import SkinUnlock
    from bio_lab.repository import creature_name, lab_plain
    from game import skin_card, skins
    from game.media import prune_cache_soon

    if not hmac.compare_digest(request.GET.get("k", ""), _sig("k", f"{creature_id}:{key}")):
        raise Http404
    c = Creature.objects.select_related("owner").filter(id=creature_id).first()
    row = SkinUnlock.objects.filter(user_id=c.owner_id, key=key).first() if c else None
    slug = skins.species(c) if c else None
    if row is None or key not in skins.CATALOGS.get(slug, {}):
        raise Http404
    card = skin_card.render_share(creature_name(c, mark=False), skins.NAMES[slug], skins.CATALOGS[slug][key][0], key,
                                  serial=row.serial or 0, lab=lab_plain(c.owner), level=c.level)
    prune_cache_soon()
    resp = FileResponse(open(_thumb(card, THUMB_SIZE, "jpeg") or card if request.GET.get("s") == "m" else card, "rb"), content_type="image/jpeg")
    resp["Cache-Control"] = "public, max-age=86400"
    return resp


# ── routes ────────────────────────────────────────────────────────────────────
def _api_routes():
    out = []
    for info in pkgutil.iter_modules(api_pkg.__path__):
        module = importlib.import_module(f"{api_pkg.__name__}.{info.name}")
        for sub, view in getattr(module, "routes", []):
            out.append(path(f"api/{info.name}/{sub}", view))
    return out


urlpatterns = [
    path("", shell),
    *[path(f"{key}.js", bundle, {"kind": "js", "group": key}) for key in _FEATURES],
    path("spit.css", bundle, {"kind": "css", "group": "spit"}),
    path("spit.js", bundle, {"kind": "js", "group": "spit"}),
    path("bundle.css", bundle, {"kind": "css"}),
    path("bundle.js", bundle, {"kind": "js"}),
    path("sdk.js", sdk),
    path("s/<path:rel>", static_file),
    path("font/<str:weight>.ttf", font),
    path("font/<str:name>.woff2", font_woff2),
    path("img/a/<path:rel>", asset_image),
    path("img/k/<int:creature_id>/<slug:key>.jpg", skin_share),
    path("img/<str:kind>/<int:obj_id>.jpg", object_image),
    *_api_routes(),
]

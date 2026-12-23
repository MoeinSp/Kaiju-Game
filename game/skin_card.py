"""The picture of a skin: the card of the group word «اسکین» and the one a player sends to friends.

Two shapes of the same card: with the wardrobe strip under the kaiju (`render`, for the group) and
without it, signed with the player's lab (`render_share`). Everything that repeats (portraits, small
pictures, shadows) is kept in memory, so a card costs a few hundredths of a second.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache

from game import skins

W, H, H_SHARE = 1080, 1000, 900
_TILE, _GAP = 112, 12

# the light of every skin: the same table as GLOW in static/screens/06_skinfx.js (a test compares them)
GLOW = {
    "royal": "#ffc65d", "shadow": "#ad8bff", "cyber": "#4efbff", "undead": "#90ed96", "divine": "#ffeb9e", "cosmic": "#d48aff",
    "simurgh": "#49d5ff", "azhdahak": "#57ffd1", "azargashasp": "#e8ab57", "zahhak": "#4beed2", "farnbagh": "#59ffc2", "apam_napat": "#ff4160",
    "anahita": "#fe90cc", "tishtrya": "#84ffdb", "karkas_darya": "#ff8732", "mahivar": "#ff91ef", "karkadann": "#ff670b", "alborzkuh": "#8cff59",
    "spandarmad": "#ff5879", "gav_barmayeh": "#ff5026", "sang_div": "#bb61ff", "bahram": "#fff1af", "vayu": "#56f1ff", "homa": "#ffa7c5",
    "rakhsh": "#90ff45", "shahbaz": "#4bbdff", "zebarjad": "#42ffcf", "yashmtan": "#ffad67", "boloorzad": "#adefff", "derakhshandeh": "#ff852c",
    "almasgoon": "#ff4258", "akhgarzad": "#65edff", "shahabshekan": "#ba63ff", "tondarmehr": "#879fff", "azarakhshtan": "#88caff", "sholehsay": "#568aff",
}
PLAIN = "#9fc4ff"   # the kaiju's own look


def glow(key: str) -> str:
    theme = key[: -len("_exclusive")] if skins.is_exclusive(key) else key.rsplit("_", 1)[-1]
    return GLOW.get(theme, PLAIN)


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def base_path(slug: str, creature=None) -> str:
    """The kaiju's own picture without any skin (its «فرم سیاه» stays): «ظاهر اصلی» and «قبل و بعد»."""
    import copy
    from types import SimpleNamespace

    from game.media import get_creature_image_path

    if creature is None:
        plain = SimpleNamespace(name=skins.NAMES[slug], species=skins.NAMES[slug], element="fire", rarity="mythic", star_level=5, level=100)
    else:
        plain = copy.copy(creature)
        plain.skin_key = ""
    return get_creature_image_path(plain, bare=True)


def base_file(slug: str, creature=None) -> str:
    """The same picture as `_art` and the cells name one: relative to the kaiju folder, no «.jpg»."""
    import os

    from game.media import KAIJU_DIR

    return os.path.relpath(base_path(slug, creature), KAIJU_DIR).replace(os.sep, "/")[: -len(".jpg")]


# ── kept layers ──────────────────────────────────────────────────────────────
@lru_cache(maxsize=24)   # ~3 MB each
def _art(name: str, height: int, _mtime: int):
    """The WHOLE picture, as wide as the card and never cropped at the top or the sides (owner,
    2026-12-23); under it the scene goes on as a soft copy of its own lower part."""
    from PIL import Image, ImageFilter

    from game.media import KAIJU_DIR

    with Image.open(KAIJU_DIR / f"{name}.jpg") as src:
        im = src.convert("RGB")
    im = im.resize((W, round(im.height * W / im.width)), Image.Resampling.LANCZOS)
    if im.height >= height:
        return im.crop((0, 0, W, height))
    out = Image.new("RGB", (W, height))
    rest = height - im.height
    under = im.crop((0, im.height - rest, W, im.height)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    under = under.resize((W // 8, max(1, rest // 8))).filter(ImageFilter.GaussianBlur(3)).resize((W, rest + 80), Image.Resampling.BICUBIC)
    out.paste(under, (0, im.height - 80))
    fade = Image.new("L", (1, im.height), 255)
    fade.putdata([255 if y < im.height - 80 else round(255 * (im.height - 1 - y) / 80) for y in range(im.height)])
    out.paste(im, (0, 0), fade.resize((W, im.height)))
    return out


@lru_cache(maxsize=2)
def _tile_mask(size: int):
    from PIL import Image, ImageDraw

    mask = Image.new("L", (size * 2, size * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size * 2 - 1, size * 2 - 1), radius=44, fill=255)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=256)  # ~40 KB each
def _tile(name: str, dim: bool, _mtime: int):
    from PIL import Image, ImageEnhance, ImageOps

    from game.media import KAIJU_DIR

    with Image.open(KAIJU_DIR / f"{name}.jpg") as src:
        src.draft("RGB", (_TILE * 2, _TILE * 2))
        im = ImageOps.fit(src.convert("RGB"), (_TILE, _TILE), method=Image.Resampling.LANCZOS, centering=(.5, .3))
    return ImageEnhance.Brightness(ImageOps.grayscale(im).convert("RGB")).enhance(.42) if dim else im


def _mtime(name: str) -> int:
    from game.media import KAIJU_DIR

    return (KAIJU_DIR / f"{name}.jpg").stat().st_mtime_ns


@lru_cache(maxsize=40)   # one per light and shape, ~4 MB each: mostly a handful are in use
def _frame(color: str, floor: int, H: int):
    """Shadows under the words, the light rising from the floor and the frame, as one overlay."""
    from PIL import Image, ImageDraw, ImageFilter

    r, g, b = _rgb(color)
    shade = Image.new("L", (1, H))
    shade.putdata([round(max(150 * max(0, 1 - y / 150) ** 1.4, 244 * min(1, max(0, (y - floor + 210) / 230)) ** 1.25)) for y in range(H)])
    out = Image.new("RGBA", (W, H), (5, 7, 14, 0))
    out.putalpha(shade.resize((W, H)))
    # the light is soft: drawn at an eighth of the size
    s = 8
    soft = Image.new("RGBA", (W // s, H // s), (r, g, b, 0))
    pen = ImageDraw.Draw(soft)
    pen.ellipse((W // s * .12, floor / s - 9, W // s * .88, floor / s + 9), fill=(r, g, b, 105))
    pen.rectangle((0, 0, W // s - 1, H // s - 1), outline=(r, g, b, 190), width=3)
    out = Image.alpha_composite(out, soft.filter(ImageFilter.GaussianBlur(5)).resize((W, H), Image.Resampling.BICUBIC))
    pen = ImageDraw.Draw(out)
    pen.rounded_rectangle((16, 16, W - 17, H - 17), radius=34, outline=(r, g, b, 235), width=4)
    pen.rounded_rectangle((27, 27, W - 28, H - 28), radius=26, outline=(255, 255, 255, 60), width=1)
    for x, y in ((W // 2, 18), (W // 2, H - 19)):   # a cut stone in the middle of each long side
        pen.polygon([(x - 34, y), (x, y - 13), (x + 34, y), (x, y + 13)], fill=(8, 11, 20, 255), outline=(r, g, b, 255))
        pen.polygon([(x - 13, y), (x, y - 7), (x + 13, y), (x, y + 7)], fill=(255, 255, 255, 230))
    return out.convert("RGB"), out.getchannel("A")


@lru_cache(maxsize=16)
def _display(size: int):
    from PIL import ImageFont

    from game.media import FONTS_DIR

    return ImageFont.truetype(str(FONTS_DIR / "Lalezar-Regular.ttf"), size)


@lru_cache(maxsize=1)
def _missing() -> dict[int, int]:
    """The display face draws a letter standing alone only under its plain code, not the «isolated
    form» the shaper writes (ا، و، د، ن …): those are put back, or the word shows empty boxes."""
    import unicodedata

    font = _display(40)
    empty = bytes(font.getmask("\ufdd0"))
    out = {}
    for code in range(0xFB50, 0xFEFD):
        parts = unicodedata.decomposition(chr(code)).split()
        if len(parts) == 2 and parts[0] == "<isolated>" and bytes(font.getmask(chr(code))) == empty:
            out[code] = int(parts[1], 16)
    return out


# ── drawing ──────────────────────────────────────────────────────────────────
def _fit(draw, text: str, font_of, size: int, width: int, least: int = 24):
    while size > least and draw.textlength(text, font=font_of(size)) > width:
        size -= 3
    return font_of(size)


def _canvas(name: str, color: str, height: int, floor: int):
    canvas = _art(name, height, _mtime(name)).copy()
    shade, mask = _frame(color, floor, height)
    canvas.paste(shade, (0, 0), mask)
    return canvas


def _title(canvas, text: str, y: int, color: str) -> None:
    """The skin's name in the display face, lit from behind by its own light."""
    from PIL import Image, ImageDraw, ImageFilter

    from game.media import shape_persian_text

    text = shape_persian_text(text).translate(_missing())
    font = _fit(ImageDraw.Draw(canvas), text, _display, 104, W - 190, 48)
    s = 4
    halo = Image.new("L", (W // s, 220 // s))
    ImageDraw.Draw(halo).text((W // s // 2, 110 // s), text, anchor="mm", fill=255, font=_display(max(8, font.size // s)), stroke_width=2)
    halo = halo.filter(ImageFilter.GaussianBlur(4)).resize((W // s * s, 220 // s * s), Image.Resampling.BICUBIC).point(lambda v: min(255, int(v * 1.5)))
    canvas.paste(Image.new("RGB", halo.size, _rgb(color)), (0, y - 110), halo)
    ImageDraw.Draw(canvas).text((W // 2, y), text, anchor="mm", fill="#ffffff", font=font, stroke_width=3, stroke_fill="#0a0d18")


def _pill(draw, x: int, y: int, text: str, *, ink: str, fill, line=None, right: bool = False, size: int = 34) -> None:
    from game.media import _load_ui_font, shape_persian_text

    text = shape_persian_text(text)
    font = _fit(draw, text, lambda n: _load_ui_font(n, bold=True, persian=True), size, 400)
    w = round(draw.textlength(text, font=font)) + 48
    left = x - w if right else x
    draw.rounded_rectangle((left, y, left + w, y + 62), radius=31, fill=fill, outline=line, width=2 if line else 0)
    draw.text((left + w // 2, y + 31), text, anchor="mm", fill=ink, font=font)


def _serial(draw, n: int) -> None:
    _pill(draw, 52, 50, f"شماره {n}", ink="#3a2503", fill="#ffd676", line="#fff0bf")


def _lock(draw, cx: int, cy: int, color: str) -> None:
    draw.arc((cx - 11, cy - 23, cx + 11, cy + 3), 180, 360, fill=color, width=5)
    draw.rounded_rectangle((cx - 17, cy - 9, cx + 17, cy + 17), radius=6, fill=color)
    draw.ellipse((cx - 4, cy - 1, cx + 4, cy + 7), fill="#0a0d18")


def _strip(canvas, cells: list[dict], chosen: int) -> None:
    from PIL import ImageDraw

    from game.media import _load_ui_font, shape_persian_text

    draw = ImageDraw.Draw(canvas)
    x = (W + len(cells) * (_TILE + _GAP) - _GAP) // 2 - _TILE   # right to left, like the words
    y = H - _TILE - 52
    for i, cell in enumerate(cells):
        light, on = glow(cell["key"]) if cell["key"] else PLAIN, i == chosen
        if cell.get("hidden"):
            draw.rounded_rectangle((x, y, x + _TILE, y + _TILE), radius=22, fill="#1a1430")
            draw.text((x + _TILE // 2, y + _TILE // 2), shape_persian_text("؟"), anchor="mm", fill="#a98bff",
                      font=_load_ui_font(62, bold=True, persian=True))
        else:
            tile = _tile(cell["file"], not cell["owned"], _mtime(cell["file"]))
            canvas.paste(tile, (x, y), _tile_mask(_TILE))
            if not cell["owned"]:
                _lock(draw, x + _TILE // 2, y + _TILE // 2, "#d5dcf0")
        edge = "#ffffff" if on else light if cell["owned"] else "#4a5470"
        draw.rounded_rectangle((x - 3, y - 3, x + _TILE + 2, y + _TILE + 2), radius=25, outline=edge, width=6 if on else 3)
        if cell.get("worn"):   # the one on the kaiju now: a green tick on the corner
            cx, cy = x + _TILE - 12, y + 12
            draw.ellipse((cx - 19, cy - 19, cx + 19, cy + 19), fill="#35d48a", outline="#07130d", width=3)
            draw.line([(cx - 9, cy), (cx - 2, cy + 8), (cx + 10, cy - 7)], fill="#06130c", width=5, joint="curve")
        x -= _TILE + _GAP


def _save(prefix: str, parts, paint) -> str:
    """Draw once: the file's name says everything the picture shows."""
    from game.media import CACHE_DIR, _save_card

    digest = hashlib.sha1(repr((4, *parts)).encode()).hexdigest()[:20]
    path = CACHE_DIR / f"{prefix}{digest}.jpg"
    if not path.exists():
        _save_card(paint(), path, 90)
    return str(path)


def render(name: str, species: str, title: str, cells: list[dict], chosen: int, *, serial: int = 0, status: str = "", good: bool = False) -> str:
    """The group card → path. `cells`: [{key, file, owned, worn, hidden}], `chosen` = the one shown."""
    cell = cells[chosen]
    color = glow(cell["key"]) if cell["key"] else PLAIN

    def paint():
        from PIL import ImageDraw

        from game.media import _load_ui_font, shape_persian_text

        canvas = _canvas(cell["file"], color, H, H - 230)
        _title(canvas, title, H - 292, color)
        draw = ImageDraw.Draw(canvas)
        under = shape_persian_text(name if name == species else f"{name} · {species}")
        draw.text((W // 2, H - 210), under, anchor="mm", fill="#dbe4fa", stroke_width=2, stroke_fill="#0a0d18",
                  font=_fit(draw, under, lambda n: _load_ui_font(n, bold=True, persian=True), 36, W - 260))
        if status:
            _pill(draw, W - 52, 50, status, right=True, ink="#06130c" if good else "#ffffff", fill="#46e39a" if good else (18, 23, 38),
                  line="#c9ffe4" if good else color)
        if serial:
            _serial(draw, serial)
        _strip(canvas, cells, chosen)
        return canvas

    return _save("skin_card_", (name, species, title, cells, chosen, serial, status, good, _mtime(cell["file"])), paint)


def render_share(name: str, species: str, title: str, key: str, *, serial: int = 0, lab: str = "", level: int = 0) -> str:
    """The card a player sends to friends: the kaiju, its skin and whose it is."""
    color = glow(key)

    def paint():
        from PIL import ImageDraw

        from game.media import _load_ui_font, shape_persian_text

        canvas = _canvas(key, color, H_SHARE, H_SHARE - 60)
        _title(canvas, title, H_SHARE - 168, color)
        draw = ImageDraw.Draw(canvas)
        font = lambda n: _load_ui_font(n, bold=True, persian=True)   # noqa: E731
        under = shape_persian_text(f"{name if name == species else f'{name} · {species}'} · سطح {level}")
        draw.text((W // 2, H_SHARE - 86), under, anchor="mm", fill="#dbe4fa", font=_fit(draw, under, font, 38, W - 160), stroke_width=2, stroke_fill="#0a0d18")
        if lab:
            _pill(draw, W - 52, 50, f"آزمایشگاه {lab}", right=True, ink="#ffffff", fill=(18, 23, 38), line=color)
        if serial:
            _serial(draw, serial)
        return canvas

    return _save("skin_share_", (name, species, title, key, serial, lab, level, _mtime(key)), paint)


def render_week(cards: list[dict]) -> str:
    """«اسکین‌های این هفته»: one wide band per exclusive, its whole picture beside its name.
    `cards`: [{key, name, species, line}]."""
    top, band, gap = 150, 330, 14
    height = top + len(cards) * (band + gap) + 26

    def paint():
        from PIL import Image, ImageDraw, ImageFilter

        from game.media import KAIJU_DIR, _load_ui_font, shape_persian_text

        canvas = Image.new("RGB", (W, height), (7, 9, 18))
        bold = lambda n: _load_ui_font(n, bold=True, persian=True)   # noqa: E731
        for i, card in enumerate(cards):
            y, right = top + i * (band + gap), i % 2 == 0
            color = glow(card["key"])
            with Image.open(KAIJU_DIR / f"{card['key']}.jpg") as src:
                im = src.convert("RGB")
            art = im.resize((round(im.width * band / im.height), band), Image.Resampling.LANCZOS)
            back = im.resize((96, 32)).filter(ImageFilter.GaussianBlur(5)).resize((W - 40, band), Image.Resampling.BICUBIC)
            back = Image.blend(back, Image.new("RGB", back.size, (6, 8, 16)), .62)
            soft = Image.new("L", art.size, 255)   # the inner edge melts into the band
            soft.paste(Image.linear_gradient("L").rotate(270 if not right else 90).resize((90, band)), (art.width - 90 if not right else 0, 0))
            back.paste(art, (back.width - art.width if right else 0, 0), soft)
            mask = Image.new("L", back.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, back.width - 1, band - 1), radius=30, fill=255)
            canvas.paste(back, (20, y), mask)
            draw = ImageDraw.Draw(canvas)
            draw.rounded_rectangle((20, y, W - 21, y + band - 1), radius=30, outline=color, width=4)
            room = W - 40 - art.width - 30
            cx = 20 + room // 2 + 10 if right else W - 20 - room // 2 - 10
            name = shape_persian_text(card["name"]).translate(_missing())
            draw.text((cx, y + 108), name, anchor="mm", fill="#ffffff", stroke_width=3, stroke_fill="#0a0d18", font=_fit(draw, name, _display, 76, room - 20, 40))
            under = shape_persian_text(f"انحصاری {card['species']}")
            draw.text((cx, y + 180), under, anchor="mm", fill=color, stroke_width=2, stroke_fill="#0a0d18", font=_fit(draw, under, bold, 34, room - 20))
            line = shape_persian_text(card["line"])
            font = _fit(draw, line, bold, 34, room - 60)
            half = round(draw.textlength(line, font=font)) // 2 + 24
            draw.rounded_rectangle((cx - half, y + 222, cx + half, y + 284), radius=31, fill="#ffd676", outline="#fff0bf", width=2)
            draw.text((cx, y + 253), line, anchor="mm", fill="#3a2503", font=font)
        _title(canvas, "اسکین‌های این هفته", 76, "#ffcf6b")
        return canvas

    return _save("skin_week_", (cards, [_mtime(c["key"]) for c in cards]), paint)


def silhouette(key: str) -> str:
    """Next week's exclusive as a dark shape in its own light. The file's name gives nothing away."""
    from config import BOT_TOKEN

    def paint():
        from PIL import Image, ImageFilter, ImageOps

        from game.media import KAIJU_DIR

        with Image.open(KAIJU_DIR / f"{key}.jpg") as src:
            src.draft("L", (640, 640))
            im = ImageOps.fit(src.convert("L"), (480, 480), centering=(.5, .3))
        # the outline can be guessed, the drawing cannot: soft, and only the brightest edges are lit
        im = ImageOps.autocontrast(im.filter(ImageFilter.GaussianBlur(4)), cutoff=2).point(lambda v: round(255 * (v / 255) ** 2.1))
        r, g, b = _rgb(glow(key))
        return ImageOps.colorize(im, "#04050a", (r * 3 // 5, g * 3 // 5, b * 3 // 5), mid=(r // 5, g // 5, b // 5), midpoint=120)

    return _save("skin_soon_", (BOT_TOKEN, key, _mtime(key)), paint)

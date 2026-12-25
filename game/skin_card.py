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


def _lab(name: str) -> str:
    """«آزمایشگاه مهتاب», once: many players wrote the word in the name themselves."""
    return name if name.startswith("آزمایشگاه") else f"آزمایشگاه {name}"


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

    digest = hashlib.sha1(repr((5, *parts)).encode()).hexdigest()[:20]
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


FIRST_COPIES = 10   # serials 1..10: golden frame, golden tag


def render_share(name: str, species: str, title: str, key: str, *, serial: int = 0, lab: str = "", level: int = 0, rare: str = "") -> str:
    """The card a player sends to friends: the kaiju, its skin and whose it is. `rare`: one golden line (the group's «رونمایی»).
    The first ten copies of an exclusive wear a golden frame."""
    color, first = glow(key), 0 < serial <= FIRST_COPIES

    def paint():
        from PIL import ImageDraw

        from game.media import _load_ui_font, shape_persian_text

        canvas = _canvas(key, "#ffc23d" if first else color, H_SHARE, H_SHARE - 60)
        up = 58 if rare else 0
        _title(canvas, title, H_SHARE - 168 - up, color)
        draw = ImageDraw.Draw(canvas)
        font = lambda n: _load_ui_font(n, bold=True, persian=True)   # noqa: E731
        under = shape_persian_text(f"{name if name == species else f'{name} · {species}'} · سطح {level}")
        draw.text((W // 2, H_SHARE - 86 - up), under, anchor="mm", fill="#dbe4fa", font=_fit(draw, under, font, 38, W - 160), stroke_width=2, stroke_fill="#0a0d18")
        if rare:
            text = shape_persian_text(rare)
            draw.text((W // 2, H_SHARE - 80), text, anchor="mm", fill="#ffd676", font=_fit(draw, text, font, 40, W - 160), stroke_width=2, stroke_fill="#0a0d18")
        if lab:
            _pill(draw, W - 52, 50, _lab(lab), right=True, ink="#ffffff", fill=(18, 23, 38), line=color)
        if serial:
            _serial(draw, serial)
        if first:
            draw.rounded_rectangle((30, 30, W - 31, H_SHARE - 31), radius=22, outline="#ffe39a", width=3)
        return canvas

    return _save("skin_share_", ("frame" if first else "", name, species, title, key, serial, lab, level, rare, _mtime(key)), paint)


def _bold(size: int):
    from game.media import _load_ui_font

    return _load_ui_font(size, bold=True, persian=True)


def _band(canvas, y: int, band: int, right: bool, key: str, title: str, under: str, line: str, *, corner: str = "", dim: bool = False, gold: bool = False) -> None:
    """One wide band: the whole picture on one side, the words on the other."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    from game.media import KAIJU_DIR, shape_persian_text

    color = glow(key)
    with Image.open(KAIJU_DIR / f"{key}.jpg") as src:
        im = src.convert("RGB")
    art = im.resize((round(im.width * band / im.height), band), Image.Resampling.LANCZOS)
    back = im.resize((96, 32)).filter(ImageFilter.GaussianBlur(5)).resize((W - 40, band), Image.Resampling.BICUBIC)
    back = Image.blend(back, Image.new("RGB", back.size, (6, 8, 16)), .62)
    soft = Image.new("L", art.size, 255)   # the inner edge melts into the band
    soft.paste(Image.linear_gradient("L").rotate(270 if not right else 90).resize((90, band)), (art.width - 90 if not right else 0, 0))
    back.paste(art, (back.width - art.width if right else 0, 0), soft)
    if dim:
        back = ImageEnhance.Brightness(ImageEnhance.Color(back).enhance(.35)).enhance(.6)
    mask = Image.new("L", back.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, back.width - 1, band - 1), radius=30, fill=255)
    canvas.paste(back, (20, y), mask)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((20, y, W - 21, y + band - 1), radius=30, outline="#ffd676" if gold else "#4a5470" if dim else color, width=8 if gold else 4)
    room = W - 40 - art.width - 30
    cx, top = 20 + room // 2 + 10 if right else W - 20 - room // 2 - 10, y + (band - 330) // 2
    name = shape_persian_text(title).translate(_missing())
    draw.text((cx, top + 108), name, anchor="mm", fill="#ffffff", stroke_width=3, stroke_fill="#0a0d18", font=_fit(draw, name, _display, 76, room - 20, 40))
    text = shape_persian_text(under)
    draw.text((cx, top + 180), text, anchor="mm", fill="#aab4cc" if dim else color, stroke_width=2, stroke_fill="#0a0d18", font=_fit(draw, text, _bold, 34, room - 20))
    text = shape_persian_text(line)
    font = _fit(draw, text, _bold, 34, room - 60)
    half = round(draw.textlength(text, font=font)) // 2 + 24
    draw.rounded_rectangle((cx - half, top + 222, cx + half, top + 284), radius=31, fill="#8d93a5" if dim else "#ffd676", outline=None if dim else "#fff0bf", width=2)
    draw.text((cx, top + 253), text, anchor="mm", fill="#3a2503" if not dim else "#11141f", font=font)
    if corner:
        _pill(draw, W - 44 if right else 44, y + 22, corner, right=right, ink="#3a2503", fill="#ffd676", line="#fff0bf", size=28)


def render_week(cards: list[dict], heading: str = "اسکین‌های این هفته") -> str:
    """«اسکین‌های این هفته»: one wide band per exclusive, its whole picture beside its name.
    `cards`: [{key, name, species, line}]."""
    top, band, gap = 150, 330, 14
    height = top + len(cards) * (band + gap) + 26

    def paint():
        from PIL import Image

        canvas = Image.new("RGB", (W, height), (7, 9, 18))
        for i, card in enumerate(cards):
            _band(canvas, top + i * (band + gap), band, i % 2 == 0, card["key"], card["name"], f"انحصاری {card['species']}", card["line"])
        _title(canvas, heading, 76, "#ffcf6b")
        return canvas

    return _save("skin_week_", (cards, heading, [_mtime(c["key"]) for c in cards]), paint)


def render_duel(sides: list[dict], votes: list[int] | None = None, winner: int | None = None) -> str:
    """«نبرد اسکین»: two looks, one above the other. `votes` = the result card (the loser goes dark).
    `sides`: [{key, name, lab, serial}]."""
    top, band, gap = 150, 420, 24

    def paint():
        from PIL import Image, ImageDraw

        canvas = Image.new("RGB", (W, top + 2 * band + gap + 26), (7, 9, 18))
        for i, side in enumerate(sides):
            _band(canvas, top + i * (band + gap), band, i == 0, side["key"], side["name"], _lab(side['lab']),
                  f"{votes[i]} رأی" if votes else "انحصاری" if skins.is_exclusive(side["key"]) else "اسکین معمولی",
                  corner="برنده" if votes and winner == i else f"شماره {side['serial']}" if side["serial"] else "",
                  dim=bool(votes) and winner is not None and winner != i, gold=bool(votes) and winner == i)
        _title(canvas, "مساوی شد" if votes and winner is None else "برنده معلوم شد" if votes else "نبرد اسکین", 76, "#ffcf6b" if votes else "#ff6b8a")
        draw, cx, cy = ImageDraw.Draw(canvas), W // 2, top + band + gap // 2
        for r, fill in ((62, "#070912"), (54, "#ffd676"), (47, "#141a2c")):   # the stone between them
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
        draw.text((cx, cy + 1), "VS", anchor="mm", fill="#ffe9a8", font=_bold(44))
        return canvas

    return _save("skin_duel_", (sides, votes, winner, [_mtime(s["key"]) for s in sides]), paint)


def _summon(name: str, width: int):
    """A picture of «گردونه‌ی اسکین» (design/summon_wheel.html), shared with the Mini App."""
    from PIL import Image

    from game.media import BASE_DIR

    with Image.open(BASE_DIR / f"telgame_site/mini/static/img/summon_{name}.webp") as src:
        im = src.convert("RGBA")
    return im.resize((width, round(im.height * width / im.width)), Image.Resampling.LANCZOS)


def _wheel_disc(size: int, arts: list[str], won: set[int]):
    """What turns: the coloured disc with its eight pictures, the taken ones dark."""
    import math

    from PIL import Image, ImageDraw

    at = lambda r, deg: (size / 2 + size * r * math.sin(math.radians(deg)), size / 2 - size * r * math.cos(math.radians(deg)))   # noqa: E731
    disc = _summon("disc", size)
    if won:
        dark = Image.new("RGBA", disc.size)
        pen = ImageDraw.Draw(dark)
        for i in won:
            pen.polygon([at(.15, i * 45 - 22), *[at(.436, i * 45 + d) for d in range(-22, 23)], at(.15, i * 45 + 22)], fill=(20, 6, 12, 205))
        disc.alpha_composite(dark)
    for i, name in enumerate(arts):
        im = _summon(name, round(size * (.205 if i == 0 else .18)))
        if i in won:
            im.putalpha(im.getchannel("A").point(lambda v: v // 4))
        im = im.rotate(-45 * i, Image.Resampling.BICUBIC, expand=True)
        x, y = at(.316, i * 45)
        disc.alpha_composite(im, (round(x - im.width / 2), round(y - im.height / 2)))
    return disc


def _wheel_frame(size: int, lamps: int):
    """What stands still over it: rim, lamps, the golden middle (`lamps` 0/1: which ones are lit)."""
    import math

    from PIL import Image, ImageDraw, ImageFilter

    top = _summon("rim", size)
    glow_layer = Image.new("RGBA", top.size)
    pen, dots = ImageDraw.Draw(glow_layer), []
    for i in range(24):
        if i % 2 == lamps:
            x, y = size / 2 + size * .462 * math.sin(math.radians(i * 15)), size / 2 - size * .462 * math.cos(math.radians(i * 15))
            dots.append((x, y))
            pen.ellipse((x - size * .02, y - size * .02, x + size * .02, y + size * .02), fill=(255, 190, 50, 255))
    top.alpha_composite(glow_layer.filter(ImageFilter.GaussianBlur(size * .009)))
    pen = ImageDraw.Draw(top)
    for x, y in dots:
        pen.ellipse((x - size * .0105, y - size * .0105, x + size * .0105, y + size * .0105), fill="#fff6c8")
    pen.ellipse((*(size * .355,) * 2, *(size * .645,) * 2), fill="#f6bf45", outline="#fff0b8", width=max(2, size // 160))
    pen.ellipse((*(size * .375,) * 2, *(size * .625,) * 2), fill="#ffd968")
    return top


def draw_summon_wheel(size: int, arts: list[str], won: set[int]):
    """The golden wheel standing still (RGBA, `size` wide)."""
    from PIL import Image

    disc = _wheel_disc(size, arts, won)
    disc.alpha_composite(_wheel_frame(size, 0))
    pin = _summon("pin", round(size * .13))
    full = Image.new("RGBA", (size, size + round(size * .05)))
    full.alpha_composite(disc, (0, round(size * .05)))
    full.alpha_composite(pin, ((size - pin.width) // 2, 0))
    return full


SPIN_SECONDS, HOLD_SECONDS = 2.6, 4.0   # turning, then standing on the prize (the chat plays a video in a loop)


def render_spin(arts: list[str], won: set[int], cell: int, name: str) -> str | None:
    """The video of ONE spin: this player's own wheel (what they took is dark) turning until the pointer
    stands on what really came out → path, or None where no encoder is installed."""
    try:
        import imageio_ffmpeg
    except ImportError:
        return None
    import os
    import subprocess

    from PIL import Image

    from game.media import CACHE_DIR, shape_persian_text

    digest = hashlib.sha1(repr((1, arts, sorted(won), cell, name)).encode()).hexdigest()[:20]
    path = CACHE_DIR / f"skin_spin_{digest}.mp4"
    if path.exists():
        return str(path)
    size, wheel, fps = 540, 480, 25
    left, top = (size - wheel) // 2, 26
    height = top + wheel + 74
    back = _rays(1080, height * 2, 540, (top + wheel // 2) * 2).resize((size, height), Image.Resampling.LANCZOS)
    disc, frames = _wheel_disc(wheel, arts, won), [_wheel_frame(wheel, k) for k in (0, 1)]
    pin = _summon("pin", round(wheel * .13))
    end = 360 * 4 + (-45 * cell) % 360 + (cell * 7 + len(won) * 5) % 21 - 10   # a wheel never stops dead centre
    turning = round(SPIN_SECONDS * fps)

    def scene(turn: float, lamps: int, title: bool = False):
        im = back.copy()
        face = disc.rotate(-turn, Image.Resampling.BILINEAR)
        face.alpha_composite(frames[lamps])
        im.paste(face, (left, top), face)
        im.paste(pin, ((size - pin.width) // 2, top - round(wheel * .05)), pin)
        if title:
            from PIL import ImageDraw

            pen, text = ImageDraw.Draw(im), shape_persian_text(name)
            pen.text((size // 2, height - 38), text, anchor="mm", fill="#ffe9a8", stroke_width=3, stroke_fill="#3a1204", font=_fit(pen, text, _bold, 40, size - 50))
        return im.tobytes()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(f".{os.getpid()}.{digest[:6]}.part.mp4")
    run = subprocess.Popen([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size}x{height}",
                            "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-threads", "1", "-crf", "28", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", "-an", str(draft)], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for i in range(turning):
            run.stdin.write(scene(end * (1 - (1 - i / (turning - 1)) ** 2.6), i // 3 % 2))
        still = [scene(end, k, True) for k in (0, 1)]
        for i in range(round(HOLD_SECONDS * fps)):
            run.stdin.write(still[i // 5 % 2])
        run.stdin.close()
        if run.wait(20):
            return None
        draft.replace(path)
    except (OSError, subprocess.TimeoutExpired):
        run.kill()
        return None
    finally:
        draft.unlink(missing_ok=True)
    return str(path)


def _rays(width: int, height: int, cx: int, cy: int):
    """The golden light behind a prize."""
    import math

    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    base = Image.new("RGB", (width // 4, height // 4), "#4a0620")
    light = Image.radial_gradient("L").resize((round(height * .38),) * 2).point(lambda v: max(0, 255 - round(v * 1.4)))
    spot = Image.new("L", base.size)
    spot.paste(light, (cx // 4 - light.width // 2, cy // 4 - light.height // 2))
    base = Image.composite(Image.new("RGB", base.size, "#f0a01e"), base, spot.point(lambda v: round(v * .9))).resize((width, height), Image.Resampling.BICUBIC)
    beams = Image.new("L", (width, height))
    pen = ImageDraw.Draw(beams)
    for deg in range(0, 360, 24):
        pen.polygon([(cx, cy), *[(cx + 2 * height * math.sin(math.radians(deg + d)), cy - 2 * height * math.cos(math.radians(deg + d))) for d in (0, 9)]], fill=150)
    beams = ImageChops.multiply(beams.filter(ImageFilter.GaussianBlur(2)), spot.resize((width, height), Image.Resampling.BICUBIC).point(lambda v: 60 + v * 3 // 4))
    base.paste(Image.new("RGB", base.size, "#fff0b4"), (0, 0), beams)
    return base


def _gold_text(canvas, text: str, y: int, size: int) -> None:
    from PIL import Image, ImageDraw

    from game.media import shape_persian_text

    text = shape_persian_text(text).translate(_missing())
    draw = ImageDraw.Draw(canvas)
    font = _fit(draw, text, _display, size, W - 120, 40)
    draw.text((W // 2, y + 5), text, anchor="mm", fill="#2c0c02", font=font, stroke_width=6, stroke_fill="#2c0c02")
    mask = Image.new("L", canvas.size)
    ImageDraw.Draw(mask).text((W // 2, y), text, anchor="mm", fill=255, font=font)
    shade = Image.linear_gradient("L").resize((canvas.width, size + 20))
    gold = Image.new("RGB", canvas.size, "#ffd968")
    gold.paste(Image.composite(Image.new("RGB", shade.size, "#e39c1c"), Image.new("RGB", shade.size, "#fff6cf"), shade), (0, y - size // 2 - 10))
    canvas.paste(gold, (0, 0), mask)


def render_wheel(st: dict) -> str:
    """«گردونه‌ی اسکین» in the bot: the whole kaiju and the golden wheel under it, as in the Mini App (`st`: skin_wheel.state)."""
    arts, won = [c["art"] for c in st["cells"]], {c["i"] for c in st["cells"] if c["won"] and not c["skin"]}

    def paint():
        from PIL import Image, ImageDraw

        from game.media import KAIJU_DIR

        size, w = 760, 660
        canvas = _rays(W, 1420, W // 2, 1010)
        with Image.open(KAIJU_DIR / f"{st['key']}.jpg") as src:
            im = src.convert("RGB")
        im = im.resize((w, round(im.height * w / im.width)), Image.Resampling.LANCZOS)
        mask = Image.new("L", im.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=36, fill=255)
        left = (W - w) // 2
        ImageDraw.Draw(canvas).rounded_rectangle((left - 9, 21, left + w + 8, 30 + im.height + 8), radius=44, fill="#ffd76a", outline="#6b3d04", width=2)
        canvas.paste(im, (left, 30), mask)
        _gold_text(canvas, st["name"], 30 + im.height + 58, 78)
        wheel = draw_summon_wheel(size, arts, won)
        canvas.paste(wheel, ((W - size) // 2, 1420 - wheel.height - 14), wheel)
        middle = 1420 - 14 - size // 2
        for text, dy, n in ((str(min(st["n"] + 1, st["of"])), -18, 84), (f"از {st['of']}", 46, 38)):
            from game.media import shape_persian_text

            ImageDraw.Draw(canvas).text((W // 2, middle + dy), shape_persian_text(text), anchor="mm", fill="#481f02", font=_bold(n))
        return canvas

    return _save("skin_wheel_", (st["key"], st["name"], arts, sorted(won), st["n"], _mtime(st["key"])), paint)


def render_prize(art: str, text: str) -> str:
    """What came out of the wheel: its picture in golden light."""
    def paint():
        canvas = _rays(W, 1000, W // 2, 440)
        im = _summon(art, 520)
        canvas.paste(im, ((W - 520) // 2, 180), im)
        _gold_text(canvas, "از گردونه دراومد!", 96, 60)
        _gold_text(canvas, text, 830, 104)
        return canvas

    return _save("skin_prize_", (art, text), paint)


def render_comeback(creature) -> str:
    """«هدیه‌ی برگشت»: the player's own kaiju, whole, and the lucky egg waiting under it."""
    import os

    from game.media import DROPS_DIR, KAIJU_DIR, get_creature_image_path

    path = get_creature_image_path(creature, bare=True)
    art = os.path.relpath(path, KAIJU_DIR).replace(os.sep, "/")[: -len(".jpg")]
    high = 1300

    def paint():
        from PIL import Image, ImageDraw, ImageFilter

        canvas = _canvas(art, "#ffc23d", high, high - 190)
        # the egg in a round golden window
        d, cx, cy = 280, W // 2, high - 350
        with Image.open(DROPS_DIR / "drop_egg.jpg") as src:
            egg = src.convert("RGB").crop((150, 0, 1010, 860)).resize((d, d), Image.Resampling.LANCZOS)
        glow_ = Image.new("L", (W // 4, high // 4))
        ImageDraw.Draw(glow_).ellipse(((cx - 200) // 4, (cy - 200) // 4, (cx + 200) // 4, (cy + 200) // 4), fill=210)
        canvas.paste(Image.new("RGB", canvas.size, "#ffb52e"), (0, 0), glow_.filter(ImageFilter.GaussianBlur(9)).resize(canvas.size, Image.Resampling.BICUBIC))
        mask = Image.new("L", (d * 2, d * 2))
        ImageDraw.Draw(mask).ellipse((0, 0, d * 2 - 1, d * 2 - 1), fill=255)
        canvas.paste(egg, (cx - d // 2, cy - d // 2), mask.resize((d, d), Image.Resampling.LANCZOS))
        ImageDraw.Draw(canvas).ellipse((cx - d // 2 - 5, cy - d // 2 - 5, cx + d // 2 + 5, cy + d // 2 + 5), outline="#ffe39a", width=8)
        _title(canvas, f"{creature.name} منتظرته!", high - 150, "#ffc23d")
        _gold_text(canvas, "یه تخم شانسی برات نگه داشته", high - 66, 52)
        return canvas

    return _save("comeback_", (art, creature.name, _mtime(art)), paint)


def render_hall(cells: list[dict], group: str) -> str:
    """«تالار اسکین»: the exclusives of a group's members, framed on one wall.
    `cells`: [{key, name, lab, serial, count}], up to six."""
    cols = 1 if len(cells) == 1 else 2
    w = (W - 40 - 20 * (cols - 1)) // cols
    art_h, foot = w * 3 // 4, 132
    lines = -(-len(cells) // cols)
    height = 210 + lines * (art_h + foot + 20) + 10

    def paint():
        from PIL import Image, ImageDraw, ImageFilter, ImageOps

        from game.media import KAIJU_DIR, shape_persian_text

        canvas = Image.new("RGB", (W, height), (7, 9, 18))
        for i, cell in enumerate(cells):
            alone = cols == 2 and i == len(cells) - 1 and i % 2 == 0   # an odd last one hangs in the middle
            x = (W - w) // 2 if alone or cols == 1 else W - 20 - w if i % 2 == 0 else 20
            y, color = 210 + i // cols * (art_h + foot + 20), glow(cell["key"])
            with Image.open(KAIJU_DIR / f"{cell['key']}.jpg") as src:
                src.draft("RGB", (w, art_h))
                im = ImageOps.fit(src.convert("RGB"), (w, art_h), method=Image.Resampling.LANCZOS)
            frame = im.resize((64, 48)).filter(ImageFilter.GaussianBlur(6)).resize((w, art_h + foot), Image.Resampling.BICUBIC)
            frame = Image.blend(frame, Image.new("RGB", frame.size, (6, 8, 16)), .68)
            frame.paste(im, (0, 0))
            mask = Image.new("L", frame.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, art_h + foot - 1), radius=28, fill=255)
            canvas.paste(frame, (x, y), mask)
            draw = ImageDraw.Draw(canvas)
            draw.line((x, y + art_h, x + w - 1, y + art_h), fill=color, width=3)
            draw.rounded_rectangle((x, y, x + w - 1, y + art_h + foot - 1), radius=28, outline=color, width=4)
            name = shape_persian_text(cell["name"]).translate(_missing())
            draw.text((x + w // 2, y + art_h + 44), name, anchor="mm", fill="#ffffff", stroke_width=2, stroke_fill="#0a0d18", font=_fit(draw, name, _display, 54, w - 40, 30))
            who = shape_persian_text(cell["lab"] + (f" · {cell['count']} انحصاری" if cell["count"] > 1 else ""))
            draw.text((x + w // 2, y + art_h + 97), who, anchor="mm", fill="#ffdc8c", font=_fit(draw, who, _bold, 30, w - 40, 18))
            if cell["serial"]:
                _pill(draw, x + 18, y + 18, f"شماره {cell['serial']}", ink="#3a2503", fill="#ffd676", line="#fff0bf", size=26)
        _title(canvas, "تالار اسکین", 84, "#ffcf6b")
        draw = ImageDraw.Draw(canvas)
        title = shape_persian_text(" ".join(group.split())[:48])
        draw.text((W // 2, 168), title, anchor="mm", fill="#c7d2ee", font=_fit(draw, title, _bold, 34, W - 120))
        return canvas

    return _save("skin_hall_", (cells, group, [_mtime(c["key"]) for c in cells]), paint)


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

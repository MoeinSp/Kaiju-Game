"""Result images and message-scoped caption navigation for group fights."""
import asyncio
import html
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.error import BadRequest

log = logging.getLogger(__name__)


def fighter_key(creature):
    from game.media import KAIJU_DIR, get_creature_stage
    from game.skins import active, species
    slug = species(creature)
    if not slug:
        return None
    for key in (active(creature), f"{slug}_star{creature.star_level}",
                f"{slug}_stage{get_creature_stage(creature.level)}", f"{slug}_base"):
        if key and (KAIJU_DIR / (key + ".jpg")).is_file():
            return key
    return None


# ── the layers every card shares ─────────────────────────────────────────────
# A card used to take 0.3-0.5 s on the server, nearly all of it work that is the same every time:
# blurring the lightning, building the shadows, opening and shrinking the two portraits. Those are
# kept now, so a fight only draws its own names and numbers. Cached images are never drawn on.
_W, _MID, _BASE_H, _REPORT_H = 1200, 600, 480, 608
_SCENE_W = 654
_SEAM = 40       # the two scenes blend over this much, the kaiju themselves stay clear of it


@lru_cache(maxsize=32)   # ~1 MB each
def _scene(path, right, _mtime):
    """One portrait at card size with the WHOLE kaiju in it (owner, 2026-12-23: wings and horns were cut
    by the crop and by the join); the scene goes on around it as a soft copy of itself. `right` = it
    stands in the right half. `_mtime` drops the copy when the picture file is replaced."""
    from PIL import Image, ImageFilter

    with Image.open(path) as src:
        im = src.convert("RGB")
    room = _MID - _SEAM // 2
    k = min(room / im.width, _BASE_H / im.height)
    w, h = round(im.width * k), round(im.height * k)
    out = im.resize((_SCENE_W // 6, _BASE_H // 6), Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(4)).resize((_SCENE_W, _BASE_H), Image.Resampling.BICUBIC)
    soft = Image.new("L", (w, h), 0)
    soft.paste(255, (22, 14 if h < _BASE_H else 0, w - 22, h - 14 if h < _BASE_H else h))
    soft = soft.filter(ImageFilter.GaussianBlur(9))
    x = (room - w) // 2 + (_SCENE_W - room if right else 0)
    out.paste(im.resize((w, h), Image.Resampling.LANCZOS), (x, (_BASE_H - h) // 2), soft)
    return out


def _portrait(key, right):
    from game.media import KAIJU_DIR

    path = KAIJU_DIR / (key + ".jpg")
    return _scene(str(path), right, path.stat().st_mtime_ns)


@lru_cache(maxsize=1)
def _join_mask():
    """The right portrait fades in over the left one."""
    from PIL import Image

    mask = Image.new("L", (_SCENE_W, _BASE_H), 255)
    mask.paste(Image.linear_gradient("L").rotate(90).resize((108, _BASE_H)), (0, 0))
    return mask


@lru_cache(maxsize=1)
def _edge_mask():
    from PIL import Image

    edge = Image.new("L", (1, _BASE_H))
    edge.putdata([min(255, y*8, (_BASE_H-1-y)*8) for y in range(_BASE_H)])
    return edge.resize((_W, _BASE_H))


@lru_cache(maxsize=4)   # won / lost × with / without the report
def _light(won, with_report):
    """(the shadows and the glowing bolt as one overlay, the bolt's points, the sparks)."""
    import random
    from PIL import Image, ImageDraw, ImageFilter

    height = _REPORT_H if with_report else _BASE_H
    # Feather only the label areas. The two illustrations meet without a gutter.
    shadow = Image.new("L", (1, height))
    if with_report:
        shadow.putdata([round(223 * min(1, max(0, (152-y)/95)) +
                              235 * min(1, max(0, (y-404)/136))) for y in range(height)])
    else:
        shadow.putdata([round(205 * max(0, 1-y/110)**1.5 + 238 * max(0, (y-333)/146)**1.6)
                        for y in range(height)])
    overlay = Image.new("RGBA", (_W, height), (4, 7, 18, 0))
    overlay.putalpha(shadow.resize((_W, height)))
    accent = "#68ffdb" if won else "#ff586e"
    rng = random.Random(31)
    light = Image.new("RGBA", (_W, height))
    fx = ImageDraw.Draw(light)
    seam = [(_MID + round(22 - y*.09) + rng.randint(-9, 9), y) for y in range(0, height+14, 14)]
    fx.line(seam, fill=accent, width=17)
    for x, y in seam[::2]:
        fx.line([(x, y), (x+20, y-18), (x+12, y-17), (x+43, y-51)], fill=accent, width=3)
    for radius in (24, 6):
        overlay = Image.alpha_composite(overlay, light.filter(ImageFilter.GaussianBlur(radius)))
    sparks = []
    for _ in range(85):
        x, y = _MID + rng.randint(-76, 76), rng.randrange(height)
        sparks.append(((x, y, x+2, y-rng.randint(1, 7)), rng.choice([accent, "#ffe6b4"])))
    return overlay.convert("RGB"), overlay.getchannel("A"), seam, sparks


@lru_cache(maxsize=8)
def _icon(key):
    from PIL import Image
    from game.media import ASSETS_DIR

    with Image.open(ASSETS_DIR / "report_icons" / (key + ".png")) as src:
        return src.convert("RGBA").resize((44, 44), Image.Resampling.LANCZOS)


_warmer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="group-card")


def _warm(keys):
    try:
        for right, key in enumerate(keys):
            if key:
                _portrait(key, bool(right))
        for won in (True, False):
            _light(won, True)
    except Exception:  # noqa: BLE001 — only a head start; the card itself reports a real problem
        log.debug("group card warm-up failed", exc_info=True)


def warm(*creatures):
    """Get the portraits ready while the player is still reading the «حمله» card. Never waits."""
    try:
        keys = [fighter_key(c) for c in creatures if c is not None]
        _warmer.submit(_warm, keys)
    except Exception:  # noqa: BLE001
        log.debug("group card warm-up skipped", exc_info=True)


def render(keys, won, report=None):
    """Defender left, attacker right. Keep the centre of each portrait clear."""
    from PIL import Image, ImageDraw, ImageFilter
    from game.media import _load_ui_font, shape_persian_text
    from game.skin_card import glow as skin_light
    from game.skins import EXCLUSIVES, is_exclusive, slug_of

    won = bool(won)
    width, height, mid = _W, _BASE_H, _MID
    canvas = Image.new("RGB", (width, height))
    canvas.paste(_portrait(keys[0], False))
    canvas.paste(_portrait(keys[1], True), (546, 0), _join_mask())

    if report:
        # Extend the scenery rather than cropping the kaiju to make room for the HUD.
        # Blurred at a quarter of the size: the same soft strip for a fraction of the work.
        base = canvas
        height = _REPORT_H
        canvas = (base.resize((width//4, height//4), Image.Resampling.BOX)
                  .filter(ImageFilter.GaussianBlur(3)).resize((width, height), Image.Resampling.BILINEAR))
        canvas.paste(base, (0, 64), _edge_mask())
    glow, glow_mask, seam, sparks = _light(won, bool(report))
    canvas.paste(glow, (0, 0), glow_mask)
    accent = "#68ffdb" if won else "#ff586e"
    draw = ImageDraw.Draw(canvas)
    draw.line(seam, fill="#fff8d9", width=3)
    for points, color in sparks:
        draw.line(points, fill=color, width=1)

    def label(x, y, text, size, color):
        draw.text((x, y), shape_persian_text(text), anchor="mm", fill=color,
                  font=_load_ui_font(size, bold=True, persian=True), stroke_width=2, stroke_fill="#080c19")

    def identity(text, x, y, size, color, anchor):
        text = " ".join(text.split())[:64]
        font = _load_ui_font(size, bold=True, persian=True)
        while text and draw.textlength(shape_persian_text(text), font=font) > 324:
            text = text[:-2] + "…" if len(text) > 1 else ""
        draw.text((x, y), shape_persian_text(text), anchor=anchor, font=font, fill=color,
                  stroke_width=2, stroke_fill="#080c19")

    if report:
        icons = {key: _icon(key) for key in ("gold", "dna", "power")}
    for index, x in enumerate((290, 910)):
        winner = bool(index) == bool(won)
        tint = "#6bffce" if winner else "#ff7789"
        role = "مهاجم" if index else "مدافع"
        if report:
            name, alliance, power = report["players"][index]
            left = 1174 if index else 26
            anchor = "rm" if index else "lm"
            identity(name or "آزمایشگاه", left, 35, 33, "#ffffff", anchor)
            identity(alliance or "بدون اتحاد", left, 78, 26, "#ffda88", anchor)
            if keys[index] and is_exclusive(keys[index]):   # the exclusive it wears, by name: everybody in the group reads this card
                identity(f"اسکین {EXCLUSIVES[slug_of(keys[index])]}", left, 118, 26, skin_light(keys[index]), anchor)
            column = 742 if index else 458
            label(column, 34, role, 26, "#fff3d4")
            canvas.paste(icons["power"], (column+51, 54), icons["power"])
            number = f"{power:,}"
            size = 29
            while size > 14 and draw.textlength(number, font=_load_ui_font(size, bold=True, persian=True)) > 136:
                size -= 1
            label(column-23, 78, number, size, "#bdeaff")
            for key, offset in (("gold", -120), ("dna", 120)):
                value = report[key]
                sign = ("+" if index else "−") if value else ""
                color = ("#6bffce" if index else "#ff7180") if value else "#e2e8f1"
                canvas.paste(icons[key], (x+offset-98, 537), icons[key])
                label(x+offset+22, 560, f"{sign}{value:,}", 32, color)
        else:
            label(x, 35, role, 28, "#ffffff")
        y = 486 if report else 425
        label(x, y, "پیروزی" if winner else "شکست", 44, tint)
        for side in (-1, 1):
            draw.polygon([(x+side*87,y),(x+side*102,y-4),(x+side*195,y),(x+side*102,y+4)], fill=tint)
        if winner:
            draw.polygon([(x-26,y-53),(x-22,y-31),(x+22,y-31),(x+26,y-53),(x+11,y-42),
                          (x,y-60),(x-11,y-42)], fill="#ffd276", outline="#724219", width=2)
    # The lightning shield sits below the portraits, away from faces.
    cy = 466 if report else 390
    for r, color in [(52, "#100f1c"), (48, accent), (42, "#101626")]:
        draw.polygon([(mid,cy-r),(mid+r,cy-r//2),(mid+int(.84*r),cy+r//3),
                      (mid,cy+r),(mid-int(.84*r),cy+r//3),(mid-r,cy-r//2)], fill=color)
    draw.polygon([(610,cy-35),(579,cy+5),(597,cy+4),(589,cy+34),(621,cy-8),(603,cy-6)], fill=accent)
    out = BytesIO()
    canvas.save(out, format="JPEG", quality=93, subsampling=0)
    return out.getvalue()


def pages(text):
    from game.ui import visible_len

    if visible_len(text) <= 1000:   # what Telegram counts: the tags are free (one divider line alone is 700 characters of them)
        return [text]
    # Long logs may span multiple HTML tags. Paginate plain lines, escaping each page.
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    parts = []
    while plain:
        end = min(len(plain), 850)
        while len(plain[:end].encode("utf-16-le")) > 1900:
            end -= 1
        if end < len(plain):
            split = plain.rfind(chr(10), 0, end)
            if split > end//2:
                end = split+1
        parts.append(html.escape(plain[:end]))
        plain = plain[end:]
    return parts


def page_view(record, owner, mode, page):
    data = record[mode]
    buttons = []
    for i, label in ((page-1,"قبلی"),(page+1,"بعدی")):
        if 0 <= i < len(data):
            buttons.append(InlineKeyboardButton(label, callback_data=f"gatk_{mode}:{owner}:{i}"))
    rows = [buttons] if buttons else []
    other, label = ("detail","جزئیات نبرد") if mode=="sum" else ("sum","بازگشت")
    if record[other]:
        rows.append([InlineKeyboardButton(label,callback_data=f"gatk_{other}:{owner}:0")])
    return data[page], InlineKeyboardMarkup(rows) if rows else None


def message_key(query):
    return f"{query.message.chat_id}:{query.message.message_id}"


async def publish(query, context, owner, summary, detail, keys):
    if not keys or not all(keys[:2]):
        return False
    try:
        started = time.perf_counter()
        jpg = await asyncio.to_thread(render, keys[:2], keys[2], *keys[3:4])
        drawn = time.perf_counter()
        record = {"sum":pages(summary), "detail":pages(detail) if detail else []}
        caption, keyboard = page_view(record,owner,"sum",0)
        await query.edit_message_media(
            media=InputMediaPhoto(media=jpg,caption=caption,parse_mode="HTML"),reply_markup=keyboard)
        log.info("group card: drawn in %d ms, sent in %d ms",
                 (drawn - started) * 1000, (time.perf_counter() - drawn) * 1000)
    except Exception:
        log.warning("Group card unavailable, keeping the text report",exc_info=True)
        return False
    cache = context.user_data.setdefault("group_cards", {})
    cache[message_key(query)] = record
    while len(cache)>20:
        cache.pop(next(iter(cache)))
    return True


async def navigate(update, context):
    query = update.callback_query
    mode, owner, page = query.data.split(":")
    if int(owner) != update.effective_user.id:
        return await query.answer("این گزارش مال تو نیست.",show_alert=True)
    record = context.user_data.get("group_cards",{}).get(message_key(query))
    mode = mode[5:]
    if not record or int(page) >= len(record[mode]):
        return await query.answer("این گزارش قدیمی شده.",show_alert=True)
    await query.answer()
    text, keyboard = page_view(record,owner,mode,int(page))
    try:
        await query.edit_message_caption(caption=text,parse_mode="HTML",reply_markup=keyboard)
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise

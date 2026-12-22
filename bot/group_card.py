"""Result images and message-scoped caption navigation for group fights."""
import asyncio
import html
import logging
import re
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


def render(keys, won, report=None):
    """Defender left, attacker right. Keep the centre of each portrait clear."""
    import random
    from PIL import Image, ImageDraw, ImageOps, ImageFilter
    from game.media import ASSETS_DIR, KAIJU_DIR, _load_ui_font, shape_persian_text

    width, height, mid = 1200, 480, 600
    canvas = Image.new("RGB", (width, height))
    fade = Image.linear_gradient("L").rotate(90).resize((108, height))
    for index, key in enumerate(keys):
        with Image.open(KAIJU_DIR / (key + ".jpg")) as src:
            scene = ImageOps.fit(src.convert("RGB"), (654, height), method=Image.Resampling.LANCZOS)
        if index:
            mask = Image.new("L", scene.size, 255)
            mask.paste(fade, (0, 0))
            canvas.paste(scene, (546, 0), mask)
        else:
            canvas.paste(scene)

    if report:
        # Extend the scenery rather than cropping the kaiju to make room for the HUD.
        base = canvas
        height = 608
        canvas = base.resize((width, height)).filter(ImageFilter.GaussianBlur(12))
        edge = Image.new("L", (1, base.height))
        edge.putdata([min(255, y*8, (base.height-1-y)*8) for y in range(base.height)])
        canvas.paste(base, (0, 64), edge.resize(base.size))
    # Feather only the label areas. The two illustrations meet without a gutter.
    shadow = Image.new("L", (1, height))
    shadow.putdata([round(205 * max(0, 1-y/110)**1.5 + 238 * max(0, (y-333)/146)**1.6)
                    for y in range(height)])
    if report:
        shadow.putdata([round(223 * min(1, max(0, (152-y)/95)) +
                              235 * min(1, max(0, (y-404)/136))) for y in range(height)])
    canvas.paste((4, 7, 18), (0, 0, width, height), shadow.resize(canvas.size))
    accent = "#68ffdb" if won else "#ff586e"
    rng = random.Random(31)
    light = Image.new("RGBA", canvas.size)
    fx = ImageDraw.Draw(light)
    seam = [(mid + round(22 - y*.09) + rng.randint(-9, 9), y) for y in range(0, height+14, 14)]
    fx.line(seam, fill=accent, width=17)
    for x, y in seam[::2]:
        fx.line([(x, y), (x+20, y-18), (x+12, y-17), (x+43, y-51)], fill=accent, width=3)
    for radius in (24, 6):
        glow = light.filter(ImageFilter.GaussianBlur(radius))
        canvas.paste(glow, mask=glow.getchannel("A"))
    draw = ImageDraw.Draw(canvas)
    draw.line(seam, fill="#fff8d9", width=3)
    for _ in range(85):
        x, y = mid + rng.randint(-76, 76), rng.randrange(height)
        draw.line((x,y,x+2,y-rng.randint(1,7)), fill=rng.choice([accent, "#ffe6b4"]), width=1)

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
        icons = {}
        for key in ("gold", "dna", "power"):
            with Image.open(ASSETS_DIR / "report_icons" / (key + ".png")) as src:
                icons[key] = src.convert("RGBA").resize((44, 44), Image.Resampling.LANCZOS)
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
    if len(text.encode("utf-16-le")) <= 2000:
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
        jpg = await asyncio.to_thread(render, keys[:2], keys[2], *keys[3:4])
        record = {"sum":pages(summary), "detail":pages(detail) if detail else []}
        caption, keyboard = page_view(record,owner,"sum",0)
        await query.edit_message_media(
            media=InputMediaPhoto(media=jpg,caption=caption,parse_mode="HTML"),reply_markup=keyboard)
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

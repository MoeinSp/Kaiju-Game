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


def render(keys, won):
    from PIL import Image, ImageDraw, ImageOps, ImageFilter
    from game.media import KAIJU_DIR, _load_ui_font, shape_persian_text
    canvas = Image.new("RGB", (1100, 508), "#0b1325")
    draw = ImageDraw.Draw(canvas)
    gold, green, red = "#ffd480", "#60ffcd", "#ff687b"
    for idx, key in enumerate(keys):
        x = 622 if idx else 0
        win = won == bool(idx)
        shade = green if win else red
        with Image.open(KAIJU_DIR / (key + ".jpg")) as src:
            art = src.convert("RGB")
            canvas.paste(ImageOps.fit(art, (478,508)).filter(ImageFilter.GaussianBlur(24)).point(
                [int(v*.32) for v in range(256)]*3), (x,0))
            pic = ImageOps.contain(art, (478,358))
            canvas.paste(pic, (x+(478-pic.width)//2,72+(358-pic.height)//2))
        draw.rectangle((x, 430, x+477, 435), fill=shade)
        font = _load_ui_font(33, bold=True, persian=True)
        for label, y, color in [(("مهاجم" if idx else "مدافع"),36,"white"),
                                (("پیروزی" if win else "شکست"),470,shade)]:
            draw.text((x+239,y),shape_persian_text(label),font=font,anchor="mm",fill=color)
    draw.polygon([(550,171),(612,206),(612,284),(550,322),(488,284),(488,206)],
                 fill="#1e2943",outline=gold,width=5)
    draw.text((550,244),"VS",anchor="mm",font=_load_ui_font(54, bold=True),fill=gold)
    out = BytesIO()
    canvas.save(out,format="JPEG",quality=90)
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
        jpg = await asyncio.to_thread(render, keys[:2], keys[2])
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

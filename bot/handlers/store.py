"""«فروشگاه»: one short menu of categories, the same in a group and in the DM (owner, 2027-01-01).

It used to be one long list of every kaiju, pack, food and card in a group, and eight sections in the DM.
Now the first screen has five buttons; `store:<category>` opens one shelf, and every shelf goes back to it.
"""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bio_lab.repository import get_or_create_user
from bot.buttons import NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import run_db, send_screen
from game import constants
from game.emoji import get_emoji

CATEGORIES = ("kaiju", "food", "packs", "guard", "skin")
# the sections of the menu that stand on a shelf: (action, label, emoji key)
_SECTIONS = {
    "kaiju": (("biocrate", "باکس ژنتیکی", "btn_biocrate"), ("diamond_box", "باکس الماسی", "btn_diamond_box")),
    "guard": (("shield_shop", "حفاظ", "btn_shield"), ("subscription", "اشتراک VIP", "btn_vip")),
    "skin": (("skin_wheel", "گردونه‌ی اسکین", "btn_skin_wheel"), ("blackmarket", "کیمیاگری", "btn_alchemy")),
}
_TITLES = {"kaiju": ("کایجو و باکس", "btn_creature"), "food": ("غذا و سرعت", "btn_feed"), "packs": ("بسته‌های ویژه", "btn_shop"),
           "guard": ("حفاظ و VIP", "btn_shield"), "skin": ("اسکین و کیمیاگری", "btn_skin")}
_ABOUT = {"shield_shop": "🛡 حفاظ جلوی غارت آرنا و «اتک» رو می‌گیره.", "subscription": f"{get_emoji('crown')} VIP هر روز جایزه‌ی بیشتر می‌ده.",
          "skin_wheel": "🌀 گردونه‌ی اسکین آخرش قطعاً خود اسکین رو می‌ده.", "blackmarket": "⚗ کیمیاگری هیولا و تجهیز اضافه رو جایزه می‌کنه."}


def _state(tg_user, is_group: bool) -> dict:
    from bot.handlers import private
    from game import gemkaiju, itemshop, shop

    hall, story_action, guided, _cup = private._menu_gate_sync(tg_user)
    user, _ = get_or_create_user(tg_user)
    locked = private._locked_actions_for(hall) - {story_action}
    return {
        "user": user, "hall": hall, "locked": locked, "group": is_group,
        "hide_locked": hall <= 1,                      # a newcomer sees only what works, as in the other menus
        "guided": None if is_group else guided,        # the group's word always opened the whole shop
        "offers": shop.offers_with_remaining(user), "packs": itemshop.shelf_items(),
        "gem": gemkaiju.gem_offer(user), "ancient": gemkaiju.ancient_offer(user),
    }


def _open(st: dict, action: str) -> bool:
    from game import lessons

    if st["group"] and action == "blackmarket":
        return False   # the ritual itself is in the DM
    return lessons.is_open(action, st["guided"]) and not (st["hide_locked"] and action in st["locked"])


def _section(st: dict, action: str, label: str, key: str):
    if action in st["locked"]:
        return btn(label, emoji_key="btn_locked", style=SHOP, callback_data=f"store:lock:{action}")
    return btn(label, emoji_key=key, style=SHOP, callback_data=f"menu:{action}")


def _sections(st: dict, cat: str) -> list:
    return [_section(st, *s) for s in _SECTIONS.get(cat, ()) if _open(st, s[0])]


def _pairs(buttons: list) -> list:
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


def _wallet(user) -> str:
    return f"💰 <code>{user.coins:,}</code> · {get_emoji('diamond')} <code>{user.diamonds:,}</code>"


def _price(offer: dict) -> str:
    return f"{offer['price']:,} " + ("الماس" if offer["currency"] == "diamonds" else "طلا")


def _home(st: dict) -> tuple[str, InlineKeyboardMarkup]:
    from game import globalsale, paid_offers

    lines = ["🛒 <b>فروشگاه</b>", _wallet(st["user"]), ""]
    sale = globalsale.active_sync()
    shop_open = _open(st, "shop")
    if shop_open:
        for pick in (st["gem"], st["ancient"]):
            if pick and not pick["claimed"] and not pick["maxed"]:
                mark = constants.RARITY_LABELS[pick["rarity"]].split()[0]
                lines.append(f"{mark} {pick['name']} — <code>{pick['price']:,}</code> الماس")
    if _open(st, "buy_open"):
        for deal in paid_offers.list_for_user(st["user"])[paid_offers.CADENCE_WEEKLY]:
            if not deal["sold_out"]:
                lines.append(f"{deal['emoji']} {deal['title']} — <code>{deal['price']:,}</code> تومان")
        if sale:
            lines += ["", globalsale.banner_text()]
    rows = []
    if _open(st, "buy_open"):
        rows.append([btn("پک‌ها، طلا و الماس", emoji_key="btn_buy", style=PRIMARY, callback_data="menu:buy_open")])
    shelves = []
    for cat in CATEGORIES:
        label, key = _TITLES[cat]
        sections = _sections(st, cat)
        own = shop_open and (cat == "kaiju" and bool(st["gem"] or st["ancient"]) or cat == "food" and bool(st["offers"])
                             or cat == "packs" and bool(st["packs"]))
        if own or len(sections) > 1:
            shelves.append(btn(label, emoji_key=key, style=SHOP, callback_data=f"store:{cat}"))
        else:
            shelves += sections   # one thing on the shelf: its own button
    rows += _pairs(shelves)
    if not st["group"]:
        rows.append([back_btn("menu:me", "منوی اصلی")])
    return "\n".join(lines).strip(), InlineKeyboardMarkup(rows)


def _kaiju(st: dict) -> tuple[list, list]:
    lines, rows = [], []
    for pick, name, callback in ((st["gem"], "💎 کایجوی الماسی", "gemk_buy"), (st["ancient"], "🔮 کایجوی باستانی", "gemk_ancient_buy")):
        if not pick:
            continue
        if pick["claimed"] or pick["maxed"]:
            lines.append(f"{name}: " + ("امروز خریدیش ✅" if pick["claimed"] else "همه رو 5 ستاره کردی ⭐"))
            continue
        lines.append(f"{name}: <b>{pick['name']}</b> ({constants.RARITY_LABELS[pick['rarity']]})")
        rows.append([btn(f"{pick['name']} · {pick['price']:,} الماس", emoji_key="btn_creature", style=SHOP, callback_data=callback)])
    return lines, rows + _pairs(_sections(st, "kaiju"))


def _food(st: dict) -> tuple[list, list]:
    food, cards, rest = [], [], []
    for o in sorted(st["offers"], key=lambda o: int(o["key"][7:]) if o["key"][7:].isdigit() else 0):   # speedup30, speedup60, …
        data = f"shop_buy:{o['key']}"
        if o["key"].startswith("cap_"):
            food.append(btn(f"{o['emoji']} {o['title'].split('(')[0].strip()} · {_price(o)}", style=SHOP, callback_data=data))
        elif o["key"].startswith("speedup"):
            cards.append(btn(f"{o['title'].replace('کارت سرعت', '').strip()} · {_price(o)}", emoji_key="btn_speed_card", style=SHOP, callback_data=data))
        else:
            rest.append(btn(f"{o['emoji']} {o['title']} · {_price(o)}", style=SHOP, callback_data=data))
    lines = (["🍗 غذا به هیولات تجربه می‌ده."] if food else []) + (["⏱ کارت سرعت ساخت‌وساز رو جلو می‌ندازه."] if cards else [])
    return lines, _pairs(food) + _pairs(cards) + [[b] for b in rest]


def _packs(st: dict) -> tuple[list, list]:
    from game import globalsale, itemshop

    sale = globalsale.active_sync()
    lines, rows = [], []
    scaled = False
    for it in st["packs"]:
        contents = itemshop.contents_for(st["user"], it, st["hall"])
        scaled |= itemshop.is_deal(it) and any(c["type"] in itemshop.HALL_SCALED for c in contents)
        price = f"{globalsale.apply(it.price_toman, sale):,} ت" if it.price_toman else itemshop.price_text(it).replace("💎", "الماس")
        lines.append(f"{it.emoji} <b>{it.title}</b>: {itemshop.content_summary(contents)}")
        rows.append([btn(f"{it.emoji} {it.title} · {price}", style=SHOP, callback_data=f"sitem_buy:{it.id}")])
    if scaled and itemshop.hall_note(st["hall"]):
        lines += ["", "🏛 " + itemshop.hall_note(st["hall"])]
    return lines, rows


def _about(st: dict, cat: str) -> tuple[list, list]:
    return [_ABOUT[a] for a, _label, _key in _SECTIONS[cat] if _open(st, a)], _pairs(_sections(st, cat))


def view(tg_user, cat: str, is_group: bool) -> dict:
    """A page of the shop: {"text", "markup", "offers"}; cat "" = the first menu. Sync (run_db)."""
    st = _state(tg_user, is_group)
    if cat not in CATEGORIES or not _open(st, "shop"):
        text, markup = _home(st)
    else:
        lines, rows = {"kaiju": _kaiju, "food": _food, "packs": _packs}.get(cat, lambda s: _about(s, cat))(st)
        if not rows:
            lines.append("الان چیزی برای فروش نیست. بعداً سر بزن.")
        rows.append([back_btn("menu:shop", "فروشگاه")])
        text = "\n".join([f"🛒 <b>{_TITLES[cat][0]}</b>", _wallet(st["user"]), "", *lines])
        markup = InlineKeyboardMarkup(rows)
    return {"text": text, "markup": markup, "offers": st["offers"]}


def in_group(update: Update) -> bool:
    chat = update.effective_chat
    return chat is not None and chat.type in ("group", "supergroup")


async def page(update: Update, context: ContextTypes.DEFAULT_TYPE, cat: str = "") -> dict:
    from bot.handlers.shop import _remember_offers

    shown = await run_db(view, update.effective_user, cat, in_group(update))
    _remember_offers(context, shown["offers"])
    return shown


async def home(update: Update, context: ContextTypes.DEFAULT_TYPE, cat: str = "") -> None:
    from game.media import get_feature_image_path

    shown = await page(update, context, cat)
    await send_screen(update, shown["text"], photo=get_feature_image_path("hub_shop"), parse_mode="HTML", reply_markup=shown["markup"])


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    cat = query.data.split(":", 1)[1]
    if cat.startswith("lock:"):
        from bot.handlers.private import SECTION_HALL_REQ

        req = SECTION_HALL_REQ.get(cat[5:], 1)
        await query.answer(f"🔒 این بخش از سطح {req} «تالار مِهر» باز می‌شه. اول تالار مِهرت رو ارتقا بده.", show_alert=True)
        return
    context.user_data.pop("awaiting_player_input", None)   # «تعداد دلخواه» left behind, as in menu_callback
    await query.answer()
    await home(update, context, cat)

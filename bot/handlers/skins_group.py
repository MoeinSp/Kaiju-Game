"""Group skin words: one picture card of a kaiju's wardrobe, turned with buttons.

«اسکین» the active kaiju · «اسکین هما» the player's best هما · «اسکین نبض نئون» that skin on the active
kaiju · «اسکین بردار» takes it off · «ویترین اسکین» this week's exclusives. (Showing off: skin_show.py.) The card only wears skins the
player owns, and only for the person who typed the word; getting one happens in the Mini App.
"""
from __future__ import annotations

import time
import unicodedata

from telegram import InlineKeyboardMarkup, InlineQueryResultPhoto, Update, WebAppInfo
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.models import Creature, SkinUnlock
from bio_lab.repository import creature_name, get_active_creature, get_or_create_user
from bot.buttons import CONFIRM, NAV, PRIMARY, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from config import BOT_USERNAME
from game import skin_card, skin_sales, skins
from game.creature import GameError
from game.emoji import get_emoji

_PAGE = 8
_BASE = "-"          # the kaiju's own look, as a button names it
_TURN_GAP = 0.8      # seconds between two turns of one card: every edit counts against the group's limit
_turned: dict[tuple[int, int], float] = {}


# ── the words ─────────────────────────────────────────────────────────────────
def _fold(text: str) -> str:
    """Letters only: «سلطانِ سکوت», «سلطان‌سکوت» and «سلطان سکوت» are one name."""
    from game.keywords import normalize

    plain = unicodedata.normalize("NFD", normalize(text))
    return "".join(ch for ch in plain if ch.isalnum() and not unicodedata.combining(ch))


def _names() -> dict[str, str]:
    """Folded name → "s:<slug>" (a kaiju), "t:<theme>" (a regular skin) or "x:<key>" (an exclusive)."""
    if not _NAMES:
        _NAMES.update({_fold(name): f"s:{slug}" for slug, name in skins.NAMES.items()})
        _NAMES.update({_fold(name): f"t:{theme}" for theme, (name, _price) in skins.THEMES.items()})
        _NAMES.update({_fold(name): f"x:{skin_sales.key_of(slug)}" for slug, name in skins.EXCLUSIVES.items()})
    return _NAMES


_NAMES: dict[str, str] = {}


def parse(norm: str) -> str | None:
    """Whole-message skin word: "show", "off", "shop", a name (see `_names`), or None."""
    word = (norm or "").replace(" ", "")
    if word in {"اسکین", "اسکینها", "اسکینهام", "اسکینهایمن", "کمداسکین", "skin", "skins"}:
        return "show"
    if word in {"اسکینبردار", "برداشتناسکین", "دراوردناسکین", "اسکینخاموش"}:
        return "off"
    if word in {"ویتریناسکین", "ویتریناسکینها", "گالریاسکین", "گالریاسکینها", "اسکینهفته", "اسکینهایهفته", "اسکینانحصاری", "اسکینهایانحصاری", "گردونهاسکین", "گردونهیاسکین", "چرخشاسکین"}:
        return "shop"
    return _names().get(_fold(word[len("اسکین"):])) if word.startswith("اسکین") else None


# ── the card ──────────────────────────────────────────────────────────────────
def app_link(param: str, main_app: bool = False) -> str:
    """Out of the group: straight into the Mini App when the bot has one, else the private chat (`start_link`)."""
    return f"https://t.me/{BOT_USERNAME}?{'startapp' if main_app else 'start'}={param}"


def _main_app(bot) -> bool:
    from bot.handlers.spit import _main_app as has

    return has(bot)


def _order(bag: dict) -> list[dict]:
    """The strip: the kaiju's own look, what the player owns, the rest, the surprise last."""
    rest = sorted(bag["items"], key=lambda i: (bool(i.get("hidden")), not i["owned"]))
    return [{"key": "", "name": "ظاهر اصلی", "owned": True, "exclusive": False, "serial": 0}, *rest]


def _card(user, creature, key: str | None = None, main_app: bool = False) -> tuple[str, InlineKeyboardMarkup, str]:
    """`key`: the look on the card ("" = its own); None = what it wears, else the first skin the player owns."""
    slug = skins.species(creature) if creature is not None else None
    if not slug:
        raise GameError("اول یه هیولا لازم داری.")
    bag = skins.wardrobe(user, creature)
    items, current = _order(bag), bag["current"]
    keys = [i["key"] for i in items if not i.get("hidden")]
    if key is None or key not in keys:
        key = current or next((i["key"] for i in items[1:] if i["owned"]), "")
    at = next(i for i, item in enumerate(items) if item["key"] == key)
    item, need = items[at], skins.wear_level(creature, key) if key else 1
    owned = sum(i["owned"] for i in items[1:])

    worn = key == current
    state = "تن هیولاته" if worn else "ظاهر خودش" if not key else "مال توئه" if item["owned"] else "هنوز نداری"
    photo = skin_card.render(
        creature_name(creature, mark=False), bag["species"], item["name"],
        [{"key": i["key"], "file": i["key"] or skin_card.base_file(slug, creature), "owned": i["owned"],
          "worn": i["key"] == current, "hidden": bool(i.get("hidden"))} for i in items],
        at, serial=item["serial"], status=state, good=worn or (item["owned"] and bool(key)))

    now = next((i["name"] for i in items if i["key"] == current), items[0]["name"])
    lines = [f"{get_emoji('creature')} <b>کمد {creature_name(creature)}</b>",
             f"الان: <b>{now}</b>",
             f"اسکین‌ها: <code>{owned}/{len(items) - 1}</code>"]
    main, uid, cid = [], user.id, creature.id
    if key and not item["owned"]:
        sale = item.get("sale") or {}
        if item["exclusive"]:
            lines.append(f"\n«{item['name']}» انحصاریه" + (f"؛ با «گردونه اسکین» از <code>{sale['spin']:,}</code> الماس" if sale.get("open") else " و الان فروشی نیست") + ".")
        elif item["price"]:
            lines.append(f"\n«{item['name']}»: از کپسول اسکین، یا با <code>{item['price']:,}</code> {get_emoji('diamond')}")
        else:
            lines.append(f"\n«{item['name']}» مال هیولای کامله: سطح آخر با همه‌ی عضوهای مکس.")
        main.append(btn("دیدن توی اتاق پرو", emoji_key="btn_skin_shop", style=PRIMARY, url=app_link(f"skins_{key}", main_app)))
    elif key and not worn and creature.level < need:
        lines.append(f"\nاز سطح <code>{need}</code> پوشیده می‌شه؛ الان <code>{creature.level}</code>.")
    elif key and not worn:
        lines.append(f"\n«{item['name']}» مال توئه و آماده‌ی پوشیدنه.")
        main.append(btn("بپوش", emoji_key="btn_skin_wear", style=CONFIRM, callback_data=f"grps:w:{uid}:{cid}:{key}"))
    if current and (worn or not key):
        main.append(btn("برداشتن اسکین", emoji_key="btn_cancel", style=NAV, callback_data=f"grps:x:{uid}:{cid}"))
    if key and item["owned"]:   # to this group (bot/handlers/skin_show.py), or with their own hand into a chat they pick
        main.append(btn("رونمایی توی گروه", emoji_key="btn_skin_brag", style=CONFIRM, callback_data=f"grps:b:{uid}:{cid}:{key}"))
        main.append(btn("بفرست برای دوستات", emoji_key="btn_skin_share", style=PRIMARY, switch_inline_query=f"اسکین {item['name']}"))

    turn = keys.index(key)
    rows = [[
        btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"grps:v:{uid}:{cid}:{keys[turn - 1] or _BASE}"),
        btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"grps:v:{uid}:{cid}:{keys[(turn + 1) % len(keys)] or _BASE}"),
    ]]
    rows += [main[i:i + 2] for i in range(0, len(main), 2)]
    rows.append([btn("هیولای دیگه", emoji_key="btn_creature", style=NAV, callback_data=f"grps:p:{uid}:0"),
                 btn("ویترین هفته", emoji_key="btn_skin", style=NAV, callback_data=f"grps:s:{uid}")])
    return "\n".join(lines), InlineKeyboardMarkup(rows), photo


def _picker(user, page: int) -> tuple[str, InlineKeyboardMarkup]:
    mine = list(skins.best_of_each(user).values())
    if not mine:
        raise GameError("هنوز هیولایی نداری.")
    owned: dict[str, int] = {}
    for key in SkinUnlock.objects.filter(user=user).values_list("key", flat=True):
        owned[skins.slug_of(key)] = owned.get(skins.slug_of(key), 0) + 1
    active = mine[:1] if mine[0].is_active else []   # then the ones with the most skins
    mine = active + sorted(mine[len(active):], key=lambda c: -owned.get(skins.species(c), 0))
    pages = max(1, (len(mine) + _PAGE - 1) // _PAGE)
    page = max(0, min(page, pages - 1))
    buttons = []
    for creature in mine[page * _PAGE:(page + 1) * _PAGE]:
        title, n = creature_name(creature), owned.get(skins.species(creature), 0)
        label = (title if len(title) <= 14 else title[:13] + "…") + (f" · {n} اسکین" if n else "")
        buttons.append(btn(label, emoji_key="btn_creature", style=PRIMARY if n else NAV,
                           callback_data=f"grps:c:{user.id}:{creature.id}"))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if pages > 1:
        rows.append([
            btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=f"grps:p:{user.id}:{(page - 1) % pages}"),
            btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=f"grps:p:{user.id}:{(page + 1) % pages}"),
        ])
    text = f"{get_emoji('creature')} <b>کمد کدوم هیولا؟</b>\nرنگی‌ها اونایی‌ان که براشون اسکین داری."
    return text + (f"\nصفحه <code>{page + 1}/{pages}</code>" if pages > 1 else ""), InlineKeyboardMarkup(rows)


def _left(seconds: int) -> str:
    days, hours = seconds // 86400, seconds % 86400 // 3600
    return f"<code>{days}</code> روز و <code>{hours}</code> ساعت" if days else f"<code>{max(1, hours)}</code> ساعت"


def _shop(user, main_app: bool = False) -> tuple[str, InlineKeyboardMarkup, str]:
    """This week's exclusives, for everybody in the group to look at."""
    from game.skin_wheel import PRICES

    st = skin_sales.state()
    if not st["fresh"]:
        raise GameError("ویترین اسکین‌های انحصاری هنوز باز نشده.")
    mine = set(SkinUnlock.objects.filter(user=user, key__in=st["fresh"]).values_list("key", flat=True))
    cards, buttons = [], []
    for key in st["fresh"]:
        slug = skin_sales.slug_of(key)
        cards.append({"key": key, "name": skins.EXCLUSIVES[slug], "species": skins.NAMES[slug],
                      "line": "مال توئه" if key in mine else f"از {PRICES[0]:,} الماس"})
        buttons.append(btn(skins.EXCLUSIVES[slug], emoji_key="btn_skin", style=PRIMARY, url=app_link(f"skins_{key}", main_app)))
    lines = [f"{get_emoji('creature')} <b>ویترین این هفته</b>",
             "سه اسکین انحصاری تازه، با شماره‌ی مخصوص خودت و برای همیشه.",
             f"با «گردونه اسکین» از <code>{PRICES[0]:,}</code> الماس بچرخون؛ حداکثر با چرخش <code>{len(PRICES)}</code> قطعاً می‌گیریش."]
    if st["next_in"] is not None:
        lines.append(f"سه‌تای بعدی: {_left(st['next_in'])} دیگه")
    lines.append("\n<i>فقط ظاهره و قدرت نمی‌ده.</i>")
    rows = [buttons[:2], buttons[2:]] if len(buttons) > 2 else [buttons]
    rows.append([btn("گردونه‌ی اسکین", emoji_key="btn_skin_wheel", style=CONFIRM, url=app_link("summon", main_app)),
                 btn("کمد من", emoji_key="btn_creature", style=NAV, callback_data=f"grps:h:{user.id}")])
    return "\n".join(lines), InlineKeyboardMarkup(rows), skin_card.render_week(cards)


# ── DB thread ─────────────────────────────────────────────────────────────────
def _own(user, creature_id: int | None) -> Creature:
    creature = Creature.objects.filter(pk=creature_id, owner=user).first() if creature_id else get_active_creature(user)
    if creature is None:
        raise GameError("این هیولا مال تو نیست." if creature_id else "اول یه هیولا لازم داری.")
    return creature


def _show_sync(tg_user, creature_id: int | None = None, key: str | None = None, main_app: bool = False):
    user, _ = get_or_create_user(tg_user)
    return _card(user, _own(user, creature_id), key, main_app)


def _shop_sync(tg_user, main_app: bool = False):
    user, _ = get_or_create_user(tg_user)
    return _shop(user, main_app)


def _named_sync(tg_user, name: str, main_app: bool = False):
    """«اسکین هما» / «اسکین نبض نئون». None: an exclusive nobody may know about yet, so no answer at all."""
    user, _ = get_or_create_user(tg_user)
    kind, value = name.split(":", 1)
    if kind == "t":
        creature = _own(user, None)
        return _card(user, creature, next((k for k in skins.CATALOGS.get(skins.species(creature), {}) if k.endswith(f"_{value}")), None), main_app)
    slug, key = (value, None) if kind == "s" else (skin_sales.slug_of(value), value)
    if key and not skins.public(key, SkinUnlock.objects.filter(user=user, key=key).values_list("key", flat=True)):
        return None
    creature = skins.best_of_each(user).get(slug)
    if creature is None:
        raise GameError(f"«{skins.EXCLUSIVES[slug]}» مال {skins.NAMES[slug]}ه و هنوز این هیولا رو نداری." if key else f"هنوز {skins.NAMES[slug]} نداری.")
    return _card(user, creature, key, main_app)


def _off_sync(tg_user, creature_id: int | None = None, main_app: bool = False):
    user, _ = get_or_create_user(tg_user)
    creature = _own(user, creature_id)
    skins.change(user, creature.id, {"action": "reset"})
    creature.refresh_from_db()
    return _card(user, creature, "", main_app)


def _wear_sync(tg_user, creature_id: int, key: str, main_app: bool = False):
    user, _ = get_or_create_user(tg_user)
    skins.change(user, creature_id, {"action": "equip", "key": key})
    return _card(user, Creature.objects.get(pk=creature_id, owner=user), key, main_app)


def _pick_sync(tg_user, page: int):
    user, _ = get_or_create_user(tg_user)
    return _picker(user, page)


# ── updates ───────────────────────────────────────────────────────────────────
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> bool:
    """False: the word meant nothing to us after all."""
    who, main = update.effective_user, _main_app(context.bot)
    try:
        if action == "off":
            shown = await run_db(_off_sync, who, None, main)
        elif action == "shop":
            shown = await run_db(_shop_sync, who, main)
        elif action == "show":
            shown = await run_db(_show_sync, who, None, None, main)
        else:
            shown = await run_db(_named_sync, who, action, main)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return True
    if shown is None:
        return False
    text, keyboard, photo = shown
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)
    return True


def _too_fast(query) -> bool:
    if query.message is None:
        return False
    card, now = (query.message.chat_id, query.message.message_id), time.monotonic()
    if now - _turned.get(card, 0) < _TURN_GAP:
        return True
    _turned[card] = now
    if len(_turned) > 2000:
        for old in [k for k, at in _turned.items() if now - at > 60]:
            del _turned[old]
    return False


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, who = update.callback_query, update.effective_user
    parts = (query.data or "").split(":")
    if len(parts) < 3 or str(who.id) != parts[2]:
        await query.answer("این کارت مال تو نیست — خودت «اسکین» رو بفرست.", show_alert=True)
        return
    kind, main, done = parts[1], _main_app(context.bot), None
    if _too_fast(query):
        await query.answer("یه لحظه…")
        return
    if kind == "b" and len(parts) == 5:
        from bot.handlers.skin_show import brag_from_wardrobe

        await query.answer(await brag_from_wardrobe(update, context, parts[4]))
        return
    try:
        if kind == "p":
            text, keyboard = await run_db(_pick_sync, who, int(parts[3]))
            photo = None
        elif kind == "s":
            text, keyboard, photo = await run_db(_shop_sync, who, main)
        elif kind == "h":
            text, keyboard, photo = await run_db(_show_sync, who, None, None, main)
        elif kind == "c":
            text, keyboard, photo = await run_db(_show_sync, who, int(parts[3]), None, main)
        elif kind == "v" and len(parts) == 5:
            text, keyboard, photo = await run_db(_show_sync, who, int(parts[3]), "" if parts[4] == _BASE else parts[4], main)
        elif kind == "x":
            text, keyboard, photo = await run_db(_off_sync, who, int(parts[3]), main)
            done = "برگشت به ظاهر خودش"
        elif kind == "w" and len(parts) == 5:
            text, keyboard, photo = await run_db(_wear_sync, who, int(parts[3]), parts[4], main)
            done = "پوشید!"
        else:
            raise ValueError(kind)
    except (GameError, ValueError, IndexError) as exc:
        await query.answer(alert_text(exc) if isinstance(exc, GameError) else "دکمه نامعتبره.", show_alert=True)
        return
    await query.answer(done)
    await safe_edit_message_text(query, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


# ── «بفرست برای دوستات»: the player's own message, in any chat ────────────────
def is_inline(text: str) -> bool:
    return _fold(text).startswith(("اسکین", "skin"))


def share_result(user, creature, key: str, serial: int, main_app: bool) -> InlineQueryResultPhoto | None:
    """One owned skin as a picture message the player sends themselves."""
    from telgame_site.mini.core import skin_share_img
    from bot.handlers.miniapp import base_url

    origin, slug = base_url(), skins.species(creature)
    if not origin:
        return None
    url = origin + skin_share_img(user, creature, key)
    name = skins.CATALOGS[slug][key][0]
    title = f"«{name}» روی {creature_name(creature, mark=False)}"
    keyboard = InlineKeyboardMarkup([[btn("اسکین‌های کایجو رو ببین", emoji_key="btn_skin", style=PRIMARY, url=app_link("skins", main_app))]])
    return InlineQueryResultPhoto(
        id=f"skin:{creature.id}:{key}"[:64], photo_url=url, thumbnail_url=url + "&s=m", photo_width=skin_card.W, photo_height=skin_card.H_SHARE,
        title=name, description=skins.NAMES[slug] + (f" · شماره {serial}" if serial else ""),
        caption=f"🎭 <b>{title}</b>" + (f"\nنسخه‌ی شماره <code>{serial}</code>" if serial else ""), parse_mode="HTML", reply_markup=keyboard)


def _inline_sync(tg_user, text: str, main_app: bool) -> list:
    user, _ = get_or_create_user(tg_user)
    if user.is_banned:
        return []
    want = _fold(text)
    for word in ("اسکین", "skin"):
        want = want.removeprefix(word)
    best, out = skins.best_of_each(user), []
    for key, serial in SkinUnlock.objects.filter(user=user).order_by("-id").values_list("key", "serial"):
        slug = skins.slug_of(key)
        if slug not in best:
            continue
        name = skins.CATALOGS[slug][key][0]
        if want and want not in _fold(name) and want not in _fold(skins.NAMES[slug]):
            continue
        out.append((not skins.is_exclusive(key), skins.active(best[slug]) != key, len(out), slug, key, serial or 0))
    results = [share_result(user, best[slug], key, serial, main_app) for *_o, slug, key, serial in sorted(out)[:20]]
    return [r for r in results if r]


async def on_inline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from telegram import InlineQueryResultsButton
    from telegram.error import TelegramError

    query = update.inline_query
    results = await run_db(_inline_sync, query.from_user, query.query, _main_app(context.bot))
    try:
        await query.answer(results, cache_time=5, is_personal=True,
                           button=InlineQueryResultsButton(text="کمد اسکین‌های من" if results else "هنوز اسکینی نداری؛ ببین چی هست", start_parameter="skins"))
    except TelegramError:   # a query older than ~10 s can't be answered any more
        pass


# ── private chat: the links above when the bot has no main Mini App ───────────
async def start_link(update: Update, param: str) -> bool:
    from bot.handlers.miniapp import base_url

    key, origin = param.removeprefix("skins").removeprefix("_"), base_url()
    if not origin or (key and not skins.slug_of(key)):
        return False
    if not await run_db(lambda: Creature.objects.filter(owner_id=update.effective_user.id).exists()):
        return False   # they hatch their first kaiju before anything else
    button = btn("باز کردن اتاق پرو", emoji_key="btn_skin_shop", style=PRIMARY, web_app=WebAppInfo(url=f"{origin}/app/?go=skins" + (f"_{key}" if key else "")))
    await update.effective_message.reply_text(
        f"{get_emoji('creature')} <b>اسکین‌های هیولا</b>\nتوی اتاق پرو ببین چی به هیولات میاد.",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[button]]))
    return True


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(callback, pattern=r"^grps:"))

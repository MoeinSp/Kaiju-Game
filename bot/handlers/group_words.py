from django.db import transaction
"""Plain-word gameplay in group chats.

**This module owns the one and only text MessageHandler for groups.** Same rule
as bot/main.py's private-chat handler: PTB runs only the first matching handler
in a group, so a second text handler registered for GROUPS would silently never
fire. Anything that wants to react to ordinary group text dispatches from
`handle_group_text` below.

Cards rendered here carry buttons, and those buttons are **scoped to whoever
typed the word**. In a private chat a keyboard belongs to one person by
construction; in a group it's visible to everyone, so the presser's id is checked
against the id baked into the callback data. Without that, tapping «تجهیزات» on
someone else's card would quietly re-render it with your own gear.
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from bot.utils import alert_text
from bio_lab.repository import creature_name, display_name, get_active_creature, get_or_create_group, get_or_create_user, lab_display, lab_mention, lab_titled, mention
from bot.buttons import BACK, BATTLE, BUILD, CONFIRM, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import (
    RichHtml, html_table, prepend_to_body, rich_page, run_db, safe_edit_message_text, send_screen,
)
from config import BOT_USERNAME
from game import constants, keywords, word_reward
from game.creature import GameError, combat_rating, effective_stats
from game.emoji import get_emoji
from game.energy import sync_energy
from game.equipment import bonus_text, get_equipped_items, slot_loadout
from game.lab import lab_bar, lab_progress

# help-card chips → a themeable button-emoji key (the guide's own emoji keys live in a
# different namespace from the button registry, so they're mapped explicitly here).
_TOPIC_BTN = {
    "beginner": "btn_report", "trading": "btn_alliance", "creatures": "btn_creature",
    "energy": "btn_recheck", "cup": "btn_rank", "economy": "btn_biocrate", "elements": "btn_attack",
    "missions": "btn_missions", "dispatch": "btn_dispatch", "worldboss": "btn_worldboss",
    "tournament": "btn_tournament", "festival": "btn_festival", "league": "btn_league",
    "events": "btn_events", "mugen": "btn_mugen", "blackmarket": "btn_alchemy",
    "blacksmith": "btn_forge", "expeditions": "btn_expedition", "alliance": "btn_alliance", "vip": "btn_vip",
}
# SHORT button labels for the concept chips (their full titles are too long for a button).
_TOPIC_SHORT = {
    "beginner": "شروع سریع", "trading": "معامله", "creatures": "هیولاها",
    "energy": "انرژی", "cup": "کاپ", "economy": "اقتصاد", "elements": "عناصر",
    "missions": "مأموریت‌ها", "dispatch": "مأموریت اعزامی", "worldboss": "غول سرگردان",
    "tournament": "جام آخر هفته", "festival": "جشنواره", "league": "کاپ و لیگ",
    "events": "قانون هفته", "mugen": "برج موگن", "blackmarket": "کیمیاگری",
    "blacksmith": "آهنگری", "expeditions": "کاروان", "alliance": "اتحاد", "vip": "اشتراک VIP",
}
_SECTION_BTN = {
    "start": "btn_report", "fight": "btn_attack", "grow": "btn_upgrade",
    "economy": "btn_biocrate", "group": "btn_alliance",
}


def _scoped(action: str, user_id: int) -> str:
    return f"grp:{action}:{user_id}"


def _scoped_pg(action: str, user_id: int, page: int) -> str:
    return f"grp:{action}:{user_id}:{page}"


def group_footer_keyboard(
    user_id: int, *, skip: str | None = None,
) -> InlineKeyboardMarkup:
    """The standard coloured keyboard hung under every group reply.

    Group answers used to be bare text, which made the group half of the game
    feel like a different, older product than the DM. These are the actions that
    are safe to run straight from a button in a shared chat: read-only cards plus
    the reward, all scoped to the presser. Anything that spends energy or picks a
    target still needs the word (or the DM), because a mis-tap in a group is
    public and irreversible. No deep-link «برو پیوی» buttons — those cluttered
    every card and the words already teach players where the DM work lives.
    """
    row1 = [
        btn("هیولا", emoji_key="btn_creature", style=NAV, callback_data=_scoped("creature", user_id)),
        btn("جدول", emoji_key="btn_rank", style=NAV, callback_data=_scoped("leaderboard", user_id)),
    ]
    row2 = [
        btn("جایزه", emoji_key="btn_diamond_box", style=SHOP, callback_data=_scoped("reward", user_id)),
        btn("راهنما", emoji_key="btn_report", style=NAV, callback_data=_scoped("help", user_id)),
    ]
    rows = [
        [b for b in row1 if skip is None or not (b.callback_data or "").startswith(f"grp:{skip}:")],
        [b for b in row2 if skip is None or not (b.callback_data or "").startswith(f"grp:{skip}:")],
    ]
    rows = [r for r in rows if r]
    return InlineKeyboardMarkup(rows)


# ── card renderers ──────────────────────────────────────────────────────────


def _creature_card(user, creature, equipped, slots) -> tuple[str, InlineKeyboardMarkup]:
    stats = effective_stats(creature, equipped)
    stars = get_emoji("star") * creature.star_level
    filled = sum(1 for row in slots if not row["is_empty"])
    nick = (getattr(creature, "custom_name", "") or "").strip()
    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [
        # نام (chosen) and نژاد (species) on their OWN lines
        f"{get_emoji('creature')} نام: <b>{nick or 'بدون نام'}</b> {stars}",
        f"{get_emoji('dna')} نژاد: <b>{creature.name}</b>",
        f"🏷 رده: <b>{constants.RARITY_LABELS[creature.rarity]}</b>",
        f"🔮 عنصر: <b>{constants.element_label(creature.element)}</b>",
        f"🎖 سطح: <code>{creature.level}</code>",
        f"🔬 آزمایشگاه: <b>{lab_display(user)}</b>",
        div,
        # stats — each on its own line, aligned and labelled
        f"{get_emoji('hp')} جان: <code>{stats['hp']}</code>",
        f"{get_emoji('atk')} حمله: <code>{stats['atk']}</code>",
        f"{get_emoji('def')} دفاع: <code>{stats['def']}</code>",
        f"{get_emoji('spd')} سرعت: <code>{stats['spd']}</code>",
        div,
        f"{get_emoji('atk')} قدرت کل: <code>{combat_rating(stats):,}</code>",
        f"{get_emoji('diamond_box')} تجهیزات: <code>{filled}</code>/<code>{len(slots)}</code> جایگاه پر",
    ]
    # no buttons on the group «هیولا» card (owner, 2026-12-03): it is a read-only card
    return "\n".join(lines), None


def _equipment_card(user, creature, slots) -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    from game.equipment import bonus_text
    import html as _html

    filled = sum(1 for row in slots if not row["is_empty"])
    table_rows = []
    for row in slots:
        if row["is_empty"]:
            table_rows.append([_html.escape(row["label"]), "<i>خالی</i>", "—", "—"])
        else:
            item = row["item"]
            rarity = constants.equip_rarity_label(item.rarity).split()[-1]
            table_rows.append([
                _html.escape(row["label"]),
                f"<b>{_html.escape(item.name)}</b><br/>{_html.escape(rarity)}",
                str(item.level),
                _html.escape(bonus_text(item)) or "—",
            ])
    text = rich_page(
        f"🎒 <b>تجهیزات {_html.escape(creature_name(creature))}</b> — "
        f"<code>{filled}/{len(slots)}</code> پر",
        html_table(["جایگاه", "آیتم", "سطح", "اثر"], table_rows),
    )
    rows = [
        [
            btn("هیولا", emoji_key="btn_creature", style=NAV, callback_data=_scoped("creature", user.id)),
            btn("کلکسیون", emoji_key="btn_collection", style=NAV, callback_data=_scoped("collection", user.id)),
        ],
    ]
    return text, InlineKeyboardMarkup(rows)


_COLLECTION_PAGE = 8


def _roster_table_html(
    creatures, *, powers: dict | None = None, caption: str, include_power: bool = False,
) -> RichHtml:
    """Compact rich-message table — one row per kaiju instead of a wall of lines."""
    import html as _html

    headers = ["", "نام", "★", "سطح", "رده"]
    if include_power:
        headers.append("قدرت")
    rows = []
    for c in creatures:
        rarity = constants.RARITY_LABELS.get(c.rarity, c.rarity).split()[-1]
        cells = [
            "🟢" if c.is_active else "",
            f"<b>{_html.escape(creature_name(c))}</b>",
            str(c.star_level),
            str(c.level),
            _html.escape(rarity),
        ]
        if include_power:
            cells.append(f"{(powers or {}).get(c.id, 0):,}")
        rows.append(cells)
    return rich_page(caption, html_table(headers, rows))


def _collection_card(
    user, creatures, page: int = 0, powers: dict | None = None,
) -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    # Same buttons as before; caption is a rich table (not a multi-line wall).
    total_pages = max(1, (len(creatures) + _COLLECTION_PAGE - 1) // _COLLECTION_PAGE)
    page = max(0, min(page, total_pages - 1))
    chunk = creatures[page * _COLLECTION_PAGE:(page + 1) * _COLLECTION_PAGE]
    page_note = f" · صفحه {page + 1}/{total_pages}" if total_pages > 1 else ""
    caption = (
        f"📦 <b>کلکسیون {lab_display(user)}</b> — "
        f"<code>{len(creatures)}</code> هیولا{page_note}"
    )
    text = _roster_table_html(chunk, powers=powers, caption=caption, include_power=True)
    rows = [
        [
            btn("قبلی", emoji_key="btn_prev", style=NAV, callback_data=_scoped_pg("collection", user.id, page - 1)),
            btn("بعدی", emoji_key="btn_next", style=NAV, callback_data=_scoped_pg("collection", user.id, page + 1)),
        ],
        [btn("هیولای فعال", emoji_key="btn_creature", style=NAV, callback_data=_scoped("select", user.id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _select_card(user, creatures, powers) -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    """Group-side «انتخاب کایجو»: same buttons as before; table caption for the list."""
    if not creatures:
        return (
            "هنوز هیولایی نداری. توی پیوی بات /start بزن تا اولین هیولات رو بگیری.",
            group_footer_keyboard(user.id),
        )
    shown = creatures[:8]
    caption = f"🦕 <b>انتخاب هیولای فعال</b> — قوی‌ترین‌ها اول"
    text = _roster_table_html(shown, powers=powers, caption=caption, include_power=True)
    pick_btns = []
    for c in shown:
        if c.is_active:
            continue
        label = creature_name(c)
        if len(label) > 14:
            label = label[:13] + "…"
        pick_btns.append(btn(
            label,
            emoji_key="btn_confirm", style=CONFIRM,
            callback_data=_act("setactive", user.id, str(c.id)),
        ))
    rows = [pick_btns[i:i + 2] for i in range(0, len(pick_btns), 2)]
    return text, InlineKeyboardMarkup(rows)


def _profile_card(user, creature_count, energy) -> tuple[str, InlineKeyboardMarkup]:
    from game.energy import get_max_energy

    max_energy = get_max_energy(user)
    progress = lab_progress(user)
    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [
        f"{get_emoji('profile')} <b>{lab_titled(user)}</b>",
        f"🔬 سطح: <code>{progress['level']}</code> {lab_bar(user)}",
        div,
        f"{get_emoji('trophy')} کاپ: <code>{user.cup:,}</code>",
        f"{get_emoji('creature')} هیولاها: <code>{creature_count}</code>",
        f"🔥 روزهای پشت‌سرهم: <code>{user.login_streak}</code>",
        div,
        f"{get_emoji('coin')} طلا: <code>{user.coins:,}</code>",
        f"{get_emoji('dna')} دی‌ان‌ای: <code>{user.dna_fragments:,}</code>",
        f"{get_emoji('diamond')} الماس: <code>{user.diamonds:,}</code>",
        f"{get_emoji('energy')} انرژی: <code>{energy}</code>/<code>{max_energy}</code>",
    ]
    from game.arena import shield_status_lines

    shield_lines = shield_status_lines(user)
    if shield_lines:
        lines.append(div)
        lines.extend(shield_lines)
    rows = [
        [
            btn("هیولا", emoji_key="btn_creature", style=NAV, callback_data=_scoped("creature", user.id)),
            btn("کلکسیون", emoji_key="btn_collection", style=NAV, callback_data=_scoped("collection", user.id)),
        ],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


_RULE = "━━━━━━━━━━━━━━━━━━━━"


def _help_card(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """The help home: what the game is, then two kinds of page.

    Two earlier versions failed in opposite ways. The first listed all the words
    in one message — a wall nobody read. The second listed category names with a
    word count, which is a table of contents: it says how much there is without
    saying what any of it does. This one splits the job in two: «چطور بازی
    می‌کنم؟» pages teach the mechanics, and «چی بنویسم؟» pages list the words. A
    group member who has never opened the DM needs the first before the second.
    """
    lines = [
        f"{get_emoji('book')} <b>راهنمای Kaiju Legends</b>",
        "",
        "یه بازی پرورش هیولاست: یه هیولا داری، قوی‌ترش می‌کنی، باهاش می‌جنگی "
        "و آزمایشگاهت رو بزرگ می‌کنی.",
        "",
        f"<blockquote>توی گروه فقط کافیه <b>خودِ کلمه</b> رو بفرستی (بدون اسلش) — "
        f"مثلاً <code>{keywords.word_for('creature')}</code>.</blockquote>",
        "",
        "<b>📋 دستورات گروه</b> — لیستِ کاملِ کلمه‌ها، دسته‌بندی‌شده.",
        "<b>💡 آموزش‌ها</b> — توضیحِ مفهوم‌های بازی.",
    ]
    # short-labelled buttons only (never overflow): one commands hub + concept chips
    keyboard = [[btn("دستورات گروه", emoji_key="btn_report", style=PRIMARY,
                     callback_data=f"grph:cmds:{user_id}")]]
    topic_buttons = [
        btn(_TOPIC_SHORT.get(key, title[:16]), emoji_key=_TOPIC_BTN.get(key, "btn_report"),
            style=CONFIRM, callback_data=f"grph:t_{key}:{user_id}")
        for key, (emoji_key, title, _blurb, _rows) in keywords.HELP_TOPICS.items()
    ]
    keyboard += [topic_buttons[i : i + 2] for i in range(0, len(topic_buttons), 2)]
    return "\n".join(lines), InlineKeyboardMarkup(keyboard)


# A single tidy, copyable, categorised overview of every group command. Category headers
# carry a Premium emoji (get_emoji); each command word is wrapped in <code> so a tap
# copies it, ready to paste. Kept accurate with the live game (feeding = animals, etc).
# Group commands, split into small categories. Each entry: key -> {btn (SHORT button
# label — never long, so it never overflows), emoji (Premium header icon), title, and
# either `items` [(word, desc)] or `body` [raw lines] (alliance is sub-sectioned).
_CMD_CATS: dict[str, dict] = {
    "start": {"btn": "شروع", "emoji": "egg", "title": "شروع", "items": [
        ("شروع", "از کجا شروع کنم؟"),
        ("راهنما", "همین راهنما"),
        ("آزمایشگاه", "سطح و دارایی‌هات"),
        ("هیولا", "کارت هیولای فعالت"),
    ]},
    "fight": {"btn": "نبرد", "emoji": "battle", "title": "نبرد", "items": [
        ("شکار", "شکار وحشی (+ شکار خودکار)"),
        ("آرنا", "جستجوی حریف و حمله با کاپ"),
        ("احضار", "احضار باسِ رید اتحاد"),
        ("اتک", "زدنِ باس؛ ریپلای روی بازیکن یا «اتک @آیدی» / «اتک آیدی‌عددی» (برعکسش هم) = حمله بهش"),
        ("کاروان", "اعزام ۲ تا ۴ نفره — روزی یک‌بار"),
        ("برج", "برج موگن"),
        ("تیم", "تیم نبرد"),
    ]},
    "grow": {"btn": "هیولا", "emoji": "creature", "title": "قوی‌تر کردن هیولا", "items": [
        ("ارتقا", "تغذیه (موش/مرغ/گربه) و ارتقای اعضا"),
        ("تجهیزات", "چهار جایگاه تجهیزات"),
        ("کلکسیون", "همه‌ی هیولاهات"),
        ("انتخاب", "عوض‌کردن هیولای فعال"),
        ("ترکیب", "۲ هیولای هم‌نام → ⭐ بیشتر"),
        ("غار", "تخم‌گذاری و هیولای تازه"),
    ]},
    "econ": {"btn": "اقتصاد", "emoji": "coin", "title": "اقتصاد و جایزه", "items": [
        ("معدن", "جمع‌آوری طلا/دی‌ان‌ای/الماس"),
        ("باکس", "باکس ژنتیکی و باکس هیولا"),
        ("گردونه", "گردونه‌ی روزانه (رایگان)"),
        ("فال هیولا", "فال روزانه با جایزه (رایگان)"),
        ("تف‌بازی", "سه بازی دونفره، فکری و خنده‌دار (ریپلای = دعوت همون نفر)"),
        ("جایزه", "جایزه‌ی هر ۵ دقیقه («کایجو» هم)"),
        ("ماموریت", "مأموریت‌های روزانه"),
        ("صرافی", "طلا↔دی‌ان‌ای و تجهیزات↔بلیط (یا «مبادله» / «تبدیل»)"),
        ("تبدیل دی‌ان‌ای به طلا", "مستقیم سراغ مقدار · «تبدیل طلا به دی‌ان‌ای» برعکسش"),
        ("موجودی", "دارایی‌هات"),
        ("فروشگاه", "فروشگاه روزانه"),
        ("کیمیاگری", "مُهر خرد/آذر/سیمرغ و قربانی"),
        ("کوله", "تجهیزات و آیتم‌هات"),
        ("انبار", "جعبه‌ها و بلیت‌های ذخیره‌شده"),
        ("کازینو", "بازی‌های شانسی"),
        ("پاس", "پاس ماهانه"),
        ("دستاورد", "دستاوردها و جایزه‌هاشون"),
        ("لقب", "لقب‌هات"),
        ("اشتراک", "اشتراک ویژه"),
    ]},
    "base": {"btn": "پایگاه", "emoji": "building", "title": "پایگاه و پیشرفت", "items": [
        ("امروز", "پاداش‌های امروز"),
        ("دریافت همه", "همه‌ی پاداش‌های آماده با یه پیام"),
        ("برداشت", "برداشت از همه‌ی ساختمون‌ها"),
        ("ارتقا ساختمان", "ساختمون‌ها و ارتقاشون"),
        ("پژوهش", "آزمایشگاه پژوهش · «پژوهش آتش» = شروع مستقیم"),
        ("آهنگری", "ارتقای تجهیزات"),
        ("سرم", "آزمایشگاه سرم"),
        ("ساخت سرم غول ۲", "ساخت مستقیم (اسم سرم + تعداد)"),
        ("تکمیل سرم", "تموم کردن همه با الماس"),
        ("حذف سرم", "لغو یا دور ریختن سرم"),
        ("تاجر", "سفارش‌های تاجر"),
        ("اعزامی", "مأموریت‌های اعزامی · «برداشت اعزامی»"),
        ("انرژی", "انرژیت و پر کردنش"),
    ]},
    "dg": {"btn": "سیاه‌چال", "emoji": "dungeon_pit", "title": "سیاه‌چال و رویدادها", "items": [
        ("سیاه‌چال", "پنل سیاه‌چال"),
        ("سیاه‌چال کابوس", "ورود مستقیم (معمولی / سخت / کابوس / بی‌انتها)"),
        ("ادامه سیاه‌چال", "برگشت به ورودی که بازه"),
        ("جدول بی‌انتها", "جدول هفتگی بی‌انتها"),
        ("فرم سیاه", "هسته‌ها و هیولاهای آماده‌ی فرم سیاه"),
        ("دانجن", "مرحله‌های دانجن"),
        ("جعبه‌ها", "جعبه‌های آرنا · «باز کردن جعبه» = باز کردن آماده‌ها"),
        ("غول سرگردان", "غول جهانی · «ضربه غول» = زدنش"),
        ("جام", "جام آخر هفته · «ثبت نام جام»"),
        ("جشنواره", "جشنواره‌ی ماهانه"),
    ]},
    "rank": {"btn": "گروه", "emoji": "trophy", "title": "جایگاه در گروه", "items": [
        ("هیولاش", "ریپلای روی یه بازیکن (یا کارتش) · «هیولاش @آیدی» یا «هیولاش آیدی‌عددی» (برعکسش هم) می‌شه"),
        ("جدول", "برترین‌های گروه"),
        ("جدول‌ها", "همه‌ی جدول‌ها: آرنا، فصل، لیگ، رید، اتحادها، برج، تف"),
        ("محافظ", "محافظ فعلی گروه"),
        ("تسخیر", "محافظ رو شکست بده و جاش رو بگیر"),
        ("حقوق", "حقوق روزانه‌ی محافظ"),
        ("استعفا", "کناره‌گیری از محافظی"),
    ]},
    "xfer": {"btn": "انتقال", "emoji": "gift", "title": "انتقال به بازیکن", "items": [
        ("انتقال طلا ۵۰۰", "انتقال طلا (ریپلای روی گیرنده)"),
        ("انتقال کایجو [کد]", "انتقال هیولا"),
        ("انتقال تجهیزات [کد]", "انتقال تجهیز"),
        ("انتقال خاموش", "قطعِ دریافت («انتقال روشن» = وصل)"),
    ]},
    "ally": {"btn": "اتحاد", "emoji": "alliance", "title": "اتحاد", "body": None},  # built dynamically
}
_CMD_MENU_ORDER = ("start", "fight", "grow", "econ", "base", "dg", "rank", "ally", "xfer")
# per-category button-registry emoji key (Premium, themeable), distinct per category
_CMD_BTN = {
    "start": "btn_report", "fight": "btn_attack", "grow": "btn_upgrade",
    "econ": "btn_biocrate", "rank": "btn_rank", "ally": "btn_alliance", "xfer": "btn_deposit",
    "base": "btn_buildings", "dg": "btn_dungeon",
}


def _ally_cmd_body() -> list[str]:
    return [
        "کلمه‌ی <code>اتحاد</code> رو بفرست تا منوی اتحاد باز شه. داخلش:",
        "",
        f"{get_emoji('battle')} <b>جنگ</b>",
        "• جنگ یک‌روزه — حریف هم‌قدرت، ۲۴ ساعت (با قوی‌ترین کایجوت)",
        "• جنگ هفتگی — جدول امتیاز هفتگی",
        "",
        f"{get_emoji('attack_action')} <b>شبیخون</b>",
        "• غارت خزانه‌ی اتحادهای دیگه",
        "",
        f"{get_emoji('building')} <b>ساختمون و خزانه</b>",
        "• ارتقای ساختمون‌های اتحاد · واریز به خزانه",
        "",
        f"{get_emoji('trophy')} <b>رتبه‌بندی</b>",
        "• جدول رید اتحاد · برترین اتحادها",
        "",
        "<i>اگه هنوز عضو نیستی، از همون منو می‌تونی اتحاد بسازی یا عضو شی.</i>",
    ]


def _cmds_menu_card(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """A minimal hub of command categories — SHORT button labels, two per row."""
    text = (
        f"{get_emoji('book')} <b>دستورات گروه</b>\n\n"
        "توی گروه اسلش لازم نیست؛ فقط کلمه رو بفرست (مثلاً <code>هیولا</code>).\n"
        "<i>یه دسته رو انتخاب کن:</i>"
    )
    btns = [btn(_CMD_CATS[k]["btn"], emoji_key=_CMD_BTN.get(k, "btn_report"),
                style=NAV, callback_data=f"grph:c_{k}:{user_id}") for k in _CMD_MENU_ORDER]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([btn("راهنمای اصلی", emoji_key="btn_back", style=BACK, callback_data=f"grph:__menu__:{user_id}")])
    return text, InlineKeyboardMarkup(rows)


def _cmds_cat_card(cat_key: str, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    cat = _CMD_CATS.get(cat_key)
    if cat is None:
        return _cmds_menu_card(user_id)
    lines = [f"{get_emoji(cat['emoji'])} <b>{cat['title']}</b>", ""]
    if cat_key == "ally":
        lines += _ally_cmd_body()
    else:
        for word, desc in cat["items"]:
            lines.append(f"• <code>{word}</code> — {desc}")
    rows = [
        [btn("دسته‌ها", emoji_key="btn_back", style=BACK, callback_data=f"grph:cmds:{user_id}")],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _help_back_rows(user_id: int):
    return [
        [btn("راهنمای اصلی", emoji_key="btn_back", style=BACK, callback_data=f"grph:__menu__:{user_id}")],
    ]


def _help_topic_card(topic_key: str, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """A concept page — how a mechanic works, with no word to type."""
    found = keywords.topic(topic_key)
    if found is None:
        return _help_card(user_id)
    emoji_key, title, blurb, rows = found

    lines = [f"{get_emoji(emoji_key)} <b>{title}</b>", "", f"<i>{blurb}</i>", ""]
    for heading, body in rows:
        lines.append(_RULE)
        lines.append(f"<b>{heading}</b>")
        lines.append(body)
        lines.append("")
    return "\n".join(lines).rstrip(), InlineKeyboardMarkup(_help_back_rows(user_id))


def _help_section_card(section_key: str, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """One category of words: each trigger, what it does, and its rules.

    Each entry is fenced by a rule and its rules sit in their own quote block —
    without that the descriptions and the bullet lists ran into each other and
    the page read as one undifferentiated paragraph.
    """
    if section_key.startswith("t_"):
        return _help_topic_card(section_key[2:], user_id)
    found = keywords.section(section_key)
    if found is None:
        return _help_card(user_id)
    _key, emoji_key, title, blurb, actions = found

    lines = [f"{get_emoji(emoji_key)} <b>{title}</b>", "", f"<i>{blurb}</i>", ""]
    for action in actions:
        lines.append(_RULE)
        # the word is wrapped in <code> so a tap copies it, ready to paste and send
        lines.append(
            f"{get_emoji(keywords.emoji_key_for(action))} <code>{keywords.word_for(action)}</code>"
            "  <i>(بزن روش تا کپی شه)</i>"
        )
        lines.append(keywords.describe(action))
        lines.append("<blockquote>" + "\n".join(keywords.how(action)) + "</blockquote>")
        lines.append("")
    return "\n".join(lines).rstrip(), InlineKeyboardMarkup(_help_back_rows(user_id))


# ── the sections promoted from DM-only into the group ───────────────────────
#
# These used to answer "go to the DM". They're here now because the group is
# where people actually are, and a game you can only play alone in a DM isn't a
# group game. Only the *interactive pickers* (choosing which creature to fuse,
# which slot to equip) stay in the DM — those need long scrollable lists that
# would bury a group chat.
#
# Every button below is owner-scoped: `grpa:` callbacks carry the id of whoever
# summoned the card and refuse anyone else, because in a shared chat a keyboard
# is visible to everybody.


def _act(action: str, user_id: int, arg: str = "") -> str:
    return f"grpa:{action}:{user_id}" + (f":{arg}" if arg else "")


_GRP_UPG_STEPS = (1, 5, 10)


def _upgrade_card(user, creature, energy, step: int = 1, max_energy: int | None = None) -> tuple[str, InlineKeyboardMarkup]:
    """A compact but COMPLETE group upgrade panel: capsule feeding + the four body-part
    upgrades with a ×1/×5/×10 selector (each tap buys `step` levels at once), live levels
    and gold costs. Gear/fusion still live in the DM."""
    from game.creature import part_bulk_cost, total_capsules
    from game.energy import get_max_energy

    import html as _html

    max_energy = get_max_energy(user) if max_energy is None else max_energy
    step = step if step in _GRP_UPG_STEPS else 1
    cap = constants.part_upgrade_cap(creature.rarity, creature.star_level, creature.element)
    max_level = constants.creature_max_level(creature.rarity, creature.star_level)
    part_rows = []
    for part, cfg in constants.BODY_PARTS.items():
        lvl = getattr(creature, f"{part}_lvl")
        if lvl >= cap:
            part_rows.append([cfg["label"], f"{lvl}/{cap}", "🔒", "—"])
        else:
            n = min(step, cap - lvl)
            part_rows.append([
                cfg["label"],
                f"{lvl}/{cap}",
                f"+{n}",
                f"{part_bulk_cost(lvl, n, creature.rarity):,}",
            ])
    text = rich_page(
        f"🔧 <b>ارتقای {_html.escape(creature_name(creature))}</b><br/>"
        f"🎖 سطح <code>{creature.level}</code>/<code>{max_level}</code> · "
        f"هر دکمه = +<code>{step}</code> سطح<br/>"
        f"🍽 غذا <code>{total_capsules(user)}</code> · "
        f"🪙 <code>{user.coins:,}</code> · "
        f"⚡ <code>{energy}</code>/<code>{max_energy}</code>",
        html_table(["عضو", "سطح", "خرید", "هزینه"], part_rows),
    )
    step_row = [
        btn(("• " if s == step else "") + f"×{s}", style=(CONFIRM if s == step else NAV),
            callback_data=_act("upgstep", user.id, str(s)))
        for s in _GRP_UPG_STEPS
    ]
    from bot.handlers.private import part_upgrade_rows   # same «بال 12/60 · +5» buttons as the DM panel

    rows = [
        [btn("تغذیه", emoji_key="btn_feed", style=BUILD, callback_data=_act("feedcap", user.id))],
        step_row,
        *part_upgrade_rows(creature, step, lambda part: _act(f"up_{part}", user.id, str(step))),
        [btn("هیولا", emoji_key="btn_creature", style=NAV, callback_data=_scoped("creature", user.id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _feedcap_group_card(user, creature, caps: dict, maxed: bool) -> tuple[str, InlineKeyboardMarkup]:
    """Group capsule-feeding panel — scoped to the summoner. Mirrors the DM one."""
    max_level = constants.creature_max_level(creature.rarity, creature.star_level)
    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [
        f"🧪 <b>تغذیهٔ {creature_name(creature)}</b>",
        f"🎖 سطح: <code>{creature.level}</code>/<code>{max_level}</code>",
        div,
        "چه موجودی بدم هیولات بخوره؟",
    ]
    for tier in constants.XP_CAPSULE_ORDER:
        cfg = constants.XP_CAPSULES[tier]
        lines.append(f"{cfg['emoji']} {cfg['label']}: <code>{caps.get(tier, 0)}</code>\n   <i>(+<code>{cfg['xp']:,}</code> امتیاز تجربه)</i>")
    rows = []
    if maxed:
        lines.append(f"\n{div}\n🔒 <i>به سقف سطح رسیده — تغذیه بی‌فایده‌ست.</i>")
    elif sum(caps.values()) == 0:
        lines.append(f"\n{div}\n<i>حیوونی برای تغذیه نداری. از «فروشگاه روزانه» (پیوی) بخر یا از جایزه‌ها بگیر.</i>")
    else:
        for tier in constants.XP_CAPSULE_ORDER:
            cfg = constants.XP_CAPSULES[tier]
            n = caps.get(tier, 0)
            if n <= 0:
                continue
            rows.append([
                btn(f"{cfg['emoji']} +۱", style=BUILD, callback_data=_act("fcfeed", user.id, f"one:{tier}")),
                btn(f"همه ({n})", style=BUILD, callback_data=_act("fcfeed", user.id, f"allt:{tier}")),
            ])
        rows.append([btn("مصرف همه", emoji_key="btn_confirm", style=CONFIRM,
                         callback_data=_act("fcfeed", user.id, "all:x"))])
    rows.append([btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_scoped("upgrade", user.id))])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _hunt_card(
    user, target, energy, *, max_energy=None, quote=None, sub_info=None,
) -> tuple[str, InlineKeyboardMarkup]:
    """Render-only: no ORM. Quote/sub_info/max_energy come from `_card_sync`."""
    from bot.handlers.energy import charge_button_rows
    from game import constants as _c

    max_energy = int(max_energy or _c.MAX_ENERGY)
    quote = quote or {
        "needed": max(0, max_energy - int(energy)),
        "max_energy": max_energy,
        "cost": 0,
        "base_cost": 0,
        "gold": False,
        "half_amount": 0,
        "half_cost": 0,
        "base_half_cost": 0,
        "escalate_mult": 1,
        "escalate_hint": "",
    }
    # Button label must match confirm (`enr:ask`) — always the real escalated cost.
    cost = int(quote.get("cost") or 0)
    div = "━━━━━━━━━━━━━━━━━━━━"

    if energy <= 0:
        sub_info = sub_info or {}
        # Escalate hint stays on owner-only confirm; buttons are owner-scoped.
        rows = []
        if sub_info.get("is_active"):
            sub_name = sub_info.get("tier_name", "اشتراک ویژه")
            badge = sub_info.get("badge", "✨")
            days_left = sub_info.get("days_left", 0)
            hours_left = sub_info.get("hours_left", 0)
            status_text = (
                f"{badge} <b>{sub_name}</b> برای شما فعال است\n"
                f"⏳ زمان باقی‌مانده: <code>{days_left}</code> روز و <code>{hours_left}</code> ساعت\n\n"
                f"<blockquote>💡 سقف انرژی شما {max_energy} است. می‌توانید با الماس شارژ کنید:</blockquote>"
            )
            rows.extend(charge_button_rows(user.id, quote, origin="ghunt", full_cost=cost))
        else:
            status_text = (
                f"<blockquote>"
                f"👑 <b>مزایای اشتراک نقره‌ای:</b>\n"
                f"⚡️ سقف انرژی ۲ برابر (۶۰ به جای ۳۰)\n"
                f"📋 باز شدن خودکار جعبه‌های آرنا\n"
                f"🏹 +۲۵٪ غنیمت شکار خودکار\n"
                f"🥈 نشان پرمیوم نقره‌ای\n"
                f"💰 قیمت: ۱۰۰ هزار تومان"
                f"</blockquote>"
            )
            rows.extend(charge_button_rows(user.id, quote, origin="ghunt", full_cost=cost))

        full_text = (
            f"{get_emoji('energy')} <b>انرژی شما تمام شده است!</b> (<code>{energy}</code>/<code>{max_energy}</code>)\n\n"
            f"{status_text}"
        )
        return full_text, InlineKeyboardMarkup(rows)

    if target is None:
        return (
            f"{get_emoji('hunt')} حریفی پیدا نشد — دوباره امتحان کن.",
            group_footer_keyboard(user.id),
        )

    scout_price = target.get("scout_cost", 0)
    nxt = btn("حریف بعدی", emoji_key="btn_scout_next", style=NAV,
              callback_data=_act("hunt_next", user.id))

    # Same special events as DM hunt — group used to render them as a 0-power wild
    # and «حمله» ran resolve_hunt, so thief/fork/spring never paid correctly.
    if target.get("is_encounter"):
        enc = target.get("enc_type") or ""
        lines = [
            "✨ <b>رویداد غیرمنتظره در شکار!</b>",
            div,
            f"📌 <b>{target.get('title') or target.get('name')}</b>",
            f"<blockquote>{target.get('desc', '')}</blockquote>",
            f"{get_emoji('energy')} انرژی شما: <code>{energy}</code>/<code>{max_energy}</code>",
            f"🔍 حریف بعدی: <code>{scout_price:,}</code> طلا",
        ]
        rows = []
        if enc == "chest":
            rows.append([btn("باز کردن صندوق", emoji_key="btn_confirm", style=CONFIRM,
                             callback_data=_act("henc", user.id, "chest:open"))])
            rows.append([btn("رها کردن", emoji_key="btn_cancel", style=NAV,
                             callback_data=_act("henc", user.id, "chest:leave")), nxt])
        elif enc == "thief":
            rows.append([btn("حمله به دزد", emoji_key="btn_attack", style=BATTLE,
                             callback_data=_act("henc", user.id, "thief:fight"))])
            rows.append([btn("صرف‌نظر", emoji_key="btn_cancel", style=NAV,
                             callback_data=_act("henc", user.id, "thief:leave")), nxt])
        elif enc == "fork":
            rows.append([
                btn("غار کریستالی", emoji_key="btn_diamond", style=PRIMARY,
                    callback_data=_act("henc", user.id, "fork:crystal")),
                btn("دشت آتشفشانی", emoji_key="btn_charge", style=SHOP,
                    callback_data=_act("henc", user.id, "fork:volcano")),
            ])
            rows.append([nxt])
        elif enc == "spring":
            rows.append([btn("نوشیدن از چشمه", emoji_key="btn_energy", style=CONFIRM,
                             callback_data=_act("henc", user.id, "spring:drink"))])
            rows.append([btn("عبور", emoji_key="btn_cancel", style=NAV,
                             callback_data=_act("henc", user.id, "spring:leave")), nxt])
        else:
            rows.append([nxt])
        return "\n".join(lines), InlineKeyboardMarkup(rows)

    from bot.handlers.private import element_advantage_line

    coin_reward = target["reward"]
    dna_reward = target.get("dna_reward", 0)
    my_power = target.get("my_power", 0)
    adv = element_advantage_line(target.get("my_element"), target["element"])
    # mirrors the DM hunt card line for line: you → opponent → element → reward → cost
    lines = [
        f"{get_emoji('hunt')} <b>شکار · حریف پیدا شد</b>",
        div,
        f"💪 قدرت شما: <code>{my_power:,}</code>",
        f"🏰 حریف: <b>{target['name']}</b> <i>({target['tier_label']})</i>",
        f"🎯 عنصر حریف: {constants.element_label(target['element'])}",
        f"⚔️ قدرت حریف: <code>{target['power']:,}</code>",
    ]
    if adv:
        lines.append(adv)
    lines += [
        div,
        f"🎁 جایزه برد: {get_emoji('coin')} <code>+{coin_reward:,}</code> · {get_emoji('dna')} <code>+{dna_reward:,}</code>",
        f"{get_emoji('energy')} هزینه حمله: <code>{constants.HUNT_ENERGY_COST}</code> انرژی "
        f"(داری <code>{energy}</code>/<code>{max_energy}</code>)",
        f"🔍 حریف بعدی: <code>{scout_price:,}</code> طلا",
    ]
    rows = [
        [
            btn("حمله", emoji_key="btn_attack", style=BATTLE,
                callback_data=_act("hunt_go", user.id, f"{target['tier']}:{target['seed']}")),
            nxt,
        ],
        # no confirm step in the group: one tap spends ALL energy, so the label says so
        # (the exact amount is on the cost line above)
        [btn("شکار خودکار", emoji_key="btn_autohunt", style=BATTLE,
             callback_data=_act("autohunt", user.id))],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _arena_home_card(user, shielded_for: int = 0, energy: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    """Typed «آرنا» in a group — only «جستجوی حریف» (teams/chests stay in the DM)."""
    from game.energy import get_max_energy

    trophy = get_emoji("trophy")
    max_energy = get_max_energy(user)
    lg = constants.league_for_cup(user.cup)
    lines = [
        f"{trophy} <b>آرنا</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{trophy} کاپ: <code>{user.cup:,}</code>",
        f"{lg['emoji']} لیگ: <b>{lg['name']}</b>",
        f"{get_emoji('energy')} انرژی: <code>{energy}</code>/<code>{max_energy}</code>",
    ]
    if shielded_for > 0:
        lines.append(
            f"{constants.ARENA_SHIELD_EMOJI} {constants.ARENA_SHIELD_LABEL}: "
            f"<code>{max(1, shielded_for // 3600)}</code> ساعت مونده"
        )
    rows = [[btn(
        "جستجوی حریف", emoji_key="btn_attack", style=BATTLE,
        callback_data=_act("arena_find", user.id),
    )]]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _arena_card(user, opponent, loot, shielded_for, data=None) -> tuple[str, InlineKeyboardMarkup]:
    """Opponent-found card — same actions as the DM (attack / details / swap / next / back)."""
    data = data or {}
    if opponent is None:
        return _arena_home_card(user, shielded_for, data.get("energy", 0))
    from bot.buttons import details_btn
    from bot.handlers.arena import WEAK_FIGHTER_NOTE, _opp_ref
    from bot.handlers.private import element_advantage_line
    from game import arena as _arena
    from game.energy import get_max_energy

    max_energy = get_max_energy(user)
    my_power = data.get("my_power", 0)
    energy = data.get("energy", 0)
    my_element = data.get("my_element")
    dna_win = data.get("dna_win", 0)
    opp_element = opponent.get("element")
    adv = element_advantage_line(my_element, opp_element)
    win_cup = _arena.cup_delta(user, opponent["cup"], True, my_power)
    loss_cup = _arena.cup_delta(user, opponent["cup"], False, my_power)
    my_tag = f" · {constants.element_label(my_element)}" if my_element else ""
    opp_tag = f" · {constants.element_label(opp_element)}" if opp_element else ""
    div = "━━━━━━━━━━━━━━━━━━━━"
    trophy = get_emoji("trophy")
    cost = constants.ARENA_ATTACK_ENERGY_COST
    ref = _opp_ref(opponent)
    lines = [
        f"{get_emoji('battle')} <b>آرنا · حریف پیدا شد</b>",
        div,
        f"🦅 موجود شما: <b>{data.get('my_name', '—')}</b>{my_tag}",
        f"💪 قدرت شما: <code>{my_power:,}</code> · {trophy} کاپ <code>{user.cup:,}</code>",
        f"👤 حریف: <b>{opponent['label']}</b>",
        f"{get_emoji('opponent_creature', '👹')} موجود حریف: <b>{opponent.get('creature_name', '؟')}</b>{opp_tag}",
        f"💀 قدرت حریف: <code>{opponent['power']:,}</code> · {trophy} کاپ <code>{opponent['cup']:,}</code>",
    ]
    if adv:
        lines.append(adv)
    lines += [
        div,
        f"🎁 جایزه برد: {get_emoji('coin')} <code>+{loot:,}</code> · {get_emoji('dna')} <code>+{dna_win:,}</code>",
        f"{trophy} کاپ: برد <code>+{win_cup}</code> | باخت <code>{loss_cup}</code>",
        *([] if loss_cup else [WEAK_FIGHTER_NOTE]),
        f"{get_emoji('energy')} هزینه حمله: <code>{cost}</code> انرژی "
        f"(داری <code>{energy}</code>/<code>{max_energy}</code>)",
    ]
    if shielded_for:
        lines.append(
            f"{constants.ARENA_SHIELD_EMOJI} <i>{constants.ARENA_SHIELD_LABEL} داری "
            f"(<code>{max(1, shielded_for // 3600)}</code> ساعت) — هر حمله "
            f"{constants.SHIELD_ATTACK_COST_HOURS} ساعت ازش کم می‌کنه.</i>"
        )
    rows = [
        [btn(f"حمله · {cost} انرژی", emoji_key="btn_attack", style=BATTLE,
             callback_data=_act("arena_go", user.id, ref))],
        [
            details_btn(_act("arena_details", user.id), "جزئیات"),
            btn("تعویض", emoji_key="btn_swap", style=NAV, callback_data=_act("arena_swap", user.id)),
            btn("حریف بعدی", emoji_key="btn_recheck", style=NAV, callback_data=_act("arena_find", user.id)),
        ],
        [btn("بازگشت به آرنا", emoji_key="btn_back", style=BACK, callback_data=_act("arena_back", user.id))],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _mine_card(user, mine: dict, *, workers_mode: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    d = mine.get("diamond_collector", {})
    g = mine.get("gold_collector", {})
    n = mine.get("dna_lab", {})
    dust = mine.get("dust_mine", {})

    alert_txt = ""
    alert_gold = mine.get("alert_gold", 0)
    alert_dna = mine.get("alert_dna", 0)
    if alert_gold > 0 or alert_dna > 0:
        alert_txt = (
            f"⚠️ <b>هشدار غارت:</b> "
            f"<code>{alert_gold:,}</code> طلا و <code>{alert_dna:,}</code> دی‌ان‌ای غارت شد.<br/>"
        )

    def _lvl_cell(x):
        return str(x.get("level", 0)) if x.get("level", 0) > 0 else "🔒"

    def _ready_cell(x):
        # Pad so the rich table opens full-width on first paint (same feel as after collect).
        return f"<code>{x.get('pending', 0):>8,}</code>"

    caption = f"{alert_txt}⛏ <b>معدن و استخراج</b>"
    text = rich_page(
        caption,
        html_table(
            ["معدن", "سطح", "آماده برداشت"],
            [
                ["🏭 طلا", _lvl_cell(g), _ready_cell(g)],
                ["🧬 دی‌ان‌ای", _lvl_cell(n), _ready_cell(n)],
                ["💎 الماس", _lvl_cell(d), _ready_cell(d)],
                ["⛏ خاکه", _lvl_cell(dust), _ready_cell(dust)],
            ],
            compact=False,
        ),
    )
    if workers_mode:
        worker_btns = []
        for key, short in (
            ("gold_collector", "طلا"),
            ("dna_lab", "دی‌ان‌ای"),
            ("diamond_collector", "الماس"),
            ("dust_mine", "خاکه"),
        ):
            info = mine.get(key) or {}
            bid = info.get("id")
            lvl = info.get("level", 0)
            if bid and lvl > 0:
                worker_btns.append(btn(
                    f"{short} ({info.get('workers', 0)}/{info.get('slots', 0)})",
                    emoji_key="btn_workers", style=PRIMARY,
                    callback_data=_act("wrk", user.id, f"mine:{bid}"),
                ))
            else:
                worker_btns.append(btn(
                    f"🔒 {short}", emoji_key="btn_workers", style=NAV,
                    callback_data=_act("wrk_locked", user.id),
                ))
        rows = [
            worker_btns[0:2],
            worker_btns[2:4],
            [btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_act("mine_home", user.id))],
        ]
    else:
        rows = [
            [btn("جمع‌آوری همه", emoji_key="btn_vault", style=CONFIRM, callback_data=_act("collect_all", user.id))],
            [
                btn("طلا", emoji_key="btn_bld_gold_collector", style=BUILD, callback_data=_act("collect_gold", user.id)),
                btn("دی‌ان‌ای", emoji_key="btn_bld_dna_lab", style=BUILD, callback_data=_act("collect_dna", user.id)),
                btn("الماس", emoji_key="btn_bld_diamond_collector", style=BUILD, callback_data=_act("collect_diamond", user.id)),
                btn("خاکه", emoji_key="btn_bld_dust_mine", style=BUILD, callback_data=_act("collect_dust", user.id)),
            ],
            [btn("تغییر کارگران", emoji_key="btn_workers", style=PRIMARY, callback_data=_act("wrk_mode", user.id))],
        ]
    return text, InlineKeyboardMarkup(rows)


def _box_card(user) -> tuple[str, InlineKeyboardMarkup]:
    """The box chooser: both kinds open right here in the group (scoped to the summoner)."""
    text = (
        f"{get_emoji('diamond')} <b>باکس‌ها</b>\n\n"
        "🧬 ژنتیکی (طلا/DNA) یا 👹 هیولا (الماس) — کدوم؟\n"
        "<i>درصدها توی راهنمای هر باکسه.</i>"
    )
    rows = [
        [
            btn("باکس ژنتیکی", emoji_key="btn_biocrate", style=SHOP, callback_data=_act("box_genetic", user.id)),
            btn("باکس هیولا", emoji_key="btn_diamond_box", style=SHOP, callback_data=_act("mbox", user.id)),
        ],
    ]
    return text, InlineKeyboardMarkup(rows)


# ── 👹 monster box (diamond box) — full flow in-group, scoped to the summoner ──
def _mbox_list_card(user) -> tuple[str, InlineKeyboardMarkup]:
    from game.lootbox import can_claim_free_diamond_box

    free_tiers = [t for t in ("bronze", "silver") if can_claim_free_diamond_box(user, t)]
    free_line = ""
    if free_tiers:
        names = ["برنزی" if t == "bronze" else "نقره‌ای" for t in free_tiers]
        free_line = f"\n🎁 <b>باکس رایگان امروز: {' و '.join(names)} آماده دریافت!</b>"
    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [
        f"{get_emoji('diamond_box')} <b>باکس هیولا</b>",
        f"{get_emoji('diamond')} الماس: <code>{user.diamonds:,}</code>{free_line}",
        div,
        "یه باکس انتخاب کن:",
    ]
    # NOTE: no trailing 💎 in the label — the Premium btn_diamond_box icon already shows a
    # diamond; a second one read as "two diamonds". Cost stays as the plain number.
    rows = []
    for tier, cfg in constants.DIAMOND_BOX_TIERS.items():
        if tier in free_tiers:
            cost_str = "رایگان"
        else:
            cost_str = f"{cfg['cost_diamonds']} 💎"
        rows.append([btn(f"{cfg['label']} ({cost_str})", emoji_key="btn_diamond_box", style=SHOP,
                         callback_data=_act("mbox_pick", user.id, tier))])
    rows.append([btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_scoped("box", user.id))])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _mbox_open_sync(tg_user, tier, mode):
    from game.lootbox import open_diamond_box, open_diamond_box_bulk

    user, _ = get_or_create_user(tg_user)
    if mode == "bulk":
        return "bulk", open_diamond_box_bulk(user, tier), user
    return "one", open_diamond_box(user, tier), user


def _mbox_result_card(user, tier: str, kind: str, result: dict) -> tuple[str, InlineKeyboardMarkup]:
    label = constants.DIAMOND_BOX_TIERS[tier]["label"]
    if kind == "bulk":
        from bot.handlers.lootbox import _bulk_summary_text

        text = _bulk_summary_text(label, result)
    else:
        from bot.loot_text import box_reveal

        text = box_reveal(label, result, free=bool(result.get("is_free")))
    rows = [
        [btn("یکی دیگه", emoji_key="btn_diamond_box", style=SHOP, callback_data=_act("mbox_pick", user.id, tier))],
        [btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_act("mbox", user.id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _mbox_detail_card(user, tier: str) -> tuple[str, InlineKeyboardMarkup]:
    from bot.handlers.lootbox import _diamond_box_detail_text
    from game.lootbox import BULK_PAY, can_claim_free_diamond_box, pity_left

    is_free = (tier in ("bronze", "silver") and can_claim_free_diamond_box(user, tier))
    left = pity_left(user, tier)
    text = (
        _diamond_box_detail_text(tier, is_free, left)
        + f"\n\n💎 موجودی: <code>{user.diamonds:,}</code>"
    )
    buy_label = "دریافت رایگان" if is_free else "خرید تکی"
    rows = [
        [
            btn(buy_label, emoji_key="btn_confirm", style=CONFIRM, callback_data=_act("mbox_open", user.id, f"{tier}:1")),
            btn(f"خرید بسته ×{BULK_PAY}", emoji_key="btn_diamond_box", style=SHOP,
                 callback_data=_act("mbox_open", user.id, f"{tier}:bulk")),
        ],
        [btn("راهنما · درصدها", emoji_key="btn_report", style=NAV, callback_data=_act("mbox_help", user.id, tier))],
        [btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_act("mbox", user.id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _mbox_help_card(user, tier: str) -> tuple[str, InlineKeyboardMarkup]:
    from bot.handlers.lootbox import _diamond_box_help_text
    from game.lootbox import pity_left

    text = _diamond_box_help_text(tier, pity_left(user, tier))
    rows = [[btn("بازگشت به باکس", emoji_key="btn_back", style=BACK, callback_data=_act("mbox_pick", user.id, tier))]]
    return text, InlineKeyboardMarkup(rows)


def _box_genetic_card(user) -> tuple[str, InlineKeyboardMarkup]:
    """Genetic-box TIER list — same tiers/prices as the DM (basic/rare/epic)."""
    tickets = getattr(user, "biocrate_tickets", 0)
    ticket_line = f" · 🎟 بلیط: <code>{tickets}</code>" if tickets else ""
    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [
        f"{get_emoji('biocrate')} <b>باکس ژنتیکی</b>",
        f"{get_emoji('coin')} طلا: <code>{user.coins:,}</code> · "
        f"{get_emoji('dna')} دی‌ان‌ای: <code>{user.dna_fragments:,}</code>{ticket_line}",
        div,
        "یه باکس انتخاب کن — درصدها توی راهنما:",
    ]
    rows = []
    from game.lootbox import priced_biocrate_cfg

    for t in constants.BIOCRATE_TIER_ORDER:
        cfg = priced_biocrate_cfg(user, t)
        rows.append([btn(
            f"{cfg['label']} ({cfg['gold']:,} طلا)",
            emoji_key="btn_biocrate", style=SHOP, callback_data=_act("bgx_pick", user.id, t)
        )])
    rows.append([btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_scoped("box", user.id))])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _bgx_detail_card(user, tier: str) -> tuple[str, InlineKeyboardMarkup]:
    """Short open screen + help button (odds on a separate card)."""
    from bot.handlers.lootbox import _biocrate_detail_text, _biocrate_ticket_note
    from game.lootbox import priced_biocrate_cfg

    tickets = getattr(user, "biocrate_tickets", 0)
    text = _biocrate_detail_text(tier, priced_biocrate_cfg(user, tier)) + _biocrate_ticket_note(tier, tickets)
    rows = [
        [
            btn("باز کردن ×۱", emoji_key="btn_confirm", style=CONFIRM,
                 callback_data=_act("bgx_open", user.id, f"{tier}:1")),
            btn("باز کردن ×۱۰", emoji_key="btn_biocrate", style=SHOP,
                 callback_data=_act("bgx_open", user.id, f"{tier}:10")),
        ],
        [btn("راهنما · درصدها", emoji_key="btn_report", style=NAV, callback_data=_act("bgx_help", user.id, tier))],
        [btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_act("box_genetic", user.id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _bgx_help_card(user, tier: str) -> tuple[str, InlineKeyboardMarkup]:
    from bot.handlers.lootbox import _biocrate_help_text
    from game.lootbox import priced_biocrate_cfg

    text = _biocrate_help_text(tier, priced_biocrate_cfg(user, tier))
    rows = [[btn("بازگشت به باکس", emoji_key="btn_back", style=BACK, callback_data=_act("bgx_pick", user.id, tier))]]
    return text, InlineKeyboardMarkup(rows)


def _bgx_open_sync(tg_user, tier, count):
    from game.lootbox import open_biocrate_batch

    from game.equipment import melt_unlocked

    user, _ = get_or_create_user(tg_user)
    summary = open_biocrate_batch(user, tier, count)
    summary["melt_ok"] = melt_unlocked(user)
    return summary, user


def _bgx_result_card(user, tier: str, count: int, summary: dict, context=None) -> tuple[str, InlineKeyboardMarkup]:
    from bot.handlers.lootbox import _bulk_summary_text
    from bot.loot_text import box_reveal

    label = constants.BIOCRATE_TIERS[tier]["label"]
    if count == 1:
        text = box_reveal(label, summary["single"], pay=summary)
    else:
        text = _bulk_summary_text(label, summary, pay=True)
    rows = [
        [btn("یکی دیگه", emoji_key="btn_biocrate", style=SHOP, callback_data=_act("bgx_pick", user.id, tier))],
        [btn("بازگشت", emoji_key="btn_back", style=BACK, callback_data=_act("box_genetic", user.id))],
    ]
    if context is not None:
        from bot.handlers.lootbox import _quick_melt_row

        melt_row = _quick_melt_row(context, summary)
        if melt_row:
            rows.insert(0, melt_row)
    return text, InlineKeyboardMarkup(rows)


def _wheel_card(user, spun_today) -> tuple[str, InlineKeyboardMarkup]:
    if spun_today:
        text = (
            f"{get_emoji('wheel')} <b>گردونه‌ی شانس روزانه</b>\n\n"
            "امروز چرخوندیش — فردا دوباره بیا."
        )
        return text, group_footer_keyboard(user.id)
    text = (
        f"{get_emoji('wheel')} <b>گردونه‌ی شانس روزانه</b>\n\n"
        "<blockquote>🎁 روزی یک‌بار رایگان؛ هرچی هیولات قوی‌تر، جایزه بزرگ‌تر:\n"
        "💰 طلا · 🧬 دی‌ان‌ای · 💎 الماس · خاکه · ⏱ کارت سرعت\n"
        "🐾 هیولا · ⚔️ تجهیزات · جک‌پات\n"
        "🔥 روز هفتم پشت‌سرهم: چرخش بزرگ، فقط جایزه‌های درشت\n"
        "👑 گردونه‌ی طلایی توی پیوی و مینی‌اپ، برای اشتراک طلایی</blockquote>"
    )
    rows = [[btn("گردونه شانس", emoji_key="btn_wheel", style=SHOP, callback_data=_act("wheel_spin", user.id))]]
    return text, InlineKeyboardMarkup(rows)


def _login_cal_card(user, preview: dict, week: int | None = None) -> tuple[str, InlineKeyboardMarkup]:
    """Same week nav/chips as private calendar — no back, no group footer."""
    from game.login_calendar import (
        LOGIN_CALENDAR_DAYS,
        WEEKS,
        focus_day,
        format_calendar_html,
        week_index_for_day,
    )

    progress = int(preview.get("day") or 0)
    if week is None:
        week = week_index_for_day(
            LOGIN_CALENDAR_DAYS if progress >= LOGIN_CALENDAR_DAYS else focus_day(progress)
        )
    week = max(0, min(WEEKS - 1, int(week)))
    text = format_calendar_html(
        preview,
        intro=f"برای <b>{lab_mention(user)}</b>",
        week=week,
    )
    nav: list = []
    if week > 0:
        nav.append(btn("◀️ هفته قبل", style=PRIMARY,
                       callback_data=_scoped_pg("login_cal", user.id, week - 1)))
    if week < WEEKS - 1:
        nav.append(btn("هفته بعد ▶️", style=PRIMARY,
                       callback_data=_scoped_pg("login_cal", user.id, week + 1)))
    rows: list[list] = []
    if nav:
        rows.append(nav)
    rows.append([
        btn(
            f"{'●' if i == week else '○'}{i + 1}",
            style=CONFIRM if i == week else PRIMARY,
            callback_data=_scoped_pg("login_cal", user.id, i),
        )
        for i in range(WEEKS)
    ])
    return text, InlineKeyboardMarkup(rows)


def _casino_card(user) -> tuple[str, InlineKeyboardMarkup]:
    """The casino home, playable right here in the group. One inline button per
    table (scoped to the summoner), tapping opens a confirm step."""
    from game import casino

    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [
        f"{get_emoji('casino')} <b>کازینو</b>",
        "<blockquote>یه میز رو انتخاب کن. قماره — ممکنه ببری یا ببازی.</blockquote>",
        div,
        f"{get_emoji('coin')} موجودی طلا: <code>{user.coins:,}</code>",
        f"{get_emoji('diamond')} موجودی الماس: <code>{user.diamonds:,}</code>",
    ]
    rows = []
    for t in casino.tier_list():
        if t["daily"]:
            cost = "رایگان"
        else:
            cost = f"{t['cost']} " + ("الماس" if t["currency"] == "diamonds" else "طلا")
        rows.append([btn(f"{t['label']} ({cost})", emoji_key="btn_casino", style=SHOP, callback_data=_act("casino_pick", user.id, t["key"]))])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _casino_home_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return user


def _casino_play_sync(tg_user, tier):
    from game import casino

    user, _ = get_or_create_user(tg_user)
    prize = casino.play(user, tier)
    user.refresh_from_db()  # play() may have charged via a locked re-fetch
    return prize, user.coins, user.diamonds


def _casino_confirm(owner_id: int, tier: str) -> tuple[str, InlineKeyboardMarkup]:
    cfg = constants.CASINO_TIERS[tier]
    div = "━━━━━━━━━━━━━━━━━━━━"
    if cfg["daily"]:
        cost_line = "رایگان (روزی یک‌بار — همون قرعه‌کشی)"
    else:
        cur = "💎 الماس" if cfg["currency"] == "diamonds" else "طلا"
        cost_line = f"شرط: <code>{cfg['cost']}</code> {cur}"
    text = (
        f"<b>{cfg['label']}</b>\n"
        f"{div}\n"
        f"<blockquote>{cfg['desc']}\n{cost_line}\n\n"
        "ممکنه جایزه‌ی بزرگ ببری یا هیچی گیرت نیاد. مطمئنی؟</blockquote>"
    )
    rows = [
        [btn("چرخاندن تاس", emoji_key="btn_casino", style=CONFIRM, callback_data=_act("casino_play", owner_id, tier))],
        [btn("بازگشت", emoji_key="btn_back", style=NAV, callback_data=_act("casino_home", owner_id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _casino_result(owner_id: int, tier: str, prize: dict, coins: int, diamonds: int) -> tuple[str, InlineKeyboardMarkup]:
    div = "━━━━━━━━━━━━━━━━━━━━"
    if prize["kind"] == "nothing":
        reveal = "😔 <b>باختی!</b> این دور چیزی نصیبت نشد."
    else:
        reveal = f"🎉 <b>بردی!</b>\n<tg-spoiler>{prize['label']}</tg-spoiler>"
    text = (
        f"<b>{constants.CASINO_TIERS[tier]['label']}</b>\n\n"
        f"{reveal}\n\n"
        f"{div}\n"
        f"💰 طلا: <code>{coins:,}</code>\n"
        f"💎 الماس: <code>{diamonds:,}</code>"
    )
    rows = [
        [btn("بازی مجدد", emoji_key="btn_casino", style=SHOP, callback_data=_act("casino_pick", owner_id, tier))],
        [btn("سایر میزها", emoji_key="btn_back", style=NAV, callback_data=_act("casino_home", owner_id))],
    ]
    return text, InlineKeyboardMarkup(rows)


def _fusion_card(user, pairs, built, cap) -> tuple[str | RichHtml, InlineKeyboardMarkup | None]:
    import html as _html

    if not built:
        return (
            f"{get_emoji('lab')} <b>ترکیب هیولا</b>\n\n🔒 اول باید 🔮 تالار ادغام رو توی پیوی بسازی.",
            None,
        )
    if not pairs:
        return (
            f"{get_emoji('lab')} <b>ترکیب هیولا</b>\n"
            "<blockquote>الان جفت آماده‌ای نداری. برای ترکیب به <b>دو هیولای هم‌نام، "
            "هم‌نایابی و هم‌ستاره</b> نیاز داری.</blockquote>",
            None,
        )
    rows = []
    for pair in pairs[:8]:
        rarity = constants.RARITY_LABELS[pair["rarity"]].split()[0]
        rows.append([
            _html.escape(rarity),
            f"<b>{_html.escape(pair['name'])}</b>",
            f"{pair['star']}★",
            str(pair["count"]),
            f"{pair['star'] + 1}★",
        ])
    return rich_page(
        f"🧬 <b>ترکیب هیولا</b> — سقف ⭐<code>{cap}</code> · جفت‌ها <b>۱۰۰٪</b> موفق",
        html_table(["رده", "گونه", "★", "تعداد", "→"], rows),
    ), None


def _alchemy_card(user, tickets: dict, dna: int, buffs: list, enabled: bool) -> tuple[str, InlineKeyboardMarkup | None]:
    """Group status for «کیمیاگری» — picker stays in PV (long lists bury the chat)."""
    from game import alchemy as alch

    div = "━━━━━━━━━━━━━━━━━━━━"
    lines = [f"⚗ <b>کیمیاگری</b>", div]
    if not enabled:
        lines.append("<b>فعلاً خاموشه.</b>")
        lines.append("<i>تا بالانس امتیاز و جوایز قفل بشه آیین قربانی باز نیست.</i>")
        return "\n".join(lines), None
    lines.append(
        "هیولا و تجهیز اضافه رو توی کوره بنداز؛ هرچی قربانی قوی‌تر، شانس جایزه‌ی اساطیری بیشتر."
    )
    lines.append("")
    lines.append(f"🧬 دی‌ان‌ای: <code>{dna:,}</code>")
    for size in alch.TICKET_SIZES:
        lines.append(
            f"🎟 {alch.TICKET_LABEL[size]}: <code>{tickets.get(size, 0)}</code> / "
            f"<code>{alch.TICKET_CAP[size]}</code>\n"
            f"   <i>{alch.TICKET_BLURB[size]}</i>"
        )
    lines.append(f"🌟 صبر طلایی (مُهر سیمرغ): <code>{int(user.alchemy_pity or 0)}/{alch.PITY_GOAL}</code>")
    if buffs:
        lines.append("")
        lines.append("<b>بوست‌های فعال:</b>")
        for b in buffs:
            extra = f" · {b['charges']} بار" if b.get("charges") else ""
            lines.append(f"• {b['label']}{extra}")
    lines.append("")
    lines.append(
        "<blockquote>آیین قربانی توی پیوی و مینی‌اپه؛ اینجا فقط موجودی مُهر و بوست‌هات رو می‌بینی.</blockquote>"
    )
    return "\n".join(lines), None


def _alchemy_sync(tg_user):
    from game import alchemy as alch
    from game import alchemy_buffs

    user, _ = get_or_create_user(tg_user)
    return {
        "user": user,
        "tickets": alch.ticket_balance(user),
        "dna": int(user.dna_fragments or 0),
        "buffs": alchemy_buffs.snapshot(user) if alch.ALCHEMY_ENABLED else [],
        "enabled": bool(alch.ALCHEMY_ENABLED),
    }


def _cave_left_text(seconds: int) -> str:
    """«2 ساعت و 5 دقیقه» / «12 دقیقه» / «40 ثانیه» — under a minute it used to say
    «0 ساعت و 0 دقیقه» although the pair was still in the cave."""
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"<code>{hours}</code> ساعت" + (f" و <code>{minutes}</code> دقیقه" if minutes else "")
    if minutes:
        return f"<code>{minutes}</code> دقیقه"
    return f"<code>{max(1, secs)}</code> ثانیه"


def _breeding_card(user, jobs, built, egg_count=0, max_jobs=1) -> tuple[str, InlineKeyboardMarkup]:
    """`jobs` = [(job, seconds_left), …] — every pair in the cave (a gold subscription holds two).
    A pair still mating gets «تسریع با الماس» (owner, 2026-12-03: it replaced the
    «مدیریت غار (پیوی)» link)."""
    from game.breeding import cave_finish_price

    lines = [f"🕳 <b>غار هیولا</b>"]
    rows = []
    if not built:
        lines.append("\n🔒 اول باید 🔮 تالار ادغام رو توی پیوی بسازی تا غار باز شه.")
    else:
        lines.append(f"✨ ظرفیت غار: <code>{len(jobs)}</code> / <code>{max_jobs}</code> جفت")
        if not jobs:
            lines.append(
                "\n<blockquote>یه جفت بفرست توی غار تا جفت‌گیری کنن و یه <b>تخم</b> بذارن. "
                "والدین بعد از تخم‌گذاری آزاد می‌شن. چی توی تخمه؟ تا سر باز نکنه معلوم نیست.</blockquote>"
            )
        for idx, (job, left) in enumerate(jobs, 1):
            num = f" #{idx}" if max_jobs > 1 or len(jobs) > 1 else ""
            if left <= 0:
                lines.append(f"\n💞 <b>جفت{num}: جفت‌گیری تموم شد!</b>\n▫️ <b>{job.parent_a.name}</b> + <b>{job.parent_b.name}</b>")
                lines.append("توی پیوی تخم رو بردار و والدها رو آزاد کن.")
            else:
                lines.append(f"\n💞 جفت{num} توی غار:\n▫️ <b>{job.parent_a.name}</b> + <b>{job.parent_b.name}</b>")
                lines.append(f"⏳ زمان باقی‌مانده: {_cave_left_text(left)}")
                price = cave_finish_price(job)
                rows.append([btn(f"تسریع با الماس{num} ({price} الماس)", emoji_key="btn_instant", style=PRIMARY,
                                 callback_data=_act("cave_rush", user.id, str(job.id)))])
        if jobs and len(jobs) < max_jobs:
            lines.append(f"\n➕ جا برای <code>{max_jobs - len(jobs)}</code> جفت دیگه هست (از پیوی بفرست).")
        if egg_count:
            lines.append(f"\n{get_emoji('egg')} <code>{egg_count}</code> تخم در حال رشد داری.")
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _cave_sync(tg_user):
    return _card_sync(tg_user, None, "breeding")


def _cave_rush_price_sync(tg_user, job_id: int):
    from bio_lab.models import BreedingJob
    from game import breeding as breeding_mod

    user, _ = get_or_create_user(tg_user)
    job = BreedingJob.objects.filter(id=job_id, owner=user).first()
    if job is None:
        raise GameError("این جفت دیگه توی غار نیست.")
    if breeding_mod.ready(job):
        raise GameError("جفت‌گیری همین الان تموم شد؛ توی پیوی تخم رو بردار.")
    return breeding_mod.cave_finish_price(job), breeding_mod.seconds_left(job), user.diamonds


def _cave_rush_sync(tg_user, job_id: int):
    from game import breeding as breeding_mod

    user, _ = get_or_create_user(tg_user)
    breeding_mod.finish_cave_with_diamonds(user, job_id=job_id)
    return _cave_sync(tg_user)


def _start_card(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"{get_emoji('egg')} <b>چطور شروع کنم؟</b>", ""]
    for line in keywords.how("start"):
        lines.append(line)
    lines.append("")
    lines.append(f"<i>برای دیدن همه‌ی کارها «{keywords.word_for('help')}» رو بفرست.</i>")
    rows = [
        [btn("راهنمای کامل", emoji_key="btn_report", style=NAV, callback_data=_scoped("help", user_id))],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


# ── sync data gathering ─────────────────────────────────────────────────────


def _require_creature(creature):
    if creature is None:
        raise GameError(constants.NO_KAIJU)


def _charge_hunt_scout_sync(tg_user):
    """Charge the scout cost for finding a hunt opponent (used on the fresh «شکار»)."""
    from game.energy import sync_energy
    from game.hunt import scout_cost

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    if creature is None:
        raise GameError(constants.NO_KAIJU)
    if sync_energy(user) <= 0:
        return
    cost = scout_cost(creature)
    if user.coins < cost:
        raise GameError(f"برای پیدا کردن حریف {cost} طلا لازمه (الان {user.coins} داری).")
    user.coins -= cost
    user.save(update_fields=["coins"])


def _grp_feedcap_view_sync(tg_user):
    from game.creature import capsule_counts, creature_is_maxed

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    _require_creature(creature)
    return user, creature, capsule_counts(user), creature_is_maxed(creature)


def _grp_upgrade_view_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    _require_creature(creature)
    return user, creature, sync_energy(user)


def _grp_upgrade_part_sync(tg_user, part, step):
    from game.creature import upgrade_part

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    _require_creature(creature)
    new_level, cost = upgrade_part(user, creature, part, step)
    return user, creature, new_level, cost, sync_energy(user)


def _grp_feedcap_do_sync(tg_user, kind, tier):
    from game.creature import capsule_counts, creature_is_maxed, feed_capsules
    from game.daily import check_missions, record_action

    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)
    _require_creature(creature)
    caps = capsule_counts(user)
    if kind == "one":
        plan = [(tier, 1)]
    elif kind == "allt":
        plan = [(tier, caps.get(tier, 0))]
    else:  # all — biggest first
        plan = [(t, caps.get(t, 0)) for t in reversed(constants.XP_CAPSULE_ORDER)]
    result = feed_capsules(user, creature, plan)
    record_action(user, "feed")
    check_missions(user, "feed")
    return user, creature, result, capsule_counts(user), creature_is_maxed(creature)


def _card_sync(tg_user, chat, action):
    """One DB round-trip per card. Everything the renderers need has to be
    resolved here — they run on the event loop."""
    user, _ = get_or_create_user(tg_user)
    group = get_or_create_group(chat) if chat is not None else None
    creature = get_active_creature(user)
    if creature is not None:
        from game import research

        # the renderers run on the event loop and read the research only from the creature
        # (or a process cache that may be cold) — without this «هیولا» showed the power
        # WITHOUT the lab's buffs
        research.attach_research(user, creature)
    data = {"user": user, "group": group, "creature": creature}

    if action in ("creature", "equipment"):
        _require_creature(creature)
        data["equipped"] = get_equipped_items(creature)
        data["slots"] = slot_loadout(user, creature)
    elif action == "collection":
        from bot.handlers.group import creature_powers
        from game.creature import list_creatures

        creatures = list(list_creatures(user))
        data["creatures"] = creatures
        data["powers"] = creature_powers(creatures)
    elif action == "select":
        from bot.handlers.group import creature_powers
        from game.creature import list_creatures

        creatures = list(list_creatures(user))
        powers = creature_powers(creatures)   # one query, not two per kaiju
        data["creatures"] = sorted(creatures, key=lambda c: powers[c.id], reverse=True)
        data["powers"] = powers
    elif action == "lab":
        from bio_lab.models import Creature

        data["creature_count"] = Creature.objects.filter(owner=user).count()
        data["energy"] = sync_energy(user)
    elif action == "upgrade":
        from game.energy import get_max_energy as _max_en

        _require_creature(creature)
        data["energy"] = sync_energy(user)
        data["max_energy"] = _max_en(user)
    elif action == "hunt":
        _require_creature(creature)
        from game.creature import creature_power
        from game.energy import get_max_energy as _max_en
        from game.energy import refill_quote
        from game.hunt import HUNT_TIERS, hunt_reward_roll, scout_cost, scout_one
        from game.subscription import get_subscription_info

        data["energy"] = sync_energy(user)
        data["max_energy"] = _max_en(user)
        # refill_quote hits DailyActionLog — must stay in this sync thread, never in `_render`
        data["quote"] = refill_quote(user)
        data["sub_info"] = get_subscription_info(user)
        if data["energy"] > 0:
            my_power = creature_power(creature, get_equipped_items(creature))
            target = scout_one(user, creature)
            target["scout_cost"] = scout_cost(creature)
            target["my_power"] = my_power
            target["my_element"] = creature.element
            if target.get("is_encounter"):
                # Special events (chest/thief/fork/spring) — not a wild fight card.
                data["target"] = target
            else:
                # scout_one returns the raw roll; the card needs it labelled and priced.
                # a single seed-based prize (not a range) — matches the actual payout
                target["tier_label"] = HUNT_TIERS[target["tier"]]["label"]
                from game import events as _events

                coin_reward, dna_reward = hunt_reward_roll(
                    my_power, target["tier"], target.get("seed"), _events.hunt_loot_mult(creature.element)
                )
                target["reward"] = coin_reward
                target["dna_reward"] = dna_reward
                data["target"] = target
        else:
            data["target"] = None
    elif action == "arena":
        # Home only — «جستجوی حریف» finds the opponent; don't auto-match on the word.
        from game import arena

        _require_creature(creature)
        data["shielded_for"] = arena.shield_remaining_seconds(user)
        data["energy"] = sync_energy(user)
    elif action == "mine":
        from game.buildings import get_or_create_buildings, pending_amount, produces
        from game.workers import assigned_creatures, worker_slots

        alert_gold = user.plundered_alert_gold or 0
        alert_dna = user.plundered_alert_dna or 0
        if alert_gold > 0 or alert_dna > 0:
            user.plundered_alert_gold = 0
            user.plundered_alert_dna = 0
            user.save(update_fields=["plundered_alert_gold", "plundered_alert_dna"])

        buildings = get_or_create_buildings(user)
        by_type = {b.building_type: b for b in buildings}
        mine = {
            "alert_gold": alert_gold,
            "alert_dna": alert_dna,
        }
        for t in ("diamond_collector", "gold_collector", "dna_lab", "dust_mine"):
            b = by_type.get(t)
            if b is None:
                mine[t] = {"level": 0, "pending": 0, "id": None, "workers": 0, "slots": 0}
                continue
            wcount = len(assigned_creatures(b)) if produces(t) and b.level > 0 else 0
            slots = worker_slots(b) if produces(t) and b.level > 0 else 0
            mine[t] = {
                "level": b.level,
                "pending": pending_amount(b),
                "id": b.id,
                "workers": wcount,
                "slots": slots,
            }
        data["mine"] = mine
    elif action == "wheel":
        from game.daily import get_daily_count

        data["spun_today"] = get_daily_count(user, "wheel_spin") >= constants.WHEEL_DAILY_LIMIT
    elif action == "login_cal":
        from game import login_calendar

        data["preview"] = login_calendar.calendar_preview(user)
    elif action == "fusion":
        from game.buildings import is_built, star_cap
        from game.fusion import FUSION_BUILDING, ready_pairs

        data["built"] = is_built(user, FUSION_BUILDING)
        data["pairs"] = ready_pairs(user)
        data["cap"] = star_cap(user)
    elif action == "breeding":
        from game import breeding as breeding_mod
        from game.buildings import is_built

        data["built"] = is_built(user, breeding_mod.BREEDING_BUILDING)
        data["jobs"] = [(j, breeding_mod.seconds_left(j)) for j in breeding_mod.active_jobs(user)]
        data["max_jobs"] = breeding_mod.max_cave_jobs(user)
        data["egg_count"] = len(breeding_mod.active_eggs(user))
    elif action == "leaderboard":
        from bot.handlers.group import creature_powers, group_member_creatures
        from game import research

        if group is None:
            data["ranked"] = []
        else:
            members = group_member_creatures(group)
            # stamp each member's research buffs (they span many owners, most of whom
            # aren't in the process cache) so the ranking power INCLUDES lab effects —
            # without this, foreign owners' research was silently dropped on a cold miss.
            research.attach_research_multi(members)
            # everyone, strongest first: the caller drops anyone who has left (group.drop_departed)
            powers = creature_powers(members)
            data["ranked"] = sorted(members, key=lambda c: powers[c.id], reverse=True)
            data["powers"] = powers
    return data


def _render(action: str, data: dict, page: int | None = None) -> tuple[str, InlineKeyboardMarkup]:
    user = data["user"]
    if action == "creature":
        return _creature_card(user, data["creature"], data["equipped"], data["slots"])
    if action == "equipment":
        return _equipment_card(user, data["creature"], data["slots"])
    if action == "collection":
        return _collection_card(
            user, data["creatures"], page or 0, powers=data.get("powers"),
        )
    if action == "select":
        return _select_card(user, data["creatures"], data.get("powers", {}))
    if action == "lab":
        return _profile_card(user, data.get("creature_count", 0), data.get("energy", 0))
    if action == "upgrade":
        return _upgrade_card(
            user, data["creature"], data.get("energy", 0),
            max_energy=data.get("max_energy"),
        )
    if action == "hunt":
        return _hunt_card(
            user, data.get("target"), data.get("energy", 0),
            max_energy=data.get("max_energy"),
            quote=data.get("quote"),
            sub_info=data.get("sub_info"),
        )
    if action == "arena":
        return _arena_home_card(user, data.get("shielded_for", 0), data.get("energy", 0))
    if action == "mine":
        return _mine_card(user, data.get("mine", {}))
    if action == "box":
        return _box_card(user)
    if action == "box_genetic":
        return _box_genetic_card(user)
    if action == "wheel":
        return _wheel_card(user, data.get("spun_today", False))
    if action == "login_cal":
        # None = focus week (first open); an int is an explicit chip/prev/next week.
        return _login_cal_card(user, data.get("preview") or {}, week=page)
    if action == "fusion":
        return _fusion_card(user, data.get("pairs", []), data.get("built", False), data.get("cap", 1))
    if action == "breeding":
        return _breeding_card(user, data.get("jobs", []), data.get("built", False), data.get("egg_count", 0),
                              data.get("max_jobs", 1))
    if action == "start":
        return _start_card(user.id)
    if action == "leaderboard":
        return _leaderboard_card(user, data.get("ranked", []), data.get("powers", {}))
    if action == "casino":
        return _casino_card(user)
    return _help_card(user.id)


def _leaderboard_card(user, ranked, powers) -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    footer = group_footer_keyboard(user.id, skip="leaderboard")
    if not ranked:
        return "هنوز هیچ موجودی توی این گروه ثبت نشده.", footer
    medals = ["🥇", "🥈", "🥉"]
    rows = []
    for i, c in enumerate(ranked, start=1):
        rank = medals[i - 1] if i <= 3 else str(i)
        rows.append([
            rank,
            f"<b>{lab_display(c.owner)}</b>",
            f"{powers.get(c.id, 0):,}",
            str(c.level),
        ])
    return rich_page(
        "🏆 <b>برترین بازیکن‌های این گروه</b>",
        html_table(["#", "آزمایشگاه", "قدرت", "سطح"], rows),
    ), footer


_CARD_ACTIONS = {
    "creature", "equipment", "collection", "lab", "leaderboard", "select",
    "upgrade", "hunt", "arena", "mine", "box", "wheel", "login_cal", "fusion", "breeding",
    "start", "casino",
}


# ── reward ──────────────────────────────────────────────────────────────────


def _reward_sync(tg_user, chat):
    user, _ = get_or_create_user(tg_user)
    group = get_or_create_group(chat)
    return user, word_reward.claim(user, group)


def _format_wait(seconds: int) -> str:
    minutes, secs = divmod(max(0, seconds), 60)
    if minutes and secs:
        return f"{minutes} دقیقه و {secs} ثانیه"
    if minutes:
        return f"{minutes} دقیقه"
    return f"{secs} ثانیه"


def _format_mmss(seconds: int) -> str:
    """MM:SS, e.g. 4:45 — the exact 'come back in' countdown the reward now shows."""
    minutes, secs = divmod(max(0, seconds), 60)
    return f"{minutes}:{secs:02d}"


def _reward_text(user, result: dict) -> str:
    div = "━━━━━━━━━━━━━━━━━━━━"
    if not result["ok"]:
        return (
            f"⏳ <b>{lab_mention(user)}</b> هنوز زوده!\n"
            f"تا جایزه‌ی بعدی <code>{_format_mmss(result['seconds_left'])}</code> مونده."
        )

    # off cooldown but a chance-based miss — still starts the fresh random cooldown
    if not result.get("won"):
        return (
            f"🎲 <b>{lab_mention(user)}</b>، این‌بار چیزی نبود!\n"
            f"<code>{_format_mmss(result['next_wait'])}</code> دیگه دوباره «جایزه» یا «کایجو» بفرست."
        )

    kind = result["kind"]
    if kind == "speedup":
        prize = f"⏱ <b>کارت سرعت:</b> +<code>{constants.speedup_plain_label(result['minutes'])}</code>"
    elif kind == "jackpot":
        prize = f"{get_emoji('coin')} <b>جک‌پات بزرگ:</b> <code>+{result['amount']:,}</code> طلا"
    elif kind == "coins":
        prize = f"{get_emoji('coin')} <b>طلا:</b> <code>+{result['amount']:,}</code>"
    elif kind == "dna":
        prize = f"{get_emoji('dna')} <b>دی‌ان‌ای:</b> <code>+{result['amount']:,}</code>"
    elif kind == "food":
        cfg = constants.XP_CAPSULES.get(result.get("food_tier") or "small", {})
        prize = (f"{cfg.get('emoji', '🍖')} <b>غذای هیولا:</b> <b>{cfg.get('label', 'حیوون')}</b> (+<code>{cfg.get('xp', 0):,}</code> XP)")
    else:
        prize = f"{get_emoji('diamond')} <b>الماس:</b> <code>+{result['amount']:,}</code>"

    lines = [
        f"{get_emoji('gift')} <b>صندوق پاداش باز شد!</b>",
        f"👤 بازیکن: <b>{lab_mention(user)}</b>",
        div,
        "📦 <b>غنیمت دریافتی:</b>",
        f"▫️ {prize}",
        div,
        f"⏳ شارژ مجدد: <code>{_format_mmss(result['next_wait'])}</code> دیگر",
    ]
    return "\n".join(lines)


# ── dispatch ────────────────────────────────────────────────────────────────


# Player free-text flows that are allowed to consume a reply-to-bot in a group.
# Everything else (buy amount, alliance name, shop qty, …) is DM-only — capturing
# those here used to spam «فقط یه عدد بفرست» into public chats.
_GROUP_PLAYER_AWAIT_ACTIONS = frozenset({"bank_in", "bank_out", "exchange_custom"})
_GROUP_AWAIT_OWNER_KEYS = (
    "awaiting_emoji_key",
    "awaiting_force_join",
    "awaiting_admin_input",
    "awaiting_button_emoji_key",
    "awaiting_restore_file",
)
_GROUP_AWAIT_TTL_SEC = 5 * 60


async def _maybe_capture_group_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """In a group, only a narrow set of 'awaiting' flows may consume a reply-to-bot.
    Ordinary chatter and DM-only prompts never get a public nag reply."""
    import time

    from bot.handlers.private import AWAITING_PLAYER_KEY

    reply = update.effective_message.reply_to_message if update.effective_message else None
    if reply is None or reply.from_user is None or reply.from_user.id != context.bot.id:
        return False

    awaiting = context.user_data.get(AWAITING_PLAYER_KEY)
    owner_pending = any(context.user_data.get(k) for k in _GROUP_AWAIT_OWNER_KEYS)

    if awaiting is not None:
        action = awaiting.get("action") if isinstance(awaiting, dict) else None
        started = float(awaiting.get("started_at") or 0) if isinstance(awaiting, dict) else 0.0
        expired = started > 0 and (time.time() - started) > _GROUP_AWAIT_TTL_SEC
        if action not in _GROUP_PLAYER_AWAIT_ACTIONS or expired:
            # Stale / DM-only prompt — drop it so it can't spam the group later.
            context.user_data.pop(AWAITING_PLAYER_KEY, None)
            awaiting = None

    if awaiting is None and not owner_pending:
        return False

    from bot.handlers.owner import capture_owner_text_reply
    from bot.handlers.private import capture_player_text_reply

    if awaiting is not None:
        await capture_player_text_reply(update, context)
    if owner_pending:
        await capture_owner_text_reply(update, context)
    return True


def _schedule_cleanup(context, chat_id: int, message_ids, action: str) -> None:
    """Disabled 2026-10-16 at the owner's request: no message in a group — the bot's or a
    player's — is auto-deleted any more (it used to remove «جدول» after 5 minutes).
    Kept as a no-op so the call sites don't change."""
    return


# ── anti-macro ───────────────────────────────────────────────────────────────
# 2026-11-13: two players macro-sent «اتک» 176 times in one minute; every message got a
# reply, Telegram flood-limited the bot and everyone's replies stalled. A human doesn't
# send more than _BURST_MAX short (command-like) messages in _BURST_WINDOW seconds — past
# that the sender is ignored for _MUTE_SECONDS (told once), so a macro gains nothing.
_BURST_WINDOW = 6.0
_BURST_MAX = 5
_BURST_WORDS = 4          # only short messages count: game words, not people chatting
_MUTE_SECONDS = 20.0
_WARN_EVERY = 600.0
_RECENT: dict[int, list[float]] = {}
_MUTED_UNTIL: dict[int, float] = {}
_WARNED_AT: dict[int, float] = {}


def _macro_check(user_id: int) -> str:
    """'ok' | 'warn' (just muted — say so once) | 'drop' (ignore silently)."""
    import time

    now = time.monotonic()
    if _MUTED_UNTIL.get(user_id, 0.0) > now:
        return "drop"
    times = [t for t in _RECENT.get(user_id, ()) if now - t < _BURST_WINDOW]
    times.append(now)
    _RECENT.pop(user_id, None)
    _RECENT[user_id] = times          # re-insert: the dict stays oldest-sender-first
    if len(_RECENT) > 20_000:         # bounded: forget the oldest senders
        for key in list(_RECENT)[:5_000]:
            _RECENT.pop(key, None)
        for key in [k for k, v in _MUTED_UNTIL.items() if v <= now]:
            _MUTED_UNTIL.pop(key, None)
        for key in [k for k, v in _WARNED_AT.items() if now - v >= _WARN_EVERY]:
            _WARNED_AT.pop(key, None)
    if len(times) <= _BURST_MAX:
        return "ok"
    _MUTED_UNTIL[user_id] = now + _MUTE_SECONDS
    _RECENT[user_id] = []
    if now - _WARNED_AT.get(user_id, -1e9) >= _WARN_EVERY:
        _WARNED_AT[user_id] = now
        return "warn"
    return "drop"


async def handle_group_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or not message.text or update.edited_message is not None:
        return
    first = message.text.split()[0] if message.text.split() else ""
    if first.startswith("/") and "@" in first:
        if first.split("@", 1)[1].lower() != (context.bot.username or "").lower():
            return
    sender = update.effective_user
    if sender is not None and len(message.text.split()) <= _BURST_WORDS:
        verdict = _macro_check(sender.id)
        if verdict != "ok":
            if verdict == "warn":
                try:
                    await message.reply_text(
                        f"😅 یواش‌تر رفیق، خیلی تند رفتی!\n"
                        f"<b>{int(_MUTE_SECONDS)}</b> ثانیه یه نفس بکش، بعد دوباره بزن.", parse_mode="HTML")
                except TelegramError:
                    pass
            return
    # a reply to the bot's prompt feeds a pending text flow (alliance name, search…)
    if await _maybe_capture_group_reply(update, context):
        return

    from bot.handlers import group as group_handlers

    # seller mid-«تعیین قیمت»: their next number is the trade price
    if await group_handlers.maybe_capture_transfer_price(update, context):
        return

    # «انتقال …» family: gold, kaiju/creature, or equipment — all reply-based
    norm = keywords.normalize(message.text)

    # a game word from somebody without a kaiju: their egg, right here (bot/handlers/group_start.py)
    from bot.handlers import group_start

    if sender is not None and group_start.is_play_word(message.text) and await run_db(group_start.has_no_kaiju, sender):
        await group_start.offer(update, context)
        return

    # «تالار», «بانک», «آهنگری», «معدن طلا», … → one building card with build/upgrade
    building_type = keywords.building_type_for_word(norm)
    if building_type is not None:
        from bot.handlers.buildings import group_building_card

        await group_building_card(update, context, building_type)
        _schedule_cleanup(context, message.chat_id, [message.message_id], "building")
        return

    # «اسکین» / «اسکین هما» / «اسکین بردار» / «ویترین اسکین» (bot/handlers/skins_group.py)
    from bot.handlers import skin_show, skins_group

    # «رونمایی» / «اسکینش» / «نبرد اسکین» / «تالار اسکین»: shown to everybody (bot/handlers/skin_show.py)
    show_word = skin_show.parse(norm)
    if show_word is not None and await skin_show.handle(update, context, show_word):
        return
    skin_word = skins_group.parse(norm)
    if skin_word is not None and await skins_group.handle(update, context, skin_word):
        return

    # «سرم» / «ساخت سرم غول ۲» / «تکمیل سرم» / «حذف سرم» — the sender's serum lab, right here
    from bot.handlers import serums as serum_handlers

    serum_word = serum_handlers.parse_word(norm)
    if serum_word is not None:
        await serum_handlers.group_word(update, context, *serum_word)
        return
    # «تنظیمات»: the sender's own switches (bot/handlers/settings.py)
    from bot.handlers import settings

    if norm in settings.WORDS:
        await settings.panel(update, context)
        return
    # «ثبت پایگاه», «قفل پایگاه», «اتحاد گروه», «لیگ گروه‌ها», «جنگ اتحاد», «چالش گروه» (bot/handlers/growth.py)
    from bot.handlers import growth

    growth_word = growth.parse(norm)
    if growth_word is not None:
        await growth.handle(update, context, *growth_word)
        return
    # «سیاه‌چال کابوس», «دریافت همه», «برداشت», «پژوهش آتش», «ضربه غول», «هیولاش» … (bot/handlers/group_panels.py)
    from bot.handlers import group_panels

    panel_word = group_panels.parse(norm)
    if panel_word is not None:
        await group_panels.handle(update, context, *panel_word)
        return

    from bot.handlers.buildings import group_bank, parse_group_bank
    from bot.handlers.exchange import exchange_all_panel, parse_group_all

    bank_word = parse_group_bank(norm)
    if bank_word is not None:
        await group_bank(update, context, *bank_word)
        return
    all_direction = parse_group_all(norm)
    if all_direction is not None:
        await exchange_all_panel(update, context, all_direction)
        return

    _spit_on = {"تف روشن", "تف روشن کن", "باز کردن تف", "بازکردن تف"}
    _spit_off = {"تف خاموش", "تف خاموش کن", "بستن تف"}
    if norm in _spit_on or norm in _spit_off:
        from bot.handlers.friends import toggle_invites

        await toggle_invites(update, context, norm in _spit_on)
        return

    if norm in ("لیسام", "لیس هام"):
        from bot.handlers.friends import lick_list

        await lick_list(update, context)
        return

    from game.friends import WORDS as _FRIEND_WORDS

    friend_word = _FRIEND_WORDS.get(norm)
    if friend_word is not None:
        from bot.handlers.friends import group_word

        await group_word(update, context, friend_word)
        return

    # «انتقال روشن» / «انتقال خاموش» — toggle whether OTHERS can transfer TO you
    if norm in ("انتقال روشن", "انتقال روشن کن", "انتقال on"):
        await group_handlers.toggle_transfers(update, context, True)
        return
    if norm in ("انتقال خاموش", "انتقال خاموش کن", "انتقال off"):
        await group_handlers.toggle_transfers(update, context, False)
        return

    # super-admin-only moderation (creator + creator's admins) — reply-based
    if norm == "حذف سپر":
        await group_handlers.admin_remove_shield(update, context)
        return
    if norm.startswith("کسر طلا"):
        import re as _re

        _ascii = norm.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        _m = _re.search(r"\d+", _ascii)
        await group_handlers.admin_deduct_gold(update, context, int(_m.group()) if _m else 0)
        return

    if norm.startswith("انتقال"):
        # the FIRST run of digits is the item code (a later number could be a price)
        import re

        ascii_txt = norm.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        m = re.search(r"\d+", ascii_txt)
        code = int(m.group()) if m else 0

        gold_m = re.fullmatch(r"انتقال طلا\s*([\d,٬،]+)", ascii_txt.strip())
        if gold_m:
            amount = int(re.sub(r"\D", "", gold_m.group(1)) or 0)
            if amount:
                await group_handlers.gold_transfer(update, context, amount)
                return
        if norm.startswith("انتقال طلا"):
            await update.effective_message.reply_text(
                "برای انتقال طلا روی پیام طرف ریپلای کن و فقط همین رو بفرست: انتقال طلا 1000"
            )
            return
        if (norm.startswith("انتقال کایجو") or norm.startswith("انتقال هیولا")) and code:
            await group_handlers.transfer_creature_cmd(update, context, code)
            return
        if norm.startswith("انتقال تجهیز") and code:  # covers «تجهیز» and «تجهیزات»
            await group_handlers.transfer_equip_cmd(update, context, code)
            return

    # «دعوت» as a reply: a leader / deputy invites that player to their alliance
    if norm in ("دعوت", "دعوت اتحاد") and message.reply_to_message is not None:
        from bot.handlers.alliance_recruit import group_invite

        await group_invite(update, context)
        return

    # «اتک @آیدی» / «اتک 123456» (the plain word with an id after it isn't a keyword)
    if await group_handlers.attack_by_handle(update, context):
        return

    action = keywords.match(message.text)
    if action is None:
        return  # ordinary conversation — stay quiet

    # delegate to the existing command handlers where one already does the job,
    # so a word and its slash command can never drift apart
    from bot.handlers import group as group_handlers

    delegates = {
        "attack": group_handlers.attack,
        "raid": group_handlers.raid_spawn,
        "guardian": group_handlers.guardian,
        "guardian_challenge": group_handlers.guardian_challenge,
        "guardian_claim": group_handlers.guardian_claim,
        "guardian_resign": group_handlers.guardian_resign,
    }
    if action in delegates:
        # combat / boss / guardian results are shared group events — leave them
        # (and their trigger word) in place; only transient info cards get cleaned.
        await delegates[action](update, context)
        return

    if action == "lab":   # «پایگاه» / «آزمایشگاه»: the ten most used sections on one card
        from bot.handlers import group_hub

        await group_hub.word(update, context)
        return

    if action == "reward":
        user, result = await run_db(_reward_sync, update.effective_user, message.chat)
        # no inline keyboard — just the reward text; both messages auto-delete after 5 min
        sent = await message.reply_text(_reward_text(user, result), parse_mode="HTML")
        _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], action)
        return

    if action == "fortune":
        from bot.handlers.fortune import group_fortune

        await group_fortune(update, context)
        return

    if action == "spit":
        from bot.handlers.spit import group_word as spit_word

        await spit_word(update, context, norm)
        return

    if action == "mission":
        from bot.handlers import private as private_handlers

        await private_handlers.missions(update, context)
        _schedule_cleanup(context, message.chat_id, [message.message_id], action)
        return

    if action == "bank":
        from bot.handlers.buildings import group_building_card

        await group_building_card(update, context, "trade_hall")
        _schedule_cleanup(context, message.chat_id, [message.message_id], "building")
        return

    if action == "friends":
        await message.reply_text("لیست دوستان توی پیوی است. آنجا بنویس «دوستان».")
        return

    if action == "exchange":
        # gold↔دی‌ان‌ای exchange, scoped to the sender (buttons carry their id). It's an
        # interactive multi-step panel, so it's not auto-cleaned like a plain card.
        from bot.handlers.exchange import exchange_panel

        await exchange_panel(update, context)
        _schedule_cleanup(context, message.chat_id, [message.message_id], action)
        return

    if action == "balance":
        from bot.handlers import private as private_handlers

        # «موجودی» is a quick reference — leave both the command and the reply in place
        # (no auto-cleanup), so a player can scroll back to their balance.
        try:
            await private_handlers.balance(update, context)
        except Exception as exc:
            import logging
            from bot.utils import quiet_telegram_error

            if quiet_telegram_error(exc):
                logging.getLogger(__name__).info("group balance skipped: %s", exc)
                return
            logging.getLogger(__name__).exception("group balance failed")
            try:
                await message.reply_text("خطایی در نمایش موجودی رخ داد. لطفاً دوباره بزن.")
            except Exception:
                pass
        return


    if action == "alliance":
        from bot.handlers import private as private_handlers

        await private_handlers.alliance_info_cmd(update, context)
        _schedule_cleanup(context, message.chat_id, [message.message_id], action)
        return

    if action == "expedition":
        await handle_expedition_word(update, context)
        return

    if action == "mugen":
        from bot.handlers.mugen_tower import mugen_panel
        await mugen_panel(update, context)
        return

    if action == "auctions_gone":
        sent = await message.reply_text(
            "🏛 <b>مزایده</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            "مزایده‌ی بازار سیاه موقتاً از بازی خارج شده.\n"
            "جاش رو <b>کیمیاگری</b> گرفته — بنویس «کیمیاگری».",
            parse_mode="HTML",
        )
        _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], action)
        return

    if action == "blackmarket":
        data = await run_db(_alchemy_sync, update.effective_user)
        text, keyboard = _alchemy_card(
            data["user"], data["tickets"], data["dna"], data["buffs"], data["enabled"],
        )
        sent = await message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)
        _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], action)
        return

    if action == "shop":
        from bot.handlers.shop import shop_panel
        await shop_panel(update, context)
        return

    if action == "inventory":
        from bot.handlers.inventory import inventory_cmd
        await inventory_cmd(update, context)
        return

    if action == "backpack":
        from bot.handlers.serums import backpack
        await backpack(update, context)
        return

    if action == "subscription":
        from bot.handlers.subscription import subscription_panel
        await subscription_panel(update, context)
        return

    if action == "achievements":
        from bot.handlers.achievements import achievements_panel
        await achievements_panel(update, context)
        return

    if action == "battlepass":
        from bot.handlers.battlepass import battlepass_panel
        await battlepass_panel(update, context)
        return

    if action == "titles":
        from bot.handlers.titles import titles_panel
        await titles_panel(update, context)
        return

    if action == "team":
        from bot.handlers.team import team_panel
        await team_panel(update, context)
        return

    if action == "hunt":
        # finding a hunt opponent costs a little gold — the FIRST find too, not just «بعدی»
        try:
            await run_db(_charge_hunt_scout_sync, update.effective_user)
        except GameError as exc:
            sent = await message.reply_text(alert_text(exc, 3500))
            _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], action)
            return

    if action in _CARD_ACTIONS or action == "help":
        try:
            data = await run_db(_card_sync, update.effective_user, message.chat, action)
            if action == "leaderboard" and data.get("ranked"):
                from bot.handlers.group import drop_departed

                data["ranked"] = await drop_departed(context.bot, message.chat, data["ranked"])
            text, keyboard = _render(action, data)
            photo_path = None
            if action in ("creature", "upgrade") and data.get("creature"):
                from game.media import get_creature_image_path

                photo_path = get_creature_image_path(data["creature"])
            sent = await send_screen(update, text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)
            sent_id = getattr(sent, "message_id", None)
            _schedule_cleanup(context, message.chat_id, [message.message_id, sent_id], action)
        except GameError as exc:
            try:
                sent = await message.reply_text(alert_text(exc, 3500))
                _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], action)
            except Exception:
                pass
        except Exception as exc:
            import logging
            from bot.utils import quiet_telegram_error

            if quiet_telegram_error(exc):
                logging.getLogger(__name__).info("group card %s skipped: %s", action, exc)
                return
            logging.getLogger(__name__).exception("Error handling group card action %s: %s", action, exc)
            try:
                sent = await message.reply_text("خطایی در نمایش این بخش رخ داد. لطفاً مجدداً امتحان کنید.")
                _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], action)
            except Exception:
                pass


async def group_card_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Re-render a card in place. Only the person who summoned it may press."""
    query = update.callback_query
    parts = query.data.split(":")
    action, owner_id = parts[1], parts[2]
    # Optional trailing int: collection/select page, or login_cal week index.
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else None
    if update.effective_user.id != int(owner_id):
        await query.answer("این کارت مال تو نیست — خودت کلمه‌ش رو بفرست.", show_alert=True)
        return
    if action == "reward":
        # edit in place rather than posting a new message — button presses shouldn't
        # pile up messages in the group (per the group-tidiness rule)
        user, result = await run_db(_reward_sync, update.effective_user, query.message.chat)
        won = result.get("ok") and result.get("won")
        await query.answer("🎁 گرفتی!" if won else ("🎲 این‌بار نشد" if result["ok"] else "هنوز زوده"))
        await safe_edit_message_text(
            query,
            _reward_text(user, result),
            parse_mode="HTML",
            reply_markup=group_footer_keyboard(update.effective_user.id, skip="reward"),
        )
        return

    try:
        data = await run_db(_card_sync, update.effective_user, query.message.chat, action)
        if action == "leaderboard" and data.get("ranked"):
            from bot.handlers.group import drop_departed

            data["ranked"] = await drop_departed(context.bot, query.message.chat, data["ranked"])
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, keyboard = _render(action, data, page)
    photo_path = None
    if action in ("creature", "upgrade") and data.get("creature"):
        from game.media import get_creature_image_path

        photo_path = get_creature_image_path(data["creature"])
    await safe_edit_message_text(query, text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)


PRIVACY_HELP = (
    "⚠️ <b>برای فعال‌سازی ربات، اون رو ادمین کنید</b>\n\n"
    "<blockquote>تا وقتی ربات توی این گروه ادمین نباشه، تلگرام پیام‌های معمولی گروه رو بهش "
    "نمی‌رسونه و نوشتن «هیولا» یا «اتک» هیچ جوابی نمی‌گیره.</blockquote>\n\n"
    "<b>چطور ادمینش کنم؟</b>\n"
    "تنظیمات گروه ← ادمین‌ها ← افزودن ادمین ← ربات رو انتخاب کن ← فقط دسترسی <b>«حذف پیام‌ها»</b> کافیه.\n\n"
    "🔒 <i>به دسترسی‌های حساس مثل بن/محدودکردن اعضا یا تغییر تنظیمات نیازی نداره — می‌تونی همه رو خاموش بذاری.</i>\n\n"
    "<i>بعدش دوباره «راهنما» رو بفرست تا مطمئن شی کار می‌کنه.</i>"
)


async def group_setup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """`/setup` — the one thing that still reaches the bot when privacy mode is on.

    Slash commands are delivered to a group bot regardless of the privacy
    setting, so this is the only channel through which the bot can explain why
    everything else it offers appears to be broken.
    """
    me = await context.bot.get_me()
    chat = update.effective_message.chat
    try:
        member = await context.bot.get_chat_member(chat.id, me.id)
        is_admin = member.status in ("administrator", "creator")
    except TelegramError:
        is_admin = False

    if me.can_read_all_group_messages or is_admin:
        reason = "چون ادمین گروهه" if is_admin and not me.can_read_all_group_messages else ""
        await update.effective_message.reply_text(
            f"✅ <b>همه‌چیز آماده‌ست!</b> {reason}\n\n"
            "کلمه‌ها رو مستقیم بفرست — مثلاً «هیولا»، «اتک»، «جایزه».\n"
            "برای دیدن همه‌ی کلمه‌ها «راهنما» رو بفرست.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[btn("دستورات گروه", emoji_key="btn_report", style=PRIMARY, callback_data=_scoped("help", update.effective_user.id))]]
            ),
        )
        return

    await update.effective_message.reply_text(PRIVACY_HELP, parse_mode="HTML")


async def announce_setup(bot, chat_id: int) -> None:
    """Posted when the bot joins a group. If privacy is on, the words the group
    is about to be told to use won't work, so say that up front rather than
    letting them discover it by being ignored."""
    me = await bot.get_me()
    if me.can_read_all_group_messages:
        return
    await bot.send_message(chat_id, PRIVACY_HELP, parse_mode="HTML")


async def group_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Move between the help menu and a category page, in place."""
    query = update.callback_query
    _, section_key, owner_id = query.data.split(":")
    if update.effective_user.id != int(owner_id):
        await query.answer("این راهنما مال تو نیست — خودت «راهنما» رو بفرست.", show_alert=True)
        return
    await query.answer()
    uid = update.effective_user.id
    if section_key == "__menu__":
        text, keyboard = _help_card(uid)
    elif section_key == "cmds":
        text, keyboard = _cmds_menu_card(uid)
    elif section_key.startswith("c_"):
        text, keyboard = _cmds_cat_card(section_key[2:], uid)
    else:
        text, keyboard = _help_section_card(section_key, uid)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


# ── owner-scoped actions ────────────────────────────────────────────────────


def _do_sync(tg_user, chat, action, arg):
    """Every mutating group action, in one sync function.

    They share the shape "do the thing, then hand back whatever the follow-up
    card needs", so keeping them together means the transaction boundary and the
    error handling are identical for all of them instead of drifting per action.
    """
    user, _ = get_or_create_user(tg_user)
    creature = get_active_creature(user)

    if action == "autohunt":
        from django.db import transaction

        from bio_lab.models import User as _User
        from game.daily import check_missions, record_action
        from game.energy import EnergyError, get_max_energy, spend_energy
        from game.hunt import resolve_auto_hunt

        _require_creature(creature)
        energy = sync_energy(user)
        max_en = get_max_energy(user)
        hunts = min(energy, max_en)  # spend up to all available energy in batch (cap 100 for subscribers)
        if hunts <= 0:
            raise EnergyError(f"⚡ انرژی کافی نداری (الان {energy}/{max_en}).")
        with transaction.atomic():
            u = _User.objects.select_for_update().get(id=user.id)
            creature = get_active_creature(u)
            _require_creature(creature)
            spend_energy(u, hunts * constants.HUNT_ENERGY_COST, "شکار خودکار")
            u.save(update_fields=["energy", "energy_updated_at"])
            result = resolve_auto_hunt(u, creature, hunts)
            from game.daily import record_play_action

            _, early = record_play_action(u, "hunt")
            result["early_play_diamonds"] = early
            result["missions"] = check_missions(u, "hunt")
        return {"kind": "autohunt", "result": result, "card": _card_sync(tg_user, chat, "hunt"), "user": user}

    if action in ("up_wings", "up_armor", "up_fangs", "up_poison"):
        from game.creature import upgrade_part

        _require_creature(creature)
        part = action[3:]  # "wings" / "armor" / "fangs" / "poison"
        new_level, cost = upgrade_part(user, creature, part, 1)
        return {"kind": "part", "part": part, "new_level": new_level, "cost": cost,
                "creature": creature, "card": _card_sync(tg_user, chat, "upgrade")}

    if action == "setactive":
        from game.creature import set_active_creature

        from game.team_place import after_select

        chosen = set_active_creature(user, int(arg))
        note, offer = after_select(user, chosen)   # group «اتک» fights with the attack team too
        return {"kind": "setactive", "creature": chosen, "note": note, "offer": offer,
                "card": _card_sync(tg_user, chat, "select")}

    if action == "teamput":
        from game.team_place import put

        kind_, out_id, cid = arg.split(".")
        return {"kind": "teamput", "note": put(user, int(cid), kind_, int(out_id)),
                "card": _card_sync(tg_user, chat, "select")}

    if action == "hunt_next":
        from game.hunt import scout_cost

        _require_creature(creature)
        cost = scout_cost(creature)
        if user.coins < cost:
            raise GameError(f"برای جستجوی دوباره {cost} طلا لازمه (الان {user.coins} داری).")
        user.coins -= cost
        user.save(update_fields=["coins"])
        return {"kind": "card", "card": _card_sync(tg_user, chat, "hunt")}

    if action == "henc":
        # Special hunt encounter (chest/thief/fork/spring) — same payout path as DM.
        from game.hunt import resolve_encounter_action

        _require_creature(creature)
        enc_parts = arg.split(":", 1)
        if len(enc_parts) != 2:
            raise GameError("این رویداد دیگه معتبر نیست. دوباره شکار رو بزن.")
        enc_type, enc_action = enc_parts
        result = resolve_encounter_action(user, creature, enc_type, enc_action)
        return {"kind": "henc", "result": result, "card": _card_sync(tg_user, chat, "hunt")}

    if action == "hunt_go":
        from django.db import transaction

        from bio_lab.models import User as _User
        from game.daily import check_missions, record_action
        from game.energy import spend_energy
        from game.hunt import resolve_hunt

        _require_creature(creature)
        tier, seed = arg.split(":")
        # LOCK the user for the whole hunt so a spammed hunt button can't fire twice off
        # one energy point (the second tap re-reads the spent energy and bounces).
        with transaction.atomic():
            user = _User.objects.select_for_update().get(id=user.id)
            creature = get_active_creature(user)
            _require_creature(creature)
            spend_energy(user, constants.HUNT_ENERGY_COST, "شکار")
            user.save(update_fields=["energy", "energy_updated_at"])  # persist the spend (was lost)
            result = resolve_hunt(user, creature, tier, int(seed))
            from game.daily import record_play_action

            _, early = record_play_action(user, "hunt")
            result["early_play_diamonds"] = early
            result["missions"] = check_missions(user, "hunt")
        return {"kind": "hunt", "result": result, "card": _card_sync(tg_user, chat, "hunt")}

    if action in ("collect_all", "collect_gold", "collect_dna", "collect_diamond", "collect_dust"):
        from game.buildings import collect, get_or_create_buildings, pending_amount
        from game.daily import check_missions, record_action

        # per-resource collect (one building type) or the legacy collect-all
        want_type = {
            "collect_gold": "gold_collector", "collect_dna": "dna_lab",
            "collect_diamond": "diamond_collector", "collect_dust": "dust_mine",
        }.get(action)
        collected = {}
        for building in get_or_create_buildings(user):
            if want_type is not None and building.building_type != want_type:
                continue
            if pending_amount(building) <= 0:
                continue
            amount, resource = collect(user, building)
            collected[resource] = collected.get(resource, 0) + amount
        if not collected:
            raise GameError("چیزی برای جمع‌آوری نیست، بعداً دوباره سر بزن.")
        record_action(user, "collect")
        check_missions(user, "collect")
        return {"kind": "collect", "collected": collected,
                "card": _card_sync(tg_user, chat, "mine")}

    if action == "box_open":
        from game.lootbox import open_biocrate

        result = open_biocrate(user, "basic")  # group crate is the basic tier; pricier ones live in the DM
        return {"kind": "box", "result": result, "card": _card_sync(tg_user, chat, "box")}

    if action == "wheel_spin":
        from game.wheel import spin

        result = spin(user)
        return {"kind": "wheel", "result": result, "card": _card_sync(tg_user, chat, "wheel")}

    raise GameError("این کار پیدا نشد.")


def _action_note(payload: dict) -> str:
    """The one-line "what just happened" banner above the refreshed card."""
    div = "━━━━━━━━━━━━━━━━━━━━"
    kind = payload["kind"]
    if kind == "setactive":
        note = f"🟢 <b>{creature_name(payload['creature'])}</b> شد هیولای فعالت!"
        if payload["note"]:
            note += f"\nℹ️ {payload['note']}"
    elif kind == "teamput":
        note = f"✅ {payload['note']}"
    elif kind == "autohunt":
        r = payload["result"]
        note_lines = [
            "⚡️ <b>نتیجه شکار خودکار</b>",
            div,
            f"🗡 برد: <code>{r['wins']}</code> از <code>{r['hunts']}</code> نبرد",
            f"{get_emoji('coin')} طلا: <code>+{r['coins']:,}</code>",
            f"{get_emoji('dna')} دی‌ان‌ای: <code>+{r['dna']:,}</code>",
            f"✨ تجربه: <code>+{r['xp']:,}</code> XP",
        ]
        if r.get("sub_bonus_pct"):
            sub_title = f"اشتراک {r.get('sub_name') or 'ویژه'}"
            pct = r['sub_bonus_pct']
            bonus_c = r.get('bonus_coins', 0)
            bonus_d = r.get('bonus_dna', 0)
            base_c = r.get('base_coins', r['coins'])
            base_d = r.get('base_dna', r['dna'])
            note_lines.extend([
                div,
                f"👑 <b>با احتساب <code>{pct}٪</code> سود {sub_title}:</b>",
                f"🔹 لوت پایه طلا: <code>{base_c:,}</code>",
                f"🔹 لوت پایه دی‌ان‌ای: <code>{base_d:,}</code>",
                f"🎁 سود اشتراک طلا: <code>+{bonus_c:,}</code>",
                f"🎁 سود اشتراک دی‌ان‌ای: <code>+{bonus_d:,}</code>",
            ])
        else:
            note_lines.extend([
                "",
                "<i>💡 با اشتراک نقره‌ای ۲۵٪ و اشتراک طلایی ۵۰٪ لوت بیشتر می‌گیری!</i>",
            ])
        from game.daily import early_play_note

        note = "\n".join(note_lines) + early_play_note(int(r.get("early_play_diamonds") or 0))
    elif kind == "part":
        label = constants.BODY_PARTS.get(payload["part"], {}).get("label", payload["part"])
        note = f"🧩 <b>{label} → سطح <code>{payload['new_level']}</code></b> (−<code>{payload['cost']:,}</code> {get_emoji('coin')})"
    elif kind == "henc":
        # Encounter result text is already a full message — keep it as the banner.
        note = payload["result"].get("msg") or "رویداد تموم شد."
    elif kind == "hunt":
        r = payload["result"]
        # one-line banners: the next opponent's card follows right below, so a tall
        # result block would push the card (and its buttons) down on every tap
        if r["won"]:
            note = (f"{get_emoji('celebrate')} <b>بردی!</b> "
                    f"{get_emoji('coin')} <code>+{r['coins']:,}</code> · {get_emoji('dna')} <code>+{r['dna']:,}</code>")
        else:
            note = "💀 <b>باختی!</b> دفعه‌ی بعد قوی‌تر برگرد."
        from game.daily import early_play_note

        note += early_play_note(int(r.get("early_play_diamonds") or 0))
    elif kind == "arena":
        r = payload["result"]
        arrow = "▲" if r["cup_delta"] >= 0 else "▼"
        if r["won"]:
            note = (f"{get_emoji('celebrate')} <b>غارت موفق!</b> "
                    f"{get_emoji('coin')} <code>+{r['loot'] + r.get('plundered_collector_gold', 0):,}</code> · "
                    f"{get_emoji('dna')} <code>+{r.get('dna', 0) + r.get('plundered_collector_dna', 0):,}</code>")
            if r.get("league_coins"):
                note += (f"\n{r.get('league_emoji', '🏅')} پاداش لیگ: "
                         f"{get_emoji('coin')} <code>+{r['league_coins']:,}</code> · {get_emoji('dna')} <code>+{r['league_dna']:,}</code>")
        else:
            note = "🛡 <b>حمله دفع شد!</b>"
        note += f"\n{get_emoji('trophy')} کاپ: {arrow} <code>{abs(r['cup_delta'])}</code> (الان <code>{r['new_cup']:,}</code>)"
        if r.get("weak_loss"):
            from bot.handlers.arena import WEAK_FIGHTER_LOST

            note += f"\n{WEAK_FIGHTER_LOST}"
        from game.daily import early_play_note

        note += early_play_note(int(r.get("early_play_diamonds") or 0))
    elif kind == "collect":
        parts = [f"▫️ {get_emoji(_RESOURCE_EMOJI[res])}: <code>+{amount:,}</code>" for res, amount in payload["collected"].items()]
        note = f"{get_emoji('coin')} <b>جمع‌آوری شد!</b>\n" + "\n".join(parts)
    elif kind == "box":
        r = payload["result"]
        from bot.loot_text import roll_short

        note = f"{get_emoji('celebrate')} <b>باکس باز شد!</b> <tg-spoiler>{roll_short(r)}</tg-spoiler>"
    elif kind == "wheel":
        r = payload["result"]
        note = f"{get_emoji('wheel')} <b>{r.get('label', 'جایزه گرفتی!')}</b>"
    else:
        return ""
    if payload.get("levels"):
        note += f"\n{get_emoji('celebrate')} ارتقا به سطح <code>{payload['creature'].level}</code>!"
    return note + "\n\n"


_RESOURCE_EMOJI = {
    "coins": "coin", "diamonds": "diamond", "dna_fragments": "dna", "metal_dust": "metal_dust",
}


def _store_group_arena_pending(context, opponent, loot, dna_win) -> dict:
    from bot.handlers.arena import PENDING_OPPONENT_KEY, RECENT_OPPONENTS_KEY, _RECENT_OPPONENTS_MAX

    pending = {
        "is_fake": opponent["is_fake"],
        "user_id": None if opponent["is_fake"] else opponent["user"].id,
        "label": opponent["label"],
        "creature_name": opponent.get("creature_name", "؟"),
        "defender_creature_id": opponent.get("defender_creature_id"),
        "cup": opponent["cup"],
        "power": opponent["power"],
        "element": opponent.get("element"),
        "loot_pool": opponent["loot_pool"],
        "loot_gold": loot,
        "loot_dna": dna_win,
        "alliance": opponent.get("alliance"),
    }
    context.user_data[PENDING_OPPONENT_KEY] = pending
    if not opponent["is_fake"]:
        recent = context.user_data.get(RECENT_OPPONENTS_KEY, [])
        recent = [i for i in recent if i != opponent["user"].id] + [opponent["user"].id]
        context.user_data[RECENT_OPPONENTS_KEY] = recent[-_RECENT_OPPONENTS_MAX:]
        context.user_data["arena_last_real_id"] = opponent["user"].id
    else:
        last_real = context.user_data.get("arena_last_real_id")
        context.user_data[RECENT_OPPONENTS_KEY] = [last_real] if last_real else []
    return pending


def _group_arena_opp_data(user, pending, my_power, my_element, cname, energy, shielded_for) -> dict:
    return {
        "my_power": my_power,
        "my_element": my_element,
        "my_name": cname,
        "energy": energy,
        "dna_win": pending.get("loot_dna", 0),
        "shielded_for": shielded_for,
    }


async def _group_arena_action(update, context, action: str, owner_id: int, arg: str) -> None:
    """Group «آرنا» flow — pending opponent lives in user_data like the DM."""
    from bot.handlers.arena import (
        PENDING_OPPONENT_KEY,
        RECENT_OPPONENTS_KEY,
        OpponentUnavailableError,
        _attack_sync,
        _find_sync,
        _opponent_details_sync,
        _opponent_reshow_sync,
        _opp_ref,
        _team_choices_sync,
        opponent_details_text,
    )
    from game import arena as arena_mod
    from game.energy import EnergyError

    query = update.callback_query

    async def _show_home():
        data = await run_db(_card_sync, update.effective_user, query.message.chat, "arena")
        text, keyboard = _arena_home_card(data["user"], data.get("shielded_for", 0), data.get("energy", 0))
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)

    async def _show_opp(pending, note: str = ""):
        user, my_power, loot, my_element, dna_win, cname, energy = await run_db(
            _opponent_reshow_sync, update.effective_user, pending,
        )
        shielded = arena_mod.shield_remaining_seconds(user)
        data = _group_arena_opp_data(user, pending, my_power, my_element, cname, energy, shielded)
        # keep loot freeze on pending
        pending["loot_gold"] = loot
        pending["loot_dna"] = dna_win
        text, keyboard = _arena_card(user, pending, loot, shielded, data)
        if note:
            text = f"{note}\n\n{text}"
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)

    try:
        if action == "arena_back":
            await query.answer()
            await _show_home()
            return

        if action == "arena_find":
            recent = context.user_data.get(RECENT_OPPONENTS_KEY, [])
            user, opponent, my_power, loot, my_element, dna_win, cname, energy = await run_db(
                _find_sync, update.effective_user, recent,
            )
            pending = _store_group_arena_pending(context, opponent, loot, dna_win)
            shielded = arena_mod.shield_remaining_seconds(user)
            data = _group_arena_opp_data(user, pending, my_power, my_element, cname, energy, shielded)
            await query.answer()
            text, keyboard = _arena_card(user, pending, loot, shielded, data)
            await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
            return

        if action == "arena_details":
            pending = context.user_data.get(PENDING_OPPONENT_KEY)
            if pending is None:
                await query.answer("اول «جستجوی حریف» رو بزن.", show_alert=True)
                return
            d = await run_db(_opponent_details_sync, pending)
            await query.answer()
            keyboard = InlineKeyboardMarkup([[
                btn("بازگشت به حریف", emoji_key="btn_back", style=BACK,
                    callback_data=_act("arena_reshow", owner_id)),
            ]])
            await safe_edit_message_text(
                query, opponent_details_text(d), parse_mode="HTML", reply_markup=keyboard,
            )
            return

        if action == "arena_reshow":
            pending = context.user_data.get(PENDING_OPPONENT_KEY)
            if pending is None:
                await query.answer("اول «جستجوی حریف» رو بزن.", show_alert=True)
                return
            await query.answer()
            await _show_opp(pending)
            return

        if action == "arena_swap":
            pending = context.user_data.get(PENDING_OPPONENT_KEY)
            if pending is None:
                await query.answer("اول یه حریف پیدا کن.", show_alert=True)
                return
            choices = await run_db(_team_choices_sync, update.effective_user)
            await query.answer()
            rows = []
            for cid, name, element, power, is_active, busy in choices:
                tag = "🟢 " if is_active else ("⛔ " if busy else "🦖 ")
                elem_lbl = constants.ELEMENT_LABELS.get(element, "")
                note = " (مشغول)" if busy else ""
                rows.append([btn(
                    f"{tag}{name} ({elem_lbl}) · {power:,}{note}",
                    style=BATTLE, callback_data=_act("arena_swap_pick", owner_id, str(cid)),
                )])
            rows.append([btn(
                "بازگشت به حریف", emoji_key="btn_back", style=BACK,
                callback_data=_act("arena_reshow", owner_id),
            )])
            await safe_edit_message_text(
                query,
                "🔄 <b>کدوم موجود با این حریف بجنگه؟</b>\n"
                "<blockquote>حریف عوض نمی‌شه؛ فقط موجودِ خودت.</blockquote>",
                parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
            )
            return

        if action == "arena_swap_pick":
            pending = context.user_data.get(PENDING_OPPONENT_KEY)
            if pending is None:
                await query.answer("اول یه حریف پیدا کن.", show_alert=True)
                return
            from bot.handlers.arena import _swap_rerender_sync

            args = await run_db(_swap_rerender_sync, update.effective_user, int(arg), pending)
            await query.answer()
            user, opponent, my_power, loot, my_element, dna_win, cname, energy = args
            shielded = arena_mod.shield_remaining_seconds(user)
            data = _group_arena_opp_data(user, pending, my_power, my_element, cname, energy, shielded)
            text, keyboard = _arena_card(user, opponent, loot, shielded, data)
            await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
            return

        if action == "arena_go":
            pending = context.user_data.pop(PENDING_OPPONENT_KEY, None)
            ref = arg or None
            if pending is not None and ref and ref != _opp_ref(pending):
                context.user_data[PENDING_OPPONENT_KEY] = pending
                pending = None
            if pending is None and ref and ref != "f":
                from bot.handlers.arena import _reconstruct_pending_sync

                try:
                    pending = await run_db(_reconstruct_pending_sync, update.effective_user, ref)
                except OpponentUnavailableError:
                    await query.answer("این حریف دیگه در دسترس نیست — حریف بعدی رو بزن.", show_alert=True)
                    return
                except GameError as exc:
                    await query.answer(alert_text(exc), show_alert=True)
                    return
            if pending is None:
                await query.answer("اول «جستجوی حریف» رو بزن.", show_alert=True)
                return
            try:
                result, _missions = await run_db(_attack_sync, update.effective_user, pending)
            except OpponentUnavailableError:
                await query.answer("این حریف دیگه در دسترس نیست — حریف بعدی رو بزن.", show_alert=True)
                return
            except GameError as exc:
                context.user_data[PENDING_OPPONENT_KEY] = pending
                if isinstance(exc, EnergyError):
                    from bot.handlers.energy import show_energy_error
                    if await show_energy_error(query, exc, owner_id):
                        return
                await query.answer(alert_text(exc), show_alert=True)
                return
            from bot.handlers.notify import send_defense_report_now

            await send_defense_report_now(context, result.get("defense"))
            note = _action_note({"kind": "arena", "result": result})
            await query.answer("🟢 بردی!" if result["won"] else "🔴 باختی.")
            data = await run_db(_card_sync, update.effective_user, query.message.chat, "arena")
            text, keyboard = _arena_home_card(
                data["user"], data.get("shielded_for", 0), data.get("energy", 0),
            )
            # After a fight, put «حریف بعدی» on top so the loop matches the DM.
            rows = list(keyboard.inline_keyboard)
            rows.insert(0, [btn(
                "حریف بعدی", emoji_key="btn_recheck", style=BATTLE,
                callback_data=_act("arena_find", owner_id),
            )])
            await safe_edit_message_text(
                query, prepend_to_body(note, text), parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(rows),
            )
            return
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)


async def group_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Perform a mutating action, then re-render its card with a result banner.

    Edits in place rather than posting: these are all "do it again" loops (hunt
    the next target, spin, collect) and a new message per tap would bury the
    group the way the DM used to be buried.
    """
    query = update.callback_query
    parts = query.data.split(":")
    action, owner_id = parts[1], parts[2]
    arg = ":".join(parts[3:]) if len(parts) > 3 else ""
    if update.effective_user.id != int(owner_id):
        await query.answer("این کارت مال تو نیست — خودت کلمه‌ش رو بفرست.", show_alert=True)
        return

    # ── 🏗 single-building card: upgrade / collect / diamond-finish ───────────
    if action in ("bldup", "bldcol", "bldfin"):
        from bot.handlers.buildings import (
            _collect_sync,
            _edit_group_building,
            _finish_with_diamonds_sync,
            _start_upgrade_sync,
        )

        try:
            building_id = int(arg)
        except (TypeError, ValueError):
            await query.answer("این ساختمون پیدا نشد.", show_alert=True)
            return
        try:
            if action == "bldup":
                view = await run_db(_start_upgrade_sync, update.effective_user, building_id)
                verb = "ساخت شروع شد!" if view["building"].level == 0 else "ارتقا شروع شد!"
                await query.answer(f"🏗 {verb}")
                await _edit_group_building(query, view)
            elif action == "bldcol":
                view, amount, resource, _missions = await run_db(
                    _collect_sync, update.effective_user, building_id
                )
                await query.answer(f"+{amount:,} جمع شد")
                note = (
                    f"{get_emoji(_RESOURCE_EMOJI.get(resource, 'coin'))} "
                    f"<b>جمع‌آوری شد!</b> <code>+{amount:,}</code>\n\n"
                )
                await _edit_group_building(query, view, note)
            else:
                view, cost = await run_db(
                    _finish_with_diamonds_sync, update.effective_user, building_id
                )
                await query.answer(f"💎 −{cost} — تموم شد!")
                note = f"💎 <b>ارتقا تموم شد</b> (−<code>{cost}</code> الماس)\n\n"
                await _edit_group_building(query, view, note)
        except GameError as exc:
            from bot.handlers.shop import show_gold_error

            if action == "bldup" and await show_gold_error(query, exc):
                return
            await query.answer(alert_text(exc), show_alert=True)
        return

    # ── 🕳 cave: «تسریع با الماس» → confirm → the egg is laid right away ──────────
    if action in ("cave_rush", "cave_rush_ok", "cave_back"):
        try:
            if action == "cave_back":
                data = await run_db(_cave_sync, update.effective_user)
                await query.answer()
                text, keyboard = _breeding_card(data["user"], data.get("jobs", []), data.get("built", False),
                                                data.get("egg_count", 0), data.get("max_jobs", 1))
            elif action == "cave_rush":
                price, left, diamonds = await run_db(_cave_rush_price_sync, update.effective_user, int(arg))
                await query.answer()
                text = (
                    "💎 <b>تسریع جفت‌گیری</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━\n"
                    f"<blockquote>⏳ زمان باقی‌مانده: {_cave_left_text(left)}\n"
                    f"با <code>{price}</code> الماس همین الان تخم گذاشته می‌شه.</blockquote>\n"
                    f"{get_emoji('diamond')} الماس تو: <code>{diamonds:,}</code>"
                )
                from bot.buttons import btn as _btn   # `btn` is a local name further down this function

                keyboard = InlineKeyboardMarkup([[
                    _btn(f"تأیید ({price} الماس)", emoji_key="btn_confirm", style=CONFIRM,
                         callback_data=_act("cave_rush_ok", int(owner_id), arg)),
                    _btn("انصراف", emoji_key="btn_cancel", style=NAV, callback_data=_act("cave_back", int(owner_id))),
                ]])
            else:
                data = await run_db(_cave_rush_sync, update.effective_user, int(arg))
                await query.answer("💎 تسریع شد — تخم گذاشته شد!")
                text, keyboard = _breeding_card(data["user"], data.get("jobs", []), data.get("built", False),
                                                data.get("egg_count", 0), data.get("max_jobs", 1))
                text = (f"{get_emoji('egg')} <b>تخم گذاشته شد!</b> والدها آزاد شدن؛ "
                        "سر باز کردن تخم توی پیوی‌ه.\n\n") + text
        except (GameError, ValueError) as exc:
            await query.answer(alert_text(exc) if isinstance(exc, GameError) else "این جفت پیدا نشد.", show_alert=True)
            return
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    # ── 🧪 capsule feeding (view + consume), box chooser sub-view ──────────────
    if action == "feedcap":
        try:
            user, creature, caps, maxed = await run_db(_grp_feedcap_view_sync, update.effective_user)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer()
        text, keyboard = _feedcap_group_card(user, creature, caps, maxed)
        from game.media import get_creature_image_path

        photo_path = get_creature_image_path(creature)
        await safe_edit_message_text(query, text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "fcfeed":
        kind, _, tier = arg.partition(":")
        try:
            user, creature, result, caps, maxed = await run_db(
                _grp_feedcap_do_sync, update.effective_user, kind, tier
            )
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        eaten = sum(result["consumed"].values())
        await query.answer(f"🍽 {eaten} تا غذا · +{result['xp']:,} امتیاز تجربه")
        text, keyboard = _feedcap_group_card(user, creature, caps, maxed)
        lvl = f" {get_emoji('celebrate')} سطح {result['new_level']}!" if result["levels"] else ""
        note = f"🍽 <b>{eaten} تا غذا به هیولات دادی</b> · +{result['xp']:,} امتیاز تجربه{lvl}\n\n"
        from game.media import get_creature_image_path

        photo_path = get_creature_image_path(creature)
        await safe_edit_message_text(query, note + text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "box_genetic":
        # priced_biocrate_cfg → Building ORM — must stay inside run_db (like mbox).
        text, keyboard = await run_db(
            lambda tg: _box_genetic_card(_casino_home_sync(tg)), update.effective_user
        )
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    # ── 🧬 genetic box: tier detail + ×1/×10 open (tickets first), like the DM ──
    if action == "bgx_pick":
        if arg not in constants.BIOCRATE_TIERS:
            await query.answer("این باکس پیدا نشد.", show_alert=True)
            return
        text, keyboard = await run_db(
            lambda tg, t=arg: _bgx_detail_card(_casino_home_sync(tg), t), update.effective_user
        )
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "bgx_help":
        if arg not in constants.BIOCRATE_TIERS:
            await query.answer("این باکس پیدا نشد.", show_alert=True)
            return
        text, keyboard = await run_db(
            lambda tg, t=arg: _bgx_help_card(_casino_home_sync(tg), t), update.effective_user
        )
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "bgx_open":
        tier, _, cnt = arg.partition(":")
        if tier not in constants.BIOCRATE_TIERS:
            await query.answer("این باکس پیدا نشد.", show_alert=True)
            return
        count = 10 if cnt == "10" else 1
        try:
            summary, user = await run_db(_bgx_open_sync, update.effective_user, tier, count)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer("🎉 باز شد!" if count > 1 else "🟢 باز شد!")
        text, keyboard = _bgx_result_card(user, tier, count, summary, context)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    # ── 👹 monster box (diamond box), fully in-group ───────────────────────────
    if action == "mbox":
        text, keyboard = await run_db(lambda tg: _mbox_list_card(_casino_home_sync(tg)), update.effective_user)
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "mbox_pick":
        if arg not in constants.DIAMOND_BOX_TIERS:
            await query.answer("این باکس پیدا نشد.", show_alert=True)
            return
        text, keyboard = await run_db(lambda tg: _mbox_detail_card(_casino_home_sync(tg), arg), update.effective_user)
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "mbox_help":
        if arg not in constants.DIAMOND_BOX_TIERS:
            await query.answer("این باکس پیدا نشد.", show_alert=True)
            return
        text, keyboard = await run_db(lambda tg: _mbox_help_card(_casino_home_sync(tg), arg), update.effective_user)
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return
    if action == "mbox_open":
        tier, _, mode = arg.partition(":")
        if tier not in constants.DIAMOND_BOX_TIERS:
            await query.answer("این باکس پیدا نشد.", show_alert=True)
            return
        try:
            kind, result, user = await run_db(_mbox_open_sync, update.effective_user, tier, mode)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        if kind != "bulk" and result.get("is_free"):
            await query.answer("🎁 باکس رایگان امروز باز شد!")
        else:
            await query.answer("🎉 باز شد!")
        text, keyboard = _mbox_result_card(user, tier, kind, result)
        photo_path = None
        if kind != "bulk" and result.get("creature"):
            from game.media import get_creature_image_path

            photo_path = get_creature_image_path(result["creature"])
        await safe_edit_message_text(query, text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)
        return

    # ── upgrade: ×1/×5/×10 step selector + body-part upgrades (each buys `step`) ──
    if action == "upgstep":
        step = int(arg) if arg.isdigit() and int(arg) in _GRP_UPG_STEPS else 1
        context.user_data["grp_upg_step"] = step
        try:
            user, creature, energy = await run_db(_grp_upgrade_view_sync, update.effective_user)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer(f"هر ارتقا حالا ×{step}")
        text, keyboard = _upgrade_card(user, creature, energy, step)
        from game.media import get_creature_image_path

        photo_path = get_creature_image_path(creature)
        await safe_edit_message_text(query, text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)
        return
    if action in ("up_wings", "up_armor", "up_fangs", "up_poison"):
        if arg and arg.isdigit() and int(arg) in _GRP_UPG_STEPS:
            step = int(arg)
        else:  # a card rendered before this change
            step = context.user_data.get("grp_upg_step", 1)
        part = action[3:]
        try:
            user, creature, new_level, cost, energy = await run_db(
                _grp_upgrade_part_sync, update.effective_user, part, step
            )
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer()
        label = constants.BODY_PARTS.get(part, {}).get("label", part)
        note = f"🧩 <b>{label} → سطح <code>{new_level}</code></b> (−<code>{cost:,}</code> {get_emoji('coin')})\n\n"
        text, keyboard = _upgrade_card(user, creature, energy, step)
        from game.media import get_creature_image_path

        photo_path = get_creature_image_path(creature)
        await safe_edit_message_text(query, note + text, photo=photo_path, parse_mode="HTML", reply_markup=keyboard)
        return

    # ── 👷 mine workers (typed «معدن» / «معدن طلا») — text-only edits in groups ──
    if action in ("wrk", "wrka", "wrku", "wrkp", "wrkback", "wrk_mode", "mine_home", "wrk_locked"):
        from bot.handlers.buildings import (
            _assign_sync,
            _edit_group_building,
            _workers_sync,
            _workers_text,
            group_workers_keyboard,
        )

        def _workers_body(building, workers, slots, free, influence):
            plain = _workers_text(building, workers, slots, free, influence)
            # Photo cards must stay caption-edits (RichHtml would remount). Rich
            # mine tables stay rich so the edit doesn't fall back to a new message.
            if getattr(query.message, "photo", None):
                return plain
            return RichHtml(f"<p>{plain.replace(chr(10), '<br/>')}</p>")

        async def _edit_workers(building, workers, slots, free, influence, keyboard):
            await safe_edit_message_text(
                query, _workers_body(building, workers, slots, free, influence),
                reply_markup=keyboard,
            )

        async def _show_mine(workers_mode: bool = False, *, keyboard_only: bool = False):
            data = await run_db(_card_sync, update.effective_user, query.message.chat, "mine")
            text, keyboard = _mine_card(data["user"], data.get("mine", {}), workers_mode=workers_mode)
            if keyboard_only:
                try:
                    await query.edit_message_reply_markup(reply_markup=keyboard)
                    return
                except Exception:
                    pass
            await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)

        try:
            if action == "wrk_locked":
                await query.answer("این معدن هنوز ساخته نشده.", show_alert=True)
                return
            if action == "wrk_mode":
                await query.answer()
                # Swap buttons only — keeps the wide rich table (no remount flicker).
                await _show_mine(workers_mode=True, keyboard_only=True)
                return
            if action == "mine_home":
                await query.answer()
                await _show_mine(workers_mode=False, keyboard_only=True)
                return
            if action == "wrkback":
                # arg = mine:<id> | bld:<id> | <id>
                origin, _, rest = arg.partition(":")
                if origin not in ("mine", "bld"):
                    origin, rest = "mine", arg
                if origin == "mine":
                    await query.answer()
                    await _show_mine(workers_mode=True)  # restore rich mine + worker buttons
                    return
                from bot.handlers.buildings import _detail_view as _bld_detail

                def _view_sync(tg, bid=int(rest)):
                    from bio_lab.models import Building as _B

                    u, _ = get_or_create_user(tg)
                    b = _B.objects.get(id=bid, owner=u)
                    return _bld_detail(u, b)

                view = await run_db(_view_sync, update.effective_user)
                await query.answer()
                await _edit_group_building(query, view)  # caption/text only — no photo swap
                return

            # wrk / wrkp / wrka / wrku — origin tag may prefix the building id
            origin = "mine"
            if action == "wrk":
                # wrk:mine:12  |  wrk:bld:12  |  wrk:12
                parts_a = arg.split(":")
                if len(parts_a) >= 2 and parts_a[0] in ("mine", "bld"):
                    origin, building_id = parts_a[0], int(parts_a[1])
                else:
                    building_id = int(parts_a[0])
                filt, page = "all", 0
            elif action == "wrkp":
                # wrkp:<building_id>:<filt>:<page>
                parts_a = arg.split(":")
                building_id, filt, page = int(parts_a[0]), parts_a[1], int(parts_a[2])
            elif action in ("wrka", "wrku"):
                building_id_s, creature_id_s = arg.split(":", 1)
                building_id, creature_id = int(building_id_s), int(creature_id_s)
                creature, building, workers, slots, free, influence = await run_db(
                    _assign_sync, update.effective_user, building_id, creature_id, action == "wrka",
                )
                building._group_wrk_origin = context.user_data.get("grp_wrk_origin", "mine")
                from bio_lab.repository import creature_name as _cname
                await query.answer(f"{_cname(creature)} {'سر کار رفت' if action == 'wrka' else 'برگشت'}")
                await _edit_workers(
                    building, workers, slots, free, influence,
                    group_workers_keyboard(building, workers, slots, free, influence, int(owner_id)),
                )
                return
            else:
                return

            if action == "wrk":
                context.user_data["grp_wrk_origin"] = origin
            _user, building, workers, slots, free, influence = await run_db(
                _workers_sync, update.effective_user, building_id,
            )
            building._group_wrk_origin = context.user_data.get("grp_wrk_origin", origin)
            await query.answer()
            await _edit_workers(
                building, workers, slots, free, influence,
                group_workers_keyboard(
                    building, workers, slots, free, influence, int(owner_id), filt, page,
                ),
            )
        except (GameError, ValueError, IndexError) as exc:
            await query.answer(alert_text(exc) if isinstance(exc, GameError) else "این معدن پیدا نشد.", show_alert=True)
        return

    # ── 🏆 group arena (typed «آرنا» → جستجو → حمله/تعویض/جزئیات مثل پیوی) ──
    if action in ("arena_find", "arena_go", "arena_back", "arena_details", "arena_swap", "arena_swap_pick", "arena_reshow"):
        await _group_arena_action(update, context, action, int(owner_id), arg)
        return

    # ── casino: a self-contained pick → confirm → play loop, all in the group ──
    if action in ("casino_pick", "casino_home", "casino_play"):
        if action == "casino_home":
            user = await run_db(_casino_home_sync, update.effective_user)
            await query.answer()
            text, keyboard = _casino_card(user)
            await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
            return
        if action == "casino_pick":
            if arg not in constants.CASINO_TIERS:
                await query.answer("این میز پیدا نشد.", show_alert=True)
                return
            await query.answer()
            text, keyboard = _casino_confirm(int(owner_id), arg)
            await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
            return
        # casino_play
        try:
            prize, coins, diamonds = await run_db(_casino_play_sync, update.effective_user, arg)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        await query.answer("🎉 بردی!" if prize["kind"] != "nothing" else "😔 نبردی.")
        text, keyboard = _casino_result(int(owner_id), arg, prize, coins, diamonds)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    try:
        payload = await run_db(_do_sync, update.effective_user, query.message.chat, action, arg)
    except GameError as exc:
        from game.energy import EnergyError

        if isinstance(exc, EnergyError):
            from bot.handlers.energy import show_energy_error

            origin = "ghunt" if "hunt" in action else None
            if await show_energy_error(query, exc, int(owner_id), origin=origin):
                return
        await query.answer(alert_text(exc), show_alert=True)
        return
    if action == "autohunt":
        # whole-energy batch — energy is spent; show result + refill buttons.
        # quote must come from `_do_sync` → `_card_sync` (never ORM on the event loop).
        from bot.handlers.energy import charge_button_rows

        card = payload.get("card") or {}
        quote = card.get("quote") or {
            "needed": 1, "max_energy": constants.MAX_ENERGY, "cost": 0,
            "base_cost": 0, "gold": False, "half_amount": 0, "half_cost": 0,
            "base_half_cost": 0, "escalate_mult": 1, "escalate_hint": "",
        }
        # Same price on the button as on confirm — escalated cost for this owner.
        cost = int(quote.get("cost") or 0)
        kb_rows = charge_button_rows(int(owner_id), quote, origin="ghunt", full_cost=cost)
        await safe_edit_message_text(
            query,
            _action_note(payload).rstrip(),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb_rows),
        )
        return
    if action in ("setactive", "teamput"):
        await query.answer()
    if payload.get("offer"):   # the attack team is full: who leaves for the new active one?
        from bot.handlers.team_place import offer_rows, offer_text

        offer, cid = payload["offer"], payload["creature"].id
        rows = offer_rows(offer, lambda k, out: _act("teamput", int(owner_id), f"{k}.{out}.{cid}"))
        rows.append([back_btn(_scoped("select", int(owner_id)), "فعلاً همین‌طور بمونه")])
        await safe_edit_message_text(query, offer_text(offer), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
        return
    card_action = {"autohunt": "hunt", "hunt_go": "hunt", "hunt_next": "hunt", "henc": "hunt",
                   "collect_all": "mine",
                   "collect_gold": "mine", "collect_dna": "mine", "collect_diamond": "mine",
                   "collect_dust": "mine",
                   "box_open": "box_genetic", "wheel_spin": "wheel", "setactive": "select", "teamput": "select"}[action]
    # box_genetic's renderer hits Building ORM (priced_biocrate_cfg) — keep off the event loop.
    if card_action == "box_genetic":
        text, keyboard = await run_db(lambda d=payload["card"]: _render("box_genetic", d))
    else:
        text, keyboard = _render(card_action, payload["card"])
    await safe_edit_message_text(
        query, prepend_to_body(_action_note(payload), text), parse_mode="HTML", reply_markup=keyboard
    )


def _render_expedition_card(exp_id: int, creator_name: str, target_name: str, member_names: list[str]) -> tuple[str, InlineKeyboardMarkup]:
    m_list_str = "\n".join([f"  ▫️ <b>{name}</b>" for name in member_names])
    div = "━━━━━━━━━━━━━━━━━━━━"

    text = (
        f"⛵ <b>کاروان مأموریت تیمی: {target_name}</b>\n"
        f"<i>اعزام به مناطق دوردست برای غارت گنجینه‌ها و منابع باارزش</i>\n\n"
        "<blockquote>"
        f"👑 <b>سرپرست کاروان:</b> <b>{creator_name}</b>\n"
        f"👥 <b>اعضای حاضر (<code>{len(member_names)}</code>/<code>4</code>):</b>\n{m_list_str}\n\n"
        f"⏳ وضعیت: <b>در حال عضوگیری...</b> (حداقل <code>2</code> نفر)\n"
        f"⚠️ <i>سهمیه: روزی یک‌بار برای هر کاربر، و ۳ کاروان برای هر گروه.</i>\n"
        f"📊 <i>جایزه بر اساس قدرت کل تیم محاسبه می‌شود.</i>"
        "</blockquote>"
    )
    kb = InlineKeyboardMarkup([
        [
            btn("پیوستن به کاروان", emoji_key="btn_exp_join", style=PRIMARY, callback_data=f"exp_join:{exp_id}"),
            btn("حرکت کاروان", emoji_key="btn_exp_launch", style=BATTLE, callback_data=f"exp_launch:{exp_id}"),
        ]
    ])
    return text, kb


async def handle_expedition_word(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message

    def _sync(tg_user, chat):
        user, _ = get_or_create_user(tg_user)
        from bio_lab.models import GroupExpedition
        from django.utils import timezone
        existing = GroupExpedition.objects.filter(
            group_id=chat.id,
            status="recruiting",
            expires_at__gt=timezone.now(),
        ).first()
        if existing:
            exp = existing
        else:
            from game.expedition import start_expedition_recruitment
            exp = start_expedition_recruitment(user, chat.id, chat.title or "")

        members = list(exp.members.all())
        member_names = [lab_mention(m) for m in members]
        creator_name = lab_mention(exp.creator)
        return exp.id, creator_name, exp.target_name, member_names

    try:
        exp_id, creator_name, target_name, member_names = await run_db(_sync, update.effective_user, message.chat)
    except GameError as exc:
        from config import BOT_USERNAME
        add_group_kb = InlineKeyboardMarkup([
            [btn("➕ افزودن به گروه", emoji_key="btn_add_group", style=CONFIRM, url=f"https://t.me/{BOT_USERNAME}?startgroup=true")]
        ])
        err_msg = str(exc)
        if "<b>" not in err_msg:
            err_text = (
                f"{get_emoji('rocket')} <b>اعزام کاروان تیمی</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"{err_msg}"
            )
        else:
            err_text = (
                f"{get_emoji('rocket')} <b>اعزام کاروان تیمی</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"{err_msg}"
            )
        sent = await message.reply_text(err_text, parse_mode="HTML", reply_markup=add_group_kb)
        _schedule_cleanup(context, message.chat_id, [message.message_id, sent.message_id], "expedition")
        return

    text, kb = _render_expedition_card(exp_id, creator_name, target_name, member_names)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("expedition")
    sent = await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=kb)
    sent_id = getattr(sent, "message_id", None)
    _schedule_cleanup(context, message.chat_id, [message.message_id, sent_id], "expedition")


async def expedition_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    exp_id = int(query.data.split(":")[1])

    def _do_join(tg_user):
        user, _ = get_or_create_user(tg_user)
        from game.expedition import join_expedition
        exp = join_expedition(user, exp_id)
        members = list(exp.members.all())
        member_names = [lab_mention(m) for m in members]
        creator_name = lab_mention(exp.creator)
        return exp.id, creator_name, exp.target_name, member_names

    try:
        exp_id, creator_name, target_name, member_names = await run_db(_do_join, update.effective_user)
        await query.answer("✅ شما به کاروان پیوستید!")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return

    text, kb = _render_expedition_card(exp_id, creator_name, target_name, member_names)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def expedition_launch_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    exp_id = int(query.data.split(":")[1])

    def _do_launch(tg_user):
        user, _ = get_or_create_user(tg_user)
        from game.expedition import launch_expedition
        res = launch_expedition(user, exp_id)
        members_str = "، ".join([lab_mention(m) for m in res["members"]])
        return {
            "destination": res["destination"],
            "group_title": res["expedition"].group_title,
            "member_ids": [m.id for m in res["members"]],
            "members_str": members_str,
            "per_gold": res["per_gold"],
            "per_dna": res["per_dna"],
            "per_diamond": res["per_diamond"],
        }

    try:
        res = await run_db(_do_launch, update.effective_user)
        await query.answer("🚀 کاروان با موفقیت اعزام شد!")
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return

    div = "━━━━━━━━━━━━━━━━━━━━"
    text = (
        f"🏆 <b>کاروان مأموریت تیمی با موفقیت بازگشت!</b>\n\n"
        f"📍 مقصد: <b>{res['destination']}</b>\n"
        f"👥 دلاوران کاروان:\n<b>{res['members_str']}</b>\n\n"
        f"{div}\n"
        f"🎁 <b>سهم غنیمت هر عضو:</b>\n"
        f"  {get_emoji('coin')} طلا: <code>+{res['per_gold']:,}</code>\n"
        f"  {get_emoji('dna')} دی‌ان‌ای: <code>+{res['per_dna']:,}</code>\n"
        f"  {get_emoji('diamond')} الماس: <code>+{res['per_diamond']:,}</code>\n\n"
        f"{div}\n"
        f"✨ غنائم به حساب تمامی اعضای کاروان واریز شد!"
    )
    await safe_edit_message_text(query, text, parse_mode="HTML")

    # Send DM notification to all expedition members
    import os
    from bot.buttons import CONFIRM
    from bot.utils import get_cached_file_id, invalidate_cached_file_id, store_cached_file_id
    from game.media import get_feature_image_path

    dm_text = (
        f"⛵ <b>پاداش مأموریت کاروان تیمی</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📍 مقصد: <b>{res['destination']}</b>\n"
        f"👥 گروه: <b>{res.get('group_title', 'گروه')}</b>\n\n"
        f"🎁 <b>غنائم دریافتی شما:</b>\n"
        f"  {get_emoji('coin')} طلا: <b>+{res['per_gold']:,}</b>\n"
        f"  {get_emoji('dna')} دی‌ان‌ای: <b>+{res['per_dna']:,}</b>\n"
        f"  {get_emoji('diamond')} الماس: <b>+{res['per_diamond']:,}</b>\n\n"
        f"✨ <i>غنائم مستقیماً به موجودی شما اضافه شد!</i>"
    )
    dm_kb = InlineKeyboardMarkup([
        [btn("منوی اصلی", emoji_key="btn_lab", style=CONFIRM, callback_data="menu:me")]
    ])
    photo_path = get_feature_image_path("expedition")
    for mid in res.get("member_ids", []):
        try:
            if photo_path and os.path.exists(photo_path):
                cached_fid = get_cached_file_id(photo_path)
                if cached_fid:
                    try:
                        await context.bot.send_photo(
                            chat_id=mid, photo=cached_fid, caption=dm_text, parse_mode="HTML", reply_markup=dm_kb
                        )
                        continue
                    except Exception:
                        invalidate_cached_file_id(photo_path)
                with open(photo_path, "rb") as f:
                    resp = await context.bot.send_photo(
                        chat_id=mid, photo=f, caption=dm_text, parse_mode="HTML", reply_markup=dm_kb
                    )
                if resp and resp.photo:
                    store_cached_file_id(photo_path, resp.photo[-1].file_id)
            else:
                await context.bot.send_message(
                    chat_id=mid, text=dm_text, parse_mode="HTML", reply_markup=dm_kb
                )
        except Exception:
            pass


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(group_card_callback, pattern=r"^grp:"))
    application.add_handler(CallbackQueryHandler(group_help_callback, pattern=r"^grph:"))
    application.add_handler(CallbackQueryHandler(group_action_callback, pattern=r"^grpa:"))
    application.add_handler(CallbackQueryHandler(expedition_join_callback, pattern=r"^exp_join:\d+$"))
    application.add_handler(CallbackQueryHandler(expedition_launch_callback, pattern=r"^exp_launch:\d+$"))
    application.add_handler(
        CommandHandler("setup", group_setup, filters.ChatType.GROUPS)
    )
    # THE group text handler — handles plain words and slash commands (/mine, /معدن, etc.)
    application.add_handler(
        MessageHandler(filters.ChatType.GROUPS & filters.TEXT, handle_group_text)
    )

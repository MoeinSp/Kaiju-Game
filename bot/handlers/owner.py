import asyncio
import datetime
import html
import json
import logging

from django.utils import timezone
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity, MessageOriginChannel, Update
from telegram.constants import MessageLimit
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from bot.utils import alert_text
from bio_lab.models import User
from bio_lab.repository import display_name
from bot.buttons import ADMIN, CONFIRM, DANGER, LIST, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game.button_emoji import (
    BUTTON_CATEGORY_LABELS,
    BUTTON_CATEGORY_OF,
    BUTTON_EMOJI_KEYS,
    button_category_stats,
    clear_button_emoji,
    list_button_overrides,
    set_button_emoji,
)
from config import ADMIN_PANEL_URL, OWNER_TELEGRAM_ID
from game import botconfig, constants, purchase
from game.creature import GameError
from game.emoji import (
    EMOJI_DEFS,
    EMOJI_KEYS,
    CATEGORY_LABELS,
    CATEGORY_OF,
    clear_emoji,
    get_emoji,
    list_overrides,
    set_emoji,
    text_category_stats,
)
from game.force_join import (
    add_channel,
    list_channels,
    remove_channel,
    set_duration,
    set_invite_link,
    set_reward,
)
from game.moderation import (
    charge_user,
    deduct_resource,
    delete_creature,
    get_creature_or_raise,
    gift_all,
    global_stats,
    grant_resource,
    list_users_page,
    player_progress,
    reset_user,
    search_users,
    set_banned,
    set_cup,
    set_lab_level,
    user_info,
)
from game.report import dashboard_stats

logger = logging.getLogger(__name__)

BROADCAST_DELAY_SECONDS = 0.05  # ~20 msg/s, safely under Telegram's flood limits


def _is_owner(update: Update) -> bool:
    """Strict: only the single bot owner. Used for admin management (add/remove admin)."""
    return update.effective_user is not None and update.effective_user.id == OWNER_TELEGRAM_ID


def _is_admin(update: Update) -> bool:
    """The owner OR any owner-granted admin. Gates the whole panel except admin
    management. In-memory check (game.admins), so it's async-safe."""
    from game import admins

    u = update.effective_user
    return u is not None and (u.id == OWNER_TELEGRAM_ID or admins.is_admin(u.id))


def _keys_help() -> str:
    return "\n".join(f"<code>{k}</code> — {label}" for k, label in EMOJI_KEYS.items())


EMOJI_KEY_CALLBACK_PREFIX = "set_emoji_key:"
EMOJI_KEY_PREFIX = EMOJI_KEY_CALLBACK_PREFIX
EMOJI_CAT_CALLBACK_PREFIX = "set_emoji_cat:"
EMOJI_CAT_PREFIX = EMOJI_CAT_CALLBACK_PREFIX
EMOJI_BACK_CALLBACK = "set_emoji_back"
EMOJI_CLEAR_PREFIX = "set_emoji_clear:"


def _category_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        btn(f"{label} ({s_cnt}/{tot})", style=ADMIN, callback_data=f"{EMOJI_CAT_CALLBACK_PREFIX}{cat}")
        for cat, label in CATEGORY_LABELS.items()
        for s_cnt, tot in [text_category_stats(cat)]
    ]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return InlineKeyboardMarkup(rows)


def _key_keyboard(category: str) -> InlineKeyboardMarkup:
    keys_in_cat = [k for k, c in CATEGORY_OF.items() if c == category]
    overrides = list_overrides()
    buttons = []
    for k in keys_in_cat:
        label = EMOJI_DEFS[k][0]
        # always passed (even as None): an explicit icon tells btn() NOT to infer a button
        # key from the label — «تأیید و تیک سبز» would otherwise show the «تأیید» BUTTON
        # icon here instead of this text key's own emoji
        btn_kwargs = {"icon_custom_emoji_id": None}
        if k in overrides:
            override = overrides[k]
            if override.custom_emoji_id:
                btn_kwargs["icon_custom_emoji_id"] = override.custom_emoji_id
                btn_text = label
            else:
                ph = override.placeholder or EMOJI_DEFS[k][1]
                btn_text = f"{ph} {label}"
        else:
            btn_text = f"▫️ {label}"
        buttons.append(
            btn(btn_text, style=LIST, callback_data=f"{EMOJI_KEY_CALLBACK_PREFIX}{k}", **btn_kwargs)
        )
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([back_btn(EMOJI_BACK_CALLBACK, "بازگشت به دسته‌ها")])
    return InlineKeyboardMarkup(rows)


def _extract_custom_emoji(message) -> tuple[str, str] | None:
    """Returns (custom_emoji_id, placeholder_text) if `message` contains a Premium
    custom emoji entity, else None."""
    entity = next((e for e in (message.entities or []) if e.type == MessageEntity.CUSTOM_EMOJI), None)
    if entity is None or not message.text:
        return None
    # entity offsets count UTF-16 units, not Python characters — slicing message.text
    # directly picks up the wrong characters as soon as anything precedes the emoji
    placeholder = message.parse_entity(entity)
    return entity.custom_emoji_id, placeholder


async def set_emoji_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return

    if not context.args:
        text = (
            f"{get_emoji('settings')} <b>تنظیم ایموجی پرمیوم</b>\n"
            "اول یه دسته انتخاب کن، بعد کلید موردنظر رو، بعدش فقط همون <b>ایموجی پرمیوم</b> رو تک و تنها بفرست "
            "(از کیبورد ایموجی «پرمیوم» تلگرام، نه یونیکد معمولی).\n\n"
            f"میان‌بر برای حرفه‌ای‌ها: <code>/set_emoji coin</code> {get_emoji('coin')} (کلید + ایموجی تو یه پیام)\n"
            "برای دیدن نتیجه‌ی فعلی همه‌چیز: /preview_emoji"
        )
        if update.callback_query:
            await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=_category_keyboard())
        else:
            await update.effective_message.reply_text(
                text,
                parse_mode="HTML",
                reply_markup=_category_keyboard(),
            )
        return

    key = context.args[0]
    if key not in EMOJI_KEYS:
        await update.effective_message.reply_text(
            "کلید نامعتبره. کلیدهای قابل تنظیم:\n" + _keys_help(), parse_mode="HTML"
        )
        return

    extracted = _extract_custom_emoji(update.message)
    if extracted is None:
        await update.effective_message.reply_text(
            f"{get_emoji('warning')} هیچ ایموجی پرمیومی توی پیامت پیدا نشد. باید خودِ ایموجی پرمیوم (نه یونیکد معمولی) رو بفرستی — "
            "مطمئن شو اشتراک پرمیومت فعاله و از کیبورد ایموجی «پرمیوم» تلگرام انتخابش کردی، نه ایموجی معمولی.", parse_mode="HTML"
        )
        return

    custom_emoji_id, placeholder = extracted
    await run_db(set_emoji, key, custom_emoji_id, placeholder)
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} ایموجی «{EMOJI_KEYS[key]}» با موفقیت تنظیم شد.", parse_mode="HTML"
    )


async def set_emoji_category_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data.pop("awaiting_emoji_key", None)
    category = query.data[len(EMOJI_CAT_CALLBACK_PREFIX) :]
    if category not in CATEGORY_LABELS:
        await query.answer("دسته نامعتبر شد، دوباره /set_emoji رو بزن.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query,
        _text_emoji_category_caption(category), parse_mode="HTML", reply_markup=_key_keyboard(category)
    )


def _status_marks(rows: int) -> tuple[str, str]:
    """The «پرمیوم» / «پیش‌فرض» marks for an emoji-editor caption with `rows` lines.

    Telegram renders at most 100 entities per message and silently drops the rest, so
    in a big category (2 custom emojis per line) the keys past the ~50th showed their
    plain placeholder — i.e. looked UNSET right after being set. Big categories drop the
    decorative mark so every key's own emoji still fits."""
    if 2 * rows + 4 > MessageLimit.MESSAGE_ENTITIES:
        return "", ""
    return f"{get_emoji('status_premium')} ", f"{get_emoji('status_default')} "


def _text_emoji_category_caption(category: str) -> str:
    """List every text-emoji key in a category with its CURRENT emoji rendered inline
    (premium ones show the real custom emoji), so it's obvious what's set."""
    s_cnt, tot = text_category_stats(category)
    lines = [f"{CATEGORY_LABELS[category]} ({s_cnt}/{tot} تنظیم شده)", "", "<b>ایموجی فعلی هر مورد:</b>"]
    marks = _status_marks(tot)
    for k, (label, glyph, cat) in EMOJI_DEFS.items():
        if cat != category:
            continue
        rendered = get_emoji(k)  # <tg-emoji> HTML if premium set, else the unicode default
        is_premium = rendered.startswith("<tg-emoji")
        tag = f"{marks[0]}پرمیوم" if is_premium else f"{marks[1]}پیش‌فرض"
        lines.append(f"{rendered} {label} — {tag}")
    lines.append("\nکدوم مورد رو می‌خوای عوض کنی؟")
    return "\n".join(lines)


async def set_emoji_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data.pop("awaiting_emoji_key", None)
    await query.answer()
    await safe_edit_message_text(query,
        f"{get_emoji('settings')} یه دسته انتخاب کن:", parse_mode="HTML", reply_markup=_category_keyboard()
    )


def _current_text_emoji_sync(key: str):
    """The premium emoji currently SET for a text key → (custom_emoji_id, placeholder),
    or None when it's unset (still on the default glyph)."""
    from bio_lab.models import EmojiOverride

    o = EmojiOverride.objects.filter(key=key).first()
    return (o.custom_emoji_id, o.placeholder) if o else None


async def set_emoji_key_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    key = query.data[len(EMOJI_KEY_CALLBACK_PREFIX) :]
    if key not in EMOJI_KEYS:
        await query.answer("کلید نامعتبر شد، دوباره /set_emoji رو بزن.", show_alert=True)
        return

    context.user_data["awaiting_emoji_key"] = key
    # the emoji sent next belongs to THIS key: a prompt left open in the button-emoji
    # editor (or another admin form) must not be the one that receives it
    for other in (AWAITING_BUTTON_EMOJI_KEY, AWAITING_ADMIN_KEY, AWAITING_FORCE_JOIN_KEY):
        context.user_data.pop(other, None)
    await query.answer()
    current = await run_db(_current_text_emoji_sync, key)
    cur_line = (f"ایموجی فعلی: <tg-emoji emoji-id=\"{current[0]}\">{current[1]}</tg-emoji>"
                if current else "ایموجی فعلی: <b>تنظیم نشده</b>")
    cat = CATEGORY_OF.get(key)
    rows = [
        [btn("برگشت به پیش‌فرض", emoji_key="btn_delete", style=DANGER,
             callback_data=f"{EMOJI_CLEAR_PREFIX}{key}")],
    ]
    if cat is not None:
        rows.append([back_btn(f"{EMOJI_CAT_PREFIX}{cat}", "↩️ بازگشت به این دسته")])
    rows.append([back_btn(EMOJI_BACK_CALLBACK, f"{get_emoji('cancel')} لغو و بازگشت به دسته‌ها")])
    keyboard = InlineKeyboardMarkup(rows)

    await safe_edit_message_text(query,
        f"{cur_line}\n\n"
        f"👌 حالا فقط <b>ایموجی پرمیوم</b> جدیدِ «{EMOJI_KEYS[key]}» رو بفرست "
        f"(تک و تنها، از کیبورد ایموجی «پرمیوم» تلگرام).\n\n"
        "یا از دکمه‌های زیر برای پاک کردن، لغو و بازگشت استفاده کن:",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def set_emoji_clear_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    key = query.data[len(EMOJI_CLEAR_PREFIX) :]
    removed = await run_db(clear_emoji, key)
    context.user_data.pop("awaiting_emoji_key", None)
    await query.answer("↩️ به پیش‌فرض برگشت." if removed else "چیزی تنظیم نشده بود.")
    cat = CATEGORY_OF.get(key)
    if cat in CATEGORY_LABELS:
        await safe_edit_message_text(
            query, _text_emoji_category_caption(cat), parse_mode="HTML", reply_markup=_key_keyboard(cat)
        )
    else:
        await safe_edit_message_text(
            query, f"{get_emoji('settings')} یه دسته انتخاب کن:", parse_mode="HTML", reply_markup=_category_keyboard()
        )


async def capture_emoji_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Completes the /set_emoji button flow: fires on the owner's very next plain
    message after picking a key, since that message is expected to be just the
    Premium emoji itself. No-ops if no key selection is currently pending."""
    key = context.user_data.pop("awaiting_emoji_key", None)
    if key is None:
        return

    message = update.effective_message
    extracted = _extract_custom_emoji(message)
    if extracted is None:
        context.user_data["awaiting_emoji_key"] = key  # keep waiting
        cat = CATEGORY_OF.get(key)
        rows = []
        if cat is not None:
            rows.append([back_btn(f"{EMOJI_CAT_PREFIX}{cat}", "↩️ بازگشت به این دسته")])
        rows.append([back_btn(EMOJI_BACK_CALLBACK, f"{get_emoji('cancel')} لغو و بازگشت به دسته‌ها")])
        await message.reply_text(
            f"{get_emoji('warning')} توی این پیام ایموجی پرمیومی پیدا نکردم. یه ایموجی پرمیوم تک و تنها بفرست.",
            reply_markup=InlineKeyboardMarkup(rows), parse_mode="HTML",
        )
        return

    custom_emoji_id, placeholder = extracted
    await run_db(set_emoji, key, custom_emoji_id, placeholder)
    cat = CATEGORY_OF.get(key)
    rows = []
    if cat is not None:
        rows.append([back_btn(f"{EMOJI_CAT_PREFIX}{cat}", "↩️ بازگشت به این دسته")])
    rows.append([back_btn(EMOJI_BACK_CALLBACK, "بازگشت به دسته‌ها")])
    await message.reply_text(
        f"{get_emoji('confirm')} ایموجی «{EMOJI_KEYS[key]}» با موفقیت تنظیم شد.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def clear_emoji_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    if not context.args or context.args[0] not in EMOJI_KEYS:
        await update.message.reply_text(
            "استفاده: <code>/clear_emoji coin</code> (یکی از کلیدهای زیر)\n" + _keys_help(),
            parse_mode="HTML",
        )
        return
    removed = await run_db(clear_emoji, context.args[0])
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} به حالت پیش‌فرض برگشت." if removed else "این کلید سفارشی تنظیم نشده بود.",
        parse_mode="HTML",
    )


async def list_emoji_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    overrides = await run_db(list_overrides)

    lines = [f"{get_emoji('settings')} <b>ایموجی‌های سفارشی فعلی</b>\n"]
    if not overrides:
        lines.append("<i>هنوز چیزی تنظیم نشده.</i>\n")
    else:
        for o in (overrides.values() if isinstance(overrides, dict) else overrides):
            label = EMOJI_KEYS.get(o.key, o.key)
            lines.append(
                f'<tg-emoji emoji-id="{o.custom_emoji_id}">{o.placeholder}</tg-emoji> — {label} (<code>{o.key}</code>)'
            )
        lines.append("")

    lines.append("همه‌ی کلیدهای قابل تنظیم:")
    lines.append(_keys_help())
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


# Admin home is hubbed (same idea as the player menu) so ~25 actions don't land
# on one wall of buttons. Each hub opens a short list; tools still use the same
# admin_menu:* callbacks they always had.
_ADMIN_HUBS = {
    "hub_stats": {
        "title": "آمار و گزارش",
        "blurb": "داشبورد، گزارش‌ها، خطا و چیت‌یاب",
        "emoji_key": "btn_stats",
        "rows": [
            [
                ("آمار کلی", "btn_stats", "admin_menu:global_stats"),
                ("گزارش پیشرفت", "btn_report", "admin_menu:report"),
            ],
            [("گزارش خرید", "btn_report", "admin_menu:buy_report")],
            [("خطاهای مینی‌اپ", "btn_report", "admin_menu:app_errors")],
            [("چیت‌یاب", "btn_cancel", "admin_menu:cheat", DANGER)],
        ],
    },
    "hub_players": {
        "title": "بازیکنان",
        "blurb": "جستجو، لیست، حذف موجود، ریست استارت",
        "emoji_key": "btn_members",
        "rows": [
            [
                ("لیست کاربران", "btn_members", "admin_menu:users"),
                ("جستجوی کاربر", "btn_profile", "admin_menu:user_manage"),
            ],
            [("حذف موجود", "btn_delete", "admin_menu:del_creature_start", DANGER)],
            [("ریست استارت ربات", "btn_reset", "admin_menu:gate_reset")],
        ],
        "owner_rows": [
            [("مدیریت ادمین‌ها", "btn_admin", "admin_menu:admin_manage")],
        ],
    },
    "hub_shop": {
        "title": "فروشگاه و پرداخت",
        "blurb": "پک‌ها، شاپ، بازار سیاه، تخفیف، کارت و درگاه زیبال",
        "emoji_key": "btn_shop",
        "rows": [
            [("مدیریت فروشگاه", "btn_shop", "admin_menu:itemshop")],
            [
                ("شاپ روزانه", "btn_shop", "admin_menu:dailyshop"),
                ("بازار سیاه", "btn_blackmarket", "admin_menu:blackmarket"),
            ],
            [
                ("تخفیف همگانی", "btn_gift", "admin_menu:global_sale"),
                ("تخفیف اشتراک", "btn_vip", "admin_menu:sub_discount"),
            ],
            [("کد تخفیف", "btn_discount", "admin_menu:discount_codes")],
            [
                ("خرید درون‌بازی / زیبال", "btn_shop", "admin_menu:buy_link"),
                ("اسکین انحصاری", "btn_gift", "admin_menu:skin_sale"),
            ],
        ],
    },
    "hub_comms": {
        "title": "پیام و هدیه",
        "blurb": "برودکست، هدیه و شارژ همگانی",
        "emoji_key": "btn_broadcast",
        "rows": [
            [
                ("هدیه به همه", "btn_gift", "admin_menu:gift_all"),
                ("ارسال همگانی", "btn_broadcast", "admin_menu:broadcast_start"),
            ],
            [("شارژ همگانی خودکار", "btn_gift", "admin_menu:autogift")],
        ],
    },
    "hub_game": {
        "title": "بازی و رویداد",
        "blurb": "غول، جوین اجباری، گروه و آموزش",
        "emoji_key": "btn_worldboss",
        "rows": [
            [("ساعت غول سرگردان", "btn_worldboss", "admin_menu:wboss_times")],
            [
                ("جوین اجباری", "btn_alliance", "admin_menu:force_join"),
                ("گروه بازی", "btn_chat", "admin_menu:group_link"),
            ],
            [("آموزش‌ها (ویدیو)", "btn_tutorial", "tutadm:home")],
        ],
    },
    "hub_system": {
        "title": "ظاهر و سیستم",
        "blurb": "ایموجی‌ها، بکاپ و پنل وب",
        "emoji_key": "btn_settings",
        "rows": None,  # built dynamically (emoji counts + owner backup)
    },
}


def _hub_rows_to_keyboard(rows_spec: list, *, owner: bool = False, owner_rows: list | None = None) -> list:
    out = []
    for row in rows_spec or []:
        built = []
        for item in row:
            label, ek, cb = item[0], item[1], item[2]
            style = item[3] if len(item) > 3 else ADMIN
            built.append(btn(label, emoji_key=ek, style=style, callback_data=cb))
        out.append(built)
    if owner and owner_rows:
        for row in owner_rows:
            out.append([
                btn(item[0], emoji_key=item[1], style=ADMIN, callback_data=item[2])
                for item in row
            ])
    return out


def _admin_home_keyboard() -> InlineKeyboardMarkup:
    hub_order = ("hub_stats", "hub_players", "hub_shop", "hub_comms", "hub_game", "hub_system")
    rows = []
    # two hubs per row for a compact home
    pair = []
    for key in hub_order:
        hub = _ADMIN_HUBS[key]
        pair.append(btn(
            hub["title"], emoji_key=hub["emoji_key"], style=ADMIN,
            callback_data=f"admin_menu:{key}",
        ))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([btn("پنل تحت وب", emoji_key="btn_settings", style=PRIMARY, url=ADMIN_PANEL_URL)])
    rows.append([back_btn("menu:me", "بازگشت به منوی اصلی")])
    return InlineKeyboardMarkup(rows)


def _admin_hub_keyboard(hub_key: str, *, is_owner: bool) -> InlineKeyboardMarkup:
    hub = _ADMIN_HUBS[hub_key]
    if hub_key == "hub_system":
        txt_set, txt_tot = text_category_stats()
        btn_set, btn_tot = button_category_stats()
        rows = [
            [
                btn(f"ایموجی متن‌ها ({txt_set}/{txt_tot})", emoji_key="btn_settings", style=ADMIN,
                    callback_data="admin_menu:set_emoji_start"),
                btn(f"ایموجی دکمه‌ها ({btn_set}/{btn_tot})", emoji_key="btn_settings", style=ADMIN,
                    callback_data="admin_menu:button_emoji"),
            ],
            [btn("پیش‌نمایش ایموجی‌ها", emoji_key="btn_profile", style=ADMIN,
                 callback_data="admin_menu:preview_emoji")],
            [
                btn("همه در یک پیام", emoji_key="btn_broadcast", style=ADMIN,
                    callback_data="admin_menu:all_emojis"),
                btn("در چند پیام", emoji_key="btn_broadcast", style=ADMIN,
                    callback_data="admin_menu:all_emojis_multi"),
            ],
        ]
        if is_owner:
            rows.append([btn("بکاپ خودکار", emoji_key="btn_confirm", style=ADMIN,
                             callback_data="admin_menu:autobackup")])
        rows.append([btn("پنل تحت وب", emoji_key="btn_settings", style=PRIMARY, url=ADMIN_PANEL_URL)])
    else:
        rows = _hub_rows_to_keyboard(
            hub["rows"], owner=is_owner, owner_rows=hub.get("owner_rows"),
        )
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return InlineKeyboardMarkup(rows)


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        if update.callback_query:
            await update.callback_query.answer("فقط ادمین‌ها به این بخش دسترسی دارند.", show_alert=True)
        return
    stats = await run_db(dashboard_stats)
    text = (
        "🛠 <b>پنل مدیریت</b>\n\n"
        f"{get_emoji('users')} کاربران: {stats['users']}   {get_emoji('creature')} موجودات: {stats['creatures']}\n"
        f"{get_emoji('alliance')} اتحادها: {stats['alliances']}   "
        f"{get_emoji('raid_boss')} رید فعال: {stats['active_raids']}\n\n"
        "یه دسته انتخاب کن:"
    )
    keyboard = _admin_home_keyboard()
    from game.media import get_feature_image_path
    photo = get_feature_image_path("admin") or get_feature_image_path("settings")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


async def admin_hub_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open one admin category hub (stats / players / shop / …)."""
    query = update.callback_query
    hub_key = query.data.split(":", 1)[1]
    hub = _ADMIN_HUBS.get(hub_key)
    if hub is None:
        return
    text = f"🛠 <b>{hub['title']}</b>\n\n<i>{hub['blurb']}</i>"
    kb = _admin_hub_keyboard(hub_key, is_owner=_is_owner(update))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


# ── admin management (owner-only) ─────────────────────────────────────────────

async def admin_manage_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        if update.callback_query:
            await update.callback_query.answer("فقط مالک می‌تونه ادمین‌ها رو مدیریت کنه.", show_alert=True)
        return
    from game import admins

    admin_list = await run_db(admins.list_admins)
    lines = ["👮 <b>مدیریت ادمین‌ها</b>\n", "<i>ادمین‌ها همه‌کاره‌ی پنل‌ان جز افزودن/حذف ادمین.</i>\n"]
    rows = []
    if admin_list:
        for a in admin_list:
            lines.append(f"• {display_name(a)} (<code>{a.id}</code>)")
            rows.append([btn(f"🗑 حذف {display_name(a)}", style=DANGER, callback_data=f"admin_rm:{a.id}")])
    else:
        lines.append("هنوز ادمینی اضافه نشده.")
    rows.append([btn("➕ افزودن ادمین", style=CONFIRM, callback_data="admin_menu:admin_add")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    kb = InlineKeyboardMarkup(rows)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


async def admin_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "add_admin"}
    await update.effective_message.reply_text(
        "👮 آیدی عددی یا @یوزرنیم کسی که می‌خوای ادمین شه رو بفرست:", parse_mode="HTML"
    )


async def admin_remove_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک می‌تونه.", show_alert=True)
        return
    from game import admins

    target_id = int(query.data.split(":")[1])
    await run_db(admins.remove_admin, target_id)
    await query.answer("حذف شد.")
    await admin_manage_panel(update, context)


_BACKUP_INTERVAL_CHOICES = [0, 6, 12, 24, 48]


def _autobackup_panel_markup(hours: int, dest_id) -> tuple[str, InlineKeyboardMarkup]:
    status = "خاموش" if hours == 0 else f"هر <b>{hours}</b> ساعت"
    dest_label = "پیوی مالک (پیش‌فرض)" if not dest_id else f"<code>{dest_id}</code>"
    text = (
        "💾 <b>بکاپ خودکار دیتابیس</b>\n\n"
        f"⏱ بازه: {status}\n"
        f"📍 مقصد: {dest_label}\n\n"
        "<blockquote>هر بازه یه نسخه‌ی فشرده از کل دیتابیس ساخته و به مقصد فرستاده می‌شه. "
        "می‌تونی بازه‌ی دلخواه بذاری، مقصد رو به یه گروه/کانال تغییر بدی، همین حالا بکاپ بگیری، "
        "یا از یه فایل بکاپ بازیابی کنی.</blockquote>"
    )
    labels = {0: "🚫 خاموش", 6: "6 ساعت", 12: "12 ساعت", 24: "24 ساعت", 48: "48 ساعت"}
    rows = [[btn((f"{get_emoji('confirm')} " if h == hours else "") + labels[h], style=(CONFIRM if h == hours else ADMIN),
                 callback_data=f"autobk_set:{h}")] for h in _BACKUP_INTERVAL_CHOICES]
    rows.append([btn("⏱ بازه‌ی دلخواه", style=ADMIN, callback_data="autobk_custom")])
    rows.append([
        btn("📍 مقصد: همینجا", style=ADMIN, callback_data="autobk_dest_here"),
        btn("📍 مقصد دلخواه", style=ADMIN, callback_data="autobk_dest_set"),
    ])
    rows.append([btn("📤 بکاپ همین حالا", style=CONFIRM, callback_data="autobk_now")])
    rows.append([btn("♻️ بازیابی از فایل", style=DANGER, callback_data="autobk_restore")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return text, InlineKeyboardMarkup(rows)


def _autobackup_state_sync():
    return botconfig.get_backup_interval(), botconfig.get_backup_chat_id()


async def autobackup_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        if update.callback_query:
            await update.callback_query.answer("فقط مالک.", show_alert=True)
        return
    hours, dest_id = await run_db(_autobackup_state_sync)
    text, keyboard = _autobackup_panel_markup(hours, dest_id)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def autobackup_set_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    hours = int(query.data.split(":")[1])
    await run_db(botconfig.set_backup_interval, hours)
    await query.answer("ذخیره شد." if hours else "خاموش شد.")
    await autobackup_panel(update, context)


# ── world boss: fixed daily times ─────────────────────────────────────────────
def _wboss_times_state_sync():
    from game import worldboss

    return worldboss.format_times(), worldboss.next_spawn_at(), worldboss.current_boss() is not None


def _wboss_times_markup(times: str, nxt, active: bool) -> tuple[str, InlineKeyboardMarkup]:
    from game import worldboss

    lines = [
        "👹 <b>ساعت غول سرگردان</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🕒 ساعت‌های هر روز: <b>{times}</b>",
        f"⏳ هر غول <code>{worldboss.DURATION_MINUTES}</code> دقیقه می‌مونه.",
    ]
    if active:
        lines.append("🟢 الان یه غول فعاله.")
    if nxt is not None:
        lines.append(f"➡️ غول بعدی: <code>{timezone.localtime(nxt):%Y-%m-%d %H:%M}</code>")
    lines += ["", "<i>ساعت‌ها به وقت تهران‌ان و توی صفحه‌ی غول به بازیکن‌ها نشون داده می‌شن؛ "
              "برای اومدن غول دیگه پیام فرستاده نمی‌شه.</i>"]
    rows = [
        [btn("تغییر ساعت‌ها", emoji_key="btn_settings", style=PRIMARY, callback_data="admin_menu:wboss_times_set")],
        [back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def wboss_times_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    text, keyboard = _wboss_times_markup(*await run_db(_wboss_times_state_sync))
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def wboss_times_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "wboss_times"}
    await update.effective_message.reply_text(
        "🕒 ساعت‌های غول رو بفرست (به وقت تهران، با فاصله یا کاما).\n"
        "مثال: <code>15:00 21:00</code> یا <code>13:30, 18, 22:15</code>\n"
        f"<i>حداکثر 6 بار در روز؛ فاصله‌ی دو غول حداقل 30 دقیقه.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[back_btn("admin_menu:wboss_times", "انصراف")]]),
    )


# ── cheat-finder ──────────────────────────────────────────────────────────────
def _cheat_report_sync(limit: int = 15):
    """Today's biggest «جایزه» claimers, most-claimed first — the main signal for a
    reward-farming account. With the global cooldown a normal player tops out well
    under the day's hours (24 / 4 = 6 claims at most). Anyone higher is exploiting
    a loophole or bug."""
    from django.db.models import Count

    from bio_lab.models import DailyActionLog

    from django.db.models import Sum

    today = timezone.localdate()
    # «جایزه» claims are logged as action="word_reward", one row per user per day
    qs = (
        DailyActionLog.objects.filter(action="word_reward", day=today.isoformat())
        .values("user_id")
        .annotate(c=Sum("count"))
        .order_by("-c")[:limit]
    )
    user_ids = [r["user_id"] for r in qs]
    users_by_id = {u.id: u for u in User.objects.filter(id__in=user_ids)}
    out = []
    for r in qs:
        u = users_by_id.get(r["user_id"])
        if not u:
            continue
        lifetime = (
            DailyActionLog.objects.filter(user=u, action="word_reward").aggregate(s=Sum("count"))["s"] or 0
        )
        age_days = (today - u.created_at.date()).days if u.created_at else 0
        out.append({
            "id": u.id,
            "name": display_name(u),
            "count": r["c"],
            "lifetime": lifetime,
            "age_days": age_days,
            "banned": u.is_banned,
        })
    return out, User.objects.count()


async def cheat_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        if update.callback_query:
            await update.callback_query.answer()
        return
    rows, total_users = await run_db(_cheat_report_sync)
    lines = [
        "🕵 <b>چیت‌یاب — جایزه‌گیرهای امروز</b>",
        f"<blockquote>بیشترین دفعاتِ گرفتن «جایزه»/«کایجو» در امروز. "
        f"کول‌داون حالا سراسریه، پس عدد خیلی بالا = مشکوک.\n"
        f"👥 کل کاربرها: {total_users}</blockquote>",
    ]
    keyboard_rows = []
    if not rows:
        lines.append("\n<i>امروز هنوز کسی جایزه نگرفته.</i>")
    for i, r in enumerate(rows, start=1):
        flag = "🚫 " if r["banned"] else ""
        lines.append(
            f"{i}. {flag}<b>{r['name']}</b> — امروز <b>{r['count']}</b> بار "
            f"<i>(کل: {r['lifetime']} · سن حساب: {r['age_days']} روز)</i>"
        )
        keyboard_rows.append([btn(
            f"{flag}مدیریت {r['name']} ({r['count']})",
            style=ADMIN, callback_data=f"admin_uinfo:{r['id']}",
        )])
    keyboard_rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    kb = InlineKeyboardMarkup(keyboard_rows)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


# ── owner-authored item shop management ───────────────────────────────────────
_ITEMSHOP_HELP = (
    f"{get_emoji('shop_item')} <b>افزودن آیتم به فروشگاه</b>\n\n"
    "آیتم رو توی این قالب بفرست (هر خط یه چیز):\n"
    "<blockquote>خط 1: عنوان (می‌تونه با ایموجی شروع شه)\n"
    "خط 2: قیمت — مثل «قیمت: 19000 جم» یا «قیمت: 5000 طلا 50 جم»\n"
    "خط‌های بعد: محتوا، هرکدوم یکی:\n"
    "  • الماس 100\n"
    "  • طلا 5000\n"
    "  • دی‌ان‌ای 200\n"
    "  • کارت سرعت 10\n"
    "  • کپسول زیستی 5\n"
    "  • جعبه الماس 2\n"
    "  • اشتراک طلایی 30 روز\n"
    "  • اشتراک نقره‌ای 7 روز\n"
    "  • بال (یا زره/شاخ/دم/چشم/نیش/پنجه) [اختیاری: افسانه‌ای 5 ستاره]\n"
    "  • موجود [اختیاری: افسانه‌ای 5 ستاره عنصر آتش]</blockquote>\n\n"
    "<i>هر خط رو که نخواستی ننویس. دکمه‌ی «➕ ساخت آیتم/پک» همین کار رو بدون متن هم انجام می‌ده.</i>"
)


def _itemshop_list_sync():
    from bio_lab.models import ShopItem
    from game import itemshop

    items = list(ShopItem.objects.order_by("-is_active", "-created_at"))
    return [{
        "id": it.id, "title": it.title, "emoji": it.emoji or f"{get_emoji('shop_item')}",
        "price": itemshop.price_text(it), "contents": itemshop.content_summary(json.loads(it.contents_json or "[]")), "active": it.is_active,
    } for it in items]


async def itemshop_manage_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        if update.callback_query:
            await update.callback_query.answer()
        return
    items = await run_db(_itemshop_list_sync)
    lines = [f"{get_emoji('shop_item')} <b>مدیریت فروشگاه آیتم‌ها</b>"]
    rows = [
        [btn("➕ ساخت آیتم/پک", style=CONFIRM, callback_data="ish:new")],
        [btn("✍️ افزودن با متن", style=NAV, callback_data="sitem_add")],
    ]
    if not items:
        lines.append("<i>هنوز آیتمی نساختی.</i>")
    for it in items:
        state = "🟢" if it["active"] else "🔴"
        lines.append(f"\n{state} {it['emoji']} <b>{html.escape(it['title'])}</b> — {it['price']}\n   <i>{it['contents']}</i>")
        rows.append([
            btn(f"{get_emoji('edit')} ویرایش", style=CONFIRM, callback_data=f"sitem_edit:{it['id']}"),
            btn("🔴 غیرفعال" if it["active"] else "🟢 فعال",
                style=ADMIN, callback_data=f"sitem_toggle:{it['id']}"),
            btn(f"{get_emoji('delete')} حذف", style=DANGER, callback_data=f"sitem_del:{it['id']}"),
        ])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    kb = InlineKeyboardMarkup(rows)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


async def itemshop_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "shop_item"}
    await query.answer()
    await query.message.reply_text(_ITEMSHOP_HELP, parse_mode="HTML")


# ── inline item/pack builder ──────────────────────────────────────────────────
_ISH_DRAFT = "itemshop_draft"
_ISH_PRESETS = {
    "coins": [1000, 5000, 10000, 50000, 100000],
    "diamonds": [10, 50, 100, 500, 1000],
    "dna": [50, 100, 200, 500, 1000],
    "dungeon_keys": [1, 2, 3, 5],
    "shadow_cores": [1, 2, 3, 5, 10],
    "cosmic_fragments": [1, 2, 3, 5],
    "metal_dust": [500, 2_000, 5_000, 10_000, 50_000],
    "star_shards": [5, 10, 25, 50, 100],
}
# quick price presets for the button-driven price picker (💎, 🪙 and real-money Toman)
_ISH_PRICE_DIAMONDS = [10, 50, 100, 200, 300, 500, 800, 1000, 2000]
_ISH_PRICE_COINS = [1000, 5000, 10000, 50000, 100000, 500000, 1000000]
_ISH_PRICE_TOMAN = [29_000, 49_000, 79_000, 99_000, 149_000, 199_000, 200_000, 299_000]
_ISH_CTYPE_LABELS = {
    "coins": f"{get_emoji('coin')} طلا", "diamonds": f"{get_emoji('diamond')} جم", "dna": f"{get_emoji('dna')} دی‌ان‌ای",
    "speedup": "⏱ کارت سرعت", "creature": "🐉 هیولا", "equipment": f"{get_emoji('atk')} تجهیزات",
    "chest": "📦 جعبه", "vip": "👑 اشتراک VIP", "dungeon_keys": "🗝 کلید سیاه‌چال", "shadow_cores": "🌑 هسته‌ی سایه",
    "cosmic_fragments": "🌌 تکه‌ی کیهان",
    "metal_dust": f"{get_emoji('metal_dust')} خاکه‌ی فلز",
    "star_shards": f"{get_emoji('star_shard')} خرده‌ی ستاره",
}
_ISH_VIP_DAYS = [3, 7, 15, 30]


def _ish_draft(context) -> dict:
    return context.user_data.setdefault(
        _ISH_DRAFT, {"title": None, "emoji": f"{get_emoji('gift')}", "price_coins": 0, "price_diamonds": 0, "contents": [], "max_per_user": 0}
    )


def _ish_home_markup(draft: dict):
    from game import itemshop

    title = draft["title"] or "—"
    price_bits = []
    if draft["price_coins"]:
        price_bits.append(f"{draft['price_coins']:,} طلا")
    if draft["price_diamonds"]:
        price_bits.append(f"{draft['price_diamonds']} 💎")
    if draft.get("price_toman"):
        price_bits.append(f"{draft['price_toman']:,} تومان (پرداخت کارت‌به‌کارت)")
    price = " + ".join(price_bits) or "— (تنظیم نشده)"
    contents = itemshop.content_summary(draft["contents"]) if draft["contents"] else "— (خالی)"
    target = draft.get("target")
    is_daily = target == "daily"
    is_user = target == "user"
    header = (f"{get_emoji('gift')} <b>دادن آیتم به کاربر</b>" if is_user
              else "🛒 <b>افزودن آیتم به شاپ روزانه</b>" if is_daily
              else f"{get_emoji('edit')} <b>ویرایش آیتم (با دکمه)</b>" if draft.get("edit_id")
              else "🛠 <b>ساخت آیتم/پک (با دکمه)</b>")
    lines = [header, "", f"{draft['emoji']} عنوان: <b>{title}</b>"]
    if not is_user:  # a direct gift to a user has no price
        lines.append(f"💰 قیمت: <b>{price}</b>")
    if not is_daily and not is_user:
        limit = draft.get("max_per_user", 0)
        lines.append(f"🔢 محدودیت خرید: <b>{'هر نفر ' + str(limit) + ' بار' if limit else 'نامحدود'}</b>")
        lines.append(f"⭐ پیشنهاد ویژه: <b>{_ish_offer_status(draft)}</b>")
    lines.append(f"🎁 محتوا ({len(draft['contents'])}): {contents}")
    if is_daily:
        lines.append("\n<i>سقف خرید روزانه رو بعداً توی «تنظیم امروز/فردا» تعیین می‌کنی.</i>")
    if is_user:
        lines.append("\n<i>عنوان فقط برای پیامیه که به کاربر می‌ره. محتوا رو انتخاب کن و «بده» رو بزن.</i>")
    text = "\n".join(lines)
    rows = [[btn(f"{get_emoji('edit')} عنوان", style=ADMIN, callback_data="ish:title")]]
    if not is_user:
        rows[0].append(btn(f"{get_emoji('coin')} قیمت", style=ADMIN, callback_data="ish:price"))
    if not is_daily and not is_user:
        rows.append([btn("🔢 محدودیت خرید", style=ADMIN, callback_data="ish:limit"),
                     btn("⭐ پیشنهاد ویژه", style=ADMIN, callback_data="ish:offer")])
    rows.append([btn("➕ افزودن محتوا", style=CONFIRM, callback_data="ish:addc")])
    if draft["contents"]:
        rows.append([btn("↩️ حذف آخرین محتوا", style=NAV, callback_data="ish:rmlast")])
    if is_user:
        ready = bool(draft["title"]) and bool(draft["contents"])
    else:
        ready = bool(draft["title"]) and (draft["price_coins"] or draft["price_diamonds"] or draft.get("price_toman")) and draft["contents"]
    if ready:
        save_label = (f"{get_emoji('gift')} بده به کاربر" if is_user
                      else f"{get_emoji('confirm')} افزودن به شاپ روزانه" if is_daily
                      else "💾 ذخیره‌ی تغییرات" if draft.get("edit_id")
                      else f"{get_emoji('confirm')} ثبت و انتشار آیتم")
        rows.append([btn(save_label, style=CONFIRM, callback_data="ish:save")])
    if is_user:
        back_target = f"admin_uinfo:{draft.get('target_user_id')}"
    elif is_daily:
        back_target = "admin_menu:dailyshop"
    else:
        back_target = "admin_menu:itemshop"
    rows.append([btn(f"{get_emoji('delete')} پاک کردن پیش‌نویس", style=DANGER, callback_data="ish:discard"),
                 back_btn(back_target, "بازگشت")])
    return text, InlineKeyboardMarkup(rows)


_ISH_OFFER_HOURS = [6, 12, 24, 48, 72, 168]
_ISH_OFFER_DISCOUNTS = [0, 20, 30, 40, 50, 70]
_ISH_OFFER_ART_LABELS = {"gold_5": "گنج طلا", "gold_4": "صندوق طلا", "hub_chests": "جعبه‌ها", "hub_boxes": "کپسول شانسی",
                         "hub_vip": "تاج VIP", "hub_energy": "انرژی", "hub_fusion": "ادغام", "hub_shop": "فروشگاه",
                         "hub_dungeon": "سیاه‌چال", "hub_pass": "بلیت"}


def _ish_offer_status(draft: dict) -> str:
    """One line for the builder: whether this pack is pushed as «پیشنهاد ویژه» in the Mini App."""
    import datetime

    o = draft.get("offer") or {}
    if not o.get("on"):
        return "خاموش"
    bits = ["روشن"]
    if o.get("ends"):
        left = o["ends"] - datetime.datetime.now(datetime.timezone.utc).timestamp()
        bits.append(f"تا {max(0, int(left // 3600))} ساعت دیگه" if left > 0 else "تموم شده")
    if o.get("discount"):
        bits.append(f"{o['discount']}٪ تخفیف نمایشی")
    if o.get("art"):
        bits.append("عکس: " + _ISH_OFFER_ART_LABELS.get(o["art"], o["art"]))
    return " · ".join(bits)


def _ish_offer_markup(draft: dict):
    """The «پیشنهاد ویژه» settings of the pack in the builder: on/off, how long, the «-N%»
    badge (shown with a crossed-out «was» price) and the picture of the popup."""
    o = draft.setdefault("offer", {"on": False, "ends": None, "discount": 0, "art": ""})
    text = "\n\n".join([
        "⭐ <b>پیشنهاد ویژه</b>",
        "پیشنهاد ویژه توی مینی‌اپ دیده می‌شه: روزی یه بار وسط صفحه، یه حباب با تایمر روی صفحه‌ی خانه و بالای فروشگاه — "
        "تا وقتی زمانش تموم بشه یا بازیکن به سقف خریدش برسه.",
        f"وضعیت: <b>{_ish_offer_status(draft)}</b>",
        "<i>بعد از تغییر، «ذخیره» رو توی صفحه‌ی آیتم بزن.</i>",
    ])
    rows = [[btn("🟢 روشن" if not o.get("on") else "⚪️ خاموش کن", style=CONFIRM if not o.get("on") else NAV, callback_data="ish:offon")],
            [btn(f"{h // 24} روز" if h >= 24 and h % 24 == 0 else f"{h} ساعت", style=ADMIN, callback_data=f"ish:offh:{h}") for h in _ISH_OFFER_HOURS[:3]],
            [btn(f"{h // 24} روز" if h >= 24 and h % 24 == 0 else f"{h} ساعت", style=ADMIN, callback_data=f"ish:offh:{h}") for h in _ISH_OFFER_HOURS[3:]],
            [btn(("✓ " if o.get("discount") == d else "") + (f"-{d}٪" if d else "بدون تخفیف"), style=ADMIN, callback_data=f"ish:offd:{d}") for d in _ISH_OFFER_DISCOUNTS[:3]],
            [btn(("✓ " if o.get("discount") == d else "") + f"-{d}٪", style=ADMIN, callback_data=f"ish:offd:{d}") for d in _ISH_OFFER_DISCOUNTS[3:]]]
    arts = list(_ISH_OFFER_ART_LABELS.items())
    for i in range(0, len(arts), 2):
        rows.append([btn(("✓ " if o.get("art") == k else "🖼 ") + label, style=ADMIN, callback_data=f"ish:offa:{k}") for k, label in arts[i:i + 2]])
    rows.append([back_btn("ish:home", "بازگشت به آیتم")])
    return text, InlineKeyboardMarkup(rows)


async def _ish_show_home(update, context, *, edit=True):
    text, kb = _ish_home_markup(_ish_draft(context))
    q = update.callback_query
    if edit and q is not None:
        await safe_edit_message_text(q, text, parse_mode="HTML", reply_markup=kb)
    else:
        target = q.message if q else update.effective_message
        await target.reply_text(text, parse_mode="HTML", reply_markup=kb)


def _ish_name_options(pending: dict) -> list[str]:
    """Existing in-game names the owner can PICK for this pending creature/equipment,
    instead of typing a free-form one: real species names for a creature (scoped to
    the chosen element, or all of them for a random-element pick), and the real
    equipment templates for the chosen slot."""
    if pending.get("type") == "creature":
        element = pending.get("element")
        if element:
            return list(constants.SPECIES_NAMES.get(element, []))
        return list(constants.SPECIES.keys())
    if pending.get("type") == "equipment":
        return list(constants.EQUIPMENT_TEMPLATES.get(pending.get("slot"), []))
    return []


async def _ish_ask_name(query, context, pending: dict) -> None:
    """Offer a name for a creature/equipment component: pick one from the existing
    in-game names, type a fully custom one, or add it with the default random name."""
    options = _ish_name_options(pending)
    # stash the option list so the picker callback can reference a name by index
    # (names are Persian and can't be safely packed into callback_data directly)
    context.user_data["ish_name_options"] = options
    rows = [[btn(f"🏷 {nm}", style=ADMIN, callback_data=f"ish:pname:{i}")] for i, nm in enumerate(options)]
    rows.append([btn(f"{get_emoji('edit')} اسم دلخواه", style=NAV, callback_data="ish:name")])
    rows.append([btn("🎲 اسم تصادفی", style=CONFIRM, callback_data="ish:noname")])
    await safe_edit_message_text(
        query,
        "🏷 <b>اسم رو انتخاب کن</b>\n\nیکی از اسم‌های موجود رو بزن، یا اسم دلخواه بده، "
        "یا بدون اسم اضافه‌اش کن:",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )


async def itemshop_builder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from game import constants

    parts = query.data.split(":")
    verb = parts[1]
    draft = _ish_draft(context)

    if verb in ("new", "home"):
        if verb == "new":
            context.user_data[_ISH_DRAFT] = {"title": None, "emoji": f"{get_emoji('gift')}",
                                             "price_coins": 0, "price_diamonds": 0, "contents": [], "max_per_user": 0}
        await query.answer()
        await _ish_show_home(update, context)
        return
    if verb == "discard":
        target = draft.get("target")
        target_user_id = draft.get("target_user_id")
        context.user_data.pop(_ISH_DRAFT, None)
        await query.answer("پیش‌نویس پاک شد.")
        if target == "user" and target_user_id is not None:
            try:
                data = await run_db(user_info, str(target_user_id))
                await safe_edit_message_text(
                    query, _user_info_text(data), parse_mode="HTML",
                    reply_markup=_user_manage_keyboard(data["user"].id, data["user"].is_banned),
                )
            except GameError:
                await itemshop_manage_panel(update, context)
        elif target == "daily":
            await dailyshop_panel(update, context)
        else:
            await itemshop_manage_panel(update, context)
        return
    if verb == "rmlast":
        if draft["contents"]:
            draft["contents"].pop()
        await query.answer("حذف شد.")
        await _ish_show_home(update, context)
        return
    if verb == "title":
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "ish_title"}
        await query.answer()
        await query.message.reply_text(f"{get_emoji('edit')} عنوان آیتم رو بفرست (می‌تونه با ایموجی شروع شه):", parse_mode="HTML")
        return
    if verb == "price":
        cur = []
        if draft["price_coins"]:
            cur.append(f"{draft['price_coins']:,} طلا")
        if draft["price_diamonds"]:
            cur.append(f"{draft['price_diamonds']} 💎")
        if draft.get("price_toman"):
            cur.append(f"{draft['price_toman']:,} تومان")
        cur_txt = " + ".join(cur) or "— (تنظیم نشده)"
        rows = [
            [btn(f"{get_emoji('diamond')} قیمت جم", style=ADMIN, callback_data="ish:pd"),
             btn(f"{get_emoji('coin')} قیمت طلا", style=ADMIN, callback_data="ish:pc")],
        ]
        if draft.get("target") is None:   # the daily shop and gifts take no real money
            rows.append([btn("💵 قیمت تومانی", style=ADMIN, callback_data="ish:pt")])
        if draft["price_coins"] or draft["price_diamonds"] or draft.get("price_toman"):
            rows.append([btn("🧹 پاک‌کردن قیمت", style=DANGER, callback_data="ish:pclr")])
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:home")])
        await query.answer()
        await safe_edit_message_text(
            query, f"💰 <b>قیمت‌گذاری</b>\nقیمت فعلی: <b>{cur_txt}</b>\n\nکدوم ارز رو تنظیم کنم؟\n"
                   "<i>قیمت تومانی یعنی خرید با کارت‌به‌کارت و رسید (مثل بقیه‌ی خریدهای پولی)؛ "
                   "با گذاشتنش قیمت طلا و جم صفر می‌شه و برعکس.</i>",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
        )
        return
    if verb == "pt":
        rows = [[btn(f"{v:,} تومان", style=ADMIN, callback_data=f"ish:ptv:{v}")] for v in _ISH_PRICE_TOMAN]
        rows.append([btn("🔢 مبلغ دلخواه", style=NAV, callback_data="ish:ptx")])
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:price")])
        await query.answer()
        await safe_edit_message_text(query, "💵 قیمت تومانی رو انتخاب کن:", parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "ptv":
        draft["price_toman"] = int(parts[2])
        draft["price_coins"] = draft["price_diamonds"] = 0
        await query.answer("قیمت تومانی تنظیم شد.")
        await _ish_show_home(update, context)
        return
    if verb == "ptx":
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "ish_price_one", "field": "price_toman"}
        await query.answer()
        await query.message.reply_text("🔢 مبلغ رو به تومان بفرست (مثلاً 99000):")
        return
    if verb in ("pd", "pc"):
        is_dia = verb == "pd"
        presets = _ISH_PRICE_DIAMONDS if is_dia else _ISH_PRICE_COINS
        label = f"{get_emoji('diamond')} جم" if is_dia else f"{get_emoji('coin')} طلا"
        rows = [[btn(f"{v:,}", style=ADMIN, callback_data=f"ish:{'pdv' if is_dia else 'pcv'}:{v}")]
                for v in presets]
        rows.append([btn("🔢 مقدار دلخواه", style=NAV, callback_data=f"ish:{'pdx' if is_dia else 'pcx'}")])
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:price")])
        await query.answer()
        await safe_edit_message_text(query, f"قیمت به {label} رو انتخاب کن:", parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "pdv":
        draft["price_diamonds"] = int(parts[2])
        draft["price_toman"] = 0
        await query.answer("قیمت جم تنظیم شد.")
        await _ish_show_home(update, context)
        return
    if verb == "pcv":
        draft["price_coins"] = int(parts[2])
        draft["price_toman"] = 0
        await query.answer("قیمت طلا تنظیم شد.")
        await _ish_show_home(update, context)
        return
    if verb in ("pdx", "pcx"):
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "ish_price_one",
                                                 "field": "price_diamonds" if verb == "pdx" else "price_coins"}
        await query.answer()
        await query.message.reply_text("🔢 مقدار قیمت رو به عدد بفرست:")
        return
    if verb == "pclr":
        draft["price_coins"] = 0
        draft["price_diamonds"] = 0
        draft["price_toman"] = 0
        await query.answer("قیمت پاک شد.")
        await _ish_show_home(update, context)
        return
    if verb == "addc":
        kinds = ["coins", "diamonds", "dna", "speedup", "creature", "equipment", "chest",
                 "dungeon_keys", "shadow_cores", "cosmic_fragments", "metal_dust", "star_shards"]
        if draft.get("target") != "daily":   # VIP days only in packs and gifts
            kinds.append("vip")
        rows = [[btn(_ISH_CTYPE_LABELS[k], style=ADMIN, callback_data=f"ish:ct:{k}") for k in kinds[i:i + 2]]
                for i in range(0, len(kinds), 2)]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:home")])
        await query.answer()
        await safe_edit_message_text(query, "➕ <b>نوع محتوا رو انتخاب کن:</b>", parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "ct":
        kind = parts[2]
        if kind in _ISH_PRESETS:
            rows = [[btn(f"{v:,}", style=ADMIN, callback_data=f"ish:amt:{kind}:{v}")]
                    for v in _ISH_PRESETS[kind]]
            rows.append([btn("🔢 مقدار دلخواه", style=NAV, callback_data=f"ish:amtx:{kind}")])
            rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:addc")])
            await query.answer()
            await safe_edit_message_text(query, f"مقدار «{_ISH_CTYPE_LABELS[kind]}» رو انتخاب کن:",
                                         parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
            return
        if kind == "speedup":
            rows = [[btn(f"{m} دقیقه", style=ADMIN, callback_data=f"ish:sp:{m}")]
                    for m in constants.SPEEDUP_MINUTES]
            rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:addc")])
            await query.answer()
            await safe_edit_message_text(query, "⏱ مدت کارت سرعت رو انتخاب کن:", parse_mode="HTML",
                                         reply_markup=InlineKeyboardMarkup(rows))
            return
        if kind == "creature":
            rows = [[btn(constants.RARITY_LABELS[r], style=ADMIN, callback_data=f"ish:cr:{r}")]
                    for r in constants.RARITY_ORDER]
            rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:addc")])
            await query.answer()
            await safe_edit_message_text(query, "🐉 نایابیِ هیولا رو انتخاب کن:", parse_mode="HTML",
                                         reply_markup=InlineKeyboardMarkup(rows))
            return
        if kind == "chest":
            from game.arena_chests import ARENA_CHEST_TIERS

            rows = [[btn(f"{t['emoji']} {t['name']}", style=ADMIN, callback_data=f"ish:ch:{k}")] for k, t in ARENA_CHEST_TIERS.items()]
            rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:addc")])
            await query.answer()
            await safe_edit_message_text(query, "📦 نوع جعبه رو انتخاب کن (بازیکن خودش بازش می‌کنه):", parse_mode="HTML",
                                         reply_markup=InlineKeyboardMarkup(rows))
            return
        if kind == "vip":
            from game.subscription import SUBSCRIPTION_TIERS

            rows = [[btn(f"{t['badge']} {t['name']}", style=ADMIN, callback_data=f"ish:vp:{k}")] for k, t in SUBSCRIPTION_TIERS.items()]
            rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:addc")])
            await query.answer()
            await safe_edit_message_text(query, "👑 کدوم اشتراک؟", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
            return
        if kind == "equipment":
            rows = [[btn(constants.EQUIPMENT_SLOT_LABELS[s], style=ADMIN, callback_data=f"ish:eq:{s}")]
                    for s in constants.EQUIPMENT_SLOTS]
            rows.append([btn("🎲 اسلات تصادفی", style=CONFIRM, callback_data="ish:eq:rand")])
            rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:addc")])
            await query.answer()
            await safe_edit_message_text(query, f"{get_emoji('atk')} اسلات تجهیزات رو انتخاب کن (یا تصادفی):", parse_mode="HTML",
                                         reply_markup=InlineKeyboardMarkup(rows))
            return
    if verb == "amt":
        kind, amount = parts[2], int(parts[3])
        draft["contents"].append({"type": kind, "amount": amount})
        await query.answer("اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "amtx":
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "ish_amount", "kind": parts[2]}
        await query.answer()
        await query.message.reply_text(f"🔢 مقدار «{_ISH_CTYPE_LABELS[parts[2]]}» رو به عدد بفرست:")
        return
    if verb == "sp":
        minutes = int(parts[2])
        rows = [[btn(f"×{c}", style=ADMIN, callback_data=f"ish:spc:{minutes}:{c}")] for c in (1, 2, 3, 5, 10)]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:ct:speedup")])
        await query.answer()
        await safe_edit_message_text(query, f"تعداد کارت {minutes}دقیقه‌ای:", parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "ch":
        rows = [[btn(f"×{c}", style=ADMIN, callback_data=f"ish:chc:{parts[2]}:{c}") for c in (1, 2, 3, 5)]]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:ct:chest")])
        await query.answer()
        await safe_edit_message_text(query, "📦 چندتا؟", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "chc":
        draft["contents"].append({"type": "chest", "tier": parts[2], "count": int(parts[3])})
        await query.answer("اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "vp":
        rows = [[btn(f"{d} روز", style=ADMIN, callback_data=f"ish:vpd:{parts[2]}:{d}") for d in _ISH_VIP_DAYS]]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:ct:vip")])
        await query.answer()
        await safe_edit_message_text(query, "👑 چند روز؟", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "vpd":
        draft["contents"].append({"type": "vip", "tier": parts[2], "days": int(parts[3])})
        await query.answer("اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "spc":
        draft["contents"].append({"type": "speedup", "minutes": int(parts[2]), "count": int(parts[3])})
        await query.answer("اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "cr":
        rarity = parts[2]
        rows = [[btn(constants.ELEMENT_WORDS[e], style=ADMIN, callback_data=f"ish:cre:{rarity}:{e}")]
                for e in constants.ELEMENTS]
        rows.append([btn("🎲 عنصر تصادفی", style=NAV, callback_data=f"ish:cre:{rarity}:rand")])
        # one-tap: a completely random kaiju of THIS rarity (random element + random species)
        rows.append([btn(f"🎲 کاملاً شانسی ({constants.RARITY_LABELS[rarity]})", style=CONFIRM,
                         callback_data=f"ish:crand:{rarity}")])
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:ct:creature")])
        await query.answer()
        await safe_edit_message_text(query, "🐉 عنصرِ هیولا (یا کاملاً شانسی):", parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "crand":  # add a fully-random creature of the chosen rarity (no element/name)
        draft["contents"].append({"type": "creature", "rarity": parts[2], "element": None})
        await query.answer("هیولای شانسی اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "cre":
        rarity, element = parts[2], parts[3]
        pending = {"type": "creature", "rarity": rarity,
                   "element": None if element == "rand" else element}
        context.user_data["ish_pending"] = pending
        await query.answer()
        await _ish_ask_name(query, context, pending)
        return
    if verb == "eq":
        slot = parts[2]
        if slot == "rand":  # resolve a concrete random slot now, so the item is real
            import random as _random

            slot = _random.choice(constants.EQUIPMENT_SLOTS)
        rows = [[btn(constants.RARITY_LABELS[r], style=ADMIN, callback_data=f"ish:eqr:{slot}:{r}")]
                for r in constants.RARITY_ORDER]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="ish:ct:equipment")])
        await query.answer()
        slot_txt = constants.EQUIPMENT_SLOT_LABELS[slot]
        await safe_edit_message_text(query, f"⚔️ نایابیِ تجهیزات ({slot_txt}):", parse_mode="HTML",
                                     reply_markup=InlineKeyboardMarkup(rows))
        return
    if verb == "eqr":
        pending = {"type": "equipment", "slot": parts[2], "rarity": parts[3]}
        context.user_data["ish_pending"] = pending
        await query.answer()
        await _ish_ask_name(query, context, pending)
        return
    if verb == "noname":  # add the pending creature/equipment without a custom name
        pending = context.user_data.pop("ish_pending", None)
        context.user_data.pop("ish_name_options", None)
        if pending:
            draft["contents"].append(pending)
        await query.answer("اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "pname":  # pick one of the existing in-game names for the pending item
        pending = context.user_data.pop("ish_pending", None)
        options = context.user_data.pop("ish_name_options", [])
        idx = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else -1
        if pending and 0 <= idx < len(options):
            pending["name"] = options[idx]
            draft["contents"].append(pending)
            await query.answer(f"«{options[idx]}» اضافه شد.")
        else:
            if pending:
                draft["contents"].append(pending)
            await query.answer("اضافه شد.")
        await _ish_show_home(update, context)
        return
    if verb == "name":  # ask for a custom name for the pending component
        if context.user_data.get("ish_pending"):
            context.user_data[AWAITING_ADMIN_KEY] = {"action": "ish_cname"}
            await query.answer()
            await query.message.reply_text(f"{get_emoji('edit')} اسم دلخواه برای این هیولا/تجهیزات رو بفرست:", parse_mode="HTML")
        else:
            await query.answer()
        return
    if verb in ("offer", "offon", "offh", "offd", "offa"):
        import datetime

        o = draft.setdefault("offer", {"on": False, "ends": None, "discount": 0, "art": ""})
        if verb == "offon":
            o["on"] = not o.get("on")
            if o["on"] and not o.get("ends"):   # a fresh offer runs 24 h unless another length is picked
                o["ends"] = datetime.datetime.now(datetime.timezone.utc).timestamp() + 24 * 3600
        elif verb == "offh" and len(parts) > 2 and parts[2].isdigit():
            o["ends"] = datetime.datetime.now(datetime.timezone.utc).timestamp() + int(parts[2]) * 3600
            o["on"] = True
        elif verb == "offd" and len(parts) > 2 and parts[2].isdigit():
            o["discount"] = max(0, min(90, int(parts[2])))
        elif verb == "offa" and len(parts) > 2:
            o["art"] = parts[2] if parts[2] in _ISH_OFFER_ART_LABELS else ""
        await query.answer()
        text, kb = _ish_offer_markup(draft)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)
        return
    if verb == "limit":
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "ish_limit"}
        await query.answer()
        await query.message.reply_text(
            "🔢 هر نفر چند بار بتونه این آیتم رو بخره؟ عدد بفرست (<code>0</code> = نامحدود، <code>1</code> = فقط یک‌بار).",
            parse_mode="HTML",
        )
        return
    if verb == "save":
        from game import itemshop

        # direct GIFT to one user — no price required, granted immediately + DM the user
        if draft.get("target") == "user":
            if not (draft.get("title") and draft["contents"]):
                await query.answer("عنوان و حداقل یه محتوا لازمه.", show_alert=True)
                return
            target_id = draft.get("target_user_id")

            def _give():
                from game.moderation import find_user_or_raise

                u = find_user_or_raise(str(target_id))
                notes = itemshop.grant_contents(u, draft["contents"])
                u.refresh_from_db()
                return u, notes

            try:
                user, notes = await run_db(_give)
            except GameError as exc:
                await query.answer(alert_text(exc), show_alert=True)
                return
            context.user_data.pop(_ISH_DRAFT, None)
            # nice DM to the recipient
            bal_lines = _balance_lines_for(user, ["coins", "dna", "diamonds"])
            dmed = await _notify_recipient(context, user, notes, bal_lines)
            await query.answer("🎁 داده شد!")
            confirm = _admin_op_confirm(
                user, f"آیتم داده شد ({' + '.join(notes)})",
                _balance_lines_for(user, ["coins", "dna", "diamonds"]),
            )
            if not dmed:
                confirm += f"\n\n<i>{get_emoji('warning')} پیام به کاربر نرسید (بات رو استارت نزده یا بلاک کرده).</i>"
            await safe_edit_message_text(
                query, confirm, parse_mode="HTML",
                reply_markup=_user_manage_keyboard(user.id, user.is_banned),
            )
            return

        if not (draft.get("title") and (draft["price_coins"] or draft["price_diamonds"] or draft.get("price_toman")) and draft["contents"]):
            await query.answer("عنوان، قیمت و حداقل یه محتوا لازمه.", show_alert=True)
            return
        # the SAME builder feeds two destinations: the special-items shop (ShopItem)
        # and the daily-shop catalog (DailyShopItem), decided by draft["target"].
        if draft.get("target") == "daily":
            from game import shop

            cost, currency = ((draft["price_diamonds"], "diamonds") if draft["price_diamonds"]
                              else (draft["price_coins"], "coins"))
            item = await run_db(shop.add_catalog_item, draft["title"], draft.get("emoji", f"{get_emoji('gift')}"),
                                draft["contents"], cost, currency)
            context.user_data.pop(_ISH_DRAFT, None)
            await query.answer("✅ به شاپ روزانه اضافه شد!")
            await safe_edit_message_text(
                query,
                f"✅ <b>آیتم به کاتالوگ شاپ روزانه اضافه شد:</b> {item.emoji} {item.title}\n"
                "حالا توی «تنظیم امروز/فردا/پس‌فردا» می‌تونی زمان‌بندی و فعالش کنی.",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[back_btn("admin_menu:dailyshop", "بازگشت به شاپ روزانه")]]),
            )
            return
        edit_id = draft.get("edit_id")
        if edit_id:
            item = await run_db(itemshop.update_item_from_draft, edit_id, draft)
            verb_txt = "ویرایش شد"
        else:
            item = await run_db(itemshop.create_item_from_draft, draft)
            verb_txt = "ساخته شد"
        context.user_data.pop(_ISH_DRAFT, None)
        await query.answer("✅ ثبت شد!")
        await safe_edit_message_text(
            query,
            f"✅ <b>آیتم {verb_txt}:</b> {item.emoji} {item.title}\n"
            f"حالا توی «{get_emoji('shop_item')} آیتم‌های ویژه»ی فروشگاه دیده می‌شه.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[back_btn("admin_menu:itemshop", "بازگشت به مدیریت فروشگاه")]]),
        )
        return
    await query.answer()


def _itemshop_load_draft_sync(item_id: int) -> dict:
    from bio_lab.models import ShopItem
    from game import itemshop

    item = ShopItem.objects.filter(id=item_id).first()
    if item is None:
        raise GameError("این آیتم دیگه وجود نداره.")
    return itemshop.item_to_draft(item)


async def itemshop_edit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«ویرایش» — load an existing item into the button builder for editing, then save."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    try:
        draft = await run_db(_itemshop_load_draft_sync, int(query.data.split(":")[1]))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    context.user_data[_ISH_DRAFT] = draft
    await query.answer("✏️ حالت ویرایش")
    await _ish_show_home(update, context)


async def itemshop_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from game import itemshop

    try:
        await run_db(itemshop.toggle_item, int(query.data.split(":")[1]))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("انجام شد.")
    await itemshop_manage_panel(update, context)


async def itemshop_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from game import itemshop

    verb, item_id = query.data.split(":")
    if verb == "sitem_del":   # ask first: a deleted item is gone
        await query.answer()
        await safe_edit_message_text(
            query, f"{get_emoji('delete')} <b>حذف آیتم</b>\nمطمئنی؟ این کار برگشت‌ناپذیره.", parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("🗑 بله، حذف کن", style=DANGER, callback_data=f"sitem_delok:{item_id}")],
                [back_btn("admin_menu:itemshop", "انصراف")],
            ]),
        )
        return
    await run_db(itemshop.delete_item, int(item_id))
    await query.answer("حذف شد.")
    await itemshop_manage_panel(update, context)


async def autobackup_custom_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "backup_interval"}
    await query.answer()
    await query.message.reply_text(
        "⏱ بازه‌ی بکاپ خودکار رو به <b>ساعت</b> بفرست (مثلاً <code>8</code>). "
        "<code>0</code> یعنی خاموش.",
        parse_mode="HTML",
    )


async def autobackup_dest_here_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    await run_db(botconfig.set_backup_chat_id, None)
    await query.answer("مقصد شد پیوی مالک.")
    await autobackup_panel(update, context)


async def autobackup_dest_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "backup_dest"}
    await query.answer()
    await query.message.reply_text(
        "📍 <b>chat id</b> مقصد بکاپ رو بفرست (مثلاً <code>-1001234567890</code> برای یه گروه/کانال). "
        "بات باید اونجا عضو/ادمین باشه تا بتونه فایل بفرسته.\n"
        "<i>برای برگردوندن به پیوی مالک، عدد <code>0</code> بفرست.</i>",
        parse_mode="HTML",
    )


async def autobackup_now_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    await query.answer("در حال ساخت بکاپ…")
    from bot.handlers.notify import make_backup

    try:
        from game import ops_hub

        meta = await make_backup("manual")
        caption = "💾 بکاپ دستی دیتابیس"
        with open(meta["path"], "rb") as fh:
            sent = await ops_hub.send_document(
                context.bot, "backup", fh, filename=meta["name"], caption=caption,
            )
        if not sent:
            dest = await run_db(botconfig.get_backup_chat_id) or OWNER_TELEGRAM_ID
            with open(meta["path"], "rb") as fh:
                await context.bot.send_document(
                    chat_id=dest, document=fh, filename=meta["name"], caption=caption,
                )
        await query.message.reply_text(f"{get_emoji('confirm')} بکاپ ساخته و به مقصد فرستاده شد.", parse_mode="HTML")
    except (TelegramError, OSError) as exc:
        await query.message.reply_text(f"⚠️ نشد بکاپ رو بفرستم: {exc}")


async def autobackup_restore_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    context.user_data[AWAITING_RESTORE_KEY] = True
    await query.answer()
    await query.message.reply_text(
        "♻️ <b>بازیابی دیتابیس از فایل</b>\n\n"
        "فایل بکاپ (<code>.json.gz</code>) رو همینجا بفرست.\n"
        f"<b>{get_emoji('warning')} هشدار:</b> بازیابی کل دیتای فعلی بازی رو با محتوای فایل <b>جایگزین</b> می‌کنه "
        "و برگشت‌پذیر نیست. قبلش یه «📤 بکاپ همین حالا» بگیر.\n\n"
        "<i>برای انصراف، هر پیام دیگه‌ای بفرست.</i>",
        parse_mode="HTML",
    )


_ADMIN_MENU_ACTIONS = {}  # populated at the bottom of the module, after every command is defined


async def admin_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    await query.answer()
    action = query.data.split(":", 1)[1]
    handler = _ADMIN_MENU_ACTIONS.get(action)
    if handler is not None:
        await handler(update, context)


async def report_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers import admin_stats

    await admin_stats.report_cmd(update, context)


# ── purchase (sales) report ───────────────────────────────────────────────────

_JALALI_MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)
# python's date.weekday(): Mon=0 … Sun=6 → Persian weekday name
_PERSIAN_WEEKDAYS = {5: "شنبه", 6: "یکشنبه", 0: "دوشنبه", 1: "سه‌شنبه", 2: "چهارشنبه", 3: "پنجشنبه", 4: "جمعه"}


def _to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Gregorian → Jalali (canonical integer algorithm, no external dependency)."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
            - 80 + gd + g_d_m[gm - 1])
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def _jalali_label(d) -> str:
    """A friendly Persian date label like «شنبه ۲۴ شهریور ۱۴۰۳» (Latin digits)."""
    jy, jm, jd = _to_jalali(d.year, d.month, d.day)
    weekday = _PERSIAN_WEEKDAYS.get(d.weekday(), "")
    return f"{weekday} {jd} {_JALALI_MONTHS[jm - 1]} {jy}"


_BUY_REPORT_MAX_ROWS = 40  # cap listed lines so a busy day can't blow the 4096 char cap


def _buy_report_text_kb(offset: int):
    """(text, InlineKeyboardMarkup) for the sales report `offset` days before today.
    Runs the DB read itself (sync) — call via run_db."""
    import datetime

    from game import purchase

    offset = max(0, int(offset))
    day = timezone.localdate() - datetime.timedelta(days=offset)
    rep = purchase.daily_purchase_report(day)

    when = "امروز" if offset == 0 else ("دیروز" if offset == 1 else f"{offset} روز پیش")
    lines = [
        f"🧾 <b>گزارش خرید</b> — {_jalali_label(day)}",
        f"<i>{day.isoformat()} · {when}</i>",
        "",
    ]
    if rep["count"] == 0:
        lines.append("این روز هیچ خرید تأییدشده‌ای ثبت نشده.")
    else:
        lines.append(f"{get_emoji('coin')} مجموع فروش: <b>{rep['total_toman']:,}</b> تومان")
        lines.append(f"🧾 تعداد خرید تأییدشده: <b>{rep['count']}</b>")
        # subscription tally
        from game.subscription import SUBSCRIPTION_TIERS
        sub_parts = []
        for tier, cnt in rep["sub_counts"].items():
            cfg = SUBSCRIPTION_TIERS.get(tier)
            badge = cfg["badge"] if cfg else f"{get_emoji('star')}"
            name = cfg["name"] if cfg else tier
            sub_parts.append(f"{badge} {name} ×{cnt}")
        if sub_parts:
            lines.append("اشتراک‌ها: " + " · ".join(sub_parts))
        # resource totals
        rt = rep["res_totals"]
        res_parts = []
        if rt["coins"]:
            res_parts.append(f"🪙 {rt['coins']:,} طلا")
        if rt["dna"]:
            res_parts.append(f"🧬 {rt['dna']:,} دی‌ان‌ای")
        if rt["diamonds"]:
            res_parts.append(f"💎 {rt['diamonds']:,} الماس")
        if res_parts:
            lines.append("منابع فروخته‌شده: " + " · ".join(res_parts))
        lines.append("\n<b>ریز خریدها:</b>")
        rows = rep["rows"]
        for r in rows[:_BUY_REPORT_MAX_ROWS]:
            lines.append(
                f"• <code>{r['time']}</code> — {r['name']}: {r['summary']} — "
                f"<b>{r['price']:,}</b> ت"
            )
        if len(rows) > _BUY_REPORT_MAX_ROWS:
            lines.append(f"<i>… و {len(rows) - _BUY_REPORT_MAX_ROWS} مورد دیگر</i>")

    nav = [btn("🔙 روز قبل", style=NAV, callback_data=f"buy_report:{offset + 1}")]
    if offset > 0:
        nav.append(btn("روز بعد 🔜", style=NAV, callback_data=f"buy_report:{offset - 1}"))
    keyboard_rows = [nav]
    if offset > 0:
        keyboard_rows.append([btn("📅 برو به امروز", style=PRIMARY, callback_data="buy_report:0")])
    keyboard_rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return "\n".join(lines), InlineKeyboardMarkup(keyboard_rows)


async def buy_report_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Entry from the admin panel — opens today's sales report as a fresh message."""
    if not _is_admin(update):
        return
    text, keyboard = await run_db(_buy_report_text_kb, 0)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def buy_report_nav_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Calendar navigation — edits the report in place to the requested day offset."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    await query.answer()
    try:
        offset = int(query.data.split(":", 1)[1])
    except (ValueError, IndexError):
        offset = 0
    text, keyboard = await run_db(_buy_report_text_kb, offset)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _all_user_ids_sync() -> list[int]:
    return list(User.objects.values_list("id", flat=True))


async def _broadcast_one(send) -> str:
    """Deliver one broadcast copy. `send` is a zero-arg coroutine factory. Returns
    'sent' | 'blocked' | 'failed'. A flood-wait (429) is waited out and retried — it
    used to be counted as «ربات را بلاک کرده‌اند» and the user silently skipped."""
    from telegram.error import Forbidden, RetryAfter

    for _attempt in range(3):
        try:
            await send()
            return "sent"
        except RetryAfter as exc:
            wait = exc.retry_after
            wait = wait.total_seconds() if hasattr(wait, "total_seconds") else float(wait)
            await asyncio.sleep(min(60.0, wait) + 1)
        except Forbidden:
            return "blocked"
        except TelegramError:
            return "failed"
    return "failed"


def _broadcast_summary(counts: dict) -> str:
    summary = f"✅ پیام همگانی به <b>{counts['sent']:,}</b> کاربر ارسال شد."
    if counts["blocked"]:
        summary += f"\n🚫 <b>{counts['blocked']:,}</b> کاربر ربات را بلاک کرده‌اند."
    if counts["failed"]:
        summary += f"\n❌ به <b>{counts['failed']:,}</b> کاربر نرسید (حساب حذف‌شده یا خطای ارسال)."
    return summary


async def _broadcast_report_to_ops(bot, counts: dict) -> None:
    from game import ops_hub

    await ops_hub.send_text(
        bot, "notify", "📢 <b>گزارش ارسال همگانی</b>\n" + _broadcast_summary(counts),
    )


async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    message = update.effective_message
    if not message:
        return

    user_ids = await run_db(_all_user_ids_sync)

    if message.reply_to_message:
        target_msg = message.reply_to_message
        status_msg = await message.reply_text(f"⏳ در حال ارسال همگانی پیام به <code>{len(user_ids)}</code> کاربر...", parse_mode="HTML")
        counts = {"sent": 0, "blocked": 0, "failed": 0}
        for user_id in user_ids:
            counts[await _broadcast_one(lambda uid=user_id: context.bot.copy_message(
                chat_id=uid, from_chat_id=target_msg.chat_id, message_id=target_msg.message_id,
            ))] += 1
            await asyncio.sleep(BROADCAST_DELAY_SECONDS)
        summary = _broadcast_summary(counts)
        await status_msg.edit_text(summary, parse_mode="HTML")
        await _broadcast_report_to_ops(context.bot, counts)
        return

    if not context.args:
        await message.reply_text(
            "📢 <b>راهنمای ارسال همگانی:</b>\n\n"
            "۱. می‌توانید به هر پیامی (شامل عکس، متن، ویدیو یا ایموجی‌های پرمیوم) ریپلای بزنید و دستور <code>/broadcast</code> را ارسال کنید.\n"
            "۲. یا متن پیام را مستقیماً جلوی دستور بنویسید:\n"
            "<code>/broadcast متن پیام</code>",
            parse_mode="HTML",
        )
        return

    from game.emoji import premiumize_html
    text_html = message.text_html or message.text or ""
    parts = text_html.split(maxsplit=1)
    broadcast_text = parts[1] if len(parts) > 1 else " ".join(context.args)
    broadcast_text = premiumize_html(broadcast_text)

    status_msg = await message.reply_text(f"⏳ در حال ارسال همگانی به <code>{len(user_ids)}</code> کاربر...", parse_mode="HTML")
    counts = {"sent": 0, "blocked": 0, "failed": 0}
    for user_id in user_ids:
        counts[await _broadcast_one(lambda uid=user_id: context.bot.send_message(
            chat_id=uid, text=broadcast_text, parse_mode="HTML",
        ))] += 1
        await asyncio.sleep(BROADCAST_DELAY_SECONDS)
    await status_msg.edit_text(_broadcast_summary(counts), parse_mode="HTML")
    await _broadcast_report_to_ops(context.bot, counts)


def _user_info_text(data: dict) -> str:
    user = data["user"]
    alliance_name = html.escape(data["alliance_name"]) if data.get("alliance_name") else "ندارد"
    banned_txt = "🔴 مسدود" if user.is_banned else f"{get_emoji('poison')} فعال"
    joined_txt = timezone.localtime(user.created_at).strftime("%Y-%m-%d")
    creatures = data.get("creatures", [])
    creature_count = int(data.get("creature_count") or len(creatures))
    active_c = next((c for c in creatures if c.is_active), None)
    active_txt = (
        f"<code>#{active_c.id}</code> {html.escape(active_c.name)} Lv{active_c.level} "
        f"({constants.RARITY_LABELS.get(active_c.rarity, active_c.rarity)})"
        if active_c
        else "ندارد"
    )

    gains = data.get("gains", {})
    from game.daily import today_str
    from game.energy import get_max_energy, sync_energy

    t_day = today_str()
    today_b = gains.get("per_day", {}).get(t_day, {})
    c_today = today_b.get("coins", 0)
    dna_today = today_b.get("dna", 0)
    dia_today = today_b.get("diamonds", 0)
    # prefer values computed inside run_db(user_info); fall back safely for old callers
    energy = data.get("energy")
    max_energy = data.get("max_energy")
    if energy is None or max_energy is None:
        try:
            energy = sync_energy(user) if energy is None else energy
            max_energy = get_max_energy(user) if max_energy is None else max_energy
        except Exception:  # noqa: BLE001 — never blank the admin card
            energy = getattr(user, "energy", 0) if energy is None else energy
            max_energy = energy if max_energy is None else max_energy

    lines = [
        f"{get_emoji('profile')} <b>{display_name(user)}</b>  (<code>{user.id}</code>)",
        f"{get_emoji('coin')} {user.coins:,}   {get_emoji('dna')} {user.dna_fragments:,}   "
        f"{get_emoji('diamond')} {user.diamonds:,}   {get_emoji('energy')} {energy}/{max_energy}",
        f"{get_emoji('wallet')} کیف پول: <code>{user.store_credit_toman:,}</code> تومان",
        f"🔥 استریک: <b>{user.login_streak}</b> روز   {get_emoji('alliance')} اتحاد: <b>{alliance_name}</b>",
        # don't wrap get_emoji() inside <b> — nested <tg-emoji> has made Telegram drop the reply
        f"🚫 وضعیت: {banned_txt}   📅 عضویت: <code>{joined_txt}</code>",
        f"{get_emoji('creature')} کایجوی فعال: {active_txt} (مجموع موجودات: <b>{creature_count}</b>)",
        *([data["origin"]] if data.get("origin") else []),
        "",
        f"📊 <b>دریافتی امروز ({t_day}):</b>",
        f"  🪙 {c_today:,} طلا  ·  🧬 {dna_today:,} دی‌ان‌ای  ·  💎 {dia_today:,} الماس",
        "",
        "<i>برای گزارش کامل منابع دریافتی یا مدیریت کایجوها، از دکمه‌های زیر استفاده کنید:</i>",
    ]
    return "\n".join(lines)


def _user_manage_keyboard(target_id: int, is_banned: bool) -> InlineKeyboardMarkup:
    ban_button = (
        btn("رفع مسدودی", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"admin_unban:{target_id}")
        if is_banned
        else btn("مسدود کردن", emoji_key="btn_cancel", style=DANGER, callback_data=f"admin_ban:{target_id}")
    )
    return InlineKeyboardMarkup(
        [
            [
                btn(f"{get_emoji('stats')} گزارش طلا", emoji_key="btn_report", style=NAV, callback_data=f"admin_reslog:{target_id}:coins"),
                btn(f"{get_emoji('dna')} گزارش دی‌ان‌ای", emoji_key="btn_report", style=NAV, callback_data=f"admin_reslog:{target_id}:dna"),
                btn(f"{get_emoji('diamond')} گزارش الماس", emoji_key="btn_report", style=NAV, callback_data=f"admin_reslog:{target_id}:diamonds"),
            ],
            [btn("🦖 مدیریت موجودات", emoji_key="btn_creature", style=PRIMARY, callback_data=f"admin_clist:{target_id}:all:0")],
            [
                btn(f"{get_emoji('coin')} اعطای طلا", style=CONFIRM, callback_data=f"admin_grant:{target_id}:coins"),
                btn(f"{get_emoji('dna')} اعطای دی‌ان‌ای", style=CONFIRM, callback_data=f"admin_grant:{target_id}:dna"),
                btn(f"{get_emoji('diamond')} اعطای الماس", style=CONFIRM, callback_data=f"admin_grant:{target_id}:diamonds"),
            ],
            [
                btn(f"{get_emoji('coin')} کسر طلا", style=DANGER, callback_data=f"admin_deduct:{target_id}:coins"),
                btn(f"{get_emoji('dna')} کسر دی‌ان‌ای", style=DANGER, callback_data=f"admin_deduct:{target_id}:dna"),
                btn(f"{get_emoji('diamond')} کسر الماس", style=DANGER, callback_data=f"admin_deduct:{target_id}:diamonds"),
            ],
            [
                btn(f"{get_emoji('wallet')} شارژ کیف پول", style=CONFIRM, callback_data=f"admin_grant:{target_id}:wallet"),
                btn(f"{get_emoji('wallet')} کسر کیف پول", style=DANGER, callback_data=f"admin_deduct:{target_id}:wallet"),
            ],
            [btn(f"{get_emoji('energy')} شارژ کامل منابع", emoji_key="btn_charge", style=CONFIRM, callback_data=f"admin_charge:{target_id}")],
            [
                btn(f"{get_emoji('star')} مدیریت اشتراک", emoji_key="btn_sub_mgr", style=PRIMARY, callback_data=f"adm_sub_mgr:{target_id}"),
                btn(f"{get_emoji('gift')} اهدای جعبه آرنا", emoji_key="btn_chest_grant", style=PRIMARY, callback_data=f"adm_chest_grant:{target_id}"),
            ],
            [btn(f"{get_emoji('gift')} دادن آیتم به کاربر", style=CONFIRM, callback_data=f"admin_give_item:{target_id}")],
            [btn(f"{get_emoji('gift')} اهدا افر / پک", style=CONFIRM, callback_data=f"adm_ogift:{target_id}:0")],
            [btn("🦖 کایجوی دلخواه", style=CONFIRM, callback_data=f"admin_givek:{target_id}")],
            [btn(f"{get_emoji('status_premium')} کایجوی مکس", style=CONFIRM, callback_data=f"admin_givekmax:{target_id}")],
            [btn(f"{get_emoji('atk')} تجهیزات دلخواه", style=CONFIRM, callback_data=f"admin_givee:{target_id}")],
            [
                btn("🔬 سطح آزمایشگاه", emoji_key="btn_lab", style=CONFIRM, callback_data=f"admin_lablevel:{target_id}"),
                btn(f"{get_emoji('trophy')} تنظیم کاپ", style=CONFIRM, callback_data=f"admin_setcup:{target_id}"),
            ],
            [btn(f"{get_emoji('building')} مکس ساختمان‌ها", style=CONFIRM, callback_data=f"admin_maxbld:{target_id}")],
            [
                btn(f"{get_emoji('stats')} لاگ پیشرفت", emoji_key="btn_report", style=ADMIN, callback_data=f"admin_plog:{target_id}"),
                btn("✉️ پیام", style=ADMIN, callback_data=f"admin_dm:{target_id}"),
            ],
            [ban_button],
            [btn("🔄 توکن انتقال اکانت", style=CONFIRM, callback_data=f"admin_axfer:{target_id}")],
            [btn("↪ انتقال مستقیم (آیدی)", style=ADMIN, callback_data=f"admin_axfer_direct:{target_id}")],
            [btn("♻️ ریست کامل بازیکن", emoji_key="btn_delete", style=DANGER, callback_data=f"admin_reset:{target_id}")],
            [back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")],
        ]
    )


async def user_info_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut — the advertised path is the admin panel's «مدیریت
    کاربر» button, which also attaches quick grant/deduct/ban action buttons."""
    if not _is_admin(update):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "استفاده: <code>/user_info آیدی_یا_یوزرنیم</code>", parse_mode="HTML"
        )
        return
    try:
        data = await run_db(user_info, context.args[0])
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    user = data["user"]
    await update.effective_message.reply_text(
        _user_info_text(data), parse_mode="HTML", reply_markup=_user_manage_keyboard(user.id, user.is_banned)
    )


async def charge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """One-shot multi-resource top-up: /charge <user> <gold> <dna> <diamonds>.
    The advertised path is the admin panel's «شارژ کامل» button."""
    if not _is_admin(update):
        return
    if len(context.args) != 4 or not all(_is_signed_int(a) for a in context.args[1:]):
        await update.effective_message.reply_text(
            "استفاده: <code>/charge آیدی_یا_یوزرنیم طلا دی‌ان‌ای الماس</code>\n"
            "مثلاً: <code>/charge @someone 1000 50 20</code> (عدد منفی هم برای کسر قبوله)",
            parse_mode="HTML",
        )
        return
    identifier, coins, dna, diamonds = context.args
    try:
        user, new_values = await run_db(charge_user, identifier, int(coins), int(dna), int(diamonds))
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} <b>{display_name(user)}</b> شارژ شد!\n\n" + _charge_summary(new_values),
        parse_mode="HTML",
        reply_markup=_user_manage_keyboard(user.id, user.is_banned),
    )


async def grant_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    if len(context.args) != 3 or not context.args[2].isdigit():
        await update.effective_message.reply_text(
            "استفاده: <code>/grant آیدی_یا_یوزرنیم coins/dna/diamonds مقدار</code>", parse_mode="HTML"
        )
        return
    identifier, resource, amount_str = context.args
    try:
        user, new_value = await run_db(grant_resource, identifier, resource, int(amount_str))
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} به {display_name(user)} داده شد. مقدار جدید {resource}: {new_value}",
        parse_mode="HTML",
    )


async def deduct_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    if len(context.args) != 3 or not context.args[2].isdigit():
        await update.effective_message.reply_text(
            "استفاده: <code>/deduct آیدی_یا_یوزرنیم coins/dna مقدار</code>", parse_mode="HTML"
        )
        return
    identifier, resource, amount_str = context.args
    try:
        user, new_value = await run_db(deduct_resource, identifier, resource, int(amount_str))
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} از {display_name(user)} کم شد. مقدار جدید {resource}: {new_value}",
        parse_mode="HTML",
    )


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "استفاده: <code>/ban آیدی_یا_یوزرنیم</code>", parse_mode="HTML"
        )
        return
    try:
        user = await run_db(set_banned, context.args[0], True)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(
        f"{get_emoji('banned')} {display_name(user)} مسدود شد.", parse_mode="HTML"
    )


async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "استفاده: <code>/unban آیدی_یا_یوزرنیم</code>", parse_mode="HTML"
        )
        return
    try:
        user = await run_db(set_banned, context.args[0], False)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} {display_name(user)} دیگه مسدود نیست.", parse_mode="HTML"
    )


def _delete_creature_preview_sync(creature_id: int):
    creature = get_creature_or_raise(creature_id)
    owner = User.objects.filter(id=creature.owner_id).first()
    return creature, display_name(owner) if owner is not None else str(creature.owner_id)


async def reset_xfer_cd_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin command to immediately reset transfer cooldown for self or a target user."""
    if not _is_admin(update):
        return
    identifier = context.args[0] if context.args else str(update.effective_user.id)
    try:
        from game.moderation import find_user_or_raise
        user = await run_db(find_user_or_raise, identifier)
    except Exception as exc:
        await update.effective_message.reply_text(f"❌ کاربر یافت نشد: {exc}")
        return

    def _do_reset():
        user.kaiju_transfer_ready_at = None
        user.equip_transfer_ready_at = None
        user.save(update_fields=["kaiju_transfer_ready_at", "equip_transfer_ready_at"])

    await run_db(_do_reset)
    await update.effective_message.reply_text(
        f"✅ کول‌داون انتقال کایجو و تجهیزات برای <b>{display_name(user)}</b> (<code>{user.id}</code>) با موفقیت صفر شد.",
        parse_mode="HTML",
    )


def _delete_creature_confirm_text(creature, owner_name: str) -> str:
    return (
        f"{get_emoji('warning')} مطمئنی می‌خوای <b>{creature.name}</b> (<code>#{creature.id}</code>, "
        f"مال {owner_name}) رو حذف کنی؟\n\n"
        "<blockquote>این کار غیرقابل‌برگشته و لاگ‌های رید/نبرد مرتبط باهاش هم پاک می‌شن.</blockquote>"
    )


def _delete_creature_confirm_keyboard(creature_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                btn("حذف کن", emoji_key="btn_delete", style=DANGER, callback_data=f"admin_del:{creature_id}"),
                btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data="admin_del_cancel"),
            ]
        ]
    )


async def delete_creature_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut — the advertised path is the admin panel's «حذف موجود» button."""
    if not _is_admin(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text(
            "استفاده: <code>/delete_creature شماره</code>", parse_mode="HTML"
        )
        return
    creature_id = int(context.args[0])
    try:
        creature, owner_name = await run_db(_delete_creature_preview_sync, creature_id)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return

    await update.effective_message.reply_text(
        _delete_creature_confirm_text(creature, owner_name),
        parse_mode="HTML",
        reply_markup=_delete_creature_confirm_keyboard(creature_id),
    )


async def delete_creature_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return

    if query.data == "admin_del_cancel":
        await query.answer()
        await safe_edit_message_text(query, f"{get_emoji('cancel')} لغو شد، چیزی حذف نشد.", parse_mode="HTML")
        return

    creature_id = int(query.data.split(":")[1])
    try:
        name = await run_db(delete_creature, creature_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, f"🗑 موجود «{name}» برای همیشه حذف شد.", parse_mode="HTML")


def _reset_preview_sync(identifier: str):
    """Fetch the target (raising if unknown) so the confirm card can name them and
    show what they're about to lose."""
    data = user_info(identifier)
    return data["user"], len(data["creatures"])


def _reset_confirm_text(user, creature_count: int) -> str:
    return (
        f"{get_emoji('warning')} مطمئنی می‌خوای بازیِ <b>{display_name(user)}</b> "
        f"(<code>{user.id}</code>) رو <b>کامل ریست</b> کنی؟\n\n"
        f"<blockquote>همه‌ی پیشرفتش پاک می‌شه: {creature_count} موجود، ساختمون‌ها، تجهیزات، "
        "کاپ، سطح آزمایشگاه، کارت‌ها، کل تاریخچه، جایزه‌های جوین کانال، و <b>عضویت توی لینک دعوت</b> "
        "(هم دعوت‌هایی که کرده هم دعوت‌شدنش) — یعنی همه‌چیزِ مربوط به این ایدی. بعدش دقیقاً مثل یه بازیکن "
        "کاملاً تازه شروع می‌کنه: اسم آزمایشگاه، تخم اول و آموزش هم از نو. این کار غیرقابل‌برگشته.</blockquote>"
        + (f"\n\n💳 توی کیف پولش <code>{user.store_credit_toman:,}</code> تومن داره که اون هم پاک می‌شه."
           if user.store_credit_toman else "")
    )


def _reset_confirm_keyboard(target_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                btn("بله، ریست کن", emoji_key="btn_delete", style=DANGER, callback_data=f"admin_reset_do:{target_id}"),
                btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data=f"admin_reset_cancel:{target_id}"),
            ]
        ]
    )


async def reset_user_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut — the advertised path is the «♻️ ریست کامل بازیکن»
    button under «مدیریت کاربر» in the admin panel."""
    if not _is_admin(update):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "استفاده: <code>/reset_user آیدی_یا_یوزرنیم</code>", parse_mode="HTML"
        )
        return
    try:
        user, creature_count = await run_db(_reset_preview_sync, context.args[0])
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(
        _reset_confirm_text(user, creature_count),
        parse_mode="HTML",
        reply_markup=_reset_confirm_keyboard(user.id),
    )


async def reset_user_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Panel button «♻️ ریست کامل بازیکن» → show the typed-style confirmation."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = int(query.data.split(":")[1])
    try:
        user, creature_count = await run_db(_reset_preview_sync, str(target_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        _reset_confirm_text(user, creature_count),
        parse_mode="HTML",
        reply_markup=_reset_confirm_keyboard(target_id),
    )


async def reset_user_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return

    action, target_id = query.data.split(":")
    if action == "admin_reset_cancel":
        await query.answer()
        await safe_edit_message_text(query, f"{get_emoji('cancel')} لغو شد، چیزی ریست نشد.", parse_mode="HTML")
        return

    try:
        user = await run_db(reset_user, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    context.application.user_data[int(target_id)].clear()   # half-typed prompts, open lesson, list pages
    await query.answer("ریست شد", show_alert=False)
    await safe_edit_message_text(
        query,
        f"♻️ بازیِ <b>{display_name(user)}</b> (<code>{user.id}</code>) کامل ریست شد؛ "
        "با زدن /start مثل یه بازیکن تازه‌وارد از تخم اول شروع می‌کنه.",
        parse_mode="HTML",
    )


def _axfer_preview_text(info: dict) -> str:
    if info.get("overwrite_dest"):
        wipe = (
            f"\n☢️ <b>مقصد اکانت فعال داره</b> — "
            f"«{html.escape(info.get('dest_lab_name') or '—')}» · "
            f"🦖{info.get('dest_creatures', 0)} · کاپ {info.get('dest_cup', 0):,} · "
            f"XP {info.get('dest_lab_xp', 0):,}\n"
            "با تأیید، <b>کل پیشرفت مقصد برای همیشه پاک</b> می‌شه و اکانت مبدأ جاش می‌شینه."
        )
    elif info.get("wipe_dest"):
        wipe = "\n⚠️ آیدی مقصد یه اکانت خالی/تازه‌کار داره — قبل از انتقال پاک می‌شه."
    else:
        wipe = "\n✅ آیدی مقصد آزاد است (هنوز توی دیتابیس نیست)."
    return (
        f"🔄 <b>انتقال مستقیم اکانت</b>\n\n"
        f"از: <b>{html.escape(info.get('lab_name') or '—')}</b> "
        f"(<code>{info['from_id']}</code>)\n"
        f"به: <code>{info['to_id']}</code>{wipe}\n\n"
        f"🦖 موجود مبدأ: <code>{info['creatures']}</code>\n"
        f"🏛 XP آزمایشگاه: <code>{info['lab_xp']:,}</code> · کاپ: <code>{info['cup']:,}</code>\n"
        f"{get_emoji('coin')} <code>{info['coins']:,}</code> · "
        f"{get_emoji('dna')} <code>{info['dna']:,}</code> · "
        f"{get_emoji('diamond')} <code>{info['diamonds']:,}</code>\n\n"
        "<blockquote>همه‌ی پیشرفت مبدأ به آیدی جدید می‌چسبه. آیدی قدیمی بعدش اکانت نداره.</blockquote>\n"
        + (
            "برای ادامه باید یه تأیید تایپی سخت بدی."
            if info.get("overwrite_dest") else
            "تأیید می‌کنی؟"
        )
    )


def _axfer_token_card(info: dict) -> str:
    return (
        f"🔑 <b>توکن انتقال اکانت</b>\n\n"
        f"مبدأ: <b>{html.escape(info.get('lab_name') or '—')}</b> "
        f"(<code>{info['from_id']}</code>)\n"
        f"🦖 موجود: <code>{info['creatures']}</code> · "
        f"کاپ <code>{info['cup']:,}</code> · XP <code>{info['lab_xp']:,}</code>\n\n"
        f"کد: <code>{info['code']}</code>\n"
        f"لینک:\n<code>{html.escape(info['link'])}</code>\n\n"
        f"⏰ معتبر تا: <b>{html.escape(info['expires_label'])}</b> "
        f"(ساعت تهران)\n\n"
        "<blockquote>این لینک رو به خریدار بده. با باز کردنش اکانت می‌چسبه به "
        "تلگرام جدیدش. یک‌بارمصرفه؛ بعد از مصرف یا انقضا دیگه کار نمی‌کنه. "
        "ساخت توکن جدید، قبلی رو باطل می‌کنه.</blockquote>"
    )


def _axfer_token_keyboard(from_id: int, code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("🚫 باطل کردن توکن", style=DANGER, callback_data=f"admin_axfer_revoke:{code}")],
        [btn("🔑 توکن جدید", style=CONFIRM, callback_data=f"admin_axfer:{from_id}")],
        [back_btn(f"admin_userback:{from_id}", "پروفایل کاربر")],
    ])


async def admin_axfer_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show TTL presets (and any live token) for minting a handoff code."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from_id = int(query.data.split(":")[1])
    from game.account_transfer import TOKEN_TTL_CHOICES, active_token_for, _token_public

    def _load():
        live = active_token_for(from_id)
        return _token_public(live) if live else None

    live = await run_db(_load)
    await query.answer()
    lines = [
        f"🔑 <b>توکن انتقال اکانت</b>",
        f"مبدأ: <code>{from_id}</code>\n",
        "مدت اعتبار توکن جدید رو انتخاب کن:",
    ]
    if live:
        lines.insert(
            2,
            f"⚠️ الان یه توکن فعال داره تا <b>{html.escape(live['expires_label'])}</b>\n"
            f"کد: <code>{live['code']}</code>\n"
            f"ساخت جدید، همین رو باطل می‌کنه.\n",
        )
    rows = []
    row = []
    for hours, label in TOKEN_TTL_CHOICES:
        row.append(btn(label, style=CONFIRM, callback_data=f"admin_axfer_ttl:{from_id}:{hours}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    if live:
        rows.append([btn("🚫 باطل کردن توکن فعلی", style=DANGER,
                         callback_data=f"admin_axfer_revoke:{live['code']}")])
    rows.append([btn("↪ انتقال مستقیم با آیدی", style=ADMIN,
                     callback_data=f"admin_axfer_direct:{from_id}")])
    rows.append([back_btn(f"admin_userback:{from_id}", "انصراف")])
    await safe_edit_message_text(
        query, "\n".join(lines), parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def admin_axfer_ttl_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, from_id_s, hours_s = query.data.split(":")
    from_id, hours = int(from_id_s), int(hours_s)
    from game.account_transfer import create_token

    try:
        info = await run_db(create_token, from_id, hours, update.effective_user.id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("توکن ساخته شد")
    await safe_edit_message_text(
        query, _axfer_token_card(info), parse_mode="HTML",
        reply_markup=_axfer_token_keyboard(from_id, info["code"]),
    )


async def admin_axfer_revoke_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    code = query.data.split(":", 1)[1]
    from game.account_transfer import revoke_token

    try:
        info = await run_db(revoke_token, code)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("باطل شد")
    await safe_edit_message_text(
        query,
        f"🚫 توکن <code>{html.escape(info['code'])}</code> باطل شد "
        f"(مبدأ <code>{info['from_id']}</code>).",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("🔑 توکن جدید", style=CONFIRM, callback_data=f"admin_axfer:{info['from_id']}")],
            [back_btn(f"admin_userback:{info['from_id']}", "پروفایل کاربر")],
        ]),
    )


async def admin_axfer_direct_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fallback: admin types the destination Telegram id themselves."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from_id = int(query.data.split(":")[1])
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "admin_axfer_to", "from_id": from_id}
    await query.answer()
    await safe_edit_message_text(
        query,
        f"↪ <b>انتقال مستقیم</b> — مبدأ: <code>{from_id}</code>\n\n"
        "آیدی عددی تلگرامِ <b>مقصد</b> رو بفرست.\n\n"
        "<i>/cancel برای لغو</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [back_btn(f"admin_axfer:{from_id}", "بازگشت به توکن")],
        ]),
    )


async def admin_axfer_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    action = parts[0]
    if action == "admin_axfer_cancel":
        from_id = parts[1]
        await query.answer("لغو شد")
        await safe_edit_message_text(query, f"{get_emoji('cancel')} انتقال اکانت لغو شد.", parse_mode="HTML")
        try:
            data = await run_db(user_info, from_id)
            await query.message.reply_text(
                _user_info_text(data), parse_mode="HTML",
                reply_markup=_user_manage_keyboard(data["user"].id, data["user"].is_banned),
            )
        except GameError:
            pass
        return

    # admin_axfer_ask:FROM:TO — occupied dest → typed confirm
    if action == "admin_axfer_ask":
        from_id, to_id = int(parts[1]), int(parts[2])
        from game.account_transfer import overwrite_confirm_phrase, preview_transfer

        try:
            info = await run_db(preview_transfer, from_id, to_id)
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
        phrase = info.get("confirm_phrase") or overwrite_confirm_phrase(to_id)
        context.user_data[AWAITING_ADMIN_KEY] = {
            "action": "admin_axfer_phrase",
            "from_id": from_id,
            "to_id": to_id,
            "phrase": phrase,
        }
        await query.answer()
        await safe_edit_message_text(
            query,
            f"☢️ <b>تأیید سخت — جایگزینی اکانت مقصد</b>\n\n"
            f"<code>{from_id}</code> → <code>{to_id}</code>\n"
            f"مقصد: «{html.escape(info.get('dest_lab_name') or '—')}» · "
            f"🦖{info.get('dest_creatures', 0)} · کاپ {info.get('dest_cup', 0):,}\n\n"
            f"برای اجرای انتقال، دقیقاً این عبارت رو بفرست:\n"
            f"<code>{html.escape(phrase)}</code>\n\n"
            "<blockquote>با این کار کل پیشرفت مقصد برای همیشه پاک می‌شه. برگشت‌ناپذیره.</blockquote>\n"
            "<i>/cancel برای لغو</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [back_btn(f"admin_axfer_cancel:{from_id}", "انصراف")],
            ]),
        )
        return

    # admin_axfer_do:FROM:TO — free / empty-shell dest only
    from_id, to_id = int(parts[1]), int(parts[2])
    from game.account_transfer import overwrite_confirm_phrase, preview_transfer, transfer_account

    try:
        info = await run_db(preview_transfer, from_id, to_id)
        if info.get("overwrite_dest"):
            # Safety: never wipe a progressed account from a one-tap button.
            phrase = info.get("confirm_phrase") or overwrite_confirm_phrase(to_id)
            context.user_data[AWAITING_ADMIN_KEY] = {
                "action": "admin_axfer_phrase",
                "from_id": from_id,
                "to_id": to_id,
                "phrase": phrase,
            }
            await query.answer()
            await safe_edit_message_text(
                query,
                f"☢️ <b>تأیید سخت — جایگزینی اکانت مقصد</b>\n\n"
                f"<code>{from_id}</code> → <code>{to_id}</code>\n"
                f"برای اجرای انتقال، دقیقاً این عبارت رو بفرست:\n"
                f"<code>{html.escape(phrase)}</code>\n\n"
                "<i>/cancel برای لغو</i>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [back_btn(f"admin_axfer_cancel:{from_id}", "انصراف")],
                ]),
            )
            return
        res = await run_db(transfer_account, from_id, to_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("منتقل شد")
    await safe_edit_message_text(
        query,
        f"✅ <b>اکانت منتقل شد</b>\n\n"
        f"<code>{res['from_id']}</code> → <code>{res['to_id']}</code>\n"
        f"🦖 {res['creatures']} موجود · "
        f"FK {res['fk_rows']:,} ردیف · raw {res['raw_rows']:,}\n\n"
        f"خریدار از همین الان با آیدی <code>{res['to_id']}</code> باید "
        "<b>/start</b> بزنه تا بات باهاش حرف بزنه.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("👤 پروفایل مقصد", style=PRIMARY, callback_data=f"admin_userback:{to_id}")],
            [back_btn("admin_menu:admin_home", "پنل ادمین")],
        ]),
    )


_ACTION_LABELS = {
    "feed": "تغذیه", "train": "تمرین", "hunt": "شکار", "arena_attack": "حمله آرنا",
    "raid_attack": "حمله رید", "duel_win": "برد نبرد گروهی", "fusion": "ادغام",
    "collect": "جمع‌آوری", "wheel_spin": "گردونه", "wheel_gold": "گردونه‌ی طلایی", "fortune": "فال هیولا", "guardian_stipend": "حقوق محافظ",
    "heist": "شبیخون", "guardian_challenge": "چالش محافظ", "spit_win": "برد تف‌بازی", "duel_salvage": "غارت کامل نشانه‌گیری",
}


def _player_log_text(d: dict) -> str:
    user = d["user"]
    rarities = "، ".join(
        f"{constants.RARITY_LABELS.get(r, r)}×{n}" for r, n in d["rarity_counts"].items()
    ) or "—"
    halls = "، ".join(
        f"{constants.BUILDING_LABELS.get(bt, bt)} L{lv}" for bt, lv in sorted(d["buildings"].items()) if lv
    ) or "—"
    lines = [
        f"📊 <b>لاگ پیشرفت {display_name(user)}</b>  (<code>{user.id}</code>)",
        f"🔬 سطح آزمایشگاه: <b>{d['lab_level']}</b> (XP {d['lab_xp']})",
        f"{get_emoji('coin')} {user.coins}   {get_emoji('dna')} {user.dna_fragments}   {get_emoji('diamond')} {user.diamonds}",
        f"🏆 کاپ: {d['cup']}   🔥 استریک: {d['streak']}",
        f"⚔️ آرنا: {d['arena_wins']}/{d['arena_total']} برد",
        "",
        f"{get_emoji('creature')} موجودات: <b>{d['creatures_total']}</b>  ({rarities})",
        f"⭐ بیشترین ستاره: {d['max_star']}   📈 بالاترین سطح موجود: {d['max_creature_level']}",
        f"🏗 ساختمون‌ها: {halls}",
        f"📅 عضو از: {timezone.localtime(d['created_at']).strftime('%Y-%m-%d')}",
    ]
    gains = d.get("gains")
    if gains and gains.get("days"):
        from game.ledger import SOURCE_LABELS

        tot = gains["totals"]
        lines.append("\n💹 <b>افزایش دارایی (۳ روز اخیر):</b>")
        lines.append(
            f"  جمع کل: {get_emoji('coin')} {tot['coins']:,} · "
            f"{get_emoji('dna')} {tot['dna']:,} · {get_emoji('diamond')} {tot['diamonds']:,}"
        )
        for day in gains["days"]:
            b = gains["per_day"].get(day, {})
            if not (b.get("coins") or b.get("dna") or b.get("diamonds")):
                continue
            lines.append(
                f"  <b>{day}</b> — {get_emoji('coin')} {b['coins']:,} · "
                f"{get_emoji('dna')} {b['dna']:,} · {get_emoji('diamond')} {b['diamonds']:,}"
            )
            # per-source breakdown (ریز گزارش)
            for src, c, dn, di in sorted(b.get("sources", []), key=lambda x: -(x[1] + x[3] * 100)):
                bits = []
                if c:
                    bits.append(f"{c:,}🪙")
                if dn:
                    bits.append(f"{dn:,}🧬")
                if di:
                    bits.append(f"{di:,}💎")
                lines.append(f"   ▫️ {SOURCE_LABELS.get(src, src)}: {' · '.join(bits)}")
    mats = d.get("mat_gains")
    if mats and mats.get("days"):
        from game.ledger import MAT_SOURCE_LABELS

        mt = mats["totals"]
        if mt.get("metal_dust") or mt.get("star_shards") or mt.get("star_cores"):
            lines.append("\n⚒ <b>مواد کوره (۳ روز اخیر):</b>")
            lines.append(
                f"  جمع: {get_emoji('metal_dust')} {mt['metal_dust']:,} · "
                f"{get_emoji('star_shard')} {mt['star_shards']:,} · "
                f"{get_emoji('star_core')} {mt['star_cores']:,}"
            )
            for day in mats["days"]:
                b = mats["per_day"].get(day, {})
                if not (b.get("metal_dust") or b.get("star_shards") or b.get("star_cores")):
                    continue
                lines.append(
                    f"  <b>{day}</b> — {get_emoji('metal_dust')} {b['metal_dust']:,} · "
                    f"{get_emoji('star_shard')} {b['star_shards']:,} · "
                    f"{get_emoji('star_core')} {b['star_cores']:,}"
                )
                for src, dust, shards, cores in sorted(
                    b.get("sources", []), key=lambda x: -(x[1] + x[2] * 100 + x[3] * 1000)
                ):
                    bits = []
                    if dust:
                        bits.append(f"{dust:,}خاکه")
                    if shards:
                        bits.append(f"{shards:,}خرده")
                    if cores:
                        bits.append(f"{cores:,}هسته")
                    lines.append(f"   ▫️ {MAT_SOURCE_LABELS.get(src, src)}: {' · '.join(bits)}")
    if d["recent_activity"]:
        lines.append("\n🗒 <b>فعالیت اخیر:</b>")
        for day, action, count in d["recent_activity"]:
            lines.append(f"  {day} · {_ACTION_LABELS.get(action, action)}: {count}")
    else:
        lines.append("\n🗒 <i>فعالیت ثبت‌شده‌ای نداره.</i>")
    return "\n".join(lines)


async def player_log_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Power-user shortcut for «لاگ پیشرفت». Accepts a numeric id, @username, or
    lab name."""
    if not _is_admin(update):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "استفاده: <code>/player_log آیدی_یا_یوزرنیم_یا_اسم‌آزمایشگاه</code>", parse_mode="HTML"
        )
        return
    try:
        data = await run_db(player_progress, " ".join(context.args))
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await update.effective_message.reply_text(_player_log_text(data), parse_mode="HTML")


async def player_log_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    try:
        data = await run_db(player_progress, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        _player_log_text(data),
        parse_mode="HTML",
        reply_markup=_user_manage_keyboard(data["user"].id, data["user"].is_banned),
    )


def _resource_log_data(target_id, field):
    from game.ledger import resource_log
    from game.moderation import find_user_or_raise

    user = find_user_or_raise(str(target_id))
    return user, resource_log(user, field, days=7)


_RESLOG_META = {
    "diamonds": (f"{get_emoji('diamond')}", "الماس", "الماس دریافتی"),
    "coins": (f"{get_emoji('coin')}", "طلا", "طلای دریافتی"),
    "dna": (f"{get_emoji('dna')}", "دی‌ان‌ای", "دی‌ان‌ای دریافتی"),
}


async def resource_log_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Detailed per-source currency log for coins, dna, or diamonds."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, field = query.data.split(":")
    try:
        user, log = await run_db(_resource_log_data, target_id, field)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    from game.ledger import SOURCE_LABELS
    from game.daily import today_str

    icon, label, title = _RESLOG_META.get(field, ("•", field, f"گزارش {field}"))
    t_day = today_str()
    today_entries = log["per_day"].get(t_day, [])
    today_total = sum(a for _s, a in today_entries)

    lines = [
        f"{icon} <b>گزارش {title} — {display_name(user)}</b> (<code>{user.id}</code>)",
        "",
        f"📅 <b>دریافتی امروز ({t_day}):</b>",
        f"💰 <b>کل {label} دریافتی امروز:</b> <code>+{today_total:,}</code> {icon}",
        "",
        "📋 <b>ریز گزارش منابع دریافتی امروز:</b>",
    ]
    def _amt(amount: int) -> str:
        sign = "+" if amount >= 0 else "−"
        return f"{sign}{abs(amount):,}"

    if today_entries:
        for src, amount in today_entries:
            src_lbl = SOURCE_LABELS.get(src, src)
            lines.append(f"  ↳ <b>{_amt(amount)}</b> از <b>{src_lbl}</b>")
    else:
        lines.append(f"  <i>امروز هیچ {label} دریافت نشده است.</i>")

    lines.append("")
    lines.append("──────────────")
    lines.append("📆 <b>تاریخچه روزهای قبل:</b>")
    past_days = [d for d in log["days"] if d != t_day]
    has_past = False
    for day in past_days:
        entries = log["per_day"].get(day, [])
        if not entries:
            continue
        has_past = True
        d_tot = sum(a for _s, a in entries)
        sub_items = " ، ".join(f"{_amt(amount)} ({SOURCE_LABELS.get(s, s)})" for s, amount in entries)
        lines.append(f"• <b>{day}</b>: {_amt(d_tot)} {icon}\n   ↳ {sub_items}")
    if not has_past:
        lines.append("  <i>در روزهای گذشته دریافتی ثبت نشده است.</i>")

    lines.append("")
    if field == "coins":
        lines.append("<i>مبادله = طلای دی‌ان‌ای→طلا منهای طلا→دی‌ان‌ای.</i>")
    lines.append(f"📊 <b>مجموع ۷ روز اخیر:</b> <code>{_amt(log['total'])}</code> {icon}")

    c_btn = f"• {get_emoji('coin')} طلا •" if field == "coins" else f"{get_emoji('coin')} طلا"
    dna_btn = f"• {get_emoji('dna')} دی‌ان‌ای •" if field == "dna" else f"{get_emoji('dna')} دی‌ان‌ای"
    dia_btn = f"• {get_emoji('diamond')} الماس •" if field == "diamonds" else f"{get_emoji('diamond')} الماس"

    keyboard = InlineKeyboardMarkup(
        [
            [
                btn(c_btn, callback_data=f"admin_reslog:{user.id}:coins"),
                btn(dna_btn, callback_data=f"admin_reslog:{user.id}:dna"),
                btn(dia_btn, callback_data=f"admin_reslog:{user.id}:diamonds"),
            ],
            [back_btn(f"admin_userback:{user.id}", "بازگشت به کاربر")],
        ]
    )
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


def _render_creatures_page(data: dict) -> tuple[str, InlineKeyboardMarkup]:
    user = data["user"]
    creatures = data["creatures"]
    total_count = data["total_count"]
    total_pages = data["total_pages"]
    page = data["page"]
    rarity = data["rarity"]
    rarity_title = "همه" if rarity == "all" else constants.RARITY_LABELS.get(rarity, rarity)

    lines = [
        f"🦖 <b>کلکسیون موجودات — {display_name(user)}</b> (<code>{user.id}</code>)",
        f"📦 تعداد کل: <b>{total_count}</b> موجود  ·  فیلتر: <b>{rarity_title}</b>",
        f"📄 صفحه <b>{page + 1}</b> از <b>{total_pages}</b>",
        "",
    ]
    if not creatures:
        lines.append("<i>موجودی با این مشخصات یافت نشد.</i>")
    else:
        for idx, c in enumerate(creatures, start=page * 6 + 1):
            active_mark = f" {get_emoji('confirm')} <b>(فعال)</b>" if c["is_active"] else ""
            stars = f"{get_emoji('star')}" * c["star_level"]
            lines.append(
                f"<b>{idx}. #{c['id']} {html.escape(c['name'])}</b> ({c['rarity_label']} {stars}){active_mark}\n"
                f"   🎖 سطح: <b>{c['level']}</b> · 💪 قدرت: <b>{c['power']:,}</b> · ⚡ عنصر: <b>{c['element']}</b>"
            )
    lines.append("")
    lines.append("<i>برای مشاهده جزئیات، ضعیف کردن، حذف یا انتقال، روی موجود کلیک کنید:</i>")

    rarity_tabs = [
        ("all", "همه"),
        ("common", "عادی"),
        ("rare", "کمیاب"),
        ("epic", "حماسی"),
        ("legendary", "افسانه‌ای"),
        ("mythic", "اساطیری"),
    ]
    row1 = [
        btn(f"• {lbl} •" if k == rarity else lbl, style=PRIMARY if k == rarity else ADMIN, callback_data=f"admin_clist:{user.id}:{k}:0")
        for k, lbl in rarity_tabs[:3]
    ]
    row2 = [
        btn(f"• {lbl} •" if k == rarity else lbl, style=PRIMARY if k == rarity else ADMIN, callback_data=f"admin_clist:{user.id}:{k}:0")
        for k, lbl in rarity_tabs[3:]
    ]

    c_rows = []
    for i in range(0, len(creatures), 2):
        pair = []
        for c in creatures[i : i + 2]:
            act = f" {get_emoji('confirm')}" if c["is_active"] else ""
            pair.append(btn(f"#{c['id']} {c['name']} Lv{c['level']}{act}", callback_data=f"admin_cview:{user.id}:{c['id']}:{rarity}:{page}"))
        c_rows.append(pair)

    nav_row = []
    if page > 0:
        nav_row.append(btn("قبلی", style=NAV, callback_data=f"admin_clist:{user.id}:{rarity}:{page - 1}"))
    if total_pages > 1:
        nav_row.append(btn(f"📄 {page + 1}/{total_pages}", style=ADMIN, callback_data="admin_cnoop"))
    if page < total_pages - 1:
        nav_row.append(btn("بعدی", style=NAV, callback_data=f"admin_clist:{user.id}:{rarity}:{page + 1}"))

    rows = [row1, row2] + c_rows
    if nav_row:
        rows.append(nav_row)
    rows.append([back_btn(f"admin_userback:{user.id}", "بازگشت به کاربر")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _render_creature_view(data: dict, target_id: str | int, rarity: str, page: int) -> tuple[str, InlineKeyboardMarkup]:
    c = data["creature"]
    owner = data["owner"]
    stats = data["stats"]
    power = data["power"]
    equip = data["equipment"]

    rarity_lbl = constants.RARITY_LABELS.get(c.rarity, c.rarity)
    stars = f"{get_emoji('star')}" * (c.star_level or 1)
    act_badge = f"{get_emoji('poison')} <b>کایجوی فعال کاربر</b>" if c.is_active else f"{get_emoji('sub_silver')} <b>غیرفعال در کلکسیون</b>"

    lines = [
        f"🦖 <b>مدیریت موجود #{c.id} — {html.escape(c.name)}</b>",
        f"👤 مالک: <b>{display_name(owner)}</b> (<code>{owner.id}</code>)",
        f"🏷 نایابی: <b>{rarity_lbl}</b> · {stars} · ⚡ {c.element}",
        f"🎖 سطح: <b>{c.level}</b> · 🧪 تجربه (XP): <b>{c.xp:,}</b>",
        f"💪 قدرت کل: <b>{power:,}</b> · {act_badge}",
        "",
        f"{get_emoji('stats')} <b>مشخصات رزمی:</b>",
        f"  ❤️ سلامت: <b>{stats['hp']:,}</b> · ⚔️ حمله: <b>{stats['atk']:,}</b>",
        f"  🛡 دفاع: <b>{stats['def']:,}</b> · ⚡ سرعت: <b>{stats['spd']:,}</b>",
        "",
        f"{get_emoji('dna')} <b>سطح اندام‌ها و ارتقاها:</b>",
        f"  🦋 بال‌ها: <b>{c.wings_lvl}</b> · 🛡 زره: <b>{c.armor_lvl}</b>",
        f"  🦷 نیش: <b>{c.fangs_lvl}</b> · ☠️ غدد سمی: <b>{c.poison_lvl}</b>",
    ]
    if equip:
        lines.append("")
        lines.append("🗡 <b>تجهیزات نصب‌شده:</b>")
        for eq in equip:
            eq_rarity = constants.RARITY_LABELS.get(eq.rarity, eq.rarity)
            lines.append(f"  • {html.escape(eq.name)} +{eq.level} ({eq_rarity})")

    lines.append("")
    lines.append("<i>عملیات مورد نظر را انتخاب کنید:</i>")

    keyboard = InlineKeyboardMarkup(
        [
            [
                btn("📉 برگشت به سطح ۱", style=DANGER, callback_data=f"admin_cweaken:{target_id}:{c.id}:{rarity}:{page}"),
                btn(f"{get_emoji('delete')} حذف موجود", style=DANGER, callback_data=f"admin_cdel:{target_id}:{c.id}:{rarity}:{page}"),
            ],
            [
                btn(f"{get_emoji('refresh')} انتقال به کاربر", style=CONFIRM, callback_data=f"admin_cxfer:{target_id}:{c.id}:{rarity}:{page}"),
            ],
            [
                back_btn(f"admin_clist:{target_id}:{rarity}:{page}", "بازگشت به لیست موجودات"),
            ],
        ]
    )
    return "\n".join(lines), keyboard


async def admin_clist_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, rarity, page_s = query.data.split(":")
    page = int(page_s)
    from game.moderation import admin_creatures_page_data

    try:
        data = await run_db(admin_creatures_page_data, target_id, rarity, page)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _render_creatures_page(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def admin_cview_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, cid_s, rarity, page_s = query.data.split(":")
    cid = int(cid_s)
    page = int(page_s)
    from game.moderation import admin_creature_view_data

    try:
        data = await run_db(admin_creature_view_data, cid)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _render_creature_view(data, target_id, rarity, page)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def admin_cweaken_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, cid, rarity, page = query.data.split(":")
    await query.answer()
    text = (
        f"⚠️ <b>آیا از ضعیف کردن کایجوی #{cid} مطمئن هستید؟</b>\n\n"
        "با این اقدام:\n"
        "• سطح کایجو به <b>۱</b> کاهش می‌یابد.\n"
        "• تجربه (XP) <b>صفر</b> می‌شود.\n"
        "• تمامی اندام‌ها (بال، زره، نیش، زهر) به سطح <b>۰</b> بازنشانی می‌شوند.\n"
        "• مشخصات پایه کایجو به حداقل نایابی بازمی‌گردد."
    )
    keyboard = InlineKeyboardMarkup(
        [
            [btn("📉 بله، ضعیف کن", style=DANGER, callback_data=f"admin_cweaken_do:{target_id}:{cid}:{rarity}:{page}")],
            [back_btn(f"admin_cview:{target_id}:{cid}:{rarity}:{page}", "انصراف و بازگشت")],
        ]
    )
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def admin_cweaken_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, cid, rarity, page = query.data.split(":")
    from game.moderation import admin_creature_view_data, weaken_creature

    try:
        await run_db(weaken_creature, int(cid))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ کایجو با موفقیت ضعیف شد.", show_alert=True)
    try:
        data = await run_db(admin_creature_view_data, int(cid))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    text, kb = _render_creature_view(data, target_id, rarity, int(page))
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def admin_cdel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, cid, rarity, page = query.data.split(":")
    await query.answer()
    text = (
        f"🛑 <b>آیا از حذف دائمی کایجوی #{cid} مطمئن هستید؟</b>\n\n"
        f"{get_emoji('warning')} این عملیات <b>غیرقابل بازگشت</b> است و کایجو برای همیشه حذف خواهد شد!\n"
        "(در صورت وجود تجهیزات، آنها به انبار کاربر بازمی‌گردند)"
    )
    keyboard = InlineKeyboardMarkup(
        [
            [btn("🛑 بله، حذف دائمی", style=DANGER, callback_data=f"admin_cdel_do:{target_id}:{cid}:{rarity}:{page}")],
            [back_btn(f"admin_cview:{target_id}:{cid}:{rarity}:{page}", "انصراف و بازگشت")],
        ]
    )
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def admin_cdel_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, cid, rarity, page = query.data.split(":")
    from game.moderation import admin_creatures_page_data, admin_delete_creature

    try:
        name, owner = await run_db(admin_delete_creature, int(cid))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"🗑 کایجوی #{cid} ({name}) حذف شد.", show_alert=True)
    data = await run_db(admin_creatures_page_data, target_id, rarity, int(page))
    text, kb = _render_creatures_page(data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def admin_cxfer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, cid, rarity, page = query.data.split(":")
    context.user_data[AWAITING_ADMIN_KEY] = {
        "action": "admin_c_transfer",
        "target_id": target_id,
        "cid": cid,
        "rarity": rarity,
        "page": page,
    }
    await query.answer()
    text = (
        f"🔄 <b>انتقال کایجوی #{cid} به کاربر دیگر</b>\n\n"
        "لطفاً <b>آیدی عددی</b> یا <b>یوزرنیم (@username)</b> کاربری که می‌خواهید این کایجو به او منتقل شود را ارسال کنید:\n\n"
        "<i>(تجهیزات روی کایجو در انبار مالک فعلی باقی خواهد ماند)</i>\n"
        "<i>(برای لغو، دستور /cancel را بفرستید)</i>"
    )
    keyboard = InlineKeyboardMarkup(
        [
            [back_btn(f"admin_cview:{target_id}:{cid}:{rarity}:{page}", "انصراف و بازگشت")],
        ]
    )
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def admin_cnoop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()


async def admin_userback_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Return from a sub-view (resource log) to the user-management card."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    try:
        data = await run_db(user_info, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    user = data["user"]
    await safe_edit_message_text(
        query, _user_info_text(data), parse_mode="HTML",
        reply_markup=_user_manage_keyboard(user.id, user.is_banned),
    )


# ── Admin Subscription Management ──

def _sub_mgr_data_sync(target_id: int):
    user = User.objects.filter(id=target_id).first()
    if not user:
        raise GameError("کاربر یافت نشد.")
    from game.subscription import get_subscription_info
    return user, get_subscription_info(user)


def _render_sub_mgr_text(user: User, info: dict) -> str:
    lines = [
        f"{get_emoji('sub_vip')} <b>مدیریت اشتراک ویژه کاربر</b>",
        f"👤 کاربر: <b>{display_name(user)}</b> (<code>{user.id}</code>)",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if info["is_active"]:
        tier_emoji = get_emoji(f"sub_{info['tier']}", info['badge'])
        lines += [
            f"وضعیت: <b>فعال ✅</b>",
            f"سطح اشتراک: {tier_emoji} <b>{info['tier_name']}</b>",
            f"⏳ زمان باقی‌مانده: <b>{info['days_left']} روز و {info['hours_left']} ساعت</b>",
            f"📅 تاریخ انقضا: <code>{info['until'].strftime('%Y-%m-%d %H:%M') if info['until'] else '-'}</code>",
        ]
    else:
        lines += [
            f"وضعیت: <b>غیرفعال {get_emoji('cancel')}</b> (فاقد اشتراک فعال)",
            "<i>می‌توانید با دکمه‌های زیر اشتراک دلخواه را برای این کاربر فعال یا تمدید کنید.</i>",
        ]
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    return "\n".join(lines)


def _render_sub_mgr_keyboard(target_id: int, info: dict) -> InlineKeyboardMarkup:
    rows = [
        [
            btn("نقره‌ای ۳۰ روزه", emoji_key="btn_sub_silver", style=PRIMARY, callback_data=f"adm_sub_set:{target_id}:silver:30"),
            btn("طلایی ۳۰ روزه", emoji_key="btn_sub_gold", style=CONFIRM, callback_data=f"adm_sub_set:{target_id}:gold:30"),
        ],
        [
            btn("➕ تمدید ۳۰ روز", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"adm_sub_ext:{target_id}:30"),
            btn("➕ تمدید ۷ روز", emoji_key="btn_confirm", style=PRIMARY, callback_data=f"adm_sub_ext:{target_id}:7"),
        ],
    ]
    if info["is_active"]:
        rows.append([
            btn("لغو اشتراک کاربر", emoji_key="btn_cancel", style=DANGER, callback_data=f"adm_sub_cancel:{target_id}"),
        ])
    rows.append([back_btn(f"admin_userback:{target_id}", "بازگشت به اطلاعات کاربر")])
    return InlineKeyboardMarkup(rows)


async def adm_sub_mgr_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = int(query.data.split(":")[1])
    try:
        user, info = await run_db(_sub_mgr_data_sync, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text = _render_sub_mgr_text(user, info)
    kb = _render_sub_mgr_keyboard(target_id, info)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _sub_set_sync(target_id: int, tier: str, days: int):
    user = User.objects.filter(id=target_id).first()
    if not user:
        raise GameError("کاربر یافت نشد.")
    from game.subscription import activate_subscription, get_subscription_info
    activate_subscription(user, tier, days=days)
    return user, get_subscription_info(user)


async def adm_sub_set_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    target_id = int(parts[1])
    tier = parts[2]
    days = int(parts[3])
    try:
        user, info = await run_db(_sub_set_sync, target_id, tier, days)
    except Exception as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"✅ اشتراک {info['tier_name']} به مدت {days} روز برای کاربر فعال شد!", show_alert=True)
    text = _render_sub_mgr_text(user, info)
    kb = _render_sub_mgr_keyboard(target_id, info)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _sub_ext_sync(target_id: int, days: int):
    user = User.objects.filter(id=target_id).first()
    if not user:
        raise GameError("کاربر یافت نشد.")
    from game.subscription import extend_subscription, get_subscription_info
    extend_subscription(user, days=days)
    return user, get_subscription_info(user)


async def adm_sub_ext_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    target_id = int(parts[1])
    days = int(parts[2])
    try:
        user, info = await run_db(_sub_ext_sync, target_id, days)
    except Exception as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(f"✅ اشتراک کاربر به مدت {days} روز تمدید شد!", show_alert=True)
    text = _render_sub_mgr_text(user, info)
    kb = _render_sub_mgr_keyboard(target_id, info)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _sub_cancel_sync(target_id: int):
    user = User.objects.filter(id=target_id).first()
    if not user:
        raise GameError("کاربر یافت نشد.")
    from game.subscription import cancel_subscription, get_subscription_info
    cancel_subscription(user)
    return user, get_subscription_info(user)


async def adm_sub_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = int(query.data.split(":")[1])
    try:
        user, info = await run_db(_sub_cancel_sync, target_id)
    except Exception as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("❌ اشتراک کاربر لغو شد.", show_alert=True)
    text = _render_sub_mgr_text(user, info)
    kb = _render_sub_mgr_keyboard(target_id, info)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


# ── Admin Chest Granting ──

def _chest_grant_data_sync(target_id: int):
    user = User.objects.filter(id=target_id).first()
    if not user:
        raise GameError("کاربر یافت نشد.")
    from game.arena_chests import get_user_chests
    return user, get_user_chests(user)


def _render_chest_grant_text(user: User, chests: list) -> str:
    from game.arena_chests import ARENA_CHEST_TIERS, seconds_until_ready, _format_remaining
    lines = [
        f"{get_emoji('chest_arena')} <b>اهدای جعبه آرنا به کاربر</b>",
        f"👤 کاربر: <b>{display_name(user)}</b> (<code>{user.id}</code>)",
        "━━━━━━━━━━━━━━━━━━━━",
        "<b>وضعیت جایگاه‌های کاربر (حداکثر ۴):</b>",
    ]
    slots_map = {c.slot: c for c in chests}
    for slot in range(1, 5):
        c = slots_map.get(slot)
        if c:
            cfg = ARENA_CHEST_TIERS.get(c.chest_type, {})
            c_emoji = get_emoji(f"chest_{c.chest_type}", cfg.get("emoji", f"{get_emoji('gift')}"))
            name = cfg.get("name", c.chest_type)
            if c.status == "ready":
                st = f"{get_emoji('gift')} آماده باز کردن"
            elif c.status == "unlocking":
                rem = seconds_until_ready(c)
                st = f"⏳ بازگشایی ({_format_remaining(rem)})"
            elif c.status == "queued":
                st = "📋 در صف"
            else:
                st = f"{get_emoji('lock')} قفل"
            lines.append(f"  {c_emoji} جایگاه {slot}: <b>{name}</b> ({st})")
        else:
            lines.append(f"  🔘 جایگاه {slot}: <i>خالی</i>")

    lines += [
        "━━━━━━━━━━━━━━━━━━━━",
        "برای اهدای جعبه به اولین جایگاه خالی، یکی را انتخاب کنید:",
    ]
    return "\n".join(lines)


def _render_chest_grant_keyboard(target_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            btn(f"{get_emoji('chest_silver')} اهدای نقره‌ای", emoji_key="btn_chest_silver", style=PRIMARY, callback_data=f"adm_chest_give:{target_id}:silver"),
            btn(f"{get_emoji('chest_golden')} اهدای طلایی", emoji_key="btn_chest_golden", style=CONFIRM, callback_data=f"adm_chest_give:{target_id}:golden"),
        ],
        [
            btn(f"{get_emoji('chest_magical')} اهدای جادویی", emoji_key="btn_chest_magical", style=PRIMARY, callback_data=f"adm_chest_give:{target_id}:magical"),
            btn(f"{get_emoji('sub_vip')} اهدای مگا", emoji_key="btn_chest_mega", style=CONFIRM, callback_data=f"adm_chest_give:{target_id}:mega"),
        ],
        [back_btn(f"admin_userback:{target_id}", "بازگشت به اطلاعات کاربر")],
    ]
    return InlineKeyboardMarkup(rows)


async def adm_chest_grant_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = int(query.data.split(":")[1])
    try:
        user, chests = await run_db(_chest_grant_data_sync, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text = _render_chest_grant_text(user, chests)
    kb = _render_chest_grant_keyboard(target_id)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _chest_give_sync(target_id: int, chest_type: str):
    user = User.objects.filter(id=target_id).first()
    if not user:
        raise GameError("کاربر یافت نشد.")
    from game.arena_chests import admin_grant_chest, get_user_chests
    chest = admin_grant_chest(user, chest_type)
    return user, chest, get_user_chests(user)


async def adm_chest_give_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    target_id = int(parts[1])
    chest_type = parts[2]
    try:
        user, chest, chests = await run_db(_chest_give_sync, target_id, chest_type)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from game.arena_chests import ARENA_CHEST_TIERS
    cfg = ARENA_CHEST_TIERS.get(chest_type, {})
    await query.answer(f"✅ جعبه {cfg.get('name', chest_type)} با موفقیت به جایگاه {chest.slot} اهدا شد!", show_alert=True)
    text = _render_chest_grant_text(user, chests)
    kb = _render_chest_grant_keyboard(target_id)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


async def preview_emoji_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """'گزینه تست' — shows a realistic sample card rendered with the current live
    emoji set (custom or default), plus every key grouped by category so it's easy
    to spot which ones are still default and which are already customized."""
    if not _is_admin(update):
        return

    lines = [
        f"{get_emoji('search')} <b>پیش‌نمایش نمونه</b> (شبیه کارت موجود واقعی):\n",
        f"{get_emoji('creature')} <b>Pyrofang</b>  <code>#1</code>",
        f"{constants.element_label('fire')} · سطح 5",
        "",
        f"{get_emoji('hp')} 90   {get_emoji('atk')} 24   {get_emoji('def')} 18   "
        f"{get_emoji('spd')} 15   {get_emoji('poison')} 3",
        f"{get_emoji('wings')} بال 2 · {get_emoji('def')} زره 1 · {get_emoji('fangs')} نیش 3",
        "",
        f"{get_emoji('energy')} 38/50",
        f"{get_emoji('coin')} 850   {get_emoji('dna')} 40",
        "",
        "━━━━━━━━━━━━━━",
        "📋 <b>همه‌ی کلیدها به تفکیک دسته</b> (اگه پرمیوم تنظیم کرده باشی همینجا می‌بینیش):",
    ]
    # The key list goes out in chunks AFTER the sample card: all keys in one message is
    # ~7,000 characters and 500+ entities, far past Telegram's 4096 / 100-per-message
    # caps — it could not be sent at all, let alone render every emoji as Premium.
    chunks: list[list[str]] = [[]]
    for cat, cat_label in CATEGORY_LABELS.items():
        chunks[-1].append(f"\n<b>{cat_label}</b>")
        for key, (label, _default, key_cat) in EMOJI_DEFS.items():
            if key_cat != cat:
                continue
            if len(chunks[-1]) >= _PREVIEW_KEYS_CHUNK:
                chunks.append([])
            chunks[-1].append(f"{get_emoji(key)} {label} (<code>{key}</code>)")

    kb = InlineKeyboardMarkup([[back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")]])
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)
    for i, chunk in enumerate(chunks):
        await update.effective_message.reply_text(
            "\n".join(chunk).strip(), parse_mode="HTML", reply_markup=kb if i == len(chunks) - 1 else None
        )


# each key line carries 2 entities (its emoji + the <code> key), so 40 lines stay under 100
_PREVIEW_KEYS_CHUNK = 40


def _all_premium_emoji_entries_sync():
    """The DISTINCT premium custom-emoji SET for the theme keys — the per-key text-emoji
    overrides + the button-emoji overrides. Excludes the bulk glyph-coupling pack (keys
    prefixed «g:», the whole imported emoji pack), which the owner doesn't want dumped;
    this is the ~200 they actually configured. As (custom_emoji_id, placeholder)."""
    from bio_lab.models import ButtonEmojiOverride, EmojiOverride

    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    text_keyed = EmojiOverride.objects.exclude(key__startswith="g:")  # skip the glyph pack
    for o in list(text_keyed) + list(ButtonEmojiOverride.objects.all()):
        cid = (o.custom_emoji_id or "").strip()
        if cid and cid not in seen:
            seen.add(cid)
            out.append((cid, (o.placeholder or "🔹")[:16]))
    return out


# A single message renders every custom emoji as Premium only up to Telegram's cap;
# beyond it the extras silently fall back to their plain placeholder. The multi-message
# option chunks well under that so EVERY emoji shows as its Premium graphic.
_EMOJI_WALL_CHUNK = 50


def _emoji_wall(chunk) -> str:
    return "".join(f'<tg-emoji emoji-id="{cid}">{ph}</tg-emoji>' for cid, ph in chunk)


async def _send_all_emojis(update: Update, context: ContextTypes.DEFAULT_TYPE, *, single: bool) -> None:
    if not _is_admin(update):
        return
    import asyncio

    entries = await run_db(_all_premium_emoji_entries_sync)
    if not entries:
        await update.effective_message.reply_text("هنوز هیچ ایموجی پرمیومی تنظیم نشده.")
        return
    chat_id = update.effective_chat.id
    total = len(entries)
    if single:
        # everything at once — may hit Telegram's per-message cap (then some render as
        # their plain placeholder, or it errors → use the multi-message option instead).
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"🖼 <b>همه‌ی ایموجی‌های ست‌شده</b> (<code>{total}</code>)\n" + _emoji_wall(entries),
                parse_mode="HTML",
            )
        except TelegramError as exc:
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"⚠️ توی یک پیام جا نشد ({exc}).\nاز دکمه‌ی «در چند پیام» استفاده کن.",
            )
        return
    for i in range(0, total, _EMOJI_WALL_CHUNK):
        chunk = entries[i:i + _EMOJI_WALL_CHUNK]
        header = f"🖼 <b>ایموجی‌های ست‌شده</b> — <code>{i + 1}–{i + len(chunk)}/{total}</code>\n"
        try:
            await context.bot.send_message(chat_id=chat_id, text=header + _emoji_wall(chunk), parse_mode="HTML")
        except TelegramError as exc:
            await context.bot.send_message(chat_id=chat_id, text=f"⚠️ بخش {i + 1} ارسال نشد: {exc}")
        await asyncio.sleep(0.3)


async def all_emojis_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«همه ایموجی‌ها در یک پیام» — all configured Premium emojis in ONE message."""
    await _send_all_emojis(update, context, single=True)


async def all_emojis_multi_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fallback: the same set split across several messages (all render as Premium)."""
    await _send_all_emojis(update, context, single=False)


AWAITING_FORCE_JOIN_KEY = "awaiting_force_join"


def _parse_chat_identifier(raw: str):
    """Turn admin text into a get_chat() argument: '@username', a numeric chat_id, or a
    public t.me/username link → '@username'. Returns None for anything unusable (e.g. a
    private t.me/+invite, which get_chat can't resolve — the admin must send the id)."""
    import re

    raw = (raw or "").strip()
    if not raw:
        return None
    if raw.startswith("@"):
        return raw
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    m = re.search(r"t\.me/(?:@)?([A-Za-z0-9_]{4,})/?$", raw)
    if m:
        return "@" + m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_]{4,}", raw):
        return "@" + raw
    return None


def _fj_icon(channel) -> str:
    return {"group": "👥", "bot": "🤖"}.get(getattr(channel, "kind", "channel"), "📡")


def _fj_kind_label(channel) -> str:
    return {"group": "گروه", "bot": "ربات"}.get(getattr(channel, "kind", "channel"), "کانال")


def _mask_key(key: str | None) -> str:
    key = key or ""
    return f"{key[:4]}…{key[-4:]}" if len(key) > 10 else "****"


def _channel_card(channel) -> str:
    limit = "♾ نامحدود" if channel.expires_at is None else f"⏳ تا {channel.expires_at.strftime('%Y-%m-%d %H:%M')}"
    reward_parts = []
    if channel.reward_coins:
        reward_parts.append(f"{channel.reward_coins} {get_emoji('coin')}")
    if channel.reward_dna:
        reward_parts.append(f"{channel.reward_dna} {get_emoji('dna')}")
    if channel.reward_diamonds:
        reward_parts.append(f"{channel.reward_diamonds} {get_emoji('diamond')}")
    reward = f"🎁 {' + '.join(reward_parts)}" if reward_parts else f"{get_emoji('gift')} بدون جایزه"
    handle = f"@{channel.username}" if channel.username else str(channel.chat_id)
    link_line = f"🔗 لینک: {channel.invite_link}" if channel.invite_link else "🔗 لینک: <i>تنظیم نشده</i>"
    if getattr(channel, "kind", "channel") == "bot":
        return (
            f"🤖 <b>{channel.title or handle}</b> (ربات · {handle})\n"
            f"{limit}\n{reward}\n{link_line}\n"
            f"🌐 API: <code>{channel.api_url}</code>\n🔑 کلید: <code>{_mask_key(channel.api_key)}</code>\n\n"
            "<i>بازیکن تا اون ربات رو استارت نکنه (و بلاکش نکرده باشه) نمی‌تونه بازی کنه. اگه API جواب نده، "
            "کسی پشت در نمی‌مونه. با «🔗 لینک عضویت» می‌تونی لینک استارت با کد دعوت بذاری.</i>"
        )
    return (
        f"{_fj_icon(channel)} <b>{channel.title or handle}</b> ({_fj_kind_label(channel)} · {handle})\n"
        f"{limit}\n{reward}\n{link_line}\n\n"
        f"<i>یادت باشه بات رو ادمینِ همین {_fj_kind_label(channel)} کنی، وگرنه نمی‌تونه عضویت رو چک کنه. "
        "برای گروه/کانالِ خصوصی حتماً «🔗 لینک عضویت» رو ست کن تا دکمه‌ی عضویت کار کنه.</i>"
    )


def _channel_manage_keyboard(channel_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            # one-tap durations + permanent
            [
                btn("۱ ساعت", style=ADMIN, callback_data=f"fj_durq:{channel_id}:1"),
                btn("۱ روز", style=ADMIN, callback_data=f"fj_durq:{channel_id}:24"),
                btn("۲ روز", style=ADMIN, callback_data=f"fj_durq:{channel_id}:48"),
            ],
            [
                btn("۷ روز", style=ADMIN, callback_data=f"fj_durq:{channel_id}:168"),
                btn("♾ دائمی", style=ADMIN, callback_data=f"fj_unlim:{channel_id}"),
                btn("⏳ دلخواه", style=ADMIN, callback_data=f"fj_dur:{channel_id}"),
            ],
            [
                btn(f"{get_emoji('gift')} تنظیم جایزه", style=CONFIRM, callback_data=f"fj_reward:{channel_id}"),
                btn("🔗 لینک عضویت", style=ADMIN, callback_data=f"fj_link:{channel_id}"),
            ],
            [btn("حذف", emoji_key="btn_delete", style=DANGER, callback_data=f"fj_rm:{channel_id}")],
            [back_btn("admin_menu:force_join", "بازگشت به لیست")],
        ]
    )


async def force_join_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    channels = await run_db(list_channels)
    text = f"{get_emoji('settings')} <b>گروه‌ها و کانال‌های جوین اجباری</b>\n\n"
    rows = []
    if not channels:
        text += "<i>هنوز هیچ گروه/کانالی اضافه نشده.</i>"
    else:
        text += "برای مدیریت هرکدوم روش بزن:"
        for ch in channels:
            handle = f"@{ch.username}" if ch.username else str(ch.chat_id)
            rows.append(
                [btn(f"{_fj_icon(ch)} {ch.title or handle}", style=LIST, callback_data=f"fj_manage:{ch.id}")]
            )
    rows.append([btn("افزودن گروه/کانال", emoji_key="btn_confirm", style=CONFIRM, callback_data="fj_add")])
    rows.append([btn("افزودن ربات (API)", emoji_key="btn_confirm", style=CONFIRM, callback_data="fj_addbot")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    kb = InlineKeyboardMarkup(rows)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def force_join_add_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data[AWAITING_FORCE_JOIN_KEY] = {"action": "add_channel"}
    await query.answer()
    await safe_edit_message_text(query,
        f"{get_emoji('poison')} <b>افزودن جوین اجباری</b>\n\n"
        "یکی از این‌ها رو بفرست:\n"
        "• برای <b>کانال</b>: یه پیام رو مستقیم از خودِ کانال <b>فوروارد</b> کن.\n"
        "• برای <b>گروه</b> یا کانالِ عمومی: آی‌دی عددی (مثل <code>-1001234567890</code>) یا "
        "<code>@username</code> یا لینکِ <code>t.me/...</code> رو بفرست.\n\n"
        "<i>بات باید عضو/ادمینِ اون گروه یا کانال باشه تا بتونه عضویت رو چک کنه. "
        "برای گروهِ خصوصی، بعد از افزودن «🔗 لینک عضویت» رو هم ست کن.</i>",
        parse_mode="HTML",
    )


async def force_join_add_bot_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data[AWAITING_FORCE_JOIN_KEY] = {"action": "add_bot"}
    await query.answer()
    await safe_edit_message_text(query,
        "🤖 <b>افزودن ربات به جوین اجباری</b>\n\n"
        "بازیکن تا اون ربات رو استارت نکنه نمی‌تونه بازی کنه؛ ربات از API خودِ اون ربات می‌پرسه.\n\n"
        "این سه تا رو توی <b>یه پیام، هر کدوم یه خط</b> بفرست:\n"
        "1️⃣ یوزرنیم ربات: <code>@SomeBot</code>\n"
        "2️⃣ آدرس API: <code>https://example.com/api/v1/users/started</code>\n"
        "3️⃣ کلید API\n\n"
        "<i>قبل از ذخیره یه بار API رو با آی‌دی خودت تست می‌کنم. بعد از فرستادن، پیامت رو پاک کن تا کلید توی چت نمونه.</i>",
        parse_mode="HTML",
    )


async def force_join_manage_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    channels = {c.id: c for c in await run_db(list_channels)}
    channel = channels.get(channel_id)
    if channel is None:
        await query.answer("این کانال دیگه پیدا نشد.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query,
        _channel_card(channel), parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel_id)
    )


async def force_join_duration_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    context.user_data[AWAITING_FORCE_JOIN_KEY] = {"action": "set_duration", "channel_id": channel_id}
    await query.answer()
    await safe_edit_message_text(query,
        "⏳ چند ساعت معتبر باشه؟ یه عدد بفرست (مثلاً <code>24</code>).", parse_mode="HTML"
    )


async def force_join_duration_quick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """One-tap durations (fj_durq:<id>:<hours>) — no typing needed."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, channel_id, hours = query.data.split(":")
    channel_id, hours = int(channel_id), int(hours)
    try:
        channel = await run_db(set_duration, channel_id, hours if hours > 0 else None)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("⏳ مدت تنظیم شد.")
    await safe_edit_message_text(query,
        _channel_card(channel), parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel_id)
    )


async def force_join_link_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«🔗 لینک عضویت» — ask for the invite link (needed for private groups)."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    context.user_data[AWAITING_FORCE_JOIN_KEY] = {"action": "set_invite_link", "channel_id": channel_id}
    await query.answer()
    await safe_edit_message_text(query,
        "🔗 لینکِ عضویتِ گروه/کانال رو بفرست (مثل <code>https://t.me/+AbCdEf</code> برای گروهِ خصوصی، "
        "یا <code>https://t.me/username</code>). این لینک روی دکمه‌ی «عضویت» برای کاربرا نشون داده می‌شه.",
        parse_mode="HTML",
    )


async def force_join_unlimited_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    try:
        channel = await run_db(set_duration, channel_id, None)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("♾ نامحدود شد.")
    await safe_edit_message_text(query,
        _channel_card(channel), parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel_id)
    )


async def force_join_reward_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    context.user_data[AWAITING_FORCE_JOIN_KEY] = {"action": "set_reward", "channel_id": channel_id}
    await query.answer()
    await safe_edit_message_text(query,
        f"🎁 سه عدد بفرست با فاصله: {get_emoji('coin')} طلا، {get_emoji('dna')} دی‌ان‌ای، {get_emoji('diamond')} الماس\n"
        "(مثلاً <code>50 5 2</code> — برای بدون جایزه بنویس <code>0 0 0</code>).",
        parse_mode="HTML",
    )


async def force_join_remove_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    keyboard = InlineKeyboardMarkup(
        [
            [
                btn("بله، حذف کن", emoji_key="btn_delete", style=DANGER, callback_data=f"fj_rm_confirm:{channel_id}"),
                btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data=f"fj_manage:{channel_id}"),
            ]
        ]
    )
    await query.answer()
    await safe_edit_message_text(query,
        "مطمئنی این کانال از لیست جوین اجباری حذف بشه؟ دیگه اجباری نخواهد بود.", reply_markup=keyboard
    )


async def force_join_remove_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    channel_id = int(query.data.split(":")[1])
    await run_db(remove_channel, channel_id)
    await query.answer("🔴 حذف شد.")
    await force_join_panel(update, context)
    try:
        from game import ops_hub

        await ops_hub.send_text(
            context.bot, "forcejoin",
            f"🗑 <b>جوین اجباری حذف شد</b>\n<code>{channel_id}</code>",
        )
    except Exception:  # noqa: BLE001
        pass


async def capture_force_join_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    awaiting = context.user_data.pop(AWAITING_FORCE_JOIN_KEY, None)
    if awaiting is None:
        return
    message = update.effective_message
    action = awaiting["action"]

    if action == "add_channel":
        origin = message.forward_origin
        if isinstance(origin, MessageOriginChannel):
            chat = origin.chat
            kind = "channel"
            invite = f"https://t.me/{chat.username}" if chat.username else None
        else:
            raw = (message.text or "").strip()
            ident = _parse_chat_identifier(raw)
            if ident is None:
                context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting  # keep waiting
                await message.reply_text(
                    f"{get_emoji('warning')} یا یه پیام رو از خودِ کانال فوروارد کن، یا آی‌دی عددی (مثل "
                    "<code>-1001234567890</code>) / <code>@username</code> / لینک عمومیِ t.me رو بفرست. "
                    "برای گروهِ خصوصی، آی‌دی عددیش رو بده.",
                    parse_mode="HTML",
                )
                return
            try:
                chat = await context.bot.get_chat(ident)
            except TelegramError as exc:
                context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting
                await message.reply_text(
                    f"⚠️ نتونستم پیداش کنم ({exc}). مطمئن شو بات عضو/ادمینِ اون گروه یا کانال هست و "
                    "آی‌دی/یوزرنیم درسته."
                )
                return
            kind = "group" if chat.type in ("group", "supergroup") else "channel"
            invite = getattr(chat, "invite_link", None) or (f"https://t.me/{chat.username}" if chat.username else None)
            if invite is None and raw.startswith("http"):
                invite = raw  # a t.me/+... private link the admin pasted
        channel = await run_db(add_channel, chat.id, chat.username, chat.title, kind, invite)
        await message.reply_text(
            f"{get_emoji('confirm')} {_fj_kind_label(channel)} اضافه شد!\n\n" + _channel_card(channel),
            parse_mode="HTML",
            reply_markup=_channel_manage_keyboard(channel.id),
        )
        try:
            from game import ops_hub

            title = html.escape(channel.title or channel.username or str(channel.chat_id))
            await ops_hub.send_text(
                context.bot, "forcejoin",
                f"📣 <b>جوین اجباری اضافه شد</b>\n"
                f"{_fj_kind_label(channel)} · {title}\n"
                f"<code>{channel.chat_id}</code>",
            )
        except Exception:  # noqa: BLE001
            pass
        return

    if action == "add_bot":
        import re

        from game.force_join import add_bot, test_bot_api

        lines = [ln.strip() for ln in (message.text or "").splitlines() if ln.strip()]
        username = next((m.group(1) for ln in lines
                         if (m := re.fullmatch(r"(?:https?://)?(?:t\.me/|@)([A-Za-z0-9_]{4,}[Bb][Oo][Tt])/?", ln))), None)
        api_url = next((ln for ln in lines if re.fullmatch(r"https?://\S+", ln) and "t.me/" not in ln), None)
        api_key = next((ln for ln in lines if re.fullmatch(r"[A-Za-z0-9_\-]{16,}", ln)), None)
        if not (username and api_url and api_key):
            context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting
            missing = [n for n, v in (("یوزرنیم ربات (@...bot)", username), ("آدرس API (https://...)", api_url),
                                       ("کلید API", api_key)) if not v]
            await message.reply_text(f"{get_emoji('warning')} اینا رو پیدا نکردم: " + "، ".join(missing)
                                     + "\nهر سه تا رو توی یه پیام، هر کدوم یه خط بفرست.")
            return
        err = await test_bot_api(api_url, api_key, update.effective_user.id)
        if err:
            context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} API جواب درست نداد: {html.escape(str(err))}\n"
                                     "آدرس و کلید رو چک کن و دوباره بفرست.", parse_mode="HTML")
            return
        title = f"@{username}"
        try:
            title = (await context.bot.get_chat(f"@{username}")).first_name or title
        except Exception:  # noqa: BLE001 — the name is cosmetic; «@username» will do
            pass
        channel = await run_db(add_bot, username, title, api_url, api_key)
        try:   # the key should not sit in the chat
            await message.delete()
        except TelegramError:
            pass
        await message.reply_text(
            f"{get_emoji('confirm')} ربات اضافه شد و API تست شد!\n\n" + _channel_card(channel),
            parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel.id),
        )
        return

    if action == "set_invite_link":
        channel_id = awaiting["channel_id"]
        link = (message.text or "").strip()
        if link.startswith("@"):
            link = "https://t.me/" + link[1:]
        if not (link.startswith("http") or link.startswith("t.me/")):
            context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه لینک معتبر بفرست، مثل <code>https://t.me/+AbCdEf</code>.", parse_mode="HTML")
            return
        try:
            channel = await run_db(set_invite_link, channel_id, link)
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            _channel_card(channel), parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel_id)
        )
        return

    if action == "set_duration":
        channel_id = awaiting["channel_id"]
        text = (message.text or "").strip()
        if text in ("نامحدود", "∞", "0"):
            hours = None
        elif text.isdigit() and int(text) > 0:
            hours = int(text)
        else:
            context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد مثبت بفرست (ساعت)، یا بنویس «نامحدود».", parse_mode="HTML")
            return
        try:
            channel = await run_db(set_duration, channel_id, hours)
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            _channel_card(channel), parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel_id)
        )
        return

    if action == "set_reward":
        channel_id = awaiting["channel_id"]
        parts = (message.text or "").split()
        # accept 2 numbers too, so the old "gold دی‌ان‌ای" muscle memory still works
        if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
            context.user_data[AWAITING_FORCE_JOIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} سه عدد با فاصله بفرست، مثلاً: <code>50 5 2</code>", parse_mode="HTML"
            )
            return
        coins, dna = int(parts[0]), int(parts[1])
        diamonds = int(parts[2]) if len(parts) == 3 else 0
        try:
            channel = await run_db(set_reward, channel_id, coins, dna, diamonds)
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            _channel_card(channel), parse_mode="HTML", reply_markup=_channel_manage_keyboard(channel_id)
        )
        return


AWAITING_ADMIN_KEY = "awaiting_admin_input"
AWAITING_RESTORE_KEY = "awaiting_restore_file"  # owner is expected to upload a backup .json.gz

# ── button icons (separate registry from the message-body emoji above) ─────────
BTN_EMOJI_CAT_PREFIX = "btnemoji_cat:"
BTN_EMOJI_KEY_PREFIX = "btnemoji_key:"
BTN_EMOJI_BACK = "btnemoji_back"
BTN_EMOJI_CLEAR_PREFIX = "btnemoji_clear:"
AWAITING_BUTTON_EMOJI_KEY = "awaiting_button_emoji_key"


def _btn_emoji_category_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        btn(f"{label} ({s_cnt}/{tot})", style=ADMIN, callback_data=f"{BTN_EMOJI_CAT_PREFIX}{cat}")
        for cat, label in BUTTON_CATEGORY_LABELS.items()
        for s_cnt, tot in [button_category_stats(cat)]
    ]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return InlineKeyboardMarkup(rows)


def _btn_emoji_key_keyboard(category: str) -> InlineKeyboardMarkup:
    keys = [k for k, c in BUTTON_CATEGORY_OF.items() if c == category]
    # emoji_key=k makes each button PREVIEW its own current premium icon (or the
    # unicode fallback if none set) — so you see exactly what the button will look like
    buttons = [btn(BUTTON_EMOJI_KEYS[k], emoji_key=k, style=LIST, callback_data=f"{BTN_EMOJI_KEY_PREFIX}{k}") for k in keys]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([back_btn(BTN_EMOJI_BACK, "بازگشت به دسته‌ها")])
    return InlineKeyboardMarkup(rows)


def _btn_emoji_category_caption(category: str) -> str:
    """List every button in a category with its CURRENT emoji rendered inline, so the
    owner can see at a glance what's set (premium) vs still on the unicode default."""
    from game.button_emoji import BUTTON_EMOJI_DEFS, get_button_icon

    s_cnt, tot = button_category_stats(category)
    lines = [f"{BUTTON_CATEGORY_LABELS[category]} ({s_cnt}/{tot} تنظیم شده)", "", "<b>ایموجی فعلی هر دکمه:</b>"]
    marks = _status_marks(tot)
    for k, (label, glyph, cat) in BUTTON_EMOJI_DEFS.items():
        if cat != category:
            continue
        icon = get_button_icon(k)
        if icon:
            lines.append(f'<tg-emoji emoji-id="{icon}">{glyph}</tg-emoji> {label} — {marks[0]}پرمیوم')
        else:
            lines.append(f"{glyph} {label} — {marks[1]}پیش‌فرض")
    lines.append("\nکدوم دکمه رو می‌خوای عوض کنی؟ (ایموجی روی خودِ دکمه‌ها هم پیش‌نمایششه)")
    return "\n".join(lines)


async def button_emoji_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s_cnt, tot = button_category_stats()
    lines = [
        "🎛 <b>ایموجی دکمه‌ها</b>",
        "اینجا ایموجی پرمیومی که <b>روی خودِ دکمه‌ها</b> نشون داده می‌شه رو تنظیم می‌کنی — "
        "جدا از «🎨 ایموجی متن‌ها» که برای متن پیام‌هاست.\n",
        f"<b>الان {s_cnt} از {tot} دکمه ایموجی پرمیوم داره.</b>",
        "\n<blockquote>هر دکمه فقط <b>یک</b> ایموجی می‌گیره که قبل از متنش می‌شینه. "
        "روی کلاینت‌های خیلی قدیمی ممکنه نمایش داده نشه، برای همین ایموجی معمولی هم توی متن دکمه می‌مونه.</blockquote>",
    ]
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=_btn_emoji_category_keyboard())
    else:
        await update.effective_message.reply_text(
            "\n".join(lines), parse_mode="HTML", reply_markup=_btn_emoji_category_keyboard()
        )


async def btn_emoji_category_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data.pop(AWAITING_BUTTON_EMOJI_KEY, None)
    category = query.data[len(BTN_EMOJI_CAT_PREFIX) :]
    if category not in BUTTON_CATEGORY_LABELS:
        await query.answer("دسته نامعتبره.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        _btn_emoji_category_caption(category),
        parse_mode="HTML",
        reply_markup=_btn_emoji_key_keyboard(category),
    )


async def btn_emoji_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data.pop(AWAITING_BUTTON_EMOJI_KEY, None)
    await query.answer()
    await safe_edit_message_text(
        query, "🎛 یه دسته انتخاب کن:", parse_mode="HTML", reply_markup=_btn_emoji_category_keyboard()
    )


def _current_button_emoji_sync(key: str):
    """The premium emoji currently SET for a button key → (custom_emoji_id, placeholder),
    or None when it's unset (still on the default glyph). Queries the DB directly
    (authoritative) rather than the in-memory icon cache."""
    from bio_lab.models import ButtonEmojiOverride
    from game.button_emoji import BUTTON_EMOJI_DEFS

    o = ButtonEmojiOverride.objects.filter(key=key).first()
    if o is None or not o.custom_emoji_id:
        return None
    glyph = o.placeholder
    if not glyph:
        defs = BUTTON_EMOJI_DEFS.get(key)
        glyph = defs[1] if defs else "🔘"
    return (o.custom_emoji_id, glyph)


async def btn_emoji_key_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    key = query.data[len(BTN_EMOJI_KEY_PREFIX) :]
    if key not in BUTTON_EMOJI_KEYS:
        await query.answer("این دکمه دیگه وجود نداره.", show_alert=True)
        return

    context.user_data[AWAITING_BUTTON_EMOJI_KEY] = key
    # capture_owner_text_reply checks the text-emoji prompt (and the other admin forms)
    # BEFORE this one — a stale one would swallow the emoji and theme the wrong thing
    for other in ("awaiting_emoji_key", AWAITING_ADMIN_KEY, AWAITING_FORCE_JOIN_KEY):
        context.user_data.pop(other, None)
    await query.answer()
    current = await run_db(_current_button_emoji_sync, key)
    cur_line = (f"ایموجی فعلی: <tg-emoji emoji-id=\"{current[0]}\">{current[1]}</tg-emoji>"
                if current else "ایموجی فعلی: <b>تنظیم نشده</b>")
    cat = BUTTON_CATEGORY_OF.get(key)
    rows = [
        [btn("برگشت به پیش‌فرض", emoji_key="btn_delete", style=DANGER,
             callback_data=f"{BTN_EMOJI_CLEAR_PREFIX}{key}")],
    ]
    if cat is not None:
        rows.append([back_btn(f"{BTN_EMOJI_CAT_PREFIX}{cat}", "↩️ بازگشت به این دسته")])
    rows.append([back_btn(BTN_EMOJI_BACK, f"{get_emoji('cancel')} لغو و بازگشت به دسته‌ها")])
    keyboard = InlineKeyboardMarkup(rows)

    await safe_edit_message_text(
        query,
        f"{cur_line}\n\n"
        f"👌 حالا فقط <b>ایموجی پرمیوم</b> جدیدِ دکمه‌ی «{BUTTON_EMOJI_KEYS[key]}» رو بفرست "
        "(تک و تنها، از کیبورد ایموجی پرمیوم تلگرام).\n\n"
        "یا از دکمه‌های زیر برای پاک کردن، لغو و بازگشت استفاده کن:",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def btn_emoji_clear_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    key = query.data[len(BTN_EMOJI_CLEAR_PREFIX) :]
    removed = await run_db(clear_button_emoji, key)
    context.user_data.pop(AWAITING_BUTTON_EMOJI_KEY, None)
    await query.answer("↩️ به پیش‌فرض برگشت." if removed else "چیزی تنظیم نشده بود.")
    cat = BUTTON_CATEGORY_OF.get(key)
    if cat in BUTTON_CATEGORY_LABELS:
        await safe_edit_message_text(
            query,
            _btn_emoji_category_caption(cat),
            parse_mode="HTML",
            reply_markup=_btn_emoji_key_keyboard(cat),
        )
    else:
        await safe_edit_message_text(
            query, "🎛 یه دسته انتخاب کن:", parse_mode="HTML", reply_markup=_btn_emoji_category_keyboard()
        )


async def capture_button_emoji_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    key = context.user_data.pop(AWAITING_BUTTON_EMOJI_KEY, None)
    if key is None:
        return
    message = update.effective_message
    extracted = _extract_custom_emoji(message)
    if extracted is None:
        context.user_data[AWAITING_BUTTON_EMOJI_KEY] = key  # keep waiting
        cat = BUTTON_CATEGORY_OF.get(key)
        rows = []
        if cat is not None:
            rows.append([back_btn(f"{BTN_EMOJI_CAT_PREFIX}{cat}", "↩️ بازگشت به این دسته")])
        rows.append([back_btn(BTN_EMOJI_BACK, f"{get_emoji('cancel')} لغو و بازگشت به دسته‌ها")])
        await message.reply_text(
            f"{get_emoji('warning')} توی این پیام ایموجی پرمیومی پیدا نکردم. یه ایموجی پرمیوم تک و تنها بفرست.",
            reply_markup=InlineKeyboardMarkup(rows), parse_mode="HTML",
        )
        return

    custom_emoji_id, placeholder = extracted
    await run_db(set_button_emoji, key, custom_emoji_id, placeholder)
    from game.button_emoji import BUTTON_CATEGORY_OF

    cat = BUTTON_CATEGORY_OF.get(key)
    rows = [[btn("نمونه", emoji_key=key, style=PRIMARY, callback_data="btnemoji_noop")]]
    # a back button so the owner drops straight back into the same emoji category to set
    # the next one, instead of dead-ending on the sample
    if cat is not None:
        rows.append([back_btn(f"{BTN_EMOJI_CAT_PREFIX}{cat}", "بازگشت به ایموجی‌ها")])
    else:
        rows.append([back_btn(BTN_EMOJI_BACK, "بازگشت به دسته‌ها")])
    await message.reply_text(
        f"{get_emoji('confirm')} ایموجی دکمه‌ی «{BUTTON_EMOJI_KEYS[key]}» تنظیم شد.\n"
        "یه نمونه از همون دکمه 👇",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def btn_emoji_noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer("این فقط یه نمونه‌ست 🙂")


async def user_manage_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "user_search"}
    await update.effective_message.reply_text(
        f"{get_emoji('profile')} آیدی عددی، @یوزرنیم یا بخشی از اسم بازیکن رو بفرست:", parse_mode="HTML"
    )


def _user_row_button(row: dict):
    flag = "🚫 " if row["banned"] else ""
    return btn(
        f"{flag}{row['name']} — 🏆{row['cup']} · 💰{row['coins']}",
        style=ADMIN, callback_data=f"admin_uinfo:{row['id']}",
    )


def _users_browse_render(data: dict) -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"👥 <b>کاربران</b> (صفحه {data['page'] + 1}، جمعاً {data['total']})"]
    rows = [[_user_row_button(u)] for u in data["users"]]
    nav = []
    if data["has_prev"]:
        nav.append(btn("◀️ قبلی", style=ADMIN, callback_data=f"admin_users:{data['page'] - 1}"))
    if data["has_next"]:
        nav.append(btn("بعدی ▶️", style=ADMIN, callback_data=f"admin_users:{data['page'] + 1}"))
    if nav:
        rows.append(nav)
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def users_browse_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    page = 0
    data_str = update.callback_query.data if update.callback_query else ""
    if data_str.startswith("admin_users:"):
        page = int(data_str.split(":")[1])
    data = await run_db(list_users_page, page)
    text, keyboard = _users_browse_render(data)
    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


def _user_open_sync(target_id: int):
    return user_info(str(target_id))


async def user_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = int(query.data.split(":")[1])
    try:
        data = await run_db(_user_open_sync, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    user = data["user"]
    text = _user_info_text(data)
    keyboard = _user_manage_keyboard(user.id, user.is_banned)
    try:
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
    except TelegramError:
        # editing the results message can fail (too old, not modifiable, parse edge
        # case) — never leave the owner staring at a dead button; post a fresh card
        # and record why so the underlying cause is visible.
        logger.exception("user_open edit failed for target %s; falling back to new message", target_id)
        try:
            await query.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)
        except TelegramError:
            logger.exception("user_open fallback send also failed for target %s", target_id)
            await query.answer("نمایش این کاربر با خطا خورد — لاگ رو چک کن.", show_alert=True)


def _autogift_view() -> tuple[str, InlineKeyboardMarkup]:
    from django.utils import timezone

    from game import autogift

    cfg = autogift.get()
    nxt = autogift.next_run_at(cfg)
    lines = [
        f"{get_emoji('gift')} <b>شارژ همگانی خودکار</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "<blockquote>هر چند روز یک‌بار، به <b>همه‌ی کاربران</b> خودکار طلا و دی‌ان‌ای داده می‌شه. "
        "بی‌صداست: هیچ پیامی برای کسی فرستاده نمی‌شه.</blockquote>",
        f"وضعیت: <b>{'روشن ✅' if cfg.enabled else 'خاموش ❌'}</b>",
        f"⏱ هر <b>{cfg.interval_days}</b> روز",
        f"{get_emoji('coin')} طلا: <code>{cfg.coins:,}</code> · {get_emoji('dna')} دی‌ان‌ای: <code>{cfg.dna:,}</code>"
        + (f" · {get_emoji('diamond')} الماس: <code>{cfg.diamonds:,}</code>" if cfg.diamonds else ""),
    ]
    if cfg.last_at:
        lines.append(f"📅 آخرین شارژ: <code>{timezone.localtime(cfg.last_at):%Y-%m-%d %H:%M}</code> (تا حالا {cfg.runs} بار)")
    if cfg.enabled and nxt:
        lines.append(f"⏭ شارژ بعدی: <code>{timezone.localtime(nxt):%Y-%m-%d %H:%M}</code>")
    kb = InlineKeyboardMarkup([
        [btn("خاموش کن" if cfg.enabled else "روشن کن", style=DANGER if cfg.enabled else ADMIN,
             callback_data="admin_menu:autogift_toggle")],
        [btn("مقدار و فاصله", emoji_key="btn_settings", style=ADMIN, callback_data="admin_menu:autogift_set")],
        [back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")],
    ])
    return "\n".join(lines), kb


async def autogift_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    text, kb = await run_db(_autogift_view)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def autogift_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    from game import autogift

    try:
        await run_db(autogift.toggle)
    except GameError as exc:
        await update.effective_message.reply_text(alert_text(exc, 3500))
        return
    await autogift_panel(update, context)


# ── «استارت ربات» flag of the public /api/started/ gate ───────────────────────
def _gate_counts() -> tuple[int, int]:
    return User.objects.filter(started_gate=True).count(), User.objects.count()


def _gate_reset_sync() -> int:
    """Everyone back to «not started» — only the flag the advertiser API reads; no game data."""
    return User.objects.filter(started_gate=True).update(started_gate=False)


async def gate_reset_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    started, total = await run_db(_gate_counts)
    text = "\n".join([
        "♻️ <b>ریست «استارت ربات» (API)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "آدرس <code>/api/started/</code> به ربات‌های دیگه می‌گه یه کاربر این ربات رو استارت کرده یا نه.",
        "",
        f"✅ الان «استارت‌کرده» حساب می‌شن: <code>{started:,}</code>",
        f"👥 کل کاربرها: <code>{total:,}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "با ریست، همه «استارت‌نکرده» می‌شن و هر کس باید دوباره <code>/start</code> بزنه تا تأیید بشه.",
        "<i>به هیچ داده‌ای از بازی (هیولا، طلا، سطح و …) دست نمی‌خوره و برگشت‌پذیر نیست.</i>",
    ])
    kb = InlineKeyboardMarkup([
        [btn("بله، ریست همه", emoji_key="btn_reset", style=DANGER, callback_data="admin_menu:gate_reset_do")],
        [back_btn("menu:admin", "بازگشت")],
    ])
    await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)


async def gate_reset_do(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    n = await run_db(_gate_reset_sync)
    logger.warning("started_gate reset by admin %s: %s users", update.effective_user.id, n)
    text = "\n".join([
        "✅ <b>ریست انجام شد</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"♻️ تعداد ریست‌شده: <code>{n:,}</code>",
        "از الان API فقط کسایی رو تأیید می‌کنه که دوباره <code>/start</code> بزنن.",
    ])
    await safe_edit_message_text(update.callback_query, text, parse_mode="HTML",
                                 reply_markup=InlineKeyboardMarkup([[back_btn("menu:admin", "بازگشت")]]))


def _app_errors_sync() -> str:
    import datetime

    from django.db.models import Count, Max

    from bio_lab.models import MiniAppError

    now = timezone.now()
    day = MiniAppError.objects.filter(created_at__gte=now - datetime.timedelta(days=1))
    week = MiniAppError.objects.filter(created_at__gte=now - datetime.timedelta(days=7))
    lines = [
        "🧯 <b>خطاهای مینی‌اپ و بات</b>", "━━━━━━━━━━━━━━━━━━━━",
        f"۲۴ ساعت اخیر: <code>{day.count()}</code> (سرور <code>{day.filter(kind='server').count()}</code> · صفحه <code>{day.filter(kind='client').count()}</code> · بات <code>{day.filter(kind='bot').count()}</code>)",
        f"۷ روز اخیر: <code>{week.count()}</code> · بازیکن‌های درگیر: <code>{week.exclude(user_id=None).values('user_id').distinct().count()}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    top = (week.values("kind", "message").annotate(n=Count("id"), last=Max("created_at"), users=Count("user_id", distinct=True))
           .order_by("-n")[:8])
    if not top:
        lines.append("✅ این هفته هیچ خطایی ثبت نشده.")
    for row in top:
        where = week.filter(kind=row["kind"], message=row["message"]).order_by("-id").values_list("where", flat=True).first() or ""
        mark = "🖥" if row["kind"] == "server" else ("🤖" if row["kind"] == "bot" else "📱")
        lines.append(f"{mark} <code>{row['n']}</code>× · {row['users']} نفر · "
                     f"{timezone.localtime(row['last']).strftime('%m/%d %H:%M')}")
        lines.append(f"<code>{html.escape(row['message'][:150])}</code>")
        if where.strip():
            lines.append(f"↳ {html.escape(where.strip()[:80])}")
    return "\n".join(lines)


async def _sub_discount_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.subdiscount import discount_panel

    await discount_panel(update, context)


async def _skin_sale_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.skins_admin import panel

    await panel(update, context)


async def _global_sale_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.globalsale_admin import sale_panel

    await sale_panel(update, context)


async def _discount_codes_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers.discount_admin import codes_panel

    await codes_panel(update, context)


async def app_errors_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    text = await run_db(_app_errors_sync)
    kb = InlineKeyboardMarkup([[btn("بروزرسانی", emoji_key="btn_recheck", style=ADMIN, callback_data="admin_menu:app_errors")],
                               [back_btn("menu:admin", "بازگشت")]])
    await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)


async def autogift_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "autogift_set"}
    await update.effective_message.reply_text(
        f"{get_emoji('gift')} <b>تنظیم شارژ خودکار</b>\n"
        "با فاصله بفرست: <code>روز طلا دی‌ان‌ای [الماس]</code>\n"
        "مثلاً <code>4 5000 200</code> یعنی هر ۴ روز، ۵٬۰۰۰ طلا و ۲۰۰ دی‌ان‌ای به همه.\n"
        "<i>اولین شارژ به اندازه‌ی همین فاصله بعد از الان انجام می‌شه.</i>",
        parse_mode="HTML",
    )


_GIFT_COIN_AMOUNTS = (1_000, 5_000, 10_000, 50_000, 100_000)
_GIFT_DNA_AMOUNTS = (100, 500, 1_000, 5_000, 10_000)
_GIFT_DIAMOND_AMOUNTS = (10, 50, 100, 250, 500)
_GIFT_COMBO_PRESETS = (
    (10_000, 100, 0),
    (20_000, 200, 10),
    (50_000, 500, 25),
)


def _gift_all_draft(context) -> dict:
    return context.user_data.setdefault("gift_all_draft", {
        "coins": 0, "dna": 0, "diamonds": 0, "note": "", "notify": True,
    })


def _gift_amount_label(coins: int, dna: int, diamonds: int) -> str:
    parts = []
    if coins:
        parts.append(f"{coins:,} طلا")
    if dna:
        parts.append(f"{dna:,} DNA")
    if diamonds:
        parts.append(f"{diamonds:,} الماس")
    return " + ".join(parts) or "بدون مقدار"


def _gift_all_home_text(draft: dict) -> str:
    return (
        f"{get_emoji('gift')} <b>هدیه به همه‌ی کاربران</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"الان: <b>{_gift_amount_label(int(draft['coins']), int(draft['dna']), int(draft['diamonds']))}</b>\n"
        "برای هر منبع یه دکمه بزن (جایگزین می‌شه)، یا «فور» برای تایپ دستی.\n"
        "بعد «ادامه» تا صفحه‌ی تأیید و متن اعلان."
    )


def _gift_all_home_kb(draft: dict) -> InlineKeyboardMarkup:
    rows = []
    rows.append([btn(
        f"🪙 طلا: {int(draft['coins']):,}" if draft["coins"] else "🪙 طلا: —",
        style=NAV, callback_data="gift_all:noop",
    )])
    rows.append([
        btn(f"{n:,}", style=ADMIN, callback_data=f"gift_all:set:coins:{n}")
        for n in _GIFT_COIN_AMOUNTS[:3]
    ])
    rows.append([
        btn(f"{n:,}", style=ADMIN, callback_data=f"gift_all:set:coins:{n}")
        for n in _GIFT_COIN_AMOUNTS[3:]
    ] + [btn("۰", style=DANGER, callback_data="gift_all:set:coins:0")])
    rows.append([btn(
        f"🧬 DNA: {int(draft['dna']):,}" if draft["dna"] else "🧬 DNA: —",
        style=NAV, callback_data="gift_all:noop",
    )])
    rows.append([
        btn(f"{n:,}", style=ADMIN, callback_data=f"gift_all:set:dna:{n}")
        for n in _GIFT_DNA_AMOUNTS[:3]
    ])
    rows.append([
        btn(f"{n:,}", style=ADMIN, callback_data=f"gift_all:set:dna:{n}")
        for n in _GIFT_DNA_AMOUNTS[3:]
    ] + [btn("۰", style=DANGER, callback_data="gift_all:set:dna:0")])
    rows.append([btn(
        f"💎 الماس: {int(draft['diamonds']):,}" if draft["diamonds"] else "💎 الماس: —",
        style=NAV, callback_data="gift_all:noop",
    )])
    rows.append([
        btn(f"{n:,}", style=ADMIN, callback_data=f"gift_all:set:diamonds:{n}")
        for n in _GIFT_DIAMOND_AMOUNTS[:3]
    ])
    rows.append([
        btn(f"{n:,}", style=ADMIN, callback_data=f"gift_all:set:diamonds:{n}")
        for n in _GIFT_DIAMOND_AMOUNTS[3:]
    ] + [btn("۰", style=DANGER, callback_data="gift_all:set:diamonds:0")])
    rows.append([btn("پک‌های آماده", style=NAV, callback_data="gift_all:noop")])
    for coins, dna, diamonds in _GIFT_COMBO_PRESETS:
        rows.append([btn(
            _gift_amount_label(coins, dna, diamonds),
            emoji_key="btn_gift", style=ADMIN,
            callback_data=f"gift_all:amt:{coins}:{dna}:{diamonds}",
        )])
    rows.append([
        btn("فور / تایپ دستی", emoji_key="btn_custom_amt", style=PRIMARY, callback_data="gift_all:custom"),
        btn("ادامه ← تأیید", emoji_key="btn_confirm", style=CONFIRM, callback_data="gift_all:confirm"),
    ])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت")])
    return InlineKeyboardMarkup(rows)


def _gift_all_confirm_text(draft: dict) -> str:
    coins, dna, diamonds = int(draft["coins"]), int(draft["dna"]), int(draft["diamonds"])
    note = (draft.get("note") or "").strip()
    notify = bool(draft.get("notify", True))
    lines = [
        f"{get_emoji('gift')} <b>تأیید هدیه همگانی</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"مقدار: <b>{_gift_amount_label(coins, dna, diamonds)}</b>",
        f"اعلان به بازیکن‌ها: <b>{'بله ✅' if notify else 'نه (فقط شارژ)'}</b>",
    ]
    if note:
        lines.append(f"متن اضافه:\n<blockquote>{html.escape(note)}</blockquote>")
    lines.append("<i>به همه‌ی کاربران اضافه می‌شه. برگشت‌پذیر نیست.</i>")
    return "\n".join(lines)


def _gift_all_confirm_kb(draft: dict) -> InlineKeyboardMarkup:
    notify = bool(draft.get("notify", True))
    return InlineKeyboardMarkup([
        [btn(
            "اعلان: روشن" if notify else "اعلان: خاموش",
            emoji_key="btn_settings", style=ADMIN if notify else NAV,
            callback_data="gift_all:toggle_notify",
        )],
        [btn("متن اضافه / مناسبت", emoji_key="btn_broadcast", style=NAV, callback_data="gift_all:note")],
        [btn("تأیید و اجرا", emoji_key="btn_confirm", style=CONFIRM, callback_data="gift_all:go")],
        [btn("عوض کردن مقدار", emoji_key="btn_back", style=NAV, callback_data="gift_all:home")],
        [back_btn("admin_menu:admin_home", "لغو")],
    ])


async def gift_all_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    context.user_data.pop(AWAITING_ADMIN_KEY, None)
    context.user_data.pop("gift_all_draft", None)
    draft = _gift_all_draft(context)
    text = _gift_all_home_text(draft)
    kb = _gift_all_home_kb(draft)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def gift_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Wizard: per-resource amounts / فور → confirm (notify / note) → credit + DM blast."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else "home"

    if action == "noop":
        await query.answer()
        return

    if action == "home":
        await query.answer()
        draft = _gift_all_draft(context)
        await safe_edit_message_text(
            query, _gift_all_home_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_home_kb(draft),
        )
        return

    if action == "set" and len(parts) == 4 and parts[2] in ("coins", "dna", "diamonds"):
        await query.answer()
        draft = _gift_all_draft(context)
        try:
            draft[parts[2]] = max(0, int(parts[3]))
        except ValueError:
            await query.answer("مقدار نامعتبر.", show_alert=True)
            return
        await safe_edit_message_text(
            query, _gift_all_home_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_home_kb(draft),
        )
        return

    if action == "custom":
        await query.answer()
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "gift_all"}
        await query.message.reply_text(
            f"{get_emoji('gift')} <b>فور — مقدار دستی</b>\n"
            "سه عدد با فاصله بفرست: <code>طلا دی‌ان‌ای الماس</code>\n"
            "مثلاً <code>1000 50 10</code> (هرکدوم رو نخواستی، صفر بذار).",
            parse_mode="HTML",
        )
        return

    if action == "confirm":
        draft = _gift_all_draft(context)
        if int(draft["coins"]) <= 0 and int(draft["dna"]) <= 0 and int(draft["diamonds"]) <= 0:
            await query.answer("اول حداقل یه منبع رو مقدار بده.", show_alert=True)
            return
        await query.answer()
        await safe_edit_message_text(
            query, _gift_all_confirm_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_confirm_kb(draft),
        )
        return

    if action == "amt" and len(parts) == 5:
        await query.answer()
        draft = _gift_all_draft(context)
        draft["coins"], draft["dna"], draft["diamonds"] = int(parts[2]), int(parts[3]), int(parts[4])
        await safe_edit_message_text(
            query, _gift_all_confirm_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_confirm_kb(draft),
        )
        return

    if action == "toggle_notify":
        await query.answer()
        draft = _gift_all_draft(context)
        draft["notify"] = not bool(draft.get("notify", True))
        await safe_edit_message_text(
            query, _gift_all_confirm_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_confirm_kb(draft),
        )
        return

    if action == "note":
        await query.answer()
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "gift_all_note"}
        await query.message.reply_text(
            "متن مناسبت / توضیح رو بفرست (مثلاً «هدیه‌ی بلک فرایدی»).\n"
            "یا <code>-</code> بفرست تا پاک بشه.",
            parse_mode="HTML",
        )
        return

    if action == "go":
        draft = _gift_all_draft(context)
        coins, dna, diamonds = int(draft["coins"]), int(draft["dna"]), int(draft["diamonds"])
        note = (draft.get("note") or "").strip()
        notify = bool(draft.get("notify", True))
        if coins <= 0 and dna <= 0 and diamonds <= 0:
            await query.answer("اول یه مقدار انتخاب کن.", show_alert=True)
            return
        await query.answer()
        try:
            affected = await run_db(gift_all, coins, dna, diamonds)
        except GameError as exc:
            await query.message.reply_text(alert_text(exc, 3500))
            return
        context.user_data.pop("gift_all_draft", None)
        summary = (
            f"🎁 به <b>{affected:,}</b> کاربر شارژ شد:\n"
            f"<b>{_gift_amount_label(coins, dna, diamonds)}</b>"
        )
        if not notify:
            await safe_edit_message_text(
                query, summary + "\n\n<i>بدون اعلان (فقط شارژ).</i>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[back_btn("admin_menu:admin_home", "بازگشت")]]),
            )
            try:
                from game import ops_hub

                await ops_hub.send_text(
                    context.bot, "gifts",
                    f"🎁 <b>هدیه همگانی (بدون اعلان)</b>\n{summary}",
                )
            except Exception:  # noqa: BLE001
                pass
            return
        from game import autogift

        body = await run_db(autogift.gift_message, coins, dna, diamonds, note)
        recipients = await run_db(autogift.recipient_ids)
        await safe_edit_message_text(
            query,
            summary + f"\n\n⏳ در حال ارسال اعلان به <code>{len(recipients):,}</code> نفر…",
            parse_mode="HTML",
        )
        counts = {"sent": 0, "blocked": 0, "failed": 0}
        for uid in recipients:
            counts[await _broadcast_one(
                lambda uid=uid: context.bot.send_message(chat_id=uid, text=body, parse_mode="HTML")
            )] += 1
            await asyncio.sleep(BROADCAST_DELAY_SECONDS)
        await query.message.reply_text(
            summary + "\n\n" + _broadcast_summary(counts),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[back_btn("admin_menu:admin_home", "بازگشت")]]),
        )
        try:
            from game import ops_hub

            await ops_hub.send_text(
                context.bot, "gifts",
                f"🎁 <b>هدیه همگانی</b>\n{summary}\n{_broadcast_summary(counts)}",
            )
        except Exception:  # noqa: BLE001
            pass
        return

    await query.answer()


_STAT_ACTION_LABELS = {
    "free_silver_box": "باکس حماسی رایگان", "free_bronze_box": "باکس نایاب رایگان",
    "word_reward": "جایزه‌ی کلمه (گروه)", "group_jackpot": "جک‌پات گروه", "dispatch": "مأموریت اعزامی",
    "worldboss_hit": "ضربه به غول", "diamond_vein": "رگه‌ی الماس", "energy_capsule": "کپسول انرژی",
    "gold_transfer_received": "دریافت انتقال طلا", "duel_loss": "باخت نبرد گروهی",
}
_TREND = {"up": "📈 پیشرفت", "down": "📉 پسرفت", "flat": "➖ تقریباً ثابت"}


def _stats_day_sync(day):
    from game import admin_stats, metrics

    report = metrics.day_report(day)
    report["extras"] = admin_stats.day_extras(day)
    return report, global_stats()


def _parse_stats_day(raw: str):
    """«2026-10-05», «1405-07-13» (Jalali) or «-3» (three days ago) → date, or None."""
    import datetime

    from django.utils import timezone

    raw = (raw or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹/", "0123456789-"))
    today = timezone.localdate()
    try:
        if raw.lstrip("-").isdigit() and len(raw) <= 4:
            return today - datetime.timedelta(days=abs(int(raw)))
        y, m, d = (int(x) for x in raw.split("-"))
        if y < 1700:
            from game.battlepass import jalali_to_gregorian

            y, m, d = jalali_to_gregorian(y, m, d)
        day = datetime.date(y, m, d)
    except (ValueError, TypeError):
        return None
    return day if day <= today else None


_STAT_ACTION_ICONS = {
    "hunt": "🏹", "arena_attack": "⚔️", "collect": "🏗", "feed": "🍖", "wheel_spin": "🎡", "fusion": "🧪", "fortune": "🔮", "spit_win": "💦",
    "dispatch": "🧭", "worldboss_hit": "👹", "raid_attack": "🐲", "free_silver_box": "🥈", "free_bronze_box": "🥉",
    "word_reward": "💬", "group_jackpot": "🎰", "guardian_stipend": "🛡", "guardian_challenge": "🛡", "heist": "🏴‍☠️",
    "duel_win": "🥊", "duel_loss": "🥊", "diamond_vein": "💎", "energy_capsule": "⚡", "gold_transfer_received": "💸",
}
_JALALI_MONTHS = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")
_STAT_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _chg(c: dict | None) -> str:
    """«← 233 ▼ ۱۰٪» — the value compared with and the direction; «—» when nothing to compare."""
    if c is None:
        return "—"
    arrow = {"up": "▲", "down": "▼", "flat": "＝"}[c["trend"]]
    return f"قبل <code>{c['before']:,}</code> {arrow} <code>{abs(c['pct']):.0f}٪</code>"


def _stats_day_text(r: dict, g: dict) -> str:
    from game.battlepass import gregorian_to_jalali

    day = r["day"]
    _jy, jm, jd = gregorian_to_jalali(day.year, day.month, day.day)
    lines = [f"{get_emoji('stats')} <b>آمار {'امروز' if r['is_today'] else 'روز'} — {jd} {_JALALI_MONTHS[jm - 1]}</b> <i>({day.isoformat()})</i>"]
    if r["is_today"]:
        if r["same_hour"]:
            lines.append(f"⏱ تا ساعت <b>{r['hour']}:59</b> · مقایسه با <b>دیروز تا همین ساعت</b>")
        else:
            lines.append(f"⏱ تا ساعت <b>{r['hour']}:59</b>")
            lines.append("<i>مقایسه‌ی «دیروز همین ساعت» از فردا نشون داده می‌شه؛ ثبت ساعتی از امروز شروع شده و برای دیروز وجود نداره.</i>")
    else:
        lines.append("📆 کل روز · مقایسه با <b>روز قبلش</b>"
                     + ("" if r["source"] == "hourly" else " <i>(بر اساس کارهای ثبت‌شده)</i>"))

    # ── players ──
    ac = r["active_change"]
    lines += ["", _STAT_DIV, "👥 <b>بازیکنان</b>"]
    lines.append(f"🟢 فعال: <b>{r['active']:,}</b>  ·  {_chg(ac)}")
    if r["active_private"] is not None:
        lines.append(f"📱 فعال در پیوی: <b>{r['active_private']:,}</b>  ·  {_chg(r['private_change'])}")
    lines.append(f"🆕 جدید: <b>{r['new']:,}</b>  ·  {_chg(r['new_change'])}")
    if r["peak"]:
        lines.append(f"⏰ شلوغ‌ترین ساعت: <b>{r['peak'][0]}:00</b> ({r['peak'][1]:,} بازیکن)")
    if ac is not None:
        sign = "+" if ac["diff"] > 0 else ""
        lines.append(f"{_TREND[ac['trend']]} نسبت به {'دیروز تا همین ساعت' if r['is_today'] else 'روز قبل'}: "
                     f"<b>{sign}{ac['diff']:,}</b> بازیکن (<b>{sign}{ac['pct']:.0f}٪</b>)")
    ex = r.get("extras")
    if ex:
        from bot.handlers.admin_stats import delta

        lines.append(f"📊 میانگین فعال ۷ روزِ تا این روز: <b>{ex['avg7']:,.0f}</b> · ۷ روز قبلش {ex['avg_prev7']:,.0f}  "
                     f"<b>{delta(ex['avg7'], ex['avg_prev7']) or '—'}</b>")
        if ex["d1"] is not None:
            lines.append(f"↩️ تازه‌واردهای روز قبلش که این روز برگشتن: <b>{ex['d1']:.0f}٪</b> ({ex['d1_back']:,} از {ex['d1_new']:,})")
        lines += ["", _STAT_DIV, "💰 <b>فروش</b>",
                  f"🧾 <b>{ex['sales']['toman']:,}</b> تومان · {ex['sales']['n']} خرید · {ex['sales']['buyers']} خریدار"
                  + (f"  ·  ⏳ {ex['pending']} رسید منتظر" if ex["pending"] else "")]

    # ── activities ──
    if r["actions"]:
        lines += ["", _STAT_DIV, "🎮 <b>فعالیت‌ها</b> <i>(تعداد · بازیکن · تغییر تعداد)</i>"]
        for a in r["actions"]:
            label = _STAT_ACTION_LABELS.get(a["action"]) or _ACTION_LABELS.get(a["action"], a["action"])
            icon = _STAT_ACTION_ICONS.get(a["action"], "▫️")
            c = a["change"]
            tail = "" if c is None else f" · {'▲' if c['trend'] == 'up' else '▼' if c['trend'] == 'down' else '＝'} {abs(c['pct']):.0f}٪"
            lines.append(f"{icon} {label}: <b>{a['total']:,}</b> · {a['users']:,} نفر{tail}")

    # ── buttons ──
    if r["top_clicks"]:
        lines += ["", _STAT_DIV, f"🔘 <b>دکمه‌ها</b> <i>(کل ضربه: {r['clicks_total']:,})</i>"]
        lines.append("🔝 " + " · ".join(f"<code>{k}</code> {n:,}" for k, n in r["top_clicks"]))
        if r["low_menu_clicks"]:
            lines.append("🔻 کم‌استفاده: " + " · ".join(f"<code>{k[5:]}</code> {n:,}" for k, n in r["low_menu_clicks"]))

    # ── whole game ──
    lines += [
        "", _STAT_DIV, "🌍 <b>کل بازی</b>",
        f"{get_emoji('users')} کاربران: <b>{g['users']:,}</b> (🚫 {g['banned']:,})  ·  {get_emoji('creature')} موجودات: <b>{g['creatures']:,}</b>",
        f"{get_emoji('coin')} <b>{g['total_coins']:,}</b>",
        f"{get_emoji('dna')} <b>{g['total_dna']:,}</b>",
        f"{get_emoji('diamond')} <b>{g['total_diamonds']:,}</b>",
    ]
    return "\n".join(lines)


def _stats_day_keyboard(day) -> InlineKeyboardMarkup:
    """The dashboard tabs (bot/handlers/admin_stats.py) with the day navigation."""
    from bot.handlers.admin_stats import keyboard

    return keyboard("day", day)


async def global_stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«آمار» — one day at a time (any day: the buttons step through days, or
    `/stats 1405-07-13`, `/stats 2026-10-05`, `/stats -3`), compared with the day before.
    For today the comparison is with yesterday up to the same hour."""
    if not _is_admin(update):
        return
    from django.utils import timezone

    query = update.callback_query
    day = None
    if query is not None and query.data.startswith("adm_stats:"):
        day = _parse_stats_day(query.data.split(":", 1)[1])
    elif query is None and getattr(context, "args", None):
        day = _parse_stats_day(context.args[0])
        if day is None:
            await update.effective_message.reply_text(
                "تاریخ رو این‌طوری بفرست: <code>/stats 1405-07-13</code> یا <code>/stats 2026-10-05</code> یا <code>/stats -3</code>",
                parse_mode="HTML")
            return
    day = day or timezone.localdate()
    report, totals = await run_db(_stats_day_sync, day)
    text, kb = _stats_day_text(report, totals), _stats_day_keyboard(day)
    if query:
        await query.answer()
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def dm_user_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = int(query.data.split(":")[1])
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "dm_user", "target_id": target_id}
    await query.answer()
    await query.message.reply_text(
        f"✉️ متن پیامی که می‌خوای به کاربر <code>{target_id}</code> بفرستم رو بنویس:",
        parse_mode="HTML",
    )


async def delete_creature_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "delete_creature"}
    await update.effective_message.reply_text(
        f"{get_emoji('creature')} شماره‌ی موجودی که می‌خوای برای همیشه حذفش کنی رو بفرست:", parse_mode="HTML"
    )


async def broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "broadcast"}
    await update.effective_message.reply_text(
        f"{get_emoji('broadcast')} متن پیام همگانی رو بفرست:", parse_mode="HTML"
    )


def _group_link_sync() -> tuple[str, str]:
    link = botconfig.get_group_link()
    if link is None:
        return "", ""
    return link  # (url, title)


def _group_link_panel_keyboard(has_link: bool) -> InlineKeyboardMarkup:
    rows = [[btn(f"{get_emoji('edit')} لینک گروه", style=PRIMARY, callback_data="admin_menu:group_link_set")]]
    if has_link:
        rows.append([btn(f"{get_emoji('delete')} حذف دکمه‌ی گروه", style=DANGER, callback_data="admin_menu:group_link_clear")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return InlineKeyboardMarkup(rows)


async def group_link_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    url, title = await run_db(_group_link_sync)
    if url:
        body = (
            f"🎮 <b>گروه بازی</b>\n\n"
            f"لینک فعلی: <code>{url}</code>\n"
            f"متن دکمه: <b>{title}</b>\n\n"
            "این دکمه ته منوی اصلیِ همه‌ی بازیکن‌ها نشون داده می‌شه."
        )
    else:
        body = (
            "🎮 <b>گروه بازی</b>\n\n"
            "هنوز گروهی تنظیم نشده. با تنظیم لینک، یه دکمه ته منوی اصلیِ همه‌ی بازیکن‌ها اضافه می‌شه "
            "که مستقیم می‌برتشون به گروه بازی."
        )
    kb = _group_link_panel_keyboard(bool(url))
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, body, parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text(body, parse_mode="HTML", reply_markup=kb)


async def group_link_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_group_link"}
    await update.effective_message.reply_text(
        "🎮 لینک گروه رو بفرست (مثلاً <code>https://t.me/mygroup</code>).\n\n"
        "اگه می‌خوای متن دکمه هم عوض شه، بعد از لینک یه <code>|</code> بذار و متن دلخواه رو بنویس:\n"
        "<code>https://t.me/mygroup | 🎮 گروه ما</code>",
        parse_mode="HTML",
    )


async def group_link_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_db(botconfig.set_group_link, "", "")
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} دکمه‌ی گروه حذف شد.", reply_markup=_group_link_panel_keyboard(False), parse_mode="HTML"
    )


# ── in-game buy link (mirrors the game-group link) ───────────────────────────
def _buy_link_sync() -> tuple[str, str]:
    link = botconfig.get_buy_link()
    if link is None:
        return "", ""
    return link


def _buy_cfg_sync() -> dict:
    link = botconfig.get_buy_link()
    return {
        "url": link[0] if link else "", "title": link[1] if link else "",
        "prices": botconfig.get_buy_prices(),
        "card": botconfig.get_buy_card(),
        "min": botconfig.get_buy_min(),
        "inbot_ready": botconfig.inbot_purchase_ready(),
        "zibal_enabled": botconfig.zibal_enabled(),
        "zibal_test": botconfig.zibal_test_mode(),
        "zibal_ready": botconfig.zibal_ready(),
        "zibal_hint": botconfig.zibal_merchant_hint(),
        "zibal_callback_base": botconfig.get_zibal_callback_base(),
    }


def _buy_link_panel_keyboard(has_link: bool, *, zibal_on: bool = False, zibal_test: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"{get_emoji('gift')} مدیریت پک‌ها", style=CONFIRM, callback_data="admin_menu:packs")],
        [btn("💵 تنظیم قیمت‌ها", style=PRIMARY, callback_data="admin_menu:buy_prices_set")],
        [btn("💳 تنظیم کارت پرداخت", style=PRIMARY, callback_data="admin_menu:buy_card_set")],
        [btn(
            ("🟢 درگاه زیبال: روشن" if zibal_on else "⚪ درگاه زیبال: خاموش"),
            style=CONFIRM if zibal_on else NAV,
            callback_data="admin_menu:buy_zibal_toggle",
        )],
        [btn(
            ("🧪 حالت تست زیبال: روشن" if zibal_test else "🧪 حالت تست زیبال: خاموش"),
            style=PRIMARY if zibal_test else NAV,
            callback_data="admin_menu:buy_zibal_test",
        )],
        [btn("🔑 مرچنت زیبال", style=PRIMARY, callback_data="admin_menu:buy_zibal_merchant")],
        [btn("🌐 آدرس callback زیبال", style=PRIMARY, callback_data="admin_menu:buy_zibal_callback")],
        [btn("🎚 تنظیم حداقل خرید", style=PRIMARY, callback_data="admin_menu:buy_min_set")],
        [btn(f"{get_emoji('broadcast')} کانال گزارش خرید", style=ADMIN, callback_data="admin_menu:buy_channel_set")],
        [btn("🔗 لینک خرید بیرونی", style=NAV, callback_data="admin_menu:buy_link_set")],
    ]
    if has_link:
        rows.append([btn(f"{get_emoji('delete')} حذف لینک خرید", style=DANGER, callback_data="admin_menu:buy_link_clear")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return InlineKeyboardMarkup(rows)


def _buy_panel_text(cfg: dict) -> str:
    p = cfg["prices"]
    card_num, card_holder = cfg["card"]
    status = f"{get_emoji('confirm')} فعال (درون‌ربات)" if cfg["inbot_ready"] else f"{get_emoji('banned')} غیرفعال (کارت/درگاه یا قیمت ثبت نشده)"
    cb = cfg.get("zibal_callback_base") or "(از WEBHOOK_URL)"
    zibal_line = (
        f"{'✅' if cfg['zibal_ready'] else '❌'} زیبال: "
        f"{'روشن' if cfg['zibal_enabled'] else 'خاموش'}"
        f"{' · تست' if cfg['zibal_test'] else ''}"
        f" · مرچنت: <code>{cfg['zibal_hint']}</code>\n"
        f"🌐 callback: <code>{cb}</code>"
    )
    body_lines = [
        "🛒 <b>خرید درون‌بازی</b>",
        f"وضعیت خرید درون‌ربات: <b>{status}</b>",
        "",
        "💵 <b>قیمت هر واحد (تومان):</b>",
        f"🪙 طلا: <b>{p['coins']:g}</b> · 🧬 دی‌ان‌ای: <b>{p['dna']:g}</b> · 💎 الماس: <b>{p['diamonds']:g}</b>",
        f"🎚 حداقل خرید: <b>{cfg['min']:,}</b> تومان" + ("" if cfg["min"] else " (بدون حداقل)"),
        f"💳 کارت: <code>{card_num or '—'}</code>" + (f" — {card_holder}" if card_holder else ""),
        zibal_line,
        "",
        "<i>کارت‌به‌کارت و درگاه زیبال می‌تونن همزمان فعال باشن. "
        "با کارت یا زیبال + حداقل یک قیمت، فروشگاه باز می‌شه.</i>",
    ]
    if cfg["url"]:
        body_lines += ["", f"🔗 لینک خرید بیرونی (فقط وقتی خرید درون‌ربات غیرفعاله): <code>{cfg['url']}</code>"]
    return "\n".join(body_lines)


async def _show_buy_panel(update, prefix: str = "") -> None:
    """Re-render the FULL buy panel with every current value — used after each change
    so the owner always sees the complete config and never thinks a field was wiped."""
    cfg = await run_db(_buy_cfg_sync)
    text = (prefix + "\n\n" if prefix else "") + _buy_panel_text(cfg)
    kb = _buy_link_panel_keyboard(
        bool(cfg["url"]),
        zibal_on=bool(cfg["zibal_enabled"]),
        zibal_test=bool(cfg["zibal_test"]),
    )
    if getattr(update, "callback_query", None):
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text(
            text, parse_mode="HTML", reply_markup=kb
        )


async def buy_zibal_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = await run_db(_buy_cfg_sync)
    new_val = not cfg["zibal_enabled"]
    await run_db(botconfig.set_zibal_enabled, new_val)
    note = "درگاه زیبال روشن شد." if new_val else "درگاه زیبال خاموش شد."
    await _show_buy_panel(update, f"{get_emoji('confirm')} {note}")


async def buy_zibal_test_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = await run_db(_buy_cfg_sync)
    new_val = not cfg["zibal_test"]
    await run_db(botconfig.set_zibal_test_mode, new_val)
    note = "حالت تست زیبال روشن شد (مرچنت = zibal)." if new_val else "حالت تست زیبال خاموش شد."
    await _show_buy_panel(update, f"{get_emoji('confirm')} {note}")


async def buy_zibal_merchant_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_zibal_merchant"}
    await update.effective_message.reply_text(
        "🔑 کد مرچنت زیبال رو بفرست (متن خام).\n"
        "ترجیح: مقدار رو فقط توی env با نام <code>ZIBAL_MERCHANT</code> بگذار "
        "(env بر ذخیره‌ی پنل اولویت داره).\n"
        "برای پاک کردن مقدار ذخیره‌شده در دیتابیس <code>-</code> بفرست.\n"
        "<i>مرچنت هرگز کامل توی پنل نشون داده نمی‌شه.</i>",
        parse_mode="HTML",
    )


async def buy_zibal_callback_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_zibal_callback"}
    cur = botconfig.get_zibal_callback_base() or "(خالی → PUBLIC_BASE_URL / WEBHOOK_URL)"
    await update.effective_message.reply_text(
        "🌐 آدرس عمومی <b>همین سرور بازی</b> (صفحهٔ نتیجه / مینی‌اپ).\n"
        "callback واقعی زیبال همیشه از طریق رلهٔ "
        "<code>ZIBAL_RELAY_URL</code> می‌ره "
        "(پیش‌فرض: <code>https://starsino.ir/api/payments/relay/game</code>).\n\n"
        f"الان: <code>{cur}</code>\n"
        "مثال: <code>https://hero.spayerx.ir</code>\n"
        "برای پاک کردن بفرست: <code>-</code>",
        parse_mode="HTML",
    )


async def buy_link_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _show_buy_panel(update)


async def buy_prices_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_buy_prices"}
    await update.effective_message.reply_text(
        "💵 قیمت هر <b>واحد</b> رو به تومان، سه عدد با فاصله بفرست:\n"
        "<code>&lt;طلا&gt; &lt;دی‌ان‌ای&gt; &lt;الماس&gt;</code>\n\n"
        "مثال: <code>0.2 5 50</code> یعنی هر ۱ طلا ۰٫۲ تومان، هر ۱ دی‌ان‌ای ۵ تومان، هر ۱ الماس ۵۰ تومان.\n"
        "<i>عددِ ۰ یعنی اون مورد برای فروش نیست.</i>",
        parse_mode="HTML",
    )


async def buy_min_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_buy_min"}
    await update.effective_message.reply_text(
        "🎚 حداقل مبلغ خرید رو به تومان بفرست (یه عدد). مثلاً <code>50000</code>.\n"
        "<i>عددِ ۰ یعنی حداقلی نباشه.</i>",
        parse_mode="HTML",
    )


async def buy_channel_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from game import botconfig

    cur = botconfig.get_buy_channel_id()
    cur_line = f"کانال فعلی: <code>{cur}</code>\n\n" if cur else "الان کانالی تنظیم نشده (فقط به پیوی مالک می‌ره).\n\n"
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_buy_channel"}
    await update.effective_message.reply_text(
        f"{get_emoji('broadcast')} <b>کانال گزارش خرید</b>\n"
        f"{cur_line}"
        "یه پیام از اون کانال رو همین‌جا <b>فوروارد</b> کن، یا آیدی عددی کانال رو بفرست "
        "(مثل <code>-1001234567890</code>).\n"
        "<i>ربات باید توی اون کانال ادمین باشه. برای حذف، عدد <code>0</code> بفرست.</i>",
        parse_mode="HTML",
    )


async def buy_card_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_buy_card"}
    await update.effective_message.reply_text(
        "💳 شماره کارت و نام صاحب کارت رو بفرست (با <code>|</code> جدا کن):\n"
        "<code>6037xxxxxxxxxxxx | نام صاحب کارت</code>",
        parse_mode="HTML",
    )


async def buy_link_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_buy_link"}
    await update.effective_message.reply_text(
        "🛒 لینک خرید رو بفرست (هر لینکی — پست کانال، بات پرداخت، سایت...).\n\n"
        "اگه می‌خوای متن دکمه هم عوض شه، بعد از لینک یه <code>|</code> بذار و متن دلخواه رو بنویس:\n"
        f"<code>https://t.me/mychannel/12 | {get_emoji('diamond')} خرید الماس</code>",
        parse_mode="HTML",
    )


async def buy_link_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_db(botconfig.set_buy_link, "", "")
    await update.effective_message.reply_text(
        f"{get_emoji('confirm')} دکمه‌ی خرید حذف شد.", reply_markup=_buy_link_panel_keyboard(False), parse_mode="HTML"
    )


# ── purchase pack manager ─────────────────────────────────────────────────────

_PACK_HELP = (
    f"{get_emoji('gift')} <b>ساخت پک خرید</b>\n\n"
    "پک رو در <b>یک خط</b> بفرست، فیلدها با <code>|</code> جدا:\n"
    "<code>عنوان | طلا | دی‌ان‌ای | الماس | قیمت(تومان) | تخفیف٪</code>\n\n"
    "نمونه‌ها:\n"
    "<code>پک برنزی | 100000 | 0 | 50 | 90000 | 10</code>\n"
    f"<code>{get_emoji('diamond')} پک الماس | 0 | 0 | 500 | 250000 | 20</code>\n\n"
    "<i>• تخفیف اختیاریه (پیش‌فرض ۰). فقط برای نمایش «٪ تخفیف» و قیمتِ خط‌خورده‌ست؛ "
    "مبلغی که کاربر می‌پردازه همون «قیمت»ه.\n"
    "• می‌تونی عنوان رو با ایموجی شروع کنی.</i>"
)


def _pack_line(p: dict) -> str:
    state = "🟢" if p["active"] else "🔴"
    disc = f" · 🔥{p['discount']}٪" if p["discount"] > 0 else ""
    return (f"{state} {p['emoji']} <b>{html.escape(p['title'])}</b> — {p['price']:,} ت{disc}\n"
            f"   <i>{p['contents']}</i>")


async def packs_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        if update.callback_query:
            await update.callback_query.answer()
        return
    packs = await run_db(purchase.list_all_packs)
    lines = [f"{get_emoji('gift')} <b>مدیریت پک‌های خرید</b>",
             "<i>پک‌ها با قیمت ثابت و یک‌ضربه خریده می‌شن. برای فعال‌شدن، «کارت پرداخت» هم باید ثبت باشه.</i>", ""]
    rows = [[btn("➕ ساخت پک جدید", style=CONFIRM, callback_data="pack_new")]]
    if not packs:
        lines.append("هنوز پکی نساختی.")
    for p in packs:
        lines.append(_pack_line(p))
        rows.append([
            btn(f"{get_emoji('edit')} ویرایش", style=ADMIN, callback_data=f"pack_edit:{p['id']}"),
            btn("🔴 غیرفعال" if p["active"] else "🟢 فعال", style=NAV, callback_data=f"pack_toggle:{p['id']}"),
            btn(f"{get_emoji('delete')} حذف", style=DANGER, callback_data=f"pack_del:{p['id']}"),
        ])
    rows.append([back_btn("admin_menu:buy_link", "بازگشت به تنظیمات خرید")])
    kb = InlineKeyboardMarkup(rows)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
    else:
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


async def pack_new_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "pack_create"}
    await query.answer()
    await query.message.reply_text(_PACK_HELP, parse_mode="HTML")


async def pack_edit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    pack_id = int(query.data.split(":")[1])
    p = await run_db(purchase.get_pack, pack_id)
    if p is None:
        await query.answer("این پک پیدا نشد.", show_alert=True)
        return
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "pack_edit", "pack_id": pack_id}
    await query.answer()
    template = f"{p['title']} | {p['coins']} | {p['dna']} | {p['diamonds']} | {p['list_price']} | {p['own_discount']}"
    await query.message.reply_text(
        f"{get_emoji('edit')} <b>ویرایش پک</b>\n\nخط زیر رو کپی کن، مقدارها رو عوض کن و بفرست:\n"
        f"<code>{html.escape(template)}</code>\n\n"
        "<i>قالب: عنوان | طلا | دی‌ان‌ای | الماس | قیمت | تخفیف٪</i>",
        parse_mode="HTML",
    )


async def pack_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    pack_id = int(query.data.split(":")[1])
    try:
        p = await run_db(purchase.toggle_pack, pack_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🟢 فعال شد." if p["active"] else "🔴 غیرفعال شد.")
    await packs_panel(update, context)


async def pack_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    pack_id = int(query.data.split(":")[1])
    await query.answer()
    await safe_edit_message_text(
        query,
        f"{get_emoji('delete')} <b>حذف پک</b>\nمطمئنی؟ این کار برگشت‌ناپذیره.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("🗑 بله، حذف کن", style=DANGER, callback_data=f"pack_delok:{pack_id}")],
            [back_btn("admin_menu:packs", "انصراف")],
        ]),
    )


async def pack_delete_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    pack_id = int(query.data.split(":")[1])
    await run_db(purchase.delete_pack, pack_id)
    await query.answer("🗑 حذف شد.")
    await packs_panel(update, context)


def _parse_pack_line(text: str):
    """Parse «عنوان | طلا | دی‌ان‌ای | الماس | قیمت | تخفیف٪» → dict of kwargs.
    Raises GameError with a friendly message on a malformed line."""
    parts = [seg.strip() for seg in (text or "").split("|")]
    if len(parts) < 5:
        raise GameError("قالب درست نیست. باید حداقل ۵ بخش با | باشه:\nعنوان | طلا | دی‌ان‌ای | الماس | قیمت | (تخفیف٪)")
    title = parts[0]
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

    def _num(s: str) -> int:
        s = s.translate(trans).replace(",", "").replace("٬", "").strip()
        if not s.lstrip("-").isdigit():
            raise GameError(f"«{s}» عدد معتبر نیست.")
        return int(s)

    coins, dna, diamonds, price = (_num(parts[1]), _num(parts[2]), _num(parts[3]), _num(parts[4]))
    discount = _num(parts[5]) if len(parts) >= 6 and parts[5] else 0
    return {"title": title, "coins": coins, "dna": dna, "diamonds": diamonds,
            "price_toman": price, "discount_percent": discount}


_RESOURCE_LABELS = {"coins": "طلا", "dna": "دی‌ان‌ای", "diamonds": "الماس", "wallet": "تومان اعتبار کیف پول"}
_RESOURCE_EMOJI_KEYS = {"coins": "coin", "dna": "dna", "diamonds": "diamond", "wallet": "wallet"}


def _is_signed_int(value: str) -> bool:
    return value.lstrip("-").isdigit()


def _charge_summary(new_values: dict) -> str:
    return "\n".join(
        f"{get_emoji(_RESOURCE_EMOJI_KEYS[res])} {_RESOURCE_LABELS[res]}: <b>{value}</b>"
        for res, value in new_values.items()
    )


def _admin_op_confirm(user, change_desc: str, balance_lines: list[str]) -> str:
    """The admin-facing 'operation done' receipt (matches the requested format)."""
    lines = [
        f"{get_emoji('confirm')} <b>عملیات با موفقیت انجام شد</b>",
        "",
        f"👤 کاربر هدف: <b>{display_name(user)}</b>",
        f"🎁 تغییرات: {change_desc}",
    ]
    lines += balance_lines
    return "\n".join(lines)


def _recipient_reward_dm(user, reward_bits: list[str], balance_lines: list[str]) -> str:
    """The gamey DM the RECIPIENT gets, so they know a reward landed."""
    rewards = " + ".join(reward_bits) if reward_bits else "پاداش ویژه"
    lines = [
        f"{get_emoji('diamond')} <b>واریز پاداش اختصاصی!</b>",
        "",
        f"👤 سلام {display_name(user)} عزیز،",
        f"🎁 خزانه‌ی شما شارژ شد و {rewards} به حسابت نشست!",
        "",
        "──────────────",
    ]
    lines += balance_lines
    lines += [
        "──────────────",
        "",
        "✨ الان وقتشه بری سراغ ارتقای موجودت یا آیتم‌های خفن فروشگاه!",
    ]
    return "\n".join(lines)


def _balance_lines_for(user, resources) -> list[str]:
    """`{glyph} موجودی فعلی {label}: {value}` for each affected resource."""
    field = {"coins": "coins", "dna": "dna_fragments", "diamonds": "diamonds"}
    out = []
    for res in resources:
        if res == "wallet":
            out.append(f"{get_emoji('wallet')} موجودی فعلی کیف پول: <b>{user.store_credit_toman:,}</b> تومان")
            continue
        val = getattr(user, field[res])
        out.append(f"{get_emoji(_RESOURCE_EMOJI_KEYS[res])} موجودی فعلی {_RESOURCE_LABELS[res]}: <b>{val}</b>")
    return out


def _wallet_dm(user, amount: int) -> str:
    return "\n".join([
        f"{get_emoji('wallet')} <b>کیف پولت شارژ شد!</b>",
        "",
        f"{display_name(user)} عزیز، <code>{amount:,}</code> تومان به کیف پولت اضافه شد.",
        f"موجودی الان: <code>{user.store_credit_toman:,}</code> تومان",
        "",
        "موقع خرید از فروشگاه، اگه موجودیت به کل مبلغ برسه، دکمه‌ی «پرداخت از کیف پول» رو می‌بینی.",
    ])


async def _notify_recipient(context, user, reward_bits: list[str], balance_lines: list[str], text: str = "") -> bool:
    """DM the recipient their reward. Returns False if the user has blocked/not-started
    the bot (never fatal to the admin action)."""
    try:
        await context.bot.send_message(
            chat_id=user.id, text=text or _recipient_reward_dm(user, reward_bits, balance_lines), parse_mode="HTML"
        )
        return True
    except TelegramError:
        return False


# ── grant/charge confirmation step ───────────────────────────────────────────
_PENDING_OP = "admin_pending_op"


def _display_name_sync(target_id) -> str:
    from bio_lab.repository import display_name
    from game.moderation import find_user_or_raise

    return display_name(find_user_or_raise(str(target_id)))


def _pending_op_screen(op: dict) -> tuple[str, InlineKeyboardMarkup]:
    """The 'about to do X — confirm?' summary shown before a grant/charge is applied,
    with a confirm, an edit-amount, and a cancel button."""
    name = op["name"]
    if op["kind"] == "charge":
        lines = ["📋 <b>جمع‌بندی عملیات</b>", "", f"👤 کاربر هدف: <b>{name}</b>", "", "قراره این تغییرات اعمال شه:"]
        for r in ("coins", "dna", "diamonds"):
            v = op[r]
            if v:
                sign = "➕" if v > 0 else "➖"
                lines.append(f"{get_emoji(_RESOURCE_EMOJI_KEYS[r])} {_RESOURCE_LABELS[r]}: <b>{sign} {abs(v):,}</b>")
        lines.append("\nتأیید می‌کنی؟")
    else:
        verb = "اعطای" if op["kind"] == "grant" else "کسر"
        label = _RESOURCE_LABELS[op["resource"]]
        lines = [
            "📋 <b>جمع‌بندی عملیات</b>", "",
            f"👤 کاربر هدف: <b>{name}</b>",
            f"🎁 {verb}: <b>{op['amount']:,} {label}</b>",
            "\nتأیید می‌کنی؟",
        ]
    kb = InlineKeyboardMarkup([
        [btn(f"{get_emoji('confirm')} تأیید و اعمال", style=CONFIRM, callback_data="opc:confirm")],
        [btn(f"{get_emoji('edit')} تغییر مقدار", style=NAV, callback_data="opc:edit"),
         btn(f"{get_emoji('cancel')} لغو", style=DANGER, callback_data="opc:cancel")],
    ])
    return "\n".join(lines), kb


async def _reopen_user(query, context, target_id) -> None:
    try:
        data = await run_db(user_info, str(target_id))
        await safe_edit_message_text(
            query, _user_info_text(data), parse_mode="HTML",
            reply_markup=_user_manage_keyboard(data["user"].id, data["user"].is_banned),
        )
    except GameError:
        await safe_edit_message_text(query, "انجام شد.")


async def admin_op_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the confirm / edit / cancel of a pending grant or charge."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    verb = query.data.split(":")[1]
    op = context.user_data.get(_PENDING_OP)
    if op is None:
        await query.answer("این عملیات منقضی شده.", show_alert=True)
        return

    if verb == "cancel":
        context.user_data.pop(_PENDING_OP, None)
        await query.answer("لغو شد.")
        await _reopen_user(query, context, op["target_id"])
        return

    if verb == "edit":
        context.user_data.pop(_PENDING_OP, None)
        if op["kind"] == "charge":
            context.user_data[AWAITING_ADMIN_KEY] = {"action": "charge", "target_id": op["target_id"]}
            await query.answer()
            await query.message.reply_text(
                f"{get_emoji('edit')} سه عدد جدید با فاصله بفرست: طلا دی‌ان‌ای الماس (مثلاً <code>1000 50 20</code>).",
                parse_mode="HTML",
            )
        else:
            context.user_data[AWAITING_ADMIN_KEY] = {"action": op["kind"], "target_id": op["target_id"],
                                                     "resource": op["resource"]}
            await query.answer()
            label = _RESOURCE_LABELS[op["resource"]]
            await query.message.reply_text(
                "✏️ مبلغ جدید رو به تومان بفرست:" if op["resource"] == "wallet" else f"✏️ مقدار جدید {label} رو بفرست:")
        return

    if verb == "confirm":
        context.user_data.pop(_PENDING_OP, None)
        await query.answer("در حال اعمال…")
        if op["kind"] in ("grant", "deduct"):
            func = grant_resource if op["kind"] == "grant" else deduct_resource
            try:
                user, _ = await run_db(func, op["target_id"], op["resource"], op["amount"])
            except GameError as exc:
                await safe_edit_message_text(query, str(exc), reply_markup=InlineKeyboardMarkup([
                    [back_btn(f"admin_uinfo:{op['target_id']}", "بازگشت به کاربر")]]))
                return
            label = _RESOURCE_LABELS[op["resource"]]
            bal_lines = _balance_lines_for(user, [op["resource"]])
            if op["kind"] == "grant":
                reward = f"{op['amount']:,} {label}"
                dmed = await _notify_recipient(context, user, [reward], bal_lines,
                                               _wallet_dm(user, op["amount"]) if op["resource"] == "wallet" else "")
                confirm = _admin_op_confirm(user, f"اعطا شد ({reward})", bal_lines)
                if not dmed:
                    confirm += f"\n\n<i>{get_emoji('warning')} پیام به کاربر نرسید (بات رو استارت نزده یا بلاک کرده).</i>"
                try:
                    from game import ops_hub

                    await ops_hub.send_text(
                        context.bot, "moderation",
                        f"➕ <b>اعطا</b> · <code>{user.id}</code> · {display_name(user)}\n{reward}",
                    )
                except Exception:  # noqa: BLE001
                    pass
            else:
                confirm = _admin_op_confirm(user, f"کسر شد ({op['amount']:,} {label})", bal_lines)
                try:
                    from game import ops_hub

                    await ops_hub.send_text(
                        context.bot, "moderation",
                        f"➖ <b>کسر</b> · <code>{user.id}</code> · {display_name(user)}\n"
                        f"{op['amount']:,} {label}",
                    )
                except Exception:  # noqa: BLE001
                    pass
            await safe_edit_message_text(
                query, confirm, parse_mode="HTML",
                reply_markup=_user_manage_keyboard(user.id, user.is_banned),
            )
        else:  # charge
            try:
                user, new_values = await run_db(charge_user, op["target_id"], op["coins"], op["dna"], op["diamonds"])
            except GameError as exc:
                await safe_edit_message_text(query, str(exc))
                return
            amounts = {"coins": op["coins"], "dna": op["dna"], "diamonds": op["diamonds"]}
            positive = [r for r in ("coins", "dna", "diamonds") if amounts[r] > 0]
            dmed = None
            if positive:
                reward_bits = [f"{amounts[r]:,} {_RESOURCE_LABELS[r]}" for r in positive]
                dmed = await _notify_recipient(context, user, reward_bits, _balance_lines_for(user, positive))
            confirm = f"{get_emoji('confirm')} <b>{display_name(user)}</b> شارژ شد!\n\n" + _charge_summary(new_values)
            if dmed is False:
                confirm += f"\n\n<i>{get_emoji('warning')} پیام به کاربر نرسید (بات رو استارت نزده یا بلاک کرده).</i>"
            elif dmed:
                confirm += f"\n\n<i>{get_emoji('confirm')} پیام اطلاع‌رسانی برای کاربر هم فرستاده شد.</i>"
            await safe_edit_message_text(
                query, confirm, parse_mode="HTML",
                reply_markup=_user_manage_keyboard(user.id, user.is_banned),
            )
            try:
                from game import ops_hub

                bits = [f"{amounts[r]:,} {_RESOURCE_LABELS[r]}" for r in ("coins", "dna", "diamonds") if amounts[r]]
                await ops_hub.send_text(
                    context.bot, "moderation",
                    f"⚡ <b>شارژ</b> · <code>{user.id}</code> · {display_name(user)}\n"
                    + (" · ".join(bits) or "—"),
                )
            except Exception:  # noqa: BLE001
                pass
        return


async def admin_give_item_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open the same inline item builder as the shop, but targeted at ONE user: on save
    the contents are granted straight to them (no price) and they get a reward DM."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[_ISH_DRAFT] = {"title": None, "emoji": f"{get_emoji('gift')}", "price_coins": 0,
                                     "price_diamonds": 0, "contents": [], "max_per_user": 0,
                                     "target": "user", "target_user_id": target_id}
    await query.answer()
    await _ish_show_home(update, context)


_OGIFT_PAGE = 8


def _ogift_list_sync(target_id: int, page: int):
    from game import offer_gift
    from game.moderation import find_user_or_raise

    user = find_user_or_raise(str(target_id))
    rows = offer_gift.catalog()
    page = max(0, int(page))
    start = page * _OGIFT_PAGE
    chunk = rows[start: start + _OGIFT_PAGE]
    return user, rows, chunk, page, (len(rows) + _OGIFT_PAGE - 1) // _OGIFT_PAGE


def _ogift_screen(user, rows, chunk, page: int, pages: int) -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        f"{get_emoji('gift')} <b>اهدا افر / پک</b> — {display_name(user)} (<code>{user.id}</code>)",
        "",
        "از تمام افرهای روزانه/هفتگی، پیشنهاد ویژه و پک‌های ثابت یکی رو بزن تا همون محتوا رایگان بهش برسه.",
        f"<i>{len(rows)} مورد · صفحه {page + 1} از {max(1, pages)}</i>",
        "",
    ]
    kb_rows = []
    if not chunk:
        lines.append("<i>هیچ افر/پک فعالی برای اهدا نیست.</i>")
    for r in chunk:
        lines.append(f"{r['emoji']} <b>{html.escape(r['title'])}</b> · {r['tag']}")
        lines.append(f"┘ {html.escape(r['summary'])}")
        if r["price"]:
            lines.append(f"┘ قیمت فروشگاه: <code>{r['price']:,}</code> ت")
        lines.append("")
        kb_rows.append([btn(
            f"{r['emoji']} {r['title']}"[:64],
            emoji_key="btn_gift", style=CONFIRM,
            callback_data=f"adm_ogift_go:{user.id}:{r['kind']}:{r['id']}",
        )])
    nav = []
    if page > 0:
        nav.append(btn("◀️ قبل", style=NAV, callback_data=f"adm_ogift:{user.id}:{page - 1}"))
    if page + 1 < pages:
        nav.append(btn("بعد ▶️", style=NAV, callback_data=f"adm_ogift:{user.id}:{page + 1}"))
    if nav:
        kb_rows.append(nav)
    kb_rows.append([back_btn(f"admin_userback:{user.id}", "بازگشت به کاربر")])
    return "\n".join(lines), InlineKeyboardMarkup(kb_rows)


async def admin_ogift_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pick any catalog offer/pack and gift its contents to this player."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    parts = query.data.split(":")
    target_id, page = int(parts[1]), int(parts[2]) if len(parts) > 2 else 0
    try:
        user, rows, chunk, page, pages = await run_db(_ogift_list_sync, target_id, page)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, kb = _ogift_screen(user, rows, chunk, page, pages)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _ogift_do_sync(target_id: int, kind: str, offer_id: int):
    from game import offer_gift
    from game.moderation import find_user_or_raise

    user = find_user_or_raise(str(target_id))
    result = offer_gift.gift(user, kind, offer_id)
    return user, result


async def admin_ogift_go(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_s, kind, offer_s = query.data.split(":")
    try:
        user, result = await run_db(_ogift_do_sync, int(target_s), kind, int(offer_s))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ اهدا شد!")
    notes = result["notes"]
    bal = _balance_lines_for(user, ["coins", "dna", "diamonds"])
    dmed = await _notify_recipient(context, user, notes, bal)
    confirm = _admin_op_confirm(
        user, f"افر اهدا شد: {result['emoji']} {result['title']} ({' + '.join(notes)})", bal,
    )
    if not dmed:
        confirm += f"\n\n<i>{get_emoji('warning')} پیام به کاربر نرسید.</i>"
    await safe_edit_message_text(
        query, confirm, parse_mode="HTML",
        reply_markup=_user_manage_keyboard(user.id, user.is_banned),
    )


async def admin_givek_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start the custom-kaiju grant: the owner sends one line describing the creature."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "give_kaiju", "target_id": target_id}
    await query.answer()
    await safe_edit_message_text(
        query,
        "🦖 <b>اعطای کایجوی دلخواه</b>\n\n"
        "یک خط به این شکل بفرست:\n"
        "<code>&lt;نایابی&gt; &lt;سطح&gt; &lt;ستاره&gt; &lt;تعداد&gt; &lt;نام گونه یا عنصر&gt;</code>\n\n"
        "<b>مثال‌ها:</b>\n"
        "▫️ <code>mythic 100 5 1 الماس‌گون</code>\n"
        "▫️ <code>mythic 100 5 1 اخگرزاد</code>\n"
        "▫️ <code>legendary 80 4 1 کریستال</code>\n\n"
        "<blockquote>🔮 <b>کریستال:</b> زبرجد، یشم‌تن، بلورزاد، درخشنده، الماس‌گون\n"
        "⚛️ <b>پلاسما:</b> اخگرزاد، شهاب‌شکن، تندرمهر، آذرخش‌تن، شعله‌سای\n"
        "🔥 <b>آتش:</b> سیمرغ، اژدهاک، آذرگشسب، ضحاک، فرنبغ\n"
        "💧 <b>آب:</b> اپم‌نپات، آناهیتا، تیشتر، کرکس دریا، ماهی‌ور\n"
        "🪨 <b>خاک:</b> کرکدان، البرزکوه، اسپندارمذ، گاوبرمایه، سنگ‌دیو\n"
        "⚡ <b>برق:</b> بهرام، وایو، هما، رخش، شهباز</blockquote>",
        parse_mode="HTML",
    )


async def admin_givekmax_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start the MAXED-kaiju grant: the owner sends «<نایابی> <تعداد> <نام‌گونه>»."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "give_maxed_kaiju", "target_id": target_id}
    await query.answer()
    await safe_edit_message_text(
        query,
        f"{get_emoji('status_premium')} <b>اعطای کایجوی مکس</b>\n\n"
        "یک خط به این شکل بفرست:\n"
        "<code>&lt;نایابی&gt; &lt;تعداد&gt; &lt;نام گونه یا عنصر&gt;</code>\n\n"
        "<b>مثال‌ها:</b>\n"
        "▫️ <code>mythic 1 الماس‌گون</code>\n"
        "▫️ <code>mythic 1 اخگرزاد</code>\n"
        "▫️ <code>mythic 1 کریستال</code>\n\n"
        "<blockquote>🔮 <b>کریستال:</b> زبرجد، یشم‌تن، بلورزاد، درخشنده، الماس‌گون\n"
        "⚛️ <b>پلاسما:</b> اخگرزاد، شهاب‌شکن، تندرمهر، آذرخش‌تن، شعله‌سای\n"
        "🔥 <b>آتش:</b> سیمرغ، اژدهاک، آذرگشسب، ضحاک، فرنبغ\n"
        "💧 <b>آب:</b> اپم‌نپات، آناهیتا، تیشتر، کرکس دریا، ماهی‌ور\n"
        "🪨 <b>خاک:</b> کرکدان، البرزکوه، اسپندارمذ، گاوبرمایه، سنگ‌دیو\n"
        "⚡ <b>برق:</b> بهرام، وایو، هما، رخش، شهباز</blockquote>\n"
        "<i>سطح، ستاره و تمامی اعضا خودکار به سقف نهایی ارتقا می‌یابند.</i>",
        parse_mode="HTML",
    )


async def admin_givee_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start the custom-equipment grant: «<جایگاه> <نایابی> <سطح> <تعداد>»."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "give_equipment", "target_id": target_id}
    await query.answer()
    await safe_edit_message_text(
        query,
        f"{get_emoji('atk')} <b>اعطای تجهیزات دلخواه</b>\n"
        "یه خط بفرست به این شکل:\n"
        "<code>&lt;جایگاه&gt; &lt;نایابی&gt; &lt;سطح&gt; &lt;تعداد&gt;</code>\n\n"
        "مثال: <code>weapon mythic 25 2</code>\n"
        "<i>جایگاه: weapon/سلاح · armor/زره · rune/طلسم · offhand/غلاف — سطح تا سقف مطلق (۲۵). تعداد تا ۵۰.</i>",
        parse_mode="HTML",
    )


async def admin_maxbld_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Step 1 of maxing a player's buildings — ask for confirmation first."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    await query.answer()
    await safe_edit_message_text(
        query,
        f"{get_emoji('building')} <b>مکس‌کردن ساختمان‌ها</b>\n"
        f"مطمئنی؟ همه‌ی ساختمان‌های این کاربر به سطح بیشینه می‌رسن.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn(f"{get_emoji('confirm')} آره، مکس کن", style=CONFIRM, callback_data=f"admin_maxbld_do:{target_id}")],
            [btn("انصراف", style=DANGER, callback_data=f"admin_userback:{target_id}")],
        ]),
    )


async def admin_maxbld_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Step 2 — actually max out ALL of the player's buildings after confirmation."""
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    from game.moderation import admin_max_buildings

    try:
        res = await run_db(admin_max_buildings, target_id)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    u = res["user"]
    await query.answer("🏗 ساختمان‌ها مکس شدند!")
    await safe_edit_message_text(
        query,
        f"{get_emoji('confirm')} همه‌ی <b>{res['count']}</b> ساختمانِ <b>{display_name(u)}</b> "
        f"به سطح بیشینه ({res['max_level']}) رسیدند.",
        parse_mode="HTML",
        reply_markup=_user_manage_keyboard(u.id, u.is_banned),
    )


async def admin_grant_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, resource = query.data.split(":")
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "grant", "target_id": target_id, "resource": resource}
    await query.answer()
    label = _RESOURCE_LABELS[resource]
    if resource == "wallet":
        await safe_edit_message_text(query, "🟢 چند تومان به کیف پولش اضافه کنم؟ مثلاً <code>50,000</code>", parse_mode="HTML")
        return
    await safe_edit_message_text(query, f"🟢 چقدر {label} اعطا کنم؟ یه عدد مثبت بفرست:", parse_mode="HTML")


async def admin_deduct_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    _, target_id, resource = query.data.split(":")
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "deduct", "target_id": target_id, "resource": resource}
    await query.answer()
    label = _RESOURCE_LABELS[resource]
    if resource == "wallet":
        await safe_edit_message_text(query, "🟠 چند تومان از کیف پولش کم کنم؟ مثلاً <code>50,000</code>", parse_mode="HTML")
        return
    await safe_edit_message_text(query, f"🟠 چقدر {label} کسر کنم؟ یه عدد مثبت بفرست:", parse_mode="HTML")


async def admin_charge_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "charge", "target_id": target_id}
    await query.answer()
    await safe_edit_message_text(
        query,
        f"⚡ سه عدد با فاصله بفرست: {get_emoji('coin')} طلا، {get_emoji('dna')} دی‌ان‌ای، {get_emoji('diamond')} الماس\n"
        "(مثلاً <code>1000 50 20</code> — عدد منفی هم قبوله برای کسر کردن، مثل <code>-500 0 0</code>)",
        parse_mode="HTML",
    )


async def admin_lablevel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_lab_level", "target_id": target_id}
    await query.answer()
    from game.lab import LAB_MAX_LEVEL

    await safe_edit_message_text(
        query,
        f"🔬 سطح آزمایشگاه جدید رو بفرست (یه عدد بین 1 تا {LAB_MAX_LEVEL}):",
        parse_mode="HTML",
    )


async def admin_setcup_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    context.user_data[AWAITING_ADMIN_KEY] = {"action": "set_cup", "target_id": target_id}
    await query.answer()
    await safe_edit_message_text(
        query, f"{get_emoji('trophy')} مقدار کاپ جدید رو بفرست (یه عدد ۰ یا بیشتر):", parse_mode="HTML"
    )


async def admin_ban_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    try:
        user = await run_db(set_banned, target_id, True)
        data = await run_db(user_info, str(user.id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🔴 مسدود شد.")
    await safe_edit_message_text(query,
        _user_info_text(data), parse_mode="HTML", reply_markup=_user_manage_keyboard(user.id, True)
    )
    try:
        from game import ops_hub

        await ops_hub.send_text(
            context.bot, "moderation",
            f"🔴 <b>مسدود</b> · <code>{user.id}</code> · {display_name(user)}",
        )
    except Exception:  # noqa: BLE001
        pass


async def admin_unban_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    target_id = query.data.split(":")[1]
    try:
        user = await run_db(set_banned, target_id, False)
        data = await run_db(user_info, str(user.id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ رفع شد.")
    await safe_edit_message_text(query,
        _user_info_text(data), parse_mode="HTML", reply_markup=_user_manage_keyboard(user.id, False)
    )
    try:
        from game import ops_hub

        await ops_hub.send_text(
            context.bot, "moderation",
            f"✅ <b>رفع مسدود</b> · <code>{user.id}</code> · {display_name(user)}",
        )
    except Exception:  # noqa: BLE001
        pass


# ── daily-shop admin: per-day scheduling with inline price buttons ────────────
_DSHOP_DRAFT = "dshop_draft"


def _dshop_home_sync():
    from game import botconfig, shop

    days = []
    for offset in range(shop.DAILY_CYCLE):
        slot = shop.slot_for_offset(offset)
        days.append({"offset": offset, "slot": slot, "label": shop.DAY_LABELS[offset],
                     "configured": shop.day_is_configured(slot)})
    return days, botconfig.get_energy_refill_cost()


def _dshop_home_render(days, energy_cost) -> tuple[str, InlineKeyboardMarkup]:
    lines = [
        "🛒 <b>مدیریت شاپ روزانه</b>",
        "<blockquote>شاپ رو برای <b>امروز، فردا و پس‌فردا</b> جدا تنظیم کن. برنامه هر 3 روز "
        "تکرار می‌شه؛ روزی که تنظیم نکنی، همون چیزی که 3 روز قبل بود می‌مونه.</blockquote>",
        "",
        f"⚡ <b>هزینه شارژ کامل انرژی:</b> {energy_cost} 💎",
    ]
    rows = [[btn(f"⚡ هزینه‌ی شارژ ({energy_cost} 💎)", style=PRIMARY, callback_data="dshop:energy")]]
    for d in days:
        tag = f"{get_emoji('confirm')} تنظیم‌شده" if d["configured"] else f"{get_emoji('sub_silver')}️ پیش‌فرض (چرخشی)"
        rows.append([btn(f"🗓 {d['label']} — {tag}", style=ADMIN, callback_data=f"dshop:day:{d['offset']}")])
    rows.append([btn("➕ افزودن آیتم جدید", style=CONFIRM, callback_data="dshop:additem")])
    rows.append([btn(f"{get_emoji('delete')} حذف دائمی آیتم", style=DANGER, callback_data="dshop:dellist")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def dailyshop_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    context.user_data.pop(_DSHOP_DRAFT, None)
    days, energy_cost = await run_db(_dshop_home_sync)
    text, keyboard = _dshop_home_render(days, energy_cost)
    if update.callback_query is not None:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


def _cur_glyph(currency: str) -> str:
    return f"{get_emoji('diamond')}" if currency == "diamonds" else f"{get_emoji('coin')}"


def _limit_label(n: int) -> str:
    return {1: "1 بار/روز", 2: "2 بار/روز"}.get(int(n or 0), "نامحدود")


def _limit_tag(n: int) -> str:
    return {1: "🛒1", 2: "🛒2"}.get(int(n or 0), "🛒∞")


def _dshop_draft(context) -> dict | None:
    return context.user_data.get(_DSHOP_DRAFT)


def _dshop_day_render(draft: dict) -> tuple[str, InlineKeyboardMarkup]:
    """Screen A — the day editor: every offer as a row (price button + on/off), plus
    confirm / cancel at the bottom. Each price button shows the offer's live price."""
    from game import shop

    label = shop.DAY_LABELS.get(draft["offset"], "")
    active_n = sum(1 for s in draft["states"] if s["active"])
    lines = [
        f"🗓 <b>تنظیم شاپ {label}</b>",
        f"<blockquote>روی قیمتِ هر آفر بزن تا عوضش کنی، و با 🟢/🔴 روشن/خاموشش کن. "
        f"الان <b>{active_n}</b> آفر فعاله. آخرش «تأیید» رو بزن تا ذخیره شه.</blockquote>",
    ]
    rows = []
    for s in draft["states"]:
        cur = _cur_glyph(s["currency"])
        lim = _limit_tag(s.get("limit", 0))
        rows.append([
            btn(f"{s['emoji']} {s['title']}: {s['cost']:,} {cur} · {lim}", style=(ADMIN if s["active"] else NAV),
                callback_data=f"dshop:pp:{s['key']}"),
            btn(f"{get_emoji('poison')}" if s["active"] else "🔴", style=(CONFIRM if s["active"] else DANGER),
                callback_data=f"dshop:tog:{s['key']}"),
        ])
    rows.append([btn("📋 کپی به روز دیگه", style=SHOP, callback_data="dshop:copymenu")])
    rows.append([
        btn(f"{get_emoji('confirm')} تأیید و ذخیره", style=CONFIRM, callback_data="dshop:save"),
        btn(f"{get_emoji('cancel')} لغو", style=DANGER, callback_data="dshop:cancel"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _dshop_price_render(draft: dict, key: str) -> tuple[str, InlineKeyboardMarkup]:
    """Screen B — the inline price picker for one offer: preset amounts for the current
    currency, a currency switch, a custom option, and back to the day editor."""
    from game import shop

    s = next((x for x in draft["states"] if x["key"] == key), None)
    if s is None:
        return _dshop_day_render(draft)
    cur = _cur_glyph(s["currency"])
    presets = shop.DIAMOND_PRICE_PRESETS if s["currency"] == "diamonds" else shop.COIN_PRICE_PRESETS
    cur_limit = int(s.get("limit", 0) or 0)
    lines = [
        f"💰 <b>قیمت «{s['title']}»</b>",
        f"<blockquote>قیمت فعلی: <b>{s['cost']:,}</b> {cur}\n"
        f"سقف خرید فعلی: <b>{_limit_label(cur_limit)}</b>\n"
        "یکی از قیمت‌های زیر رو بزن یا دلخواه بده:</blockquote>",
    ]
    rows = []
    row = []
    for v in presets:
        row.append(btn(f"{cur} {v:,}", style=ADMIN, callback_data=f"dshop:sp:{key}:{s['currency']}:{v}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    other = "coins" if s["currency"] == "diamonds" else "diamonds"
    rows.append([btn(f"🔁 تبدیل به {'طلا' if other == 'coins' else 'الماس'}", style=SHOP,
                     callback_data=f"dshop:sc:{key}:{other}")])
    rows.append([btn("🔢 قیمت دلخواه", style=NAV, callback_data=f"dshop:cx:{key}")])
    # per-day purchase limit: 1 / 2 / unlimited (the active one is marked)
    def _lim_btn(n, label):
        mark = f"{get_emoji('confirm')} " if cur_limit == n else ""
        return btn(f"{mark}{label}", style=(CONFIRM if cur_limit == n else NAV),
                   callback_data=f"dshop:lim:{key}:{n}")
    lines.append("\n🛒 <b>تعداد قابل خرید (در روز):</b>")
    rows.append([_lim_btn(1, "1 بار"), _lim_btn(2, "2 بار"), _lim_btn(0, "بی‌نهایت")])
    rows.append([btn("🔢 عدد دلخواه", style=NAV, callback_data=f"dshop:limx:{key}")])
    rows.append([btn("↩️ بازگشت به آفرها", style=NAV, callback_data="dshop:back")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def _dshop_show_day(query, context) -> None:
    draft = _dshop_draft(context)
    if draft is None:
        await dailyshop_panel_from_query(query, context)
        return
    text, keyboard = _dshop_day_render(draft)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def dailyshop_panel_from_query(query, context) -> None:
    context.user_data.pop(_DSHOP_DRAFT, None)
    days, energy_cost = await run_db(_dshop_home_sync)
    text, keyboard = _dshop_home_render(days, energy_cost)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


async def dailyshop_builder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    from game import shop

    parts = query.data.split(":")
    verb = parts[1]

    if verb == "energy":
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "energy_cost"}
        await query.answer()
        await query.message.reply_text(
            f"{get_emoji('energy')} هزینه‌ی جدید شارژ کامل انرژی رو به <b>الماس</b> بفرست (فقط عدد، مثلاً <code>25</code>):",
            parse_mode="HTML",
        )
        return

    if verb == "additem":  # start the item builder, targeting the daily-shop catalog
        context.user_data[_ISH_DRAFT] = {"title": None, "emoji": f"{get_emoji('gift')}", "price_coins": 0,
                                         "price_diamonds": 0, "contents": [], "max_per_user": 0,
                                         "target": "daily"}
        await query.answer()
        await _ish_show_home(update, context)
        return

    if verb == "dellist":  # list catalog items to permanently delete
        items = await run_db(shop.catalog_items)
        rows = [[btn(f"🗑 {it['emoji']} {it['title']}", style=DANGER, callback_data=f"dshop:del:{it['key']}")]
                for it in items]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="dshop:cancel")])
        await query.answer()
        await safe_edit_message_text(
            query,
            f"{get_emoji('delete')} <b>حذف دائمی آیتم از کاتالوگ شاپ روزانه</b>\n\n"
            "<blockquote>کدوم آیتم برای همیشه حذف بشه؟ از همه‌ی روزها هم پاک می‌شه و "
            "دیگه برنمی‌گرده.</blockquote>",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if verb == "del":  # confirm delete of one catalog item
        key = parts[2]
        by_key = await run_db(shop.catalog_by_key)
        it = by_key.get(key)
        if it is None:
            await query.answer("این آیتم دیگه نیست.", show_alert=True)
            await dailyshop_panel_from_query(query, context)
            return
        await query.answer()
        await safe_edit_message_text(
            query,
            f"⚠️ آیتم «{it['emoji']} {it['title']}» برای همیشه حذف بشه؟",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn(f"{get_emoji('confirm')} بله، حذف کن", style=DANGER, callback_data=f"dshop:delc:{key}")],
                [btn(f"{get_emoji('cancel')} نه", style=NAV, callback_data="dshop:dellist")],
            ]),
        )
        return

    if verb == "delc":  # do the permanent delete
        await run_db(shop.delete_catalog_item, parts[2])
        await query.answer("🗑 حذف شد.", show_alert=True)
        await dailyshop_panel_from_query(query, context)
        return

    if verb == "day":
        offset = int(parts[2])
        slot = shop.slot_for_offset(offset)
        states = await run_db(shop.day_offer_states, slot)
        context.user_data[_DSHOP_DRAFT] = {"offset": offset, "slot": slot, "states": states}
        await query.answer()
        await _dshop_show_day(query, context)
        return

    if verb == "cancel":
        await query.answer("لغو شد.")
        await dailyshop_panel_from_query(query, context)
        return

    if verb == "back":
        await query.answer()
        await _dshop_show_day(query, context)
        return

    # everything below needs an active draft
    draft = _dshop_draft(context)
    if draft is None:
        await query.answer("جلسه‌ی ویرایش منقضی شده، دوباره باز کن.", show_alert=True)
        await dailyshop_panel_from_query(query, context)
        return

    if verb == "tog":
        for s in draft["states"]:
            if s["key"] == parts[2]:
                s["active"] = not s["active"]
                break
        await query.answer()
        await _dshop_show_day(query, context)
        return

    if verb == "pp":  # open the price picker for one offer
        await query.answer()
        text, keyboard = _dshop_price_render(draft, parts[2])
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    if verb == "sc":  # switch an offer's currency (then re-show presets)
        key, currency = parts[2], parts[3]
        for s in draft["states"]:
            if s["key"] == key:
                s["currency"] = currency
                break
        await query.answer()
        text, keyboard = _dshop_price_render(draft, key)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    if verb == "sp":  # set an offer's price from a preset
        key, currency, amount = parts[2], parts[3], int(parts[4])
        for s in draft["states"]:
            if s["key"] == key:
                s["currency"] = currency
                s["cost"] = max(0, amount)
                s["active"] = True  # setting a price implies it's on
                break
        await query.answer("قیمت ثبت شد.")
        await _dshop_show_day(query, context)
        return

    if verb == "lim":  # set an offer's per-day purchase limit (0 = unlimited)
        key, n = parts[2], int(parts[3])
        for s in draft["states"]:
            if s["key"] == key:
                s["limit"] = max(0, n)
                s["active"] = True
                break
        await query.answer("سقف خرید ثبت شد.")
        text, keyboard = _dshop_price_render(draft, key)
        await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)
        return

    if verb == "limx":  # ask for a custom per-day purchase limit
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "dshop_limit", "key": parts[2]}
        await query.answer()
        await query.message.reply_text(
            "🔢 سقف خرید روزانه رو به عدد بفرست (<code>0</code> = نامحدود، مثلاً <code>5</code>):",
            parse_mode="HTML",
        )
        return

    if verb == "cx":  # ask for a custom price via text
        context.user_data[AWAITING_ADMIN_KEY] = {"action": "dshop_custom", "key": parts[2]}
        await query.answer()
        await query.message.reply_text(
            "🔢 قیمت دلخواه رو بفرست، مثل <code>30 جم</code> یا <code>1000 طلا</code>:",
            parse_mode="HTML",
        )
        return

    if verb == "save":
        await run_db(shop.save_day, draft["slot"], draft["states"])
        context.user_data.pop(_DSHOP_DRAFT, None)
        await query.answer("✅ ذخیره شد!", show_alert=True)
        await dailyshop_panel_from_query(query, context)
        return

    if verb == "copymenu":  # pick which OTHER day to copy this whole config into
        cur = draft["offset"]
        rows = [[btn(f"📋 کپی به {shop.DAY_LABELS[o]}", style=SHOP, callback_data=f"dshop:copyto:{o}")]
                for o in range(shop.DAILY_CYCLE) if o != cur]
        rows.append([btn("↩️ بازگشت", style=NAV, callback_data="dshop:back")])
        await query.answer()
        await safe_edit_message_text(
            query,
            f"📋 <b>کپی کامل شاپ «{shop.DAY_LABELS[cur]}» به کدوم روز؟</b>\n\n"
            "<blockquote>همه‌ی آفرها با قیمت و سقف خریدشون به اون روز کپی و ذخیره می‌شن "
            "(محتوای فعلی اون روز جایگزین می‌شه).</blockquote>",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if verb == "copyto":  # copy the current draft into another slot; save both days
        dst = int(parts[2])

        def _save_both():
            shop.save_day(draft["slot"], draft["states"])       # keep the source as edited
            shop.save_day(shop.slot_for_offset(dst), draft["states"])  # and copy into the target

        await run_db(_save_both)
        context.user_data.pop(_DSHOP_DRAFT, None)
        await query.answer(f"✅ به «{shop.DAY_LABELS[dst]}» کپی و ذخیره شد!", show_alert=True)
        await dailyshop_panel_from_query(query, context)
        return

    await query.answer()


async def capture_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    awaiting = context.user_data.pop(AWAITING_ADMIN_KEY, None)
    if awaiting is None:
        return
    message = update.effective_message
    action = awaiting["action"]
    text = (message.text or "").strip()

    if action == "gsale_reason":
        from bot.handlers.globalsale_admin import capture_reason

        # re-stash was already popped — capture_reason only needs the text
        context.user_data[AWAITING_ADMIN_KEY] = awaiting  # capture_reason clears it
        await capture_reason(update, context, text)
        return

    if action == "discount_field":
        from bot.handlers.discount_admin import capture_value

        await capture_value(update, context, awaiting["field"], text)
        return

    if action in ("user_info", "user_search"):
        # exact id/username → open directly; otherwise show matching candidates.
        # never stay silent: paste like «ر@Rytck» used to miss, and a bad HTML
        # parse used to swallow the reply with no feedback.
        try:
            exact = None
            try:
                exact = await run_db(user_info, text)
            except GameError:
                exact = None
            if exact is not None:
                user = exact["user"]
                body = _user_info_text(exact)
                kb = _user_manage_keyboard(user.id, user.is_banned)
                try:
                    await message.reply_text(body, parse_mode="HTML", reply_markup=kb)
                except TelegramError:
                    logger.exception("user_search exact reply failed for %r", text)
                    await message.reply_text(alert_text(body, 3500), reply_markup=kb)
                return
            matches = await run_db(search_users, text)
            if not matches:
                # if they typed a game word («موجودی», «ارتقا», …) leave search mode
                # so the private keyword router can open that panel
                from game import keywords as _kw

                if _kw.match(text) is not None:
                    return
                context.user_data[AWAITING_ADMIN_KEY] = awaiting
                await message.reply_text("کاربری پیدا نشد. یه آیدی، @یوزرنیم یا بخشی از اسم دیگه بفرست:")
                return
            rows = [[_user_row_button(m)] for m in matches]
            rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
            await message.reply_text(
                f"🔍 <b>{len(matches)} کاربر پیدا شد</b> — یکی رو انتخاب کن:",
                parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
            )
        except Exception:
            logger.exception("user_search failed for %r", text)
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text("خطا در جستجو. دوباره آیدی یا @یوزرنیم رو بفرست:")
        return

    if action == "admin_axfer_to":
        from_id = int(awaiting["from_id"])
        raw = text.strip().lstrip("@")
        if not raw.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text("فقط آیدی عددی تلگرام مقصد رو بفرست (یا /cancel):")
            return
        to_id = int(raw)
        from game.account_transfer import preview_transfer

        try:
            info = await run_db(preview_transfer, from_id, to_id)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"❌ {exc}\nآیدی دیگه بفرست یا /cancel:", parse_mode="HTML")
            return
        if info.get("overwrite_dest"):
            rows = [[
                btn("☢️ ادامه — تأیید تایپی", emoji_key="btn_delete", style=DANGER,
                    callback_data=f"admin_axfer_ask:{from_id}:{to_id}"),
                btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER,
                    callback_data=f"admin_axfer_cancel:{from_id}"),
            ]]
        else:
            rows = [[
                btn("بله، منتقل کن", emoji_key="btn_confirm", style=CONFIRM,
                    callback_data=f"admin_axfer_do:{from_id}:{to_id}"),
                btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER,
                    callback_data=f"admin_axfer_cancel:{from_id}"),
            ]]
        await message.reply_text(
            _axfer_preview_text(info),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if action == "admin_axfer_phrase":
        from game.account_transfer import confirm_phrases_match, transfer_account

        from_id = int(awaiting["from_id"])
        to_id = int(awaiting["to_id"])
        expected = awaiting.get("phrase") or ""
        if not confirm_phrases_match(text, expected):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"❌ عبارت درست نیست.\n"
                f"دقیقاً این رو بفرست (کپی کن):\n<code>{html.escape(expected)}</code>\n"
                "یا /cancel",
                parse_mode="HTML",
            )
            return

        try:
            res = await run_db(transfer_account, from_id, to_id, confirm=expected)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"❌ {exc}", parse_mode="HTML")
            return
        await message.reply_text(
            f"✅ <b>اکانت منتقل شد</b> (با جایگزینی مقصد)\n\n"
            f"<code>{res['from_id']}</code> → <code>{res['to_id']}</code>\n"
            f"🦖 {res['creatures']} موجود · "
            f"FK {res['fk_rows']:,} · raw {res['raw_rows']:,}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("👤 پروفایل مقصد", style=PRIMARY, callback_data=f"admin_userback:{to_id}")],
                [back_btn("admin_menu:admin_home", "پنل ادمین")],
            ]),
        )
        return

    if action == "admin_c_transfer":
        cid = int(awaiting["cid"])
        old_tid = awaiting["target_id"]
        rarity = awaiting["rarity"]
        page = awaiting["page"]
        from game.moderation import admin_transfer_creature

        try:
            creature, old_owner, new_owner = await run_db(admin_transfer_creature, cid, text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"❌ {exc}\nلطفاً شناسه یا یوزرنیم معتبر دیگری ارسال کنید (یا /cancel برای لغو):")
            return

        reply_kb = InlineKeyboardMarkup(
            [
                [btn("🔙 بازگشت به کلکسیون کاربر قبلی", emoji_key="btn_back", callback_data=f"admin_clist:{old_owner.id}:{rarity}:{page}")],
                [btn(f"👤 کاربر مقصد ({new_owner.id})", callback_data=f"admin_userback:{new_owner.id}")],
            ]
        )
        await message.reply_text(
            f"✅ <b>انتقال با موفقیت انجام شد!</b>\n\n"
            f"🦖 کایجوی <b>#{creature.id} ({html.escape(creature.name)})</b>\n"
            f"از: <b>{display_name(old_owner)}</b> (<code>{old_owner.id}</code>)\n"
            f"به: <b>{display_name(new_owner)}</b> (<code>{new_owner.id}</code>) با موفقیت منتقل شد.",
            parse_mode="HTML",
            reply_markup=reply_kb,
        )
        return

    if action == "give_kaiju":
        from game.moderation import admin_give_kaiju

        try:
            res = await run_db(admin_give_kaiju, awaiting["target_id"], text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting  # keep waiting for a valid line
            await message.reply_text(str(exc), parse_mode="HTML")
            return
        u = res["user"]
        await message.reply_text(
            f"{get_emoji('confirm')} <b>{res['count']}× {res['species']}</b> "
            f"[{constants.RARITY_LABELS[res['rarity']]}] {f'{get_emoji('star')}' * res['star']} سطح {res['level']} "
            f"به <b>{display_name(u)}</b> داده شد.",
            parse_mode="HTML",
            reply_markup=_user_manage_keyboard(u.id, u.is_banned),
        )
        return

    if action == "give_maxed_kaiju":
        from game.moderation import admin_give_maxed_kaiju

        try:
            res = await run_db(admin_give_maxed_kaiju, awaiting["target_id"], text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(str(exc), parse_mode="HTML")
            return
        u = res["user"]
        await message.reply_text(
            f"{get_emoji('confirm')} <b>{res['count']}× {res['species']}</b> "
            f"[{constants.RARITY_LABELS[res['rarity']]}] {f'{get_emoji('star')}' * res['star']} سطح {res['level']} "
            f"🌟 <b>مکس کامل</b> (اعضا هم بیشینه) به <b>{display_name(u)}</b> داده شد.",
            parse_mode="HTML",
            reply_markup=_user_manage_keyboard(u.id, u.is_banned),
        )
        return

    if action == "give_equipment":
        from game.moderation import admin_give_equipment

        try:
            res = await run_db(admin_give_equipment, awaiting["target_id"], text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(str(exc), parse_mode="HTML")
            return
        u = res["user"]
        await message.reply_text(
            f"{get_emoji('confirm')} <b>{res['count']}× {res['name']}</b> "
            f"({res['slot_label']}) [{constants.RARITY_LABELS[res['rarity']]}] +{res['level']} "
            f"به <b>{display_name(u)}</b> داده شد.",
            parse_mode="HTML",
            reply_markup=_user_manage_keyboard(u.id, u.is_banned),
        )
        return

    if action == "autogift_set":
        from game import autogift

        parts = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).replace(",", "").split()
        if len(parts) not in (3, 4) or not all(p.isdigit() for p in parts):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} این‌طوری بفرست: <code>روز طلا دی‌ان‌ای [الماس]</code> — مثلاً <code>4 5000 200</code>",
                parse_mode="HTML")
            return
        days, coins, dna = int(parts[0]), int(parts[1]), int(parts[2])
        diamonds = int(parts[3]) if len(parts) == 4 else 0
        try:
            await run_db(autogift.configure, days, coins, dna, diamonds)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(alert_text(exc, 3500))
            return
        text_, kb = await run_db(_autogift_view)
        await message.reply_text("✅ ذخیره و روشن شد.\n\n" + text_, parse_mode="HTML", reply_markup=kb)
        return

    if action == "gift_all":
        parts = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).replace(",", "").split()
        if len(parts) != 3 or not all(p.lstrip("-").isdigit() for p in parts):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} سه عدد با فاصله بفرست، مثلاً: <code>1000 50 10</code>", parse_mode="HTML")
            return
        coins, dna, diamonds = (int(p) for p in parts)
        if coins <= 0 and dna <= 0 and diamonds <= 0:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} حداقل یکی از مقدارها باید مثبت باشه.", parse_mode="HTML")
            return
        draft = _gift_all_draft(context)
        draft["coins"], draft["dna"], draft["diamonds"] = coins, dna, diamonds
        await message.reply_text(
            _gift_all_confirm_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_confirm_kb(draft),
        )
        return

    if action == "gift_all_note":
        draft = _gift_all_draft(context)
        note = "" if text.strip() in ("-", "—", "بدون", "خالی") else text.strip()
        draft["note"] = note[:500]
        await message.reply_text(
            _gift_all_confirm_text(draft), parse_mode="HTML",
            reply_markup=_gift_all_confirm_kb(draft),
        )
        return

    if action == "add_admin":
        from game import admins

        try:
            user = await run_db(admins.add_admin, text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            f"✅ <b>{display_name(user)}</b> حالا ادمینه (همه‌کاره جز مدیریت ادمین‌ها).",
            parse_mode="HTML",
        )
        return

    if action == "dm_user":
        target_id = awaiting["target_id"]
        try:
            await context.bot.send_message(chat_id=target_id, text=f"✉️ <b>پیام از مدیریت:</b>\n\n{text}", parse_mode="HTML")
        except TelegramError:
            await message.reply_text(f"{get_emoji('warning')} نشد بفرستم — احتمالاً کاربر بات رو بلاک کرده یا استارت نزده.", parse_mode="HTML")
            return
        await message.reply_text(f"✅ پیام به کاربر <code>{target_id}</code> فرستاده شد.", parse_mode="HTML")
        return

    if action == "set_lab_level":
        from game.lab import LAB_MAX_LEVEL

        if not text.isdigit() or not (1 <= int(text) <= LAB_MAX_LEVEL):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"⚠️ یه عدد بین 1 تا {LAB_MAX_LEVEL} بفرست.")
            return
        try:
            user, new_level = await run_db(set_lab_level, awaiting["target_id"], int(text))
            data = await run_db(user_info, str(user.id))
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            f"{get_emoji('confirm')} سطح آزمایشگاه <b>{display_name(user)}</b> روی <b>{new_level}</b> تنظیم شد.",
            parse_mode="HTML",
            reply_markup=_user_manage_keyboard(user.id, user.is_banned),
        )
        return

    if action == "set_cup":
        if not text.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد ۰ یا بیشتر بفرست.", parse_mode="HTML")
            return
        try:
            user, new_cup = await run_db(set_cup, awaiting["target_id"], int(text))
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            f"{get_emoji('confirm')} کاپِ <b>{display_name(user)}</b> روی <b>{new_cup:,}</b> تنظیم شد.",
            parse_mode="HTML",
            reply_markup=_user_manage_keyboard(user.id, user.is_banned),
        )
        return

    if action in ("grant", "deduct"):
        text = text.replace(",", "").replace("٬", "").replace("،", "")
        if not text.isdigit() or int(text) <= 0:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد مثبت بفرست.", parse_mode="HTML")
            return
        try:
            name = await run_db(_display_name_sync, awaiting["target_id"])
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        op = {"kind": action, "target_id": awaiting["target_id"], "resource": awaiting["resource"],
              "amount": int(text), "name": name}
        context.user_data[_PENDING_OP] = op
        op_text, kb = _pending_op_screen(op)
        await message.reply_text(op_text, parse_mode="HTML", reply_markup=kb)
        return

    if action == "charge":
        parts = text.split()
        if len(parts) != 3 or not all(_is_signed_int(p) for p in parts):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} سه عدد با فاصله بفرست، مثلاً: <code>1000 50 20</code>", parse_mode="HTML")
            return
        coins, dna, diamonds = (int(p) for p in parts)
        if coins == 0 and dna == 0 and diamonds == 0:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} حداقل یکی از مقدارها باید غیرصفر باشه.", parse_mode="HTML")
            return
        try:
            name = await run_db(_display_name_sync, awaiting["target_id"])
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        op = {"kind": "charge", "target_id": awaiting["target_id"], "coins": coins, "dna": dna,
              "diamonds": diamonds, "name": name}
        context.user_data[_PENDING_OP] = op
        op_text, kb = _pending_op_screen(op)
        await message.reply_text(op_text, parse_mode="HTML", reply_markup=kb)
        return

    if action == "delete_creature":
        if not text.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه شماره‌ی معتبر بفرست.", parse_mode="HTML")
            return
        creature_id = int(text)
        try:
            creature, owner_name = await run_db(_delete_creature_preview_sync, creature_id)
        except GameError as exc:
            await message.reply_text(alert_text(exc, 3500))
            return
        await message.reply_text(
            _delete_creature_confirm_text(creature, owner_name),
            parse_mode="HTML",
            reply_markup=_delete_creature_confirm_keyboard(creature_id),
        )
        return

    if action == "set_group_link":
        raw = text
        if "|" in raw:
            url_part, title_part = raw.split("|", 1)
        else:
            url_part, title_part = raw, ""
        url = url_part.strip()
        title = title_part.strip()
        # accept t.me/... without scheme; require a plausible link otherwise
        if url.startswith("t.me/") or url.startswith("@"):
            url = "https://t.me/" + url.lstrip("@").removeprefix("t.me/")
        if not (url.startswith("http://") or url.startswith("https://")):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} لینک معتبر نیست. باید با <code>https://</code> شروع شه یا مثل "
                "<code>https://t.me/mygroup</code> باشه. دوباره بفرست:",
                parse_mode="HTML",
            )
            return
        await run_db(botconfig.set_group_link, url, title)
        shown_title = title or botconfig.DEFAULT_GROUP_TITLE
        await message.reply_text(
            f"✅ دکمه‌ی گروه تنظیم شد.\nلینک: <code>{url}</code>\nمتن دکمه: <b>{shown_title}</b>\n\n"
            "حالا ته منوی اصلیِ همه‌ی بازیکن‌ها نشون داده می‌شه.",
            parse_mode="HTML",
        )
        return

    if action in ("pack_create", "pack_edit"):
        try:
            fields = _parse_pack_line(text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"⚠️ {exc}", parse_mode="HTML")
            return
        try:
            if action == "pack_edit":
                p = await run_db(purchase.update_pack, awaiting["pack_id"],
                                 fields["title"], fields["coins"], fields["dna"], fields["diamonds"],
                                 fields["price_toman"], fields["discount_percent"])
                note = f"{get_emoji('confirm')} پک ویرایش شد."
            else:
                p = await run_db(purchase.create_pack,
                                 fields["title"], fields["coins"], fields["dna"], fields["diamonds"],
                                 fields["price_toman"], fields["discount_percent"])
                note = f"{get_emoji('confirm')} پک ساخته شد."
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"⚠️ {exc}", parse_mode="HTML")
            return
        await message.reply_text(f"{note}\n\n{_pack_line(p)}", parse_mode="HTML")
        await packs_panel(update, context)
        return

    if action == "set_buy_prices":
        parts = text.replace("،", " ").split()
        try:
            coins, dna, diamonds = (float(parts[0]), float(parts[1]), float(parts[2]))
        except (ValueError, IndexError):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} سه عدد با فاصله بفرست: طلا دی‌ان‌ای الماس (مثلاً <code>0.2 5 50</code>).", parse_mode="HTML")
            return
        await run_db(botconfig.set_buy_prices, coins, dna, diamonds)
        await _show_buy_panel(update, f"{get_emoji('confirm')} قیمت‌ها ثبت شد.")
        return

    if action == "set_buy_min":
        raw = text.replace(",", "").replace("،", "").replace("٬", "").strip()
        if not raw.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} فقط یه عدد بفرست (تومان)، مثلاً <code>50000</code>.", parse_mode="HTML")
            return
        await run_db(botconfig.set_buy_min, int(raw))
        note = f"حداقل خرید روی {int(raw):,} تومان تنظیم شد." if int(raw) > 0 else "حداقل خرید برداشته شد."
        await _show_buy_panel(update, f"✅ {note}")
        return

    if action == "set_buy_channel":
        # PTB 22.x exposes the forward source via `forward_origin` (MessageOriginChannel
        # has `.chat`); `forward_from_chat` is the deprecated/removed old attribute.
        channel_id = None
        origin = getattr(message, "forward_origin", None)
        if origin is not None and getattr(origin, "chat", None) is not None:
            channel_id = origin.chat.id
        else:
            fwd = getattr(message, "forward_from_chat", None)
            if fwd is not None and getattr(fwd, "id", None):
                channel_id = fwd.id
        if channel_id is None:
            raw = (text or "").strip().replace(" ", "")
            if not (raw.lstrip("-").isdigit()):
                context.user_data[AWAITING_ADMIN_KEY] = awaiting
                await message.reply_text(
                    f"{get_emoji('warning')} یا یه پیام از کانال رو فوروارد کن، یا آیدی عددی کانال رو بفرست "
                    "(مثل <code>-1001234567890</code>)، یا <code>0</code> برای حذف.",
                    parse_mode="HTML",
                )
                return
            channel_id = int(raw)
        await run_db(botconfig.set_buy_channel_id, channel_id if channel_id else None)
        if channel_id:
            # verify the bot can post there
            try:
                probe = await context.bot.send_message(chat_id=channel_id, text=f"{get_emoji('confirm')} کانال گزارش خرید تنظیم شد.", parse_mode="HTML")
                try:
                    await context.bot.delete_message(chat_id=channel_id, message_id=probe.message_id)
                except Exception:  # noqa: BLE001
                    pass
                note = f"کانال گزارش خرید روی <code>{channel_id}</code> تنظیم شد."
            except Exception:  # noqa: BLE001
                note = (f"کانال روی <code>{channel_id}</code> ثبت شد، ولی نتونستم توش پیام بدم — "
                        "مطمئن شو ربات توی کانال <b>ادمین</b> باشه.")
        else:
            note = "کانال گزارش خرید حذف شد (گزارش‌ها فقط به پیوی مالک می‌رن)."
        await _show_buy_panel(update, f"✅ {note}")
        return

    if action == "set_buy_card":
        num_part, holder_part = (text.split("|", 1) + [""])[:2] if "|" in text else (text, "")
        number = "".join(ch for ch in num_part if ch.isdigit())
        if len(number) < 12:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} شماره کارت معتبر نیست (حداقل ۱۲ رقم). دوباره بفرست.", parse_mode="HTML")
            return
        await run_db(botconfig.set_buy_card, number, holder_part.strip())
        await _show_buy_panel(update, f"{get_emoji('confirm')} کارت ثبت شد.")
        return

    if action == "set_zibal_merchant":
        raw = (text or "").strip()
        if raw in ("-", "—", "حذف", "clear", "0"):
            await run_db(botconfig.set_zibal_merchant, "")
            await _show_buy_panel(update, f"{get_emoji('confirm')} مرچنت ذخیره‌شده پاک شد.")
            return
        if len(raw) < 3:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} مرچنت خیلی کوتاهه. دوباره بفرست یا <code>-</code> برای پاک کردن.",
                parse_mode="HTML",
            )
            return
        await run_db(botconfig.set_zibal_merchant, raw)
        await _show_buy_panel(update, f"{get_emoji('confirm')} مرچنت زیبال ذخیره شد.")
        return

    if action == "set_zibal_callback":
        raw = (text or "").strip()
        if raw in ("-", "—", "حذف", "clear", "0"):
            await run_db(botconfig.set_zibal_callback_base, "")
            await _show_buy_panel(update, f"{get_emoji('confirm')} callback پاک شد (از WEBHOOK_URL استفاده می‌شه).")
            return
        if not (raw.startswith("http://") or raw.startswith("https://") or "." in raw):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} یه آدرس معتبر بفرست مثل <code>https://starsino.ir</code>.",
                parse_mode="HTML",
            )
            return
        await run_db(botconfig.set_zibal_callback_base, raw)
        await _show_buy_panel(update, f"{get_emoji('confirm')} آدرس callback زیبال ذخیره شد.")
        return

    if action == "set_buy_link":
        raw = text
        url_part, title_part = (raw.split("|", 1) + [""])[:2] if "|" in raw else (raw, "")
        url = url_part.strip()
        title = title_part.strip()
        if url.startswith("t.me/") or url.startswith("@"):
            url = "https://t.me/" + url.lstrip("@").removeprefix("t.me/")
        if not (url.startswith("http://") or url.startswith("https://")):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} لینک معتبر نیست. باید با <code>https://</code> شروع شه. دوباره بفرست:",
                parse_mode="HTML",
            )
            return
        await run_db(botconfig.set_buy_link, url, title)
        shown_title = title or botconfig.DEFAULT_BUY_TITLE
        await message.reply_text(
            f"✅ دکمه‌ی خرید تنظیم شد.\nلینک: <code>{url}</code>\nمتن دکمه: <b>{shown_title}</b>\n\n"
            "حالا ته منوی اصلیِ همه‌ی بازیکن‌ها نشون داده می‌شه.",
            parse_mode="HTML",
        )
        return

    if action == "backup_interval":
        digits = text.strip()
        if not digits.isdigit() or int(digits) > 720:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد ساعت بین 0 تا 720 بفرست (0 = خاموش).", parse_mode="HTML")
            return
        hours = int(digits)
        await run_db(botconfig.set_backup_interval, hours)
        await message.reply_text(
            "🚫 بکاپ خودکار خاموش شد." if hours == 0 else f"✅ بازه‌ی بکاپ خودکار شد هر <b>{hours}</b> ساعت.",
            parse_mode="HTML",
        )
        return

    if action == "backup_dest":
        raw = text.strip()
        if not _is_signed_int(raw):
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(
                f"{get_emoji('warning')} یه chat id معتبر بفرست (مثلاً <code>-1001234567890</code>) یا <code>0</code> برای پیوی مالک.",
                parse_mode="HTML",
            )
            return
        chat_id = int(raw)
        await run_db(botconfig.set_backup_chat_id, None if chat_id == 0 else chat_id)
        if chat_id == 0:
            await message.reply_text(f"{get_emoji('confirm')} مقصد بکاپ شد پیوی مالک.", parse_mode="HTML")
        else:
            await message.reply_text(
                f"✅ مقصد بکاپ شد <code>{chat_id}</code>. مطمئن شو بات اونجا می‌تونه فایل بفرسته.",
                parse_mode="HTML",
            )
        return

    if action == "ish_title":
        draft = _ish_draft(context)
        emoji = f"{get_emoji('gift')}"
        t = text.strip()
        first = t.split()[0] if t.split() else ""
        if first and any(ord(ch) > 0x2600 for ch in first) and len(first) <= 4:
            emoji, t = first, (t[len(first):].strip() or t)
        draft["title"] = t[:64]
        draft["emoji"] = emoji
        await _ish_show_home(update, context, edit=False)
        return

    if action == "ish_cname":
        pending = context.user_data.pop("ish_pending", None)
        if pending is not None:
            pending["name"] = text.strip()[:48]
            _ish_draft(context)["contents"].append(pending)
        await _ish_show_home(update, context, edit=False)
        return

    if action == "ish_limit":
        digits = text.strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if not digits.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد بفرست (0 = نامحدود).", parse_mode="HTML")
            return
        _ish_draft(context)["max_per_user"] = int(digits)
        await _ish_show_home(update, context, edit=False)
        return

    if action == "ish_price":
        from game import itemshop

        try:
            coins, diamonds = itemshop.parse_price_line(text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"⚠️ {exc}")
            return
        draft = _ish_draft(context)
        draft["price_coins"], draft["price_diamonds"] = coins, diamonds
        await _ish_show_home(update, context, edit=False)
        return

    if action == "ish_price_one":
        digits = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if not digits.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text("فقط یه عدد بفرست (مثلاً 500).")
            return
        draft = _ish_draft(context)
        draft[awaiting["field"]] = int(digits)
        # real money and gold/diamond prices never mix
        if awaiting["field"] == "price_toman":
            draft["price_coins"] = draft["price_diamonds"] = 0
        else:
            draft["price_toman"] = 0
        await _ish_show_home(update, context, edit=False)
        return

    if action == "dshop_custom":
        from game import itemshop

        draft = context.user_data.get(_DSHOP_DRAFT)
        if draft is None:
            await message.reply_text("جلسه‌ی ویرایش منقضی شده. دوباره از «مدیریت شاپ روزانه» باز کن.")
            return
        try:
            coins, diamonds = itemshop.parse_price_line(text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"⚠️ {exc}")
            return
        cost, currency = (diamonds, "diamonds") if diamonds > 0 else (coins, "coins")
        for s in draft["states"]:
            if s["key"] == awaiting["key"]:
                s["cost"], s["currency"], s["active"] = max(0, cost), currency, True
                break
        text_out, keyboard = _dshop_day_render(draft)
        await message.reply_text(f"{get_emoji('confirm')} قیمت ثبت شد.\n\n" + text_out, parse_mode="HTML", reply_markup=keyboard)
        return

    if action == "dshop_limit":
        draft = context.user_data.get(_DSHOP_DRAFT)
        if draft is None:
            await message.reply_text("جلسه‌ی ویرایش منقضی شده. دوباره از «مدیریت شاپ روزانه» باز کن.")
            return
        digits = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if not digits.isdigit():
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد صحیح بفرست (0 = نامحدود).", parse_mode="HTML")
            return
        for s in draft["states"]:
            if s["key"] == awaiting["key"]:
                s["limit"], s["active"] = max(0, int(digits)), True
                break
        text_out, keyboard = _dshop_day_render(draft)
        await message.reply_text(f"{get_emoji('confirm')} سقف خرید ثبت شد.\n\n" + text_out, parse_mode="HTML", reply_markup=keyboard)
        return

    if action == "wboss_times":
        from game import worldboss

        try:
            await run_db(worldboss.set_spawn_times, text)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} {exc}\nدوباره بفرست.", parse_mode="HTML")
            return
        text_out, keyboard = _wboss_times_markup(*await run_db(_wboss_times_state_sync))
        await message.reply_text("✅ ساعت‌های غول ذخیره شد.\n\n" + text_out, parse_mode="HTML", reply_markup=keyboard)
        return

    if action == "energy_cost":
        digits = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if not digits.isdigit() or int(digits) <= 0:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد مثبت (الماس) بفرست، مثلاً <code>25</code>.", parse_mode="HTML")
            return
        await run_db(botconfig.set_energy_refill_cost, int(digits))
        days, energy_cost = await run_db(_dshop_home_sync)
        text_out, keyboard = _dshop_home_render(days, energy_cost)
        await message.reply_text(
            f"✅ هزینه شارژ انرژی شد <b>{energy_cost}</b> 💎.\n\n" + text_out,
            parse_mode="HTML", reply_markup=keyboard,
        )
        return

    if action == "ish_amount":
        digits = text.strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if not digits.isdigit() or int(digits) <= 0:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"{get_emoji('warning')} یه عدد مثبت بفرست.", parse_mode="HTML")
            return
        _ish_draft(context)["contents"].append({"type": awaiting["kind"], "amount": int(digits)})
        await _ish_show_home(update, context, edit=False)
        return

    if action == "shop_item":
        from game import itemshop

        def _create():
            spec = itemshop.parse_spec(text)
            return itemshop.create_item(spec), spec

        try:
            item, spec = await run_db(_create)
        except GameError as exc:
            context.user_data[AWAITING_ADMIN_KEY] = awaiting
            await message.reply_text(f"⚠️ {exc}\n\nدوباره با قالب درست بفرست:")
            return
        await message.reply_text(
            f"✅ <b>آیتم ساخته شد:</b> {item.emoji} {item.title}\n"
            f"قیمت: {itemshop.price_text(item)}\n"
            f"محتوا: {itemshop.content_summary(spec['contents'])}\n\n"
            f"حالا توی «{get_emoji('shop_item')} آیتم‌های ویژه»ی فروشگاه برای بازیکن‌ها دیده می‌شه.",
            parse_mode="HTML",
        )
        return

    if action == "broadcast":
        user_ids = await run_db(_all_user_ids_sync)
        status_msg = await message.reply_text(f"⏳ در حال ارسال همگانی به <code>{len(user_ids)}</code> کاربر...", parse_mode="HTML")
        counts = {"sent": 0, "blocked": 0, "failed": 0}
        for user_id in user_ids:
            counts[await _broadcast_one(lambda uid=user_id: context.bot.copy_message(
                chat_id=uid, from_chat_id=message.chat_id, message_id=message.message_id,
            ))] += 1
            await asyncio.sleep(BROADCAST_DELAY_SECONDS)
        await status_msg.edit_text(_broadcast_summary(counts), parse_mode="HTML")
        return


async def capture_restore_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner sent (hopefully) a backup file after tapping «بازیابی از فایل». Validate
    it, stash it alongside the other backups, and ask for one final confirmation
    before it replaces the whole database."""
    import io

    from game import backup as backup_mod

    message = update.effective_message
    if not _is_owner(update):
        context.user_data.pop(AWAITING_RESTORE_KEY, None)
        return
    document = message.document
    if document is None:
        context.user_data.pop(AWAITING_RESTORE_KEY, None)
        await message.reply_text(f"{get_emoji('cancel')} بازیابی لغو شد (فایلی نفرستادی).", parse_mode="HTML")
        return
    if document.file_size and document.file_size > 60 * 1024 * 1024:
        context.user_data.pop(AWAITING_RESTORE_KEY, None)
        await message.reply_text(f"{get_emoji('warning')} فایل خیلی بزرگه (بیشتر از 60 مگابایت).", parse_mode="HTML")
        return

    context.user_data.pop(AWAITING_RESTORE_KEY, None)
    try:
        tg_file = await context.bot.get_file(document.file_id)
        raw = await tg_file.download_as_bytearray()
    except TelegramError:
        await message.reply_text(f"{get_emoji('warning')} نشد فایل رو دانلود کنم. دوباره امتحان کن.", parse_mode="HTML")
        return

    def _validate_and_store():
        meta = backup_mod.store_upload(io.BytesIO(bytes(raw)), "restore-upload")
        payload = backup_mod.read_payload(meta["path"])
        return meta, (payload.get("manifest") or {})

    try:
        meta, manifest = await run_db(_validate_and_store)
    except backup_mod.BackupError as exc:
        await message.reply_text(f"⚠️ {exc}")
        return

    created = manifest.get("created_at", "—")
    count = manifest.get("object_count", "—")
    await message.reply_text(
        "♻️ <b>تأیید بازیابی</b>\n\n"
        f"فایل: <code>{meta['name']}</code>\n"
        f"ساخته‌شده: <code>{created}</code>\n"
        f"تعداد رکورد: <b>{count}</b>\n\n"
        f"<b>{get_emoji('warning')} این کل دیتای فعلی بازی رو جایگزین می‌کنه و برگشت‌پذیر نیست.</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [btn("♻️ بله، بازیابی کن", style=DANGER, callback_data=f"autobk_restore_do:{meta['name']}")],
            [btn("انصراف", style=NAV, callback_data="admin_menu:autobackup")],
        ]),
    )


async def autobackup_restore_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_owner(update):
        await query.answer("فقط مالک.", show_alert=True)
        return
    name = query.data.split(":", 1)[1]
    await query.answer("در حال بازیابی…")

    def _do_restore():
        from game import admins as admins_mod
        from game import backup as backup_mod
        from game import botconfig as botconfig_mod

        result = backup_mod.restore_from_file(name)
        # the caches the bot serves from are now stale (they were rebuilt from the
        # OLD rows); refresh the ones restore_payload doesn't already handle
        botconfig_mod.refresh_cache()
        admins_mod.refresh_cache()
        return result

    try:
        result = await run_db(_do_restore)
    except Exception as exc:  # noqa: BLE001 — surface any restore failure to the owner
        await query.message.reply_text(f"⚠️ بازیابی ناموفق بود: {exc}")
        try:
            from game import ops_hub

            await ops_hub.send_text(
                context.bot, "backup",
                f"⚠️ <b>بازیابی ناموفق</b>\n<code>{html.escape(name)}</code>\n{html.escape(str(exc))}",
            )
        except Exception:  # noqa: BLE001
            pass
        return
    await safe_edit_message_text(
        query,
        f"✅ <b>بازیابی انجام شد.</b>\n{result.get('object_count', 0)} رکورد بازگردانده شد.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[back_btn("admin_menu:autobackup", "بازگشت")]]),
    )
    try:
        from game import ops_hub

        await ops_hub.send_text(
            context.bot, "backup",
            f"✅ <b>بازیابی انجام شد</b>\n"
            f"<code>{html.escape(name)}</code>\n"
            f"{result.get('object_count', 0):,} رکورد",
        )
    except Exception:  # noqa: BLE001
        pass


async def capture_owner_text_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Single dispatcher for every 'awaiting a plain-text/forwarded reply' flow in
    the owner panel — PTB only ever runs the first handler that matches an update
    within a group, so every such flow has to live behind one registration."""
    if not _is_admin(update):
        # revoked while a prompt was pending (or never an admin): drop the prompts
        for key in (AWAITING_RESTORE_KEY, "awaiting_emoji_key", AWAITING_FORCE_JOIN_KEY,
                    AWAITING_ADMIN_KEY, AWAITING_BUTTON_EMOJI_KEY):
            context.user_data.pop(key, None)
        return
    if context.user_data.get(AWAITING_RESTORE_KEY):
        await capture_restore_upload(update, context)
        return
    if context.user_data.get("awaiting_emoji_key") is not None:
        await capture_emoji_reply(update, context)
        return
    if context.user_data.get(AWAITING_FORCE_JOIN_KEY) is not None:
        await capture_force_join_reply(update, context)
        return
    if context.user_data.get(AWAITING_ADMIN_KEY) is not None:
        await capture_admin_reply(update, context)
        return
    if context.user_data.get(AWAITING_BUTTON_EMOJI_KEY) is not None:
        await capture_button_emoji_reply(update, context)
        return


# ── Black Market Management (Admin) ──────────────────────────────────────────

async def blackmarket_manage_panel(
    update: Update, context: ContextTypes.DEFAULT_TYPE, view_mode: str = "active"
) -> None:
    if not _is_admin(update):
        return
    from game import blackmarket
    
    only_active = (view_mode != "history")
    auctions = await run_db(blackmarket.admin_list_auctions, only_active)
    
    header_title = "🏛 <b>مزایده‌های فعال و جاری بازار سیاه</b>" if only_active else "📜 <b>تاریخچه مزایده‌های گذشته بازار سیاه</b>"
    lines = [
        header_title,
        "━━━━━━━━━━━━━━━━━━━━",
        "<i>در این بخش می‌توانید مزایده‌های فعال را مدیریت کنید، زمان آن‌ها را تمدید نمایید یا مزایده‌های جدید بسازید.</i>\n",
    ]
    rows = []
    
    if not auctions:
        if only_active:
            lines.append("<i>در حال حاضر هیچ مزایده فعالی ثبت نشده است. با دکمه زیر یک مزایده جدید اضافه کنید.</i>")
        else:
            lines.append("<i>تاریخچه‌ای از مزایده‌های قبلی یافت نشد.</i>")
    else:
        now = timezone.now()
        for a in auctions:
            is_active = (not a.is_settled) and a.ends_at > now
            status_tag = "🟢 در حال برگزاری" if is_active else ("🏁 تسویه شده" if a.is_settled else "⌛ پایان یافته")
            cur_label = "طلا" if a.bid_currency == "coins" else "الماس"
            cur_emoji = get_emoji("coin") if a.bid_currency == "coins" else get_emoji("diamond")
            bidder = a.highest_bidder_name or (display_name(a.highest_bidder) if a.highest_bidder else "بدون پیشنهاد")
            deadline_str = blackmarket.format_persian_deadline(a.ends_at)
            rem_secs = max(0, (a.ends_at - now).total_seconds())
            rem_str = blackmarket.format_time_remaining(rem_secs) if is_active else "به پایان رسیده"
            
            lines.append(
                f"🏷 <b>{a.title}</b> (شناسه: <code>#{a.id}</code>)\n"
                f"  📊 وضعیت: {status_tag}\n"
                f"  {cur_emoji} بالاترین پیشنهاد: <code>{a.current_bid:,}</code> {cur_label} ({bidder})\n"
                f"  ⏳ مهلت: <code>{deadline_str}</code> (باقیمانده: {rem_str})\n"
            )
            
            row = []
            if is_active:
                row.append(btn("➕ ۱۲ ساعت", style=PRIMARY, callback_data=f"bm_adm_ext:{a.id}:12"))
                row.append(btn("➕ ۲۴ ساعت", style=PRIMARY, callback_data=f"bm_adm_ext:{a.id}:24"))
            row.append(btn(f"🗑 حذف #{a.id}", style=DANGER, callback_data=f"bm_adm_del_conf:{a.id}"))
            rows.append(row)
            
    rows.append([btn("➕ مزایده‌ی آماده", style=CONFIRM, callback_data="admin_menu:bm_presets")])
    if only_active:
        # explicit key: the word «قبلی» made this one infer as the «صفحه قبلی» button
        rows.append([btn("📜 تاریخچه‌ی مزایده‌ها", emoji_key="btn_list", style=NAV, callback_data="bm_adm_view:history")])
    else:
        rows.append([btn("🟢 بازگشت به مزایده‌های فعال", style=NAV, callback_data="bm_adm_view:active")])
    rows.append([btn("⚡ تسویه‌ی فوری", style=PRIMARY, callback_data="bm_adm_settle")])
    rows.append([back_btn("admin_menu:admin_home", "بازگشت به پنل ادمین")])
    
    text = "\n".join(lines)
    if update.callback_query:
        await safe_edit_message_text(update.callback_query, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
    else:
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))


async def blackmarket_presets_panel(
    update: Update, context: ContextTypes.DEFAULT_TYPE, cat: str | None = None
) -> None:
    if not _is_admin(update):
        return

    if cat is None:
        lines = [
            "➕ <b>ایجاد مزایده جدید بازار سیاه</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            "دسته‌بندی مورد نظر را برای انتخاب یا شخصی‌سازی آیتم انتخاب کنید:\n",
        ]
        rows = [
            [btn("💎 محموله‌های الماس", style=PRIMARY, callback_data="bm_adm_cat:dia"),
             btn("🪙 بسته‌های طلا", style=PRIMARY, callback_data="bm_adm_cat:gold")],
            [btn("🦖 کایجوی اختصاصی", style=PRIMARY, callback_data="bm_adm_cat:creature"),
             btn("🥚 تخم کایجو", style=PRIMARY, callback_data="bm_adm_cat:egg")],
            [btn("🎫 بلیط باکس ژنتیکی", style=PRIMARY, callback_data="bm_adm_cat:tickets"),
             btn("🧬 قطعات دی‌ان‌ای", style=PRIMARY, callback_data="bm_adm_cat:dna")],
            [btn("🎒 تجهیزات و سلاح‌ها", style=PRIMARY, callback_data="bm_adm_cat:equip"),
             btn("⚡ کارت‌های سرعت", style=PRIMARY, callback_data="bm_adm_cat:speedup")],
            [btn("👑 اشتراک‌های VIP", style=PRIMARY, callback_data="bm_adm_cat:vip"),
             btn("🏗 کارگر دوم", style=PRIMARY, callback_data="bm_adm_cat:builder")],
            [back_btn("admin_menu:blackmarket", "بازگشت به مدیریت بازار سیاه")],
        ]
    else:
        lines = [
            "➕ <b>انتخاب آیتم مزایده (۲۴ ساعته)</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            "روی هر گزینه بزنید تا با قیمت پایه تعیین‌شده در بازار سیاه فعال گردد:\n",
        ]
        rows = []
        if cat == "dia":
            rows = [
                [btn("💎 ۵۰۰ الماس · ۲۵ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dia_500")],
                [btn("💎 ۱,۰۰۰ الماس · ۵۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dia_1000")],
                [btn("💎 ۲,۵۰۰ الماس · ۱۰۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dia_2500")],
                [btn("💎 ۵,۰۰۰ الماس · ۲۰۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dia_5000")],
                [btn("💎 ۱۰,۰۰۰ الماس · ۴۰۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dia_10000")],
            ]
        elif cat == "gold":
            rows = [
                [btn("🪙 ۲۵۰,۰۰۰ طلا · ۲۵ الماس", style=PRIMARY, callback_data="bm_adm_add:gold_250k")],
                [btn("🪙 ۵۰۰,۰۰۰ طلا · ۵۰ الماس", style=PRIMARY, callback_data="bm_adm_add:gold_500k")],
                [btn("🪙 ۱,۰۰۰,۰۰۰ طلا · ۱۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:gold_1m")],
                [btn("🪙 ۵,۰۰۰,۰۰۰ طلا · ۴۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:gold_5m")],
                [btn("🪙 ۱۰,۰۰۰,۰۰۰ طلا · ۷۵۰ الماس", style=PRIMARY, callback_data="bm_adm_add:gold_10m")],
            ]
        elif cat == "creature":
            rows = [
                [btn("نایاب ۱★ · ۵۰ الماس", style=PRIMARY, callback_data="bm_adm_add:cre_1s")],
                [btn("حماسی ۲★ · ۱۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:cre_2s")],
                [btn("افسانه‌ای ۳★ · ۲۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:cre_3s")],
                [btn("افسانه‌ای ۴★ VIP · ۳۵۰ الماس", style=PRIMARY, callback_data="bm_adm_add:cre_4s")],
                [btn("اساطیری ۵★ VIP · ۶۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:cre_5s")],
            ]
        elif cat == "egg":
            rows = [
                [btn("🥚 تخم نایاب · ۳۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:egg_rare")],
                [btn("🥚 تخم حماسی · ۷۵ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:egg_epic")],
                [btn("🥚 تخم افسانه‌ای · ۱۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:egg_leg")],
                [btn("👑 🥚 تخم اساطیری VIP · ۳۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:egg_mythic")],
            ]
        elif cat == "tickets":
            rows = [
                [btn("🎫 ۱۰ بلیط باکس · ۲۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:tic_10")],
                [btn("🎫 ۲۵ بلیط باکس · ۵۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:tic_25")],
                [btn("🎫 ۵۰ بلیط باکس · ۹۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:tic_50")],
                [btn("🎫 ۱۰۰ بلیط باکس · ۱۶۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:tic_100")],
            ]
        elif cat == "dna":
            rows = [
                [btn("🧬 ۱,۰۰۰ دی‌ان‌ای · ۲۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dna_1k")],
                [btn("🧬 ۵,۰۰۰ دی‌ان‌ای · ۸۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dna_5k")],
                [btn("🧬 ۱۰,۰۰۰ دی‌ان‌ای · ۱۵۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dna_10k")],
                [btn("🧬 ۲۵,۰۰۰ دی‌ان‌ای · ۳۰۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:dna_25k")],
            ]
        elif cat == "equip":
            rows = [
                [btn("⚔️ سلاح حماسی سطح ۵ · ۵۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:eq_epic_weap")],
                [btn("🛡 زره افسانه‌ای سطح ۵ · ۱۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:eq_leg_armor")],
                [btn("💍 زیور اساطیری سطح ۱۰ · ۲۵۰ الماس", style=PRIMARY, callback_data="bm_adm_add:eq_myth_acc")],
            ]
        elif cat == "speedup":
            rows = [
                [btn("⚡ ۵۰ کارت ۶۰ دقیقه · ۳۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:spd_50")],
                [btn("⚡ ۱۰۰ کارت ۶۰ دقیقه · ۶۰ هزار طلا", style=PRIMARY, callback_data="bm_adm_add:spd_100")],
                [btn("⚡ ۵۰ کارت ۱۸۰ دقیقه · ۱۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:spd_180m")],
            ]
        elif cat == "vip":
            rows = [
                [btn("🥈 اشتراک نقره‌ای · ۲۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:vip_silver")],
                [btn("👑 اشتراک طلایی · ۵۰۰ الماس", style=PRIMARY, callback_data="bm_adm_add:vip_gold")],
            ]
        elif cat == "builder":
            rows = [
                [btn("🏗 کارگر دوم دائمی · ۱۵۰ الماس", style=PRIMARY, callback_data="bm_adm_add:builder_slot")],
            ]
        rows.append([back_btn("admin_menu:bm_presets", "↩️ بازگشت به دسته‌ها")])

    if update.callback_query:
        await safe_edit_message_text(update.callback_query, "\n".join(lines), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))


async def blackmarket_admin_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer()
        return
    data = query.data
    from game import blackmarket

    if data.startswith("bm_adm_ext:"):
        parts = data.split(":")
        auction_id = int(parts[1])
        hours = int(parts[2])
        ok, msg = await run_db(blackmarket.admin_extend_auction, auction_id, hours)
        await query.answer(msg, show_alert=True)
        await blackmarket_manage_panel(update, context)
        return

    if data.startswith("bm_adm_del_conf:"):
        auction_id = int(data.split(":")[1])
        auc = await run_db(blackmarket.admin_get_auction, auction_id)
        if not auc:
            await query.answer("مزایده یافت نشد.", show_alert=True)
            await blackmarket_manage_panel(update, context)
            return

        cur_label = "طلا" if auc.bid_currency == "coins" else "الماس"
        cur_emoji = get_emoji("coin") if auc.bid_currency == "coins" else get_emoji("diamond")
        bidder = auc.highest_bidder_name or (display_name(auc.highest_bidder) if auc.highest_bidder else "بدون پیشنهاد")
        deadline_str = blackmarket.format_persian_deadline(auc.ends_at)

        confirm_text = (
            "⚠️ <b>تأیید حذف مزایده</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"🏷 <b>عنوان مزایده:</b> {auc.title}\n"
            f"🆔 <b>شناسه:</b> <code>#{auc.id}</code>\n"
            f"💵 <b>نوع آیتم:</b> <code>{auc.item_type}</code>\n"
            f"💰 <b>بالاترین پیشنهاد:</b> {cur_emoji} <code>{auc.current_bid:,}</code> {cur_label}\n"
            f"👤 <b>پیشنهاد‌دهنده برتر:</b> <b>{bidder}</b>\n"
            f"⏳ <b>مهلت پایان:</b> <code>{deadline_str}</code>\n\n"
            "<blockquote>⚠️ <b>هشدار:</b> در صورت حذف، این مزایده بلافاصله متوقف شده و مبلغ ثبت‌شده فوراً به حساب بازیکن پیشنهاددهنده بازگردانده می‌شود.</blockquote>\n"
            "آیا از حذف این مزایده اطمینان کامل دارید؟"
        )
        c_rows = [
            [btn("✅ بله، حذف و عودت", style=DANGER, callback_data=f"bm_adm_del_do:{auc.id}")],
            [back_btn("admin_menu:blackmarket", "❌ انصراف و بازگشت")],
        ]
        await query.answer()
        await safe_edit_message_text(query, confirm_text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(c_rows))
        return

    if data.startswith("bm_adm_del_do:"):
        auction_id = int(data.split(":")[1])
        ok, msg = await run_db(blackmarket.admin_delete_auction, auction_id)
        await query.answer(msg, show_alert=True)
        await blackmarket_manage_panel(update, context)
        return

    if data.startswith("bm_adm_view:"):
        mode = data.split(":")[1]
        await query.answer()
        await blackmarket_manage_panel(update, context, view_mode=mode)
        return

    if data == "bm_adm_settle":
        c = await run_db(blackmarket.settle_expired_auctions)
        await query.answer(f"تسویه انجام شد ({c} مزایده منقضی شده تسویه شدند).", show_alert=True)
        await blackmarket_manage_panel(update, context)
        return

    if data.startswith("bm_adm_cat:"):
        cat = data.split(":")[1]
        await query.answer()
        await blackmarket_presets_panel(update, context, cat=cat)
        return

    if data.startswith("bm_adm_add:"):
        preset = data.split(":")[1]
        ends_at = timezone.now() + datetime.timedelta(hours=24)

        def _do_add():
            p_map = {
                # Diamonds
                "dia_500": ("💎 محموله ۵۰۰ تایی الماس خالص", "diamonds", {"amount": 500}, "coins", 25000),
                "dia_1000": ("💎 محموله ۱,۰۰۰ تایی الماس خالص", "diamonds", {"amount": 1000}, "coins", 50000),
                "dia_2500": ("💎 محموله ۲,۵۰۰ تایی الماس خالص", "diamonds", {"amount": 2500}, "coins", 100000),
                "dia_5000": ("💎 محموله ۵,۰۰۰ تایی الماس خالص", "diamonds", {"amount": 5000}, "coins", 200000),
                "dia_10000": ("💎 محموله ۱۰,۰۰۰ تایی الماس خالص", "diamonds", {"amount": 10000}, "coins", 400000),
                # Gold
                "gold_250k": ("🪙 محموله ۲۵۰,۰۰۰ طلا", "coins", {"amount": 250000}, "diamonds", 25),
                "gold_500k": ("🪙 محموله ۵۰۰,۰۰۰ طلا", "coins", {"amount": 500000}, "diamonds", 50),
                "gold_1m": ("🪙 محموله ۱,۰۰۰,۰۰۰ طلا", "coins", {"amount": 1000000}, "diamonds", 100),
                "gold_5m": ("🪙 محموله ۵,۰۰۰,۰۰۰ طلا", "coins", {"amount": 5000000}, "diamonds", 400),
                "gold_10m": ("🪙 محموله ۱۰,۰۰۰,۰۰۰ طلا", "coins", {"amount": 10000000}, "diamonds", 750),
                # Creatures
                "cre_1s": ("🦖 کایجوی نایاب ۱ ستاره", "creature", {"rarity": "rare", "star": 1, "level": 1}, "diamonds", 50),
                "cre_2s": ("🦖 کایجوی حماسی ۲ ستاره", "creature", {"rarity": "epic", "star": 2, "level": 1}, "diamonds", 100),
                "cre_3s": ("🦖 کایجوی افسانه‌ای ۳ ستاره", "creature", {"rarity": "legendary", "star": 3, "level": 1}, "diamonds", 200),
                "cre_4s": ("👑 🦖 کایجوی افسانه‌ای ۴ ستاره (VIP)", "creature", {"rarity": "legendary", "star": 4, "level": 1}, "diamonds", 350),
                "cre_5s": ("👑 🐉 کایجوی اساطیری ۵ ستاره (VIP)", "creature", {"rarity": "mythic", "star": 5, "level": 1}, "diamonds", 600),
                # Eggs
                "egg_rare": ("🥚 تخم کایجوی نایاب", "egg", {"rarity": "rare", "level": 1, "minutes": 0}, "coins", 30000),
                "egg_epic": ("🥚 تخم کایجوی حماسی", "egg", {"rarity": "epic", "level": 1, "minutes": 0}, "coins", 75000),
                "egg_leg": ("🥚 تخم کایجوی افسانه‌ای", "egg", {"rarity": "legendary", "level": 1, "minutes": 0}, "diamonds", 100),
                "egg_mythic": ("👑 🥚 تخم کایجوی اساطیری (VIP)", "egg", {"rarity": "mythic", "level": 1, "minutes": 0}, "diamonds", 300),
                # Tickets
                "tic_10": ("🎫 بسته ۱۰ عددی بلیط باکس ژنتیکی", "tickets", {"amount": 10}, "coins", 20000),
                "tic_25": ("🎫 بسته ۲۵ عددی بلیط باکس ژنتیکی", "tickets", {"amount": 25}, "coins", 50000),
                "tic_50": ("🎫 بسته ۵۰ عددی بلیط باکس ژنتیکی", "tickets", {"amount": 50}, "coins", 90000),
                "tic_100": ("🎫 بسته ۱۰۰ عددی بلیط باکس ژنتیکی", "tickets", {"amount": 100}, "coins", 160000),
                # دی‌ان‌ای
                "dna_1k": ("🧬 محموله ۱,۰۰۰ قطعه دی‌ان‌ای", "dna", {"amount": 1000}, "coins", 20000),
                "dna_5k": ("🧬 محموله ۵,۰۰۰ قطعه دی‌ان‌ای", "dna", {"amount": 5000}, "coins", 80000),
                "dna_10k": ("🧬 محموله ۱۰,۰۰۰ قطعه دی‌ان‌ای", "dna", {"amount": 10000}, "coins", 150000),
                "dna_25k": ("🧬 محموله ۲۵,۰۰۰ قطعه دی‌ان‌ای", "dna", {"amount": 25000}, "coins", 300000),
                # Equip
                "eq_epic_weap": ("⚔️ شمشیر حماسی باستانی +5", "equipment", {"slot": "weapon", "rarity": "epic", "level": 5, "name": "شمشیر حماسی باستانی"}, "coins", 50000),
                "eq_leg_armor": ("🛡 زره سنگین افسانه‌ای +5", "equipment", {"slot": "armor", "rarity": "legendary", "level": 5, "name": "زره سنگین افسانه‌ای"}, "diamonds", 100),
                "eq_myth_acc": ("💍 حلقه اسطوره‌ای اژدها +10", "equipment", {"slot": "rune", "rarity": "mythic", "level": 10, "name": "حلقه اسطوره‌ای اژدها"}, "diamonds", 250),
                # Speedup
                "spd_50": ("⚡ بسته ۵۰ تایی کارت سرعت ۶۰ دقیقه‌ای", "speedup", {"minutes": 60, "count": 50}, "coins", 30000),
                "spd_100": ("⚡ بسته ۱۰۰ تایی کارت سرعت ۶۰ دقیقه‌ای", "speedup", {"minutes": 60, "count": 100}, "coins", 60000),
                "spd_180m": ("⚡ بسته ۵۰ تایی کارت سرعت ۱۸۰ دقیقه‌ای", "speedup", {"minutes": 180, "count": 50}, "diamonds", 100),
                # VIP
                "vip_silver": ("🥈 اشتراک ویژه نقره‌ای ۳۰ روزه", "subscription", {"tier": "silver", "days": 30}, "diamonds", 200),
                "vip_gold": ("👑 اشتراک ویژه طلایی ۳۰ روزه (VIP)", "subscription", {"tier": "gold", "days": 30}, "diamonds", 500),
                # Builder
                "builder_slot": ("🏗 استخدام کارگر دوم آزمایشگاه (دائمی)", "builder", {}, "diamonds", 150),
            }
            if preset in p_map:
                title, itype, pld, cur, mb = p_map[preset]
                return blackmarket.admin_create_auction(title, itype, pld, cur, mb, ends_at)
            return None

        created = await run_db(_do_add)
        if created:
            await query.answer(f"مزایده «{created.title}» با موفقیت ثبت شد!", show_alert=True)
            try:
                from game import ops_hub

                await ops_hub.send_text(
                    context.bot, "blackmarket",
                    f"🌑 <b>مزایده جدید</b>\n"
                    f"{html.escape(created.title)}\n"
                    f"#{created.id} · شروع از "
                    f"{'طلا' if created.bid_currency == 'coins' else 'الماس'} "
                    f"<code>{created.current_bid:,}</code>",
                )
            except Exception:  # noqa: BLE001
                pass
        else:
            await query.answer("قالب مورد نظر یافت نشد.", show_alert=True)
        await blackmarket_manage_panel(update, context)
        return


_ADMIN_MENU_ACTIONS.update(
    {
        "report": report_cmd,
        "buy_report": buy_report_cmd,
        "list_emoji": list_emoji_cmd,
        "preview_emoji": preview_emoji_cmd,
        "all_emojis": all_emojis_cmd,
        "all_emojis_multi": all_emojis_multi_cmd,
        "force_join": force_join_panel,
        "admin_home": admin_cmd,
        "hub_stats": admin_hub_panel,
        "hub_players": admin_hub_panel,
        "hub_shop": admin_hub_panel,
        "hub_comms": admin_hub_panel,
        "hub_game": admin_hub_panel,
        "hub_system": admin_hub_panel,
        "user_manage": user_manage_start,
        "del_creature_start": delete_creature_start,
        "broadcast_start": broadcast_start,
        "set_emoji_start": set_emoji_cmd,
        "button_emoji": button_emoji_panel,
        "group_link": group_link_panel,
        "group_link_set": group_link_set_start,
        "group_link_clear": group_link_clear,
        "buy_link": buy_link_panel,
        "packs": packs_panel,
        "buy_link_set": buy_link_set_start,
        "buy_link_clear": buy_link_clear,
        "buy_prices_set": buy_prices_set_start,
        "buy_card_set": buy_card_set_start,
        "buy_zibal_toggle": buy_zibal_toggle,
        "buy_zibal_test": buy_zibal_test_toggle,
        "buy_zibal_merchant": buy_zibal_merchant_start,
        "buy_zibal_callback": buy_zibal_callback_start,
        "buy_min_set": buy_min_set_start,
        "buy_channel_set": buy_channel_set_start,
        "users": users_browse_callback,
        "gift_all": gift_all_start,
        "autogift": autogift_panel,
        "app_errors": app_errors_panel,
        "wboss_times": wboss_times_panel,
        "wboss_times_set": wboss_times_set_start,
        "sub_discount": _sub_discount_panel,
        "global_sale": _global_sale_panel,
        "discount_codes": _discount_codes_panel,
        "skin_sale": _skin_sale_panel,
        "autogift_toggle": autogift_toggle,
        "autogift_set": autogift_set_start,
        "gate_reset": gate_reset_panel,
        "gate_reset_do": gate_reset_do,
        "global_stats": global_stats_cmd,
        "admin_manage": admin_manage_panel,
        "admin_add": admin_add_start,
        "autobackup": autobackup_panel,
        "cheat": cheat_panel,
        "itemshop": itemshop_manage_panel,
        "dailyshop": dailyshop_panel,
        "blackmarket": blackmarket_manage_panel,
        "bm_presets": blackmarket_presets_panel,
    }
)


def register(application) -> None:
    private_only = filters.ChatType.PRIVATE
    application.add_handler(CommandHandler("set_emoji", set_emoji_cmd, private_only))
    application.add_handler(CommandHandler("clear_emoji", clear_emoji_cmd, private_only))
    application.add_handler(CommandHandler("list_emoji", list_emoji_cmd, private_only))
    application.add_handler(CommandHandler("admin", admin_cmd, private_only))
    application.add_handler(CommandHandler("report", report_cmd, private_only))
    application.add_handler(CommandHandler("broadcast", broadcast_cmd, private_only))
    application.add_handler(CommandHandler("user_info", user_info_cmd, private_only))
    application.add_handler(CommandHandler("grant", grant_cmd, private_only))
    application.add_handler(CommandHandler("charge", charge_cmd, private_only))
    application.add_handler(CommandHandler("deduct", deduct_cmd, private_only))
    application.add_handler(CommandHandler("ban", ban_cmd, private_only))
    application.add_handler(CommandHandler("unban", unban_cmd, private_only))
    application.add_handler(CommandHandler("delete_creature", delete_creature_cmd, private_only))
    application.add_handler(CommandHandler("reset_user", reset_user_cmd, private_only))
    application.add_handler(CommandHandler("reset_xfer_cd", reset_xfer_cd_cmd))
    application.add_handler(CommandHandler("resetcd", reset_xfer_cd_cmd))
    application.add_handler(CommandHandler("player_log", player_log_cmd, private_only))
    application.add_handler(CommandHandler("preview_emoji", preview_emoji_cmd, private_only))
    application.add_handler(CallbackQueryHandler(buy_report_nav_callback, pattern=r"^buy_report:\d+$"))
    application.add_handler(CallbackQueryHandler(pack_new_callback, pattern=r"^pack_new$"))
    application.add_handler(CallbackQueryHandler(pack_edit_callback, pattern=r"^pack_edit:\d+$"))
    application.add_handler(CallbackQueryHandler(pack_toggle_callback, pattern=r"^pack_toggle:\d+$"))
    application.add_handler(CallbackQueryHandler(pack_delete_callback, pattern=r"^pack_del:\d+$"))
    application.add_handler(CallbackQueryHandler(pack_delete_confirm_callback, pattern=r"^pack_delok:\d+$"))
    application.add_handler(CallbackQueryHandler(users_browse_callback, pattern=r"^admin_users:\d+$"))
    application.add_handler(CallbackQueryHandler(user_open_callback, pattern=r"^admin_uinfo:\d+$"))
    application.add_handler(CallbackQueryHandler(dm_user_start, pattern=r"^admin_dm:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_give_item_start, pattern=r"^admin_give_item:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_ogift_list, pattern=r"^adm_ogift:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_ogift_go, pattern=r"^adm_ogift_go:\d+:(pack|item):\d+$"))
    application.add_handler(CallbackQueryHandler(admin_givek_callback, pattern=r"^admin_givek:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_givekmax_callback, pattern=r"^admin_givekmax:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_givee_callback, pattern=r"^admin_givee:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_maxbld_callback, pattern=r"^admin_maxbld:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_maxbld_do_callback, pattern=r"^admin_maxbld_do:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_op_callback, pattern=r"^opc:(confirm|edit|cancel)$"))
    application.add_handler(CallbackQueryHandler(admin_remove_callback, pattern=r"^admin_rm:\d+$"))
    application.add_handler(CallbackQueryHandler(blackmarket_admin_action_callback, pattern=r"^bm_adm_"))
    application.add_handler(CallbackQueryHandler(dailyshop_builder_callback, pattern=r"^dshop:"))
    application.add_handler(CallbackQueryHandler(itemshop_add_start, pattern=r"^sitem_add$"))
    application.add_handler(CallbackQueryHandler(itemshop_builder_callback, pattern=r"^ish:"))
    application.add_handler(CallbackQueryHandler(itemshop_edit_callback, pattern=r"^sitem_edit:\d+$"))
    application.add_handler(CallbackQueryHandler(itemshop_toggle_callback, pattern=r"^sitem_toggle:\d+$"))
    application.add_handler(CallbackQueryHandler(itemshop_delete_callback, pattern=r"^sitem_del(ok)?:\d+$"))
    application.add_handler(CallbackQueryHandler(autobackup_set_callback, pattern=r"^autobk_set:\d+$"))
    application.add_handler(CallbackQueryHandler(autobackup_custom_start, pattern=r"^autobk_custom$"))
    application.add_handler(CallbackQueryHandler(autobackup_dest_here_callback, pattern=r"^autobk_dest_here$"))
    application.add_handler(CallbackQueryHandler(autobackup_dest_set_start, pattern=r"^autobk_dest_set$"))
    application.add_handler(CallbackQueryHandler(autobackup_now_callback, pattern=r"^autobk_now$"))
    application.add_handler(CallbackQueryHandler(autobackup_restore_start, pattern=r"^autobk_restore$"))
    application.add_handler(
        CallbackQueryHandler(autobackup_restore_do_callback, pattern=r"^autobk_restore_do:")
    )
    application.add_handler(CallbackQueryHandler(player_log_callback, pattern=r"^admin_plog:"))
    application.add_handler(CallbackQueryHandler(resource_log_callback, pattern=r"^admin_reslog:\d+:(diamonds|coins|dna)$"))
    application.add_handler(CallbackQueryHandler(admin_userback_callback, pattern=r"^admin_userback:\d+$"))
    application.add_handler(CallbackQueryHandler(adm_sub_mgr_callback, pattern=r"^adm_sub_mgr:\d+$"))
    application.add_handler(CallbackQueryHandler(adm_sub_set_callback, pattern=r"^adm_sub_set:\d+:[a-z]+:\d+$"))
    application.add_handler(CallbackQueryHandler(adm_sub_ext_callback, pattern=r"^adm_sub_ext:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(adm_sub_cancel_callback, pattern=r"^adm_sub_cancel:\d+$"))
    application.add_handler(CallbackQueryHandler(adm_chest_grant_callback, pattern=r"^adm_chest_grant:\d+$"))
    application.add_handler(CallbackQueryHandler(adm_chest_give_callback, pattern=r"^adm_chest_give:\d+:[a-z]+$"))
    application.add_handler(CallbackQueryHandler(admin_clist_callback, pattern=r"^admin_clist:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cview_callback, pattern=r"^admin_cview:\d+:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cweaken_callback, pattern=r"^admin_cweaken:\d+:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cweaken_do_callback, pattern=r"^admin_cweaken_do:\d+:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cdel_callback, pattern=r"^admin_cdel:\d+:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cdel_do_callback, pattern=r"^admin_cdel_do:\d+:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cxfer_callback, pattern=r"^admin_cxfer:\d+:\d+:\w+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_cnoop_callback, pattern=r"^admin_cnoop$"))
    application.add_handler(CallbackQueryHandler(delete_creature_confirm_callback, pattern=r"^admin_del"))
    application.add_handler(CallbackQueryHandler(reset_user_start_callback, pattern=r"^admin_reset:"))
    application.add_handler(
        CallbackQueryHandler(reset_user_confirm_callback, pattern=r"^admin_reset_(do|cancel):")
    )
    application.add_handler(CallbackQueryHandler(admin_axfer_start_callback, pattern=r"^admin_axfer:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_axfer_ttl_callback, pattern=r"^admin_axfer_ttl:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(admin_axfer_revoke_callback, pattern=r"^admin_axfer_revoke:[A-Z0-9]+$"))
    application.add_handler(CallbackQueryHandler(admin_axfer_direct_callback, pattern=r"^admin_axfer_direct:\d+$"))
    application.add_handler(
        CallbackQueryHandler(admin_axfer_confirm_callback, pattern=r"^admin_axfer_(do|cancel|ask):")
    )
    application.add_handler(CallbackQueryHandler(gift_all_callback, pattern=r"^gift_all:"))
    application.add_handler(CallbackQueryHandler(admin_menu_callback, pattern=r"^admin_menu:"))
    application.add_handler(CallbackQueryHandler(global_stats_cmd, pattern=r"^adm_stats:\d{4}-\d{2}-\d{2}$"))
    from bot.handlers import admin_stats as _admin_stats

    _admin_stats.register(application)
    application.add_handler(CommandHandler("stats", global_stats_cmd, filters.ChatType.PRIVATE))
    application.add_handler(
        CallbackQueryHandler(set_emoji_category_callback, pattern=f"^{EMOJI_CAT_CALLBACK_PREFIX}")
    )
    application.add_handler(
        CallbackQueryHandler(set_emoji_back_callback, pattern=f"^{EMOJI_BACK_CALLBACK}$")
    )
    application.add_handler(
        CallbackQueryHandler(set_emoji_clear_callback, pattern=f"^{EMOJI_CLEAR_PREFIX}")
    )
    application.add_handler(
        CallbackQueryHandler(set_emoji_key_callback, pattern=f"^{EMOJI_KEY_CALLBACK_PREFIX}")
    )
    application.add_handler(CallbackQueryHandler(force_join_add_callback, pattern=r"^fj_add$"))
    application.add_handler(CallbackQueryHandler(force_join_add_bot_callback, pattern=r"^fj_addbot$"))
    application.add_handler(CallbackQueryHandler(force_join_manage_callback, pattern=r"^fj_manage:"))
    application.add_handler(CallbackQueryHandler(force_join_duration_callback, pattern=r"^fj_dur:"))
    application.add_handler(CallbackQueryHandler(force_join_duration_quick_callback, pattern=r"^fj_durq:"))
    application.add_handler(CallbackQueryHandler(force_join_link_callback, pattern=r"^fj_link:"))
    application.add_handler(CallbackQueryHandler(force_join_unlimited_callback, pattern=r"^fj_unlim:"))
    application.add_handler(CallbackQueryHandler(force_join_reward_callback, pattern=r"^fj_reward:"))
    application.add_handler(
        CallbackQueryHandler(force_join_remove_confirm_callback, pattern=r"^fj_rm_confirm:")
    )
    application.add_handler(CallbackQueryHandler(force_join_remove_callback, pattern=r"^fj_rm:"))
    application.add_handler(CallbackQueryHandler(btn_emoji_category_callback, pattern=f"^{BTN_EMOJI_CAT_PREFIX}"))
    application.add_handler(CallbackQueryHandler(btn_emoji_back_callback, pattern=f"^{BTN_EMOJI_BACK}$"))
    application.add_handler(CallbackQueryHandler(btn_emoji_clear_callback, pattern=f"^{BTN_EMOJI_CLEAR_PREFIX}"))
    application.add_handler(CallbackQueryHandler(btn_emoji_key_callback, pattern=f"^{BTN_EMOJI_KEY_PREFIX}"))
    application.add_handler(CallbackQueryHandler(btn_emoji_noop_callback, pattern=r"^btnemoji_noop$"))
    application.add_handler(CallbackQueryHandler(admin_grant_callback, pattern=r"^admin_grant:"))
    application.add_handler(CallbackQueryHandler(admin_deduct_callback, pattern=r"^admin_deduct:"))
    application.add_handler(CallbackQueryHandler(admin_charge_callback, pattern=r"^admin_charge:"))
    application.add_handler(CallbackQueryHandler(admin_lablevel_callback, pattern=r"^admin_lablevel:"))
    application.add_handler(CallbackQueryHandler(admin_setcup_callback, pattern=r"^admin_setcup:"))
    application.add_handler(CallbackQueryHandler(admin_unban_callback, pattern=r"^admin_unban:"))
    application.add_handler(CallbackQueryHandler(admin_ban_callback, pattern=r"^admin_ban:"))

"""«پاس فصلی» — the Battle Pass screen.

One panel: current tier + a progress bar to the next, a peek at the next few
tiers' rewards on both tracks, a «دریافت جوایز» button when anything is claimable,
and a «خرید پاس ویژه» button for players still on the free track.
"""

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, filters

from django.utils import timezone

from bot.utils import alert_text
from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, SHOP, back_btn, btn
from bot.utils import run_db, safe_edit_message_text, send_screen
from game import battlepass, constants
from game.creature import GameError
from game.emoji import get_emoji

_PREVIEW_TIERS = 4  # how many upcoming tiers to show


def _panel_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return user, battlepass.status(user)


def _fmt_left(seconds: int) -> str:
    days, rem = divmod(max(0, seconds), 86400)
    hours = rem // 3600
    if days:
        return f"{days} روز و {hours} ساعت"
    if hours:
        return f"{hours} ساعت"
    return "کمتر از یک ساعت"


def _panel_reward(reward: dict) -> str:
    """A tier's reward in the panel style."""
    parts = []
    if reward.get("coins"):
        parts.append(f"{reward['coins']:,} طلا {get_emoji('coin')}")
    if reward.get("dna"):
        parts.append(f"{reward['dna']:,} دی‌ان‌ای {get_emoji('dna')}")
    if reward.get("diamonds"):
        parts.append(f"{reward['diamonds']} الماس {get_emoji('diamond')}")
    if reward.get("speedup"):
        parts.append(f"۱× کارت سرعت {constants.speedup_plain_label(reward['speedup'])} ⏱")
    if reward.get("chest"):
        parts.append(f"{battlepass.chest_name(reward['chest'])} {get_emoji('chest')}")
    return " ┃ ".join(parts) or "—"


def _render(user, st: dict, is_group: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    bar = constants.render_bar(st["into"], st["span"], width=10)
    pct = round(100 * st["into"] / max(1, st["span"]))
    track = "✦ ویژه (Premium)" if st["premium"] else "رایگان (Free)"
    if st["royal"]:
        track += f" + 👑 {st['royal_name']}"
    left = _fmt_left(battlepass.seconds_until_period_end())
    div = "━━━━━━━━━━━━━━━━━━━━"

    now_date = timezone.localtime(timezone.now()).date()
    jy, jm, jd = battlepass.gregorian_to_jalali(now_date.year, now_date.month, now_date.day)
    month_name = battlepass.SHAMSI_MONTH_NAMES[jm] if 1 <= jm <= 12 else ""
    title_suffix = f" ({month_name} {jy})" if month_name else ""

    lines = [
        f"🎟 <b>پاس ماهانه{title_suffix}</b>",
        "",
        f"🎖 <b>مسیر فعال:</b> {track}",
        f"📊 <b>سطح فعلی:</b> {st['tier']}/{st['max_tier']}",
        f"📈 <b>پیشرفت مرحله:</b> [{bar}] {pct}% ({st['into']}/{st['span']} XP)",
        f"⏳ <b>زمان باقی‌مانده:</b> {left} (ریست در پایان ماه)",
        "", div, "",
    ]
    # preview the next few tiers
    upcoming = [t for t in range(st["tier"] + 1, min(st["max_tier"], st["tier"] + _PREVIEW_TIERS) + 1)]
    if upcoming:
        lines.append(f"{get_emoji('gift')} <b>جوایز مراحل پیش‌رو:</b>")
        lines.append("")
        for t in upcoming:
            final = " (جایزه نهایی)" if t == st["max_tier"] else ""
            flourish = " 🔥" if t == st["max_tier"] else ""
            lines.append(f"▫️ <b>سطح {t}{final}:</b>")
            lines.append(f"🔹 رایگان: {_panel_reward(battlepass.free_reward(t))}")
            lines.append(f"🔸 ویژه: {_panel_reward(battlepass.premium_reward(t))}{flourish}")
            lines.append(f"👑 سلطنتی: {_panel_reward(battlepass.royal_reward(t))}")
            lines.append("")
    else:
        lines.append(f"{get_emoji('trophy')} <b>به آخرین مرحله‌ی پاس رسیدی!</b>")
        lines.append("")
    lines.append(div)
    lines.append("")
    lines.append("💡 <b>کسب امتیاز از طریق:</b> شکار، پیروزی در آرنا، ارتقای ساختمان و ورود روزانه.")
    if not st["royal"]:
        lines.append(
            f"👑 <b>{st['royal_name']}</b> فقط برای اشتراک طلاییه: طلا و دی‌ان‌ای زیاد، یه جعبه توی هر سطح "
            f"و هر {battlepass.ROYAL_MEGA_EVERY} سطح یه جعبه‌ی امگا. با گرفتن اشتراک، جایزه‌ی سطح‌هایی که رسیدی هم باز می‌شه."
        )
    if st["royal_chests"]:
        lines.append(f"{get_emoji('chest')} <b>جعبه‌های پاس بازنشده:</b> {st['royal_chests']}")

    rows = []
    if st["has_claimable"]:
        rows.append([btn("دریافت جوایز", emoji_key="btn_confirm", style=CONFIRM, callback_data="pass_claim")])
    if st["royal_chests"]:
        rows.append([btn(f"باز کردن جعبه‌های پاس ({st['royal_chests']})", emoji_key="btn_chest_open", style=CONFIRM,
                         callback_data=f"rc:open:{battlepass.ROYAL_CHEST_SOURCE}")])
    if not st["premium"]:
        rows.append(
            [btn(f"خرید پاس ویژه ({st['premium_cost']} 💎)", emoji_key="btn_battlepass", style=SHOP, callback_data="pass_buy")]
        )
    if not st["royal"] and not is_group:
        rows.append([btn(f"{st['royal_name']} (اشتراک طلایی)", emoji_key="btn_sub_gold", style=SHOP,
                         callback_data="sub_pick:gold")])
    if not is_group:
        rows.append([back_btn("menu:hub_city", "بازگشت به شهر")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def battlepass_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    user, st = await run_db(_panel_sync, update.effective_user)
    text, keyboard = _render(user, st, is_group=is_group)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("battlepass")
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=keyboard)


def _claim_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    result = battlepass.claim(user)
    return user, result, battlepass.status(user)


async def pass_claim_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    user, result, st = await run_db(_claim_sync, update.effective_user)
    if not result["tiers"]:
        await query.answer("چیزی برای دریافت نیست.", show_alert=True)
        return
    await query.answer(f"🎉 جوایز {result['tiers']} مرحله گرفته شد!")
    got = battlepass.reward_text(result["reward"])
    text, keyboard = _render(user, st, is_group=is_group)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("battlepass")
    await send_screen(
        update,
        f"🎉 <b>جوایز پاس دریافت شد!</b>\n🎁 <b>{got}</b>\n\n━━━━━━━━━━━━━━━━━━━━\n" + text,
        photo=photo,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


def _buy_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    battlepass.buy_premium(user)
    return user, battlepass.status(user)


async def pass_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    user, st = await run_db(_panel_sync, update.effective_user)
    if st["premium"]:
        await query.answer("پاس ویژه قبلاً برای شما فعال شده است.", show_alert=True)
        return
    cost = st["premium_cost"]
    if user.diamonds < cost:
        await query.answer(f"الماس کافی نداری! خرید پاس ویژه {cost} الماس می‌خواد.", show_alert=True)
        return
    await query.answer()
    back_target = "menu:battlepass" if not is_group else "close"
    keyboard = InlineKeyboardMarkup([
        [btn(f"✅ خرید پاس ویژه ({cost} 💎)", emoji_key="btn_confirm", style=CONFIRM, callback_data="pass_buy_do")],
        [back_btn(back_target, "انصراف")],
    ])
    from game.media import get_feature_image_path
    photo = get_feature_image_path("battlepass")
    await send_screen(
        update,
        f"🎟 <b>خرید پاس ماهانه ویژه (Premium)</b>\n\n"
        f"{get_emoji('diamond')} هزینه: <b>{cost} الماس</b>\n"
        f"💎 موجودی شما: <b>{user.diamonds} الماس</b>\n\n"
        "آیا از خرید پاس ماهانه ویژه مطمئن هستید؟",
        photo=photo,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def pass_buy_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    is_group = bool(update.effective_chat and update.effective_chat.type in ("group", "supergroup"))
    try:
        user, st = await run_db(_buy_sync, update.effective_user)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✦ پاس ویژه فعال شد!")
    text, keyboard = _render(user, st, is_group=is_group)
    from game.media import get_feature_image_path
    photo = get_feature_image_path("battlepass")
    await send_screen(
        update,
        "✦ <b>پاس ویژه فعال شد!</b> حالا جوایز ویژه‌ی همه‌ی مرحله‌هایی که رسیدی رو می‌تونی بگیری.\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n" + text,
        photo=photo,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


def register(application) -> None:
    application.add_handler(CommandHandler("pass", battlepass_panel, filters.ChatType.PRIVATE))
    application.add_handler(CallbackQueryHandler(pass_claim_callback, pattern=r"^pass_claim$"))
    application.add_handler(CallbackQueryHandler(pass_buy_callback, pattern=r"^pass_buy$"))
    application.add_handler(CallbackQueryHandler(pass_buy_do_callback, pattern=r"^pass_buy_do$"))

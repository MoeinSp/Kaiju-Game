"""The «شارژ انرژی با الماس» button + its confirm→charge flow.

Offered wherever the bot says "not enough energy" (game.energy.EnergyError). The
button and both callbacks work in a group or the DM, and a confirm step always runs
before any diamonds are spent.

Gold subscribers also get a «شارژ نصف» option (cheaper partial fill).
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.utils import alert_text
from bio_lab.repository import get_or_create_user
from bot.utils import run_db, safe_edit_message_text
from game import constants
from game.creature import GameError


def energy_refill_button(owner_id: int, cost: int | None = None) -> InlineKeyboardButton:
    from bot.buttons import btn
    from game import constants

    shown = cost if cost is not None else constants.ENERGY_REFILL_COST_MID
    return btn(
        f"شارژ کامل ({shown} 💎)",
        emoji_key="btn_charge",
        callback_data=f"enr:ask:{owner_id}",
    )


def charge_button_rows(
    owner_id: int,
    quote: dict,
    *,
    origin: str | None = None,
    full_cost: int | None = None,
) -> list:
    """Full-charge row + optional half-charge row (gold sub only)."""
    from bot.buttons import NAV, PRIMARY, btn
    from game.energy import apply_refill_escalate, refill_cost_for_amount

    cost = full_cost
    if cost is None:
        if quote.get("needed", 0) > 0:
            cost = quote["cost"]
        else:
            cost = apply_refill_escalate(
                refill_cost_for_amount(quote["max_energy"]),
                int(quote.get("escalate_mult") or 1),
            )
    suffix = f":{origin}" if origin else ""
    rows = [[btn(
        f"شارژ کامل · {cost} الماس",
        emoji_key="btn_charge", style=PRIMARY,
        callback_data=f"enr:ask:{owner_id}{suffix}",
    )]]
    if quote.get("gold") and int(quote.get("half_amount") or 0) > 0:
        rows.append([btn(
            f"شارژ نصف · {quote['half_cost']} الماس (+{quote['half_amount']}⚡)",
            emoji_key="btn_charge", style=NAV,
            callback_data=f"enr:askh:{owner_id}{suffix}",
        )])
    return rows


def energy_refill_markup(owner_id: int, is_group: bool = False, origin: str | None = None,
                         cost: int | None = None, quote: dict | None = None) -> InlineKeyboardMarkup:
    from bot.buttons import SHOP, btn
    from config import BOT_USERNAME
    from game import constants
    from game.energy import refill_cost_for_amount

    if quote is None:
        quote = {
            "needed": 1,
            "max_energy": constants.MAX_ENERGY,
            "cost": cost if cost is not None else constants.ENERGY_REFILL_COST_MID,
            "gold": False,
            "half_amount": 0,
            "half_cost": 0,
        }
    rows = charge_button_rows(owner_id, quote, origin=origin, full_cost=cost)
    if is_group:
        rows.append([btn(
            "اشتراک نقره‌ای", emoji_key="btn_sub_silver", style=SHOP,
            url=f"https://t.me/{BOT_USERNAME}?start=sub_silver",
        )])
    else:
        cb = f"sub_pick:silver:{origin}" if origin else "sub_pick:silver"
        rows.append([btn("اشتراک نقره‌ای", emoji_key="btn_sub_silver", style=SHOP, callback_data=cb)])
    return InlineKeyboardMarkup(rows)


def _owner_ok(query, parts) -> bool:
    """True if the tapping user owns this scoped energy button (or it's an old,
    unscoped button with no owner encoded — those stay tap-by-anyone as before)."""
    if len(parts) < 3:
        return True
    return query.from_user is not None and query.from_user.id == int(parts[2])


def _user_sub_info_sync(tg_user):
    from game.subscription import get_subscription_info
    user, _ = get_or_create_user(tg_user)
    return get_subscription_info(user)


def _user_refill_quote_sync(tg_user) -> dict:
    from game.energy import refill_quote
    user, _ = get_or_create_user(tg_user)
    return refill_quote(user)


async def show_energy_error(query, exc, owner_id: int | None = None, origin: str | None = None) -> bool:
    """If `exc` is an out-of-energy error, replace the message with it + the refill
    button and return True; otherwise return False so the caller shows it normally."""
    from bot.buttons import NAV, btn
    from game.energy import EnergyError, refill_cost_for_amount

    if isinstance(exc, EnergyError):
        await query.answer()
        oid = owner_id if owner_id is not None else query.from_user.id
        is_group = query.message.chat.type in ("group", "supergroup") if query.message and query.message.chat else False
        if origin is None and getattr(query, "data", None):
            qdata = str(query.data)
            if is_group and ("hunt" in qdata or "autohunt" in qdata):
                origin = "ghunt"
            elif qdata.startswith("hunt") or qdata.startswith("autohunt"):
                origin = "hunt"
            elif qdata.startswith("arena"):
                origin = "arena"
            elif qdata.startswith("camp"):
                origin = "camp"
            elif qdata.startswith("feed") or qdata.startswith("lab") or qdata.startswith("up_"):
                origin = "upg"
        elif is_group and origin == "hunt":
            origin = "ghunt"

        info = await run_db(_user_sub_info_sync, query.from_user)
        quote = await run_db(_user_refill_quote_sync, query.from_user)
        from game.energy import apply_refill_escalate
        cost = (
            quote["cost"] if quote["needed"] > 0
            else apply_refill_escalate(
                refill_cost_for_amount(quote["max_energy"]),
                int(quote.get("escalate_mult") or 1),
            )
        )
        # Escalate hint only in private / confirm — group cards are visible to everyone.
        hint = (quote.get("escalate_hint") or "").strip() if not is_group else ""

        if info["is_active"]:
            caption = (
                f"{str(exc)}\n\n"
                f"✨ <b>اشتراک {info['badge']} {info['tier_name']} برای شما فعال است</b> "
                f"(<b>{info['days_left']} روز و {info['hours_left']} ساعت</b> باقی‌مانده).\n\n"
                f"<i>💡 سقف انرژی شما {quote['max_energy']} است. می‌توانید با الماس شارژ کنید:</i>"
            )
            if hint:
                caption += f"\n\n<blockquote>{hint}</blockquote>"
            rows = charge_button_rows(oid, quote, origin=origin, full_cost=cost)
            if origin == "hunt":
                rows.append([btn("بازگشت به شکار", emoji_key="btn_hunt", style=NAV, callback_data="hunt_next")])
            elif origin == "arena":
                rows.append([btn("بازگشت به آرنا", emoji_key="btn_arena", style=NAV, callback_data="arena_find")])
            markup = InlineKeyboardMarkup(rows)
        else:
            caption = (
                f"{str(exc)}\n\n"
                f"👑 <b>با تهیه اشتراک نقره‌ای:</b>\n"
                f"  ⚡️ <b>سقف انرژیت ۲ برابر می‌شه (۶۰ به جای ۳۰)!</b>\n"
                f"  📋 جعبه‌های آرنا خودکار و پشت‌سرهم باز می‌شن\n"
                f"  🏹 درآمدت از شکار خودکار ۲۵٪ بیشتر می‌شه!\n"
                f"  🥈 نشان پرمیوم نقره‌ای کنار اسمت قرار می‌گیره\n\n"
                f"<i>💡 فقط با ۱۰۰ هزار تومان، محدودیت انرژی رو برای همیشه فراموش کن!</i>"
            )
            if hint:
                caption += f"\n\n<blockquote>{hint}</blockquote>"
            markup = energy_refill_markup(oid, is_group=is_group, origin=origin, cost=cost, quote=quote)

        await safe_edit_message_text(query, caption, parse_mode="HTML", reply_markup=markup)
        return True
    return False


def _user_max_energy_sync(tg_user) -> int:
    from game.energy import get_max_energy
    user, _ = get_or_create_user(tg_user)
    return get_max_energy(user)


async def energy_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    if not _owner_ok(query, parts):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    half = parts[1] == "askh"
    owner_id = parts[2] if len(parts) > 2 else query.from_user.id
    origin = parts[3] if len(parts) > 3 else None
    from bot.buttons import CONFIRM, DANGER, btn
    from game.energy import apply_refill_escalate, refill_cost_for_amount

    quote = await run_db(_user_refill_quote_sync, update.effective_user)
    if half and not quote.get("gold"):
        await query.answer("شارژ نصف فقط برای اشتراک طلایی است.", show_alert=True)
        return
    max_en = quote["max_energy"]
    hint = (quote.get("escalate_hint") or "").strip()
    mult = int(quote.get("escalate_mult") or 1)
    if half:
        filled = int(quote.get("half_amount") or 0)
        cost = int(quote.get("half_cost") or 0)
        if filled <= 0:
            await query.answer("انرژیت پره.", show_alert=True)
            return
        title = "شارژ نصف انرژی"
        body = (
            f"الان <b>{quote['energy']}/{max_en}</b> داری؛ <b>{filled}</b> انرژی اضافه می‌شه "
            f"(تا حدود نصف سقف) و <b>{cost}</b> الماس ازت کم می‌شه. تأیید می‌کنی؟"
        )
        cb_do = f"enr:doh:{owner_id}:{origin}" if origin else f"enr:doh:{owner_id}"
    else:
        needed = quote["needed"] if quote["needed"] > 0 else max_en
        cost = (
            quote["cost"] if quote["needed"] > 0
            else apply_refill_escalate(refill_cost_for_amount(max_en), mult)
        )
        filled = needed
        title = "شارژ کامل انرژی"
        body = (
            f"الان <b>{quote['energy']}/{max_en}</b> داری؛ <b>{filled}</b> انرژی پر می‌شه و "
            f"<b>{cost}</b> الماس ازت کم می‌شه. تأیید می‌کنی؟"
        )
        cb_do = f"enr:do:{owner_id}:{origin}" if origin else f"enr:do:{owner_id}"
    if hint:
        body += f"\n\n<blockquote>{hint}</blockquote>"
    await query.answer()

    cb_no = f"enr:no:{owner_id}:{origin}" if origin else f"enr:no:{owner_id}"
    keyboard = InlineKeyboardMarkup([[
        btn(f"بله ({cost} 💎)", emoji_key="btn_confirm", style=CONFIRM, callback_data=cb_do),
        btn("بی‌خیال", emoji_key="btn_cancel", style=DANGER, callback_data=cb_no),
    ]])
    await safe_edit_message_text(
        query,
        f"⚡ <b>{title}</b>\n\n{body}",
        parse_mode="HTML", reply_markup=keyboard,
    )


async def energy_no_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    if not _owner_ok(query, parts):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    origin = parts[3] if len(parts) > 3 else None
    await query.answer("منصرف شدید.")

    if origin == "ghunt":
        # Don't re-open the zero-energy hunt card (it immediately shows the same
        # charge buttons and «بی‌خیال» looks broken). Offer a clean exit + hunt again.
        owner_id = parts[2] if len(parts) > 2 else (query.from_user.id if query.from_user else 0)
        from bot.buttons import NAV, btn
        from bot.handlers.group_words import _act

        keyboard = InlineKeyboardMarkup([[
            btn("شکار", emoji_key="btn_hunt", style=NAV, callback_data=_act("hunt", int(owner_id))),
        ]])
        await safe_edit_message_text(
            query,
            "باشه، فعلاً شارژ نشد.\nوقتی خواستی دوباره «شکار» رو بزن.",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
        return

    await safe_edit_message_text(query, "باشه، فعلاً شارژ نشد.")


def _refill_sync(tg_user, half: bool = False):
    from game.energy import refill_energy

    user, _ = get_or_create_user(tg_user)
    return refill_energy(user, half=half)


async def energy_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    if not _owner_ok(query, parts):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    half = parts[1] == "doh"
    origin = parts[3] if len(parts) > 3 else None

    try:
        result = await run_db(_refill_sync, update.effective_user, half)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("⚡ شارژ شد!")
    max_en = await run_db(_user_max_energy_sync, update.effective_user)

    is_group = query.message.chat.type in ("group", "supergroup") if query.message and query.message.chat else False
    if origin == "ghunt" or (is_group and (origin == "hunt" or not origin)):
        from bot.handlers.group_words import _card_sync, _render
        try:
            data = await run_db(_card_sync, update.effective_user, query.message.chat, "hunt")
            text, keyboard = _render("hunt", data)
            note = (
                f"⚡ <b>انرژی شارژ شد! ({result['energy']}/{max_en})</b> "
                f"(+{result.get('filled', result['needed'])} · <b>{result['cost']}</b> الماس)\n\n"
            )
            await safe_edit_message_text(query, note + text, parse_mode="HTML", reply_markup=keyboard)
            return
        except Exception:
            pass

    is_private = update.effective_chat is not None and update.effective_chat.type == "private"
    keyboard = None
    if is_private:
        from bot.buttons import back_btn
        keyboard = InlineKeyboardMarkup([[
            back_btn("menu:me", "بازگشت به بازی"),
        ]])
    label = "نصف شارژ شد" if half else "پر شد"
    await safe_edit_message_text(
        query,
        f"⚡ <b>انرژی {label}!</b> الان {result['energy']}/{max_en} داری "
        f"(+{result.get('filled', result['needed'])} · <b>{result['cost']}</b> الماس).\n"
        f"<i>برگرد و کارتو ادامه بده.</i>",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(energy_ask_callback, pattern=r"^enr:askh?(:|$)"))
    application.add_handler(CallbackQueryHandler(energy_do_callback, pattern=r"^enr:doh?(:|$)"))
    application.add_handler(CallbackQueryHandler(energy_no_callback, pattern=r"^enr:no(:|$)"))

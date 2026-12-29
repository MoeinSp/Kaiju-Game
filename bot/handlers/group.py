import html
import asyncio
import datetime
import os
import secrets
import time
import types

from django.db import transaction
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ChatMemberHandler, CommandHandler, ContextTypes, MessageHandler, filters

from bot.utils import alert_text
from django.utils import timezone

from bio_lab.models import Alliance, Creature, DuelLog, RaidBoss, User
from bio_lab.repository import (
    creature_name,
    display_name,
    get_active_creature,
    get_or_create_group,
    get_or_create_user,
    group_member_creatures,
    lab_display,
    lab_mention,
    lock_row,
    mention,
    touch_membership,
)
from bot import group_card
from bot.buttons import BATTLE, BUILD, CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn, details_btn
from bot.handlers.group_words import group_footer_keyboard
from bot.utils import html_table, mission_reward_text, rich_page, run_db, safe_edit_message_text
from game import constants
from game.buildings import building_level, maybe_award_speedup_card
from game.combat import battle_report, resolve_battle, resolve_duel_detailed
from game.creature import CreatureBusyError, GameError, add_xp
from game.daily import check_missions, consume_daily, record_action
from game.defense import check_attack_pick, ensure_attack_fighter
from game.emoji import get_emoji
from game.energy import spend_energy
from game.guardian import ALREADY_GUARDIAN, challenge_guardian, get_guardian
from game.raid import (RAID_DAILY_ATTACKS, RAID_WEEKLY_TOP_ALLIANCES, RaidError, attack_boss, distribute_rewards,
                       get_active_boss, spawn_boss)

_RULE = "━━━━━━━━━━━━━━━━━━━━"



def _speedup_note(minutes: int | None) -> str:
    if minutes is None:
        return ""
    return f"\n{get_emoji('speedup')} جایزه‌ی شانسی: {constants.speedup_label(minutes)}!"


def _mission_lines(completed: list[dict]) -> str:
    if not completed:
        return ""
    lines = []
    for m in completed:
        lines.append(f"{get_emoji('mission')} مأموریت «{m['label']}» تکمیل شد! {mission_reward_text(m)}")
    return "\n" + "\n".join(lines)


def _subscription_info_sync(owner_id: int) -> dict:
    """Read in a worker thread — _reply_error used to query the ORM on the event loop."""
    from bio_lab.models import User
    from game.subscription import get_subscription_info

    user = User.objects.filter(id=owner_id).first()
    return get_subscription_info(user) if user else {"is_active": False}


def _refill_cost_for_owner_sync(owner_id: int) -> int:
    from bio_lab.models import User
    from game.energy import apply_refill_escalate, refill_cost_for_amount, refill_quote

    user = User.objects.filter(id=owner_id).first()
    if user is None:
        return refill_cost_for_amount(30)
    quote = refill_quote(user)
    if quote["needed"] > 0:
        return int(quote["cost"])
    return apply_refill_escalate(
        refill_cost_for_amount(quote["max_energy"]),
        int(quote.get("escalate_mult") or 1),
    )


async def _reply_error(message, exc, owner_id: int) -> None:
    """Reply to a group message with an error. An out-of-energy error also gets the
    diamond-refill and silver subscription buttons (scoped to `owner_id`)."""
    from bot.handlers.energy import energy_refill_markup
    from game.energy import EnergyError

    if isinstance(exc, EnergyError):
        info = await run_db(_subscription_info_sync, owner_id)
        cost = await run_db(_refill_cost_for_owner_sync, owner_id)
        from bot.handlers.energy import charge_button_rows
        from bio_lab.models import User as BioUser

        def _quote_for_owner(oid: int):
            from game.energy import refill_quote
            u = BioUser.objects.filter(id=oid).first()
            return refill_quote(u) if u else {"needed": 1, "max_energy": 30, "cost": cost, "gold": False, "half_amount": 0, "half_cost": 0}

        quote = await run_db(_quote_for_owner, owner_id)

        if info["is_active"]:
            caption = (
                f"{str(exc)}\n\n"
                f"✨ <b>اشتراک {info['badge']} {info['tier_name']} برای شما فعال است</b> "
                f"(<b>{info['days_left']} روز و {info['hours_left']} ساعت</b> باقی‌مانده)."
            )
            markup = InlineKeyboardMarkup(charge_button_rows(owner_id, quote, origin="ghunt", full_cost=cost))
        else:
            caption = (
                f"{str(exc)}\n\n"
                f"<blockquote>"
                f"👑 <b>مزایای اشتراک نقره‌ای:</b>\n"
                f"⚡️ سقف انرژی ۲ برابر (۶۰ به جای ۳۰)\n"
                f"📋 باز شدن خودکار جعبه‌های آرنا\n"
                f"🏹 +۲۵٪ غنیمت شکار خودکار\n"
                f"🥈 نشان پرمیوم نقره‌ای\n"
                f"💰 قیمت: ۱۰۰ هزار تومان"
                f"</blockquote>"
            )
            markup = energy_refill_markup(owner_id, is_group=True, origin="ghunt", cost=cost, quote=quote)
        await message.reply_text(caption, parse_mode="HTML", reply_markup=markup)
    else:
        await message.reply_text(str(exc), parse_mode="HTML")


def _gold_transfer_sync(chat, sender_tg, receiver_id, amount):
    from django.db import transaction

    group = get_or_create_group(chat)
    sender, _ = get_or_create_user(sender_tg)
    touch_membership(group, sender)
    if amount < 10:
        raise GameError("حداقل مقدار انتقال ۱۰ طلاست.")
    if sender.id == receiver_id:
        raise GameError("به خودت نمی‌تونی انتقال بدی.")

    # LOCK both rows and re-read their CURRENT balances inside the transaction. Without
    # this the old code read the receiver's coins unlocked, then saved coins ± amount —
    # so if either player's balance changed between the read and the save (a mine
    # collect, an arena win, another transfer), that concurrent change was overwritten
    # and gold "disappeared". Locking by ascending id also keeps the lock order
    # consistent across transfers so two crossing transfers can't deadlock.
    with transaction.atomic():
        ids = sorted({sender.id, receiver_id})
        locked = {u.id: u for u in User.objects.select_for_update().filter(id__in=ids).order_by("id")}
        sender = locked.get(sender.id)
        receiver = locked.get(receiver_id)
        if receiver is None:
            raise GameError("این بازیکن هنوز بازی رو شروع نکرده.")
        from game.transfer import _check_account_maturity_gate, check_no_diamond_debt
        from game.bank import deposit, take_for_transfer

        check_no_diamond_debt(sender, receiver)
        _check_account_maturity_gate(sender)
        if not getattr(receiver, "transfers_enabled", True):
            raise GameError("🔒 این کاربر دریافت انتقال رو خاموش کرده — نمی‌تونی بهش طلا بدی.")
        s_level = building_level(sender, "trade_hall")
        r_level = building_level(receiver, "trade_hall")
        # 10% fee stays. The sender's bank pays `amount`; the receiver's bank gets the rest.
        fee = amount // 10
        net = amount - fee
        # Pass who= so a missing receiver bank doesn't read as "تو بانک نساختی".
        take_for_transfer(sender, amount, level=s_level, who="فرستنده")
        deposit(receiver, net, level=r_level, who="گیرنده")
        sender.save(update_fields=["bank_gold"])
        receiver.save(update_fields=["bank_gold"])
        from game.ledger import record_gain
        record_gain(receiver, "transfer", coins=net)
    return sender, receiver, amount, fee, net


def _set_transfers_sync(tg_user, enable: bool):
    user, _ = get_or_create_user(tg_user)
    user.transfers_enabled = enable
    user.save(update_fields=["transfers_enabled"])
    return enable


async def toggle_transfers(update: Update, context: ContextTypes.DEFAULT_TYPE, enable: bool) -> None:
    """Group words «انتقال روشن» / «انتقال خاموش» — the sender toggles whether OTHERS
    can transfer things TO them."""
    await run_db(_set_transfers_sync, update.effective_user, enable)
    if enable:
        await update.message.reply_text(
            "✅ <b>دریافت انتقال روشن شد.</b>\nحالا بقیه می‌تونن بهت طلا، کایجو و تجهیزات بدن.",
            parse_mode="HTML",
        )
    else:
        await update.message.reply_text(
            "🔒 <b>دریافت انتقال خاموش شد.</b>\nدیگه کسی نمی‌تونه بهت انتقال بده. "
            "برای روشن‌کردن دوباره «انتقال روشن» بفرست.",
            parse_mode="HTML",
        )


# ── super-admin-only group moderation (creator + creator's admins ONLY) ───────
def _is_super_admin(user_id: int) -> bool:
    """True only for the bot's OWNER or the owner's own admins (game.admins) — NEVER
    for mere Telegram group admins."""
    from config import OWNER_TELEGRAM_ID
    from game import admins

    return user_id == OWNER_TELEGRAM_ID or admins.is_admin(user_id)


def _admin_deduct_gold_sync(target_id: int, amount: int):
    u = User.objects.filter(id=target_id).first()
    if u is None:
        raise GameError("این کاربر هنوز بازی رو شروع نکرده.")
    u.coins = max(0, u.coins - max(0, amount))
    u.save(update_fields=["coins"])
    return u.coins, display_name(u)


def _admin_remove_shield_sync(target_id: int):
    u = User.objects.filter(id=target_id).first()
    if u is None:
        raise GameError("این کاربر هنوز بازی رو شروع نکرده.")
    u.shield_until = None
    u.group_shield_until = None
    u.save(update_fields=["shield_until", "group_shield_until"])
    return display_name(u)


async def admin_deduct_gold(update: Update, context: ContextTypes.DEFAULT_TYPE, amount: int) -> None:
    """Group reply command «کسر طلا <عدد>» — creator/creator-admins only; silent otherwise."""
    if not _is_super_admin(update.effective_user.id):
        return  # not a super-admin — stay silent (don't reveal the command)
    reply = update.message.reply_to_message
    if reply is None or reply.from_user is None or reply.from_user.is_bot:
        await update.message.reply_text("برای «کسر طلا»، روی پیام کاربر ریپلای کن و بنویس «کسر طلا 500».")
        return
    if amount <= 0:
        await update.message.reply_text("یه عدد مثبت بده، مثلاً «کسر طلا 500».")
        return
    try:
        new_coins, name = await run_db(_admin_deduct_gold_sync, reply.from_user.id, amount)
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    await update.message.reply_text(
        f"✅ مقدار <code>{amount:,}</code> {get_emoji('coin')} از <b>{name}</b> کسر شد.\n"
        f"موجودی جدید: <code>{new_coins:,}</code>",
        parse_mode="HTML",
    )


async def admin_remove_shield(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Group reply command «حذف سپر» — creator/creator-admins only; silent otherwise."""
    if not _is_super_admin(update.effective_user.id):
        return
    reply = update.message.reply_to_message
    if reply is None or reply.from_user is None or reply.from_user.is_bot:
        await update.message.reply_text("برای «حذف سپر»، روی پیام کاربر ریپلای کن و بنویس «حذف سپر».")
        return
    try:
        name = await run_db(_admin_remove_shield_sync, reply.from_user.id)
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    await update.message.reply_text(
        f"{constants.ARENA_SHIELD_EMOJI}❌ حفاظتِ <b>{name}</b> "
        f"({constants.ARENA_SHIELD_LABEL} و {constants.GROUP_SHIELD_LABEL}) حذف شد.",
        parse_mode="HTML",
    )


async def _dm_transfer_received(context, receiver, sender, what: str) -> None:
    """DM the RECEIVER that they got a transfer (from whom + what), unless they've
    turned these off with /off. Fire-and-forget — a blocked/never-started DM is fine."""
    if not getattr(receiver, "transfer_notify", True):
        return
    text = (
        f"{get_emoji('gift')} <b>انتقال جدید دریافت شد</b>\n"
        f"{_RULE}\n"
        f"👤 فرستنده: <b>{lab_mention(sender)}</b>\n"
        f"🎁 دریافتی: {what}\n"
        f"{_RULE}\n"
        "<i>برای غیرفعال‌سازی این پیام‌ها، /off را ارسال کنید.</i>"
    )
    from game.media import get_notify_image_path
    from bot.utils import get_cached_file_id, store_cached_file_id, invalidate_cached_file_id
    photo_path = get_notify_image_path("transfer")
    try:
        if photo_path and os.path.exists(photo_path):
            cached_fid = get_cached_file_id(photo_path)
            if cached_fid:
                try:
                    await context.bot.send_photo(receiver.id, photo=cached_fid, caption=text, parse_mode="HTML")
                    return
                except Exception:
                    invalidate_cached_file_id(photo_path)
            with open(photo_path, "rb") as f:
                res = await context.bot.send_photo(receiver.id, photo=f, caption=text, parse_mode="HTML")
            if res and res.photo:
                store_cached_file_id(photo_path, res.photo[-1].file_id)
        else:
            await context.bot.send_message(receiver.id, text, parse_mode="HTML")
    except Exception:  # pragma: no cover - DM may be blocked / never started
        pass


async def gold_transfer(update: Update, context: ContextTypes.DEFAULT_TYPE, amount: int) -> None:
    """Word command «انتقال طلا [عدد]» — reply to the recipient. Gold only."""
    reply = update.message.reply_to_message
    if reply is None or reply.from_user is None:
        await update.message.reply_text(
            f"{get_emoji('gift')} برای انتقال طلا، روی پیام طرف <b>ریپلای</b> کن و بنویس «انتقال طلا 50».",
            parse_mode="HTML",
        )
        return
    recipient = reply.from_user
    if recipient.id == update.effective_user.id or recipient.is_bot:
        await update.message.reply_text("🙅 به خودت یا به یه بات نمی‌تونی انتقال بدی!")
        return
    try:
        sender, receiver, amount, fee, net = await run_db(
            _gold_transfer_sync, update.effective_chat, update.effective_user, recipient.id, amount
        )
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    coin = get_emoji("coin")
    await update.message.reply_text(
        f"✅ <b>انتقال موفق طلا</b>\n"
        f"{_RULE}\n"
        f"👤 فرستنده: {mention(sender)}\n"
        f"🎯 گیرنده: {mention(receiver)}\n"
        f"{_RULE}\n"
        f"{coin} مبلغ ارسالی: <code>{amount:,}</code> طلا\n"
        f"📉 کارمزد (۱۰٪): <code>{fee:,}</code> طلا\n"
        f"📥 به بانک گیرنده نشست: <code>{net:,}</code> طلا",
        parse_mode="HTML",
    )
    await _dm_transfer_received(context, receiver, sender, f"{coin} <code>{net:,}</code> طلا به بانکت نشست")


async def _reply_transfer_error(message, exc) -> None:
    """Insufficient-diamond errors get a pretty HTML message with the diamond emoji
    and a «راهنمای هزینه‌ها» button; everything else stays a plain reply."""
    from game.transfer import TransferFundsError

    if isinstance(exc, TransferFundsError):
        guide = "c" if exc.kind == "creature" else "e"
        keyboard = InlineKeyboardMarkup([[
            btn("راهنمای هزینه‌ها", emoji_key="btn_report", style=NAV, callback_data=f"xfo:prices:{guide}"),
        ]])
        await message.reply_text(
            f"{get_emoji('diamond')} <b>الماس گیرنده کافی نیست</b>\n"
            f"{_RULE}\n"
            f"این انتقال <code>{exc.cost}</code> {get_emoji('diamond')} لازم داره، "
            f"ولی گیرنده الان فقط <code>{exc.have}</code> تا داره.\n"
            "<blockquote>گیرنده اول باید الماس تهیه کنه — از معدن الماس، گردونه‌ی شانس یا خرید درون‌بازی.</blockquote>",
            parse_mode="HTML", reply_markup=keyboard,
        )
    else:
        await message.reply_text(alert_text(exc, 3500))


def _preview_creature_sync(chat, sender_tg, receiver_id, creature_id):
    from game import transfer

    group = get_or_create_group(chat)
    sender, _ = get_or_create_user(sender_tg)
    touch_membership(group, sender)
    receiver = User.objects.filter(id=receiver_id).first()
    if receiver is None:
        raise GameError("این بازیکن هنوز بازی رو شروع نکرده.")
    preview = transfer.preview_creature_transfer(sender, receiver, creature_id)
    return sender, receiver, preview


# ── Player-to-player trading with a seller-set price ─────────────────────────
# A trade is a two-step, two-party handshake held in memory for 5 minutes:
#   1) SELLER replies «انتقال هیولا/تجهیزات [کد]» → gets تعیین قیمت / رایگان / لغو
#   2) after a price is set, the RECEIVER sees the price + diamond fee and قبول/رد.
# Offers live only in _PENDING_OFFERS (ephemeral — a restart drops them, which is
# fine for something that expires in 5 min anyway).
_PENDING_OFFERS: dict[str, dict] = {}
_OFFER_TTL_SECONDS = 300


def _prune_offers() -> None:
    now = time.time()
    for tok in [t for t, o in _PENDING_OFFERS.items() if o["expires_at"] < now]:
        _PENDING_OFFERS.pop(tok, None)


def _new_offer(kind: str, sender_id: int, receiver_id: int, item_id: int, fee: int, desc: str,
               sender_name: str, receiver_name: str, sender_cd: int = 24, receiver_cd: int = 24) -> str:
    _prune_offers()
    token = secrets.token_urlsafe(6)
    _PENDING_OFFERS[token] = {
        "kind": kind, "sender_id": sender_id, "receiver_id": receiver_id,
        "item_id": item_id, "fee": fee, "desc": desc, "price": 0,
        "sender_name": sender_name, "receiver_name": receiver_name,
        "sender_cd": sender_cd, "receiver_cd": receiver_cd,
        "expires_at": time.time() + _OFFER_TTL_SECONDS,
    }
    return token


def _get_offer(token: str) -> dict | None:
    offer = _PENDING_OFFERS.get(token)
    if offer is None:
        return None
    if offer["expires_at"] < time.time():
        _PENDING_OFFERS.pop(token, None)
        return None
    return offer


def _sender_active_offer(sender_id: int) -> dict | None:
    """The sender's own still-valid outgoing offer, if any. Used to stop a player
    from opening a second transfer (or re-offering the same item) while one is
    already live — the offer holds a claim on that item for its 5-minute window."""
    _prune_offers()
    now = time.time()
    for o in _PENDING_OFFERS.values():
        if o["sender_id"] == sender_id and o["expires_at"] >= now:
            return o
    return None


def _item_active_offer(kind: str, item_id: int) -> dict | None:
    """A live offer that already involves this exact creature/equipment."""
    _prune_offers()
    now = time.time()
    for o in _PENDING_OFFERS.values():
        if o["kind"] == kind and o["item_id"] == item_id and o["expires_at"] >= now:
            return o
    return None


def _price_choice_keyboard(token: str, floor: int, cap: int) -> InlineKeyboardMarkup:
    """Three rows: max then min (min on the right), custom price, cancel."""
    return InlineKeyboardMarkup([
        [
            btn(f"حداکثر {cap:,}", emoji_key="btn_gold_shop", style=SHOP, callback_data=f"xfo:pmax:{token}"),
            btn(f"حداقل {floor:,}", emoji_key="btn_deposit", style=CONFIRM, callback_data=f"xfo:pmin:{token}"),
        ],
        [btn("قیمت دلخواه", emoji_key="btn_custom_amt", style=PRIMARY, callback_data=f"xfo:pcustom:{token}")],
        [btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"xfo:cancel:{token}")],
    ])


def _seller_step_keyboard(token: str, kind: str = "e") -> InlineKeyboardMarkup:
    row = [btn("تعیین قیمت", emoji_key="btn_charge", style=PRIMARY, callback_data=f"xfo:setp:{token}")]
    if kind != "c":
        row.append(btn("ارسال رایگان", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"xfo:free:{token}"))
    return InlineKeyboardMarkup([
        row,
        [btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"xfo:cancel:{token}")],
    ])


async def _begin_offer(message, kind: str, sender, receiver, item_id: int, desc: str, fee: int,
                       sender_cd: int = 24, receiver_cd: int = 24) -> None:
    # `message` is the message to reply under (the user's command, or a callback's
    # message when resuming after «آزاد کردن»).
    # one live offer per sender: while an offer is pending it holds a claim on its item,
    # so the sender can't open a second transfer or re-offer the same thing elsewhere
    # until the current one is accepted, rejected, cancelled, or expires (5 min).
    if _sender_active_offer(sender.id) is not None:
        await message.reply_text(
            "⏳ یه پیشنهاد انتقالِ باز داری. اول همون رو کامل یا لغو کن، "
            "یا تا ۵ دقیقه صبر کن تا خودش منقضی شه، بعد انتقال جدید بزن."
        )
        return
    if _item_active_offer(kind, item_id) is not None:
        await message.reply_text("⏳ این مورد همین الان توی یه پیشنهاد انتقالِ بازه.")
        return
    price_line = "قیمت (به طلا) را تعیین کن یا رایگان بفرست 👇\n"
    markup = None
    if kind == "c":
        bounds = await run_db(_creature_price_cap_sync, item_id)
        if bounds is None:
            await message.reply_text("❌ این هیولا با این ستاره قابل انتقال نیست.", parse_mode="HTML")
            return
        floor, cap = bounds
        price_line = f"قیمت از <code>{floor:,}</code> تا <code>{cap:,}</code> طلاست. یکی را بزن 👇\n"
    token = _new_offer(kind, sender.id, receiver.id, item_id=item_id, fee=fee, desc=desc,
                       sender_name=lab_mention(sender), receiver_name=lab_mention(receiver),
                       sender_cd=sender_cd, receiver_cd=receiver_cd)
    if kind == "c":
        markup = _price_choice_keyboard(token, floor, cap)
    else:
        markup = _seller_step_keyboard(token, kind)
    reset_line = f"{_CREATURE_RESET_NOTE}\n" if kind == "c" else ""
    cd_line = (("⏳ کول‌داون فرستنده: ندارد\n" if not sender_cd else f"⏳ کول‌داون فرستنده: <code>{sender_cd}</code> ساعت\n")
               + f"⏳ کول‌داون گیرنده: <code>{receiver_cd}</code> ساعت\n")
    await message.reply_text(
        f"🤝 <b>پیشنهاد انتقال</b>\n"
        f"{_RULE}\n"
        f"📦 {desc}\n"
        f"👤 فرستنده: <b>{lab_mention(sender)}</b>\n"
        f"🎯 گیرنده: <b>{lab_mention(receiver)}</b>\n"
        f"{get_emoji('diamond')} کارمزد انتقال: <code>{fee}</code> الماس (گیرنده می‌دهد)\n"
        f"{cd_line}"
        f"{reset_line}"
        f"{_RULE}\n"
        f"<b>{lab_mention(sender)}</b>، "
        + price_line
        + "<i><code>5</code> دقیقه اعتبار دارد.</i>",
        parse_mode="HTML", reply_markup=markup,
    )



async def transfer_creature_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE, creature_id: int) -> None:
    """Word «انتقال کایجو/هیولا [کد]» — reply to the recipient. Opens the seller's
    price step; the receiver only pays once they accept the final offer."""
    reply = update.message.reply_to_message
    if reply is None or reply.from_user is None:
        from game import transfer

        await update.message.reply_text(
            "🦖 برای انتقال هیولا، روی پیام گیرنده <b>ریپلای</b> کن و بنویس «انتقال کایجو [کد]».\n"
            "<i>کد هیولا رو از «کلکسیون» توی پیوی ربات می‌بینی. اول قیمت می‌ذاری، بعد گیرنده قیمت و "
            "کارمزد الماس رو می‌بینه و تأیید می‌کنه. فرستنده کول‌داون نداره؛ گیرنده به ازای هر ستاره ۱ روز صبر می‌کنه.</i>\n"
            f"{_CREATURE_RESET_NOTE}\n"
            "<i>🏦 انتقال به «بانک طلا» نیاز داره؛ برای هیولای N⭐ باید بانک هر دو طرف حداقل سطح N باشه. هیولا قیمت کف دارد و رایگان منتقل نمی‌شود.</i>\n\n"
            + transfer.creature_prices_text(),
            parse_mode="HTML",
        )
        return
    recipient = reply.from_user
    if recipient.id == update.effective_user.id or recipient.is_bot:
        await update.message.reply_text("🙅 به خودت یا به یه بات نمی‌تونی انتقال بدی!")
        return
    try:
        sender, receiver, preview = await run_db(
            _preview_creature_sync, update.effective_chat, update.effective_user, recipient.id, creature_id
        )
    except CreatureBusyError as exc:
        # offer a one-tap «آزاد کردن و ادامه» when the kaiju is just mining (releasable)
        if exc.freeable:
            await update.message.reply_text(
                str(exc) + "\n\n<i>می‌تونی همین‌جا آزادش کنی و انتقال رو ادامه بدی 👇</i>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[btn(
                    f"آزاد کردن {exc.creature_name}", emoji_key="btn_confirm", style=BUILD,
                    callback_data=f"frcfree:ask:{update.effective_user.id}:{exc.creature_id}:{recipient.id}",
                )]]),
            )
            return
        await _reply_transfer_error(update.message, exc)
        return
    except GameError as exc:
        await _reply_transfer_error(update.message, exc)
        return
    c = preview["creature"]
    desc = f"هیولای <b>{creature_name(c)}</b> {constants.RARITY_LABELS[c.rarity]} {'⭐' * c.star_level}"
    await _begin_offer(
        update.message, "c", sender, receiver, c.id, desc, preview["cost"],
        sender_cd=preview.get("sender_cd", 24), receiver_cd=preview.get("receiver_cd", 24)
    )


def _free_and_preview_creature_sync(chat, sender_tg, receiver_id, creature_id):
    """Release the kaiju from its mining job, then re-run the transfer preview so the
    offer can resume. Raises if it can't be freed or the transfer is still blocked."""
    from django.db import transaction

    from game import transfer
    from game.workers import is_mining, unassign

    group = get_or_create_group(chat)
    sender, _ = get_or_create_user(sender_tg)
    touch_membership(group, sender)
    receiver = User.objects.filter(id=receiver_id).first()
    if receiver is None:
        raise GameError("این بازیکن هنوز بازی رو شروع نکرده.")
    creature = Creature.objects.filter(id=creature_id, owner=sender).first()
    if creature is None:
        raise GameError("این هیولا توی کلکسیونت نیست.")
    with transaction.atomic():
        if is_mining(sender, creature):
            unassign(sender, creature)  # frees the worker (banks its pending in the mine)
    preview = transfer.preview_creature_transfer(sender, receiver, creature_id)
    return sender, receiver, preview


async def transfer_free_ask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«🔓 آزاد کردن و ادامه» → confirm step before releasing the worker."""
    query = update.callback_query
    _, _, sender_id, cid, rid = query.data.split(":")
    if update.effective_user.id != int(sender_id):
        await query.answer("این دکمه مال تو نیست.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(
        query,
        "🔓 <b>آزاد کردن کایجو</b>\n"
        "<blockquote>این کایجو از کارِ فعلیش (معدن) آزاد می‌شه و تولیدِ جمع‌شده‌ش توی معدن می‌مونه. "
        "بعدش انتقال ادامه پیدا می‌کنه.</blockquote>\nتأیید می‌کنی؟",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            btn("تأیید و ادامه", emoji_key="btn_confirm", style=CONFIRM,
                callback_data=f"frcfree:go:{sender_id}:{cid}:{rid}"),
            btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"frcfree:cancel:{sender_id}"),
        ]]),
    )


async def transfer_free_go_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Confirmed → free the worker, then resume the transfer offer."""
    query = update.callback_query
    _, _, sender_id, cid, rid = query.data.split(":")
    if update.effective_user.id != int(sender_id):
        await query.answer("این دکمه مال تو نیست.", show_alert=True)
        return
    try:
        sender, receiver, preview = await run_db(
            _free_and_preview_creature_sync, query.message.chat, update.effective_user, int(rid), int(cid)
        )
    except CreatureBusyError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("🔓 آزاد شد — انتقال ادامه پیدا کرد.")
    c = preview["creature"]
    await safe_edit_message_text(
        query, f"🔓 <b>{creature_name(c)}</b> از معدن آزاد شد. حالا انتقال رو تموم کن 👇", parse_mode="HTML"
    )
    desc = f"هیولای <b>{creature_name(c)}</b> {constants.RARITY_LABELS[c.rarity]} {'⭐' * c.star_level}"
    await _begin_offer(
        query.message, "c", sender, receiver, c.id, desc, preview["cost"],
        sender_cd=preview.get("sender_cd", 24), receiver_cd=preview.get("receiver_cd", 24)
    )


async def transfer_free_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, _, sender_id = query.data.split(":")
    if update.effective_user.id != int(sender_id):
        await query.answer()
        return
    await query.answer("لغو شد.")
    await safe_edit_message_text(query, "🚫 آزاد کردن لغو شد — کایجو سرِ کارش موند.", parse_mode="HTML")


def _preview_equip_sync(chat, sender_tg, receiver_id, equip_id):
    from game import transfer

    group = get_or_create_group(chat)
    sender, _ = get_or_create_user(sender_tg)
    touch_membership(group, sender)
    receiver = User.objects.filter(id=receiver_id).first()
    if receiver is None:
        raise GameError("این بازیکن هنوز بازی رو شروع نکرده.")
    preview = transfer.preview_equip_transfer(sender, receiver, equip_id)
    return sender, receiver, preview


async def transfer_equip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE, equip_id: int) -> None:
    """Word «انتقال تجهیز/تجهیزات [کد]» — reply to the recipient. Opens the seller's
    price step; the receiver pays only on final accept."""
    reply = update.message.reply_to_message
    if reply is None or reply.from_user is None:
        from game import transfer

        await update.message.reply_text(
            "🎒 برای انتقال تجهیزات، روی پیام گیرنده <b>ریپلای</b> کن و بنویس «انتقال تجهیزات [کد]».\n"
            "<i>کد تجهیزات رو از «تجهیزات» توی پیوی ربات می‌بینی. اول قیمت می‌ذاری، بعد گیرنده قیمت و "
            "کارمزد الماس رو می‌بینه و تأیید می‌کنه. هر دو طرف باید «بانک طلا» را ساخته باشند. فرستنده کول‌داون ندارد؛ گیرنده بسته به نایابی ۲ تا ۱۲ ساعت صبر می‌کند.</i>\n\n"
            + transfer.equip_prices_text(),
            parse_mode="HTML",
        )
        return
    recipient = reply.from_user
    if recipient.id == update.effective_user.id or recipient.is_bot:
        await update.message.reply_text("🙅 به خودت یا به یه بات نمی‌تونی انتقال بدی!")
        return
    try:
        sender, receiver, preview = await run_db(
            _preview_equip_sync, update.effective_chat, update.effective_user, recipient.id, equip_id
        )
    except GameError as exc:
        await _reply_transfer_error(update.message, exc)
        return
    it = preview["item"]
    desc = f"تجهیزاتِ <b>{it.name} +{it.level}</b> {constants.RARITY_LABELS[it.rarity]}"
    await _begin_offer(update.message, "e", sender, receiver, it.id, desc, preview["cost"],
                       sender_cd=preview["sender_cd"], receiver_cd=preview["receiver_cd"])


def _transfer_do_sync(kind, sender_id, receiver_id, item_id, price):
    from game import transfer

    sender = User.objects.filter(id=sender_id).first()
    receiver = User.objects.filter(id=receiver_id).first()
    if sender is None or receiver is None:
        raise GameError("یکی از طرف‌ها دیگه پیدا نشد.")
    if kind == "c":
        return sender, receiver, transfer.transfer_creature(sender, receiver, item_id, price)
    return sender, receiver, transfer.transfer_equipment(sender, receiver, item_id, price)


def _offer_receiver_keyboard(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("قبول پیشنهاد", emoji_key="btn_confirm", style=CONFIRM, callback_data=f"xfo:acc:{token}"),
         btn("رد پیشنهاد", emoji_key="btn_cancel", style=DANGER, callback_data=f"xfo:rej:{token}")],
        [btn("راهنمای هزینه‌ها", emoji_key="btn_report", style=NAV,
             callback_data=f"xfo:prices:{'e' if (_get_offer(token) or {}).get('kind') == 'e' else 'c'}")],
    ])


_CREATURE_RESET_NOTE = (
    "⚠️ <b>توجه:</b> با انتقال، این هیولا ریست می‌شه — لِوِلش به ۱ برمی‌گرده و همه‌ی "
    "ارتقاهای بدنی (بال/زره/نیش/زهر) صفر می‌شن. فقط <b>ستاره‌هاش</b> حفظ می‌مونه."
)


def _transfer_done_text(
    *, kind: str, item_lines: str, receiver_name: str, price: int, cost: int, s_cd, r_cd,
) -> str:
    """Short card: what moved, who received it, then gold, fee, and cooldown."""
    head = "✅ <b>انتقال هیولا</b>" if kind == "c" else "✅ <b>انتقال تجهیزات</b>"
    pay = f"<code>{price:,}</code> طلا به فروشنده" if price else "رایگان، بدون پرداخت طلا"
    reset = "\n♻️ لِوِل و ارتقاهای بدنی ریست شد. ستاره‌ها ماند.\n" if kind == "c" else ""
    sender = f"⏳ کول‌داون فرستنده: <code>{s_cd}</code> ساعت\n" if s_cd else ""
    return (
        f"{head}\n\n"
        f"{item_lines}\n\n"
        f"گیرنده:\n"
        f"{receiver_name}\n"
        f"{reset}\n"
        f"{get_emoji('coin')} پرداخت: {pay}\n\n"
        f"{get_emoji('diamond')} کارمزد انتقال: <code>{cost}</code> الماس\n\n"
        f"{sender}"
        f"⏳ کول‌داون گیرنده: <code>{r_cd}</code> ساعت"
    )


def _offer_receiver_text(offer: dict) -> str:
    price = offer["price"]
    price_line = (
        f"{get_emoji('coin')} قیمت: <code>{price:,}</code> طلا (به فروشنده می‌رسد)"
        if price > 0 else f"{get_emoji('gift')} <b>رایگان</b> (بدون قیمت)"
    )
    reset_line = f"\n{_CREATURE_RESET_NOTE}" if offer.get("kind") == "c" else ""
    s_cd = offer.get("sender_cd", 24)
    r_cd = offer.get("receiver_cd", 24)
    cd_info = ("⏳ کول‌داون فرستنده: ندارد" if not s_cd else f"⏳ کول‌داون فرستنده: <code>{s_cd}</code> ساعت") + f"\n⏳ کول‌داون گیرنده: <code>{r_cd}</code> ساعت"
    return (
        f"🤝 <b>پیشنهاد انتقال</b>\n"
        f"{_RULE}\n"
        f"📦 {offer['desc']}\n"
        f"👤 فرستنده: <b>{offer['sender_name']}</b>\n"
        f"🎯 گیرنده: <b>{offer['receiver_name']}</b>\n"
        f"{_RULE}\n"
        f"{price_line}\n"
        f"{get_emoji('diamond')} کارمزد: <code>{offer['fee']}</code> الماس\n"
        f"{cd_info}"
        f"{reset_line}\n"
        f"{_RULE}\n"
        f"<b>{offer['receiver_name']}</b>، قبول می‌کنی؟ 👇\n"
        f"<i><code>5</code> دقیقه اعتبار دارد.</i>"
    )



async def _present_offer_to_receiver(update, token: str, via_query=None) -> None:
    """Show the final offer (price + diamond fee) to the receiver with accept/reject.
    Called after the seller sets a price (new message) or taps «رایگان» (edit)."""
    offer = _get_offer(token)
    if offer is None:
        text = "⌛ این پیشنهاد منقضی شد. دوباره از «انتقال …» شروع کن."
        if via_query is not None:
            await safe_edit_message_text(via_query, text)
        else:
            await update.message.reply_text(text)
        return
    text, keyboard = _offer_receiver_text(offer), _offer_receiver_keyboard(token)
    if via_query is not None:
        await safe_edit_message_text(via_query, text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


def _creature_price_cap_sync(creature_id):
    c = Creature.objects.filter(id=creature_id).only("rarity", "star_level").first()
    if c is None:
        return None
    return constants.creature_transfer_price_bounds(c.rarity, c.star_level)


async def maybe_capture_transfer_price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """If the sender is mid-«تعیین قیمت», treat their next numeric message as the
    price and move the offer to the receiver. Returns True if it consumed the
    message (so the group text router stops here)."""
    token = context.user_data.get("xfer_price_token")
    if not token:
        return False
    message = update.effective_message
    if message is None or not message.text:
        return False
    raw = message.text.strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    if raw in ("لغو", "انصراف", "کنسل"):
        context.user_data.pop("xfer_price_token", None)
        await message.reply_text("باشه، قیمت‌گذاری لغو شد.")
        return True
    offer = _get_offer(token)
    if offer is None:
        # expired: drop the prompt silently for ordinary chat, explain only for a number
        context.user_data.pop("xfer_price_token", None)
        if raw.isdigit():
            await message.reply_text("⌛ این پیشنهاد منقضی شد. دوباره از «انتقال …» شروع کن.")
            return True
        return False
    if not raw.isdigit():
        return False  # ordinary chat / keywords keep working while the price is pending
    if update.effective_user.id != offer["sender_id"]:
        return True  # not the seller — ignore

    price = int(raw)
    if offer.get("kind") == "e" and price > constants.EQUIP_TRANSFER_MAX_GOLD_PRICE:
        await message.reply_text(
            f"❌ سقف قیمت طلا برای انتقال تجهیزات حداکثر <code>{constants.EQUIP_TRANSFER_MAX_GOLD_PRICE:,}</code> طلاست.\n"
            f"لطفاً عددی تا سقف <code>{constants.EQUIP_TRANSFER_MAX_GOLD_PRICE:,}</code> بفرست — یا «لغو».",
            parse_mode="HTML",
        )
        return True
    if offer.get("kind") == "c":
        bounds = await run_db(_creature_price_cap_sync, offer["item_id"])
        if bounds is None:
            await message.reply_text("❌ این هیولا با این ستاره قابل انتقال نیست.", parse_mode="HTML")
            return True
        floor, cap = bounds
        if price < floor or price > cap:
            await message.reply_text(
                f"❌ قیمت این هیولا از <code>{floor:,}</code> تا <code>{cap:,}</code> طلاست.",
                parse_mode="HTML",
            )
            return True

    context.user_data.pop("xfer_price_token", None)
    offer["price"] = price
    await _present_offer_to_receiver(update, token)
    return True


async def _creature_bounds(offer: dict) -> tuple[int, int] | None:
    if offer.get("kind") != "c":
        return None
    return await run_db(_creature_price_cap_sync, offer["item_id"])


def _creature_price_text(offer: dict, floor: int, cap: int, *, typing: bool) -> str:
    tail = (
        "عدد را بفرست — یا «لغو»."
        if typing else
        "حداقل، حداکثر، یا یک قیمت داخل همین بازه."
    )
    return (
        f"{offer['desc']}\n\n"
        f"💰 قیمت از <code>{floor:,}</code> تا <code>{cap:,}</code> طلاست.\n"
        f"{tail}\n"
        f"<i>5 دقیقه اعتبار.</i>"
    )


async def _show_creature_price_choices(query, offer: dict, token: str) -> None:
    bounds = await _creature_bounds(offer)
    if bounds is None:
        await query.answer("این هیولا با این ستاره قابل انتقال نیست.", show_alert=True)
        return
    floor, cap = bounds
    await query.answer()
    await safe_edit_message_text(
        query, _creature_price_text(offer, floor, cap, typing=False),
        parse_mode="HTML", reply_markup=_price_choice_keyboard(token, floor, cap),
    )


async def _ask_custom_price(query, context, token: str, offer: dict) -> None:
    bounds = await _creature_bounds(offer)
    if bounds is None:
        await query.answer("این هیولا با این ستاره قابل انتقال نیست.", show_alert=True)
        return
    floor, cap = bounds
    context.user_data["xfer_price_token"] = token
    await query.answer()
    await safe_edit_message_text(
        query, _creature_price_text(offer, floor, cap, typing=True),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"xfo:cancel:{token}"),
        ]]),
    )


async def _apply_bound_price(query, context, token: str, offer: dict, use_floor: bool) -> None:
    bounds = await _creature_bounds(offer)
    if bounds is None:
        await query.answer("این هیولا با این ستاره قابل انتقال نیست.", show_alert=True)
        return
    floor, cap = bounds
    context.user_data.pop("xfer_price_token", None)
    offer["price"] = floor if use_floor else cap
    await query.answer()
    await _present_offer_to_receiver(query, token, via_query=query)


async def transfer_offer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """All buttons of the trade handshake (xfo:…). Seller-only steps: setp/pmin/pmax/pcustom/free/cancel.
    Receiver-only steps: acc/rej. Anyone: prices guide."""
    query = update.callback_query
    parts = query.data.split(":")
    verb = parts[1]

    if verb == "prices":
        from game import transfer

        await query.answer()
        which = parts[2] if len(parts) > 2 else "c"
        text = transfer.creature_prices_text() if which == "c" else transfer.equip_prices_text()
        if query.message is not None:
            await query.message.reply_text(text, parse_mode="HTML")
        return

    token = parts[2]
    offer = _get_offer(token)
    if offer is None:
        await query.answer("⌛ این پیشنهاد منقضی شد.", show_alert=True)
        await safe_edit_message_text(query, "⌛ این پیشنهاد منقضی شد. دوباره از «انتقال …» شروع کن.", parse_mode="HTML")
        return

    # ── seller-only steps ────────────────────────────────────────────────────
    if verb in ("setp", "pmin", "pmax", "pcustom", "free", "cancel"):
        if update.effective_user.id != offer["sender_id"]:
            await query.answer("فقط فرستنده می‌تونه اینجا تصمیم بگیره.", show_alert=True)
            return
        if verb in ("pmin", "pmax"):
            await _apply_bound_price(query, context, token, offer, verb == "pmin")
            return
        if verb == "pcustom":
            await _ask_custom_price(query, context, token, offer)
            return
        if verb == "cancel":
            _PENDING_OFFERS.pop(token, None)
            context.user_data.pop("xfer_price_token", None)
            await query.answer("لغو شد.")
            await safe_edit_message_text(query, "❌ انتقال لغو شد.", parse_mode="HTML")
            return
        if verb == "free":
            if offer.get("kind") == "c":
                await query.answer("هیولا قیمت کف دارد و رایگان منتقل نمی‌شود.", show_alert=True)
                return
            offer["price"] = 0
            await query.answer()
            await _present_offer_to_receiver(update, token, via_query=query)
            return
        # setp → creature sales pick min, max, or a typed price. Equipment still types a number.
        if offer.get("kind") == "c":
            await _show_creature_price_choices(query, offer, token)
            return
        context.user_data["xfer_price_token"] = token
        await query.answer()
        await safe_edit_message_text(
            query,
            f"{offer['desc']}\n\n💰 <b>{offer['sender_name']}</b>، قیمت رو به طلا بفرست "
            f"(حداکثر <code>{constants.EQUIP_TRANSFER_MAX_GOLD_PRICE:,}</code>، مثلا <code>5000</code>) — یا «لغو».\n"
            f"<i>5 دقیقه اعتبار.</i>",
            parse_mode="HTML",
        )
        return

    # ── receiver-only steps ──────────────────────────────────────────────────
    if update.effective_user.id != offer["receiver_id"]:
        await query.answer("فقط گیرنده می‌تونه قبول یا رد کنه.", show_alert=True)
        return
    if verb == "rej":
        _PENDING_OFFERS.pop(token, None)
        await query.answer("رد شد.")
        await safe_edit_message_text(query, "❌ گیرنده پیشنهاد رو رد کرد.", parse_mode="HTML")
        return
    if verb == "acc":
        try:
            sender, receiver, result = await run_db(
                _transfer_do_sync, offer["kind"], offer["sender_id"], offer["receiver_id"],
                offer["item_id"], offer["price"],
            )
        except GameError as exc:
            from game.transfer import TransferFundsError

            if isinstance(exc, TransferFundsError):
                await query.answer()
                await safe_edit_message_text(
                    query,
                    f"{get_emoji('diamond')} <b>الماس گیرنده کافی نیست</b>\n"
                    f"{_RULE}\n"
                    f"این انتقال <code>{exc.cost}</code> {get_emoji('diamond')} کارمزد لازم دارد، "
                    f"ولی گیرنده فقط <code>{exc.have}</code> تا دارد.",
                    parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup([[_offer_receiver_keyboard(token).inline_keyboard[0][0]]]),
                )
                return
            await query.answer(alert_text(exc), show_alert=True)
            # the reason also goes INTO the card (with the buttons kept): the pop-up is
            # gone in a second, and players reported «I can't accept» without knowing why
            await safe_edit_message_text(
                query,
                f"{offer['desc']}\n{_RULE}\n⚠️ <b>قبول نشد:</b> {html.escape(str(exc))[:600]}\n"
                "<i>بعد از رفع مشکل دوباره «قبول پیشنهاد» رو بزن (پیشنهاد ۵ دقیقه اعتبار داره).</i>",
                parse_mode="HTML", reply_markup=_offer_receiver_keyboard(token),
            )
            return
        _PENDING_OFFERS.pop(token, None)
        s_cd = result.get("sender_cd", offer.get("sender_cd", 24))
        r_cd = result.get("receiver_cd", offer.get("receiver_cd", 24))
        if offer["kind"] == "c":
            c = result["creature"]
            item_lines = (
                f"🦖 <b>{creature_name(c)}</b> {constants.RARITY_LABELS[c.rarity]} {'⭐' * c.star_level}"
            )
        else:
            it = result["item"]
            item_lines = (
                f"🎒 <b>{html.escape(it.name)} +{it.level}</b> {constants.RARITY_LABELS[it.rarity]}"
            )
        await query.answer("✅ انجام شد!")
        await safe_edit_message_text(
            query,
            _transfer_done_text(
                kind=offer["kind"],
                item_lines=item_lines,
                receiver_name=lab_mention(receiver),
                price=int(result.get("price") or 0),
                cost=int(result.get("cost") or 0),
                s_cd=s_cd,
                r_cd=r_cd,
            ),
            parse_mode="HTML",
        )
        if offer["kind"] == "c":
            c = result["creature"]
            what = f"🦖 هیولای <b>{creature_name(c)}</b> {constants.RARITY_LABELS[c.rarity]} {'⭐' * c.star_level}"
        else:
            it = result["item"]
            what = f"🎒 <b>{it.name} +{it.level}</b> {constants.RARITY_LABELS[it.rarity]}"
        await _dm_transfer_received(context, receiver, sender, what)


_NO_ALLIANCE_MSG = (
    "🚫 <b>هنوز عضو هیچ اتحادی نیستی</b>\n\n"
    "برای شرکت در رید اتحاد، ابتدا باید در یک اتحاد عضو شوید یا اتحاد جدیدی بسازید.\n\n"
    "📌 <b>راهنما:</b>\n"
    "جهت ساخت یا عضویت در اتحاد، به پیوی ربات مراجعه کرده و وارد بخش «اتحاد من» شوید."
)


def _home_block(group, alliance) -> str | None:
    """The alliance and its group are one (owner, 2026-11-13): the raid boss is fought only
    in the alliance's home group. None = this is it; else the message to show."""
    if alliance.home_group_id == group.id:
        return None
    if alliance.home_group_id is None:
        return ("🏰 <b>اتحادت هنوز گروه نداره</b>\n\n"
                "باس رید فقط توی گروه خود اتحاد زده می‌شه.\n"
                "یکی از اعضا توی گروه اتحاد بنویسه «ثبت پایگاه».")
    from bio_lab.models import Group

    title = Group.objects.filter(id=alliance.home_group_id).values_list("title", flat=True).first()
    return (f"🏰 باس رید اتحاد «{html.escape(alliance.name)}» فقط توی گروه خود اتحاد"
            f" («{html.escape(title or 'گروه اتحاد')}») زده می‌شه.")


def _raid_spawn_sync(chat, spawner_tg):
    group = get_or_create_group(chat)
    spawner_user, _ = get_or_create_user(spawner_tg)
    touch_membership(group, spawner_user)
    if spawner_user.alliance_id is None:
        raise RaidError(_NO_ALLIANCE_MSG)
    alliance = Alliance.objects.get(id=spawner_user.alliance_id)
    block = _home_block(group, alliance)
    if block:
        raise RaidError(block)
    boss = spawn_boss(alliance, group)
    return boss, alliance.name


async def raid_spawn(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        boss, alliance_name = await run_db(_raid_spawn_sync, update.effective_chat, update.effective_user)
    except RaidError as exc:
        await update.message.reply_text(str(exc), parse_mode="HTML")
        return
    await update.message.reply_text(
        f"👻 <b>باس رید لِوِل <code>{boss.level}</code> برای اتحاد «{alliance_name}» ظاهر شد: {boss.name}!</b>\n"
        f"{_RULE}\n"
        f"❤️ سلامت: {constants.render_bar(boss.current_hp, boss.max_hp, width=14)} (<code>{boss.current_hp:,}</code>/<code>{boss.max_hp:,}</code> HP)\n"
        f"🔮 عنصر: <b>{constants.element_label(boss.element)}</b>\n"
        f"{_RULE}\n"
        f"⚡️ هزینه هر حمله: <code>1</code> انرژی\n"
        f"⏳ کول‌داون اتک: <code>5</code> دقیقه\n"
        f"🔁 سقف روزانه: <code>{RAID_DAILY_ATTACKS}</code> اتک\n"
        f"⚔️ حمله به باس: ارسال «اتک» توسط اعضای اتحاد\n"
        f"🎯 حمله به بازیکن: ریپلای روی پیامش و ارسال «اتک»",
        parse_mode="HTML",
    )


def _attack_sync(chat, tg_user):
    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)
    if user.alliance_id is None:
        raise GameError(_NO_ALLIANCE_MSG)
    block = _home_block(group, Alliance.objects.get(id=user.alliance_id))
    if block:
        raise GameError(block)
    boss = get_active_boss(user.alliance_id)
    if boss is None:
        raise GameError("😴 الان باس رید فعالی برای اتحادت نیست. یکی از اعضا «احضار» بزنه تا باس بیاد، بعد «اتک».")

    creature = get_active_creature(user)
    if creature is None:
        raise GameError(constants.NO_KAIJU)

    # energy is saved BEFORE the hit (attack_boss re-reads the locked row); the atomic
    # block rolls it back if the hit is refused (cooldown / daily cap / boss already dead)
    with transaction.atomic():
        lock_row(user)
        spend_energy(user, constants.RAID_ATTACK_ENERGY_COST, "حمله")
        user.save(update_fields=["energy", "energy_updated_at"])
        dmg, defeated, dna_gain, coin_gain, attacks_left = attack_boss(user, creature, boss)

    record_action(user, "raid_attack")
    completed_missions = check_missions(user, "raid_attack")

    reward_lines = None
    speedup_won = None
    if defeated:
        rewards = distribute_rewards(boss)
        total_dmg = sum(r["damage"] for r in rewards.values()) or 1
        reward_lines = []
        for i, (uid, r) in enumerate(sorted(rewards.items(), key=lambda kv: kv[1]["damage"], reverse=True)):
            member = User.objects.filter(id=uid).first()
            name = lab_mention(member) if member else str(uid)
            pct = round(100 * r["damage"] / total_dmg)
            reward_lines.append(
                f"{_raid_rank_label(i)} <b>{name}</b>\n"
                f"💥 آسیب: <code>{r['damage']:,}</code> (<code>{pct}%</code>)\n"
                f"{get_emoji('coin')} طلا: <code>+{r['coins']:,}</code>\n"
                f"{get_emoji('dna')} پاداش دی‌ان‌ای: <code>+{r['dna']:,}</code>"
            )
        speedup_won = maybe_award_speedup_card(user)  # bonus chance for whoever lands the killing blow

    return creature, boss, dmg, defeated, completed_missions, reward_lines, speedup_won, user.energy, dna_gain, coin_gain, attacks_left


def _raid_card_sync(chat, tg_user, pick: int = 0) -> dict:
    """What the raid card shows WITHOUT hitting: the alliance, the boss and the player's own kaiju. `pick` = make
    that kaiju the active one first. Raises with the right message when there is nothing to hit."""
    from game.daily import get_daily_count
    from game.energy import sync_energy

    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)
    if user.alliance_id is None:
        raise GameError(_NO_ALLIANCE_MSG)
    alliance = Alliance.objects.get(id=user.alliance_id)
    block = _home_block(group, alliance)
    if block:
        raise GameError(block)
    boss = get_active_boss(user.alliance_id)
    if boss is None:
        raise GameError("😴 الان باس رید فعالی برای اتحادت نیست. یکی از اعضا «احضار» بزنه، بعد «اتک».")
    if pick:
        from game.creature import set_active_creature

        set_active_creature(user, pick)   # may raise: the kaiju is busy
    creature = get_active_creature(user)
    if creature is None:
        raise GameError(constants.NO_KAIJU)
    return {"alliance": alliance.name, "boss": boss, "creature": creature, "power": creature_powers([creature])[creature.id],
            "energy": sync_energy(user),
            "left": max(0, RAID_DAILY_ATTACKS - get_daily_count(user, "raid_attack"))}


def _raid_card(data: dict, owner_id: int) -> tuple[str, InlineKeyboardMarkup]:
    from bot.handlers.private import pct_bar

    boss, creature = data["boss"], data["creature"]
    hp = max(boss.current_hp, 0)
    mult = constants.element_multiplier(creature.element, boss.element)
    if mult > 1:
        match = f"✅ <b>برتری عنصری داری:</b> آسیب <code>+{round((mult - 1) * 100)}٪</code>"
    else:
        best = " یا ".join(constants.element_label(e) for e in constants.ELEMENTS if constants.element_multiplier(e, boss.element) > 1)
        match = "➖ برتری عنصری نداری (جریمه هم نداره)." + (f"\n💡 بهترین عنصر جلوی این باس: <b>{best}</b>" if best else "")
    text = "\n".join([
        "🐲 <b>اتک رید</b>",
        _RULE,
        f"🤝 اتحاد: <b>{html.escape(data['alliance'])}</b>",
        "",
        f"{get_emoji('raid_boss')} باس: <b>{boss.name}</b> (لِوِل <code>{boss.level}</code>)",
        f"🔮 عنصر باس: <b>{constants.element_label(boss.element)}</b>",
        f"{get_emoji('hp', '❤️')} جون: <code>{hp:,}</code> از <code>{boss.max_hp:,}</code>",
        pct_bar(hp, boss.max_hp),
        "",
        f"🦖 موجود تو: <b>{creature_name(creature)}</b> · {constants.element_label(creature.element)}",
        f"💪 قدرت: <code>{data['power']:,}</code>",
        f"<blockquote>{match}</blockquote>",
        f"{get_emoji('energy')} هزینه: <code>{constants.RAID_ATTACK_ENERGY_COST}</code> انرژی (داری <code>{data['energy']}</code>)",
        f"🔁 اتک باقی‌مونده‌ی امروز: <code>{data['left']}</code> از <code>{RAID_DAILY_ATTACKS}</code>",
    ])
    return text, InlineKeyboardMarkup([
        [btn("حمله به باس", emoji_key="btn_attack", style=BATTLE, callback_data=f"raidatk:{owner_id}")],
        [btn("تعویض موجود", emoji_key="btn_recheck", style=NAV, callback_data=f"raidswap:{owner_id}")],
    ])


_RAID_SWAP_SHOWN = 8


def _raid_swap_sync(tg_user) -> tuple[RaidBoss, list[tuple[Creature, int, float, str | None]]]:
    """The boss and the player's best kaijus against it: [(kaiju, power, element multiplier, busy with)]. The
    element is worth 45% here, so the order is by the damage they would do, not by power alone."""
    from game.workers import creature_status

    user, _ = get_or_create_user(tg_user)
    boss = get_active_boss(user.alliance_id) if user.alliance_id else None
    if boss is None:
        raise GameError("این باس دیگه نیست.")
    mine = list(Creature.objects.filter(owner=user))
    powers = creature_powers(mine)
    rows = [(c, powers[c.id], max(1.0, constants.element_multiplier(c.element, boss.element))) for c in mine]
    rows.sort(key=lambda r: (r[1] * r[2], r[0].is_active), reverse=True)
    return boss, [(c, power, mult, None if c.is_active else creature_status(user, c)) for c, power, mult in rows[:_RAID_SWAP_SHOWN]]


async def raid_swap_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«تعویض موجود» on the raid card: the best kaijus against this boss, and back to the card with the chosen one."""
    query = update.callback_query
    _, owner_id, *pick = query.data.split(":")
    if update.effective_user.id != int(owner_id):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        if pick:
            data = await run_db(_raid_card_sync, update.effective_chat, update.effective_user, int(pick[0]))
            await query.answer(f"«{data['creature'].name}» آماده‌ی حمله‌ست." if int(pick[0]) else "")
            text, keyboard = _raid_card(data, int(owner_id))
        else:
            boss, choices = await run_db(_raid_swap_sync, update.effective_user)
            await query.answer()
            rows = []
            for c, power, mult, busy in choices:
                tag = "🟢 " if c.is_active else ("⛔ " if busy else "")
                more = f" · +{round((mult - 1) * 100)}٪" if mult > 1 else ""
                rows.append([btn(f"{tag}{c.name} {constants.element_label(c.element)} · {power:,}{more}" + (" (مشغول)" if busy else ""),
                                 style=CONFIRM if mult > 1 else NAV, callback_data=f"raidswap:{owner_id}:{c.id}")])
            rows.append([btn("بازگشت", emoji_key="btn_back", style=NAV, callback_data=f"raidswap:{owner_id}:0")])
            text = (f"🔄 <b>کدوم موجود بره جلوی {boss.name}؟</b>\n"
                    f"🔮 عنصر باس: <b>{constants.element_label(boss.element)}</b>\n"
                    "<blockquote>از بهترین به ضعیف‌ترین چیده شدن. عدد «+٪» یعنی عنصرش به باس برتری داره و بیشتر آسیب می‌زنه.\n"
                    "موجودی که انتخاب کنی، موجود فعالت می‌شه.</blockquote>")
            keyboard = InlineKeyboardMarkup(rows)
    except (RaidError, GameError) as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _raid_element_note(creature, boss) -> str:
    """« · 🔥 آتش برتری داره (+45٪)» when the attacker's element beats the boss's. A raid never
    punishes a weak matchup (game/raid.py floors it at neutral), so that case just says so."""
    mult = constants.element_multiplier(creature.element, boss.element)
    if mult > 1:
        return f" · {constants.element_label(creature.element)} برتری داره (<code>+{round((mult - 1) * 100)}٪</code>)"
    if mult < 1:
        return " · <i>عنصرت ضعیف‌تره ولی توی رید جریمه نداره</i>"
    return ""


def _raid_attack_view(creature, boss, dmg, defeated, completed_missions, reward_lines,
                      speedup_won, energy_left, dna_gain, coin_gain, attacks_left) -> str:
    from bot.handlers.private import pct_bar as _pct_bar

    hp = max(boss.current_hp, 0)
    boss_e = get_emoji("raid_boss", "👻")
    hp_e = get_emoji("hp", "❤️")
    coin_e = get_emoji("coin", "💰")
    dna_e = get_emoji("dna", "🧬")
    atk_e = get_emoji("raid_attacks_left", "🔁")

    # one rule under the title; the boss block is a quote, so it needs no rules around it
    lines = [
        "🗡 <b>گزارش نبرد با باس</b>",
        _RULE,
        f"🦅 مهاجم: <b>{creature_name(creature)}</b>",
        f"💥 آسیب وارده: <code>{dmg:,}</code> DMG",
        "<blockquote>"
        f"{boss_e} باس: <b>{boss.name}</b> (سطح <code>{boss.level}</code>)\n"
        f"🔮 عنصر باس: <b>{constants.element_label(boss.element)}</b>{_raid_element_note(creature, boss)}\n"
        f"{hp_e} سلامت: {_pct_bar(hp, boss.max_hp)} (<code>{hp:,}</code>/<code>{boss.max_hp:,}</code> HP)"
        "</blockquote>",
        f"🎁 پاداش: {coin_e} <code>+{coin_gain:,}</code> · {dna_e} <code>+{dna_gain:,}</code>",
        f"{atk_e} اتک باقیمانده امروز: <code>{attacks_left}</code>/<code>{RAID_DAILY_ATTACKS}</code>",
        f"{get_emoji('energy')} انرژی باقیمانده: <code>{energy_left}</code>",
    ]
    text = "\n".join(lines) + _mission_lines(completed_missions)
    if defeated:
        text += (
            f"\n\n{get_emoji('celebrate')} <b>باس لِوِل <code>{boss.level}</code> شکست خورد!</b>\n"
            f"لِوِل رید اتحاد رسید به <code>{boss.level + 1}</code> — باس بعدی قوی‌تر و پرجایزه‌تره.\n\n"
            f"📊 <b>جدول نهایی رید — {boss.name}</b>\n"
            f"{_RULE}\n" + "\n\n".join(reward_lines)
        )
        text += _speedup_note(speedup_won)
    return text


async def attack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # «اتک @آیدی» / «اتک 123456» — a PvP challenge aimed by id (target must be in this group)
    if await attack_by_handle(update, context):
        return
    # replying to another player's message turns «اتک» into a PvP challenge instead
    # of a hit on the raid boss.
    reply = update.message.reply_to_message
    if reply is not None and reply.from_user is not None and not reply.from_user.is_bot:
        await _pvp_attack_prompt(update, context, reply.from_user)
        return

    # raid attack: confirm first (alliance-based), so the player sees it's a raid hit
    try:
        data = await run_db(_raid_card_sync, update.effective_chat, update.effective_user)
    except (RaidError, GameError) as exc:
        await _reply_error(update.message, exc, update.effective_user.id)
        return
    text, keyboard = _raid_card(data, update.effective_user.id)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def raid_attack_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«✅ تأیید و اتک» — actually land the raid hit after the confirm prompt."""
    query = update.callback_query
    owner_id = int(query.data.split(":")[1])
    if update.effective_user.id != owner_id:
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        creature, boss, dmg, defeated, completed_missions, reward_lines, speedup_won, energy_left, dna_gain, coin_gain, attacks_left = await run_db(
            _attack_sync, update.effective_chat, update.effective_user
        )
    except (RaidError, GameError) as exc:
        from bot.handlers.energy import show_energy_error

        if not await show_energy_error(query, exc, owner_id):
            await query.answer()
            await safe_edit_message_text(query, str(exc), parse_mode="HTML")
        return

    text = _raid_attack_view(creature, boss, dmg, defeated, completed_missions, reward_lines,
                             speedup_won, energy_left, dna_gain, coin_gain, attacks_left)
    # compact buttons (raid table + overall raid rank). NOTE: give them TEXT labels —
    # an emoji-only label makes btn() drop the Premium icon (Telegram needs non-empty text).
    row = []
    if not defeated:
        row.append(btn("جدول رید", emoji_key="btn_raid_table", style=NAV, callback_data="raidlb"))
    row.append(btn("رتبه رید", emoji_key="btn_raid_rank", style=NAV, callback_data="raidrankall"))
    kb_rows = [row]
    await query.answer("🟢 اتک زده شد!")
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb_rows))


# RLM-prefixed bullet: forces the stats sub-line to render right-to-left so its marker
# sits on the RIGHT (under the name) — a plain box-drawing corner (└/┘) has no strong
# RTL char on the line, so it flipped to the wrong side. A neutral bullet can't reverse.
_RAID_BRANCH = "‏•"


def _raid_rank_label(i: int) -> str:
    """Rank badge: premium 🥇🥈🥉 for the top three (owner-themeable), then a plain
    number «4.», «5.» … (per the owner's request — no keycap-emoji ranks)."""
    if i == 0:
        return get_emoji("medal_gold")
    if i == 1:
        return get_emoji("medal_silver")
    if i == 2:
        return get_emoji("medal_bronze")
    return f"{i + 1}."


def _raid_leaderboard_text(lb: dict):
    """The «📊 جدول رید» board — boss HP summary + a rich table of attackers."""
    pct = round(100 * max(lb["hp"], 0) / max(1, lb["max_hp"]))
    caption = (
        f"📊 <b>جدول رید: {html.escape(str(lb['boss_name']))}</b> · سطح "
        f"<code>{lb['boss_level']}</code><br/>"
        f"❤️ HP <code>{pct}%</code> · کل آسیب <code>{lb['total_damage']:,}</code>"
    )
    if not lb["rows"]:
        return rich_page(caption, "<p><i>هنوز کسی به این باس ضربه نزده.</i></p>")
    rows = []
    for i, r in enumerate(lb["rows"][:15]):
        name = html.escape(str(r.get("name") or "—"))
        rows.append([
            _raid_rank_label(i) if i >= 3 else ["🥇", "🥈", "🥉"][i],
            f"<b>{name}</b>",
            f"{r['damage']:,}",
            f"{r['share_pct']}%",
            f"+{r['coins']:,}",
            f"+{r['dna']:,}",
        ])
    return rich_page(
        caption,
        html_table(["#", "بازیکن", "آسیب", "سهم", "طلا", "DNA"], rows),
    )


def _raid_overall_rank_sync():
    from game.raid import alliance_raid_ranking, weekly_raid_share

    rows = alliance_raid_ranking(limit=10)
    return rows, {r["rank"]: weekly_raid_share(r["rank"]) for r in rows}


async def raid_overall_rank_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«🐲 رتبه‌بندی کلی رید» — alliances ranked by raid level (same board as the social
    panel), shown inline in the group."""
    query = update.callback_query
    rows, reward_by_rank = await run_db(_raid_overall_rank_sync)
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [
        "🐲 <b>رتبه‌بندی کلی رید اتحادها</b>",
        _RULE,
        "<i>بر اساس لِوِل رید اتحاد. آخر هفته 15 ریدر برتر سه اتحاد اول، هر نفر این پاداش رو می‌گیره.</i>",
        _RULE,
    ]
    if not rows:
        lines.append("<i>هنوز هیچ اتحادی رید نکرده.</i>")
    for r in rows:
        rank, name = r["rank"], r["alliance"].name
        reward = reward_by_rank.get(rank) if rank <= RAID_WEEKLY_TOP_ALLIANCES else None
        rw_lines = f"\n{get_emoji('gift')} پاداش: <code>{reward['diamonds']}</code> {get_emoji('diamond')} + <code>{reward['coins']:,}</code> {get_emoji('coin')}" if reward else ""
        badge = medals.get(rank, f"{rank}.")
        lines.append(
            f"{badge} <b>{name}</b>\n"
            f"🐉 لِوِل رید: <code>{r['raid_level']}</code>\n"
            f"👥 اعضا: <code>{r['member_count']}</code> نفر"
            f"{rw_lines}"
        )
    kb = InlineKeyboardMarkup([[btn("بروزرسانی", emoji_key="btn_recheck", style=NAV, callback_data="raidrankall")]])
    await query.answer()
    await safe_edit_message_text(query, "\n\n".join(lines[:2]) + "\n" + "\n\n".join(lines[2:]), parse_mode="HTML", reply_markup=kb)


def _raid_lb_for_user_sync(tg_user):
    from game.raid import damage_leaderboard

    user, _ = get_or_create_user(tg_user)
    if user.alliance_id is None:
        return None
    return damage_leaderboard(user.alliance_id)


async def raid_leaderboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The «📊 جدول اتک به رید» button: current damage standings for the tapping user's
    ALLIANCE boss, with each attacker's projected reward share."""
    query = update.callback_query
    lb = await run_db(_raid_lb_for_user_sync, update.effective_user)
    if lb is None:
        await query.answer("الان باس رید فعالی برای اتحادت نیست (یا عضو اتحاد نیستی).", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, _raid_leaderboard_text(lb), parse_mode="HTML", reply_markup=_raid_lb_keyboard())


def _raid_lb_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        btn("بروزرسانی", emoji_key="btn_recheck", style=NAV, callback_data="raidlb"),
        btn("رتبه رید", emoji_key="btn_raid_rank", style=NAV, callback_data="raidrankall"),
    ]])


# ── PvP: reply-to-attack another player ───────────────────────────────────────

# (attacker id, target id) → (defender creature id, its shown name): the defender the last «اتک»
# card showed, so a re-pick (after «تعویض موجود», or at the fight) can say it changed. A restart
# forgets it — the card is just re-picked silently then.
_SHOWN_DEFENDER: dict[tuple[int, int], tuple[int, str]] = {}


def _defender_note(attacker_id: int, target_id: int, t_creature, remember: bool = True) -> str:
    """The «مدافع حریف عوض شد» note when the defender differs from the one last shown."""
    from game.defense import swap_note

    key = (attacker_id, target_id)
    shown = _SHOWN_DEFENDER.get(key)
    if remember:
        _SHOWN_DEFENDER[key] = (t_creature.id, creature_name(t_creature))
        while len(_SHOWN_DEFENDER) > 5000:
            _SHOWN_DEFENDER.pop(next(iter(_SHOWN_DEFENDER)))
    else:
        _SHOWN_DEFENDER.pop(key, None)
    if shown and shown[0] != t_creature.id:
        return swap_note(shown[1], creature_name(t_creature), t_creature.element)
    return ""


def _group_defender(target, a_creature):
    """Who defends in a group «اتک». A sandbagged defense team is ignored and the fight
    uses one of the account's two strongest, without pulling them off a mine or a mission."""
    from game.defense import group_fight_defender

    creature = group_fight_defender(
        target, a_creature, _creature_power(a_creature) if a_creature else None,
    )
    return creature or get_active_creature(target)


def _group_attack_power(attacker, a_creature) -> int:
    """The attacker's power as the «اتک» card shows it — with an armed «سرم جنگاور»."""
    from game import serums

    return round(_creature_power(a_creature) * serums.peek(attacker, "warrior"))


def _warrior_moment(attacker):
    """The «سرم جنگاور» toggle state for the «اتک» card (None: nothing to offer)."""
    from game import serums

    return serums.moment(attacker, "warrior")


# «اتک» on one player: at most this many a day per attacker (owner, 2026-11-13). Group
# loot is 10% of the target's gold with no cap, so an alliance mate "attacked" over and
# over moved 34.8M gold in 4 days — around the daily gold-transfer cap. Counted across
# ALL groups (the day is the game's day), and checked again under the row lock.
PVP_DAILY_PER_TARGET = 3


def _pvp_today_count(attacker_id: int, target_id: int) -> int:
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return DuelLog.objects.filter(challenger_id=attacker_id, opponent_id=target_id, created_at__gte=start).count()


def _check_pvp_daily(attacker_id: int, target_id: int) -> None:
    if _pvp_today_count(attacker_id, target_id) >= PVP_DAILY_PER_TARGET:
        raise GameError(f"🛑 امروز <b>{PVP_DAILY_PER_TARGET}</b> بار به این بازیکن اتک زدی — "
                        f"به هر نفر روزی فقط {PVP_DAILY_PER_TARGET} بار می‌شه. فردا دوباره!")


def _fmt_pvp_wait(seconds: int) -> str:
    m, s = divmod(max(0, int(seconds)), 60)
    if m and s:
        return f"{m} دقیقه و {s} ثانیه"
    if m:
        return f"{m} دقیقه"
    return f"{s} ثانیه"


def _pvp_cooldown_left(attacker_id: int) -> int:
    """Seconds until this attacker may start another group PvP «اتک» (0 = ready)."""
    from bio_lab.models import AttackLog

    last = (
        AttackLog.objects.filter(attacker_id=attacker_id, from_group=True)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if last is None:
        return 0
    elapsed = int((timezone.now() - last).total_seconds())
    return max(0, constants.GROUP_PVP_COOLDOWN_SECONDS - elapsed)


def _pvp_tired_text(seconds_left: int) -> str:
    wait = _fmt_pvp_wait(seconds_left)
    return (
        "😮‍💨 <b>هیولات هنوز خسته‌ست!</b>\n"
        f"{_RULE}\n"
        "تازه از یه نبرد گروهی برگشته و هنوز نفس نگرفته.\n"
        "تا وقتی استراحتش تموم نشه نمی‌تونی دوباره به کسی توی گروه حمله کنی.\n\n"
        f"⏳ زمان تا اتک بعدی: <b>{wait}</b>\n\n"
        "<blockquote>"
        "هر ۵ دقیقه فقط یه اتک گروهی به بازیکن‌ها.\n"
        "اتک به باس رید جداست و این محدودیت روش اعمال نمی‌شه."
        "</blockquote>"
    )


def _pvp_tired_keyboard(attacker_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        btn("تف‌بازی", emoji_key="btn_spit", style=BATTLE, callback_data=f"gatk_spit:{attacker_id}"),
    ]])


def _check_pvp_cooldown(attacker_id: int) -> None:
    left = _pvp_cooldown_left(attacker_id)
    if left > 0:
        raise GameError(_pvp_tired_text(left))


def _pvp_preview_sync(attacker_tg, target_tg):
    """Read-only power comparison before a reply-attack is confirmed."""
    if target_tg.id == attacker_tg.id or target_tg.is_bot:
        raise GameError("🙅 نمی‌تونی به خودت یا به یه بات حمله کنی!")
    attacker, _ = get_or_create_user(attacker_tg)
    target = User.objects.filter(id=target_tg.id).first()
    if target is None:
        raise GameError("این بازیکن هنوز بازی رو شروع نکرده — نمی‌شه بهش حمله کرد.")
    _check_pvp_daily(attacker.id, target.id)
    _check_pvp_cooldown(attacker.id)
    a_creature = ensure_attack_fighter(attacker)   # only the attack team's strongest two (game/defense.py)
    t_creature = _group_defender(target, a_creature) if a_creature else None
    if a_creature is None:
        raise GameError(constants.NO_KAIJU)
    if t_creature is None:
        raise GameError("این بازیکن موجود فعالی نداره.")
    from game.arena import group_shield_remaining_seconds
    from game.energy import get_max_energy, sync_energy

    _SHOWN_DEFENDER.pop((attacker.id, target.id), None)   # a new card: its first look, no «عوض شد»
    _defender_note(attacker.id, target.id, t_creature)
    group_card.warm(t_creature, a_creature)
    return (
        lab_mention(attacker), _group_attack_power(attacker, a_creature), a_creature.element,
        lab_mention(target), _creature_power(t_creature), t_creature.element,
        group_shield_remaining_seconds(target),
        a_creature.name, t_creature.name, sync_energy(attacker),
        group_shield_remaining_seconds(attacker),
        get_max_energy(attacker),
        _warrior_moment(attacker),
    )


def _fmt_shield_hm(seconds: int) -> str:
    hours, rem = divmod(max(0, int(seconds)), 3600)
    minutes = rem // 60
    if hours and minutes:
        return f"{hours} ساعت و {minutes} دقیقه"
    if hours:
        return f"{hours} ساعت"
    return f"{minutes} دقیقه"


def _pvp_prompt_render(attacker_id, target_id, a_name, a_power, a_elem, t_name, t_power, t_elem,
                       t_shield_secs=0, a_cname="—", t_cname="—", a_energy=0, a_shield_secs=0,
                       a_max_energy=constants.MAX_ENERGY, serum=None, defense_note=""):
    from bot.handlers.private import element_advantage_line

    # target is group-shielded → say it LOUDLY at the very top so the attacker
    # doesn't waste a tap, and drop the attack button (the attack would be blocked).
    if t_shield_secs and t_shield_secs > 0:
        text = "\n".join([
            f"{constants.GROUP_SHIELD_EMOJI} <b>حمله ممکن نیست — حریف {constants.GROUP_SHIELD_LABEL} دارد</b>",
            _RULE,
            f"👤 حریف: <b>{t_name}</b>",
            f"⏳ {constants.GROUP_SHIELD_LABEL}: <code>{_fmt_shield_hm(t_shield_secs)}</code> باقی‌مانده",
            f"💪 قدرت شما: <code>{a_power:,}</code>",
            f"💀 قدرت حریف: <code>{t_power:,}</code>",
        ])
        keyboard = InlineKeyboardMarkup([
            [details_btn(f"gatk_opp:{attacker_id}:{target_id}")],
            [btn("انصراف", emoji_key="btn_cancel", style=DANGER, callback_data=f"gatk_cancel:{attacker_id}")],
        ])
        return text, keyboard

    adv = element_advantage_line(a_elem, t_elem)
    a_tag = f" · {constants.element_label(a_elem)}" if a_elem else ""
    t_tag = f" · {constants.element_label(t_elem)}" if t_elem else ""

    # same order as the hunt/arena cards: you → opponent → element → cost
    lines = [
        "⚔️ <b>پیش‌نمایش نبرد تن‌به‌تن</b>",
        _RULE,
        *([defense_note, ""] if defense_note else []),
        f"🦅 موجود شما: <b>{a_cname}</b>{a_tag}",
        f"💪 قدرت شما: <code>{a_power:,}</code>",
        f"👤 حریف: <b>{t_name}</b>",
        f"{get_emoji('opponent_creature', '👹')} موجود حریف: <b>{t_cname}</b>{t_tag}",
        f"💀 قدرت حریف: <code>{t_power:,}</code>",
    ]
    if adv:
        lines.append(adv)
    from bot.handlers.serums import moment_btn, moment_lines

    if serum:
        lines += [""] + moment_lines(serum)
    lines += [
        _RULE,
        f"{get_emoji('energy')} هزینه حمله: <code>{constants.RAID_ATTACK_ENERGY_COST}</code> انرژی "
        f"(داری <code>{a_energy}</code>/<code>{a_max_energy}</code>)",
    ]
    # attack → swap / details → cancel (the exit is always the last row, alone)
    sbtn = moment_btn(serum, f"gsrm:{attacker_id}:{target_id}")
    keyboard = InlineKeyboardMarkup([
        [btn("حمله", emoji_key="btn_attack", style=CONFIRM,
             callback_data=f"gatk:{attacker_id}:{target_id}")],
        *([[sbtn]] if sbtn else []),
        [btn("تعویض موجود", emoji_key="btn_recheck", style=NAV, callback_data=f"gatk_swap:{attacker_id}:{target_id}"),
         details_btn(f"gatk_opp:{attacker_id}:{target_id}")],
        [btn("انصراف", emoji_key="btn_cancel", style=DANGER,
             callback_data=f"gatk_cancel:{attacker_id}")],
    ])
    return "\n".join(lines), keyboard


async def _live_left(bot, chat_id: int, user_id: int) -> bool | None:
    """Is `user_id` out of the group right now? (None = Telegram didn't say.)"""
    try:
        m = await bot.get_chat_member(chat_id, user_id)
    except TelegramError:
        return None
    if m.status in ("left", "kicked"):
        return True
    if m.status == "restricted":
        return not getattr(m, "is_member", True)
    return False


def _left_gate_sync(chat, target_id: int, live_left):
    """→ (left_at, name, never). `never`: not in the group now AND no record of ever being in it —
    such a player can't be attacked here by any way (a reply, @username or a numeric id). A
    confirmed member gets their membership recorded, so the fight's own check finds it."""
    from bio_lab.models import GroupMembership
    from game import group_presence

    target = User.objects.filter(id=target_id).first()
    name = lab_mention(target) if target else None
    if live_left is False and target is not None:
        GroupMembership.objects.get_or_create(group=get_or_create_group(chat), user=target)
    elif not GroupMembership.objects.filter(group_id=chat.id, user_id=target_id).exists():
        return None, name, True   # never seen in this group: don't start a «just left» clock for them
    left_at = group_presence.observe(chat.id, chat.title, target_id, live_left)
    return left_at, name, False


_VIA_LINE = {
    "reply": "🎯 روش: ریپلای روی پیامش",
    "username": "🎯 روش: «اتک @{handle}»",
    "id": "🎯 روش: «اتک {handle}» (آیدی عددی)",
}


def _never_member_text(name: str, via: str = "reply", handle: str | None = None) -> str:
    """«this player isn't (and never was) in this group» — same rule for all three ways."""
    return "\n".join([
        "🚫 <b>این بازیکن عضو این گروه نیست</b>",
        _RULE,
        f"👤 بازیکن: <b>{name}</b>",
        _VIA_LINE.get(via, _VIA_LINE["reply"]).format(handle=html.escape(handle or "")),
        _RULE,
        "⛔️ فقط به بازیکن‌های <b>همین گروه</b> می‌شه اتک داد (یا کسی که کمتر از ۲۴ ساعته رفته) — "
        "به کسی که عضو این گروه نبوده با <b>هیچ روشی</b> نمی‌شه حمله کرد.",
        "<i>💡 اگه عضو گروه بشه، می‌تونی بهش حمله کنی.</i>",
    ])


def _left_block_text(name: str, left_at, via: str = "reply", handle: str | None = None) -> str:
    """«this player left the group» — the same rule for a reply, an @username and a numeric id."""
    from game import group_presence

    return "\n".join([
        "🚪 <b>این بازیکن دیگه عضو گروه نیست</b>",
        _RULE,
        f"👤 بازیکن: <b>{name}</b>",
        _VIA_LINE.get(via, _VIA_LINE["reply"]).format(handle=html.escape(handle or "")),
        f"🕰 خروج از گروه: <code>{group_presence.ago_text(left_at)}</code> پیش",
        _RULE,
        f"⛔️ به کسی که بیش از <b>{group_presence.LEFT_GRACE_HOURS} ساعت</b> از گروه رفته، توی این گروه "
        "<b>با هیچ روشی</b> نمی‌شه اتک داد — نه با ریپلای، نه با @آیدی، نه با آیدی عددی.",
        "<i>💡 اگه دوباره به گروه برگرده، باز هم می‌تونی بهش حمله کنی.</i>",
    ])


def _attack_target_of(message, bot) -> tuple[int | None, str | None] | None:
    """«اتک @username» / «اتک 123456789» / «@username اتک» / «123456789 اتک» (and a text-mention)
    → (user id, None) / (None, username); None when the message isn't an aimed «اتک»."""
    from bot.handlers.group_panels import aim_of
    from game import keywords

    return aim_of(message, bot, lambda tok: keywords.normalize(tok) == "اتک")


def _attack_target_sync(target_id, username):
    q = User.objects.filter(id=target_id) if target_id is not None else User.objects.filter(username__iexact=username)
    u = q.order_by("-id").first()
    if u is None:
        return None
    return u.id, (u.first_name or u.username or "بازیکن")


async def attack_by_handle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """«اتک @آیدی» / «اتک آیدی‌عددی»: the reply-attack aimed by id. The «left the group» rule is
    the same for all three ways (owner's call, 2026-11-06): someone who left this group more
    than LEFT_GRACE_HOURS ago can't be attacked here — by reply, @username or numeric id."""
    message = update.effective_message
    aim = _attack_target_of(message, context.bot)
    if aim is None:
        return False
    target_id, username = aim
    found = await run_db(_attack_target_sync, target_id, username)
    if found is None:
        who = f"@{html.escape(username)}" if username else f"<code>{target_id}</code>"
        await message.reply_text(f"🔍 بازیکن {who} توی بازی پیدا نشد.", parse_mode="HTML")
        return True
    tid, name = found
    if tid == update.effective_user.id:
        await message.reply_text("🙅 نمی‌تونی به خودت حمله کنی!")
        return True
    await _pvp_attack_prompt(update, context, types.SimpleNamespace(id=tid, is_bot=False, full_name=name),
                             via=("username" if username else "id"), handle=(username or str(tid)))
    return True


async def _pvp_attack_prompt(update, context, target_tg, via: str = "reply", handle: str | None = None) -> None:
    from game import group_presence

    chat = update.effective_chat
    left_at = None

    # flat 5-minute rest after any group PvP «اتک» — show the tired card with a spit shortcut
    tired_left = await run_db(_pvp_cooldown_left, update.effective_user.id)
    if tired_left > 0:
        await update.message.reply_text(
            _pvp_tired_text(tired_left),
            parse_mode="HTML",
            reply_markup=_pvp_tired_keyboard(update.effective_user.id),
        )
        return

    async def preview():
        try:
            return await run_db(_pvp_preview_sync, update.effective_user, target_tg), None
        except GameError as exc:
            return None, exc

    # speed: the getChatMember call and the preview's DB work used to run one after the
    # other (then the gate, then the reply) — now the first two overlap. The gate still
    # wins over a preview error, as before.
    if not target_tg.is_bot and target_tg.id != update.effective_user.id:
        live, (data, error) = await asyncio.gather(_live_left(context.bot, chat.id, target_tg.id), preview())
        left_at, t_name, never = await run_db(_left_gate_sync, chat, target_tg.id, live)
        if never:
            await update.message.reply_text(
                _never_member_text(t_name or html.escape(target_tg.full_name), via, handle), parse_mode="HTML")
            return
        if group_presence.is_gone(left_at):
            await update.message.reply_text(
                _left_block_text(t_name or html.escape(target_tg.full_name), left_at, via, handle), parse_mode="HTML")
            return
    else:
        data, error = await preview()
    if error is not None:
        await update.message.reply_text(alert_text(error, 3500))
        return
    text, keyboard = _pvp_prompt_render(update.effective_user.id, target_tg.id, *data)
    if left_at is not None:  # left, but still inside the grace window
        text += (f"\n\n🚪 <i>این بازیکن <code>{group_presence.ago_text(left_at)}</code> پیش از گروه رفته؛ "
                 f"فقط <code>{group_presence.grace_left_text(left_at)}</code> دیگه می‌شه بهش اتک داد.</i>")
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)
    # remember the user's own «اتک» message so a later «لغو» can delete it too (the
    # bot's prompt is cleaned up already; the user's command line was left behind)
    context.user_data["pvp_prompt_user_msg"] = (update.effective_chat.id, update.message.message_id)


def _pvp_preview_by_ids_sync(attacker_id, target_id):
    """Same as _pvp_preview_sync but keyed by DB ids — for the «بازگشت» from the
    opponent-details view, where we only have the ids in the callback data."""
    attacker = User.objects.filter(id=attacker_id).first()
    target = User.objects.filter(id=target_id).first()
    if attacker is None or target is None:
        raise GameError("یکی از طرف‌ها دیگه پیدا نشد.")
    a_creature = ensure_attack_fighter(attacker)
    t_creature = _group_defender(target, a_creature) if a_creature else None
    if a_creature is None or t_creature is None:
        raise GameError("یکی از دو طرف موجود فعال نداره.")
    from game.arena import group_shield_remaining_seconds
    from game.energy import get_max_energy, sync_energy

    group_card.warm(t_creature, a_creature)
    return (
        lab_mention(attacker), _group_attack_power(attacker, a_creature), a_creature.element,
        lab_mention(target), _creature_power(t_creature), t_creature.element,
        group_shield_remaining_seconds(target),
        a_creature.name, t_creature.name, sync_energy(attacker),
        group_shield_remaining_seconds(attacker),
        get_max_energy(attacker),
        _warrior_moment(attacker),
        _defender_note(attacker.id, target.id, t_creature),
    )


def _gatk_opp_details_sync(target_id, attacker_id=None):
    from bio_lab.repository import lab_display
    from bot.handlers.arena import _opponent_details_sync

    target = User.objects.filter(id=target_id).first()
    if target is None:
        raise GameError("این بازیکن دیگه پیدا نشد.")
    attacker = User.objects.filter(id=attacker_id).first() if attacker_id else None
    creature = _group_defender(target, get_active_creature(attacker) if attacker else None)
    power = _creature_power(creature) if creature is not None else 0
    element = creature.element if creature is not None else None
    pending = {"is_fake": False, "user_id": target_id, "label": lab_display(target),
               "power": power, "element": element}
    return _opponent_details_sync(pending)


async def gatk_opp_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«🔍 جزییات حریف» under a group attack prompt — attacker-only, full readout."""
    query = update.callback_query
    _, attacker_id, target_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        d = await run_db(_gatk_opp_details_sync, int(target_id), int(attacker_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    from bot.handlers.arena import opponent_details_text

    await query.answer()
    keyboard = InlineKeyboardMarkup([[btn("بازگشت", emoji_key="btn_back", style=NAV, callback_data=f"gatk_back:{attacker_id}:{target_id}")]])
    await safe_edit_message_text(query, opponent_details_text(d), parse_mode="HTML", reply_markup=keyboard)


async def gatk_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«↩️ بازگشت» from opponent details back to the attack prompt — attacker-only."""
    query = update.callback_query
    _, attacker_id, target_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        data = await run_db(_pvp_preview_by_ids_sync, int(attacker_id), int(target_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    text, keyboard = _pvp_prompt_render(int(attacker_id), int(target_id), *data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _gatk_serum_sync(attacker_id, target_id):
    from game import serums

    attacker = User.objects.filter(id=attacker_id).first()
    if attacker is None:
        raise GameError("یکی از طرف‌ها دیگه پیدا نشد.")
    m = serums.toggle(attacker, "warrior")
    return m, _pvp_preview_by_ids_sync(attacker_id, target_id)


async def gatk_serum_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«استفاده از سرم جنگاور» under a group attack prompt — attacker-only."""
    from bot.handlers.serums import moment_toast

    query = update.callback_query
    _, attacker_id, target_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        m, data = await run_db(_gatk_serum_sync, int(attacker_id), int(target_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer(moment_toast(m, "warrior"))
    text, keyboard = _pvp_prompt_render(int(attacker_id), int(target_id), *data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


def _gatk_team_choices_sync(attacker_id):
    from game.defense import attack_team
    from game.workers import creature_status

    attacker = User.objects.filter(id=attacker_id).first()
    if attacker is None:
        raise GameError("پیدا نشدی.")
    out = []
    team = attack_team(attacker)   # the team's two strongest — the ones allowed to fight
    powers = creature_powers(team)
    for c in team:
        busy = (not c.is_active) and creature_status(attacker, c) is not None
        out.append((c.id, c.name, c.element, powers[c.id], c.is_active, busy))
    return out


async def gatk_swap_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Attacker picks a different team creature to hit THIS same target with."""
    query = update.callback_query
    _, attacker_id, target_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        choices = await run_db(_gatk_team_choices_sync, int(attacker_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    rows = []
    for cid, name, element, power, is_active, busy in choices:
        tag = "🟢 " if is_active else ("⛔ " if busy else "")
        note = " (مشغول)" if busy else ""
        elem_lbl = constants.ELEMENT_LABELS.get(element, "")
        rows.append([btn(f"{tag}{name} ({elem_lbl})",
                         style=CONFIRM, callback_data=f"gatk_swap_pick:{attacker_id}:{target_id}:{cid}")])
    rows.append([btn("بازگشت", emoji_key="btn_back", style=NAV, callback_data=f"gatk_swap_pick:{attacker_id}:{target_id}:0")])
    await safe_edit_message_text(
        query,
        "🔄 <b>کدوم موجود با این حریف بجنگه؟</b>\n<blockquote>حریف عوض نمی‌شه؛ فقط موجودِ خودت. "
        "عنصری رو انتخاب کن که برتری بگیره: برتری عنصری یعنی +20% قدرت.</blockquote>",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
    )


def _gatk_swap_pick_sync(attacker_id, target_id, creature_id):
    from game.creature import set_active_creature

    attacker = User.objects.filter(id=attacker_id).first()
    if attacker is None:
        raise GameError("پیدا نشدی.")
    if creature_id:
        check_attack_pick(attacker, creature_id)    # only the attack team's strongest two
        set_active_creature(attacker, creature_id)  # may raise if the creature is busy
    return _pvp_preview_by_ids_sync(attacker_id, target_id)


async def gatk_swap_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, attacker_id, target_id, cid = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    try:
        data = await run_db(_gatk_swap_pick_sync, int(attacker_id), int(target_id), int(cid))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("موجودت عوض شد." if int(cid) else "")
    text, keyboard = _pvp_prompt_render(int(attacker_id), int(target_id), *data)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=keyboard)


@transaction.atomic
def _pvp_attack_sync(chat, attacker_tg, target_id):
    group = get_or_create_group(chat)
    attacker, _ = get_or_create_user(attacker_tg)
    touch_membership(group, attacker)
    # both rows are locked in a stable id order — A attacking B while B attacks A used
    # to take them in opposite orders and deadlock (Postgres then aborts one handler)
    list(User.objects.select_for_update().filter(id__in=[attacker.id, target_id]).order_by("id"))
    attacker = User.objects.select_for_update().get(id=attacker.id)
    # LOCK the target's row and re-check the group shield UNDER the lock, so two
    # attackers hitting the same person at once serialise — the first applies the 4h
    # group shield and the second bounces (was raceable: both read shield=None).
    target = User.objects.select_for_update().filter(id=target_id).first()
    if target is None:
        raise GameError("این بازیکن دیگه پیدا نشد.")
    _check_pvp_daily(attacker.id, target.id)   # under the attacker's row lock: no double-tap race
    _check_pvp_cooldown(attacker.id)
    from game import group_presence

    from bio_lab.models import GroupMembership

    if not GroupMembership.objects.filter(group=group, user=target).exists():
        raise GameError("🚫 این بازیکن عضو این گروه نیست — فقط به بازیکن‌های همین گروه می‌شه اتک داد.")
    left_at = group_presence.observe(group.id, group.title, target.id, None)
    if group_presence.is_gone(left_at):
        raise GameError(f"🚪 این بازیکن {group_presence.ago_text(left_at)} پیش از این گروه رفته؛ "
                        f"به کسی که بیش از {group_presence.LEFT_GRACE_HOURS} ساعت از گروه رفته نمی‌شه اتک داد.")
    a_creature = ensure_attack_fighter(attacker)   # the swap list's cap can't be walked round via the collection
    t_creature = _group_defender(target, a_creature) if a_creature else None   # «تیم دفاع» defends here too
    if a_creature is None or t_creature is None:
        raise GameError("یکی از دو طرف موجود فعال نداره.")
    defense_note = _defender_note(attacker.id, target.id, t_creature, remember=False)

    from game.arena import group_shield_remaining_seconds, is_group_shielded

    if is_group_shielded(target):
        secs = group_shield_remaining_seconds(target)
        raise GameError(
            f"این بازیکن الان {constants.GROUP_SHIELD_LABEL} داره "
            f"({secs // 3600} ساعت و {(secs % 3600) // 60} دقیقه دیگه می‌پره)."
        )

    spend_energy(attacker, constants.RAID_ATTACK_ENERGY_COST, "حمله")

    from game import serums

    warrior = serums.take(attacker, "warrior")   # «سرم جنگاور», spent by this attack
    a_power = round(_creature_power(a_creature) * warrior)
    from bot.group_card import fighter_key
    art_keys = (fighter_key(t_creature), fighter_key(a_creature))
    defender_power = _creature_power(t_creature)
    battle = resolve_battle(a_creature, t_creature, power_a=a_power if warrior > 1 else None)
    winner_creature = battle["winner"]
    log_text, detail_log = battle["compact"], battle["detail"]
    attacker_won = winner_creature.id == a_creature.id
    winner_user = attacker if attacker_won else target
    winner_creature_obj = a_creature if attacker_won else t_creature
    loser_creature_obj = t_creature if attacker_won else a_creature

    # The group «اتک» is CUP-NEUTRAL: it never changes anyone's cup — only gold moves.
    delta = 0
    defender_cup_change = 0

    # Only the ATTACKER loots, and only on a WIN: they take 10% of the target's gold
    # (+ a little دی‌ان‌ای). A LOSING attacker loses nothing at all — the defender never
    # loots the attacker.
    # launching an attack burns 8h off the ATTACKER's own group shield (if they have
    # one) — same rule as the arena. The «حمله» button IS the confirmation.
    from game.arena import is_group_shielded, spend_group_shield_on_attack

    attacker_fields = ["energy", "energy_updated_at"]
    if is_group_shielded(attacker):
        spend_group_shield_on_attack(attacker)
        attacker_fields.append("group_shield_until")
    elif attacker.group_shield_until is not None:
        attacker.group_shield_until = None
        attacker_fields.append("group_shield_until")

    loot = 0
    dna_win = 0
    target_fields = []
    if attacker_won:
        from game.bank import apply_group_loot, lootable_gold

        from game.buildings import main_hall_level

        gold_cap, dna_cap = constants.group_attack_loot_caps(main_hall_level(attacker))
        loot = min(lootable_gold(target) // 10, gold_cap)
        dna_win = min(max(0, target.dna_fragments // 10), dna_cap)

        apply_group_loot(target, loot)
        target.dna_fragments -= dna_win
        target_fields = ["coins", "dna_fragments"]

        attacker.coins += loot
        attacker.dna_fragments += dna_win
        attacker_fields += ["coins", "dna_fragments"]

        from game.ledger import record_gain
        record_gain(attacker, "duel", coins=loot, dna=dna_win)

    winner_levels = add_xp(winner_creature_obj, constants.DUEL_WIN_XP)
    add_xp(loser_creature_obj, constants.DUEL_LOSE_XP)
    attacker.save(update_fields=attacker_fields)
    if target_fields:
        target.save(update_fields=target_fields)
    winner_creature_obj.save()
    loser_creature_obj.save()

    record_action(attacker, "duel_win" if attacker_won else "duel_loss")
    completed_missions = check_missions(winner_user, "duel_win") if attacker_won else []
    speedup_won = maybe_award_speedup_card(winner_user) if attacker_won else None
    if attacker_won:   # «لیگ گروه‌ها» / «جنگ گروه‌ها» points (game/group_war.py)
        from game import group_war

        group_war.on_pvp_win(group.id)

    DuelLog.objects.create(
        group_id=group.id, challenger_id=attacker.id, opponent_id=target.id,
        winner_id=winner_user.id, wager_gold=loot, log_text=log_text,
    )
    # log it as a real attack too, so the target gets a report (from_group: no arena revenge
    # for it). A group shield only follows a lost defense.
    from bio_lab.models import AttackLog
    from bio_lab.repository import lab_display
    from game.arena import apply_group_shield

    log = AttackLog.objects.create(
        attacker=attacker,
        attacker_label=lab_display(attacker),
        attacker_power=a_power,
        defender=target,
        defender_label=lab_display(target),
        is_fake_defender=False,
        attacker_won=attacker_won,
        loot_gold=loot,
        loot_dna=dna_win,
        cup_delta=delta,
        defender_notified=True,  # DM'd instantly from the callback below
        from_group=True,
    )
    if attacker_won:
        apply_group_shield(target)
    return {
        "log_text": log_text,
        "defense_note": defense_note,   # the defender changed since the card (_defender_note)
        "detail_log": detail_log,
        "group_art": (*art_keys, attacker_won, {
            "players": (
                (target.lab_name, target.alliance.name if target.alliance_id else None, defender_power),
                (attacker.lab_name, attacker.alliance.name if attacker.alliance_id else None, a_power),
            ),
            "gold": loot, "dna": dna_win,
        }),
        "battle_a": battle["a"],
        "battle_b": battle["b"],
        "battle_rounds": battle["rounds"],
        "battle_mult": battle["mult"],
        "battle_winner_name": battle["winner_name"],
        "attacker_won": attacker_won,
        "winner_name": lab_mention(winner_user),
        "target_name": lab_mention(target),
        "target_alliance": target.alliance.name if target.alliance_id else None,
        "attacker_cup_change": delta,  # attacker's own swing (+ if won, − if lost)
        "defender_cup_change": defender_cup_change,
        "attacker_new_cup": attacker.cup,
        "new_coins": attacker.coins,
        "new_dna": attacker.dna_fragments,
        "loot": loot,
        "dna": dna_win,
        "winner_level_up": bool(winner_levels),
        "winner_creature": winner_creature_obj.name,
        "winner_new_level": winner_creature_obj.level,
        "energy_left": attacker.energy,
        "missions": completed_missions,
        "speedup": speedup_won,
        "defense": {
            "defender_id": target.id,
            "notifications_on": target.notifications_on and "attacks" not in (target.notify_off or "").split(","),
            "log_id": log.id,
            "attacker_id": attacker.id,
            "attacker_name": lab_display(attacker),
            "attacker_alliance": attacker.alliance.name if attacker.alliance_id else None,
            "attacker_power": a_power,
            "attacker_won": attacker_won,
            "loot": loot,
            "loot_dna": dna_win,
            "attacker_cup": attacker.cup,
            "defender_cup": target.cup,
            "cup_change": defender_cup_change,
            "group_title": chat.title or "",
            "group_link": f"https://t.me/{chat.username}" if getattr(chat, "username", None) else None,
        },
    }


def _attacker_group_shield_sync(tg_user):
    from game.arena import group_shield_remaining_seconds

    user, _ = get_or_create_user(tg_user)
    return group_shield_remaining_seconds(user)


def _pvp_attack_unless_shielded_sync(chat, tg_user, target_id):
    """→ ("shield", seconds) when the attacker still has a group shield (they confirm first),
    else ("done", the fight's result) — one DB trip for the «حمله» tap instead of two."""
    secs = _attacker_group_shield_sync(tg_user)
    if secs and secs > 0:
        return "shield", secs
    return "done", _pvp_attack_sync(chat, tg_user, target_id)


async def gatk_spit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«تف‌بازی» under the tired card — starts an open group invite (same as typing تف‌بازی)."""
    query = update.callback_query
    owner_id = int(query.data.split(":")[1])
    if update.effective_user.id != owner_id:
        await query.answer("این دکمه مال تو نیست 🙂", show_alert=True)
        return
    from bot.handlers.spit import _invite_sync

    try:
        _match_id, _rev, (text, markup) = await run_db(
            _invite_sync, update.effective_user, update.effective_chat.id, None, "",
        )
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=markup)


async def pvp_attack_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, attacker_id, target_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این حمله مال تو نیست — خودت روی پیام حریف «اتک» بفرست.", show_alert=True)
        return
    # If the attacker still has a group shield, attacking burns hours off it — take an
    # explicit تایید/لغو first (only when shielded; otherwise attack straight away).
    try:
        kind, payload = await run_db(_pvp_attack_unless_shielded_sync, update.effective_chat,
                                     update.effective_user, int(target_id))
    except (RaidError, GameError) as exc:
        msg = str(exc)
        if "هیولات هنوز خسته‌ست" in msg:
            await query.answer()
            await safe_edit_message_text(
                query, msg, parse_mode="HTML",
                reply_markup=_pvp_tired_keyboard(int(attacker_id)),
            )
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    if kind == "shield":
        shield_secs = payload
        await query.answer()
        await safe_edit_message_text(
            query,
            f"{constants.GROUP_SHIELD_EMOJI} <b>توجه: {constants.GROUP_SHIELD_LABEL} فعال است</b>\n"
            f"{_RULE}\n"
            f"<blockquote>"
            f"مدت باقی‌ماندهٔ {constants.GROUP_SHIELD_LABEL}: <code>{_fmt_shield_hm(shield_secs)}</code>\n"
            f"با این حمله <code>{constants.GROUP_SHIELD_ATTACK_COST_HOURS}</code> ساعت از "
            f"<b>{constants.GROUP_SHIELD_LABEL}</b> کسر می‌شود "
            f"(به {constants.ARENA_SHIELD_LABEL} کاری ندارد)."
            f"</blockquote>\n\n"
            "آیا مایل به ادامه حمله هستید؟",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [
                    btn("تأیید و حمله", emoji_key="btn_attack", style=CONFIRM, callback_data=f"gatkc:{attacker_id}:{target_id}"),
                    btn("لغو", emoji_key="btn_cancel", style=DANGER, callback_data=f"gatk_cancel:{attacker_id}"),
                ]
            ]),
        )
        return
    await _pvp_attack_show(update, context, query, payload)


async def pvp_attack_confirmed_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«✅ تأیید و حمله» after the shield warning — run the attack for real."""
    query = update.callback_query
    _, attacker_id, target_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer("این حمله مال تو نیست.", show_alert=True)
        return
    await _pvp_attack_execute(update, context, query, int(attacker_id), int(target_id))


async def _pvp_attack_execute(update, context, query, attacker_id: int, target_id: int) -> None:
    try:
        result = await run_db(_pvp_attack_sync, update.effective_chat, update.effective_user, int(target_id))
    except (RaidError, GameError) as exc:
        msg = str(exc)
        if "هیولات هنوز خسته‌ست" in msg:
            await query.answer()
            await safe_edit_message_text(
                query, msg, parse_mode="HTML",
                reply_markup=_pvp_tired_keyboard(attacker_id),
            )
            return
        await query.answer(alert_text(exc), show_alert=True)
        return
    await _pvp_attack_show(update, context, query, result)


async def _send_defense_report_quietly(context, defense) -> None:
    from bot.handlers.notify import send_defense_report_now

    try:
        await send_defense_report_now(context, defense, group=True)
    except Exception:  # noqa: BLE001 — the defender's DM must never break the attacker's fight
        import logging

        logging.getLogger(__name__).exception("group defense report failed")


async def _pvp_attack_show(update, context, query, result) -> None:
    # the spinner stops and the result lands first; the defender's «you were attacked» DM
    # (a DB read + a send to another chat) used to run BEFORE both — now it goes behind
    await query.answer("🟢 بردی!" if result["attacker_won"] else "🔴 باختی.")
    if result.get("defense"):
        context.application.create_task(_send_defense_report_quietly(context, result["defense"]))
    if result["attacker_won"]:
        new_coins_note = f" <i>(موجودی: <code>{result['new_coins']:,}</code>)</i>" if result.get("new_coins") is not None else ""
        reward_block = (
            f"{get_emoji('coin')} طلا: <code>+{result['loot']:,}</code>{new_coins_note}\n"
            f"{get_emoji('dna')} دی‌ان‌ای: <code>+{result.get('dna', 0):,}</code>\n"
            f"✨ تجربه: <code>+{constants.DUEL_WIN_XP}</code> XP"
        )
    else:
        reward_block = "😔 <b>شکست</b> — بدون کسر امتیاز یا کاپ."
    if result["winner_level_up"]:
        reward_block += f"\n{get_emoji('celebrate')} <b>{result['winner_creature']}</b> به سطح <code>{result['winner_new_level']}</code> ارتقا یافت!"
    reward_block += _mission_lines(result["missions"]) + _speedup_note(result["speedup"])
    _tally = result.get("target_alliance")
    _target = result.get("target_name", "")
    # no rule under the title: the report draws the message's two «6-2» divider lines
    header = ["⚔️ <b>خلاصه نبرد</b>"]
    if result.get("defense_note"):
        header += [result["defense_note"], ""]
    if _target:
        header.append(f"👤 حریف: <b>{_target}</b>" + (f" <i>(🤝 {_tally})</i>" if _tally else ""))
    text = battle_report(
        result["battle_a"], result["battle_b"], result["battle_winner_name"],
        result["battle_rounds"], result["battle_mult"],
        victor_line=result["winner_name"], reward_block=reward_block,
    )
    text = "\n".join(header) + "\n" + text
    from bot.group_card import publish
    if await publish(query, context, update.effective_user.id, text,
                     result.get("detail_log", ""), result.get("group_art")):
        return
    context.user_data["pvp_last_detail"] = result.get("detail_log", "")
    context.user_data["pvp_last_summary"] = text  # so «جزئیات» can return to it
    await safe_edit_message_text(query, text, parse_mode="HTML",
                                 reply_markup=_pvp_result_keyboard(update.effective_user.id))


def _pvp_result_keyboard(owner_id: int) -> InlineKeyboardMarkup:
    # keep it uncluttered — a single «fight details» button, no PM shortcut
    return InlineKeyboardMarkup([
        [details_btn(f"gatk_detail:{owner_id}", "جزئیات نبرد")],
    ])


async def pvp_summary_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«بازگشت» under the detail log → the fight summary again (the detail screen used to
    replace the result with no way back)."""
    query = update.callback_query
    _, owner_id = query.data.split(":")
    if update.effective_user.id != int(owner_id):
        await query.answer("این کارت مال تو نیست.", show_alert=True)
        return
    summary = context.user_data.get("pvp_last_summary")
    if not summary:
        await query.answer("خلاصه‌ی این نبرد دیگه در دسترس نیست.", show_alert=True)
        return
    await query.answer()
    await safe_edit_message_text(query, summary, parse_mode="HTML", reply_markup=_pvp_result_keyboard(int(owner_id)))


async def pvp_detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, owner_id = query.data.split(":")
    if update.effective_user.id != int(owner_id):
        await query.answer("این جزییات مال تو نیست.", show_alert=True)
        return
    detail = context.user_data.get("pvp_last_detail")
    if not detail:
        await query.answer("جزییاتی ذخیره نشده.", show_alert=True)
        return
    await query.answer()
    # edit the result message in place instead of posting a new one, to keep the group tidy
    back = None
    if context.user_data.get("pvp_last_summary"):
        from bot.buttons import back_btn

        back = InlineKeyboardMarkup([[back_btn(f"gatk_sum:{owner_id}", "بازگشت")]])
    await safe_edit_message_text(query, detail, parse_mode="HTML", reply_markup=back)


async def pvp_attack_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, attacker_id = query.data.split(":")
    if update.effective_user.id != int(attacker_id):
        await query.answer()
        return
    await query.answer("لغو شد.")
    await safe_edit_message_text(query, "🚫 حمله لغو شد.", parse_mode="HTML")
    # tidy up: remove the cancelled-attack message after ~1 minute so the group
    # doesn't fill up with dead prompts (default TTL is 60s)
    from bot.handlers.group_words import _schedule_cleanup

    if query.message is not None:
        ids = [query.message.message_id]
        stored = context.user_data.pop("pvp_prompt_user_msg", None)
        if stored and stored[0] == query.message.chat_id:
            ids.append(stored[1])  # also remove the user's own «اتک» command line
        _schedule_cleanup(context, query.message.chat_id, ids, "pvp_cancel")


def _creature_power(c: Creature) -> int:
    """Canonical power INCLUDING equipped gear — the same number the PV creature
    card, the arena matchmaker and actual combat (resolve_duel_detailed) use. Gear
    is fetched from the DB, so this is sync-only: never call it from an async
    handler (precompute in the *_sync layer and pass the value through instead)."""
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    return creature_power(c, get_equipped_items(c))


def creature_powers(creatures) -> dict[int, int]:
    """_creature_power() for MANY creatures with ONE equipment query → {creature_id: power}.
    Group tables and pickers called _creature_power per kaiju — a query each, hundreds
    per render — which kept the DB threads busy under load (2026-11-13 stall)."""
    from game import research
    from game.creature import creature_power
    from game.equipment import equipped_items_map

    creatures = list(creatures)
    # with the owners' research (pickers / swap lists showed the power without it); creatures a
    # caller already stamped are left alone, so a leaderboard doesn't pay for it twice
    research.attach_research_multi([c for c in creatures if getattr(c, "_research", None) is None])
    gear = equipped_items_map(creatures)
    return {c.id: creature_power(c, gear.get(c.pk, [])) for c in creatures}


# «is this player still in the group?» answers from getChatMember, per (chat, user), for a while
_PRESENT_TTL = 3 * 3600
_present_cache: dict[tuple[int, int], tuple[float, bool]] = {}
LEADERBOARD_SIZE = 10


# live getChatMember look-ups one table render may make (cached answers are free); the rest of
# the candidates are trusted as present until a later render or the sweep checks them
MAX_LIVE_CHECKS = 40


async def drop_departed(bot, chat, creatures: list, keep: int = LEADERBOARD_SIZE,
                        max_checks: int = MAX_LIVE_CHECKS) -> list:
    """The first `keep` creatures whose owner is still in `chat`. Players who left before the
    bot recorded it (or before leave-tracking existed) are found with a live getChatMember on
    the candidates only, recorded as left, and skipped — so the group table shows members.
    `creatures` is the WHOLE ranked list: a group whose top players mostly left (seen: 27 of
    the top 30) still fills its table from the ones below."""
    import time

    from telegram.error import BadRequest, TelegramError

    from game import group_presence

    now, out = time.monotonic(), []
    for c in creatures:
        if len(out) >= keep:
            break
        key = (chat.id, c.owner_id)
        hit = _present_cache.get(key)
        if hit and now - hit[0] < _PRESENT_TTL:
            present = hit[1]
        elif max_checks <= 0:
            present = True              # out of look-ups for this render: show, check next time
        else:
            max_checks -= 1
            try:
                status = (await bot.get_chat_member(chat.id, c.owner_id)).status
                present = status not in ("left", "kicked")
            except BadRequest as exc:   # «user not found» / «participant invalid» = not in the group
                present = not any(w in str(exc).lower() for w in ("not found", "invalid"))
            except TelegramError:
                present = True          # can't tell right now: keep them
            _present_cache[key] = (now, present)
            if not present:
                await run_db(group_presence.mark_left, chat.id, chat.title, c.owner_id)
        if present:
            out.append(c)
    return out


def _sweep_targets_sync() -> list[tuple[int, str, list]]:
    """For the departed-members sweep: every group with players, its creatures strongest first."""
    from django.db.models import Count

    from bio_lab.models import Group

    from bio_lab.models import GroupMembership

    ids = (GroupMembership.objects.filter(left_at__isnull=True).values("group_id")
           .annotate(n=Count("id")).filter(n__gte=2).values_list("group_id", flat=True))
    out = []
    for g in Group.objects.filter(id__in=list(ids)):
        members = group_member_creatures(g)
        powers = creature_powers(members)
        out.append((g.id, g.title or "", sorted(members, key=lambda c: powers[c.id], reverse=True)))
    return out


async def departed_sweep_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Every few hours: walk each group's table and record who has left (drop_departed marks
    them), so a table is already clean when someone opens it — players who left long ago,
    before leave-tracking existed, no longer sit in it."""
    import logging
    import types

    for gid, title, creatures in await run_db(_sweep_targets_sync):
        try:
            await drop_departed(context.bot, types.SimpleNamespace(id=gid, title=title), creatures)
        except Exception:  # noqa: BLE001 — one bad group must not stop the sweep
            logging.getLogger(__name__).exception("departed sweep failed for group %s", gid)
        await asyncio.sleep(1)


def _leaderboard_sync(chat, tg_user):
    from game import research

    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)
    members = group_member_creatures(group)
    research.attach_research_multi(members)  # include lab effects for every owner (see leaderboard fix)
    # everyone, strongest first: drop_departed() skips those who have left the group
    # pair each with its (gear-inclusive) power now, in sync context, so the async
    # render never has to touch the DB again
    powers = creature_powers(members)
    powered = [(c, powers[c.id]) for c in members]
    return sorted(powered, key=lambda cp: cp[1], reverse=True)


async def leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    creatures = await run_db(_leaderboard_sync, update.effective_chat, update.effective_user)
    power = dict((c.id, p) for c, p in creatures)
    creatures = [(c, power[c.id]) for c in await drop_departed(context.bot, update.effective_chat, [c for c, _p in creatures])]
    keyboard = group_footer_keyboard(update.effective_user.id, skip="leaderboard")
    if not creatures:
        await update.message.reply_text(
            "هنوز هیچ موجودی توی این گروه ثبت نشده.", reply_markup=keyboard
        )
        return
    medals = [get_emoji("medal_gold"), get_emoji("medal_silver"), get_emoji("medal_bronze")]
    lines = [
        f"{get_emoji('trophy')} <b>برترین بازیکن‌های این گروه</b>",
        _RULE,
    ]
    for i, (c, power) in enumerate(creatures, start=1):
        rank = medals[i - 1] if i <= 3 else f"<b>{i}.</b>"
        lines.append(
            f"{rank}  <b>{lab_display(c.owner)}</b>\n"
            f"  ▫️ قدرت: <code>{power:,}</code>\n"
            f"  ▫️ سطح: <code>{c.level}</code>"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


def _guardian_sync(chat, tg_user) -> dict:
    from game.guardian import salary_for

    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)

    top, mine = get_guardian(group), get_active_creature(user)
    powers = creature_powers([c for c in (top, mine) if c is not None])
    data = {"top": top, "mine": mine, "powers": powers, "is_me": top is not None and top.owner_id == user.id}
    if top is not None:
        owner = User.objects.filter(id=top.owner_id).first()
        data["owner"] = lab_mention(owner) if owner else str(top.owner_id)
        data["salary"] = salary_for(top)
    return data


def _seat_button(empty: bool) -> list:
    return [btn("تسخیر بدون جنگ" if empty else "تسخیر جایگاه", emoji_key="btn_guardian_challenge", style=BATTLE,
                callback_data="gseat:take")]


def guardian_rules() -> str:
    """How somebody becomes the guardian: the same few lines wherever it is asked."""
    return ("❓ <b>محافظ چطور انتخاب می‌شه؟</b>\n"
            "<blockquote>1. فقط با «تسخیر»؛ ربات خودش کسی رو محافظ نمی‌کنه.\n"
            "2. جایگاه خالی: اولین نفری که «تسخیر» بزنه، بدون جنگ.\n"
            "3. جایگاه پر: باید محافظ رو شکست بدی.\n"
            "4. جایگاه وقتی خالی می‌شه که محافظ «استعفا» بده، از گروه بره یا محافظ یه گروه دیگه بشه.</blockquote>")


async def guardian(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    data = await run_db(_guardian_sync, update.effective_chat, update.effective_user)
    top, mine = data["top"], data["mine"]
    lines = [f"{get_emoji('guardian')} <b>محافظ گروه</b>", _RULE]
    if top is None:
        lines += ["جایگاه <b>خالیه</b>! هر کی زودتر «تسخیر» رو بزنه، بدون جنگ محافظ می‌شه.",
                  f"{get_emoji('gift')} محافظ هر روز ساعت <code>18:00</code> حقوق می‌گیره."]
    else:
        stars = get_emoji("star") * top.star_level
        coins, dna = data["salary"]
        lines += [
            f"👑 محافظ: <b>{data['owner']}</b>",
            f"🦅 موجودش: <b>{top.name}</b> · {constants.RARITY_LABELS[top.rarity]} {stars}",
            f"🔮 عنصر: <b>{constants.element_label(top.element)}</b> · سطح <code>{top.level}</code>",
            f"💪 قدرت: <code>{data['powers'][top.id]:,}</code>",
            f"{get_emoji('gift')} حقوق روزانه (ساعت <code>18:00</code>): <code>{coins:,}</code> طلا و <code>{dna:,}</code> دی‌ان‌ای",
        ]
        if data["is_me"]:
            lines += ["", "🛡 <b>محافظ این گروه خودتی!</b> تا کسی شکستت نده همین‌جا می‌مونی. برای کناره‌گیری بنویس «استعفا»."]
        elif mine is not None:
            mult = constants.element_multiplier(mine.element, top.element)
            edge = "عنصرت برتره ✅" if mult > 1 else "عنصرت ضعیف‌تره ⚠️" if mult < 1 else "عنصرها برابرن"
            lines += ["", f"⚔️ تو با <b>{mine.name}</b>: قدرت <code>{data['powers'][mine.id]:,}</code> · {edge}",
                      f"{get_emoji('energy')} چالش: <code>{constants.GUARDIAN_CHALLENGE_ENERGY_COST}</code> انرژی"]
    lines += ["", guardian_rules()]
    keyboard = None if data["is_me"] else InlineKeyboardMarkup([_seat_button(top is None)])
    await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


def _guardian_challenge_sync(chat, tg_user):
    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)

    creature = get_active_creature(user)
    if creature is None:
        raise GameError(constants.NO_KAIJU)

    # resolve the seat first: energy used to be spent and then the challenge refused
    # («تو خودت همین الان محافظ گروهی!»)
    guardian = get_guardian(group)
    if guardian is not None and guardian.owner_id == user.id:
        raise GameError(ALREADY_GUARDIAN)
    if guardian is None:   # an empty seat: no fight, no energy (and no mission or card for it)
        won, report, moved = challenge_guardian(group, user, creature)
        if report is None:
            return won, None, [], None, moved
    else:
        spend_energy(user, constants.GUARDIAN_CHALLENGE_ENERGY_COST, "چالش نگهبان")
        user.save(update_fields=["energy", "energy_updated_at"])
        won, report, moved = challenge_guardian(group, user, creature)

    record_action(user, "guardian_challenge")
    completed_missions = check_missions(user, "guardian_challenge")
    speedup_won = maybe_award_speedup_card(user) if won else None
    return won, report, completed_missions, speedup_won, moved


def _element_cycle_line() -> str:
    order = ["fire", "earth", "electric", "water", "fire"]
    return " > ".join(constants.element_label(e) for e in order)


def _guardian_report_text(report: dict, won: bool) -> str:
    from bot.handlers.private import pct_bar

    a, b = report["a"], report["b"]
    mult = report["mult"]
    if mult > 1:
        elem_status = "برتری با مهاجم (ضریب آسیب فعال)"
    elif mult < 1:
        elem_status = "برتری با مدافع (ضریب آسیب فعال)"
    else:
        elem_status = "خنثی (بدون ضریب آسیب)"

    def hp_line(s: dict) -> str:
        icon = "💀" if s["hp"] <= 0 else "❤️"
        crit = f" (<code>{s['crits']}</code> کریت)" if s["crits"] else ""
        return f"{icon} <b>{s['name']}</b>: {pct_bar(s['hp'], s['max_hp'])} (<code>{s['hp']:,}</code>/<code>{s['max_hp']:,}</code> HP){crit}"

    result_line = ("✅ <b>نتیجه:</b> پیروز شدی و عنوان محافظ گروه را تصاحب کردی!" if won
                   else "❌ <b>نتیجه:</b> شکست خوردی! محافظ جایگاه تغییر نکرد.")
    return "\n".join([
        "⚔️ <b>گزارش نبرد تسخیر جایگاه محافظ</b>",
        _RULE,
        f"🗡 مهاجم: <b>{a['name']}</b> · {constants.element_label(a['element'])}",
        f"🛡 مدافع: <b>{b['name']}</b> · {constants.element_label(b['element'])}",
        f"⚖️ وضعیت عنصرها: <i>{elem_status}</i>",
        _RULE,
        "<blockquote>"
        "📊 وضعیت سلامت مبارزان:\n"
        f"{hp_line(a)}\n"
        f"{hp_line(b)}"
        "</blockquote>",
        _RULE,
        f"{get_emoji('trophy')} پیروز میدان: <b>{report['winner'].name}</b> · در {report['rounds']} راند",
        result_line,
        _RULE,
        f"🔁 <b>چرخه برتری عناصر:</b>\n<i>{_element_cycle_line()}</i>",
    ])


async def guardian_take_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«تسخیر» under the guardian's card: anybody in the group may press it, for their own kaiju."""
    from bot.handlers import group_start

    if await run_db(group_start.has_no_kaiju, update.effective_user):
        await update.callback_query.answer()
        await group_start.offer(update, context)
        return
    await guardian_challenge(update, context)


async def _tell_empty_seat(context, group_ids) -> None:
    """The groups whose guardian has just gone: the seat is free for the first who asks."""
    for gid in group_ids:
        try:
            await context.bot.send_message(
                gid, f"{get_emoji('guardian')} <b>جایگاه محافظ این گروه خالی شد!</b>\n"
                     "اولین نفری که «تسخیر» بزنه، بدون جنگ محافظ می‌شه و هر روز حقوق می‌گیره.",
                parse_mode="HTML", reply_markup=InlineKeyboardMarkup([_seat_button(True)]))
        except TelegramError:
            pass   # not in that group any more


async def guardian_challenge(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query   # the button under «محافظ»; None for the word «تسخیر»
    try:
        won, report, completed_missions, speedup_won, moved = await run_db(
            _guardian_challenge_sync, update.effective_chat, update.effective_user
        )
    except GameError as exc:
        if query is not None:
            await query.answer(alert_text(exc), show_alert=True)
        else:
            await _reply_error(update.message, exc, update.effective_user.id)
        return
    if query is not None:
        await query.answer("👑 محافظ شدی!" if won else "این بار نشد!")
    if report is None:
        text = (f"{get_emoji('guardian')} <b>محافظ این گروه شدی!</b>\n"
                f"{_RULE}\n"
                "جایگاه خالی بود و بدون جنگ بهت رسید.")
    else:
        text = _guardian_report_text(report, won)
    if moved:
        text += "\n\n☝️ هر نفر فقط می‌تونه محافظ یک گروه باشه.\nجایگاهت توی گروه قبلی آزاد شد."
    text += _mission_lines(completed_missions) + _speedup_note(speedup_won)
    if query is not None:   # nobody's word is above this message: say whose fight it was
        text = f"👤 {update.effective_user.mention_html()}\n{text}"
    await update.effective_message.reply_text(text, parse_mode="HTML")
    await _tell_empty_seat(context, moved)


def _guardian_claim_sync(chat, tg_user):
    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)

    top = get_guardian(group)
    if top is None:
        return {"has_guardian": False}

    from game.guardian import salary_for

    coins, dna = salary_for(top)
    owner = User.objects.filter(id=top.owner_id).first()
    owner_name = lab_mention(owner) if owner else f"User {top.owner_id}"
    is_current_user = (top.owner_id == user.id)

    return {
        "has_guardian": True,
        "guardian_name": top.name,
        "guardian_level": top.level,
        "owner_name": owner_name,
        "coins": coins,
        "dna": dna,
        "is_current_user": is_current_user,
    }


async def guardian_claim(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from config import BOT_USERNAME
    add_group_kb = InlineKeyboardMarkup([
        [btn("➕ افزودن به گروه", emoji_key="btn_add_group", style=CONFIRM, url=f"https://t.me/{BOT_USERNAME}?startgroup=true")]
    ])
    try:
        data = await run_db(_guardian_claim_sync, update.effective_chat, update.effective_user)
    except GameError as exc:
        await update.message.reply_text(str(exc), reply_markup=add_group_kb)
        return

    if not data.get("has_guardian"):
        await update.message.reply_text(
            f"{get_emoji('guardian')} <b>سیستم حقوق و پاداش محافظ گروه</b>\n"
            f"{_RULE}\n"
            f"این گروه در حال حاضر <b>محافظی ندارد</b>!\n\n"
            f"<blockquote>⏰ <b>زمان واریز:</b> حقوق محافظ هر روز ساعت <code>18:00</code> (۶ عصر) به صورت خودکار واریز می‌شود.\n"
            f"⚔️ <i>جایگاه خالیه: اولین نفری که «<b>تسخیر</b>» بزنه، بدون جنگ محافظ می‌شه و حقوق می‌گیره.</i></blockquote>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([_seat_button(True), *add_group_kb.inline_keyboard]),
        )
        return

    owner_name = data["owner_name"]
    guardian_name = data["guardian_name"]
    level = data["guardian_level"]
    coins = data["coins"]
    dna = data["dna"]
    is_me = data["is_current_user"]

    if is_me:
        role_note = "👑 شما در حال حاضر <b>محافظ این گروه</b> هستید."
    else:
        role_note = f"👑 محافظ فعلی گروه: <b>{owner_name}</b>"

    text = (
        f"{get_emoji('guardian')} <b>سیستم خودکار حقوق محافظ گروه</b>\n"
        f"{_RULE}\n"
        f"⏰ <b>زمان واریز:</b> هر روز رأس ساعت <code>18:00</code> (۶ عصر)\n\n"
        f"<blockquote>{role_note}\n"
        f"🦅 <b>هیولای نگهبان:</b> <b>{guardian_name}</b> (سطح <code>{level}</code>)\n"
        f"{get_emoji('coin')} حقوق تخمینی امروز: <code>{coins:,}</code> طلا\n"
        f"{get_emoji('dna')} پاداش تخمینی دی‌ان‌ای: <code>+{dna:,}</code>\n\n"
        f"⚔️ <i>اگر می‌خواهید حقوق ساعت ۱۸ به شما برسد، با ارسال کلمه «<b>تسخیر</b>» محافظ فعلی را شکست دهید!</i></blockquote>"
    )
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=add_group_kb)


async def _guardian_payout_catchup_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    from django.utils import timezone as _tz

    from game.guardian import settle_departed_seats, settle_extra_seats

    await run_db(settle_extra_seats)
    await run_db(settle_departed_seats)
    now = _tz.localtime()
    if (now.hour, now.minute) >= (18, 0):  # never pay BEFORE today's 18:00
        await guardian_daily_payout_job(context)


async def guardian_daily_payout_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Daily 18:00 JobQueue task to payout guardian salaries and announce in groups."""
    from config import BOT_USERNAME
    from game.guardian import process_daily_guardian_payouts

    add_group_kb = InlineKeyboardMarkup([
        [btn("➕ افزودن به گروه", emoji_key="btn_add_group", style=CONFIRM, url=f"https://t.me/{BOT_USERNAME}?startgroup=true")]
    ])

    payouts = await run_db(process_daily_guardian_payouts)
    if not payouts:
        return

    for p in payouts:
        group_id = p["group_id"]
        user = p["user"]
        creature = p["creature"]
        user_name = lab_mention(user)
        c_name = creature.name if creature else "نامشخص"
        coins = p.get("coins", 0)
        dna = p.get("dna", 0)
        paid = p.get("paid", False)

        if paid:
            text = (
                f"{get_emoji('guardian')} <b>واریز خودکار حقوق محافظ گروه</b>\n"
                f"{_RULE}\n"
                f"⏰ ساعت ۱۸:۰۰ و زمان واریز حقوق محافظان فرا رسید!\n\n"
                f"<blockquote>👑 <b>محافظ شایسته:</b> <b>{user_name}</b>\n"
                f"🦅 <b>هیولای نگهبان:</b> <b>{c_name}</b>\n"
                f"{get_emoji('coin')} حقوق واریز شده: <code>+{coins:,}</code> طلا\n"
                f"{get_emoji('dna')} پاداش دی‌ان‌ای: <code>+{dna:,}</code>\n\n"
                f"✨ <i>پاداش نگهبانی هر روز ساعت ۱۸:۰۰ به صورت خودکار واریز می‌شود. با ارسال «تسخیر» برای فردا آماده شوید!</i></blockquote>"
            )
        else:
            text = (
                f"{get_emoji('guardian')} <b>حقوق محافظ گروه</b>\n"
                f"{_RULE}\n"
                f"👑 <b>محافظ فعلی:</b> <b>{user_name}</b>\n\n"
                f"<blockquote>⚠️ این کاربر سهمیه حقوق روزانه خود را امروز قبلاً از گروه دیگری دریافت کرده است.\n"
                f"(هر کاربر روزانه فقط از ۱ گروه می‌تواند حقوق دریافت کند)</blockquote>\n\n"
                f"<i>حقوق محافظ هر روز ساعت ۱۸:۰۰ به صورت خودکار محاسبه و واریز می‌شود.</i>"
            )

        try:
            await context.bot.send_message(
                chat_id=group_id,
                text=text,
                parse_mode="HTML",
                reply_markup=add_group_kb,
            )
        except Exception:
            pass
        except Exception:
            pass
        await asyncio.sleep(0.05)


def _guardian_resign_sync(chat, tg_user) -> None:
    group = get_or_create_group(chat)
    user, _ = get_or_create_user(tg_user)
    touch_membership(group, user)

    from game.guardian import leave_seat

    if not leave_seat(group.id, user.id):
        raise GameError("😅 تو محافظ فعلی این گروه نیستی که بخوای استعفا بدی. با «محافظ» ببین کیه.")


async def guardian_resign(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await run_db(_guardian_resign_sync, update.effective_chat, update.effective_user)
    except GameError as exc:
        await update.message.reply_text(alert_text(exc, 3500))
        return
    await update.message.reply_text(
        f"{get_emoji('guardian')} <b>از جایگاه محافظ کناره‌گیری کردی.</b>\n"
        f"{_RULE}\n"
        "جایگاه الان خالیه؛ اولین نفری که «تسخیر» بزنه، بدون جنگ محافظ می‌شه.",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup([_seat_button(True)]))


async def gid_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/gid — this group's numeric chat id (needed for force-join settings, links, support)."""
    chat = update.effective_chat
    if chat is None or update.effective_message is None:
        return
    await update.effective_message.reply_text(
        f"🆔 شناسه‌ی این گروه:\n<code>{chat.id}</code>\n<i>روی عدد بزن تا کپی بشه.</i>", parse_mode="HTML")


async def on_member_left(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«X left the group» service message → remember when (game/group_presence.py)."""
    from game import group_presence

    gone = update.effective_message.left_chat_member if update.effective_message else None
    if gone is None or gone.is_bot:
        return
    chat = update.effective_chat
    await run_db(group_presence.mark_left, chat.id, chat.title, gone.id)
    await _guardian_left(context, chat.id, gone.id)


async def _guardian_left(context, group_id: int, user_id: int) -> None:
    """A guardian who leaves the group leaves the seat too, and the group hears about it."""
    from game.guardian import leave_seat

    if await run_db(leave_seat, group_id, user_id):
        await _tell_empty_seat(context, [group_id])


async def on_members_joined(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from game import group_presence

    chat = update.effective_chat
    for u in (update.effective_message.new_chat_members or ()):
        if not u.is_bot:
            await run_db(group_presence.mark_back, chat.id, u.id)


async def on_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """chat_member updates (only sent while the bot is an admin): leave / kick / re-join."""
    from game import group_presence

    cm = update.chat_member
    if cm is None or cm.chat.type not in ("group", "supergroup") or cm.new_chat_member.user.is_bot:
        return
    new = cm.new_chat_member
    left = new.status in ("left", "kicked") or (new.status == "restricted" and not getattr(new, "is_member", True))
    uid = new.user.id
    if left:
        await run_db(group_presence.mark_left, cm.chat.id, cm.chat.title, uid)
        await _guardian_left(context, cm.chat.id, uid)
    else:
        await run_db(group_presence.mark_back, cm.chat.id, uid)


def register(application) -> None:
    application.add_handler(CommandHandler("gid", gid_cmd, filters.ChatType.GROUPS))
    # their own handler group so no gameplay handler can swallow these updates first
    application.add_handler(MessageHandler(filters.StatusUpdate.LEFT_CHAT_MEMBER & filters.ChatType.GROUPS,
                                           on_member_left), group=11)
    application.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS & filters.ChatType.GROUPS,
                                           on_members_joined), group=11)
    application.add_handler(ChatMemberHandler(on_chat_member, ChatMemberHandler.CHAT_MEMBER), group=11)
    group_filter = filters.ChatType.GROUPS
    # The gameplay slash commands (/attack /raid_spawn /leaderboard /guardian*)
    # are gone — groups are word-driven («اتک», «احضار», «جدول», «نگهبان» …),
    # and the words call the same functions. /give was removed too: it bypassed the
    # priced-transfer flow (and transferred a creature by id with NO ownership check).
    # Trading is «انتقال …» only. /mutation_event was removed — it was farmable by
    # spamming it across many groups for free stat mutations. The player-vs-player
    # «دوئل» feature was removed entirely (PvP happens via «اتک» reply-attacks now).
    application.add_handler(CallbackQueryHandler(transfer_offer_callback, pattern=r"^xfo:"))
    application.add_handler(CallbackQueryHandler(transfer_free_ask_callback, pattern=r"^frcfree:ask:"))
    application.add_handler(CallbackQueryHandler(transfer_free_go_callback, pattern=r"^frcfree:go:"))
    application.add_handler(CallbackQueryHandler(transfer_free_cancel_callback, pattern=r"^frcfree:cancel:"))
    application.add_handler(CallbackQueryHandler(raid_leaderboard_callback, pattern=r"^raidlb(:-?\d+)?$"))
    application.add_handler(CallbackQueryHandler(raid_attack_confirm_callback, pattern=r"^raidatk:\d+$"))
    application.add_handler(CallbackQueryHandler(raid_swap_callback, pattern=r"^raidswap:\d+(?::\d+)?$"))
    application.add_handler(CallbackQueryHandler(guardian_take_callback, pattern=r"^gseat:take$"))
    application.add_handler(CallbackQueryHandler(raid_overall_rank_callback, pattern=r"^raidrankall$"))
    application.add_handler(CallbackQueryHandler(pvp_attack_callback, pattern=r"^gatk:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(pvp_attack_confirmed_callback, pattern=r"^gatkc:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(pvp_attack_cancel_callback, pattern=r"^gatk_cancel:\d+$"))
    from bot.group_card import navigate
    application.add_handler(CallbackQueryHandler(navigate, pattern=r"^gatk_(?:detail|sum):[0-9]+:[0-9]+$"))
    application.add_handler(CallbackQueryHandler(pvp_detail_callback, pattern=r"^gatk_detail:\d+$"))
    application.add_handler(CallbackQueryHandler(pvp_summary_callback, pattern=r"^gatk_sum:\d+$"))
    application.add_handler(CallbackQueryHandler(gatk_opp_callback, pattern=r"^gatk_opp:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(gatk_back_callback, pattern=r"^gatk_back:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(gatk_serum_callback, pattern=r"^gsrm:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(gatk_swap_callback, pattern=r"^gatk_swap:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(gatk_swap_pick_callback, pattern=r"^gatk_swap_pick:\d+:\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(gatk_spit_callback, pattern=r"^gatk_spit:\d+$"))

    job_queue = application.job_queue
    if job_queue is not None:
        job_queue.run_daily(
            guardian_daily_payout_job,
            time=datetime.time(14, 30, tzinfo=datetime.timezone.utc),
            name="guardian_daily_payout",
        )
        # catch-up: the payout is idempotent per group/user per day, so running it once
        # shortly after every start only pays what the 18:00 run missed (bot was down)
        job_queue.run_once(_guardian_payout_catchup_job, when=90, name="guardian_payout_catchup")
        job_queue.run_repeating(departed_sweep_job, interval=6 * 3600, first=600, name="group_departed_sweep")

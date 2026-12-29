"""The periodic job that delivers re-engagement DMs.

game/notifications.collect_due() decides *what* to send (and marks it sent); this
job is the async half that actually sends. Scheduled on PTB's JobQueue so there's
no external cron — one repeating job, same event loop as the webhook listener.
"""

import asyncio
import logging
import os

from telegram import InlineKeyboardMarkup, Update
from telegram.error import Forbidden, TelegramError
from telegram.ext import ContextTypes, TypeHandler

from bot.buttons import NAV, btn, details_btn, revenge_btn
from bot.utils import get_cached_file_id, invalidate_cached_file_id, run_db, store_cached_file_id
from game.media import get_notify_image_path
from game.notifications import collect_due, collect_immediate_levelups

NOTIFY_INTERVAL_SECONDS = 300  # scan every 5 minutes — finer than any timer needs
SEND_DELAY_SECONDS = 0.05  # ~20 msg/s, well under Telegram's flood limit


def _arena_button():
    from bot.buttons import BATTLE

    return InlineKeyboardMarkup([[btn("آرنا", emoji_key="btn_arena", style=BATTLE, callback_data="menu:arena")]])


def _lab_unlock_keyboard(features):
    """Buttons under the «🎉 level up» DM: one per newly-opened feature (premium-themed),
    then a «منوی اصلی» button. `features` is a list of (emoji_key, label, menu_action)."""
    from bot.buttons import CONFIRM, PRIMARY

    rows = []
    for emoji_key, label, action in (features or []):
        rows.append([btn(label, emoji_key=emoji_key, style=PRIMARY, callback_data=f"menu:{action}")])
    rows.append([btn("منوی اصلی", emoji_key="btn_lab", style=CONFIRM, callback_data="menu:me")])
    return InlineKeyboardMarkup(rows)


def _defense_report_keyboard(attacker_id, revenge_log_id=None):
    """Buttons under a defense report, one per row: «انتقام» when the attack can be revenged
    (`revenge_log_id`: ARENA-ONLY — group «اتک» has none — and only for an attack that beat the
    defence, game/arena.py), then «جزئیات حریف». Both report paths use it: the instant one and
    the periodic job, which sends the reports of Mini App raids."""
    rows = []
    if revenge_log_id:
        rows.append([revenge_btn(f"arena_revenge:{revenge_log_id}")])
    if attacker_id:
        rows.append([details_btn(f"defrep_opp:{attacker_id}")])
    return InlineKeyboardMarkup(rows) if rows else None


async def send_defense_report_now(context, defense: dict, *, group: bool = False) -> None:
    """Send the 'you were attacked' DM the INSTANT a raid resolves (no waiting for the
    5-minute catch-up job). Shows the attacker's full creature card (HP/ATK/…) inline,
    plus inline buttons: «انتقام» (ARENA only) and «جزئیات حریف». No-ops if the defender has
    DMs off / blocked."""
    if defense is None or not defense.get("notifications_on", True):
        return
    from bot.handlers.arena import _user_details_sync, opponent_details_text
    from game.notifications import defense_report_text

    head = defense_report_text(
        defense["attacker_name"], defense["attacker_power"], defense["attacker_won"],
        defense.get("loot", 0), defense.get("cup_change", 0),
        attacker_alliance=defense.get("attacker_alliance"),
        loot_dna=defense.get("loot_dna", 0),
        group_title=defense.get("group_title"), group_link=defense.get("group_link"),
        defender_creature=defense.get("defender_creature"),
    )
    try:
        d = await run_db(_user_details_sync, defense["attacker_id"])
        # summary already shows the attacker's lab + alliance — omit them in the details
        # opponent_details_text already opens with «جزئیات حریف» + its own divider — a second
        # ━━━ here made two separators in a row (owner, 2026-11-25)
        text = head + "\n\n" + opponent_details_text(d, show_header=False)
    except Exception:  # noqa: BLE001 — a details hiccup must not drop the report
        text = head
    revenge_log_id = defense.get("log_id") if defense["attacker_won"] and not group else None
    try:
        await context.bot.send_message(
            chat_id=defense["defender_id"], text=text, parse_mode="HTML",
            reply_markup=_defense_report_keyboard(defense["attacker_id"], revenge_log_id),
        )
    except Forbidden:
        await run_db(_opt_out, defense["defender_id"])
    except TelegramError:
        pass


def _outbid_notification_keyboard(auction_id: int):
    from bot.buttons import CONFIRM, SHOP, btn
    rows = [
        [btn("➕ ثبت پیشنهاد بالاتر", emoji_key="btn_shop", style=SHOP, callback_data="menu:blackmarket")],
        [btn("منوی اصلی", emoji_key="btn_lab", style=CONFIRM, callback_data="menu:me")],
    ]
    return InlineKeyboardMarkup(rows)


async def send_outbid_notification_now(context, outbid: dict) -> None:
    """Instantly sends DM notification to a player whose auction bid was outbid."""
    if not outbid:
        return
    user_id = outbid["user_id"]
    curr_label = "طلا 🪙" if outbid["currency"] == "coins" else "الماس 💎"
    text = (
        f"⚠️ <b>پیشنهاد بالاتر در بازار سیاه!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🏷 مزایده: <b>{outbid['auction_title']}</b>\n"
        f"💵 پیشنهاد جدید: <b>{outbid['new_bid']:,}</b> {curr_label}\n"
        f"💰 مبلغ <b>{outbid['refunded_amount']:,} {curr_label}</b> به حساب شما بازگردانده شد.\n\n"
        f"<i>هم‌اکنون می‌توانید پیشنهاد بالاتری ثبت کنید تا برنده این غنیمت ارزشمند باشید!</i>"
    )
    try:
        await context.bot.send_message(
            chat_id=user_id,
            text=text,
            parse_mode="HTML",
            reply_markup=_outbid_notification_keyboard(outbid["auction_id"]),
        )
    except Forbidden:
        await run_db(_opt_out, user_id)
    except Exception:
        pass


OUTBOX_INTERVAL_SECONDS = 15


def _purchase_req_sync(req_id: int):
    from bio_lab.models import PurchaseRequest

    # Mini-app outbox may fire after Zibal already flipped the draft to awaiting_payment.
    return PurchaseRequest.objects.filter(
        id=req_id, status__in=("awaiting_receipt", "awaiting_payment"),
    ).first()


async def _send_purchase_card(context: ContextTypes.DEFAULT_TYPE, payload: dict) -> None:
    import logging

    from bot.handlers.purchase import _AWAIT_RECEIPT_KEY, _open_receipt_screen
    from game import botconfig

    req = await run_db(_purchase_req_sync, int(payload.get("req_id") or 0))
    if req is None or req.user_id != int(payload.get("user_id") or 0):
        return
    await run_db(botconfig.refresh_cache)
    text, kb = await run_db(_open_receipt_screen, req.id)
    try:
        await context.bot.send_message(chat_id=req.user_id, text=text, parse_mode="HTML", reply_markup=kb)
        # so the next photo is bound even if the bot restarts before the 2h DB fallback
        context.application.user_data[req.user_id][_AWAIT_RECEIPT_KEY] = req.id
    except TelegramError as exc:
        logging.getLogger(__name__).warning(
            "purchase_card DM failed user=%s req=%s: %s", req.user_id, req.id, exc,
        )
        # plain retry without keyboard / fancy buttons (styles can 400 on some builds)
        try:
            await context.bot.send_message(chat_id=req.user_id, text=text, parse_mode="HTML")
            context.application.user_data[req.user_id][_AWAIT_RECEIPT_KEY] = req.id
        except TelegramError as exc2:
            logging.getLogger(__name__).warning(
                "purchase_card plain retry failed user=%s req=%s: %s", req.user_id, req.id, exc2,
            )


def _pending_receipt_sync(req_id: int, user_id: int):
    from bio_lab.models import PurchaseRequest

    return (
        PurchaseRequest.objects.filter(id=req_id, user_id=user_id, status="pending")
        .exclude(receipt_file_id="")
        .select_related("user")
        .first()
    )


async def _send_receipt_review(context: ContextTypes.DEFAULT_TYPE, payload: dict) -> None:
    """Retry owner approve/reject DM after a NetworkError during the live receipt handler."""
    import logging

    from bot.handlers.purchase import deliver_receipt_review

    req = await run_db(
        _pending_receipt_sync,
        int(payload.get("req_id") or 0),
        int(payload.get("user_id") or 0),
    )
    if req is None:
        return
    file_id = payload.get("file_id") or req.receipt_file_id
    if not file_id:
        return
    ok = await deliver_receipt_review(
        context.bot, req.user, req, file_id, bool(payload.get("as_doc")),
        queue_retry=False,
    )
    if not ok:
        logging.getLogger(__name__).warning(
            "receipt_review outbox retry still failed req=%s", req.id,
        )


async def _send_purchase_approved(context: ContextTypes.DEFAULT_TYPE, payload: dict) -> None:
    """Zibal (web) approve notices: player DM + owner + ops purchases + buy channel."""
    import logging

    from telegram import InlineKeyboardMarkup

    from bot.buttons import CONFIRM, PRIMARY, SHOP, btn
    from config import OWNER_TELEGRAM_ID
    from game import botconfig, ops_hub

    log = logging.getLogger(__name__)
    player_text = payload.get("player_text") or ""
    ops_text = payload.get("ops_text") or ""
    user_id = int(payload.get("user_id") or 0)

    if payload.get("need_user") and user_id and player_text:
        rows = []
        if payload.get("chests"):
            rows.append([btn(
                "باز کردن جعبه‌ها", emoji_key="btn_chest_open", style=CONFIRM,
                callback_data="rc:open:offer",
            )])
        if int(payload.get("picks") or 0) > 0:
            from game import constants as _c

            nxt = payload.get("pick_rarity") or "mythic"
            rar_key = f"btn_rarity_{nxt}" if nxt in _c.RARITY_ORDER else "btn_rarity_mythic"
            rows.append([btn(
                payload.get("pick_label") or f"انتخاب هیولای دلخواه ({payload['picks']})",
                emoji_key=rar_key, style=PRIMARY, callback_data="cpick:open",
            )])
        if payload.get("wheel"):   # «شارژ کیف پول»: back to the circle
            from bot.handlers.skin_wheel import resume_rows

            rows += resume_rows(payload["wheel"])
        elif rows or payload.get("item"):
            rows.append([btn("انبار", emoji_key="btn_backpack", style=SHOP, callback_data="bp:home")])
        markup = InlineKeyboardMarkup(rows) if rows else None
        try:
            await context.bot.send_message(
                chat_id=user_id, text=player_text, parse_mode="HTML", reply_markup=markup,
            )
        except TelegramError as exc:
            log.warning("purchase_approved player DM failed user=%s: %s", user_id, exc)

    if payload.get("need_owner") and OWNER_TELEGRAM_ID and ops_text:
        try:
            await context.bot.send_message(
                chat_id=int(OWNER_TELEGRAM_ID), text=ops_text, parse_mode="HTML",
            )
        except TelegramError as exc:
            log.warning("purchase_approved owner DM failed: %s", exc)

    if payload.get("need_ops") and ops_text:
        try:
            await ops_hub.send_text(context.bot, "purchases", ops_text)
        except Exception:  # noqa: BLE001
            log.exception("purchase_approved ops hub failed")

    if payload.get("need_channel") and ops_text:
        channel_id = await run_db(botconfig.get_buy_channel_id)
        if channel_id:
            try:
                await context.bot.send_message(
                    chat_id=int(channel_id), text=ops_text, parse_mode="HTML",
                )
            except TelegramError as exc:
                log.warning("purchase_approved buy channel failed: %s", exc)


async def outbox_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Deliver what the web process (Mini App) queued for the bot to send — game/outbox.py."""
    from game import outbox

    try:
        rows = await run_db(outbox.pop_all)
    except Exception:  # noqa: BLE001 — never let a bad row stop the job queue
        import logging

        logging.getLogger(__name__).exception("outbox read failed")
        return
    for kind, payload in rows:
        if kind == "outbid":
            await send_outbid_notification_now(context, payload)
        elif kind == "purchase_card":   # an order placed in the Mini App store: the card + «send the receipt here»
            await _send_purchase_card(context, payload)
        elif kind == "receipt_review":  # owner forward failed after attach — retry approve/reject DM
            await _send_receipt_review(context, payload)
        elif kind == "purchase_approved":  # Zibal auto-approve: player + owner + ops + buy channel
            await _send_purchase_approved(context, payload)
        elif kind == "group_post":   # e.g. the «ارباب سایه» announcement (game/shadow.py)
            try:
                await context.bot.send_message(chat_id=payload["chat_id"], text=payload["text"], parse_mode="HTML")
            except TelegramError:
                pass
        elif kind == "dm":   # a «صندوق نامه» letter (game/alliance_recruit.send_mail) told in private too
            from bot.handlers.alliance_recruit import send_mail_dm

            await send_mail_dm(context, payload)
        elif kind == "spit_started":   # a friend opened this player's «تف‌بازی» link in the Mini App
            from bot.handlers.spit import send_started

            await send_started(context, payload)


async def send_war_notifications_now(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send active 1-day alliance war notifications (start, 6h reminder, 30m reminder)."""
    try:
        from game.alliance import collect_war_notifications
        from bot.buttons import BATTLE, CONFIRM, btn
        from game.media import get_feature_image_path

        war_notifs = await run_db(collect_war_notifications)
        if not war_notifs:
            return

        war_kb = InlineKeyboardMarkup([
            [btn("⚔️ شرکت در جنگ", emoji_key="btn_war", style=BATTLE, callback_data="ally_war1d")],
            [btn("منوی اصلی", emoji_key="btn_lab", style=CONFIRM, callback_data="menu:me")],
        ])
        war_photo = get_feature_image_path("alliance")

        for notif in war_notifs:
            uid = notif["user_id"]
            txt = notif["text"]
            try:
                if war_photo and os.path.exists(war_photo):
                    cached_fid = get_cached_file_id(war_photo)
                    if cached_fid:
                        try:
                            await context.bot.send_photo(
                                chat_id=uid, photo=cached_fid, caption=txt, parse_mode="HTML", reply_markup=war_kb
                            )
                            await asyncio.sleep(SEND_DELAY_SECONDS)
                            continue
                        except Exception:
                            invalidate_cached_file_id(war_photo)
                    with open(war_photo, "rb") as f:
                        resp = await context.bot.send_photo(
                            chat_id=uid, photo=f, caption=txt, parse_mode="HTML", reply_markup=war_kb
                        )
                    if resp and resp.photo:
                        store_cached_file_id(war_photo, resp.photo[-1].file_id)
                else:
                    await context.bot.send_message(
                        chat_id=uid, text=txt, parse_mode="HTML", reply_markup=war_kb
                    )
            except Forbidden:
                await run_db(_opt_out, uid)
            except TelegramError:
                pass
            await asyncio.sleep(SEND_DELAY_SECONDS)
    except Exception:
        pass


def _opt_out(user_id: int) -> None:
    """A player who blocked the bot shouldn't be retried — turn their master
    switch off so the collector stops queueing DMs for them."""
    from bio_lab.models import User

    User.objects.filter(id=user_id).update(notifications_on=False)


async def notify_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    # daily alliance-treasury reward (day-guarded; settles once per day) — do it here so
    # it fires without needing a user to open a screen, then DM the winning members.
    # Runs BEFORE the average sampler so it settles on the day's finished averages.
    try:
        from game.season import settle_daily_treasury

        for user_id, text in await run_db(settle_daily_treasury):
            try:
                await context.bot.send_message(chat_id=user_id, text=text, parse_mode="HTML")
            except Forbidden:
                await run_db(_opt_out, user_id)
            except TelegramError:
                pass
            await asyncio.sleep(SEND_DELAY_SECONDS)
    except Exception:  # noqa: BLE001 — a treasury hiccup must not block re-engagement DMs
        pass

    # sample every alliance's treasury into today's running average (for the treasury board)
    try:
        from game.alliance import sample_treasury_averages

        await run_db(sample_treasury_averages)
    except Exception:  # noqa: BLE001
        pass

    # Settle expired black market auctions and notify winners in private chat (PV)
    try:
        from game.blackmarket import settle_and_collect_winner_notifications

        bm_notifications = await run_db(settle_and_collect_winner_notifications)
        for user_id, text, boxes in bm_notifications:
            kb = None
            if boxes:
                from bot.buttons import CONFIRM

                kb = InlineKeyboardMarkup([[btn("باز کردن جعبه‌ها", emoji_key="btn_chest_open", style=CONFIRM, callback_data="bm:open")]])
            try:
                await context.bot.send_message(chat_id=user_id, text=text, parse_mode="HTML", reply_markup=kb)
            except Forbidden:
                await run_db(_opt_out, user_id)
            except TelegramError:
                pass
            await asyncio.sleep(SEND_DELAY_SECONDS)
    except Exception:  # noqa: BLE001
        pass

    # Alliance 1-Day War Notifications (Start, 6h reminder, 30m reminder)
    try:
        await send_war_notifications_now(context)
    except Exception:  # noqa: BLE001
        pass

    pending = await run_db(collect_due)
    await _deliver(context, pending)

    # silent autogift → ops hub «gifts» (players get no DM by design)
    try:
        import logging

        from game import autogift, ops_hub

        note = await run_db(autogift.pop_ops_note)
        if note:
            await ops_hub.send_text(context.bot, "gifts", note)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("autogift ops note failed")


# ── delivery: per-type opt-outs, a daily cap on broadcasts, one message per player ──
# marker → category the player can switch off in «پروفایل ← اعلان‌ها» (User.notify_off)
NOTIFY_CATEGORIES = {
    "timers": ("⏱ تایمرها", "تخم، ساختمان، اعزام، جعبه و پر شدن انرژی"),
    "attacks": ("⚔️ حمله‌ها", "وقتی به آزمایشگاهت حمله می‌شه"),
    "events": ("🎪 رویدادها", "غول سرگردان، جام، جشنواره و رویداد هفته"),
    "reminders": ("🎁 یادآوری‌ها", "باکس رایگان، جایزه‌ی روزانه و باکس مأموریت"),
    "comeback": ("🎁 هدیه‌ی برگشت", "وقتی یه هفته سر نزدی، خبر هدیه‌ای که منتظرته"),
    "invites": ("✉️ دعوت اتحاد", "پیام دعوت به اتحاد (دعوت‌ها توی صندوق نامه می‌مونن)"),
}
_MARKER_CATEGORY = {
    "timer": "timers", "cave": "timers", "buildings": "timers", "dispatch": "timers",
    "arena": "timers", "arena_chest_ready": "timers", "serum_ready": "timers",
    "worldboss": "events", "tournament": "events", "tournament_prize": "events", "festival": "events", "events": "events",
    "free_box_reminder": "reminders", "missions": "reminders", "nudge": "reminders",
    "newbie": "reminders", "egg": "reminders",
    # "gift" intentionally omitted — شارژ همگانی must always deliver (not capped /
    # not muted with reminders); players thought the credit never landed.
}
# Broadcast-type DMs (events + reminders) a player gets per day at most. Timers and attack
# reports answer something the player did, so they are never capped. Timers are merged with
# the rest; each attack report is a message of its own (its buttons belong to it).
DAILY_BROADCAST_CAP = 4
_broadcast_sent: dict[tuple[str, int], int] = {}


def _category(marker, payload) -> str | None:
    if isinstance(marker, str) and marker.startswith("arena_revenge"):
        return "attacks"
    if marker is None and payload:  # a defense report without a revenge button
        return "attacks"
    return _MARKER_CATEGORY.get(marker)


def _prefs_sync(user_ids):
    from bio_lab.models import User

    return dict(User.objects.filter(id__in=user_ids).values_list("id", "notify_off"))


def _decorate(item) -> dict:
    """(user_id, text[, marker[, payload]]) → what to send: text, buttons, photo, category."""
    user_id, text = item[0], item[1]
    marker = item[2] if len(item) > 2 else None
    payload = item[3] if len(item) > 3 else None
    photo_path = None
    if marker == "arena":
        reply_markup = _arena_button()
    elif marker == "worldboss":
        from bot.buttons import BATTLE

        reply_markup = InlineKeyboardMarkup(
            [[btn("غول سرگردان", emoji_key="btn_worldboss", style=BATTLE, callback_data="menu:worldboss")]]
        )
    elif marker == "worldboss_chests":
        from bot.buttons import BATTLE, CONFIRM

        reply_markup = InlineKeyboardMarkup([
            [btn("باز کردن جعبه‌ها", emoji_key="btn_chest_open", style=CONFIRM, callback_data="wboss:open:all")],
            [btn("غول سرگردان", emoji_key="btn_worldboss", style=BATTLE, callback_data="menu:worldboss")],
        ])
    elif marker == "tournament_prize":
        from bot.buttons import BATTLE, CONFIRM

        reply_markup = InlineKeyboardMarkup([
            [btn("باز کردن جعبه", emoji_key="btn_chest_open", style=CONFIRM, callback_data="tour:open")],
            [btn("جام آخر هفته", emoji_key="btn_tournament", style=BATTLE, callback_data="menu:tournament")],
        ])
    elif marker == "tournament":
        from bot.buttons import BATTLE

        reply_markup = InlineKeyboardMarkup(
            [[btn("جام آخر هفته", emoji_key="btn_tournament", style=BATTLE, callback_data="menu:tournament")]]
        )
    elif marker == "festival":
        reply_markup = InlineKeyboardMarkup(
            [[btn("جشنواره", emoji_key="btn_festival", style=NAV, callback_data="menu:festival")]]
        )
        from game.media import get_feature_image_path

        photo_path = get_feature_image_path("festival")
    elif marker in ("missions", "events"):
        label, key = ("مأموریت‌ها", "btn_missions") if marker == "missions" else ("رویداد این هفته", "btn_events")
        reply_markup = InlineKeyboardMarkup([[btn(label, emoji_key=key, style=NAV, callback_data=f"menu:{marker}")]])
    elif marker == "newbie":
        from bot.buttons import CONFIRM

        reply_markup = InlineKeyboardMarkup(
            [[btn("تقویم تازه‌وارد", emoji_key="btn_confirm", style=CONFIRM, callback_data="nb:open")]]
        )
    elif marker == "egg":
        from bot.buttons import CONFIRM
        from game.media import FEATURES_DIR

        reply_markup = InlineKeyboardMarkup([[btn("شکستن تخم", emoji_key="btn_hatch", style=CONFIRM, callback_data="onboarding:egg:1")]])
        photo_path = str(FEATURES_DIR / "first_hatch.png")
    elif marker == "cave":
        from bot.buttons import PRIMARY

        reply_markup = InlineKeyboardMarkup(
            [[btn("غار", emoji_key="btn_breeding", style=PRIMARY, callback_data="menu:breeding")]]
        )
    elif marker == "buildings":
        from bot.buttons import PRIMARY

        reply_markup = InlineKeyboardMarkup(
            [[btn("ساختمان‌ها", emoji_key="btn_buildings", style=PRIMARY, callback_data="menu:buildings")]]
        )
    elif marker == "dispatch":
        from bot.buttons import PRIMARY

        reply_markup = InlineKeyboardMarkup(
            [[btn("اعزام", emoji_key="btn_dispatch", style=PRIMARY, callback_data="menu:dispatch")]]
        )
    elif marker in ("nudge", "gift"):
        reply_markup = InlineKeyboardMarkup(
            [[btn("امروز", emoji_key="btn_today", style=NAV, callback_data="menu:today")]]
        )
    elif marker == "serum_ready":
        from bot.buttons import CONFIRM
        reply_markup = InlineKeyboardMarkup([[btn("آزمایشگاه سرم", emoji_key="btn_serums", style=CONFIRM, callback_data="sr:home:m")]])
    elif marker == "arena_chest_ready":
        chest_id, tier = payload if isinstance(payload, (tuple, list)) else (payload, "silver")
        from bot.buttons import CONFIRM
        from game.media import get_arena_chest_image_path
        reply_markup = InlineKeyboardMarkup([
            [btn("باز کردن جعبه", emoji_key="btn_chest_open", style=CONFIRM, callback_data=f"arena_chest_open:{chest_id}")],
            [btn("منوی اصلی", style=NAV, callback_data="menu:me")],
        ])
        photo_path = get_arena_chest_image_path(tier, "ready")
    elif marker == "free_box_reminder":
        from bot.buttons import SHOP
        from game.media import get_feature_image_path
        rows = []
        unclaimed = payload or ["bronze", "silver"]
        if "bronze" in unclaimed:
            rows.append([btn("باکس نایاب رایگان", emoji_key="btn_diamond_box", style=SHOP, callback_data="dbox_pick:bronze")])
        if "silver" in unclaimed:
            rows.append([btn("باکس حماسی رایگان", emoji_key="btn_diamond_box", style=SHOP, callback_data="dbox_pick:silver")])
        rows.append([btn("منوی اصلی", style=NAV, callback_data="menu:me")])
        reply_markup = InlineKeyboardMarkup(rows)
        photo_path = get_feature_image_path("diamond_box")
    elif marker == "lab_unlock":
        reply_markup = _lab_unlock_keyboard(payload)
    elif marker == "referral":
        from bot.buttons import CONFIRM

        reply_markup = InlineKeyboardMarkup(
            [[btn("دعوت رفیق", emoji_key="btn_referral", style=CONFIRM, callback_data="menu:referral")]]
        )
    elif marker in ("war_settle", "war_chests"):
        reply_markup = None
        if marker == "war_chests":  # rallied → reward chests waiting to be opened
            from bot.buttons import CONFIRM

            reply_markup = InlineKeyboardMarkup(
                [[btn("جعبه‌های جنگ", emoji_key="btn_chest_open", style=CONFIRM, callback_data="ally_war_open")]]
            )
        if payload:  # won
            photo_path = get_notify_image_path("war_win")
    elif isinstance(marker, str) and marker.startswith("arena_revenge:"):
        reply_markup = _defense_report_keyboard(payload, int(marker.split(":")[1]))
    else:
        reply_markup = _defense_report_keyboard(payload)
    return {"user_id": user_id, "text": text, "markup": reply_markup, "photo": photo_path,
            "category": _category(marker, payload), "marker": marker}


def _merge(parts: list[dict]) -> dict:
    """Several DMs for one player in the same tick → ONE message: the texts stacked, the
    buttons of each kept (deduplicated, at most 5 rows), no photo."""
    if len(parts) == 1:
        return parts[0]
    rows, seen = [], set()
    for part in parts:
        for row in (part["markup"].inline_keyboard if part["markup"] else ()):
            key = tuple(b.callback_data or b.url for b in row)
            if key in seen or key == ("menu:me",):
                continue
            seen.add(key)
            rows.append(list(row))
    text = "\n\n━━━━━━━━━━\n".join(part["text"] for part in parts)
    return {"user_id": parts[0]["user_id"], "text": text[:3900],
            "markup": InlineKeyboardMarkup(rows[:5]) if rows else None, "photo": None, "category": None}


async def _deliver(context, pending) -> None:
    from game.daily import today_str

    if not pending:
        return
    decorated = [_decorate(item) for item in pending]
    try:
        prefs = await run_db(_prefs_sync, list({d["user_id"] for d in decorated})) or {}
    except Exception:  # noqa: BLE001 — a prefs hiccup must not drop the whole batch
        prefs = {}
    day = today_str()
    for key in [k for k in _broadcast_sent if k[0] != day]:
        _broadcast_sent.pop(key, None)

    by_user: dict[int, list[dict]] = {}
    batches: list[list[dict]] = []   # what goes out: one message per batch
    for d in decorated:
        category = d["category"]
        if category and category in (prefs.get(d["user_id"]) or "").split(","):
            continue  # the player switched this kind off
        if category in ("events", "reminders"):
            sent = _broadcast_sent.get((day, d["user_id"]), 0)
            if sent >= DAILY_BROADCAST_CAP:
                continue
            _broadcast_sent[(day, d["user_id"])] = sent + 1
        if category == "attacks":
            batches.append([d])   # its own message: «انتقام» has to sit right under its report
            continue
        if d["user_id"] not in by_user:
            batches.append(by_user.setdefault(d["user_id"], []))
        by_user[d["user_id"]].append(d)

    for parts in batches:
        user_id = parts[0]["user_id"]
        msg = _merge(parts)
        text, reply_markup, photo_path = msg["text"], msg["markup"], msg["photo"]
        try:
            if photo_path and os.path.exists(photo_path):
                cached_fid = get_cached_file_id(photo_path)
                if cached_fid:
                    try:
                        await context.bot.send_photo(
                            chat_id=user_id, photo=cached_fid, caption=text, parse_mode="HTML", reply_markup=reply_markup
                        )
                        await asyncio.sleep(SEND_DELAY_SECONDS)
                        continue
                    except Exception:
                        invalidate_cached_file_id(photo_path)
                with open(photo_path, "rb") as f:
                    res = await context.bot.send_photo(
                        chat_id=user_id, photo=f, caption=text, parse_mode="HTML", reply_markup=reply_markup
                    )
                if res and res.photo:
                    store_cached_file_id(photo_path, res.photo[-1].file_id)
            else:
                await context.bot.send_message(
                    chat_id=user_id, text=text, parse_mode="HTML", reply_markup=reply_markup
                )
        except Forbidden:
            await run_db(_opt_out, user_id)  # blocked the bot / never opened DMs
        except TelegramError:
            pass  # transient — the row is already marked, so it just won't retry
        await asyncio.sleep(SEND_DELAY_SECONDS)


async def _send_levelup_items(context, items) -> None:
    for item in items:
        user_id, text = item[0], item[1]
        features = item[3] if len(item) > 3 else None
        try:
            await context.bot.send_message(
                chat_id=user_id, text=text, parse_mode="HTML",
                reply_markup=_lab_unlock_keyboard(features),
            )
        except Forbidden:
            await run_db(_opt_out, user_id)
        except TelegramError:
            pass


async def levelup_drain_handler(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs right after every update's main handler (registered in a late group). If an
    action just raised someone's lab level, their «🎉 level up» DM goes out NOW — no wait
    for the 5-minute notifier. A cheap in-memory flag makes this a no-op on quiet updates."""
    from game import lab

    if not lab.has_pending_levelups():
        return
    items = await run_db(collect_immediate_levelups)
    if items:
        await _send_levelup_items(context, items)


AUTOBACKUP_CHECK_SECONDS = 1800  # check every 30 min; the interval itself gates the actual run
BACKUP_TIMEOUT_SECONDS = 900


async def make_backup(label: str) -> dict:
    """Build a DB backup in a SEPARATE process (`manage.py make_backup`) → {"name", "path"}.

    A backup serialises the whole database. Inside the bot that work holds the GIL for
    long stretches, and the bot froze for 10-25 s for everyone each time an auto backup
    ran (prod, 2026-12-03 — «اتک» and its buttons hung). Falls back to the thread pool
    only when manage.py isn't there."""
    import json
    import sys
    from pathlib import Path

    from django.conf import settings

    manage = Path(settings.BASE_DIR) / "manage.py"
    if not manage.exists():
        from game.backup import create_backup

        meta = await run_db(create_backup, label)
        return {"name": meta["name"], "path": str(meta["path"])}
    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(manage), "make_backup", label,
        cwd=str(manage.parent), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), BACKUP_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise OSError("backup timed out")
    if proc.returncode != 0:
        raise OSError("backup failed: " + err.decode("utf-8", "replace")[-300:])
    return json.loads(out.decode("utf-8").strip().splitlines()[-1])


async def autobackup_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """If the owner turned on auto-backup and its interval has elapsed, build a DB
    backup and send it to the ops hub (backup topic) or the configured chat / owner DM."""
    from config import OWNER_TELEGRAM_ID
    from game import botconfig, ops_hub

    if not await run_db(botconfig.due_backup):
        return
    try:
        meta = await make_backup("auto")
        caption = "💾 بکاپ خودکار دیتابیس"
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
        await run_db(botconfig.mark_backup_done)
    except (Forbidden, TelegramError, OSError):
        # six days of failed backups went unnoticed because this was silent (2026-12-29)
        logging.getLogger(__name__).warning("auto backup failed", exc_info=True)
    finally:
        # the copy on Telegram is the backup; the server only keeps the newest couple
        from game.backup import prune_auto_backups

        try:
            await run_db(prune_auto_backups)
        except Exception:  # noqa: BLE001
            pass


CACHE_PRUNE_SECONDS = 1800


async def cache_prune_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep the composited-image cache small (game.media.prune_cache)."""
    from game.media import prune_cache

    try:
        removed, freed = await run_db(prune_cache)
        if removed:
            import logging

            logging.getLogger(__name__).info("image cache: removed %s files, %.0f MB", removed, freed / 1048576)
    except Exception:  # noqa: BLE001 — housekeeping must never take the bot down
        import logging

        logging.getLogger(__name__).exception("image cache prune failed")


async def metrics_handler(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every update's real handler: notes «this player was active this hour»
    and which button was pressed (game/metrics.py). In-memory only — no query, no await."""
    from game import metrics

    user, chat, query = update.effective_user, update.effective_chat, update.callback_query
    if user is None or user.is_bot:
        return
    private = chat is not None and chat.type == "private"
    if query is not None:
        metrics.mark(user.id, private)
        metrics.click(query.data)
    elif private:
        metrics.mark(user.id, True)


async def metrics_flush_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    from game import metrics

    try:
        await run_db(metrics.flush)
    except Exception:  # noqa: BLE001 — statistics must never take the bot down
        import logging

        logging.getLogger(__name__).exception("metrics flush failed")


async def stats_snapshot_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Hourly: today's game totals for «آمار کلی» (game/admin_stats.snapshot_today)."""
    import logging

    from game import admin_stats

    try:
        await run_db(admin_stats.snapshot_today)
    except Exception:  # noqa: BLE001 — statistics must never break the bot
        logging.getLogger(__name__).exception("stats snapshot failed")


async def ops_daily_digest_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Once a day (00:20 Tehran): finance / security / stats / nightly digests into ops hub."""
    import datetime
    import logging

    from django.utils import timezone

    from game import ops_hub

    day = timezone.localdate() - datetime.timedelta(days=1)

    try:
        digests = await run_db(ops_hub.build_daily_digests, day)
    except Exception:
        logging.getLogger(__name__).exception("ops daily digest build failed")
        return
    for key in ("finance", "security", "stats", "nightly"):
        text = digests.get(key)
        if not text:
            continue
        try:
            await ops_hub.send_text(context.bot, key, text)
        except Exception:
            logging.getLogger(__name__).exception("ops daily digest send failed key=%s", key)


ARENA_POWER_SECONDS = 60


async def arena_power_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep the saved account powers of the arena search fresh (game/fairplay.py): a short
    batch per run, so it never holds a DB thread for long."""
    from game import fairplay

    try:
        await run_db(fairplay.refresh_some)
    except Exception:  # noqa: BLE001 — a search still counts the real power itself
        import logging

        logging.getLogger(__name__).exception("arena power refresh failed")


async def metrics_prune_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    from game import metrics

    try:
        await run_db(metrics.prune)
    except Exception:  # noqa: BLE001
        pass


def register(application) -> None:
    application.add_handler(TypeHandler(Update, metrics_handler, block=False), group=-50)
    # Immediate level-up delivery: a late-group TypeHandler drains any level-up queued
    # by the action just handled, so the DM is sent within the same interaction (no
    # 5-minute wait). block=False → fire-and-forget, never delays the update. Registered
    # before the job-queue guard so it works even without the job-queue extra.
    application.add_handler(TypeHandler(Update, levelup_drain_handler, block=False), group=100)

    job_queue = application.job_queue
    if job_queue is None:
        # the python-telegram-bot[job-queue] extra isn't installed; run without
        # push notifications rather than crashing the bot.
        import logging

        logging.getLogger(__name__).warning("JobQueue unavailable — push notifications disabled.")
        return
    job_queue.run_repeating(notify_job, interval=NOTIFY_INTERVAL_SECONDS, first=30)
    job_queue.run_repeating(metrics_flush_job, interval=60, first=45)
    job_queue.run_repeating(outbox_job, interval=OUTBOX_INTERVAL_SECONDS, first=20)
    job_queue.run_repeating(arena_power_job, interval=ARENA_POWER_SECONDS, first=75)
    job_queue.run_repeating(metrics_prune_job, interval=86400, first=3600)
    job_queue.run_repeating(stats_snapshot_job, interval=3600, first=300)
    job_queue.run_repeating(autobackup_job, interval=AUTOBACKUP_CHECK_SECONDS, first=120)
    job_queue.run_repeating(cache_prune_job, interval=CACHE_PRUNE_SECONDS, first=90)
    try:
        from datetime import time as _time
        from zoneinfo import ZoneInfo

        job_queue.run_daily(
            ops_daily_digest_job,
            time=_time(0, 20, tzinfo=ZoneInfo("Asia/Tehran")),
            name="ops_daily_digest",
        )
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("ops_daily_digest schedule failed")

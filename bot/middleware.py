from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ApplicationHandlerStop, ContextTypes, TypeHandler

from bio_lab.models import User
from bio_lab.repository import get_or_create_user
from bot.buttons import CONFIRM, DANGER, PRIMARY, back_btn, btn
from bot.utils import run_db, safe_edit_message_text
from config import OWNER_TELEGRAM_ID
from game import keywords
from game.emoji import get_emoji
from game.force_join import NOT_JOINED_STATUSES, active_channels, grant_reward_if_unclaimed

FORCE_JOIN_CHECK_CALLBACK = "forcejoin_check"

_GROUP_CHAT_TYPES = ("group", "supergroup")


def _is_group_bot_invocation(update: Update) -> bool:
    """In a group, decide whether this update is actually aimed at the bot.

    The ban / force-join gates run on *every* update. In a group where the bot
    can read all messages that would mean replying "join the channel" (or "you're
    banned") to ordinary chatter — so in groups we only gate real invocations:
    a callback on one of our buttons, a slash command, or a recognised game word.
    Everything else is left alone (handle_group_text stays quiet on it too).
    """
    if update.callback_query is not None:
        return True
    message = update.effective_message
    if message is None or not message.text:
        return False
    text = message.text
    if text.startswith("/"):
        return True
    return keywords.match(text) is not None


def _gate_applies(update: Update) -> bool:
    """Whether the ban / force-join gate should run for this update at all.

    Always in private chats; in groups only for actual bot invocations."""
    chat = update.effective_chat
    if chat is not None and chat.type in _GROUP_CHAT_TYPES:
        return _is_group_bot_invocation(update)
    return True


def _mark_started_sync(tg_user) -> None:
    """Flip the public /api/started/ flag the instant someone presses /start — done HERE
    (before the gates) so a user who started the bot counts as 'started' even while
    they're still stuck behind the bot's OWN force-join gate. It's a plain «did they
    press /start», nothing about join requirements."""
    user, _ = get_or_create_user(tg_user)
    if not user.started_gate:
        user.started_gate = True
        user.save(update_fields=["started_gate"])


async def note_origin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """First of all: what this update is, so a player created while it is handled gets the right
    «از کجا اومده» (game/origin.py). In memory only, no DB."""
    from bot import brief
    from game.origin import note_update

    brief.set_for(update.effective_chat)   # a group gets the short cards
    user, chat, message = update.effective_user, update.effective_chat, update.message
    if user is not None:
        note_update(user.id, chat.type if chat else None, chat.id if chat else None, chat.title if chat else None,
                    message.text if message else None)


async def capture_referral(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every gate (group=-3). Marks the user 'started' on the raw /start, and
    stashes a `/start ref_<id>` payload in user_data so it survives the force-join gate —
    which raises ApplicationHandlerStop on a brand-new invitee's first message and would
    otherwise drop both. Never stops propagation; the ban/join gates and /start still run."""
    message = update.effective_message
    if message is None or not message.text or not message.text.startswith("/start"):
        return
    chat = update.effective_chat
    if chat is not None and chat.type == "private":
        await run_db(_mark_started_sync, update.effective_user)
    context.user_data.pop("resume_hatch", None)
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return
    from bot.handlers.group_start import LINK, link_from

    link = link_from(parts[1].strip())
    if link:   # from a group: the tutorial shows the way back
        context.user_data[LINK] = link
    from game.referral import parse_payload

    ref = parse_payload(parts[1].strip())
    if ref is not None:
        context.user_data["pending_referrer"] = ref
    from game.challenge import parse_payload as parse_duel

    duel = parse_duel(parts[1].strip())
    if duel is not None:
        context.user_data["pending_duel"] = duel
    from game.spitgame import parse_link as parse_spit

    spit = parse_spit(parts[1].strip())
    if spit is not None and spit != "how":
        context.user_data["pending_spit"] = spit
    from game.account_transfer import parse_payload as parse_axfer

    axfer = parse_axfer(parts[1].strip())
    if axfer is not None:
        context.user_data["pending_axfer"] = axfer
    from game.ads import parse_payload as parse_campaign

    campaign = parse_campaign(parts[1].strip())
    if campaign is not None:
        context.user_data["pending_campaign"] = parts[1].strip()
        if update.effective_user is not None:
            await run_db(_record_campaign_open, update.effective_user.id, parts[1].strip())


def _record_campaign_open(user_id, payload):
    from game.ads import record_open

    record_open(user_id, payload)


def _create_user_and_bind_referral(tg_user, referrer_id, campaign_payload=None):
    """Get-or-create the User and, if a referral payload came with this /start, bind it
    immediately (persisted to the DB), so an invite counts even if the invitee is still
    stuck behind the force-join gate when the bot restarts."""
    user, was_created = get_or_create_user(tg_user)
    if referrer_id is not None:
        from game.referral import register_referral

        register_referral(user, was_created, referrer_id)
    if campaign_payload:
        from game.ads import bind_link

        bind_link(user, was_created, campaign_payload)
    return user


import asyncio
import logging
import time

_BAN_CACHE: dict[int, tuple[bool, float]] = {}
_ACTIVE_CHANNELS_CACHE: tuple[list, float] = ([], 0.0)


def _cached_active_channels(force_refresh: bool = False) -> list:
    global _ACTIVE_CHANNELS_CACHE
    now = time.monotonic()
    channels, expiry = _ACTIVE_CHANNELS_CACHE
    if not force_refresh and now < expiry:
        return channels
    channels = list(active_channels())
    _ACTIVE_CHANNELS_CACHE = (channels, now + 60.0)
    return channels


_ACTIVE_SEEN: set[int] = set()
_ACTIVE_DAY = [""]


def _mark_active_day(user_id: int) -> None:
    """Count the separate days a player plays (User.active_days) — the invite system's
    anti-fake gate. One UPDATE per player per day; the in-memory set skips the rest."""
    from django.db.models import F

    from game.daily import today_str

    today = today_str()
    if _ACTIVE_DAY[0] != today:
        _ACTIVE_SEEN.clear()
        _ACTIVE_DAY[0] = today
    if user_id in _ACTIVE_SEEN:
        return
    counted = User.objects.filter(id=user_id).exclude(last_active_day=today).update(
        last_active_day=today, active_days=F("active_days") + 1)
    if counted or User.objects.filter(id=user_id, last_active_day=today).exists():
        _ACTIVE_SEEN.add(user_id)   # no row yet (a brand-new player) → try again on the next update
    if counted:
        try:
            from game.referral import settle_referred_now

            friend = User.objects.filter(id=user_id).first()
            if friend is not None:
                settle_referred_now(friend)
        except Exception:  # noqa: BLE001 — day counting must never block an update
            pass


def _is_banned_sync(user_id: int, username=None, first_name=None) -> bool:
    now = time.monotonic()
    cached = _BAN_CACHE.get(user_id)
    if cached is not None and now < cached[1]:
        # Still refresh the Telegram handle when we already have a DB hop skipped —
        # a cheap UPDATE IF CHANGED so @username stays current even on cache hits.
        # (Done only every ~60s via a side cache key below would miss renames; instead
        # profile sync runs on the miss path + in get_or_create_user handlers.)
        return cached[0]
    try:
        _mark_active_day(user_id)
    except Exception:  # noqa: BLE001 — day counting must never block an update
        pass
    # Keep @username / first_name current whenever we already pay for a DB round-trip.
    try:
        from bio_lab.repository import sync_user_profile

        row = User.objects.filter(id=user_id).first()
        if row is not None:
            sync_user_profile(row, username=username, first_name=first_name)
            banned = bool(row.is_banned)
        else:
            banned = False
    except Exception:  # noqa: BLE001 — profile sync must never block the ban gate
        banned = User.objects.filter(id=user_id, is_banned=True).exists()
    if len(_BAN_CACHE) >= 20_000:   # bounded: drop the oldest quarter (a miss just re-checks)
        for key in list(_BAN_CACHE)[:5_000]:
            _BAN_CACHE.pop(key, None)
    _BAN_CACHE[user_id] = (banned, now + 60.0)
    return banned


# Throttle profile sync on ban-cache hits so a rename still lands within ~2 minutes
# without a DB write on every button tap.
_PROFILE_SYNC_AT: dict[int, float] = {}
_PROFILE_SYNC_EVERY = 120.0  # seconds


def _maybe_sync_profile_sync(user_id: int, username=None, first_name=None) -> None:
    now = time.monotonic()
    last = _PROFILE_SYNC_AT.get(user_id, 0.0)
    if now - last < _PROFILE_SYNC_EVERY:
        return
    _PROFILE_SYNC_AT[user_id] = now
    if len(_PROFILE_SYNC_AT) > 20_000:
        for key in list(_PROFILE_SYNC_AT)[:5_000]:
            _PROFILE_SYNC_AT.pop(key, None)
    row = User.objects.filter(id=user_id).first()
    if row is None:
        return
    from bio_lab.repository import sync_user_profile

    sync_user_profile(row, username=username, first_name=first_name)


async def enforce_ban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every other handler (registered in group=-2, highest priority).
    Blocked players never reach game logic — this is the single place a ban is
    enforced."""
    user = update.effective_user
    if user is None or user.id == OWNER_TELEGRAM_ID:
        return
    if not _gate_applies(update):
        return  # ordinary group chatter — never gate it
    # Answer from the in-memory cache right here on the event loop when it's warm —
    # this gate runs on EVERY update, and a thread-pool hop just to read a dict made
    # each button wait in the same queue as real database work.
    cached = _BAN_CACHE.get(user.id)
    if cached is not None and time.monotonic() < cached[1]:
        banned = cached[0]
        # Periodic profile refresh even on a warm ban cache (username renames).
        try:
            await run_db(
                _maybe_sync_profile_sync, user.id,
                getattr(user, "username", None), getattr(user, "first_name", None),
            )
        except Exception:  # noqa: BLE001
            pass
    else:
        banned = await run_db(
            _is_banned_sync, user.id,
            getattr(user, "username", None), getattr(user, "first_name", None),
        )
    if banned:
        if update.callback_query is not None:
            try:
                await update.callback_query.answer("🚫 دسترسیت به این بات مسدود شده.", show_alert=True)
            except Exception:  # noqa: BLE001
                pass
        elif update.effective_message is not None:
            await update.effective_message.reply_text("🚫 دسترسیت به این بات مسدود شده.")
        raise ApplicationHandlerStop


def _join_gate_keyboard(missing_channels) -> InlineKeyboardMarkup:
    rows = []
    for ch in missing_channels:
        url = ch.invite_link or (f"https://t.me/{ch.username}" if ch.username else None)
        if url is None:
            continue
        name = ch.title or ("@" + ch.username if ch.username else "کانال")
        label = f"🔵 استارت {name}" if ch.kind == "bot" else f"🔵 عضویت در {name}"
        rows.append([btn(label, emoji_key="btn_join", style=PRIMARY, url=url)])
    rows.append([btn("بررسی مجدد عضویت", emoji_key="btn_recheck", style=CONFIRM, callback_data=FORCE_JOIN_CHECK_CALLBACK)])
    return InlineKeyboardMarkup(rows)


def _reward_summary(channel) -> str:
    """Human-readable one-time join reward for a channel, or '' if it has none."""
    parts = []
    if channel.reward_coins:
        parts.append(f"{channel.reward_coins} {get_emoji('coin')}")
    if channel.reward_dna:
        parts.append(f"{channel.reward_dna} {get_emoji('dna')}")
    if channel.reward_diamonds:
        parts.append(f"{channel.reward_diamonds} {get_emoji('diamond')}")
    return " + ".join(parts)


def _join_gate_text(missing_channels) -> str:
    kinds = {getattr(ch, "kind", "channel") for ch in missing_channels}
    if kinds == {"bot"}:
        head, body = "🤖 <b>نیازمند استارت ربات</b>", "برای استفاده از ربات و دریافت پاداش، اول ربات‌های زیر رو استارت کن:"
    else:
        where = "کانال‌ها و گروه‌ها" if "group" in kinds else "کانال‌ها"
        tail = " (و ربات‌ها رو استارت کنید)" if "bot" in kinds else ""
        head, body = f"📡 <b>نیازمند عضویت در {where}</b>", f"برای استفاده از ربات و دریافت پاداش، ابتدا باید در تمام {where}ی زیر عضو شوید{tail}:"
    lines = [head, body, ""]
    for ch in missing_channels:
        name = ch.title or (f"@{ch.username}" if ch.username else "کانال")
        kind = getattr(ch, "kind", "channel")
        icon = {"group": "👥", "bot": "🤖"}.get(kind, "📢")
        lines.append(f"• {icon} <b>{name}</b>" + (" · <i>استارت کن</i>" if kind == "bot" else ""))
        for amount, emo in ((ch.reward_coins, "coin"), (ch.reward_dna, "dna"), (ch.reward_diamonds, "diamond")):
            if amount:
                lines.append(f"   ◦ {get_emoji(emo)} <code>{amount:,}</code>")
    lines += ["", "📌 پس از عضویت (و استارت ربات‌ها) روی دکمه «بررسی مجدد عضویت» کلیک کنید."]
    return "\n".join(lines)


async def enforce_force_join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs after enforce_ban (registered in group=-1). Blocks every interaction
    for a player who hasn't joined all currently-active RequiredChannel rows, and
    grants each channel's one-time join reward the first time a player clears it.

    Caches which channel ids a player has already cleared in `context.user_data`
    so normal traffic doesn't re-call the Telegram API (get_chat_member) or hit the
    database on every single update — only re-checked when a new required channel
    appears, or when the player explicitly taps "بررسی مجدد عضویت"."""
    user = update.effective_user
    if user is None or user.id == OWNER_TELEGRAM_ID:
        return
    if not _gate_applies(update):
        return  # ordinary group chatter — never gate it
    if update.effective_chat is not None and update.effective_chat.type == "channel":
        return  # somebody joined our channel (chat_member): not a player, and no row for them (166 in 5 days)

    is_check_callback = (
        update.callback_query is not None and update.callback_query.data == FORCE_JOIN_CHECK_CALLBACK
    )
    chat = update.effective_chat
    if chat is not None and chat.type in _GROUP_CHAT_TYPES:
        # owner's call (2026-10-30): playing in a group never needs the channels — a newcomer's
        # first game there must not hit a join wall. The private chat keeps the gate.
        if is_check_callback:   # «بررسی مجدد» on an old prompt left in the group
            await update.callback_query.answer("توی گروه عضویت لازم نیست؛ بازی کن!")
            raise ApplicationHandlerStop
        return

    # same idea as the ban gate: only go to the thread pool when the 60s cache has
    # expired (or the player pressed «بررسی مجدد», which must see fresh data)
    channels, _expiry = _ACTIVE_CHANNELS_CACHE
    if is_check_callback or time.monotonic() >= _expiry:
        channels = await run_db(_cached_active_channels, is_check_callback)
    if not channels:
        if is_check_callback:  # nobody else handles this button
            await update.callback_query.answer("الان عضویت اجباری فعالی نیست؛ /start رو بزن.")
            raise ApplicationHandlerStop
        return

    current_ids = frozenset(ch.id for ch in channels)
    passed_ids = context.user_data.get("force_join_passed_ids", frozenset())

    if current_ids <= passed_ids and not is_check_callback:
        return  # already verified for every channel that's currently required

    missing = []
    for ch in channels:
        if ch.kind == "bot":   # «استارت اجباری ربات»: that bot's own API answers
            from game.force_join import bot_started

            if await bot_started(ch, user.id) is False:
                missing.append(ch)
            continue
        try:
            member = await context.bot.get_chat_member(ch.chat_id, user.id)
        except TelegramError:
            continue  # bot likely isn't admin in that channel yet -- don't lock everyone out over it
        if member.status in NOT_JOINED_STATUSES:
            missing.append(ch)

    if missing:
        # Record that this person started the bot even though the join gate still
        # blocks their gameplay. Without this the User row is only created once
        # they clear the gate (below), so anything keyed on "has started the bot"
        # — the advertiser API included — would wrongly report them as absent
        # until they join. Creating the row here is free of side effects: join
        # rewards are still only granted on `just_passed`.
        # Create the row AND bind the referral NOW (using the ref_<id> payload that
        # capture_referral stashed in this same update) — so the referral survives a bot
        # restart before the invitee finishes the join gate. In-memory user_data would
        # otherwise be lost across a deploy and the invite would never count.
        await run_db(
            _create_user_and_bind_referral,
            user,
            context.user_data.get("pending_referrer"),
            context.user_data.get("pending_campaign"),
        )
        # Other deep links have their own continuations. Never replace those with an egg.
        if not is_check_callback:
            parts = (getattr(update.effective_message, "text", "") or "").split(maxsplit=1)
            if parts and parts[0].split("@")[0] == "/start":
                from game.ads import parse_payload as campaign
                from game.referral import parse_payload as referral
                if len(parts) == 1 or campaign(parts[1]) is not None or referral(parts[1]) is not None or parts[1].startswith("g_"):
                    context.user_data["resume_hatch"] = True
        context.user_data["force_join_passed_ids"] = frozenset()
        if update.callback_query is not None:
            try:
                await update.callback_query.answer(
                    "هنوز عضو همه‌ی کانال‌ها نشدی!" if is_check_callback else "اول عضویت اجباری رو کامل کن.",
                    show_alert=True,
                )
            except Exception:  # noqa: BLE001
                pass
        if is_check_callback:
            raise ApplicationHandlerStop
        if update.effective_message is not None:
            try:
                await update.effective_message.reply_text(
                    _join_gate_text(missing), parse_mode="HTML", reply_markup=_join_gate_keyboard(missing)
                )
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning("Failed to send force-join rich prompt: %s", e)
                try:
                    ch_names = ", ".join([f"@{c.username}" if c.username else (c.title or "کانال") for c in missing])
                    await update.effective_message.reply_text(
                        f"⚠️ برای ادامه ابتدا باید در کانال‌های زیر عضو شوید:\n{ch_names}"
                    )
                except Exception as inner_e:
                    logging.getLogger(__name__).warning("Failed to send fallback force-join text: %s", inner_e)
        raise ApplicationHandlerStop

    just_passed = not (current_ids <= passed_ids)
    context.user_data["force_join_passed_ids"] = current_ids

    granted = []
    if just_passed:
        db_user, _ = await run_db(get_or_create_user, user)
        for ch in channels:
            if await run_db(grant_reward_if_unclaimed, db_user, ch):
                granted.append(ch)

    if is_check_callback:
        await update.callback_query.answer("✅ عضویت تأیید شد!")
        confirm_line = "✅ <b>عضویتت تأیید شد!</b> حالا دوباره از /start یا منو استفاده کن."
        if granted:
            tot = {
                "coin": sum(ch.reward_coins for ch in granted),
                "dna": sum(ch.reward_dna for ch in granted),
                "diamond": sum(ch.reward_diamonds for ch in granted),
            }
            # reward first (the headline), the confirm/instruction line goes last
            lines = ["🎁 <b>جایزه‌ی عضویتت رو گرفتی:</b>"]
            for emo in ("coin", "dna", "diamond"):
                if tot[emo]:
                    lines.append(f"   ◦ {get_emoji(emo)} <code>+{tot[emo]:,}</code>")
            lines += ["", confirm_line]
            text = "\n".join(lines)
        else:
            text = confirm_line
        if context.user_data.pop("resume_hatch", False) and not any(
            context.user_data.get(key) for key in ("pending_duel", "pending_spit", "pending_axfer")
        ):
            from bot.handlers.private import first_hatch_card, prepare_first_hatch
            if await run_db(prepare_first_hatch, user):
                # The gate already persisted referral and campaign before asking for membership.
                context.user_data.pop("pending_campaign", None)
                context.user_data.pop("pending_referrer", None)
                await first_hatch_card(update, text.replace(confirm_line, "✅ عضویتت تأیید شد!") + "\n\n")
                raise ApplicationHandlerStop
            from bot.handlers.private import first_fight_card, waiting_fighter

            fighter = await run_db(waiting_fighter, user)
            if fighter is not None:   # hatched in a group before
                await first_fight_card(update, fighter, text.replace(confirm_line, "✅ عضویتت تأیید شد!") + "\n\n")
                raise ApplicationHandlerStop
        await safe_edit_message_text(update.callback_query, text.replace("حالا دوباره از /start یا منو استفاده کن.", "بزن بریم 👇"),
                                     parse_mode="HTML", reply_markup=InlineKeyboardMarkup(
                                         [[btn("ادامه‌ی بازی", emoji_key="btn_next", style=CONFIRM, callback_data="menu:me")]]))
        raise ApplicationHandlerStop


async def _safe_set_reaction(msg) -> None:
    try:
        from telegram import ReactionTypeEmoji
        await msg.set_reaction([ReactionTypeEmoji("❤")])
    except Exception:
        pass


async def react_to_user_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Adds a heart (❤) reaction to incoming user messages in private chat only (non-blocking)."""
    chat = update.effective_chat
    if chat is None or chat.type != "private":
        return
    msg = update.message or update.edited_message
    if msg is not None and msg.from_user and not msg.from_user.is_bot:
        asyncio.create_task(_safe_set_reaction(msg))


# chat id → the title we last saw/saved. Group.title was only written when the group was
# first seen, so a renamed group kept its old name in the league table, the raid-boss
# «home group» line and the alliance card (player report, 2026-11-15).
_GROUP_TITLES: dict[int, str] = {}


def _save_group_title_sync(chat_id: int, title: str) -> None:
    from bio_lab.models import Group

    Group.objects.filter(id=chat_id).exclude(title=title).update(title=title)


async def track_group_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs first (group=-4) on every update; costs nothing until a group's title differs from
    the one in memory, then saves it once in the background (only for groups already known)."""
    chat = update.effective_chat
    if chat is None or chat.type not in ("group", "supergroup") or not chat.title:
        return
    title = chat.title[:128]
    if _GROUP_TITLES.get(chat.id) == title:
        return
    _GROUP_TITLES[chat.id] = title

    async def _save():
        try:
            from bot.utils import run_db

            await run_db(_save_group_title_sync, chat.id, title)
        except Exception:  # noqa: BLE001 — a display name must never break an update
            logging.getLogger(__name__).exception("saving the title of group %s failed", chat.id)

    asyncio.create_task(_save())


def register(application) -> None:
    # the ❤ reaction on every private message was turned off 2026-10-16 (owner's request)
    application.add_handler(TypeHandler(Update, note_origin), group=-95)   # its own group: one per group runs
    application.add_handler(TypeHandler(Update, track_group_title), group=-4)
    application.add_handler(TypeHandler(Update, capture_referral), group=-3)
    application.add_handler(TypeHandler(Update, enforce_ban), group=-2)
    application.add_handler(TypeHandler(Update, enforce_force_join), group=-1)

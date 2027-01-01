import logging
import os
import time

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from telegram import (  # noqa: E402
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    Update,
)
from telegram.ext import Application, CallbackQueryHandler, ContextTypes, MessageHandler, filters  # noqa: E402

from bot import middleware, widgets  # noqa: E402
from bot.handlers import (
    achievements,
    alliancewar,
    banner,
    battlepass,
    breeding,
    campaign,
    casino,
    codex,
    dispatch,
    energy,
    festival,
    miniapp,
    today,
    tournament,
    worldboss,
    events,
    exchange,
    groupdrops,
    idle,
    league,
    referral,
    research,
    equip_exchange,
    shop,
    subscription,
    team,
    titles,
    group_words,  # noqa: E402
    arena,
    battle,
    blackmarket,
    notify,
    buildings,
    group,
    inventory,
    lootbox,
    misc,
    mugen_tower,
    owner,
    private,
    purchase,
    welcome,
    wheel,
)
from bot.handlers import ops_hub as ops_hub_handlers  # noqa: E402
from config import BOT_TOKEN, PROXY_URL, WEBHOOK_PORT, WEBHOOK_SECRET, WEBHOOK_URL  # noqa: E402
from game import admins, botconfig  # noqa: E402
from game.theme import refresh_theme_caches  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# httpx logs «HTTP Request: POST https://api.telegram.org/bot<TOKEN>/…» at INFO for every
# API call — that put the bot token into `docker logs`. Keep these at WARNING.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
# two INFO lines per run; «تف‌بازی» has a job every few seconds (failed jobs are still logged)
logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)


# every "awaiting a plain-text reply" key across the bot — if any is pending, the
# message belongs to that flow, not to a keyword trigger
_PRIVATE_AWAIT_KEYS = (
    "awaiting_player_input",
    "awaiting_emoji_key",
    "awaiting_force_join",
    "awaiting_admin_input",
    "awaiting_button_emoji_key",
    "awaiting_restore_file",
)


async def _capture_private_text_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The single MessageHandler for every 'awaiting a plain-text reply' button flow
    across the whole bot (player flows in private.py, owner flows in owner.py) — PTB
    only ever runs the first handler that matches an update within a group, so all
    such flows have to be dispatched from one registration rather than each module
    registering its own MessageHandler.

    When nothing is awaiting input, a plain private message is also given to the
    keyword router, so simple words («نبرد», «کایجو», …) work in the DM too.

    Pending is re-checked AFTER the captures: an admin user-search that rejects a
    game keyword (e.g. «موجودی» / «ارتقا») clears its await so the keyword router
    can open that panel instead of leaving the owner stuck in search mode."""
    player_handled = await private.capture_player_text_reply(update, context)
    await owner.capture_owner_text_reply(update, context)
    # An awaiting flow already consumed this message (code paste, confirm phrase, …).
    # Don't also fire the keyword router on the same text.
    if player_handled:
        return
    if not any(context.user_data.get(k) for k in _PRIVATE_AWAIT_KEYS):
        await private.route_private_keyword(update, context)


# The minimal command set. Everything else is driven by buttons (in the DM) and
# plain words (in groups), which is what players actually use — a long slash-command
# list just clutters the input box, especially in groups.
_PRIVATE_COMMANDS = [
    BotCommand("start", "شروع بازی"),
    BotCommand("menu", "منوی اصلی"),
    BotCommand("help", "راهنما"),
    BotCommand("setting", "تنظیمات انیمیشن‌ها و اعلان‌ها"),
    BotCommand("transfer", "انتقال اکانت"),
]   # /ops_status still works for the owner; it is just not in everyone's menu (owner 2026-12-11)
_GROUP_COMMANDS = [
    BotCommand("setup", "فعال‌سازی و راهنمای گروه"),
    BotCommand("ops_setup", "هاب گزارشات سازنده (Topics)"),
    BotCommand("help", "راهنما و لیست کلمه‌ها"),
]


async def _configure_commands(application: Application) -> None:
    """Publish the minimal command set authoritatively, overriding whatever mess is
    left in BotFather. Scoped so groups see only /setup and /help."""
    bot = application.bot
    await bot.set_my_commands(_PRIVATE_COMMANDS, scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(_GROUP_COMMANDS, scope=BotCommandScopeAllGroupChats())


async def _configure_menu_button(application: Application) -> None:
    """The blue button left of the message box shows the COMMAND list. It opened the Mini
    App for a few hours on 2026-10-16, but Telegram allows only one of the two and the
    commands disappeared — so it is pinned back to commands on every start (the Mini App
    stays reachable from the main menu's «مینی‌اپ بازی» button)."""
    from telegram import MenuButtonCommands

    try:
        await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:  # noqa: BLE001 — a menu-button hiccup must never stop the bot starting
        logging.exception("could not set the menu button")


async def _warn_if_group_privacy_on(application: Application) -> None:
    """Telegram's group privacy mode silently withholds ordinary messages from
    bots, which makes the entire word-driven group experience look broken while
    every log stays clean. get_me() reports it, so say it out loud at startup."""
    me = await application.bot.get_me()
    if me.can_read_all_group_messages:
        return
    logging.warning(
        "GROUP PRIVACY MODE IS ON for @%s - plain words like «هیولا» will NOT reach the bot "
        "in groups. Fix: make the bot an admin in the group, or @BotFather -> /setprivacy -> "
        "Disable, then remove and re-add the bot. Slash commands (/setup) still work either way.",
        me.username,
    )


def _persist_bot_error(update: object, err: BaseException) -> None:
    import traceback

    from telgame_site.mini.core import record_error

    uid = None
    where = ""
    try:
        user = getattr(update, "effective_user", None)
        uid = getattr(user, "id", None)
        query = getattr(update, "callback_query", None)
        if query is not None and getattr(query, "data", None):
            where = str(query.data)[:120]
        else:
            msg = getattr(update, "effective_message", None)
            if msg is not None and getattr(msg, "text", None):
                where = str(msg.text)[:120]
    except Exception:  # noqa: BLE001
        pass
    record_error("bot", uid, where, f"{type(err).__name__}: {err}"[:300], traceback.format_exc())


async def _global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.utils import quiet_telegram_error

    if quiet_telegram_error(context.error):
        logging.info("Telegram delivery skipped: %s", context.error)
        return
    logging.error("Update %s caused error %s", update, context.error, exc_info=context.error)
    try:
        from bot.utils import run_db

        await run_db(_persist_bot_error, update, context.error)
    except Exception:  # noqa: BLE001
        pass
    # Soft copy to the ops hub «errors» topic when configured (never raise from here).
    try:
        import traceback

        from game import ops_hub

        err = context.error
        loc = ""
        frames = traceback.extract_tb(err.__traceback__) if err is not None else []
        if frames:
            last = frames[-1]
            loc = f"\n<code>{last.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{last.lineno}</code>"
        brief = f"❌ <b>خطای بات</b>\n<code>{type(err).__name__}: {str(err)[:500]}</code>{loc}"
        await ops_hub.send_text(context.bot, "errors", brief)
    except Exception:  # noqa: BLE001
        pass


def _widen_db_thread_pool() -> None:
    """run_db() runs on the event loop's DEFAULT executor, whose size Python picks as
    min(32, cpu+4) — only 6 threads on this 2-vCPU box. Each button press makes a few
    run_db hops, so a handful of concurrent players (or one slow screen) filled the pool
    and everyone else's taps queued behind them. The work is I/O-bound (waiting on
    Postgres), so more threads than cores is exactly right; each holds one DB connection,
    well under Postgres' limit of 100."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    workers = int(os.environ.get("BOT_DB_THREADS", "16"))
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="run_db")
    )


async def _post_init(application: Application) -> None:
    _widen_db_thread_pool()
    from bot.utils import install_answer_guard

    install_answer_guard()
    await _configure_commands(application)
    await _configure_menu_button(application)
    await _warn_if_group_privacy_on(application)


# How often to ask Telegram whether the webhook is still alive, how many failed
# checks in a row justify one re-register, and how long to wait before trying again.
# One attempt per ten minutes: a restart loop (a new process every 30s) is what
# stacked hung API calls and stopped Telegram answering at all.
_WEBHOOK_HEAL_SECONDS = 180
_WEBHOOK_HEAL_FAILS = 2
_WEBHOOK_HEAL_COOLDOWN = 600


def _webhook_public_url() -> str:
    return f"{WEBHOOK_URL.rstrip('/')}/{WEBHOOK_SECRET}"


async def _reregister_webhook(bot, reason: str) -> None:
    """Put the same webhook back. Pending updates stay queued — dropping them would
    throw away whatever players sent while the link was down."""
    await bot.set_webhook(
        url=_webhook_public_url(),
        secret_token=WEBHOOK_SECRET,
        allowed_updates=widgets.allowed_updates(),
        drop_pending_updates=False,
        connect_timeout=10,
        read_timeout=15,
        write_timeout=15,
        pool_timeout=10,
    )
    logging.warning("webhook re-registered (%s)", reason)


async def _heal_webhook(context: ContextTypes.DEFAULT_TYPE) -> None:
    """If Telegram has stopped delivering updates, register the webhook once more.

    Runs inside the already-started process. A failed check never exits the bot,
    so Docker does not restart it and open another hung call on top of this one.
    """
    state = context.bot_data.setdefault("webhook_heal", {"fails": 0, "last_reset": 0.0})
    now = time.monotonic()
    if state["last_reset"] and now - state["last_reset"] < _WEBHOOK_HEAL_COOLDOWN:
        return
    try:
        info = await context.bot.get_webhook_info(connect_timeout=10, read_timeout=10, pool_timeout=10)
    except Exception as exc:  # noqa: BLE001 — the check must not take the bot down
        state["fails"] += 1
        logging.warning("webhook check failed (%s in a row): %s", state["fails"], exc)
        if state["fails"] < _WEBHOOK_HEAL_FAILS:
            return
        reason = f"{state['fails']} failed checks"
    else:
        state["fails"] = 0
        pending = info.pending_update_count or 0
        err_at = info.last_error_date
        err_age = (time.time() - err_at.timestamp()) if err_at is not None else None
        if not info.url:
            reason = "webhook url was empty"
        elif pending >= 30 and err_age is not None and err_age < _WEBHOOK_HEAL_COOLDOWN:
            reason = f"{pending} updates stuck ({info.last_error_message})"
        else:
            return
    try:
        await _reregister_webhook(context.bot, reason)
    except Exception as exc:  # noqa: BLE001
        logging.warning("webhook re-register failed: %s", exc)
    state["fails"] = 0
    state["last_reset"] = time.monotonic()


def _install_premium_glyph_hook(application: Application) -> None:
    """Make EVERY outgoing message run through one theme:

    1. premiumize_html — literal emojis become the owner's Premium <tg-emoji>
    2. dividers.emojify — plain rules become the «6-2» line (max two per message)
    3. game.ui.polish — the owner's text rules (English digits, «30/30» fill values,
       Latin names/signed numbers isolated, RLM on left-to-right-starting lines,
       symmetric spacing round the dividers)

    Texts, captions (photo/animation/video/document/media edits), inline button labels and
    callback toasts/alerts all pass through it. If Telegram rejects the polished version
    (an entity it won't nest, a caption pushed over its limit), the send is retried once
    with the old themed text, so polishing can never block a message.

    Patched on the ExtBot CLASS (not the instance): PTB's Bot.__setattr__ forbids
    setting attributes on a bot instance, but class-level assignment is fine."""
    from telegram import InlineKeyboardMarkup
    from telegram.constants import ParseMode
    from telegram.error import BadRequest
    from telegram._utils.defaultvalue import DefaultValue
    from telegram.ext import ExtBot

    from bot.utils import patiently
    from game import ui
    from game.dividers import emojify
    from game.emoji import premiumize_html

    if getattr(ExtBot, "_premium_glyph_hooked", False):
        return

    def base(html: str) -> str:
        # Premium emoji first, then the «6-2» divider (it counts the emoji already there)
        return emojify(premiumize_html(ui.unquote(html)))

    def polished(html: str, limit: int) -> str:
        out = ui.polish(html)
        if ui.visible_len(out) > limit >= ui.visible_len(html):
            out = ui.spacing(ui.polish_plain(html))   # the isolates pushed it over the limit
        return out

    def _is_html(mode) -> bool:
        return mode in ("HTML", ParseMode.HTML)

    def _markup(markup):
        if not isinstance(markup, InlineKeyboardMarkup):
            return markup
        changed = False
        data = markup.to_dict()
        for row in data.get("inline_keyboard", []):
            for b in row:
                new = ui.polish_label(b.get("text"))
                if new != b.get("text"):
                    b["text"] = new
                    changed = True
        return InlineKeyboardMarkup.de_json(data, None) if changed else markup

    def _retryable(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(k in msg for k in ("entit", "too long", "parse", "can't find end"))

    def _wrap(orig, field: str | None, limit: int):
        edits = orig.__name__.startswith("edit_")   # waits when Telegram asks for a break (bot/utils.py)

        async def wrapped(self, *args, **kwargs):
            fallback = None
            try:
                if kwargs.get("reply_markup") is not None:
                    kwargs["reply_markup"] = _markup(kwargs["reply_markup"])
                if field == "media":
                    media = kwargs.get("media")
                    if (media is not None and isinstance(getattr(media, "caption", None), str)
                            and _is_html(getattr(media, "parse_mode", None))):
                        with media._unfrozen():   # PTB objects are frozen after init
                            media.caption = polished(base(media.caption), limit)
                elif field and isinstance(kwargs.get(field), str):
                    raw = kwargs[field]
                    if _is_html(kwargs.get("parse_mode")):
                        themed = base(raw)
                        kwargs[field] = polished(themed, limit)
                        if kwargs[field] != themed:
                            fallback = themed
                    elif kwargs.get("parse_mode") is None or isinstance(kwargs.get("parse_mode"), DefaultValue):
                        kwargs[field] = ui.polish_plain(raw)
            except Exception:  # noqa: BLE001 — theming must never block a send
                pass
            async def call():
                if edits:
                    where = (kwargs.get("chat_id"), kwargs.get("message_id"), kwargs.get("inline_message_id"))
                    return await patiently(lambda: orig(self, *args, **kwargs), where)
                return await orig(self, *args, **kwargs)

            try:
                return await call()
            except BadRequest as exc:
                if fallback is None or not _retryable(exc):
                    raise
                kwargs[field] = fallback
                return await call()
        return wrapped

    def _wrap_answer(orig):
        async def wrapped(self, *args, **kwargs):
            try:
                if isinstance(kwargs.get("text"), str):
                    kwargs["text"] = ui.polish_plain(kwargs["text"])
            except Exception:  # noqa: BLE001
                pass
            return await orig(self, *args, **kwargs)
        return wrapped

    ExtBot.send_message = _wrap(ExtBot.send_message, "text", 4096)
    ExtBot.edit_message_text = _wrap(ExtBot.edit_message_text, "text", 4096)
    for name in ("send_photo", "send_animation", "send_video", "send_document", "send_audio",
                 "send_voice", "edit_message_caption"):
        setattr(ExtBot, name, _wrap(getattr(ExtBot, name), "caption", 1024))
    ExtBot.edit_message_media = _wrap(ExtBot.edit_message_media, "media", 1024)
    ExtBot.edit_message_reply_markup = _wrap(ExtBot.edit_message_reply_markup, None, 0)
    ExtBot.answer_callback_query = _wrap_answer(ExtBot.answer_callback_query)
    ExtBot._premium_glyph_hooked = True


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده. فایل .env رو بر اساس .env.example بساز.")

    # warm every theme cache (message emoji, button icons, button colours) before
    # the event loop starts — get_emoji()/btn() read them from async handler code,
    # so they must never hit the DB lazily
    refresh_theme_caches()
    botconfig.refresh_cache()  # the "join the game group" button reads this in async code
    admins.refresh_cache()  # the panel's access check reads this in async code

    # NOTE: deliberately NO AIORateLimiter. Its default per-group throttle is
    # 20 messages/60s = one per 3 seconds, which for a busy game group queues
    # replies and — worse — delays answerCallbackQuery past its short validity
    # window, so buttons silently stop responding ("Query is too old"). That was a
    # real outage; the occasional Telegram 429 it was meant to prevent is rarer and
    # self-heals. If we revisit this, group_max_rate must be raised far above the
    # default and callback answers kept off the limiter.
    # concurrent_updates(True): PTB processes updates in parallel tasks instead of
    # strictly one-at-a-time, so one slow handler (or a JobQueue tick) never blocks
    # everyone else's taps. Paired with the thread-pool run_db (bot/utils), this is
    # what keeps the bot responsive under load — NOT any outgoing rate limit.
    from bot.net import install_connect_retry

    install_connect_retry()
    builder = Application.builder().token(BOT_TOKEN).concurrent_updates(True)
    builder = builder.connect_timeout(30.0).read_timeout(30.0).write_timeout(30.0).get_updates_read_timeout(30.0)
    if PROXY_URL:
        builder = builder.proxy(PROXY_URL).get_updates_proxy(PROXY_URL)
    application = builder.build()
    _install_premium_glyph_hook(application)

    middleware.register(application)
    private.register(application)
    from bot.handlers import account_xfer as account_xfer_handlers

    account_xfer_handlers.register(application)
    inventory.register(application)
    lootbox.register(application)
    buildings.register(application)
    breeding.register(application)
    achievements.register(application)
    battlepass.register(application)
    codex.register(application)
    referral.register(application)
    from bot.handlers import comeback as comeback_handlers
    from bot.handlers import newbie as newbie_handlers

    comeback_handlers.register(application)   # «هدیه‌ی برگشت» (cbk:…)
    from bot.handlers import mailing as mailing_handlers

    mailing_handlers.register(application)   # «پیام به خریدارها», written in the web panel
    newbie_handlers.register(application)   # «تقویم تازه‌وارد» (nb:…)
    from bot.handlers import tour as tour_handlers

    tour_handlers.register(application)   # «آموزش قدم‌به‌قدم» first-run tour (tour:…)
    from bot.handlers import lesson as lesson_handlers
    from bot.handlers import first_fight, group_hub, group_start

    first_fight.register(application)   # the egg's hits and the rounds of the first fight (onboarding:egg / round)
    group_hub.register(application)   # «پایگاه» in a group (ghub:…)
    group_start.register(application)   # a newcomer's egg and first steps in a group (gegg:…)
    lesson_handlers.register(application)   # «قدم بعدی» as a lesson (step:…)
    from bot import live

    live.register(application)   # a tap ends whatever is playing on its message
    widgets.register(application)   # «پایگاه زنده» and what widgets ask
    from bot.handlers import tutorials as tutorial_handlers

    tutorial_handlers.register(application)   # «آموزش‌ها» with the owner's videos (tut:… / tutadm:…)
    from bot.handlers import growth as growth_handlers

    growth_handlers.register(application)   # alliance base / group league / friend challenge
    team.register(application)
    from bot.handlers import alliance_recruit as alliance_recruit_handlers

    alliance_recruit_handlers.register(application)
    from bot.handlers import defense_team, dungeon as dungeon_handlers, merchant as merchant_handlers, serums as serum_handlers

    defense_team.register(application)
    from bot.handlers import team_place as team_place_handlers
    team_place_handlers.register(application)
    dungeon_handlers.register(application)
    serum_handlers.register(application)
    merchant_handlers.register(application)
    campaign.register(application)
    events.register(application)
    banner.register(application)
    alliancewar.register(application)
    idle.register(application)
    league.register(application)
    research.register(application)
    equip_exchange.register(application)
    shop.register(application)
    subscription.register(application)
    from bot.handlers import subdiscount

    subdiscount.register(application)
    from bot.handlers import globalsale_admin

    globalsale_admin.register(application)
    from bot.handlers import discount_admin

    discount_admin.register(application)
    from bot.handlers import skins_admin

    skins_admin.register(application)
    purchase.register(application)
    exchange.register(application)
    from bot.handlers import settings as settings_handlers

    settings_handlers.register(application)   # /setting, «تنظیمات»
    casino.register(application)
    titles.register(application)
    mugen_tower.register(application)
    dispatch.register(application)
    worldboss.register(application)
    tournament.register(application)
    festival.register(application)
    today.register(application)
    miniapp.register(application)
    blackmarket.register(application)  # admin settle / leftover auctions only
    from bot.handlers import alchemy as alchemy_handlers

    alchemy_handlers.register(application)
    groupdrops.register(application)  # flash reward drops in groups (JobQueue)
    notify.register(application)  # periodic re-engagement DMs (JobQueue)
    wheel.register(application)
    arena.register(application)
    group.register(application)
    energy.register(application)  # «شارژ انرژی با الماس» button flow (PV + group)
    group_words.register(application)  # owns THE group text handler
    from bot.handlers import skins_group

    skins_group.register(application)
    from bot.handlers import skin_show

    skin_show.register(application)
    from bot.handlers import skin_wheel

    skin_wheel.register(application)
    from bot.handlers import group_panels

    group_panels.register(application)   # locks the group panels opened by its words to their sender
    from bot import brief

    brief.register(application)
    from bot.handlers import friends as friends_handlers

    friends_handlers.register(application)
    from bot.handlers import spit as spit_handlers

    spit_handlers.register(application)
    battle.register(application)
    misc.register(application)
    owner.register(application)
    welcome.register(application)
    ops_hub_handlers.register(application)
    # scoped to the lab's own callback_data prefix so it doesn't swallow battle.py's/private.py's callbacks
    application.add_handler(CallbackQueryHandler(private.lab_action_callback, pattern=r"^lab:"))
    # TEXT + documents only — photos/image-docs belong to purchase.receipt_photo_handler.
    # Matching ALL private messages here used to quietly share the update path with
    # receipt photos; keeping them on separate filters makes each path intentional.
    application.add_handler(
        MessageHandler(
            filters.ChatType.PRIVATE & ~filters.COMMAND & (filters.TEXT | filters.Document.ALL),
            _capture_private_text_reply,
        )
    )

    async def theme_cache_sync_job(context: ContextTypes.DEFAULT_TYPE) -> None:
        from game.theme import refresh_theme_caches
        from bot.utils import run_db
        await run_db(refresh_theme_caches)
        from game import botconfig
        await run_db(botconfig.refresh_cache)   # prices and packs edited in the web panel

    if application.job_queue:
        application.job_queue.run_repeating(theme_cache_sync_job, interval=120, first=10)
        if WEBHOOK_URL:
            application.job_queue.run_repeating(
                _heal_webhook, interval=_WEBHOOK_HEAL_SECONDS, first=_WEBHOOK_HEAL_SECONDS,
            )

    application.add_error_handler(_global_error_handler)
    application.post_init = _post_init

    # my_chat_member (bot added/removed from a group) isn't in the default update
    # set, so every mode below has to ask for ALL_TYPES explicitly.
    if WEBHOOK_URL:
        # Webhook mode: Telegram pushes updates to us instead of us polling it.
        # The URL path is the secret rather than a guessable "/webhook", and
        # secret_token makes PTB reject any request that doesn't carry the
        # matching X-Telegram-Bot-Api-Secret-Token header — without it, anyone
        # who learned the path could inject updates and act as any player.
        url_path = WEBHOOK_SECRET
        logging.info(
            "starting in WEBHOOK mode on port %s, public URL %s/<secret>",
            WEBHOOK_PORT,
            WEBHOOK_URL.rstrip("/"),
        )
        application.run_webhook(
            listen="0.0.0.0",  # inside the container; compose binds it to loopback
            port=WEBHOOK_PORT,
            url_path=url_path,
            secret_token=WEBHOOK_SECRET,
            webhook_url=_webhook_public_url(),
            drop_pending_updates=True,
            allowed_updates=widgets.allowed_updates(),
            # Polling already retries forever. Webhook's default is zero retries:
            # the first timeout exits, Docker starts a new process, and the hung
            # calls stack until Telegram stops answering this bot at all.
            bootstrap_retries=-1,
        )
        return

    logging.info("starting in POLLING mode (set WEBHOOK_URL to switch)")
    application.run_polling(allowed_updates=widgets.allowed_updates(), bootstrap_retries=-1)


if __name__ == "__main__":
    main()

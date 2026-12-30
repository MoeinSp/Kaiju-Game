"""Main-hall unlock gate for entry points that bypass the private menu.

`menu_callback` and the keyword router refuse a section whose main-hall requirement
(`SECTION_HALL_REQ`) isn't met yet, but a slash command (/casino, /mugen, /campaign, …)
called the panel directly and skipped that check. Wrap such handlers with `hall_gated`.

Also: owner-lock for personal panels posted in a group. Cards like «فروشگاه» / «سیاه‌چال» /
«پژوهش» use callbacks with no user id (`shop_do_buy:…`, `dg:…`, `rsch:…`); without a lock
anyone in the group can tap them, pay for something by mistake and overwrite the other
player's screen. `remember_card_owner` + the group_panels guard close that hole.
"""
from __future__ import annotations

import re

from bot.utils import run_db


def hall_gated(action: str, handler):
    async def wrapped(update, context):
        # imported lazily: bot.handlers.private imports the modules that use this wrapper
        from bot.handlers import private

        req = private.SECTION_HALL_REQ.get(action)
        if req is not None and update.effective_user is not None:
            level, story_action = await run_db(private._hall_gate_sync, update.effective_user)
            if level < req and action != story_action:
                text = (
                    f"🔒 این بخش از سطح {req} «تالار مِهر» باز می‌شه (الان سطح {level}). "
                    "اول تالار مِهرت رو ارتقا بده."
                )
                if update.callback_query is not None:
                    await update.callback_query.answer(text, show_alert=True)
                elif update.effective_message is not None:
                    await update.effective_message.reply_text(text)
                return
        await handler(update, context)

    return wrapped


# ── owner lock for cards shown in a group ─────────────────────────────────────
# A card posted in a group belongs to whoever summoned it. Callbacks that carry no user
# id (shop / dungeon / research / forge / …) are locked through this map:
# (chat_id, message_id) → owner id. A restart forgets it; a card that replies to the word
# that opened it is still known (resolve_card_owner), any other one has to be opened again.
_CARD_OWNERS: dict[tuple[int, int], int] = {}
_CARD_OWNERS_MAX = 50_000

# The ONLY buttons the lock leaves alone in a group. Every other button is somebody's own panel,
# so a new section is locked by default. (It used to be a list of the personal prefixes; half of
# them didn't match the real buttons — `bld:` for `bld_…`, `wb:` for `wboss:`, `serum` for `sr:` —
# and the shops weren't in it.) bot/gates_selftest.py checks that each alternative is a real button.
SHARED_CALLBACK_RE = re.compile(
    r"^(?:"
    # the data carries a player's id and the handler refuses everybody else
    r"grp[ah]?:\w+:\d+|grp_collect:\d+|gatk\w*:\d+|gsrm:\d+|enr:\w+:\d+|bank_(?:move|max|amt):\w+:\d+|"
    r"exch(?:go)?:|fr:|frcfree:|raidatk:\d+|raidswap:\d+|gegg:|gseat:|ghub:\w+:\d+|"
    # «❔» answers anybody; «اتک» under a summoned boss opens the presser's own card
    r"ghelp:|raidgo$|"
    # meant for other players: the handler checks who may press (if anyone in particular)
    r"battle_(?:accept|decline|action):|spit:|xfo:|ainv_(?:ok|no|sw|blk|mute):|exp_(?:join|launch):|gdrop:|skp:|"
    r"raidlb|raidrankall$|forcejoin_check$|"
    # admin buttons (receipts in the payment group, admin cards): admins only
    r"adm_|admin_|buy(?:ok|no|blk|unblk|mgr):"
    r")"
)
# navigation: never makes a card personal by itself (menu_callback has its own group rules)
_NEUTRAL_CALLBACK_RE = re.compile(r"^(?:menu:|noop$)")

_LOCK_ALERT = "این پنل مال یه بازیکن دیگه‌ست — خودت کلمه‌ش رو توی گروه بفرست."
_EXPIRED_ALERT = "این پنل منقضی شده — دوباره کلمه‌ش رو بفرست."


def remember_card_owner(chat_id: int, message_id: int, user_id: int) -> None:
    _CARD_OWNERS.pop((chat_id, message_id), None)   # re-inserted: the oldest card stays first
    _CARD_OWNERS[(chat_id, message_id)] = user_id
    while len(_CARD_OWNERS) > _CARD_OWNERS_MAX:
        _CARD_OWNERS.pop(next(iter(_CARD_OWNERS)))


# messages where a «پایگاه» card (bot/handlers/group_hub.py) stands: (chat_id, message_id) → owner id
_HUBS: dict[tuple[int, int], int] = {}


def remember_hub(chat_id: int, message_id: int | None, user_id: int) -> None:
    if message_id is None:
        return
    _HUBS.pop((chat_id, message_id), None)
    _HUBS[(chat_id, message_id)] = user_id
    while len(_HUBS) > _CARD_OWNERS_MAX:
        _HUBS.pop(next(iter(_HUBS)))


def forget_hub(chat_id: int, message_id: int) -> None:
    _HUBS.pop((chat_id, message_id), None)


def hub_owner(message) -> int | None:
    """Whose «پایگاه» card stands on this message, or None. After a restart the card's own keyboard still knows."""
    chat = getattr(message, "chat", None)
    if chat is None:
        return None
    owner = _HUBS.get((chat.id, message.message_id))
    if owner is None and getattr(chat, "type", None) in ("group", "supergroup"):
        for row in getattr(getattr(message, "reply_markup", None), "inline_keyboard", None) or ():
            for b in row:
                if (b.callback_data or "").startswith("ghub:"):
                    return int(b.callback_data.rsplit(":", 1)[1])
    return owner


def owner_of_message(chat_id: int, message_id: int) -> int | None:
    return _CARD_OWNERS.get((chat_id, message_id))


def is_shared_callback(data: str | None) -> bool:
    return bool(data and SHARED_CALLBACK_RE.match(data))


def is_personal_callback(data: str | None) -> bool:
    return bool(data) and not SHARED_CALLBACK_RE.match(data) and not _NEUTRAL_CALLBACK_RE.match(data)


def keyboard_is_personal(reply_markup) -> bool:
    """True when any button on the keyboard is a personal-panel callback."""
    for row in getattr(reply_markup, "inline_keyboard", None) or ():
        for b in row:
            if is_personal_callback(getattr(b, "callback_data", None)):
                return True
    return False


def resolve_card_owner(update) -> int | None:
    """Owner id of the group card being tapped, or None if unknown."""
    query, chat = update.callback_query, update.effective_chat
    if query is None or chat is None or query.message is None:
        return None
    message = query.message
    owner = _CARD_OWNERS.get((chat.id, message.message_id))
    if owner is not None:
        return owner
    replied = getattr(message, "reply_to_message", None)
    # in a topic, a message that replies to nothing «replies» to the topic's first message
    if replied is not None and getattr(replied, "forum_topic_created", None) is None:
        owner = _CARD_OWNERS.get((chat.id, replied.message_id))
        if owner is not None:
            return owner
        # word message itself: the human who typed it (not the bot)
        from_user = getattr(replied, "from_user", None)
        if from_user is not None and not from_user.is_bot:
            return from_user.id
    return None


def tap_refusal(update) -> str | None:
    """Why this tap on a group card is refused (the alert's text), or None when it's fine: a
    private chat, or the presser owns the card. An unknown owner is a NO too — the panel has to
    be opened again, so a stranger can never take over another player's card."""
    query, chat, user = update.callback_query, update.effective_chat, update.effective_user
    if query is None or chat is None or user is None or chat.type not in ("group", "supergroup"):
        return None
    owner = resolve_card_owner(update)
    if owner is None:
        return _EXPIRED_ALERT
    return None if owner == user.id else _LOCK_ALERT


def card_owner_only(handler):
    async def wrapped(update, context):
        refusal = tap_refusal(update)
        if refusal:
            await update.callback_query.answer(refusal, show_alert=True)
            return
        await handler(update, context)

    return wrapped

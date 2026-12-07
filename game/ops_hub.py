"""Owner ops hub — a Topics group that receives backups and system reports.

Receipts with approve/reject buttons stay in the owner's private chat; this hub
only gets informational reports (backup files, purchase status lines, broadcast
summaries, errors, misc).
"""

from __future__ import annotations

import json
import logging

from bio_lab.models import BotConfig

log = logging.getLogger("kaiju.ops_hub")

# At most 8 topics (owner request). Keys are stable; titles are what Telegram shows.
TOPICS: tuple[tuple[str, str], ...] = (
    ("backup", "بکاپ ربات 🤖"),
    ("purchases", "گزارش خرید 🛍️"),
    ("finance", "گزارش مالی 💰"),
    ("nightly", "گزارش شبانه 🌙"),
    ("errors", "گزارش خطاها ❌"),
    ("notify", "اطلاع‌رسانی‌ها 📝"),
    ("misc", "سایر گزارشات ⚙️"),
)

TOPIC_KEYS = tuple(k for k, _ in TOPICS)
TOPIC_TITLE = {k: title for k, title in TOPICS}


def get_hub() -> dict | None:
    """{"chat_id": int, "topics": {key: thread_id}} or None if not configured."""
    row = BotConfig.objects.filter(id=1).first()
    if row is None or not row.ops_chat_id:
        return None
    try:
        topics = json.loads(row.ops_topics_json or "{}")
    except (TypeError, ValueError):
        topics = {}
    if not isinstance(topics, dict) or not topics:
        return None
    clean = {k: int(v) for k, v in topics.items() if k in TOPIC_KEYS and v}
    if not clean:
        return None
    return {"chat_id": int(row.ops_chat_id), "topics": clean}


def save_hub(chat_id: int, topics: dict[str, int]) -> None:
    clean = {k: int(topics[k]) for k in TOPIC_KEYS if k in topics and topics[k]}
    BotConfig.objects.update_or_create(
        id=1,
        defaults={
            "ops_chat_id": int(chat_id),
            "ops_topics_json": json.dumps(clean, ensure_ascii=False),
        },
    )
    # backups should land in this group by default when the hub is on
    from game import botconfig

    botconfig.set_backup_chat_id(int(chat_id))
    botconfig.refresh_cache()


def clear_hub() -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"ops_chat_id": None, "ops_topics_json": ""})
    from game import botconfig

    botconfig.refresh_cache()


def dest(key: str) -> tuple[int, int] | None:
    """(chat_id, message_thread_id) for a topic key, or None."""
    hub = get_hub()
    if hub is None:
        return None
    thread = hub["topics"].get(key)
    if not thread:
        # fall back to misc so a missing topic still delivers somewhere in the hub
        thread = hub["topics"].get("misc")
    if not thread:
        return None
    return hub["chat_id"], int(thread)


async def ensure_topics(bot, chat_id: int) -> dict:
    """Create missing forum topics and persist the hub. Returns the topics map.

    Requires the chat to be a Topics/forum group and the bot to have
    can_manage_topics. Existing hub for the same chat is reused (no duplicate topics).
    """
    from asgiref.sync import sync_to_async

    existing = await sync_to_async(get_hub, thread_sensitive=True)()
    if existing and existing["chat_id"] == int(chat_id):
        missing = [k for k in TOPIC_KEYS if k not in existing["topics"]]
        if not missing:
            return existing["topics"]
        topics = dict(existing["topics"])
    else:
        topics = {}

    for key, title in TOPICS:
        if key in topics:
            continue
        created = await bot.create_forum_topic(chat_id=chat_id, name=title)
        topics[key] = int(created.message_thread_id)
        log.info("ops topic created chat=%s key=%s thread=%s", chat_id, key, topics[key])

    await sync_to_async(save_hub, thread_sensitive=True)(chat_id, topics)
    return topics


async def send_text(bot, key: str, text: str, **kwargs) -> bool:
    """Post HTML text to an ops topic. Falls back to False if hub unset / send fails."""
    from asgiref.sync import sync_to_async

    target = await sync_to_async(dest, thread_sensitive=True)(key)
    if target is None:
        return False
    chat_id, thread_id = target
    try:
        await bot.send_message(
            chat_id=chat_id,
            message_thread_id=thread_id,
            text=text,
            parse_mode=kwargs.pop("parse_mode", "HTML"),
            **kwargs,
        )
        return True
    except Exception:  # noqa: BLE001
        log.exception("ops send_text failed key=%s chat=%s", key, chat_id)
        return False


async def send_document(bot, key: str, document, *, filename: str | None = None,
                        caption: str = "", **kwargs) -> bool:
    from asgiref.sync import sync_to_async

    target = await sync_to_async(dest, thread_sensitive=True)(key)
    if target is None:
        return False
    chat_id, thread_id = target
    try:
        await bot.send_document(
            chat_id=chat_id,
            message_thread_id=thread_id,
            document=document,
            filename=filename,
            caption=caption,
            parse_mode=kwargs.pop("parse_mode", "HTML") if caption else None,
            **kwargs,
        )
        return True
    except Exception:  # noqa: BLE001
        log.exception("ops send_document failed key=%s chat=%s", key, chat_id)
        return False


async def send_photo(bot, key: str, photo, *, caption: str = "", **kwargs) -> bool:
    from asgiref.sync import sync_to_async

    target = await sync_to_async(dest, thread_sensitive=True)(key)
    if target is None:
        return False
    chat_id, thread_id = target
    try:
        await bot.send_photo(
            chat_id=chat_id,
            message_thread_id=thread_id,
            photo=photo,
            caption=caption,
            parse_mode=kwargs.pop("parse_mode", "HTML") if caption else None,
            **kwargs,
        )
        return True
    except Exception:  # noqa: BLE001
        log.exception("ops send_photo failed key=%s chat=%s", key, chat_id)
        return False

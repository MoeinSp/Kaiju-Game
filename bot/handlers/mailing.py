"""Sends «پیام به خریدارها» (game/mailing.py): the owner writes it in the web panel, this job delivers it."""

import asyncio
import logging
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from bot.buttons import PRIMARY, SHOP, btn
from bot.utils import run_db
from config import OWNER_TELEGRAM_ID
from game import mailing

logger = logging.getLogger(__name__)
SECONDS = 10
BUDGET = 8      # seconds of sending per run, so two runs never overlap
PAUSE = 0.06    # between two messages

_OPENS = {"deal": "buy_deal:{}", "item": "sitem_buy:{}", "pack": "buy_pack:{}"}


def keyboard(key: str, label: str) -> InlineKeyboardMarkup | None:
    if not key:
        return None
    kind, _, ref = key.partition(":")
    button: InlineKeyboardButton | None
    if kind == "app":
        from bot.handlers.tour import app_button

        button = app_button(label)
    elif kind == "vip":
        button = btn(label, emoji_key="btn_sub_gold", style=SHOP, callback_data="sub_pick:gold")
    elif kind == "store":
        button = btn(label, emoji_key="btn_buy", style=SHOP, callback_data="menu:buy_open")
    else:
        button = btn(label, emoji_key="btn_buy", style=PRIMARY, callback_data=_OPENS[kind].format(ref))
    return InlineKeyboardMarkup([[button]]) if button else None


async def _send(bot, mail, uid: int) -> str:
    from bot.handlers.owner import _broadcast_one

    try:
        return await _broadcast_one(lambda: bot.send_message(
            chat_id=uid, text=mail.text, parse_mode="HTML", reply_markup=keyboard(mail.button, mail.label),
            disable_web_page_preview=True))
    except Exception:  # noqa: BLE001 — one bad message must not stop the rest
        logger.exception("mailing %s to one player failed", mail.pk)
        return "failed"


async def mailing_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    for mail in await run_db(mailing.take_tests):
        await _send(context.bot, mail, OWNER_TELEGRAM_ID)
    mail = await run_db(mailing.current)
    if mail is None:
        return
    until = time.monotonic() + BUDGET
    while time.monotonic() < until:
        uid = await run_db(mailing.take_next, mail.pk)
        if uid is None:
            break
        await run_db(mailing.count, mail.pk, await _send(context.bot, mail, uid))
        await asyncio.sleep(PAUSE)
    else:
        return
    await run_db(mail.refresh_from_db)
    if mail.status == mail.DONE:
        from bot.handlers.owner import _broadcast_report_to_ops

        logger.info("mailing %s done: %s sent, %s blocked, %s failed", mail.pk, mail.sent, mail.blocked, mail.failed)
        await _broadcast_report_to_ops(context.bot, {"sent": mail.sent, "blocked": mail.blocked, "failed": mail.failed})


def register(application) -> None:
    if application.job_queue:
        application.job_queue.run_repeating(mailing_job, interval=SECONDS, first=25, name="mailing")

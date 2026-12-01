"""«فال هیولا» in groups: one message with the fortune and its prize (game/fortune.py)."""

from __future__ import annotations

import html

from telegram import Update
from telegram.ext import ContextTypes

from bio_lab.repository import get_or_create_user
from bot.utils import alert_text, run_db
from game import constants, fortune, ui
from game.creature import GameError
from game.emoji import get_emoji


def _prize_text(kind: str, prize: dict) -> str:
    if kind == "speedup":
        # the same card name the player sees in their own list
        label = constants.speedup_plain_label(prize["minutes"])
        return f"{get_emoji('speedup')} <b>{prize['cards']}</b> کارت سرعت {label}"
    parts = [
        f"{get_emoji(icon)} <b>{prize[key]:,}</b> {label}"
        for key, icon, label in (
            ("coins", "coin", "طلا"),
            ("dna", "dna", "دی‌ان‌ای"),
            ("dust", "metal_dust", "خاکه‌ی فلز"),
            ("diamonds", "diamond", "الماس"),
            ("energy", "energy", "انرژی"),
        )
        if prize.get(key)
    ]
    return " و ".join(parts)


def render(result: dict) -> str:
    if not result["ok"]:
        return (
            f"{get_emoji('fortune')} فال امروزت رو گرفتی.\n"
            f"فال بعدی: <b>{ui.dur(result['wait'])}</b> دیگه"
        )
    name = f"<b>{html.escape(result['name'])}</b>"
    title = (
        f"{get_emoji('crown')} <b>فال طلایی</b> {name}"
        if result["kind"] == "golden"
        else f"{get_emoji('fortune')} <b>فال امروز</b> {name}"
    )
    return (
        f"{title}\n\n"
        f"{result['text'].replace('{k}', name)}\n\n"
        f"{get_emoji('gift')} جایزه: {_prize_text(result['kind'], result['prize'])}"
    )


def _draw_sync(tg_user) -> str:
    user, _ = get_or_create_user(tg_user)
    return render(fortune.draw(user))


async def group_fortune(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    try:
        text = await run_db(_draw_sync, update.effective_user)
    except GameError as exc:
        await message.reply_text(alert_text(exc, 3500))
        return
    # the prize is already paid: still show it if the player deleted their own message
    await message.reply_text(text, parse_mode="HTML", allow_sending_without_reply=True)

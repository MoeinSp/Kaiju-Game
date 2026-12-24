"""«Teaching mode» of a screen: while a player follows a lesson, the keyboards the normal sections send
get the button to press marked with 👈, and their «بازگشت به نبرد / هیولا / …» leads back to the lesson
instead of a hub the player never opened. bot/handlers/lesson.py turns it on for one update; every
section keeps its own code (bot/utils.py passes each keyboard through `decorate`)."""

from __future__ import annotations

import re
from contextvars import ContextVar

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

LESSON_CB = "step:card"
MARK = "👈 "
_BACK = re.compile(r"^menu:(?:hub_|cat_|upgrade$)")
# (patterns to point at, in priority order) of the lesson being followed, None = off
_POINT: ContextVar[tuple | None] = ContextVar("kaiju_lesson_point", default=None)
# the last screen this update showed: (message, its keyboard); lesson.py hangs the prize button on it
_LAST: ContextVar[tuple | None] = ContextVar("kaiju_last_screen", default=None)
_NEVER = re.compile(r"انصراف|بازگشت|\(0\)$")   # not the way on: cancel, back, a category with nothing in it


def remember(sent, markup) -> None:
    if hasattr(sent, "message_id"):
        _LAST.set((sent, markup))


def forget() -> None:
    _LAST.set(None)


def last() -> tuple | None:
    return _LAST.get()


def turn_on(point) -> None:
    _POINT.set(tuple(point or ()))


def turn_off() -> None:
    _POINT.set(None)


def _hits(button, want) -> bool:
    pattern, label = want if isinstance(want, tuple) else (want, "")
    return bool(re.match(pattern, button.callback_data or "")) and label in button.text and not _NEVER.search(button.text)


def _changed(button: InlineKeyboardButton, **new) -> InlineKeyboardButton:
    return InlineKeyboardButton.de_json({**button.to_dict(), **new}, None)


def unmark(button: InlineKeyboardButton) -> InlineKeyboardButton:
    return _changed(button, text=button.text[len(MARK):]) if button.text.startswith(MARK) else button


def decorate(markup):
    point = _POINT.get()
    if point is None or not isinstance(markup, InlineKeyboardMarkup):
        return markup
    buttons = [b for row in markup.inline_keyboard for b in row]
    target = next((b for want in point for b in buttons if _hits(b, want)), None)

    def one(b):
        if b is target and not b.text.startswith(MARK):
            return _changed(b, text=MARK + b.text)
        if "بازگشت" in b.text and _BACK.match(b.callback_data or ""):   # not the main menu's own hub buttons
            return _changed(b, text="بازگشت به آموزش", callback_data=LESSON_CB)
        return b

    return InlineKeyboardMarkup([[one(b) for b in row] for row in markup.inline_keyboard])

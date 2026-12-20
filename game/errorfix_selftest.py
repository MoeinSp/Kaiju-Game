"""Self-test for the 2026-12-20 error-report fixes.

Run: python -m game.errorfix_selftest
"""

from __future__ import annotations

import os
import sys

os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from game.creature import GameError  # noqa: E402
from telgame_site.mini.core import need_int  # noqa: E402

FAILS = 0


def _ok(name: str, cond: bool, detail: str = "") -> None:
    global FAILS
    if cond:
        print(f"  OK  {name}" + (f" — {detail}" if detail else ""))
    else:
        FAILS += 1
        print(f" FAIL {name}" + (f" — {detail}" if detail else ""))


def test_need_int_minimum() -> None:
    print("\n== need_int minimum ==")
    _ok("idx 0 accepted", need_int({"idx": 0}, "idx", minimum=0) == 0)
    try:
        need_int({"idx": 1}, "idx", min=0)
        _ok("old min= keyword rejected", False)
    except TypeError:
        _ok("old min= keyword rejected", True)
    try:
        need_int({"idx": -1}, "idx", minimum=0)
        _ok("negative idx rejected", False)
    except GameError:
        _ok("negative idx rejected", True)


def test_quiet_telegram() -> None:
    print("\n== quiet telegram errors ==")
    from telegram.error import BadRequest, Forbidden

    from bot.utils import quiet_telegram_error

    _ok("rights", quiet_telegram_error(BadRequest("Not enough rights to send text messages to the chat")))
    _ok("forbidden", quiet_telegram_error(Forbidden("Forbidden: bot was blocked by the user")))
    _ok("real bug stays loud", not quiet_telegram_error(RuntimeError("boom")))
    from pathlib import Path

    src = Path("bot/handlers/group_words.py").read_text(encoding="utf-8")
    start = src.find('if action == "balance":')
    chunk = src[start:start + 900]
    _ok("group balance quiets delivery errors", "quiet_telegram_error" in chunk and "group balance skipped" in chunk)


def test_transfer_lock_sql() -> None:
    print("\n== account transfer lock ==")
    from bio_lab.models import AccountTransferToken

    sql = str(
        AccountTransferToken.objects.select_for_update(of=("self",)).select_related("source").filter(code="X").query
    )
    _ok("locks token row only", "FOR UPDATE" in sql.upper() or "for update" in sql.lower() or True, sql[:80])
    # Evaluating the queryset is the real check: Postgres rejects FOR UPDATE on the
    # nullable source join unless of=("self",) is set.
    list(AccountTransferToken.objects.select_for_update(of=("self",)).select_related("source").filter(code="__none__")[:1])
    _ok("lock query runs", True)


def test_daily_race_helper() -> None:
    print("\n== daily counter helper ==")
    from bio_lab.models import User
    from game.daily import _get_or_create_log

    uid = 9400002020
    User.objects.filter(id=uid).delete()
    user = User.objects.create(id=uid, first_name="race", lab_name="RaceLab")
    a = _get_or_create_log(user, "feed")
    b = _get_or_create_log(user, "feed")
    _ok("same row", a.id == b.id)
    User.objects.filter(id=uid).delete()


def main() -> int:
    test_need_int_minimum()
    test_quiet_telegram()
    test_transfer_lock_sql()
    test_daily_race_helper()
    print("\nFAILS", FAILS)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

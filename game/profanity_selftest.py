"""Quick checks for game.profanity.

Run: python -m game.profanity_selftest
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from game.creature import GameError  # noqa: E402
from game.profanity import assert_clean, contains_profanity  # noqa: E402

FAILS = 0


def check(name: str, text: str, expect: bool) -> None:
    global FAILS
    got = contains_profanity(text)
    if got == expect:
        print(f"  OK  {name}")
    else:
        FAILS += 1
        print(f" FAIL {name}: {text!r} -> {got} (want {expect})")


def main() -> None:
    print("profanity selftest")
    for t in ("ک.ص", "ک..ص", "ک  ص", "ک\u200cص", "ک-ص", "ک_ص"):
        check(f"variant {t!r}", t, True)
    check("compound dotted", "ک.ص مامانت", True)
    check("kir fa", "کیر", True)
    check("lab fuck", "آزمایشگاه Fucked", True)
    # english / translit found on server
    for t in ("nigger", "Nigga lab", "NIGGAZ", "dontBAcunt", "PORN HUB", "xxx",
              "Kos", "Kos2", "Koskhol", "Kos land", "Kir", "Megakir", "KirCos",
              "Successful Sex", "f0ck", "sh1t", "pussy", "Jendekhone"):
        check(f"en {t!r}", t, True)
    # server names that used to slip (allow-list ate the stem)
    for t in (
        "کوس مادر Oblivion", "نگامت سکسی", "اسپایدر من کسکش", "خارکسه",
        "حرومزاده", "حرام زاده", "گایشگاه", "به تخمم", "ممه اباد", "ممه",
        "کوسخول", "سکسی زن منه", "تخمه سگ", "کوس طلا", "خایه",
        "سلطان خایه مالی", "Kharkosse", "دیوث", "میگایومت معین",
    ):
        check(f"slip {t!r}", t, True)
    # clean / false-positive guards
    for t in ("کسی", "ایکس", "تیرکس", "دراکون", "عنکبوتی", "Kirito", "Kiran",
              "کسری", "حشاشین", "ترکوندی", "خدا زنتو نگه داره", "آزمایشگاه نور",
              "Knight", "Hassan", "Assassin", "Night Fury", "GLASS", "Koko sabzi",
              "آزمایشگاه ۴۵۵", "تی رکس", "پیکسل", "مسترمیکس", "بوکسور",
              "اسم آزمایشگاهت رو انتخاب کن", "کوسه", "فرانک کسل", "شکسته",
              "خاکستر", "Sussex", "class", "yasss", "ماکسول"):
        check(f"clean {t!r}", t, False)
    try:
        assert_clean("کص ننت")
        check("assert_clean raises", "should-have-raised", True)
    except GameError:
        print("  OK  assert_clean raises")
    print("ALL PASSED" if FAILS == 0 else f"{FAILS} FAILURES")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()

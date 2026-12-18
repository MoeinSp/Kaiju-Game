"""Referral join notice + step payout checks.

Run: python -m game.referral_selftest
Deletes the users it creates. Does NOT deploy.
"""

from __future__ import annotations

import os
import sys

os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from bio_lab.models import BotOutbox, User  # noqa: E402
from game import lab, referral  # noqa: E402

REF = 9200000301
FRIEND = 9200000302
FAILS = 0


def _ok(name: str, cond: bool, detail: str = "") -> None:
    global FAILS
    if cond:
        print(f"  OK  {name}" + (f" — {detail}" if detail else ""))
    else:
        FAILS += 1
        print(f" FAIL {name}" + (f" — {detail}" if detail else ""))


def _wipe() -> None:
    for row in BotOutbox.objects.all():
        if (row.payload or {}).get("chat_id") in (REF, FRIEND):
            row.delete()
    User.objects.filter(id__in=[REF, FRIEND]).delete()


def main() -> int:
    _wipe()
    referrer = User.objects.create(
        id=REF, username="ref_selftest", first_name="Ref", lab_name="LabRef",
        notifications_on=False, diamonds=100,
    )
    friend = User.objects.create(
        id=FRIEND, username="friend_selftest", first_name="Friend",
        notifications_on=False, diamonds=100, lab_xp=0, active_days=0,
    )
    bound = referral.register_referral(friend, True, REF)
    _ok("bind", bound and User.objects.get(id=FRIEND).referred_by == REF)

    notes = list(BotOutbox.objects.order_by("id"))
    texts = [row.payload.get("text", "") for row in notes if row.payload.get("chat_id") in (REF, FRIEND)]
    _ok("join notices queued even with notifications off", len(texts) == 2, str(len(texts)))
    _ok("referrer told about level 3", any("سطح 3" in t or "سطح ۳" in t for t in texts if "وارد بازی شد" in t))
    _ok("friend told the first reward waits", any("با لینک دعوت وارد شدی" in t for t in texts))

    friend = User.objects.get(id=FRIEND)
    friend.lab_xp = lab.xp_for_level(3)
    friend.active_days = 2
    friend.save(update_fields=["lab_xp", "active_days"])
    before_ref = User.objects.get(id=REF).diamonds
    before_fr = friend.diamonds
    referral.settle_referred_now(friend)
    friend.refresh_from_db()
    referrer.refresh_from_db()
    _ok("step 1 paid friend", friend.diamonds == before_fr + 45, str(friend.diamonds))
    _ok("step 1 paid referrer", referrer.diamonds == before_ref + 15, str(referrer.diamonds))
    _ok("step advanced", friend.referral_step == 1, str(friend.referral_step))

    paid_notes = [
        row.payload.get("text", "")
        for row in BotOutbox.objects.order_by("id")
        if "واریز شد" in row.payload.get("text", "")
    ]
    _ok("step notices queued", len(paid_notes) == 2, str(len(paid_notes)))

    referral.settle_referred_now(friend)
    friend.refresh_from_db()
    _ok("no double pay", friend.referral_step == 1 and friend.diamonds == before_fr + 45)

    _wipe()
    print("FAILS", FAILS)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

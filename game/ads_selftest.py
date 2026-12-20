"""Acquisition campaign checks.

Run: python -m game.ads_selftest
Deletes the rows it creates. Does NOT deploy.
"""

from __future__ import annotations

import os
from datetime import timedelta

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")

import django

django.setup()

from django.test import RequestFactory
from django.utils import timezone

from bio_lab.models import ActivityHour, AdArrival, AdCampaign, AdOpen, Creature, User
from game import ads
from telgame_site.api import user_started

UID = 9200000401
FAILS = 0


def _ok(name: str, cond: bool, detail: str = "") -> None:
    global FAILS
    if cond:
        print(f"  OK  {name}" + (f" — {detail}" if detail else ""))
    else:
        FAILS += 1
        print(f" FAIL {name}" + (f" — {detail}" if detail else ""))


def _wipe() -> None:
    AdArrival.objects.filter(user_id=UID).delete()
    AdOpen.objects.filter(user_id=UID).delete()
    ActivityHour.objects.filter(user_id=UID).delete()
    Creature.objects.filter(owner_id=UID).delete()
    User.objects.filter(id=UID).delete()
    AdCampaign.objects.filter(name__startswith="selftest-").delete()


def main() -> int:
    _wipe()
    public = ads.ensure_public_campaign()
    _ok("public key exists", bool(public.api_key))
    _ok("public key accepted", ads.campaign_for_key(public.api_key) is not None)

    personal = ads.create_campaign(AdCampaign.KIND_API_PERSONAL, "selftest-personal", 200_000)
    banner = ads.create_campaign(AdCampaign.KIND_BANNER, "selftest-banner", 100_000)
    _ok("personal key differs", personal.api_key != public.api_key)
    _ok("banner has no api key", banner.api_key is None)
    _ok("payload parse", ads.parse_payload(f"bn_{banner.code}") == (AdCampaign.KIND_BANNER, banner.code))

    user = User.objects.create(id=UID, username="ad_selftest", first_name="Ad", started_gate=True, lab_xp=0)
    ads.record_open(UID, f"bn_{banner.code}")
    bound = ads.bind_link(user, True, f"bn_{banner.code}")
    _ok("banner binds new player", bound and AdArrival.objects.filter(user=user, campaign=banner).exists())
    _ok("second bind refused", ads.bind_link(user, False, f"bn_{banner.code}") is False)

    api_user_id = UID  # already attributed to banner; API must not steal
    factory = RequestFactory()
    stolen = user_started(factory.get("/api/started/", {"key": personal.api_key, "user_id": str(api_user_id)}))
    _ok("api sees started", stolen.status_code == 200 and b'"started": true' in stolen.content)
    _ok("api does not reattribute", AdArrival.objects.get(user=user).campaign_id == banner.id)

    fresh_id = UID + 1
    User.objects.filter(id=fresh_id).delete()
    fresh = User.objects.create(id=fresh_id, username="ad_selftest2", started_gate=True)
    ok = user_started(factory.get("/api/started/", {"key": personal.api_key, "user": str(fresh_id)}))
    _ok("personal api attributes fresh user", ok.status_code == 200 and AdArrival.objects.filter(user=fresh, campaign=personal).exists())
    bad = user_started(factory.get("/api/started/", {"key": "nope", "user": str(fresh_id)}))
    _ok("bad key rejected", bad.status_code == 403)

    # Age the banner arrival so the 1-day score can be computed.
    arrival = AdArrival.objects.get(user=user)
    AdArrival.objects.filter(id=arrival.id).update(arrived_at=timezone.now() - timedelta(days=1, hours=2))
    user.active_days = 2
    user.lab_xp = 80
    user.last_active_day = timezone.localdate().isoformat()
    user.save(update_fields=["active_days", "lab_xp", "last_active_day"])
    ActivityHour.objects.create(user_id=UID, day=timezone.localdate().isoformat(), hour=12, private=True)
    report = ads.campaign_report(banner)
    _ok("one-day score ready", report["score_1"] is not None, str(report["score_1"]))
    _ok("three-day score waits", report["score_3"] is None)
    _ok("played counted", report["played"] == 1)

    User.objects.filter(id=fresh_id).delete()
    _wipe()
    print("FAILS", FAILS)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

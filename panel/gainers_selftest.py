"""The income table's single-day filter.

Run: python -m panel.gainers_selftest
Deletes the player and the staff login it creates.
"""

from __future__ import annotations

import datetime
import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from django.contrib.auth.models import User as AuthUser  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from bio_lab.models import DailyResourceGain, User  # noqa: E402
from panel import gainers as g  # noqa: E402

UID = 9100000091
STAFF = "gainers-date-selftest"


def _wipe():
    User.objects.filter(id=UID).delete()
    AuthUser.objects.filter(username=STAFF).delete()


def _ok(name, cond, detail=""):
    if not cond:
        raise AssertionError(f"{name} failed {detail}")
    print(f"ok  {name}")


def check_parse():
    today = timezone.localdate()
    yday = today - datetime.timedelta(days=1)
    _ok("empty", g.parse_day(None) is None and g.parse_day("") is None and g.parse_day("   ") is None)
    _ok("garbage", g.parse_day("دیروز") is None and g.parse_day("2026/12/05") is None)
    _ok("future", g.parse_day((today + datetime.timedelta(days=1)).isoformat()) is None)
    _ok("too old", g.parse_day("2020-01-01") is None)
    _ok("yesterday", g.parse_day(yday.isoformat()) == yday)
    _ok("today", g.parse_day(today.isoformat()) == today)
    _ok("window one day", g.window_keys(7, yday) == [yday.isoformat()])
    _ok("window rolling", g.window_keys(2, None) == [today.isoformat(), yday.isoformat()])
    label = g.day_label(yday)
    _ok("label", label.startswith(("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")) and "/" in label, label)


def check_rows():
    from game.exchange import GOLD_PER_DNA_BUY
    from game.ledger import exchange_net_coins

    today = timezone.localdate()
    yday = today - datetime.timedelta(days=1)
    user = User.objects.create(id=UID, username="gainers_date", first_name="t", coins=18988)
    DailyResourceGain.objects.create(user=user, day=today.isoformat(), source="arena", coins=100)
    # buy_gold 900 + buy_dna 40 DNA (= 400 gold spent) → net exchange = 500
    DailyResourceGain.objects.create(user=user, day=yday.isoformat(), source="exchange", coins=900, dna=40)
    DailyResourceGain.objects.create(user=user, day=yday.isoformat(), source="hunt", coins=50)
    cache.clear()

    _ok("net helper", exchange_net_coins(900, 40) == 900 - 40 * GOLD_PER_DNA_BUY)

    one = g.player_gains(UID, 7, day=yday)
    _ok("player one day", one["totals"]["coins"] == 550 and len(one["days"]) == 1, one["totals"])
    srcs = {s["src"]: s["coins"] for s in one["sources"]}
    _ok("player sources split exchange", srcs == {"hunt": 50, "exchange_in": 900, "exchange_out": -400}, srcs)
    _ok("exchange at end", [s["src"] for s in one["sources"][-2:]] == ["exchange_in", "exchange_out"],
        [s["src"] for s in one["sources"]])
    _ok("player exchange dna out", next(s["dna"] for s in one["sources"] if s["src"] == "exchange_out") == 40)
    _ok("player exchange dna in spent", next(s["dna"] for s in one["sources"] if s["src"] == "exchange_in") == -90)

    # only DNA→gold still keeps a zero طلا→دی‌ان‌ای line at the end
    DailyResourceGain.objects.filter(user=user, day=yday.isoformat(), source="exchange").update(coins=900, dna=0)
    cache.clear()
    only_in = g.player_gains(UID, 7, day=yday)
    _ok("zero out kept", [s["src"] for s in only_in["sources"] if s["src"].startswith("exchange")]
        == ["exchange_in", "exchange_out"], [s["src"] for s in only_in["sources"]])
    _ok("zero out value", next(s["coins"] for s in only_in["sources"] if s["src"] == "exchange_out") == 0)
    DailyResourceGain.objects.filter(user=user, day=yday.isoformat(), source="exchange").update(coins=900, dna=40)

    both = g.player_gains(UID, 2)
    _ok("player two days", both["totals"]["coins"] == 650 and len(both["days"]) == 2, both["totals"])

    board = g.top("coins", 7, day=yday)
    row = next((r for r in board["rows"] if r["id"] == UID), None)
    _ok("board has the player", row is not None)
    _ok("board is yesterday only", row["total"] == 550 and board["days"] == [yday.isoformat()], row)
    _ok("board skips today", all(p["src"] != "arena" for p in row["parts"]))
    exch = next(p for p in row["parts"] if p["src"] == "exchange")
    _ok("board exchange net", exch["v"] == 500, exch)

    filt = g.top("coins", 7, day=yday, source="exchange")
    _ok("source filter", filt["source"] == "exchange" and filt["rows"][0]["id"] == UID)
    _ok("source filter amount", filt["rows"][0]["total"] == 500 and filt["total"] == 500, filt["rows"][0])
    _ok("parse source", g.parse_source("exchange") == "exchange" and g.parse_source("nope") is None)


def check_page():
    today = timezone.localdate()
    yday = today - datetime.timedelta(days=1)
    staff = AuthUser.objects.create_user(STAFF, password="x", is_staff=True)
    client = Client()
    client.force_login(staff)

    home = client.get("/panel/gainers/")
    _ok("page today", home.status_code == 200, home.status_code)
    html = home.content.decode()
    _ok("date control", 'name="d"' in html and "یک روز" in html and "نمایش" in html)
    _ok("today chip on", 'href="?f=coins&amp;n=1" class="on"' in html or 'href="?f=coins&n=1" class="on"' in html, "امروز chip")

    picked = client.get("/panel/gainers/", {"f": "coins", "d": yday.isoformat()})
    _ok("page yesterday", picked.status_code == 200, picked.status_code)
    body = picked.content.decode()
    _ok("date filled", f'value="{yday.isoformat()}"' in body)
    _ok("yesterday chip off", 'href="?f=coins&amp;n=1" class=""' in body or 'href="?f=coins&n=1" class=""' in body)
    _ok("only that day", "فقط" in body and yday.isoformat() in body)
    _ok("dna keeps the day", f"f=dna&amp;n=1&amp;d={yday.isoformat()}" in body or f"f=dna&n=1&d={yday.isoformat()}" in body)
    _ok("row keeps the day", f"d={yday.isoformat()}" in body)

    bad = client.get("/panel/gainers/", {"d": "not-a-day"})
    _ok("bad date falls back", bad.status_code == 200 and 'value=""' in bad.content.decode())

    future = client.get("/panel/gainers/", {"d": (today + datetime.timedelta(days=1)).isoformat()})
    _ok("future falls back", future.status_code == 200 and 'class="on"' in future.content.decode())


def main():
    _wipe()
    try:
        check_parse()
        check_rows()
        check_page()
    finally:
        _wipe()
    print("gainers date filter ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())

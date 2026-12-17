"""Smoke: 30-day login calendar grant + miss-reset + cycle wrap + streak split."""

from __future__ import annotations


def run() -> None:
    from datetime import timedelta

    from django.utils import timezone

    from bio_lab.models import Creature, CreaturePickTicket, User
    from game import daily, login_calendar
    from game.daily import today_str

    uid = 9_303_001
    User.objects.filter(id=uid).delete()
    user = User.objects.create(id=uid, lab_name="CalLab", coins=0, dna_fragments=0, diamonds=0)
    Creature.objects.create(
        owner=user, name="آژدها", element="fire", rarity="epic",
        level=20, star_level=2, is_active=True,
        base_hp=200, base_atk=40, base_def=20, base_spd=20,
    )

    assert len(login_calendar.DAY_REWARDS) == 30
    assert login_calendar.DAY_REWARDS[7]["pick"] == ("mythic", 1)
    assert login_calendar.DAY_REWARDS[21]["pick"] == ("mythic", 1)
    assert login_calendar.DAY_REWARDS[30]["pick"] == ("mythic", 2)
    assert sum(d.get("gold", 0) for d in login_calendar.DAY_REWARDS.values()) == 50_000
    assert sum(d.get("dna", 0) for d in login_calendar.DAY_REWARDS.values()) == 5_000
    assert login_calendar.GOLD_DNA_TABLE_MULT == 2.0
    assert login_calendar.GOLD_TOTAL_WEAK == 100_000
    assert login_calendar.gold_dna_factor_for_power(400) == 1.0
    assert login_calendar.gold_dna_factor_for_power(6000) == 40.0
    weak = sum(login_calendar.preview_day(d, 1.0, 0.7)["gold"] for d in range(1, 31))
    strong = sum(login_calendar.preview_day(d, 40.0, 2.2)["gold"] for d in range(1, 31))
    assert weak == 100_000
    assert strong == 4_000_000
    assert sum(login_calendar.preview_day(d, 1.0)["dna"] for d in range(1, 31)) == 10_000
    assert sum(login_calendar.preview_day(d, 40.0)["dna"] for d in range(1, 31)) == 400_000
    # Day 1 at max power must clear the old ~10k ceiling.
    assert login_calendar.preview_day(1, 40.0)["gold"] >= 35_000

    b1 = daily.apply_daily_login(user)
    assert b1 is not None and b1["day"] == 1 and b1["coins"] > 0
    user.refresh_from_db()
    assert user.login_calendar_day == 1
    assert user.login_streak == 1
    assert daily.apply_daily_login(user) is None  # same day

    yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()

    # Old high streak must NOT jump the calendar — only login_calendar_day does.
    User.objects.filter(id=uid).update(
        last_login_day=yesterday, login_streak=99, login_calendar_day=6,
    )
    user.refresh_from_db()
    b7 = daily.apply_daily_login(user)
    assert b7 is not None and b7["day"] == 7
    user.refresh_from_db()
    assert user.login_calendar_day == 7
    assert user.login_streak == 100  # unbounded streak continues
    assert b7.get("pick") and b7["pick"]["star_level"] == 1
    assert CreaturePickTicket.objects.filter(user_id=uid, used_at__isnull=True).count() >= 1

    # Miss a day → calendar + streak both reset to 1
    User.objects.filter(id=uid).update(
        last_login_day=(timezone.localdate() - timedelta(days=3)).isoformat(),
        login_streak=10,
        login_calendar_day=10,
    )
    user.refresh_from_db()
    b_reset = daily.apply_daily_login(user)
    assert b_reset is not None and b_reset["day"] == 1
    user.refresh_from_db()
    assert user.login_calendar_day == 1
    assert user.login_streak == 1

    # Cycle wrap: calendar 30 → next day is 1; streak keeps climbing
    User.objects.filter(id=uid).update(
        last_login_day=yesterday, login_streak=40, login_calendar_day=30,
    )
    user.refresh_from_db()
    b_wrap = daily.apply_daily_login(user)
    assert b_wrap is not None and b_wrap["day"] == 1
    user.refresh_from_db()
    assert user.login_calendar_day == 1
    assert user.login_streak == 41

    # Day 30 pick is 2★
    User.objects.filter(id=uid).update(
        last_login_day=yesterday, login_streak=5, login_calendar_day=29,
    )
    user.refresh_from_db()
    before = CreaturePickTicket.objects.filter(user_id=uid).count()
    b30 = daily.apply_daily_login(user)
    assert b30 is not None and b30["day"] == 30
    assert b30.get("pick") and b30["pick"]["star_level"] == 2
    assert CreaturePickTicket.objects.filter(user_id=uid).count() == before + 1
    ticket = CreaturePickTicket.objects.filter(user_id=uid).order_by("-id").first()
    assert ticket.star_level == 2

    html = login_calendar.format_calendar_html(login_calendar.calendar_preview(user))
    assert "/start" not in html
    assert "DNA" not in html
    assert "دی‌ان‌ای" in html or "گرفته شد" in html
    assert "روزهای ویژه" in html
    assert "هر روز که بیای" in html
    assert len(html) < 4000
    w0 = login_calendar.format_calendar_html(login_calendar.calendar_preview(user), week=0)
    assert "هفته 1 از 5" in w0

    User.objects.filter(id=uid).delete()
    print("login_calendar_selftest OK", today_str())


if __name__ == "__main__":
    import os
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
    django.setup()
    run()

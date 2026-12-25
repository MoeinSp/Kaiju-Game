"""«هدیه‌ی برگشت» (owner, 2026-12-25): a player who has been away for a week gets a private message with a gift
waiting: 100 diamonds, a speed card and a lucky egg (epic to mythic). Every further week away brings the same message
again for the SAME gift, never a second one. Once it is taken, the next week of absence starts a new one, for ever.

One `ComebackGift` row = one gift. bot/handlers/comeback.py sends the messages and hatches the egg.
"""

from __future__ import annotations

import datetime

from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from bio_lab.models import ActivityHour, BotConfig, ComebackGift, Creature, User
from game import constants
from game.creature import GameError

AWAY_DAYS = 7
DIAMONDS = 100
CARD_MINUTES = 60
EGG = {"epic": 70, "legendary": 25, "mythic": 5}   # never shown to players
HOURS = (10, 22)      # local hours a message may go out
PER_RUN = 60          # a run every 5 minutes: ~8,600 a day, the longest-lost players last
CATEGORY = "comeback"   # its switch in «اعلان‌ها» (User.notify_off)


def enabled() -> bool:
    return BotConfig.objects.filter(id=1).values_list("comeback_on", flat=True).first() is not False


def switch(on: bool) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"comeback_on": bool(on)})


def due(now=None, limit: int = PER_RUN) -> list[int]:
    """Players to write to right now."""
    now = now or timezone.now()
    if not HOURS[0] <= timezone.localtime(now).hour < HOURS[1] or not enabled():
        return []
    week = now - datetime.timedelta(days=AWAY_DAYS)
    day = (timezone.localtime(now).date() - datetime.timedelta(days=AWAY_DAYS)).isoformat()
    # `last_active_day` only knows the bot, ActivityHour the Mini App too
    played = ActivityHour.objects.filter(user_id=OuterRef("pk"), day__gt=day)
    told = ComebackGift.objects.filter(user_id=OuterRef("pk")).filter(Q(sent_at__gt=week) | Q(claimed_at__gt=week))
    return list(User.objects.filter(~Exists(played), ~Exists(told), notifications_on=True, is_banned=False, created_at__lte=week,
                                    last_active_day__lte=day)
                .exclude(notify_off__contains=CATEGORY).order_by("-last_active_day", "id").values_list("id", flat=True)[:limit])


def _away_days(user: User) -> int:
    last = max(user.last_active_day or "", ActivityHour.objects.filter(user_id=user.id).order_by("-day").values_list("day", flat=True).first() or "")
    day = datetime.date.fromisoformat(last) if last else timezone.localtime(user.created_at).date()
    return (timezone.localdate() - day).days


def open_gift(user_id: int) -> dict | None:
    """Write down that the message goes out now (before it does: a crash must not send it twice) and return
    what it says. `undo` takes it back."""
    from game import story

    user = User.objects.filter(id=user_id).first()
    if user is None:
        return None
    try:
        with transaction.atomic():
            row, new = ComebackGift.objects.get_or_create(user=user, claimed_at=None)
    except IntegrityError:   # another process has just written it
        return None
    before = row.sent_at
    ComebackGift.objects.filter(pk=row.pk).update(sent_at=timezone.now(), sent=F("sent") + 1)
    kaiju = Creature.objects.filter(owner=user, is_active=True).first() or Creature.objects.filter(owner=user).order_by("-level", "id").first()
    quest = story.get_active_quest(user) if kaiju else None
    return {
        "user_id": user.id, "gift": row.pk, "before": before, "days": max(AWAY_DAYS, _away_days(user)), "kaiju": kaiju,
        # «how far to the end of this chapter of the tutorial»; None = finished (or no kaiju yet)
        "steps_left": quest["ch_total"] - quest["ch_step"] + 1 if quest else None, "chapter": quest["chapter"] if quest else None,
    }


def undo(msg: dict) -> None:
    """The message did not go out."""
    row = ComebackGift.objects.filter(pk=msg["gift"])
    if msg["before"] is None:
        row.delete()
    else:
        row.update(sent_at=msg["before"], sent=F("sent") - 1)


def waiting(user: User) -> bool:
    return ComebackGift.objects.filter(user=user, claimed_at=None).exists()


@transaction.atomic
def claim(user: User) -> Creature:
    """Take the waiting gift → the kaiju out of its egg."""
    from game import lootbox
    from game.buildings import grant_speedup_card
    from game.ledger import record_gain

    if not Creature.objects.filter(owner=user).exists():
        raise GameError("اول تخم خودت رو بشکن تا اولین کایجوت به دنیا بیاد؛ هدیه‌ت سر جاشه.")
    if not ComebackGift.objects.filter(user=user, claimed_at=None).update(claimed_at=timezone.now()):
        raise GameError("این هدیه رو قبلاً گرفتی.")
    User.objects.filter(id=user.id).update(diamonds=F("diamonds") + DIAMONDS)
    record_gain(user, "comeback", diamonds=DIAMONDS)
    grant_speedup_card(user, CARD_MINUTES, count=1)
    child = lootbox._roll_creature(user, lootbox.roll_rarity(EGG))
    ComebackGift.objects.filter(user=user, claimed_at__isnull=False, rarity="").update(rarity=child.rarity)
    return child


def mute(user: User) -> None:
    with transaction.atomic():
        raw = User.objects.select_for_update().values_list("notify_off", flat=True).get(id=user.id)
        off = {c for c in (raw or "").split(",") if c} | {CATEGORY}
        User.objects.filter(id=user.id).update(notify_off=",".join(sorted(off)))


def stats(days: int = 30) -> dict:
    """For the web panel: how many were written to, came back and took the gift."""
    rows = ComebackGift.objects.filter(sent_at__gte=timezone.now() - datetime.timedelta(days=days))
    told = back = taken = messages = mythic = 0
    for sent_at, sent, claimed, rarity, last in rows.values_list("sent_at", "sent", "claimed_at", "rarity", "user__last_active_day"):
        told += 1
        messages += sent
        taken += claimed is not None
        mythic += rarity == "mythic"
        back += claimed is not None or (last or "") >= timezone.localtime(sent_at).date().isoformat()
    pct = lambda n: round(100 * n / told, 1) if told else 0   # noqa: E731
    return {"on": enabled(), "days": days, "told": told, "messages": messages, "back": back, "back_pct": pct(back),
            "taken": taken, "taken_pct": pct(taken), "mythic": mythic}


def picture(kaiju: Creature | None) -> str | None:
    """The card on top of the message: the player's own kaiju, whole, and the egg."""
    from game import skin_card
    from game.media import get_feature_image_path

    if kaiju is None:
        return get_feature_image_path("first_hatch")
    return skin_card.render_comeback(kaiju)


def gift_lines() -> list[str]:
    words = [constants.RARITY_LABELS[r].split(" ", 1)[-1] for r in EGG]
    return [f"🥚 یه تخم شانسی: {words[0]}، {words[1]} یا حتی <b>{words[2]}</b>",
            f"💎 <code>{DIAMONDS}</code> الماس", f"⏩ یه کارت سرعت <code>{CARD_MINUTES}</code> دقیقه‌ای"]

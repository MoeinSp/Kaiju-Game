"""Where a player came from — for the owner's purchase reports (2026-12-21).

Two things were always recorded: who invited them (`User.referred_by`) and which ad brought them
(`AdArrival`: a campaign link or a partner's API check). Everybody else just «appeared». So the first
time a row is made for a player (bio_lab.repository.get_or_create_user), the update it came in is
written to `User.came_from`: a plain /start, the /start link's payload, or the group they played in.

`came_from` is one short string: "start", "start:<payload>", "group:<chat id>:<title>", "inline".
Empty = the player is older than this record.
"""

from __future__ import annotations

import html
import logging
from contextvars import ContextVar

from django.utils import timezone

log = logging.getLogger("kaiju.origin")
# (user id, came_from) of the update being handled; set by bot/middleware.py, copied into DB threads
_NOW: ContextVar[tuple[int, str] | None] = ContextVar("kaiju_origin", default=None)
MAX = 160

_START = {
    "sub_silver": "لینک خرید اشتراک نقره‌ای", "sub_gold": "لینک خرید اشتراک طلایی",
    "subscription": "لینک اشتراک", "vip": "لینک اشتراک",
    "alchemy": "لینک کیمیاگری", "blackmarket": "لینک کیمیاگری", "kimia": "لینک کیمیاگری",
    "tour": "دکمه‌ی آموزش توی گروه", "allywar": "دکمه‌ی جنگ اتحاد توی گروه", "spit_how": "راهنمای تف‌بازی",
}


def note_update(user_id: int, chat_type: str | None, chat_id: int | None, title: str | None, text: str | None) -> None:
    """Remember what this update is, in case it turns out to be somebody's first."""
    if chat_type in ("group", "supergroup"):
        came = f"group:{chat_id}:{title or ''}"
    elif chat_type is None:
        came = "inline"
    else:
        parts = (text or "").split(maxsplit=1)
        payload = parts[1].strip() if len(parts) == 2 and parts[0].split("@")[0] == "/start" else ""
        came = f"start:{payload}" if payload else "start"
    _NOW.set((int(user_id), came[:MAX]))


def first_seen(user_id: int) -> str:
    """The `came_from` of a row being created now. Somebody met through ANOTHER player's update (a
    reply in a group) gets the group; the other player's own /start link is not theirs."""
    now = _NOW.get()
    if now is None or (now[0] != user_id and not now[1].startswith("group:")):
        return ""
    return now[1]


def _person(user_id: int) -> str:
    from bio_lab.models import User
    from bio_lab.repository import lab_plain

    u = User.objects.filter(id=user_id).first()
    if u is None:
        return f"<code>{user_id}</code>"
    name = f"@{html.escape(u.username)}" if u.username else html.escape(lab_plain(u))
    return f"{name} (<code>{u.id}</code>)"


def _campaign(row) -> str:
    from game.ads import KIND_LABELS

    note = f" ({html.escape(row.note)})" if row.note else ""
    return f"{KIND_LABELS.get(row.kind, row.kind)} «<b>{html.escape(row.name)}</b>»{note}"


def _from_payload(payload: str) -> str:
    from bio_lab.models import AdCampaign, Alliance, FriendChallenge, SkillContest, SpitMatch
    from game import ads

    if payload in _START:
        return _START[payload]
    ad = ads.parse_payload(payload)
    if ad:
        row = AdCampaign.objects.filter(kind=ad[0], code=ad[1]).first()
        return f"تبلیغ · {_campaign(row)} (خاموش یا بایگانی‌شده)" if row else "لینک تبلیغی که پاک شده"
    head, _, rest = payload.partition("_")
    if head == "g":
        return "دکمه‌ی «ادامه توی پیوی» از یه گروه"
    if head == "ref":
        return "لینک دعوتی که صاحبش پیدا نشد"
    if head == "duel":
        row = FriendChallenge.objects.filter(code=rest).first()
        return "لینک چالش دوئل" + (f" از {_person(row.challenger_id)}" if row else "")
    if head == "spit" and rest[:1] == "t":
        room = SkillContest.objects.filter(code=rest[1:]).first()
        return "لینک نبرد رکوردی" + (f" از {_person(room.host_id)}" if room else "")
    if head == "spit":
        row = SpitMatch.objects.filter(code=rest[1:]).first() if rest[:1] == "c" else (
            SpitMatch.objects.filter(id=int(rest[1:])).first() if rest[:1] == "m" and rest[1:].isdigit() else None)
        return "لینک تف‌بازی" + (f" از {_person(row.a_id)}" if row else "")
    if head == "ally":
        row = Alliance.objects.filter(invite_code=rest).first()
        return "لینک دعوت اتحاد" + (f" «{html.escape(row.name)}»" if row else "")
    if head == "tut":
        return "لینک ویدیوی آموزش"
    if head == "axfer":
        return "لینک انتقال اکانت"
    return f"لینک ناشناخته <code>{html.escape(payload)}</code>"


def _from_first(came: str) -> str:
    if came.startswith("group:"):
        chat_id, _, title = came[6:].partition(":")
        return f"گروه «{html.escape(title)}» (<code>{chat_id}</code>)" if title else f"گروه <code>{chat_id}</code>"
    if came == "inline":
        return "پیام اینلاین ربات توی یه چت"
    if came.startswith("start:"):
        return _from_payload(came[6:])
    return "مستقیم، بدون لینک (جستجو یا آیدی ربات)"


def describe(user) -> list[str]:
    """The player's sources as HTML parts, the surest first; the last ones are only hints."""
    from bio_lab.models import AdArrival, AdOpen, Group

    out = []
    if user.referred_by:
        out.append(f"رفرال {_person(user.referred_by)}")
    arrival = AdArrival.objects.filter(user_id=user.id).select_related("campaign").first()
    if arrival:
        out.append(f"تبلیغ · {_campaign(arrival.campaign)}")
    came = user.came_from
    # the ref / ad link itself is already told above; a duel or group on the way adds to it
    known = out and (came in ("", "start") or came.startswith(("start:ref_", "start:fj_", "start:bn_")))
    if came and not known:
        out.append(_from_first(came))
    elif not out:
        out.append("رفرال و لینک تبلیغ نداره (مستقیم اومده یا قبل از ثبت این اطلاعات)")
    if not user.referred_by and not arrival and not came.startswith("group:"):
        titles = list(Group.objects.filter(groupmembership__user_id=user.id).order_by("groupmembership__id")
                      .exclude(title=None).values_list("title", flat=True)[:2])
        if titles:
            out.append("توی این گروه‌ها بازی می‌کنه: " + "، ".join(html.escape(t) for t in titles))
    later = (AdOpen.objects.filter(user_id=user.id).exclude(campaign_id=arrival.campaign_id if arrival else None)
             .select_related("campaign").order_by("-id").first())
    if later:
        out.append(f"لینک {_campaign(later.campaign)} رو هم زده، ولی قبلش بازیکن بود")
    return out


def report_html(user_id: int) -> str:
    """The «از کجا اومده» lines of a purchase report. Never raises: a report must go out anyway."""
    from bio_lab.models import User

    try:
        user = User.objects.filter(id=user_id).first()
        if user is None:
            return ""
        parts = describe(user)
        return "\n".join([f"📍 از کجا اومده: {parts[0]}", *(f"▫️ {p}" for p in parts[1:]),
                          f"📅 ورود به بازی: <code>{timezone.localtime(user.created_at):%Y/%m/%d %H:%M}</code>"])
    except Exception:  # noqa: BLE001
        log.exception("origin of user %s failed", user_id)
        return ""

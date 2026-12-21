import datetime

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from bio_lab.models import Alliance, Creature, User
from bio_lab.repository import lock_row
from game import constants
from game.combat import resolve_duel
from game.creature import GameError

ALLIANCE_NAME_MAX_LEN = 32
ALLIANCE_CREATE_COST = 50_000  # gold charged to found a new alliance


def validate_new_alliance(user: User, name: str | None = None) -> None:
    """Check everything create_alliance needs WITHOUT creating anything: the user isn't
    already in an alliance, they can afford the founding fee, and (when `name` is given)
    it's a valid, unused name. Raises GameError on the first problem. Used to gate the
    name-entry step and the final confirm so a broke player never even picks a name."""
    if user.alliance_id is not None:
        raise GameError("اول باید از اتحاد فعلیت با /alliance_leave خارج بشی.")
    if user.coins < ALLIANCE_CREATE_COST:
        raise GameError(
            f"ساخت اتحاد <b>{ALLIANCE_CREATE_COST:,}</b> طلا هزینه داره "
            f"(الان {user.coins:,} داری). اول طلا جمع کن."
        )
    if name is not None:
        name = name.strip()
        if not name or len(name) > ALLIANCE_NAME_MAX_LEN:
            raise GameError(f"اسم اتحاد باید بین ۱ تا {ALLIANCE_NAME_MAX_LEN} کاراکتر باشه.")
        _assert_name_safe(name)
        if Alliance.objects.filter(name__iexact=name).exists():
            raise GameError("این اسم قبلاً گرفته شده، یه اسم دیگه امتحان کن.")


def _assert_name_safe(name: str) -> None:
    """Alliance names are printed raw inside HTML messages all over the bot (cards,
    leaderboards, war DMs), so the HTML control characters are simply not allowed —
    one name like «<b>» used to break the formatting of every public board."""
    if any(ch in name for ch in "<>&"):
        raise GameError("اسم اتحاد نمی‌تونه شامل < یا > یا & باشه. یه اسم دیگه بفرست.")
    from game.profanity import assert_clean
    assert_clean(name, what="اسم اتحاد")


@transaction.atomic
def create_alliance(user: User, name: str) -> Alliance:
    name = name.strip()
    if not name or len(name) > ALLIANCE_NAME_MAX_LEN:
        raise GameError(f"اسم اتحاد باید بین ۱ تا {ALLIANCE_NAME_MAX_LEN} کاراکتر باشه.")
    _assert_name_safe(name)
    if user.alliance_id is not None:
        raise GameError("اول باید از اتحاد فعلیت با /alliance_leave خارج بشی.")
    if Alliance.objects.filter(name__iexact=name).exists():
        raise GameError("این اسم قبلاً گرفته شده، یه اسم دیگه امتحان کن.")
    # charge the founding fee under a row lock so a rapid double-tap can't found two
    locked = User.objects.select_for_update().get(id=user.id)
    if locked.coins < ALLIANCE_CREATE_COST:
        raise GameError(
            f"ساخت اتحاد <b>{ALLIANCE_CREATE_COST:,}</b> طلا هزینه داره "
            f"(الان {locked.coins:,} داری)."
        )
    locked.coins -= ALLIANCE_CREATE_COST
    locked.save(update_fields=["coins"])
    user.coins = locked.coins  # keep the caller's instance in sync

    alliance = Alliance.objects.create(name=name, leader=user)
    _join_stamp(user, alliance)
    return alliance


ALLIANCE_RENAME_COST = 1000   # diamonds


@transaction.atomic
def rename_alliance(user: User, new_name: str, dry: bool = False) -> dict:
    """Leader-only: change the alliance's name for ALLIANCE_RENAME_COST diamonds.

    Validated exactly like a new alliance name (length, HTML control characters, taken) —
    the name is printed raw inside HTML messages everywhere, so the rename must not be a
    way around the founding checks. The diamonds are taken under a row lock so a double tap
    can't pay twice, and the alliance row is locked so two leaders of two alliances can't
    race for the same name."""
    new_name = (new_name or "").strip()
    if not new_name or len(new_name) > ALLIANCE_NAME_MAX_LEN:
        raise GameError(f"اسم اتحاد باید بین ۱ تا {ALLIANCE_NAME_MAX_LEN} کاراکتر باشه.")
    _assert_name_safe(new_name)
    if user.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=user.alliance_id)
    if alliance.leader_id != user.id:
        raise GameError("فقط رهبر می‌تونه اسم اتحاد رو عوض کنه.")
    if alliance.name == new_name:
        raise GameError("این همون اسم فعلی اتحاده؛ یه اسم دیگه بفرست.")
    if Alliance.objects.filter(name__iexact=new_name).exclude(id=alliance.id).exists():
        raise GameError("این اسم قبلاً گرفته شده، یه اسم دیگه امتحان کن.")
    locked = User.objects.select_for_update().get(id=user.id)
    if locked.diamonds < ALLIANCE_RENAME_COST:
        raise GameError(
            f"عوض کردن اسم اتحاد <b>{ALLIANCE_RENAME_COST:,}</b> الماس هزینه داره "
            f"(الان {locked.diamonds:,} داری)."
        )
    if dry:   # the bot's confirm step: everything checked, nothing charged
        return {"dry": True, "alliance": alliance, "old_name": alliance.name,
                "new_name": new_name, "cost": ALLIANCE_RENAME_COST}
    locked.diamonds -= ALLIANCE_RENAME_COST
    locked.save(update_fields=["diamonds"])
    user.diamonds = locked.diamonds
    old_name = alliance.name
    alliance.name = new_name
    alliance.save(update_fields=["name"])
    return {"alliance": alliance, "old_name": old_name, "new_name": new_name,
            "cost": ALLIANCE_RENAME_COST}


def _join_stamp(user: User, alliance: Alliance) -> None:
    """Attach a user to an alliance and record WHEN they joined — a brand-new member is
    gated from raid attacks and war rallies until the next midnight."""
    user.alliance = alliance
    user.alliance_joined_at = timezone.now()
    user.is_alliance_deputy = False  # rank never carries over from a previous alliance
    user.save(update_fields=["alliance", "alliance_joined_at", "is_alliance_deputy"])
    # every way in (auto-join, approved request, invite, link) passes here: the player's other
    # invites close and «پاداش رشد» is paid when it applies (game/alliance_recruit.py)
    from game import alliance_boosts, alliance_recruit

    alliance_recruit.on_joined(user, alliance)
    # a bigger alliance pays more per boost: time bought at a cheaper tier shrinks to match
    alliance_boosts.on_member_joined(alliance.id)


def join_alliance(user: User, name: str) -> Alliance:
    if user.alliance_id is not None:
        raise GameError("اول باید از اتحاد فعلیت با /alliance_leave خارج بشی.")
    alliance = Alliance.objects.filter(name__iexact=name.strip()).first()
    if alliance is None:
        raise GameError("همچین اتحادی پیدا نشد. اسم رو دقیق بنویس یا با /alliance_create یکی بساز.")
    _assert_has_room(alliance)

    _join_stamp(user, alliance)
    return alliance


def _active_power(user: User) -> int:
    from game.creature import creature_power
    from game.equipment import get_equipped_items

    c = Creature.objects.filter(owner=user, is_active=True).first()
    return creature_power(c, get_equipped_items(c)) if c is not None else 0


def _deputies_qs(alliance: Alliance):
    return User.objects.filter(alliance_id=alliance.id, is_alliance_deputy=True)


def _manager_ids(alliance: Alliance) -> set[int]:
    ids = set(_deputies_qs(alliance).values_list("id", flat=True))
    if alliance.leader_id:
        ids.add(alliance.leader_id)
    return ids


def _sync_legacy_deputy(alliance: Alliance) -> None:
    """Keep Alliance.deputy pointing at one deputy so old single-deputy readers still work."""
    first = _deputies_qs(alliance).order_by("id").first()
    new_id = first.id if first else None
    if alliance.deputy_id != new_id:
        alliance.deputy_id = new_id
        alliance.save(update_fields=["deputy"])


def _is_manager(user: User, alliance: Alliance) -> bool:
    if alliance is None or user is None or user.alliance_id != alliance.id:
        return False
    if user.id == alliance.leader_id:
        return True
    return bool(user.is_alliance_deputy)


def _assert_manager(user: User, alliance: Alliance, what: str = "این کار") -> None:
    """Leader OR any deputy may do it. Deputies have the leader's full operational powers
    (building/perk upgrades, treasury, starting a war, approvals, kicks…) — everything
    except disbanding the alliance, transferring leadership, and (re)assigning deputies."""
    if not _is_manager(user, alliance):
        raise GameError(f"فقط رهبر یا قائم‌مقام می‌تونه {what} رو انجام بده.")


@transaction.atomic
def request_or_join(user: User, name: str) -> dict:
    alliance = Alliance.objects.filter(name__iexact=name.strip()).first()
    if alliance is None:
        raise GameError("همچین اتحادی پیدا نشد. اسم رو دقیق بنویس یا با /alliance_create یکی بساز.")
    return _request_or_join(user, alliance)


@transaction.atomic
def request_or_join_by_id(user: User, alliance_id: int) -> dict:
    alliance = Alliance.objects.filter(id=alliance_id).first()
    if alliance is None:
        raise GameError("این اتحاد دیگه وجود نداره.")
    return _request_or_join(user, alliance)


def _request_or_join(user: User, alliance: Alliance) -> dict:
    """The «پیوستن» core. Joins instantly when the alliance is on auto-accept and the
    min-power gate passes; otherwise files a join request the leader/deputy approve.
    A player already in an alliance must leave first — enforced here, so no one can
    ever end up in two at once."""
    if user.alliance_id is not None:
        raise GameError("تو الان توی یه اتحادی — اول باید ازش خارج شی، بعد به یکی دیگه درخواست بدی.")
    _assert_has_room(alliance)
    power = _active_power(user)
    if power < alliance.min_join_power:
        raise GameError(
            f"حداقل قدرت لازم برای پیوستن به این اتحاد <b>{alliance.min_join_power}</b> است "
            f"(قدرت تو {power}). اول هیولات رو قوی‌تر کن."
        )
    if alliance.auto_accept:
        _join_stamp(user, alliance)
        return {"joined": True, "alliance": alliance}

    from bio_lab.models import AllianceJoinRequest

    req, created = AllianceJoinRequest.objects.get_or_create(user=user, alliance=alliance)
    if created:   # the leaders' inbox: approve / reject from there too
        from game import alliance_recruit

        who = user.lab_name or user.first_name or str(user.id)
        for mid in _manager_ids(alliance):
            alliance_recruit.send_mail(mid, "ally_request", f"درخواست عضویت از {who}",
                                       f"«{who}» (قدرت {power:,}) می‌خواد به «{alliance.name}» بپیونده.",
                                       {"request": req.id, "alliance": alliance.id}, dm=False)
    return {
        "joined": False, "alliance": alliance, "already": not created,
        "requester_power": power,
        "notify_ids": list(_manager_ids(alliance)),
    }


def pending_requests(alliance: Alliance) -> list[dict]:
    from bio_lab.models import AllianceJoinRequest

    out = []
    for r in AllianceJoinRequest.objects.filter(alliance=alliance).select_related("user"):
        out.append({"id": r.id, "user": r.user, "power": _active_power(r.user)})
    out.sort(key=lambda x: -x["power"])
    return out


def pending_request_count(alliance: Alliance) -> int:
    from bio_lab.models import AllianceJoinRequest

    return AllianceJoinRequest.objects.filter(alliance=alliance).count()


@transaction.atomic
def approve_request(actor: User, request_id: int) -> dict:
    """Leader/deputy accepts a join request. Re-checks the applicant is still free
    (they may have been accepted elsewhere first) and, on success, deletes ALL their
    other pending requests so they can't be double-accepted."""
    from bio_lab.models import AllianceJoinRequest

    req = (
        AllianceJoinRequest.objects.select_for_update()
        .select_related("user", "alliance")
        .filter(id=request_id)
        .first()
    )
    if req is None:
        raise GameError("این درخواست دیگه معتبر نیست (شاید لغو یا قبول شده).")
    alliance = req.alliance
    if not _is_manager(actor, alliance):
        raise GameError("فقط رهبر یا قائم‌مقام می‌تونه درخواست‌ها رو تأیید کنه.")
    applicant = User.objects.select_for_update().get(id=req.user_id)
    if applicant.alliance_id is not None:
        req.delete()
        raise GameError("این کاربر قبلاً به یه اتحاد دیگه پیوسته — درخواستش پاک شد.")
    _assert_has_room(alliance)

    _join_stamp(applicant, alliance)
    from game import alliance_recruit

    alliance_recruit.close_request_mails(req.id)
    alliance_recruit.send_mail(applicant.id, "ally_result", f"درخواستت به «{alliance.name}» قبول شد",
                               f"حالا عضو اتحاد «{alliance.name}» هستی.", dm=False)   # the bot DMs this itself
    # invalidate every OTHER pending request of this applicant — they've joined here
    others = list(
        AllianceJoinRequest.objects.filter(user=applicant).exclude(id=req.id).select_related("alliance")
    )
    AllianceJoinRequest.objects.filter(user=applicant).delete()
    return {
        "applicant": applicant,
        "alliance": alliance,
        "invalidated": [
            {"manager_ids": list(_manager_ids(o.alliance)),
             "alliance_name": o.alliance.name, "applicant_name": applicant.first_name or str(applicant.id)}
            for o in others
        ],
    }


@transaction.atomic
def reject_request(actor: User, request_id: int) -> dict:
    from bio_lab.models import AllianceJoinRequest

    req = AllianceJoinRequest.objects.select_related("user", "alliance").filter(id=request_id).first()
    if req is None:
        raise GameError("این درخواست دیگه معتبر نیست.")
    if not _is_manager(actor, req.alliance):
        raise GameError("فقط رهبر یا قائم‌مقام می‌تونه درخواست‌ها رو رد کنه.")
    result = {"applicant": req.user, "alliance_name": req.alliance.name}
    from game import alliance_recruit

    alliance_recruit.close_request_mails(req.id)
    alliance_recruit.send_mail(req.user_id, "ally_result", f"درخواستت به «{req.alliance.name}» رد شد",
                               "می‌تونی به یه اتحاد دیگه درخواست بدی.", dm=False)   # the bot DMs this itself
    req.delete()
    return result


def set_join_settings(actor: User, *, auto_accept: bool | None = None, min_power: int | None = None) -> Alliance:
    alliance = actor.alliance
    if not _is_manager(actor, alliance):
        raise GameError("فقط رهبر یا قائم‌مقام می‌تونه تنظیمات اتحاد رو عوض کنه.")
    fields = []
    if auto_accept is not None:
        alliance.auto_accept = bool(auto_accept)
        fields.append("auto_accept")
    if min_power is not None:
        alliance.min_join_power = max(0, int(min_power))
        fields.append("min_join_power")
    if fields:
        alliance.save(update_fields=fields)
    return alliance


@transaction.atomic
def leave_alliance(user: User) -> None:
    alliance = user.alliance
    if alliance is None:
        raise GameError("توی هیچ اتحادی نیستی.")

    was_leader = alliance.leader_id == user.id
    user.alliance = None
    user.is_alliance_deputy = False
    user.save(update_fields=["alliance", "is_alliance_deputy"])

    remaining = list(User.objects.filter(alliance=alliance).exclude(id=user.id))
    if not remaining:
        alliance.delete()
        return
    fields = []
    if was_leader:  # any remaining deputy inherits; else the first remaining member
        heir = next((m for m in remaining if m.is_alliance_deputy), remaining[0])
        alliance.leader = heir
        fields.append("leader")
        if heir.is_alliance_deputy:
            User.objects.filter(id=heir.id).update(is_alliance_deputy=False)
            heir.is_alliance_deputy = False
    if fields:
        alliance.save(update_fields=fields)
    _sync_legacy_deputy(alliance)


def leave_note(user: User) -> str:
    """What leaving will do (HTML; mirrors leave_alliance) for the confirm screens."""
    alliance = Alliance.objects.filter(id=user.alliance_id).first() if user.alliance_id else None
    if alliance is None:
        return "توی هیچ اتحادی نیستی."
    others = User.objects.filter(alliance_id=alliance.id).exclude(id=user.id).count()
    if others == 0:
        return ("تو آخرین عضوی: با خروجت <b>اتحاد و خزانه‌ش "
                f"(<code>{alliance.treasury_gold:,}</code> طلا) برای همیشه حذف می‌شه</b>.")
    if alliance.leader_id == user.id:
        has_dep = _deputies_qs(alliance).exclude(id=user.id).exists()
        heir = "قائم‌مقام" if has_dep else "یکی از اعضا"
        return f"تو رهبری: با خروجت <b>رهبری به {heir} می‌رسه</b> و طلایی که به خزانه دادی برنمی‌گرده."
    return "طلایی که به خزانه واریز کردی برنمی‌گرده."


def _alliance_power(alliance: Alliance) -> int:
    """Sum of each member's strongest usable kaiju (mine workers count; cave does not)."""
    return sum(_member_power(m) for m in alliance.members.all())


def alliance_info(alliance: Alliance) -> dict:
    members = list(alliance.members.all())
    deputies = [m for m in members if m.is_alliance_deputy and m.id != alliance.leader_id]
    deputies.sort(key=lambda m: m.id)
    return {
        "name": alliance.name,
        "leader": alliance.leader,
        "deputy": deputies[0] if deputies else None,  # legacy single-deputy slot
        "deputies": deputies,
        "member_count": len(members),
        "capacity": max_members(alliance),
        "members": members,
        "power": _alliance_power(alliance),
        "treasury_gold": alliance.treasury_gold,
    }


def member_roster(alliance: Alliance) -> list[dict]:
    """Every member with their id and role, leader → deputies → the rest by power."""
    from bio_lab.repository import display_name

    rows = []
    for m in alliance.members.all():
        rows.append({
            "id": m.id,
            "name": display_name(m),
            "lab_name": (m.lab_name or "").strip(),
            "is_leader": m.id == alliance.leader_id,
            "is_deputy": bool(m.is_alliance_deputy) and m.id != alliance.leader_id,
            "power": _member_power(m),
        })
    rows.sort(key=lambda r: (not r["is_leader"], not r["is_deputy"], -r["power"]))
    return rows


def _role_of(alliance: Alliance, user_id: int) -> str:
    if user_id == alliance.leader_id:
        return "leader"
    if User.objects.filter(id=user_id, alliance_id=alliance.id, is_alliance_deputy=True).exists():
        return "deputy"
    return "member"


def has_any_deputy(alliance: Alliance) -> bool:
    return _deputies_qs(alliance).exclude(id=alliance.leader_id).exists()


@transaction.atomic
def kick_member(actor: User, target_id: int) -> dict:
    """Remove a member. The leader can kick anyone but themselves; a deputy can kick
    ordinary members only (not the leader or another deputy)."""
    if actor.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=actor.alliance_id)
    actor_role = _role_of(alliance, actor.id)
    if actor_role == "member":
        raise GameError("فقط رهبر یا قائم‌مقام می‌تونه عضو حذف کنه.")
    if target_id == actor.id:
        raise GameError("نمی‌تونی خودت رو حذف کنی — برای خروج «/alliance_leave» بزن.")
    target = User.objects.filter(id=target_id, alliance_id=alliance.id).first()
    if target is None:
        raise GameError("این بازیکن عضو اتحاد تو نیست.")
    target_role = _role_of(alliance, target_id)
    if target_role == "leader":
        raise GameError("رهبر رو نمی‌شه حذف کرد.")
    if actor_role == "deputy" and target_role == "deputy":
        raise GameError("قائم‌مقام نمی‌تونه قائم‌مقام دیگه رو حذف کنه.")
    target.alliance = None
    target.is_alliance_deputy = False
    target.save(update_fields=["alliance", "is_alliance_deputy"])
    _sync_legacy_deputy(alliance)
    from game import alliance_recruit

    alliance_recruit.send_mail(target.id, "ally_kick", f"از اتحاد «{alliance.name}» حذف شدی",
                               "می‌تونی از بخش اتحاد، یه اتحاد دیگه پیدا کنی.")
    return {"name": _display(target)}


@transaction.atomic
def set_deputy(leader: User, target_id: int) -> dict:
    """Leader-only: promote a member to قائم‌مقام. Multiple deputies are allowed."""
    if leader.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=leader.alliance_id)
    if alliance.leader_id != leader.id:
        raise GameError("فقط رهبر می‌تونه قائم‌مقام تعیین کنه.")
    if target_id == leader.id:
        raise GameError("خودت رهبری، نمی‌تونی قائم‌مقام خودت بشی.")
    target = User.objects.select_for_update().filter(id=target_id, alliance_id=alliance.id).first()
    if target is None:
        raise GameError("این بازیکن عضو اتحاد تو نیست.")
    if target.is_alliance_deputy:
        raise GameError(f"<b>{_display(target)}</b> از قبل قائم‌مقامه.")
    target.is_alliance_deputy = True
    target.save(update_fields=["is_alliance_deputy"])
    _sync_legacy_deputy(alliance)
    return {"name": _display(target)}


@transaction.atomic
def remove_deputy(leader: User, target_id: int | None = None) -> dict:
    """Leader-only: demote one قائم‌مقام (or the legacy single deputy if no id given)."""
    if leader.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=leader.alliance_id)
    if alliance.leader_id != leader.id:
        raise GameError("فقط رهبر می‌تونه قائم‌مقام رو برداره.")
    if target_id is None:
        target = _deputies_qs(alliance).order_by("id").first()
        if target is None:
            raise GameError("الان قائم‌مقامی نداری.")
    else:
        target = User.objects.select_for_update().filter(
            id=target_id, alliance_id=alliance.id, is_alliance_deputy=True,
        ).first()
        if target is None:
            raise GameError("این بازیکن قائم‌مقام اتحاد تو نیست.")
    target.is_alliance_deputy = False
    target.save(update_fields=["is_alliance_deputy"])
    _sync_legacy_deputy(alliance)
    return {"name": _display(target)}


def transfer_preview(leader: User, target_id: int) -> dict:
    """Validate a leadership transfer target and return what the confirm screens show."""
    if leader.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.filter(id=leader.alliance_id).first()
    if alliance is None or alliance.leader_id != leader.id:
        raise GameError("فقط رهبر فعلی می‌تونه رهبری رو منتقل کنه.")
    if target_id == leader.id:
        raise GameError("نمی‌تونی رهبری رو به خودت منتقل کنی.")
    target = User.objects.filter(id=target_id, alliance_id=alliance.id).first()
    if target is None:
        raise GameError("این بازیکن عضو اتحاد تو نیست.")
    lab = (target.lab_name or "").strip()
    if not lab:
        raise GameError("این عضو هنوز اسم آزمایشگاه نداره؛ اول باید اسم آزمایشگاه داشته باشه.")
    return {
        "alliance_name": alliance.name,
        "target_id": target.id,
        "target_name": _display(target),
        "lab_name": lab,
        "was_deputy": bool(target.is_alliance_deputy),
    }


@transaction.atomic
def transfer_leadership(leader: User, target_id: int, confirm_lab_name: str) -> dict:
    """Leader-only: hand leadership to another member after they type that member's lab name."""
    preview = transfer_preview(leader, target_id)
    typed = (confirm_lab_name or "").strip()
    if typed != preview["lab_name"]:
        raise GameError(
            "اسم آزمایشگاه اشتباهه.\n"
            f"برای تأیید باید دقیقاً «<b>{preview['lab_name']}</b>» رو بنویسی."
        )
    alliance = Alliance.objects.select_for_update().get(id=leader.alliance_id)
    if alliance.leader_id != leader.id:
        raise GameError("فقط رهبر فعلی می‌تونه رهبری رو منتقل کنه.")
    target = User.objects.select_for_update().filter(id=target_id, alliance_id=alliance.id).first()
    if target is None:
        raise GameError("این بازیکن عضو اتحاد تو نیست.")
    # new leader drops deputy rank; old leader becomes a regular member
    target.is_alliance_deputy = False
    target.save(update_fields=["is_alliance_deputy"])
    if leader.is_alliance_deputy:
        leader.is_alliance_deputy = False
        leader.save(update_fields=["is_alliance_deputy"])
    alliance.leader = target
    alliance.save(update_fields=["leader"])
    _sync_legacy_deputy(alliance)
    from game import alliance_recruit

    alliance_recruit.send_mail(
        target.id, "ally_leader",
        f"رهبری اتحاد «{alliance.name}» به تو رسید",
        f"<b>{_display(leader)}</b> رهبری رو به تو منتقل کرد. حالا رهبر اتحادی.",
    )
    return {
        "alliance_name": alliance.name,
        "old_leader": _display(leader),
        "new_leader": _display(target),
        "target_id": target.id,
    }


def _display(user: User) -> str:
    from bio_lab.repository import display_name

    return display_name(user)


ALLIANCE_BROWSE_PAGE_SIZE = 8


def list_alliances_page(page: int = 0) -> dict:
    """Returns one page of alliances sorted by power for the browse UI."""
    from django.db.models import Count

    offset = page * ALLIANCE_BROWSE_PAGE_SIZE
    total = Alliance.objects.count()
    raw = list(
        Alliance.objects.annotate(member_count=Count("members"))
        .order_by("-treasury_gold", "id")[offset : offset + ALLIANCE_BROWSE_PAGE_SIZE]
    )
    return {
        "alliances": [
            {
                "alliance": a,
                "power": _alliance_power(a),
                "member_count": a.member_count,
            }
            for a in raw
        ],
        "total": total,
        "page": page,
        "page_size": ALLIANCE_BROWSE_PAGE_SIZE,
        "has_next": offset + ALLIANCE_BROWSE_PAGE_SIZE < total,
        "has_prev": page > 0,
    }


def search_alliances(query: str, limit: int = 8) -> list[dict]:
    """Partial-match alliance search (case-insensitive contains)."""
    matches = list(Alliance.objects.filter(name__icontains=query.strip())[:limit])
    return [
        {
            "alliance": a,
            "power": _alliance_power(a),
            "member_count": a.members.count(),
        }
        for a in matches
    ]


def join_alliance_by_id(user: User, alliance_id: int) -> Alliance:
    if user.alliance_id is not None:
        raise GameError("اول باید از اتحاد فعلیت با /alliance_leave خارج بشی.")
    alliance = Alliance.objects.filter(id=alliance_id).first()
    if alliance is None:
        raise GameError("این اتحاد دیگه وجود نداره.")
    _assert_has_room(alliance)
    _join_stamp(user, alliance)
    return alliance


def top_alliances(limit: int = 10) -> list[dict]:
    """Top alliances by summed active-creature base stats — one SQL annotate, not N+1."""
    from django.db.models import Count, F, IntegerField, Q, Sum, Value
    from django.db.models.functions import Coalesce

    rows = (
        Alliance.objects.annotate(
            member_count=Count("members", distinct=True),
            power=Coalesce(
                Sum(
                    F("members__creatures__base_hp")
                    + F("members__creatures__base_atk")
                    + F("members__creatures__base_def")
                    + F("members__creatures__base_spd"),
                    filter=Q(members__creatures__is_active=True),
                    output_field=IntegerField(),
                ),
                Value(0),
            ),
        )
        .order_by("-power", "id")[:limit]
    )
    return [
        {"alliance": a, "power": int(a.power or 0), "member_count": int(a.member_count or 0)}
        for a in rows
    ]


# End-of-week league reward per MEMBER, by the alliance's power rank (top 10 only).
ALLIANCE_LEAGUE_REWARD_BY_RANK = {
    1: {"diamonds": 60, "coins": 4000},
    2: {"diamonds": 45, "coins": 3000},
    3: {"diamonds": 35, "coins": 2200},
    4: {"diamonds": 22, "coins": 1500},
    5: {"diamonds": 22, "coins": 1500},
    6: {"diamonds": 15, "coins": 1000},
    7: {"diamonds": 10, "coins": 700},
    8: {"diamonds": 10, "coins": 700},
    9: {"diamonds": 8, "coins": 500},
    10: {"diamonds": 8, "coins": 500},
}


def award_alliance_league() -> list[tuple[int, str]]:
    """Grant the weekly alliance-league reward to every member of the top-10 alliances
    (by power), scaled by the alliance's rank. Returns (user_id, text) DMs to send.
    Called once per week from the season close, which is already idempotent."""
    from game.battlepass import _grant

    out: list[tuple[int, str]] = []
    for rank, entry in enumerate(top_alliances(limit=10), start=1):
        reward = ALLIANCE_LEAGUE_REWARD_BY_RANK.get(rank)
        if not reward:
            continue
        alliance = entry["alliance"]
        for member in alliance.members.all():
            _grant(member, reward)
            if member.notifications_on:
                out.append((
                    member.id,
                    f"🏰 <b>جایزه‌ی لیگ اتحادها!</b>\nاتحاد <b>{alliance.name}</b> این هفته رتبه‌ی "
                    f"<b>{rank}</b> شد.\n🎁 گرفتی: {reward['diamonds']} 💎 + {reward['coins']} 🪙",
                ))
    return out


def alliance_daily_avg(a: Alliance) -> float:
    """The alliance's average treasury over the current day's samples (00:00–24:00).
    Falls back to the live treasury when there are no samples yet (fresh day / brand-new
    alliance) so the board is never blank."""
    if a.treasury_avg_count > 0:
        return a.treasury_avg_sum / a.treasury_avg_count
    return float(a.treasury_gold)


def sample_treasury_averages() -> None:
    """Add every alliance's current treasury to today's running average. Called every
    few minutes from notify_job; resets the accumulator when the day rolls over, so the
    ranking is the mean treasury across the day rather than a single snapshot."""
    from game.daily import today_str

    today = today_str()
    for a in Alliance.objects.all():
        if a.treasury_avg_day != today:
            a.treasury_avg_sum = 0.0
            a.treasury_avg_count = 0
            a.treasury_avg_day = today
        a.treasury_avg_sum += a.treasury_gold
        a.treasury_avg_count += 1
        a.save(update_fields=["treasury_avg_sum", "treasury_avg_count", "treasury_avg_day"])


def top_alliances_by_treasury(limit: int = 10) -> list[dict]:
    """Alliances ranked by their DAILY-AVERAGE treasury (richest first) — the basis for
    the daily treasury reward and the «رتبه‌بندی خزانه» board. `treasury` in each row is
    that rounded daily average."""
    ranked = sorted(
        (
            {"alliance": a, "treasury": round(alliance_daily_avg(a)),
             "member_count": a.members.count(), "power": _alliance_power(a)}
            for a in Alliance.objects.all()
        ),
        key=lambda r: r["treasury"],
        reverse=True,
    )
    return ranked[:limit]


# Daily gold deposited straight into the treasury of the richest alliances (by treasury).
DAILY_TREASURY_REWARD_BY_RANK = {1: 1_000_000, 2: 500_000, 3: 300_000}


def award_daily_treasury_top3() -> list[tuple[int, str]]:
    """Deposit the daily gold bonus into the treasury of the top-3 alliances (by
    treasury) and DM their members. Called once per day from the day-guarded settle."""
    from django.db.models import F

    out: list[tuple[int, str]] = []
    for rank, entry in enumerate(top_alliances_by_treasury(limit=3), start=1):
        amount = DAILY_TREASURY_REWARD_BY_RANK.get(rank)
        if not amount:
            continue
        alliance = entry["alliance"]
        Alliance.objects.filter(id=alliance.id).update(treasury_gold=F("treasury_gold") + amount)
        for member in alliance.members.all():
            if member.notifications_on:
                out.append((
                    member.id,
                    f"🏦 <b>پاداش روزانه‌ی خزانه!</b>\nاتحاد <b>{alliance.name}</b> امروز رتبه‌ی "
                    f"<b>{rank}</b> خزانه شد و <b>{amount:,}</b> 🪙 به خزانه‌ش واریز شد.",
                ))
    return out


@transaction.atomic
def deposit_treasury(user: User, amount: int) -> Alliance:
    if amount <= 0:
        raise GameError("مقدار باید بیشتر از صفر باشه.")
    lock_row(user)
    if user.alliance_id is None:
        raise GameError("اول باید عضو یه اتحاد باشی.")
    if user.coins < amount:
        raise GameError("طلا کافی نداری.")

    # locked: a deposit racing a heist / perk purchase used to overwrite the treasury
    alliance = Alliance.objects.select_for_update().get(id=user.alliance_id)
    user.coins -= amount
    alliance.treasury_gold += amount
    user.save(update_fields=["coins"])
    alliance.save(update_fields=["treasury_gold"])
    from bio_lab.models import AllianceTreasuryDeposit
    from game.daily import today_str

    AllianceTreasuryDeposit.objects.create(
        alliance=alliance, user=user, amount=amount, day=today_str(),
    )
    return alliance


def treasury_deposits_for_day(alliance: Alliance, day: str | None = None) -> dict:
    """Per-member deposit totals for one Tehran calendar day + day navigation helpers."""
    import datetime

    from django.db.models import Sum
    from django.utils import timezone

    from bio_lab.models import AllianceTreasuryDeposit
    from game.daily import today_str

    day = day or today_str()
    rows = (
        AllianceTreasuryDeposit.objects.filter(alliance=alliance, day=day)
        .values("user_id")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    )
    users = {
        u.id: u
        for u in User.objects.filter(id__in=[r["user_id"] for r in rows if r["user_id"]])
    }
    members = []
    grand = 0
    for r in rows:
        total = int(r["total"] or 0)
        grand += total
        members.append({"user": users.get(r["user_id"]), "amount": total})
    # neighbouring days that have at least one deposit (for calendar prev/next)
    days = list(
        AllianceTreasuryDeposit.objects.filter(alliance=alliance)
        .values_list("day", flat=True).distinct().order_by("day")
    )
    prev_day = next_day = None
    if day in days:
        i = days.index(day)
        prev_day = days[i - 1] if i > 0 else None
        next_day = days[i + 1] if i + 1 < len(days) else None
    else:
        earlier = [d for d in days if d < day]
        later = [d for d in days if d > day]
        prev_day = earlier[-1] if earlier else None
        next_day = later[0] if later else None
    # always allow stepping one calendar day from today even with no rows
    today = today_str()
    if day == today and prev_day is None:
        yday = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()
        prev_day = yday
    return {
        "day": day,
        "today": today,
        "total": grand,
        "members": members,
        "prev_day": prev_day,
        "next_day": next_day if day < today else None,
    }


@transaction.atomic
def heist(attacker: User, attacker_creature: Creature, defender_alliance: Alliance) -> dict:
    """Attacks another alliance's treasury with `attacker_creature`. If the defending
    alliance has an active guardian creature among its (other) members, resolves a duel
    against its strongest one; the attacker only steals gold on a win. If nobody's
    defending, the heist auto-succeeds. Daily-attempt capping is enforced by the caller
    via game.daily's ENERGY_CAPS["heist"], mirroring how raid/guardian actions are capped."""
    if attacker.alliance_id is None:
        raise GameError("اول باید عضو یه اتحاد باشی.")
    if attacker.alliance_id == defender_alliance.id:
        raise GameError("نمی‌تونی به خزانه‌ی اتحاد خودت شبیخون بزنی!")

    defender_alliance = Alliance.objects.select_for_update().get(id=defender_alliance.id)
    if defender_alliance.treasury_gold <= 0:
        raise GameError(f"خزانه‌ی اتحاد {defender_alliance.name} خالیه، غارتی درکار نیست.")

    if defender_alliance.last_heisted_at is not None:
        elapsed = timezone.now() - defender_alliance.last_heisted_at
        cooldown = datetime.timedelta(hours=constants.HEIST_COOLDOWN_HOURS)
        if elapsed < cooldown:
            remaining = cooldown - elapsed
            hours, remainder = divmod(int(remaining.total_seconds()), 3600)
            minutes = remainder // 60
            raise GameError(f"این اتحاد به‌تازگی غارت شده، {hours} ساعت و {minutes} دقیقه دیگه صبر کن.")

    defender_creatures = list(
        Creature.objects.filter(owner__alliance=defender_alliance, is_active=True)
    )

    defender_alliance.last_heisted_at = timezone.now()
    # the دژ building softens every successful heist against this alliance
    defense = heist_defense_multiplier(defender_alliance)

    def _transfer_loot(amount: int) -> int:
        amt = min(defender_alliance.treasury_gold, max(1, amount))
        defender_alliance.treasury_gold -= amt
        defender_alliance.save(update_fields=["treasury_gold", "last_heisted_at"])

        # The WHOLE loot goes to the raider's alliance treasury — treasury to treasury.
        # It used to be credited in full to the treasury AND to the raider's own coins,
        # so every heist minted gold out of nothing.
        if attacker.alliance_id:
            attacker_alliance = Alliance.objects.select_for_update().get(id=attacker.alliance_id)
            attacker_alliance.treasury_gold += amt
            attacker_alliance.save(update_fields=["treasury_gold"])
        return amt

    if not defender_creatures:
        raw_stolen = round(defender_alliance.treasury_gold * constants.HEIST_STEAL_PERCENT * defense)
        stolen = _transfer_loot(raw_stolen)
        return {
            "success": True,
            "stolen": stolen,
            "defender_creature": None,
            "log_text": f"هیچ نگهبانی از خزانه‌ی {defender_alliance.name} دفاع نکرد!",
        }

    defender_creature = max(
        defender_creatures, key=lambda c: c.base_hp + c.base_atk + c.base_def + c.base_spd
    )
    winner_creature, log_text = resolve_duel(attacker_creature, defender_creature)
    success = winner_creature.id == attacker_creature.id

    stolen = 0
    if success:
        raw_stolen = round(defender_alliance.treasury_gold * constants.HEIST_STEAL_PERCENT * defense)
        stolen = _transfer_loot(raw_stolen)
    else:
        defender_alliance.save(update_fields=["last_heisted_at"])

    return {
        "success": success,
        "stolen": stolen,
        "defender_creature": defender_creature,
        "log_text": log_text,
    }


# ── Alliance buildings + weekly war (game/alliance depth) ─────────────────────
XP_PERK_PER_LEVEL = 0.03      # آکادمی: +3% lab XP per level, all members
PASS_PERK_PER_LEVEL = 0.05    # معبد: +5% Battle Pass points per level, all members
FORTRESS_PER_LEVEL = 0.06     # دژ: -6% gold stolen per heist, per level (cap enforced by max level)
BARRACKS_PER_LEVEL = 0.08     # پادگان: +8% war power per level, all members
VAULT_INCOME_PER_LEVEL = 200  # خزانه: +200 treasury gold/day per level
CAPACITY_PER_LEVEL = 5        # تالار: +5 member slots per level
PERK_MAX_LEVEL = 5
HALL_MAX_LEVEL = 4
WAR_WINNER_TREASURY_BONUS = 5000  # gold added to the top alliance's treasury each week
# «active» = earned this many weekly-war points for the alliance during the week (≈10 hunt wins);
# rallying in a one-day war counts as active on its own
WAR_ACTIVE_MIN_POINTS = 100

# Member capacity: starts at 10 and تالار adds CAPACITY_PER_LEVEL (5) per level up to 30.
ALLIANCE_BASE_CAPACITY = 10
ALLIANCE_MAX_CAPACITY = 30

# Building upgrade costs from treasury (substantially rebalanced)
HALL_COST = {1: 100_000, 2: 250_000, 3: 600_000, 4: 1_200_000}
OTHER_PERK_COST = {1: 30_000, 2: 75_000, 3: 150_000, 4: 300_000, 5: 500_000}


def max_level_for(key: str) -> int:
    return HALL_MAX_LEVEL if key == "hall" else PERK_MAX_LEVEL


def max_members(alliance: Alliance) -> int:
    """Current member ceiling: 10 base + 5 per تالار level, capped at 30."""
    level = min(alliance.hall_level, HALL_MAX_LEVEL)
    return min(ALLIANCE_MAX_CAPACITY, ALLIANCE_BASE_CAPACITY + level * CAPACITY_PER_LEVEL)


def _assert_has_room(alliance: Alliance) -> None:
    cur_max = max_members(alliance)
    if alliance.members.count() >= cur_max:
        if cur_max >= ALLIANCE_MAX_CAPACITY:
            raise GameError("این اتحاد پره (سقف حداکثر ۳۰ عضو تکمیل شده).")
        raise GameError(
            f"این اتحاد پره ({cur_max} عضو). رهبرش باید «تالار اتحاد» رو ارتقا بده تا ظرفیت بیشتر شه."
        )

# Treasury-funded, alliance-wide upgradeable buildings. All share the buy_perk()
# machinery; each maps to one integer level field on Alliance. `unit` describes
# how the effect reads in the panel.
PERKS = {
    # effect_label is what bare "+N٪" is about — without it the buildings table
    # just shows percentages and nobody knows what they do.
    "xp": {"emoji": "🎓", "title": "آکادمی", "field": "xp_perk_level", "per_level": XP_PERK_PER_LEVEL,
           "desc": "بونوس XP آزمایشگاه برای همه‌ی اعضا", "unit": "pct",
           "effect_label": "XP آزمایشگاه"},
    "pass": {"emoji": "⛩", "title": "معبد", "field": "pass_perk_level", "per_level": PASS_PERK_PER_LEVEL,
             "desc": "بونوس امتیاز پاس ماهانه برای همه", "unit": "pct",
             "effect_label": "امتیاز پاس"},
    "fortress": {"emoji": "🏯", "title": "دژ", "field": "fortress_level", "per_level": FORTRESS_PER_LEVEL,
                 "desc": "کاهش طلای دزدیده‌شده در شبیخون", "unit": "pct",
                 "effect_label": "غارت شبیخون", "effect_sign": "−"},
    "barracks": {"emoji": "🪖", "title": "پادگان", "field": "barracks_level", "per_level": BARRACKS_PER_LEVEL,
                 "desc": "افزایش قدرت اتحاد در جنگ یک‌روزه", "unit": "pct",
                 "effect_label": "قدرت جنگ"},
    "vault": {"emoji": "🏦", "title": "خزانه", "field": "vault_level", "per_level": VAULT_INCOME_PER_LEVEL,
              "desc": "درآمد روزانه‌ی طلا به خزانه", "unit": "gold"},
    "hall": {"emoji": "🏰", "title": "تالار اتحاد", "field": "hall_level", "per_level": CAPACITY_PER_LEVEL,
             "desc": "افزایش ظرفیت اعضای اتحاد (پایه ۱۰، سقف ۳۰)", "unit": "capacity"},
}
# order shown in the panel — تالار (capacity) first, it's the headline upgrade
BUILDING_ORDER = ["hall", "xp", "pass", "fortress", "barracks", "vault"]


def perk_cost(perk_key: str, level: int) -> int:
    """Treasury gold to buy the NEXT level (level = current level, 0-based)."""
    next_lvl = level + 1
    if perk_key == "hall":
        return HALL_COST.get(next_lvl, HALL_COST[max(HALL_COST)])
    return OTHER_PERK_COST.get(next_lvl, OTHER_PERK_COST[max(OTHER_PERK_COST)])


def heist_defense_multiplier(alliance: Alliance) -> float:
    """Fraction of a heist's stolen gold the defending alliance actually loses.
    Each دژ level cuts the loss by FORTRESS_PER_LEVEL (floored at a small amount)."""
    reduction = min(0.9, alliance.fortress_level * FORTRESS_PER_LEVEL)
    return 1.0 - reduction


def barracks_multiplier(alliance: Alliance) -> float:
    """War-power multiplier from the پادگان building."""
    return 1.0 + alliance.barracks_level * BARRACKS_PER_LEVEL


def vault_daily_income(alliance: Alliance) -> int:
    return alliance.vault_level * VAULT_INCOME_PER_LEVEL


def _war_week() -> str:
    return timezone.localtime(timezone.now()).strftime("%G-W%V")


def xp_perk_multiplier(user: User) -> float:
    if not user.alliance_id:
        return 1.0
    lvl = Alliance.objects.filter(id=user.alliance_id).values_list("xp_perk_level", flat=True).first() or 0
    return 1.0 + lvl * XP_PERK_PER_LEVEL


def pass_perk_multiplier(user: User) -> float:
    if not user.alliance_id:
        return 1.0
    lvl = Alliance.objects.filter(id=user.alliance_id).values_list("pass_perk_level", flat=True).first() or 0
    return 1.0 + lvl * PASS_PERK_PER_LEVEL


@transaction.atomic
def buy_perk(user: User, perk_key: str) -> dict:
    """Leader-only: spend treasury gold to raise an alliance perk by one level."""
    if perk_key not in PERKS:
        raise GameError("این پرک وجود نداره.")
    if user.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=user.alliance_id)
    _assert_manager(user, alliance, "ارتقای ساختمون/پرک اتحاد")
    field = PERKS[perk_key]["field"]
    level = getattr(alliance, field)
    max_lvl = max_level_for(perk_key)
    if level >= max_lvl:
        raise GameError("این ساختمون به بالاترین سطح رسیده.")
    cost = perk_cost(perk_key, level)
    if alliance.treasury_gold < cost:
        raise GameError(f"خزانه‌ی اتحاد کافی نیست! این ارتقا {cost:,} طلا از خزانه می‌خواد.")
    alliance.treasury_gold -= cost
    setattr(alliance, field, level + 1)
    alliance.save(update_fields=["treasury_gold", field])
    return {"perk": perk_key, "level": level + 1, "cost": cost, "treasury": alliance.treasury_gold}


def add_war_points(user: User, points: int) -> None:
    """Credit a member's activity as war points for their alliance's current week."""
    if not user.alliance_id or points <= 0:
        return
    week = _war_week()
    alliance = Alliance.objects.filter(id=user.alliance_id).first()
    if alliance is None:
        return
    if alliance.war_week != week:
        alliance.war_points = 0
        alliance.war_week = week
    alliance.war_points += int(points)
    alliance.save(update_fields=["war_points", "war_week"])
    _note_member_points(user.id, alliance.id, week, points)


def _note_member_points(user_id: int, alliance_id: int, week: str, points: int) -> None:
    """Remember this member's share of the week's war points (who counts as «active»)."""
    from bio_lab.models import AllianceWarMember

    row, _ = AllianceWarMember.objects.get_or_create(week=week, user_id=user_id, alliance_id=alliance_id)
    AllianceWarMember.objects.filter(pk=row.pk).update(points=F("points") + int(points))


def active_member_ids(alliance_id: int, week: str) -> list[int]:
    """Members still in the alliance who were active for it during `week`."""
    from bio_lab.models import AllianceWarMember

    ids = AllianceWarMember.objects.filter(
        week=week, alliance_id=alliance_id, points__gte=WAR_ACTIVE_MIN_POINTS
    ).values_list("user_id", flat=True)
    return list(User.objects.filter(id__in=list(ids), alliance_id=alliance_id).values_list("id", flat=True))


def war_member_gold(user: User) -> int:
    """What the winning alliance's week pays this member, if active (game/rewards.py, «war»)."""
    from game.rewards import Calc

    return Calc.for_user(user).gold("war")


def war_leaderboard(limit: int = 10) -> list[dict]:
    week = _war_week()
    rows = Alliance.objects.filter(war_week=week, war_points__gt=0).order_by("-war_points")[:limit]
    return [{"name": a.name, "war_points": a.war_points, "id": a.id} for a in rows]


def _building_effect_text(key: str, level: int) -> str:
    """Human-readable current effect of a building at `level`."""
    spec = PERKS[key]
    if spec["unit"] == "pct":
        pct = round(level * spec["per_level"] * 100)
        sign = spec.get("effect_sign", "+")
        label = spec.get("effect_label", "")
        return f"{sign}{pct}٪ {label}".rstrip() if label else f"{sign}{pct}٪"
    if spec["unit"] == "capacity":
        cap = min(ALLIANCE_MAX_CAPACITY, ALLIANCE_BASE_CAPACITY + level * spec["per_level"])
        return f"ظرفیت {cap} نفر"
    return f"{level * spec['per_level']} طلا/روز"


def buildings_info(alliance: Alliance) -> dict:
    """Per-building levels, costs and current effects for the buildings panel."""
    buildings = []
    for key in BUILDING_ORDER:
        spec = PERKS[key]
        level = getattr(alliance, spec["field"])
        max_lvl = max_level_for(key)
        buildings.append({
            "key": key,
            "emoji": spec["emoji"],
            "title": spec["title"],
            "desc": spec["desc"],
            "level": level,
            "max_level": max_lvl,
            "maxed": level >= max_lvl,
            "cost": perk_cost(key, level) if level < max_lvl else 0,
            "effect": _building_effect_text(key, level),
            "next_effect": _building_effect_text(key, level + 1) if level < max_lvl else "تکمیل شده",
        })
    return {
        "buildings": buildings,
        "max_level": PERK_MAX_LEVEL,
        "treasury": alliance.treasury_gold,
        "vault_income": vault_daily_income(alliance),
    }


def perks_info(alliance: Alliance) -> dict:
    return {
        "xp_level": alliance.xp_perk_level,
        "pass_level": alliance.pass_perk_level,
        "xp_cost": perk_cost("xp", alliance.xp_perk_level),
        "pass_cost": perk_cost("pass", alliance.pass_perk_level),
        "max_level": PERK_MAX_LEVEL,
        "treasury": alliance.treasury_gold,
        "war_points": alliance.war_points if alliance.war_week == _war_week() else 0,
    }


VAULT_COLLECT_COOLDOWN_HOURS = 24


@transaction.atomic
def collect_vault(user: User) -> dict:
    """Collect the خزانه building's accrued passive income into the treasury.
    Any member may collect; capped to one payout per 24h across the alliance."""
    if user.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=user.alliance_id)
    income = vault_daily_income(alliance)
    if income <= 0:
        raise GameError("اول باید ساختمون «خزانه» رو بسازی/ارتقا بدی تا درآمد روزانه بده.")
    now = timezone.now()
    if alliance.vault_collected_at is not None:
        elapsed = now - alliance.vault_collected_at
        if elapsed < datetime.timedelta(hours=VAULT_COLLECT_COOLDOWN_HOURS):
            remaining = datetime.timedelta(hours=VAULT_COLLECT_COOLDOWN_HOURS) - elapsed
            hours = int(remaining.total_seconds() // 3600)
            minutes = int((remaining.total_seconds() % 3600) // 60)
            raise GameError(f"درآمد خزانه قبلاً امروز جمع شده. {hours} ساعت و {minutes} دقیقه دیگه صبر کن.")
    alliance.treasury_gold += income
    alliance.vault_collected_at = now
    alliance.save(update_fields=["treasury_gold", "vault_collected_at"])
    return {"income": income, "treasury": alliance.treasury_gold}


def settle_war_if_needed() -> list[tuple[int, str]]:
    """Weekly: once the ISO week rolls over, award the top alliance's treasury a bonus, pay
    each of its ACTIVE members a prize sized to them (war_member_gold) and DM its members, then leave points
    to reset on next award. Returns (user_id, text) DMs. Safe to call often — settles each
    week exactly once (the state row is locked)."""
    from bio_lab.models import AllianceWarState

    current = _war_week()
    if AllianceWarState.objects.filter(id=1, last_settled_week=current).exists():
        return []
    AllianceWarState.objects.get_or_create(id=1)
    with transaction.atomic():
        state = AllianceWarState.objects.select_for_update().get(id=1)
        if state.last_settled_week == current:
            return []
        return _settle_week(state, current)


def _settle_week(state, current: str) -> list[tuple[int, str]]:
    from bio_lab.models import AllianceWarMember
    from game.ledger import record_gain

    out: list[tuple[int, str]] = []
    # the winner is the top alliance of the week that JUST ended — it used to be the top
    # of ANY past week, so a runner-up's points from weeks ago could win a later week
    closing = timezone.localtime(timezone.now() - datetime.timedelta(days=7)).strftime("%G-W%V")
    winner = (
        Alliance.objects.filter(war_week=closing, war_points__gt=0)
        .order_by("-war_points", "id")
        .first()
    )
    # every other alliance's leftover points from past weeks are dropped
    stale = Alliance.objects.exclude(war_week=current).filter(war_points__gt=0)
    if winner is not None:
        stale = stale.exclude(id=winner.id)
    stale.update(war_points=0)
    if winner is not None:
        winner.treasury_gold += WAR_WINNER_TREASURY_BONUS
        winner.war_points = 0
        winner.war_week = current
        winner.save(update_fields=["treasury_gold", "war_points", "war_week"])
        active, paid = set(active_member_ids(winner.id, closing)), {}
        if active:
            for member in User.objects.filter(id__in=active):
                paid[member.id] = war_member_gold(member)
                User.objects.filter(id=member.id).update(coins=F("coins") + paid[member.id])
                record_gain(member, "alliance_war", coins=paid[member.id])
        head = (f"🏰 <b>اتحادت «{winner.name}» جنگ هفتگی رو برد!</b>\n"
                f"خزانه‌ی اتحاد {WAR_WINNER_TREASURY_BONUS:,} طلا جایزه گرفت.")
        for member_id in User.objects.filter(alliance_id=winner.id, notifications_on=True).values_list(
            "id", flat=True
        ):
            if member_id in active:
                line = f"\n\n🎁 <b>جایزه‌ی تو:</b> {paid.get(member_id, 0):,} طلا — چون این هفته عضو فعال بودی!"
            else:
                line = (f"\n\n<i>این هفته عضو فعال نبودی (کمتر از {WAR_ACTIVE_MIN_POINTS} امتیاز جنگ)، "
                        f"برای همین جایزه‌ی طلای اعضای فعال بهت نرسید.</i>")
            out.append((member_id, head + line))
    # only the closing week's rows are needed (for the payout above) — drop older ones
    AllianceWarMember.objects.exclude(week__in=[closing, current]).delete()
    state.last_settled_week = current
    state.save(update_fields=["last_settled_week", "updated_at"])
    return out


# ── One-day alliance war (matchmade, 24h) ─────────────────────────────────────
WAR_DURATION_HOURS = 24
WAR_MATCH_POWER_BAND = 0.5        # opponents within ±50% of our war power are "fair"
WAR_WIN_TREASURY_REWARD = 3000    # winner's treasury bonus
WAR_WIN_WAR_POINTS = 200          # winner also climbs the weekly leaderboard

# Presence is what wins a war. Only a small fraction of an alliance's raw power seeds
# the starting score — the rest MUST be earned by members «rallying». So a strong but
# inactive alliance loses to a weaker, fully-mobilised one, and every member showing
# up genuinely matters. (Before, the full power was auto-seeded and members barely
# needed to participate.)
WAR_SEED_FRACTION = 0.20

# Personal war payouts, handed out when the war settles. Everyone who rallied earns
# the participation reward win-or-lose; the winning side earns a big bonus on top; and
# the single top contributor on the winning side is crowned MVP for premium diamonds.
# Max rewards scale with combat power up to 25,000 gold and 2,000 دی‌ان‌ای at max power (9,822).
MAX_WAR_POWER = 9822.0
WAR_MAX_WIN_COINS = 25000
WAR_MAX_WIN_DNA = 2000
WAR_MAX_BASE_COINS = 8500
WAR_MAX_BASE_DNA = 700
WAR_MVP_BONUS_DIAMONDS = 0  # No extra reward for MVP - normal reward only

# One reward chest for every member who rallied, on top of the gold/دی‌ان‌ای — its tier by the
# result (win magical, draw golden, loss silver). Stored unopened (source "alliance_war") — the
# player opens them from the result message, the war panel or «انبار».
WAR_CHESTS = {"win": ("magical", 1), "draw": ("golden", 1), "lose": ("silver", 1)}


def war_chest_text(tier: str, count: int) -> str:
    from game.arena_chests import ARENA_CHEST_TIERS

    t = ARENA_CHEST_TIERS[tier]
    return f"{count} × {t['emoji']} {t['name']}"


def unopened_war_chests(user: User) -> int:
    from game import reward_chests

    return reward_chests.unopened(user, "alliance_war").count()


def open_war_chests(user: User) -> list[dict]:
    from game import reward_chests

    return reward_chests.open_all(user, "alliance_war")


def _member_power(user: User) -> int:
    """Base combat power of a member's strongest usable kaiju.

    Active-only used to drop anyone whose strong kaiju was in a mine (workers can't be
    the active slot — see game.workers.assert_free), so alliance roster / war seeding
    silently ignored mine workers. Same rule as war_creature_pick: cave = no, mine = yes.
    """
    from bio_lab.models import BreedingJob

    cave_ids: set[int] = set()
    for j in BreedingJob.objects.filter(owner=user):
        cave_ids.update({j.parent_a_id, j.parent_b_id})
    best = 0
    for c in Creature.objects.filter(owner=user).exclude(id__in=cave_ids).only(
        "base_hp", "base_atk", "base_def", "base_spd",
    ):
        p = c.base_hp + c.base_atk + c.base_def + c.base_spd
        if p > best:
            best = p
    return best


def alliance_war_power(alliance: Alliance) -> int:
    """An alliance's fighting strength for war matchmaking and seeding: total member
    power scaled by the پادگان (barracks) building."""
    return round(_alliance_power(alliance) * barracks_multiplier(alliance))


def _either_side_q(alliance_id: int):
    from django.db.models import Q

    return Q(alliance_a_id=alliance_id) | Q(alliance_b_id=alliance_id)


def active_war_for(alliance_id: int):
    """The alliance's current unsettled war (either side), or None."""
    from bio_lab.models import AllianceWar

    return (
        AllianceWar.objects.filter(status=AllianceWar.ACTIVE)
        .filter(_either_side_q(alliance_id))
        .select_related("alliance_a", "alliance_b")
        .first()
    )


def find_war_opponent(alliance: Alliance):
    """Pick a fair opponent alliance: not us, not already at war, closest war power
    within the band (falls back to the overall closest if the band is empty)."""
    from bio_lab.models import AllianceWar

    busy_ids = set(
        AllianceWar.objects.filter(status=AllianceWar.ACTIVE).values_list("alliance_a_id", flat=True)
    ) | set(
        AllianceWar.objects.filter(status=AllianceWar.ACTIVE).values_list("alliance_b_id", flat=True)
    )
    busy_ids.add(alliance.id)

    my_power = alliance_war_power(alliance)
    candidates = list(Alliance.objects.exclude(id__in=busy_ids))
    if not candidates:
        return None
    scored = sorted(candidates, key=lambda a: abs(alliance_war_power(a) - my_power))
    band = max(50, int(my_power * WAR_MATCH_POWER_BAND))
    within = [a for a in scored if abs(alliance_war_power(a) - my_power) <= band]
    return (within or scored)[0]


@transaction.atomic
def start_war(user: User):
    """Leader-only: matchmake and start a 24h war. Returns the AllianceWar."""
    from bio_lab.models import AllianceWar

    if user.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    alliance = Alliance.objects.select_for_update().get(id=user.alliance_id)
    _assert_manager(user, alliance, "شروع جنگ")
    if active_war_for(alliance.id) is not None:
        raise GameError("اتحادت همین الان توی یه جنگه — اول اون تموم بشه.")
    opponent = find_war_opponent(alliance)
    if opponent is None:
        raise GameError("الان هیچ اتحاد آزادی برای جنگ پیدا نشد. بعداً امتحان کن.")

    return AllianceWar.objects.create(
        alliance_a=alliance,
        alliance_b=opponent,
        # only a small head-start is seeded from raw power; members must rally the rest
        score_a=round(alliance_war_power(alliance) * WAR_SEED_FRACTION),
        score_b=round(alliance_war_power(opponent) * WAR_SEED_FRACTION),
        ends_at=timezone.now() + datetime.timedelta(hours=WAR_DURATION_HOURS),
    )


def war_creature_pick(user: User) -> dict:
    """Auto-pick the strongest kaiju usable in a one-day war. A kaiju busy in the CAVE
    (breeding) can't fight, so it's skipped and the next-strongest is chosen; a kaiju in a
    MINE is still usable. Returns {chosen, chosen_power, strongest, strongest_power,
    strongest_in_cave} (creatures may be None if the player has none)."""
    from bio_lab.models import BreedingJob, Creature
    from game import research
    from game.creature import creature_power
    from game.equipment import equipped_items_map

    creatures = list(Creature.objects.filter(owner=user))
    if not creatures:
        return {"chosen": None, "chosen_power": 0, "strongest": None,
                "strongest_power": 0, "strongest_in_cave": False}
    research.attach_research(user, creatures)  # include lab buffs in the power ranking
    # ONE gear query for the whole roster: a gear query per kaiju (13.7k for one player)
    # pinned the bot at 100% CPU on every «شرکت در جنگ» (2026-11-13)
    gear = equipped_items_map(creatures)
    powers = {c.id: creature_power(c, gear.get(c.pk, [])) for c in creatures}
    creatures.sort(key=lambda c: powers[c.id], reverse=True)
    cave_ids: set[int] = set()
    for j in BreedingJob.objects.filter(owner=user):
        cave_ids.update({j.parent_a_id, j.parent_b_id})
    strongest = creatures[0]
    usable = [c for c in creatures if c.id not in cave_ids]
    chosen = usable[0] if usable else None
    return {
        "chosen": chosen, "chosen_power": powers.get(chosen.id, 0) if chosen else 0,
        "strongest": strongest, "strongest_power": powers.get(strongest.id, 0),
        "strongest_in_cave": strongest.id in cave_ids,
    }


def rally_preview(user: User) -> dict:
    """What «شرکت در جنگ» would add, without writing. Same refusals as rally_war, so the
    confirm step can name the kaiju (and warn when the strongest is stuck in the cave)."""
    if user.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    from game.raid import _joined_alliance_today

    if _joined_alliance_today(user):
        raise GameError(
            "چون به‌تازگی به این اتحاد پیوستی، هنوز نمی‌تونی توی جنگ شرکت کنی. از فردا می‌تونی قدرتت رو به جنگ اضافه کنی."
        )
    war = active_war_for(user.alliance_id)
    if war is None:
        raise GameError("اتحادت الان توی هیچ جنگی نیست.")
    if war.ends_at <= timezone.now():
        raise GameError("این جنگ تموم شده، منتظر اعلام نتیجه باش.")
    from bio_lab.models import AllianceWarHit

    if AllianceWarHit.objects.filter(war=war, user=user).exists():
        raise GameError("تو قبلاً توی این جنگ شرکت کردی.")
    pick = war_creature_pick(user)
    if pick["chosen"] is None or pick["chosen_power"] <= 0:
        raise GameError("هیچ کایجوی قابل‌استفاده‌ای نداری (شاید همه توی غارن). اول یه کایجو آزاد کن.")
    from bio_lab.repository import creature_name

    return {
        "name": creature_name(pick["chosen"], mark=False),
        "power": pick["chosen_power"],
        "cave": pick["strongest_in_cave"],
        "strongest_name": creature_name(pick["strongest"], mark=False) if pick["strongest"] else "",
        "strongest_power": pick["strongest_power"],
    }


@transaction.atomic
def rally_war(user: User) -> dict:
    """A member rallies once per war, adding the power of their strongest USABLE kaiju
    (× barracks) to their alliance's war score. A cave-bound (breeding) kaiju is skipped;
    a mining one still counts (see war_creature_pick)."""
    from bio_lab.models import AllianceWarHit

    if user.alliance_id is None:
        raise GameError("عضو هیچ اتحادی نیستی.")
    from game.raid import _joined_alliance_today

    if _joined_alliance_today(user):
        raise GameError(
            "⏳ چون به‌تازگی به این اتحاد پیوستی، هنوز نمی‌تونی توی جنگ شرکت کنی.\n"
            "از فردا می‌تونی قدرتت رو به جنگ اضافه کنی."
        )
    war = active_war_for(user.alliance_id)
    if war is None:
        raise GameError("اتحادت الان توی هیچ جنگی نیست.")
    if war.ends_at <= timezone.now():
        raise GameError("این جنگ تموم شده، منتظر اعلام نتیجه باش.")
    if AllianceWarHit.objects.filter(war=war, user=user).exists():
        raise GameError("تو قبلاً توی این جنگ شرکت کردی.")

    pick = war_creature_pick(user)
    base = pick["chosen_power"]
    if pick["chosen"] is None or base <= 0:
        raise GameError("هیچ کایجوی قابل‌استفاده‌ای نداری (شاید همه توی غارن). اول یه کایجو آزاد کن.")
    my_alliance = Alliance.objects.get(id=user.alliance_id)
    contribution = round(base * barracks_multiplier(my_alliance))

    AllianceWarHit.objects.create(war=war, user=user, power=contribution)
    # fighting in a one-day war makes the member «active» for the weekly war's member prize
    _note_member_points(user.id, user.alliance_id, _war_week(), WAR_ACTIVE_MIN_POINTS)
    if war.alliance_a_id == user.alliance_id:
        type(war).objects.filter(pk=war.pk).update(score_a=F("score_a") + contribution)
        war.refresh_from_db(fields=["score_a", "score_b"])
        my_score, foe_score = war.score_a, war.score_b
    else:
        type(war).objects.filter(pk=war.pk).update(score_b=F("score_b") + contribution)
        war.refresh_from_db(fields=["score_a", "score_b"])
        my_score, foe_score = war.score_b, war.score_a
    return {"contribution": contribution, "my_score": my_score, "foe_score": foe_score,
            "creature_name": pick["chosen"].name, "creature_power": base}


def war_contributors(war, alliance_id: int, limit: int = 5) -> list[dict]:
    """Top members of `alliance_id` who rallied in this war, strongest first — the
    'who's actually fighting' roster shown on the war screen."""
    from bio_lab.models import AllianceWarHit

    hits = (
        AllianceWarHit.objects.filter(war=war, user__alliance_id=alliance_id)
        .select_related("user")
        .order_by("-power")[:limit]
    )
    return [{"name": _display(h.user), "power": h.power, "user_id": h.user_id} for h in hits]


def war_roster(war, alliance_id: int) -> dict:
    """Who fought and who sat out — the full roster of `alliance_id` split in two.

    `war_contributors` only shows the top five (the score board); this answers the other
    question a leader actually asks mid-war: «کی شرکت کرده و کی نکرده». A member is a
    participant iff there is an AllianceWarHit for them in THIS war, so somebody who
    rallied yesterday's war still counts as a non-participant today."""
    from bio_lab.models import AllianceWarHit

    users = list(
        User.objects.filter(alliance_id=alliance_id)
        .select_related("alliance")
        .order_by("-cup", "id")
    )
    hits = {
        h.user_id: h.power
        for h in AllianceWarHit.objects.filter(war=war, user__alliance_id=alliance_id)
    }
    joined = []
    waiting = []
    for u in users:
        row = {"id": u.id, "name": _display(u), "power": hits.get(u.id, 0), "user_id": u.id}
        (joined if u.id in hits else waiting).append(row)
    joined.sort(key=lambda r: -r["power"])
    waiting.sort(key=lambda r: -r["power"])
    return {
        "participants": joined,
        "non_participants": waiting,
        "total": len(users),
        "missing": len(waiting),
    }


def war_view(user: User) -> dict | None:
    """Current war state from `user`'s perspective, or None if not in a war."""
    from bio_lab.models import AllianceWarHit

    if user.alliance_id is None:
        return None
    war = active_war_for(user.alliance_id)
    if war is None:
        return None
    if war.alliance_a_id == user.alliance_id:
        me, foe = war.alliance_a, war.alliance_b
        my_score, foe_score = war.score_a, war.score_b
    else:
        me, foe = war.alliance_b, war.alliance_a
        my_score, foe_score = war.score_b, war.score_a
    remaining = max(0, int((war.ends_at - timezone.now()).total_seconds()))
    my_hit = AllianceWarHit.objects.filter(war=war, user=user).first()
    return {
        "war_id": war.id,
        "my_name": me.name,
        "foe_name": foe.name,
        "my_score": my_score,
        "foe_score": foe_score,
        "remaining_seconds": remaining,
        "ended": war.ends_at <= timezone.now(),
        "already_rallied": my_hit is not None,
        "my_contribution": my_hit.power if my_hit else 0,
        "my_participants": AllianceWarHit.objects.filter(war=war, user__alliance_id=me.id).count(),
        "foe_participants": AllianceWarHit.objects.filter(war=war, user__alliance_id=foe.id).count(),
        "contributors": war_contributors(war, me.id),
        "roster": war_roster(war, me.id),
        "is_leader": me.leader_id == user.id,
    }


def _grant_war_rewards(war, winner) -> dict[int, dict]:
    """Pay out the personal war rewards and return {user_id: {coins, dna, diamonds,
    mvp, participated}} so the DMs can be personalised. Every member who rallied earns
    the participation reward; the winning side earns a bonus on top; and the single
    top contributor on the winning side is the MVP (premium diamonds)."""
    from django.db.models import F

    from bio_lab.models import AllianceWarHit

    personal: dict[int, dict] = {}
    hits = list(
        AllianceWarHit.objects.filter(war=war).select_related("user").order_by("-power")
    )
    mvp_uid = None
    if winner is not None:
        for h in hits:  # hits are power-desc, so the first on the winning side is MVP
            if h.user.alliance_id == winner.id:
                mvp_uid = h.user_id
                break

    from game import reward_chests

    from game import constants, forge_mats

    for h in hits:
        won = winner is not None and h.user.alliance_id == winner.id
        tier, n_chests = WAR_CHESTS["win" if won else "draw" if winner is None else "lose"]
        for _ in range(n_chests):
            reward_chests.give(h.user, tier, "alliance_war", war.id)
        p_ratio = min(1.0, max(0.15, float(h.power) / MAX_WAR_POWER))
        base_coins = round(WAR_MAX_BASE_COINS * p_ratio)
        base_dna = round(WAR_MAX_BASE_DNA * p_ratio)
        win_coins = round((WAR_MAX_WIN_COINS - WAR_MAX_BASE_COINS) * p_ratio) if won else 0
        win_dna = round((WAR_MAX_WIN_DNA - WAR_MAX_BASE_DNA) * p_ratio) if won else 0
        coins = base_coins + win_coins
        dna = base_dna + win_dna
        User.objects.filter(id=h.user_id).update(
            coins=F("coins") + coins,
            dna_fragments=F("dna_fragments") + dna,
        )
        mat_dust = int(constants.EQUIP_MAT_WAR_CHEST_DUST.get(tier, 200)) * n_chests
        if mat_dust:
            forge_mats.add(h.user, metal_dust=mat_dust, source="alliance_war")
        personal[h.user_id] = {
            "coins": coins, "dna": dna, "diamonds": 0,
            "mvp": False, "participated": True, "chests": (tier, n_chests),
            "mat_dust": mat_dust,
        }
    return personal


def settle_due_wars() -> list[tuple]:
    """Settle every active war whose 24h is up: higher score wins the treasury bonus
    and weekly war points; members who rallied earn personal rewards; both sides get
    a personalised result DM. Returns list of (uid, text, marker, is_win)."""
    from django.db.models import F

    from bio_lab.models import AllianceWar

    out: list[tuple] = []
    due = AllianceWar.objects.filter(
        status=AllianceWar.ACTIVE, ends_at__lte=timezone.now()
    ).select_related("alliance_a", "alliance_b")
    for war in due:
        with transaction.atomic():
            war = AllianceWar.objects.select_for_update().get(id=war.id)
            if war.status != AllianceWar.ACTIVE:
                continue
            a, b = war.alliance_a, war.alliance_b
            if war.score_a == war.score_b:
                winner, win_score, lose_score = None, war.score_a, war.score_b
            elif war.score_a > war.score_b:
                winner, win_score, lose_score = a, war.score_a, war.score_b
            else:
                winner, win_score, lose_score = b, war.score_b, war.score_a

            war.status = AllianceWar.SETTLED
            war.winner = winner
            war.save(update_fields=["status", "winner"])

            if winner is not None:
                Alliance.objects.filter(id=winner.id).update(
                    treasury_gold=F("treasury_gold") + WAR_WIN_TREASURY_REWARD
                )
                _bump_war_points(winner.id, WAR_WIN_WAR_POINTS)

            personal = _grant_war_rewards(war, winner)

        try:
            from game import group_growth

            summary = (f"⚔️ <b>نتیجه‌ی جنگ اتحادها</b>\n«{a.name}» <b>{war.score_a}</b> — <b>{war.score_b}</b> «{b.name}»\n"
                       + (f"🏆 برنده: «{winner.name}»" if winner is not None else "🤝 مساوی شد!"))
            for al in (a, b):
                group_growth.post_war_result(al.id, summary)
        except Exception:  # noqa: BLE001 — a group post must never stop the settlement
            pass
        for al in (a, b):
            is_win = (winner is not None and al.id == winner.id)
            if winner is None:
                head = f"⚔️ <b>جنگ اتحادها مساوی شد!</b> ({a.name} {war.score_a} - {war.score_b} {b.name})"
            elif is_win:
                head = (
                    f"🏆 <b>اتحادت «{al.name}» جنگ رو برد!</b>\n"
                    f"امتیاز {win_score} در برابر {lose_score} — "
                    f"خزانه {WAR_WIN_TREASURY_REWARD} طلا و {WAR_WIN_WAR_POINTS} امتیاز جنگ گرفت."
                )
            else:
                head = (
                    f"💀 <b>اتحادت «{al.name}» جنگ رو باخت.</b>\n"
                    f"امتیاز {lose_score} در برابر {win_score}. دفعه‌ی بعد قوی‌تر بیاید!"
                )
            for uid in User.objects.filter(alliance_id=al.id, notifications_on=True).values_list("id", flat=True):
                pers = personal.get(uid)
                if pers:
                    reward_bits = [f"{pers['coins']:,} طلا", f"{pers['dna']:,} دی‌ان‌ای"]
                    if pers["diamonds"]:
                        reward_bits.append(f"{pers['diamonds']} 💎")
                    if pers.get("mat_dust"):
                        reward_bits.append(f"{pers['mat_dust']:,} خاکه")
                    line = "\n\n🎁 <b>پاداش مشارکتت:</b> " + " + ".join(reward_bits)
                    line += (f"\n📦 <b>جعبه‌ی جایزه:</b> {war_chest_text(*pers['chests'])}"
                             "\n<i>با دکمه‌ی زیر بازشون کن (یا بعداً از «انبار»).</i>")
                    if pers["mvp"]:
                        line += "\n👑 <b>تو بهترین جنگجوی این نبرد بودی (MVP)!</b>"
                    out.append((uid, head + line, "war_chests", is_win))
                else:
                    out.append((
                        uid,
                        head + "\n\n<i>تو توی این جنگ شرکت نکردی و پاداشی نگرفتی — "
                        "دفعه‌ی بعد حتماً «شرکت» کن!</i>",
                        "war_settle",
                        False,
                    ))
    return out


def _bump_war_points(alliance_id: int, points: int) -> None:
    """Add weekly war points to an alliance directly (used by the 1-day war winner)."""
    week = _war_week()
    alliance = Alliance.objects.filter(id=alliance_id).first()
    if alliance is None:
        return
    if alliance.war_week != week:
        alliance.war_points = 0
        alliance.war_week = week
    alliance.war_points += int(points)
    alliance.save(update_fields=["war_points", "war_week"])


def collect_war_notifications() -> list[dict]:
    """Scan active 1-day AllianceWars and collect due DM notifications:
    1. War Start: when war begins (notified_start=False) -> notify all members of both alliances.
    2. 6 Hours before end: (rem <= 6h and not notified_6h) -> notify unhit members of both alliances.
    3. 30 Minutes before end: (rem <= 30m and not notified_30m) -> notify unhit members of both alliances.
    """
    from bio_lab.models import AllianceWar, AllianceWarHit, User

    now = timezone.now()
    active_wars = AllianceWar.objects.filter(
        status=AllianceWar.ACTIVE, ends_at__gt=now
    ).select_related("alliance_a", "alliance_b")

    notifications: list[dict] = []

    for war in active_wars:
        rem_sec = (war.ends_at - now).total_seconds()

        # 1. War Start Notification
        if not war.notified_start:
            members_a = User.objects.filter(
                alliance_id=war.alliance_a_id, notifications_on=True, is_banned=False
            ).values_list("id", flat=True)
            members_b = User.objects.filter(
                alliance_id=war.alliance_b_id, notifications_on=True, is_banned=False
            ).values_list("id", flat=True)

            txt_a = (
                f"🔥 <b>جنگ یک‌روزه‌ی اتحاد آغاز شد!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚔️ اتحاد شما <b>{war.alliance_a.name}</b> در برابر <b>{war.alliance_b.name}</b> وارد جنگ شد!\n\n"
                f"⏱ شما ۲۴ ساعت فرصت دارید تا با ثبت قدرت کایجوی خود، امتیاز اتحاد را بالا ببرید و پاداش‌های ارزشمند جنگ را دریافت کنید.\n\n"
                f"<i>همین الان با دکمه زیر قدرت خود را به جنگ اضافه کنید!</i>"
            )
            for uid in members_a:
                notifications.append({"user_id": uid, "text": txt_a, "kind": "war_start", "war_id": war.id})

            txt_b = (
                f"🔥 <b>جنگ یک‌روزه‌ی اتحاد آغاز شد!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚔️ اتحاد شما <b>{war.alliance_b.name}</b> در برابر <b>{war.alliance_a.name}</b> وارد جنگ شد!\n\n"
                f"⏱ شما ۲۴ ساعت فرصت دارید تا با ثبت قدرت کایجوی خود، امتیاز اتحاد را بالا ببرید و پاداش‌های ارزشمند جنگ را دریافت کنید.\n\n"
                f"<i>همین الان با دکمه زیر قدرت خود را به جنگ اضافه کنید!</i>"
            )
            for uid in members_b:
                notifications.append({"user_id": uid, "text": txt_b, "kind": "war_start", "war_id": war.id})

            war.notified_start = True
            war.save(update_fields=["notified_start"])

        # 2. 6 Hours Remaining Notification (only for those who haven't rallied)
        if rem_sec <= 6 * 3600 and rem_sec > 30 * 60 and not war.notified_6h:
            hit_uids = set(AllianceWarHit.objects.filter(war=war).values_list("user_id", flat=True))
            members_a = User.objects.filter(
                alliance_id=war.alliance_a_id, notifications_on=True, is_banned=False
            ).exclude(id__in=hit_uids).values_list("id", flat=True)
            members_b = User.objects.filter(
                alliance_id=war.alliance_b_id, notifications_on=True, is_banned=False
            ).exclude(id__in=hit_uids).values_list("id", flat=True)

            txt_a = (
                f"⏳ <b>فقط ۶ ساعت تا پایان جنگ یک‌روزه باقی مانده!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚔️ نبرد حساس <b>{war.alliance_a.name}</b> در برابر <b>{war.alliance_b.name}</b>!\n\n"
                f"⚠️ شما هنوز در این جنگ شرکت نکرده‌اید و قدرت کایجوی شما ثبت نشده است!\n\n"
                f"<i>همین حالا با یک کلیک قدرت خود را ثبت کنید تا امتیاز اتحاد افزایش یابد.</i>"
            )
            for uid in members_a:
                notifications.append({"user_id": uid, "text": txt_a, "kind": "war_6h", "war_id": war.id})

            txt_b = (
                f"⏳ <b>فقط ۶ ساعت تا پایان جنگ یک‌روزه باقی مانده!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚔️ نبرد حساس <b>{war.alliance_b.name}</b> در برابر <b>{war.alliance_a.name}</b>!\n\n"
                f"⚠️ شما هنوز در این جنگ شرکت نکرده‌اید و قدرت کایجوی شما ثبت نشده است!\n\n"
                f"<i>همین حالا با یک کلیک قدرت خود را ثبت کنید تا امتیاز اتحاد افزایش یابد.</i>"
            )
            for uid in members_b:
                notifications.append({"user_id": uid, "text": txt_b, "kind": "war_6h", "war_id": war.id})

            war.notified_6h = True
            war.save(update_fields=["notified_6h"])

        # 3. 30 Minutes Remaining Notification (only for those who haven't rallied)
        if rem_sec <= 30 * 60 and rem_sec > 0 and not war.notified_30m:
            hit_uids = set(AllianceWarHit.objects.filter(war=war).values_list("user_id", flat=True))
            members_a = User.objects.filter(
                alliance_id=war.alliance_a_id, notifications_on=True, is_banned=False
            ).exclude(id__in=hit_uids).values_list("id", flat=True)
            members_b = User.objects.filter(
                alliance_id=war.alliance_b_id, notifications_on=True, is_banned=False
            ).exclude(id__in=hit_uids).values_list("id", flat=True)

            txt_a = (
                f"🚨 <b>فقط ۳۰ دقیقه تا پایان جنگ یک‌روزه!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚔️ آخرین دقایق نبرد <b>{war.alliance_a.name}</b> در برابر <b>{war.alliance_b.name}</b>!\n\n"
                f"⚠️ هنوز قدرت کایجوی خود را ثبت نکرده‌اید! همین حالا شرکت کنید تا سهم پاداش و شانس برد اتحاد از دست نرود."
            )
            for uid in members_a:
                notifications.append({"user_id": uid, "text": txt_a, "kind": "war_30m", "war_id": war.id})

            txt_b = (
                f"🚨 <b>فقط ۳۰ دقیقه تا پایان جنگ یک‌روزه!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⚔️ آخرین دقایق نبرد <b>{war.alliance_b.name}</b> در برابر <b>{war.alliance_a.name}</b>!\n\n"
                f"⚠️ هنوز قدرت کایجوی خود را ثبت نکرده‌اید! همین حالا شرکت کنید تا سهم پاداش و شانس برد اتحاد از دست نرود."
            )
            for uid in members_b:
                notifications.append({"user_id": uid, "text": txt_b, "kind": "war_30m", "war_id": war.id})

            war.notified_30m = True
            war.save(update_fields=["notified_30m"])

    return notifications


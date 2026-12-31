from django.db import IntegrityError, transaction
import html

from bio_lab.models import Creature, Group, GroupMembership, User


def normalize_username(raw) -> str | None:
    """Telegram @handle without ``@``; empty / missing → None (clears a stale DB value)."""
    if raw is None:
        return None
    s = str(raw).strip().lstrip("@")
    return s or None


def normalize_first_name(raw) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip()
    return s or None


def sync_user_profile(user: User, *, username=None, first_name=None) -> User:
    """Write Telegram profile fields onto ``user`` when they differ (in-place + save).

    Call this whenever we see a live Telegram identity (bot update or Mini App
    initData). Numeric Telegram ids never change; usernames and first names do —
    without this, gift / اتک /admin lookup by @handle keep hitting the old name.
    """
    new_u = normalize_username(username)
    new_f = normalize_first_name(first_name)
    fields: list[str] = []
    # Store whatever Telegram sent (including clearing a removed @handle → None).
    if user.username != new_u:
        user.username = new_u
        fields.append("username")
    if user.first_name != new_f:
        user.first_name = new_f
        fields.append("first_name")
    if fields:
        user.save(update_fields=fields)
    return user


def get_or_create_user(tg_user) -> tuple[User, bool]:
    username = normalize_username(getattr(tg_user, "username", None))
    first_name = normalize_first_name(getattr(tg_user, "first_name", None))
    from game.origin import first_seen

    user, created = User.objects.get_or_create(
        id=tg_user.id,
        defaults={
            "came_from": first_seen(tg_user.id),
            "username": username,
            "first_name": first_name,
            "newbie_eligible": True,  # «تقویم تازه‌وارد» for every new player (game/newbie.py)
        },
    )
    if not created:
        sync_user_profile(user, username=username, first_name=first_name)
    return user, created


def display_name(user: User) -> str:
    """Escaped for direct interpolation into parse_mode="HTML" messages — usernames
    and first names are user-controlled and may contain '<', '&', etc."""
    from game.subscription import subscription_badge

    badge = subscription_badge(user)
    if user.username:
        base = f"@{html.escape(user.username)}"
    elif user.first_name:
        base = html.escape(user.first_name)
    else:
        base = f"بازیکن {user.id}"
    return f"{base}{badge}"


def mention(user: User) -> str:
    """A clickable Telegram mention of the player (tg://user link). The visible label is
    the LAB NAME — the owner wants players named by their lab everywhere in groups, never
    by @username — and tapping it still opens the person's profile."""
    return lab_mention(user)


def lab_plain(user: User | None) -> str:
    """The lab's name as PLAIN text (no HTML, no link) — for alerts and button labels."""
    if user is None:
        return "—"
    return user.lab_name or f"آزمایشگاه {user.id}"


def lab_display(user: User) -> str:
    """The lab's name, escaped for parse_mode="HTML" message bodies.

    Lab names are typed by the player at their first /start, so they're exactly
    as untrusted as usernames — a lab called ``<b>`` or ``a & b`` would break
    (or inject into) every leaderboard it appears on. Every screen that shows a
    lab goes through here for the same reason display_name() exists.

    Falls back to a stable placeholder rather than the player's @username: these
    are game-facing lists where the lab is the identity, not the person."""
    from game.subscription import subscription_badge

    from game.shadow import badge_mark

    badge = subscription_badge(user) + badge_mark(user)
    if user.lab_name:
        base = html.escape(user.lab_name)
    else:
        base = f"آزمایشگاه {user.id}"
    return f"{base}{badge}"


def lab_titled(user: User) -> str:
    """«آزمایشگاه X» for headings — without doubling the word when the player's lab name
    already starts with it («آزمایشگاه آزمایشگاه معین» on the profile, 2026-11-12)."""
    name = (user.lab_name or "").strip()
    if not name or name.startswith(("آزمایشگاه", "ازمایشگاه", "لابراتوار")) or name.lower().startswith("lab"):
        return lab_display(user)
    return f"آزمایشگاه {lab_display(user)}"


def lab_mention(user: User) -> str:
    """lab_display() as a clickable Telegram mention (tg://user link): the visible label is
    the lab's name, tapping it opens the player's profile. For group cards, where the lab
    is the game identity but people still want to reach the person behind it."""
    from game.shadow import badge_mark
    from game.subscription import subscription_badge

    base = html.escape(user.lab_name) if user.lab_name else f"آزمایشگاه {user.id}"
    return f'<a href="tg://user?id={user.id}">{base}</a>{subscription_badge(user)}{badge_mark(user)}'


def get_or_create_group(chat) -> Group:
    title = (getattr(chat, "title", None) or "")[:128] or None
    group, created = Group.objects.get_or_create(id=chat.id, defaults={"title": title})
    if not created and title and group.title != title:   # the group was renamed since we saved it
        group.title = title
        Group.objects.filter(id=group.id).update(title=title)
    return group


def creature_name(creature: Creature, mark: bool = True) -> str:
    """A creature's display name: the player's chosen nickname (نام) if set, else its
    species/breed (نژاد). Custom names are validated in game/naming.py to contain no
    HTML metacharacters, so this is safe to interpolate into parse_mode="HTML" bodies
    exactly like the trusted species name it replaces. A «فرم سیاه» creature carries the
    🌑 mark (`mark=False` for the Mini App, which has no emoji)."""
    nick = (getattr(creature, "custom_name", "") or "").strip()
    name = nick or creature.name
    return f"{name} 🌑" if mark and getattr(creature, "shadow_level", 0) else name


def creature_has_nickname(creature: Creature) -> bool:
    """True when the player has given this creature a custom name distinct from its
    breed — the cue to also show a «نژاد: …» line beneath the name on cards."""
    nick = (getattr(creature, "custom_name", "") or "").strip()
    return bool(nick) and nick != creature.name


def get_active_creature(user: User) -> Creature | None:
    return Creature.objects.filter(owner=user, is_active=True).first()


def team_choices(user: User, limit: int = 3) -> list[Creature]:
    """The creatures a player can pick to fight with — their configured Team (up to 3),
    or, if they haven't set one, their strongest few. The active creature may be among
    them, which is fine. Used by the «انتخاب موجود دیگر از تیم» swap on attack screens."""
    from bio_lab.models import Team

    team = Team.objects.filter(owner=user).select_related("slot1", "slot2", "slot3").first()
    if team is not None:
        picked = [c for c in team.creatures() if c is not None]  # .creatures() is a method
        if picked:
            return picked[:limit]
    # no team set → the strongest few by base-stat sum (cheap proxy; the caller shows
    # the exact power on each button)
    from django.db.models import F

    # sorted in the DB: one player has 13.7k kaiju, loading them all for 3 was wasteful
    return list(Creature.objects.filter(owner=user)
                .annotate(_base=F("base_hp") + F("base_atk") + F("base_def") + F("base_spd"))
                .order_by("-_base", "id")[:limit])


def touch_membership(group: Group, user: User) -> None:
    """Records that `user` has been active in `group`, so group-scoped features
    (leaderboard, guardian) know who to consider. Writing in the group also means
    they're back, so a recorded «left» is cleared."""
    try:
        m, _ = GroupMembership.objects.get_or_create(group=group, user=user)
    except IntegrityError:
        m = GroupMembership.objects.get(group=group, user=user)
    if m.left_at is not None:
        m.left_at = None
        m.save(update_fields=["left_at"])


def group_member_creatures(group: Group) -> list[Creature]:
    # a member known to have LEFT is not «in this group» any more (game/group_presence.py)
    member_ids = GroupMembership.objects.filter(group=group, left_at__isnull=True).values_list("user_id", flat=True)
    # select_related("owner") so leaderboards can mention the account without a lazy
    # FK query firing on the event loop (SynchronousOnlyOperation)
    return list(Creature.objects.filter(owner_id__in=member_ids, is_active=True).select_related("owner"))


# Telegram / Persian keyboards often stick these into pasted @usernames (ZWNJ, RTL
# marks, …). Leaving them in makes iexact miss a player that is clearly in the DB.
_QUERY_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u061c"))


def normalize_player_query(identifier: str) -> str:
    """Strip invisible marks and pull the username out of messy paste like «ر@Rytck»."""
    q = (identifier or "").translate(_QUERY_INVISIBLE).strip()
    if "@" in q:
        # take the token after the last @ so a Persian letter before it can't poison the match
        q = q.rsplit("@", 1)[-1]
    q = q.strip().lstrip("@").strip(".,،؛:!?()[]{}<>\"'")
    return q.strip()


def resolve_user(identifier: str) -> User | None:
    """Looks a player up for owner-only moderation, by any of: numeric telegram id,
    @username, or lab name (case-insensitive). Lab names are unique (enforced when
    set — see bot.handlers.private), so they're a safe identifier."""
    identifier = normalize_player_query(identifier)
    if not identifier:
        return None
    if identifier.isdigit():
        return User.objects.filter(id=int(identifier)).first()
    handle = normalize_username(identifier) or identifier
    # usernames aren't unique and can be stale → the most recently active match wins,
    # in a stable order (an unordered .first() could pick a different row each time)
    return (
        User.objects.filter(username__iexact=handle).order_by("-energy_updated_at", "id").first()
        or User.objects.filter(lab_name__iexact=identifier).order_by("id").first()
    )


_NAME_LETTERS = str.maketrans("يىكۀة٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "ییکهه01234567890123456789")


def _name_key(name: str) -> str:
    """How a lab name is compared: no half-spaces or marks, one kind of ی and ک, small letters."""
    return " ".join((name or "").translate(_QUERY_INVISIBLE).translate(_NAME_LETTERS).casefold().split())


def find_by_lab_name(query: str, limit: int = 8, exclude_user_id: int | None = None) -> tuple[list[User], int]:
    """Players whose lab name holds `query`: the exact name first, then names that start with it, then the
    rest (shorter first). Returns (at most `limit` players, how many there are). An exact name alone is the
    whole answer: names are unique. Compared here and not in SQL, because players type a name without its
    half-spaces or with the Arabic ی/ک and it must still be found."""
    want = _name_key(query)
    if not want:
        return [], 0
    found = []
    names = User.objects.filter(is_banned=False).exclude(lab_name=None).exclude(id=exclude_user_id)
    for uid, name in names.values_list("id", "lab_name"):
        key = _name_key(name)
        if want in key:
            found.append((key != want, not key.startswith(want), len(key), key, uid))
    found.sort()
    exact = [row for row in found if not row[0]]
    found = exact or found
    ids = [row[-1] for row in found[:limit]]
    users = User.objects.in_bulk(ids)
    return [users[i] for i in ids if i in users], len(found)


def lab_name_taken(name: str, exclude_user_id: int | None = None) -> bool:
    """Whether another player already uses this lab name (case-insensitive). Used
    to keep lab names unique so they work as a moderation identifier."""
    qs = User.objects.filter(lab_name__iexact=name.strip())
    if exclude_user_id is not None:
        qs = qs.exclude(id=exclude_user_id)
    return qs.exists()


def lock_row(obj):
    """Lock `obj`'s DB row (SELECT … FOR UPDATE) and refresh its plain columns IN PLACE.

    The bot handles updates concurrently, so two taps from one player run in parallel
    threads. Any `x.coins -= cost; x.save()` on an instance loaded before the other tap
    committed writes a STALE balance — a double grant for one charge, or a refunded
    spend. Call this at the top of a `transaction.atomic` block, before reading the
    balance: the second tap then waits for the first and sees its result.

    Only non-relational columns are refreshed, so cached relations (e.g. a
    select_related `user.alliance` an async renderer reads later) stay loaded.

    `no_key`: two lockers still wait for each other, but a transaction that only POINTS at this
    row (a new log/mission row of the same player) does not. With the full lock those two
    could deadlock at COMMIT and one player's tap was lost."""
    model = type(obj)
    from django.db import connection

    no_key = connection.features.has_select_for_no_key_update   # not on the local SQLite
    model.objects.select_for_update(no_key=no_key).filter(pk=obj.pk).values_list("pk", flat=True).first()
    fields = [f.name for f in model._meta.concrete_fields if not f.is_relation and not f.primary_key]
    obj.refresh_from_db(fields=fields)
    return obj

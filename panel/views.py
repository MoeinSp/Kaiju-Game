"""Operator web panel.

Every view here is staff-only and follows the same shape: GET renders, POST
performs one named ``action`` and redirects back (post/redirect/get, so a
refresh can't re-fire a destructive operation). Errors go to django.contrib
.messages rather than raising, because the audience is an operator on a phone,
not a developer with a traceback.

The panel writes through the same ``game/`` functions the bot uses — never
directly to the ORM — so cache invalidation and validation can't drift between
the two front ends.
"""

from __future__ import annotations

import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import login
from django.contrib.auth.models import User as AuthUser
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from bio_lab.models import (
    Alliance,
    AttackLog,
    ButtonEmojiOverride,
    Creature,
    EmojiOverride,
    RequiredChannel,
    ThemeLoadout,
    User,
)
from game import backup as backup_mod
from game import ads, button_emoji, button_style, emoji, force_join, moderation, rewards, theme
from game.creature import GameError

RESTORE_CONFIRM_PHRASE = "بازیابی"


def _post_action(request) -> str:
    return (request.POST.get("action") or "").strip()


def _int(request, field: str, default: int = 0) -> int:
    raw = (request.POST.get(field) or "").strip()
    try:
        return int(raw)
    except ValueError:
        return default


# --- dashboard -------------------------------------------------------------


@staff_member_required(login_url="panel:login")
def dashboard(request):
    now = timezone.now()
    day_ago = now - timedelta(days=1)
    totals = User.objects.aggregate(
        coins=Sum("coins"), dna=Sum("dna_fragments"), diamonds=Sum("diamonds")
    )
    context = {
        "page": "dashboard",
        "stats": {
            "players": User.objects.count(),
            "banned": User.objects.filter(is_banned=True).count(),
            "new_today": User.objects.filter(created_at__gte=day_ago).count(),
            "creatures": Creature.objects.count(),
            "alliances": Alliance.objects.count(),
            "attacks_today": AttackLog.objects.filter(created_at__gte=day_ago).count(),
            "coins": totals["coins"] or 0,
            "dna": totals["dna"] or 0,
            "diamonds": totals["diamonds"] or 0,
        },
        "theme": {
            "emoji": EmojiOverride.objects.count(),
            "emoji_total": len(emoji.EMOJI_DEFS),
            "button_emoji": ButtonEmojiOverride.objects.count(),
            "button_emoji_total": len(button_emoji.BUTTON_EMOJI_DEFS),
            "palette_changed": sum(
                1
                for role, style in button_style.current_palette().items()
                if style != button_style.ROLE_DEFAULTS[role]
            ),
            "active_loadout": ThemeLoadout.objects.filter(is_active=True).first(),
            "loadouts": ThemeLoadout.objects.count(),
        },
        "backups": backup_mod.list_backups()[:3],
        "top_players": User.objects.order_by("-cup")[:8],
    }
    return render(request, "panel/dashboard.html", context)


@staff_member_required(login_url="panel:login")
def stats(request):
    from panel import stats as stats_mod

    try:
        n = int(request.GET.get("n") or 30)
    except ValueError:
        n = 30
    data = stats_mod.build(n, fresh=request.GET.get("fresh") == "1")
    from game import comeback

    return render(request, "panel/stats.html", {"page": "stats", "data": data, "periods": stats_mod.PERIODS, "comeback": comeback.stats()})


@staff_member_required(login_url="panel:login")
def comeback_switch(request):
    from game import comeback

    if request.method == "POST":
        comeback.switch(request.POST.get("on") == "1")
    return redirect(reverse("panel:stats") + "#s-retention")


@staff_member_required(login_url="panel:login")
def gainers(request):
    from panel import gainers as g

    field, n = g.clean(request.GET.get("f"), request.GET.get("n"))
    day = g.parse_day(request.GET.get("d"))
    source = g.parse_source(request.GET.get("src"), field)
    return render(request, "panel/gainers.html", {
        "page": "gainers", "field": field, "n": n, "data": g.top(field, n, day=day, source=source),
        "fields": g.FIELDS, "periods": g.PERIODS, "field_label": g.FIELDS[field],
        "picked": day.isoformat() if day else "",
        "picked_label": g.day_label(day) if day else "",
        "source": source or "",
        "today": timezone.localdate().isoformat(),
    })


PLAYER_RESET_PHRASE = "ریست"


@staff_member_required(login_url="panel:login")
def player_detail(request, user_id: int):
    """Everything about one player on one page, and every moderation action on it."""
    from bio_lab.models import ActivityHour, AttackLog, Building, DailyActionLog, PurchaseRequest
    from game import constants, lab
    from panel import gainers as g
    from panel.stats import ACTION_LABELS

    user = User.objects.filter(id=user_id).first()
    if user is None:
        messages.error(request, "این بازیکن پیدا نشد.")
        return redirect("panel:players")
    ident = str(user.id)

    if request.method == "POST":
        action = _post_action(request)
        try:
            if action == "charge":
                _, changed = moderation.charge_user(ident, coins=_int(request, "coins"), dna=_int(request, "dna"),
                                                    diamonds=_int(request, "diamonds"))
                names = {"coins": "طلا", "dna": "دی‌ان‌ای", "diamonds": "الماس"}
                messages.success(request, "موجودی جدید: " + ("، ".join(f"{names[k]} {v:,}" for k, v in changed.items()) or "بدون تغییر"))
            elif action == "zero":
                user.refresh_from_db()
                if not (user.coins or user.dna_fragments or user.diamonds):
                    raise GameError("موجودی این بازیکن از قبل صفره.")
                moderation.charge_user(ident, coins=-user.coins, dna=-user.dna_fragments, diamonds=-user.diamonds)
                messages.success(request, "طلا، دی‌ان‌ای و الماس این بازیکن صفر شد.")
            elif action == "ban":
                moderation.set_banned(ident, True)
                messages.success(request, "بازیکن مسدود شد.")
            elif action == "unban":
                moderation.set_banned(ident, False)
                messages.success(request, "مسدودی برداشته شد.")
            elif action == "cup":
                _, cup = moderation.set_cup(ident, _int(request, "cup"))
                messages.success(request, f"کاپ شد {cup:,}.")
            elif action == "level":
                _, lv = moderation.set_lab_level(ident, _int(request, "level", 1))
                messages.success(request, f"سطح آزمایشگاه شد {lv}.")
            elif action == "max_buildings":
                r = moderation.admin_max_buildings(ident)
                messages.success(request, f"{r['count']} ساختمون به سطح {r['max_level']} رسید.")
            elif action == "reset":
                if (request.POST.get("confirm") or "").strip() != PLAYER_RESET_PHRASE:
                    raise GameError(f"برای ریست کامل باید کلمه‌ی «{PLAYER_RESET_PHRASE}» رو بنویسی.")
                moderation.reset_user(ident)
                messages.success(request, "همه‌ی پیشرفت این بازیکن پاک شد و از اول شروع می‌کنه.")
            elif action == "gift_offer":
                from game import offer_gift

                key = (request.POST.get("offer_key") or "").strip()
                kind, _, oid = key.partition(":")
                if kind not in ("pack", "item") or not oid.isdigit():
                    raise GameError("اول یه افر یا پک انتخاب کن.")
                result = offer_gift.gift(user, kind, int(oid))
                messages.success(
                    request,
                    f"اهدا شد: {result['emoji']} {result['title']} — " + " · ".join(result["notes"]),
                )
        except GameError as exc:
            messages.error(request, str(exc))
        _, keep_n = g.clean(None, request.GET.get("n") or 3)
        keep_day = g.parse_day(request.GET.get("d"))
        q = f"n={keep_n}" + (f"&d={keep_day.isoformat()}" if keep_day else "")
        return redirect(f"{reverse('panel:player_detail', args=[user_id])}?{q}")

    _, n = g.clean(None, request.GET.get("n") or 3)
    day = g.parse_day(request.GET.get("d"))
    keys = g.day_keys(7)
    from game import offer_gift, origin
    creatures = Creature.objects.filter(owner=user)
    by_rarity = dict(creatures.values_list("rarity").annotate(c=Count("id")))
    activity = dict(ActivityHour.objects.filter(user_id=user.id, day__in=keys).values_list("day").annotate(c=Count("id")))
    acts = {}
    for r in DailyActionLog.objects.filter(user=user, day__in=keys).values("action").annotate(c=Sum("count")):
        acts[r["action"]] = r["c"]
    month_ago = timezone.now() - timedelta(days=30)
    attacks = AttackLog.objects.filter(attacker=user, created_at__gte=month_ago).aggregate(
        n=Count("id"), won=Count("id", filter=Q(attacker_won=True)), loot=Sum("loot_gold"))
    referrer = User.objects.filter(id=user.referred_by).only("id", "username", "first_name", "lab_name").first()         if user.referred_by else None
    context = {
        "page": "players", "p": user, "name": g.plain_name(user), "n": n, "periods": g.PERIODS,
        "picked": day.isoformat() if day else "",
        "picked_label": g.day_label(day) if day else "",
        "initial": (g.plain_name(user).lstrip("@") or "?")[:1].upper(),
        "lab_level": lab.level_for_xp(user.lab_xp),
        "alliance": user.alliance.name if user.alliance_id else None,
        "sub_active": bool(user.subscription_until and user.subscription_until > timezone.now()),
        "creature_total": sum(by_rarity.values()),
        "rarities": [(constants.RARITY_LABELS.get(k, k), v) for k, v in sorted(by_rarity.items(), key=lambda kv: -kv[1])],
        "top_creatures": creatures.order_by("-star_level", "-level")[:6],
        "buildings": [(constants.BUILDING_LABELS.get(b.building_type, b.building_type), b.level)
                      for b in Building.objects.filter(owner=user).order_by("-level")],
        "gains": g.player_gains(user.id, n, day=day),
        "activity": [(d, activity.get(d, 0)) for d in keys],
        "actions": sorted(((ACTION_LABELS.get(k, k), v) for k, v in acts.items()), key=lambda kv: -kv[1]),
        "attacks": attacks,
        "recent_attacks": AttackLog.objects.filter(attacker=user).order_by("-id")[:8],
        "purchases": PurchaseRequest.objects.filter(user=user).order_by("-id")[:10],
        "invited": User.objects.filter(referred_by=user.id).count(),
        "origin": origin.describe(user),
        "referrer": referrer, "referrer_name": g.plain_name(referrer) if referrer else None,
        "reset_phrase": PLAYER_RESET_PHRASE,
        "gift_offers": offer_gift.catalog(),
    }
    return render(request, "panel/player.html", context)


# --- button colours --------------------------------------------------------


@staff_member_required(login_url="panel:login")
def button_styles(request):
    if request.method == "POST":
        action = _post_action(request)
        if action == "reset":
            button_style.reset_palette()
            messages.success(request, "پالت و همه‌ی رنگ‌های تک‌دکمه‌ای به پیش‌فرض برگشتن.")
        elif action == "save":
            applied = 0
            for role in button_style.ROLE_DEFS:
                chosen = request.POST.get(f"role_{role}")
                if chosen is None or chosen not in button_style.STYLE_CHOICES:
                    continue
                if chosen == button_style.ROLE_DEFAULTS[role]:
                    button_style.clear_role_style(role)
                else:
                    button_style.set_role_style(role, chosen)
                applied += 1
            messages.success(request, f"پالت ذخیره شد ({applied} نقش بررسی شد).")
        elif action == "save_keys":
            changed = 0
            for key in button_emoji.BUTTON_EMOJI_DEFS:
                chosen = request.POST.get(f"key_{key}")
                if chosen is None or chosen not in button_style.KEY_STYLE_CHOICES:
                    continue
                button_style.set_key_style(key, chosen)
                changed += 1
            messages.success(request, f"رنگ تک‌تک دکمه‌ها ذخیره شد ({changed} دکمه).")
        elif action == "reset_keys":
            for key in button_emoji.BUTTON_EMOJI_DEFS:
                button_style.clear_key_style(key)
            messages.success(request, "همه‌ی دکمه‌ها به رنگ نقش خودشون برگشتن.")
        return redirect("panel:button_styles")

    palette = button_style.current_palette()
    roles = [
        {
            "key": role,
            "label": label,
            "help": help_text,
            "default": default,
            "current": palette[role],
            "is_default": palette[role] == default,
        }
        for role, (label, default, help_text) in button_style.ROLE_DEFS.items()
    ]
    choices = [
        {"value": value, "label": label, "color": color}
        for value, (label, color) in button_style.STYLE_CHOICES.items()
    ]

    key_styles = button_style.current_key_styles()
    key_groups: dict[str, list[dict]] = {}
    for key, (label, fallback, category) in button_emoji.BUTTON_EMOJI_DEFS.items():
        current = key_styles.get(key, button_style.STYLE_INHERIT)
        key_groups.setdefault(category, []).append(
            {
                "key": key,
                "label": label,
                "fallback": fallback,
                "current": current,
                "overridden": key in key_styles,
                # Only an overridden key has a colour we can name here. The same
                # key is used at call sites playing different roles (btn_confirm
                # appears as both CONFIRM and DANGER), so there's no single
                # "effective colour" to preview when it isn't overridden — the
                # template says «پیروی از نقش» instead of guessing.
                "override_style": key_styles.get(key),
            }
        )

    return render(
        request,
        "panel/button_styles.html",
        {
            "page": "button_styles",
            "roles": roles,
            "choices": choices,
            "key_choices": [
                {"value": value, "label": label, "color": color}
                for value, (label, color) in button_style.KEY_STYLE_CHOICES.items()
            ],
            "key_groups": [
                {
                    "key": cat,
                    "label": button_emoji.BUTTON_CATEGORY_LABELS.get(cat, cat),
                    "items": items,
                    "override_count": sum(1 for it in items if it["overridden"]),
                    "total": len(items),
                }
                for cat, items in key_groups.items()
            ],
            "key_override_count": len(key_styles),
        },
    )


# --- premium emoji (buttons and message body) ------------------------------


def _emoji_page(request, *, kind: str):
    """Shared implementation — the two registries differ only in which module
    owns them, so one view body with a `kind` switch beats two near-copies that
    drift apart."""
    is_button = kind == "button"
    module = button_emoji if is_button else emoji
    defs = module.BUTTON_EMOJI_DEFS if is_button else module.EMOJI_DEFS
    cat_labels = module.BUTTON_CATEGORY_LABELS if is_button else module.CATEGORY_LABELS
    url_name = "panel:button_emoji" if is_button else "panel:text_emoji"

    if request.method == "POST":
        action = _post_action(request)
        if action == "auto_fill":
            filled = theme.auto_fill_missing_emojis(kind="button" if is_button else "text")
            messages.success(request, f"{filled} ایموجی تنظیم‌نشده به‌طور خودکار بر اساس پک‌های موجود ست شد.")
            return redirect(url_name)
        key = (request.POST.get("key") or "").strip()
        if key not in defs:
            messages.error(request, "این کلید توی رجیستری نیست.")
            return redirect(url_name)
        if action == "clear":
            cleared = (
                button_emoji.clear_button_emoji(key) if is_button else emoji.clear_emoji(key)
            )
            theme.refresh_theme_caches()
            messages.success(
                request, f"«{defs[key][0]}» پاک شد." if cleared else "چیزی برای پاک کردن نبود."
            )
        elif action == "set":
            custom_id = (request.POST.get("custom_emoji_id") or "").strip()
            if not custom_id.isdigit():
                messages.error(request, "شناسه‌ی ایموجی پرمیوم باید فقط عدد باشه.")
                return redirect(url_name)
            placeholder = (request.POST.get("placeholder") or "").strip() or defs[key][1]
            if is_button:
                button_emoji.set_button_emoji(key, custom_id, placeholder)
            else:
                emoji.set_emoji(key, custom_id, placeholder)
            theme.refresh_theme_caches()
            messages.success(request, f"«{defs[key][0]}» به‌روزرسانی شد.")
        return redirect(url_name)

    overrides = {
        o.key: o
        for o in (
            ButtonEmojiOverride.objects.all() if is_button else EmojiOverride.objects.all()
        )
    }
    groups: dict[str, list[dict]] = {}
    for key, (label, fallback, category) in defs.items():
        groups.setdefault(category, []).append(
            {
                "key": key,
                "label": label,
                "fallback": fallback,
                "override": overrides.get(key),
            }
        )
    group_list = []
    for cat, items in groups.items():
        grp_set = sum(1 for it in items if it["override"] is not None)
        group_list.append(
            {
                "key": cat,
                "label": cat_labels.get(cat, cat),
                "items": items,
                "set_count": grp_set,
                "total": len(items),
            }
        )

    return render(
        request,
        "panel/emoji.html",
        {
            "page": "button_emoji" if is_button else "text_emoji",
            "title": "ایموجی پرمیوم دکمه‌ها" if is_button else "ایموجی پرمیوم متن‌ها",
            "intro": (
                "این ایموجی‌ها قبل از عنوان دکمه نشون داده می‌شن. اگه تنظیم نشن، همون ایموجی یونیکد پیش‌فرض توی عنوان می‌مونه."
                if is_button
                else "این ایموجی‌ها داخل متن پیام‌ها با تگ <tg-emoji> رندر می‌شن. برای کاربرهای بدون پرمیوم، جایگزین یونیکد نشون داده می‌شه."
            ),
            "groups": group_list,
            "set_count": len(overrides),
            "total": len(defs),
        },
    )


@staff_member_required(login_url="panel:login")
def button_emoji_view(request):
    return _emoji_page(request, kind="button")


@staff_member_required(login_url="panel:login")
def text_emoji_view(request):
    return _emoji_page(request, kind="text")


# --- theme loadouts --------------------------------------------------------


@staff_member_required(login_url="panel:login")
def loadouts(request):
    if request.method == "POST":
        action = _post_action(request)
        try:
            if action == "save":
                loadout = theme.save_loadout(
                    request.POST.get("name", ""), request.POST.get("note", "")
                )
                messages.success(request, f"لودآوت «{loadout.name}» از وضعیت فعلی ساخته شد.")
            elif action == "overwrite":
                loadout = theme.save_loadout(
                    request.POST.get("name", ""),
                    request.POST.get("note", ""),
                    loadout_id=_int(request, "loadout_id"),
                )
                messages.success(request, f"لودآوت «{loadout.name}» با وضعیت فعلی به‌روز شد.")
            elif action == "activate":
                loadout, summary = theme.activate_loadout(_int(request, "loadout_id"))
                messages.success(
                    request,
                    f"لودآوت «{loadout.name}» اعمال شد — {summary['emoji']} ایموجی متن، "
                    f"{summary['button_emoji']} ایموجی دکمه، {summary['button_styles']} رنگ سفارشی.",
                )
            elif action == "duplicate":
                loadout = theme.duplicate_loadout(_int(request, "loadout_id"))
                messages.success(request, f"کپی ساخته شد: «{loadout.name}».")
            elif action == "delete":
                if theme.delete_loadout(_int(request, "loadout_id")):
                    messages.success(request, "لودآوت حذف شد.")
                else:
                    messages.error(request, "این لودآوت پیدا نشد.")
            elif action == "import":
                upload = request.FILES.get("file")
                if upload is None:
                    messages.error(request, "فایلی انتخاب نشده.")
                else:
                    loadout = theme.import_loadout(
                        request.POST.get("name", "") or upload.name.rsplit(".", 1)[0],
                        upload.read(),
                        request.POST.get("note", ""),
                    )
                    messages.success(
                        request,
                        f"لودآوت «{loadout.name}» وارد شد. برای اعمال، دکمه‌ی «فعال کن» رو بزن.",
                    )
        except theme.ThemeError as exc:
            messages.error(request, str(exc))
        return redirect("panel:loadouts")

    items = []
    for loadout in theme.list_loadouts():
        try:
            summary = theme.snapshot_summary(theme.loadout_snapshot(loadout))
            broken = False
        except theme.ThemeError:
            summary, broken = {"emoji": 0, "button_emoji": 0, "button_styles": 0}, True
        items.append({"obj": loadout, "summary": summary, "broken": broken})

    return render(
        request,
        "panel/loadouts.html",
        {
            "page": "loadouts",
            "items": items,
            "live": theme.snapshot_summary(theme.capture_snapshot()),
        },
    )


@staff_member_required(login_url="panel:login")
def loadout_export(request, loadout_id: int):
    loadout = ThemeLoadout.objects.filter(id=loadout_id).first()
    if loadout is None:
        raise Http404
    try:
        snapshot = theme.loadout_snapshot(loadout)
    except theme.ThemeError as exc:
        messages.error(request, str(exc))
        return redirect("panel:loadouts")
    body = json.dumps(snapshot, ensure_ascii=False, indent=2)
    response = HttpResponse(body, content_type="application/json; charset=utf-8")
    # ASCII-only filename: the name is Persian and a raw non-ASCII header value
    # breaks some clients, so the id carries the identity here
    response["Content-Disposition"] = f'attachment; filename="loadout-{loadout.id}.json"'
    return response


# --- backup / restore ------------------------------------------------------


def _relogin_after_restore(request, username: str) -> str:
    """Restore flushes every table, sessions included, so the operator who just
    pressed the button is logged out by their own action. If the archive contains
    an account with the same username, put them straight back in — otherwise say
    plainly that they'll need to log in with the restored credentials.

    The unconditional ``flush()`` is load-bearing. Django's ``login()`` reuses the
    current session when it already belongs to the same user, and this one's row
    no longer exists — the session middleware would then fail its closing UPDATE
    and turn the whole response into a 400, so the restore would look like it
    crashed even though it succeeded. Flushing drops the dead key so a fresh row
    gets INSERTed instead. It also matters when there's no account to log back
    in as: the request still has to finish cleanly.
    """
    request.session.flush()
    restored = AuthUser.objects.filter(username=username, is_staff=True).first()
    if restored is None:
        return "حساب کاربری‌ت توی این پشتیبان نبود، پس باید با یه حساب staff از خودِ پشتیبان وارد بشی."
    # the archive may carry a different password hash for this username; the
    # session we're creating here reflects the restored account, not the old one
    login(request, restored, backend="django.contrib.auth.backends.ModelBackend")
    return "نشست تو با حساب بازیابی‌شده تمدید شد (رمزت ممکنه همون رمز داخل پشتیبان باشه)."


@staff_member_required(login_url="panel:login")
def backups(request):
    if request.method == "POST":
        action = _post_action(request)
        try:
            if action == "create":
                info = backup_mod.create_backup(request.POST.get("label", ""))
                messages.success(
                    request,
                    f"پشتیبان ساخته شد: {info['name']} "
                    f"({info['manifest']['object_count']} رکورد).",
                )
            elif action == "delete":
                backup_mod.delete_backup(request.POST.get("name", ""))
                messages.success(request, "فایل پشتیبان حذف شد.")
            elif action == "upload":
                upload = request.FILES.get("file")
                if upload is None:
                    messages.error(request, "فایلی انتخاب نشده.")
                else:
                    info = backup_mod.store_upload(upload, upload.name.rsplit(".", 1)[0])
                    messages.success(request, f"فایل پشتیبان ذخیره شد: {info['name']}")
            elif action == "restore":
                if (request.POST.get("confirm") or "").strip() != RESTORE_CONFIRM_PHRASE:
                    messages.error(
                        request,
                        f"برای بازیابی باید دقیقاً کلمه‌ی «{RESTORE_CONFIRM_PHRASE}» رو تایپ کنی.",
                    )
                else:
                    username = request.user.get_username()
                    result = backup_mod.restore_from_file(request.POST.get("name", ""))
                    note = _relogin_after_restore(request, username)
                    messages.success(
                        request,
                        f"بازیابی انجام شد — {result['object_count']} رکورد برگردونده شد. {note}",
                    )
        except backup_mod.BackupError as exc:
            messages.error(request, str(exc))
        return redirect("panel:backups")

    return render(
        request,
        "panel/backups.html",
        {
            "page": "backups",
            "items": backup_mod.list_backups(),
            "confirm_phrase": RESTORE_CONFIRM_PHRASE,
            "backup_dir": str(backup_mod.backup_dir()),
        },
    )


@staff_member_required(login_url="panel:login")
def backup_download(request):
    try:
        path = backup_mod.resolve_backup(request.GET.get("name", ""))
    except backup_mod.BackupError as exc:
        messages.error(request, str(exc))
        return redirect("panel:backups")
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


# --- players ---------------------------------------------------------------


@staff_member_required(login_url="panel:login")
def players(request):
    if request.method == "POST":
        action = _post_action(request)
        identifier = (request.POST.get("identifier") or "").strip()
        try:
            if action == "charge":
                user, changed = moderation.charge_user(
                    identifier,
                    coins=_int(request, "coins"),
                    dna=_int(request, "dna"),
                    diamonds=_int(request, "diamonds"),
                )
                # charge_user returns the *new* balances, not the deltas
                parts = "، ".join(f"{k} → {v:,}" for k, v in changed.items())
                messages.success(request, f"«{user}» شارژ شد ({parts or 'بدون تغییر'}).")
            elif action == "ban":
                user = moderation.set_banned(identifier, True)
                messages.success(request, f"«{user}» مسدود شد.")
            elif action == "unban":
                user = moderation.set_banned(identifier, False)
                messages.success(request, f"مسدودی «{user}» برداشته شد.")
        except GameError as exc:
            messages.error(request, str(exc))
        return redirect(f"{reverse('panel:players')}?q={identifier}")

    query = (request.GET.get("q") or "").strip()
    rows = User.objects.annotate(creature_count=Count("creatures"))
    if query:
        filters = Q(username__icontains=query) | Q(lab_name__icontains=query) | Q(
            first_name__icontains=query
        )
        if query.lstrip("-").isdigit():
            filters |= Q(id=int(query))
        rows = rows.filter(filters)
    return render(
        request,
        "panel/players.html",
        {"page": "players", "query": query, "rows": rows.order_by("-cup")[:60]},
    )


@staff_member_required(login_url="panel:login")
def player_creatures(request, user_id: int):
    """View one player's kaiju and moderate them: lower a creature's star (which
    cascades its level + body-part upgrades down) or delete it outright."""
    from game import constants
    from game.creature import creature_power

    user = User.objects.filter(id=user_id).first()
    if user is None:
        messages.error(request, "این بازیکن پیدا نشد.")
        return redirect("panel:players")

    if request.method == "POST":
        action = _post_action(request)
        creature_id = _int(request, "creature_id")
        try:
            if action == "weaken":
                c = moderation.set_creature_star(creature_id, _int(request, "new_star", 1))
                messages.success(request, f"«{c.name}» → {c.star_level}⭐ (سطح {c.level}) شد.")
            elif action == "delete":
                name = moderation.delete_creature(creature_id)
                messages.success(request, f"«{name}» حذف شد.")
            elif action == "grant_creature":
                species_input = (request.POST.get("species") or "").strip()
                rarity = (request.POST.get("rarity") or "mythic").strip()
                star = _int(request, "star", 5)
                level = _int(request, "level", 100)
                count = _int(request, "count", 1)
                maxed = bool(request.POST.get("maxed"))
                sp_name, elem = moderation._resolve_species(species_input)
                star = max(1, min(constants.STAR_MAX, star))
                max_lvl = constants.creature_max_level(rarity, star)
                lvl = max(1, min(max_lvl, level if not maxed else max_lvl))
                cnt = max(1, min(50, count))
                moderation._grant_creatures(user, sp_name, elem, rarity, lvl, star, cnt, maxed_parts=maxed)
                messages.success(request, f"کایجوی «{sp_name}» ({constants.element_label(elem)}) با نایابی {constants.RARITY_LABELS.get(rarity, rarity)} به بازیکن اعطا شد.")
        except GameError as exc:
            messages.error(request, str(exc))
        return redirect("panel:player_creatures", user_id=user_id)

    from game.equipment import equipped_items_map
    from game.research import attach_research

    owned = list(Creature.objects.filter(owner=user).order_by("-star_level", "-level"))
    attach_research(user, owned)
    gear = equipped_items_map(owned)
    creatures = []
    for c in owned:
        creatures.append({
            "obj": c,
            "power": creature_power(c, gear.get(c.id, [])),
            "cap": constants.part_upgrade_cap(c.rarity, c.star_level, c.element),
            "rarity_label": constants.RARITY_LABELS.get(c.rarity, c.rarity),
            "star_options": range(1, 6),
        })

    species_list = []
    for e in constants.ELEMENTS:
        for s in constants.SPECIES_NAMES.get(e, []):
            species_list.append({"name": s, "element": e, "label": f"{constants.element_label(e)} — {s}"})

    return render(
        request,
        "panel/player_creatures.html",
        {
            "page": "players",
            "player": user,
            "creatures": creatures,
            "species_list": species_list,
            "rarities": [(k, constants.RARITY_LABELS[k]) for k in constants.RARITY_ORDER],
        },
    )


# --- force-join channels ---------------------------------------------------


@staff_member_required(login_url="panel:login")
def channels(request):
    if request.method == "POST":
        action = _post_action(request)
        try:
            if action == "add":
                chat_id = _int(request, "chat_id")
                if not chat_id:
                    messages.error(request, "شناسه‌ی عددی کانال لازمه.")
                else:
                    force_join.add_channel(
                        chat_id,
                        (request.POST.get("username") or "").strip().lstrip("@") or None,
                        (request.POST.get("title") or "").strip() or None,
                    )
                    messages.success(request, "کانال اضافه شد.")
            elif action == "reward":
                force_join.set_reward(
                    _int(request, "channel_id"),
                    _int(request, "coins"),
                    _int(request, "dna"),
                    _int(request, "diamonds"),
                )
                messages.success(request, "جایزه‌ی عضویت ذخیره شد.")
            elif action == "duration":
                raw = (request.POST.get("hours") or "").strip()
                force_join.set_duration(_int(request, "channel_id"), int(raw) if raw else None)
                messages.success(request, "مدت اعتبار به‌روز شد.")
            elif action == "delete":
                force_join.remove_channel(_int(request, "channel_id"))
                messages.success(request, "کانال حذف شد.")
        except (GameError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect("panel:channels")

    return render(
        request,
        "panel/channels.html",
        {
            "page": "channels",
            "rows": RequiredChannel.objects.order_by("id"),
            "now": timezone.now(),
        },
    )


# --- acquisition: API keys, force-join links, banner links -----------------


def _ads_redirect(request):
    params = QueryDict(mutable=True)
    mapping = (("filter_q", "q"), ("filter_kind", "kind"), ("filter_view", "view"))
    for src, dest in mapping:
        value = (request.POST.get(src) or request.GET.get(dest) or "").strip()
        if value and not (dest == "view" and value == "live"):
            params[dest] = value
    url = reverse("panel:ads")
    encoded = params.urlencode()
    # the campaign just touched opens again under its row
    mark = f"#camp-{_int(request, 'campaign_id')}" if request.POST.get("campaign_id") else ""
    return redirect((f"{url}?{encoded}" if encoded else url) + mark)


@staff_member_required(login_url="panel:login")
def ads_panel(request):
    if request.method == "POST":
        action = _post_action(request)
        try:
            if action == "create":
                ads.create_campaign(
                    (request.POST.get("kind") or "").strip(),
                    request.POST.get("name") or "",
                    _int(request, "price_toman"),
                    request.POST.get("note") or "",
                )
                messages.success(request, "کمپین ساخته شد.")
            elif action == "edit":
                row = ads.update_campaign(
                    _int(request, "campaign_id"),
                    request.POST.get("name") or "",
                    _int(request, "price_toman"),
                    request.POST.get("note") or "",
                )
                messages.success(request, f"«{row.name}» ذخیره شد.")
            elif action == "toggle":
                row = ads.set_active(_int(request, "campaign_id"), request.POST.get("active") == "1")
                messages.success(request, "کمپین فعال شد." if row.is_active else "کمپین خاموش شد.")
            elif action == "rotate":
                ads.rotate_personal_key(_int(request, "campaign_id"))
                messages.success(request, "کلید شخصی عوض شد. کلید قبلی دیگر کار نمی‌کند.")
            elif action == "archive":
                row = ads.archive_campaign(_int(request, "campaign_id"))
                messages.success(request, f"«{row.name}» بایگانی شد.")
            elif action == "unarchive":
                row = ads.unarchive_campaign(_int(request, "campaign_id"))
                messages.success(request, f"«{row.name}» از بایگانی برگشت.")
            elif action == "delete":
                name = ads.delete_campaign(_int(request, "campaign_id"))
                messages.success(request, f"«{name}» حذف شد.")
            else:
                messages.error(request, "این کار شناخته نشد.")
        except (GameError, ValueError) as exc:
            messages.error(request, str(exc))
        return _ads_redirect(request)

    page = ads.panel_page(
        request.GET.get("q") or "",
        request.GET.get("kind") or "",
        request.GET.get("view") or "live",
    )
    from panel.tutorial import chapters_of

    for r in page["reports"]:
        r["chapters"] = chapters_of(r.pop("users"))
    page.update({"page": "ads", "api_url": ads.api_endpoint()})
    return render(request, "panel/ads.html", page)


@staff_member_required(login_url="panel:login")
def tutorial_panel(request):
    from panel import tutorial

    return render(request, "panel/tutorial.html", {"page": "ads", **tutorial.compare(request.GET)})


# --- prize sizes (game/rewards.py) -----------------------------------------


@staff_member_required(login_url="panel:login")
def rewards_panel(request):
    if request.method == "POST":
        try:
            if _post_action(request) == "reset":
                rewards.save_config(100, {})
                messages.success(request, "همه‌ی عددها به حالت اول برگشت.")
            else:
                rates = {}
                for key, rule in rewards.RULES.items():
                    raw = (request.POST.get(f"rate_{key}") or "").strip()
                    rates[key] = float(raw) if raw else rule.gold   # empty = the default
                rewards.save_config(float(request.POST.get("all") or 100), rates)
                messages.success(request, "ذخیره شد. تا 30 ثانیه دیگه توی ربات اعمال می‌شه.")
        except ValueError as exc:
            text = str(exc)
            messages.error(request, "یکی از عددها درست نیست." if "convert" in text or "cannot" in text else text)
        return redirect("panel:rewards")

    groups: dict[str, list] = {}
    for row in rewards.table():
        groups.setdefault(row["group"], []).append(row)
    return render(request, "panel/rewards.html", {
        "page": "rewards", "groups": list(groups.items()), "powers": rewards.SAMPLE_POWERS,
        "all": rewards.config()["all"], "floor": rewards.FLOOR,
    })


# --- a message to the players who paid (game/mailing.py) ----------------------


MAILING_DAYS = (7, 30, 90)


@staff_member_required(login_url="panel:login")
def mailing_panel(request):
    import html

    from bio_lab.models import Mailing
    from game import mailing
    from panel import shop

    form = None
    if request.method == "POST":
        action, pk = _post_action(request), _int(request, "id")
        try:
            if action == "save":
                form = {k: (request.POST.get(k) or "") for k in ("text", "button", "label", "who", "days")}
                form["id"] = pk
                days = shop.number(form["days"], "تعداد روز", low=1, high=mailing.MAX_DAYS) if form["who"] == "custom" else _int(request, "who")
                mail = mailing.save(pk, text=form["text"], days=days, button=form["button"], label=form["label"])
                return redirect(reverse("panel:mailing") + f"?draft={mail.pk}")
            if action == "test":
                mailing.ask_test(pk)
                messages.success(request, "تا چند ثانیه‌ی دیگه فقط برای خودت میاد.")
                return redirect(reverse("panel:mailing") + f"?draft={pk}")
            if action == "start":
                messages.success(request, f"ارسال به {mailing.start(pk).total:,} نفر شروع شد.")
            elif action == "stop":
                messages.success(request, "ارسال متوقف شد." if mailing.stop(pk) else "این ارسال دیگه تموم شده بود.")
            elif action == "delete":
                mailing.delete(pk)
                messages.success(request, "پیش‌نویس پاک شد.")
            return redirect("panel:mailing")
        except GameError as exc:
            messages.error(request, str(exc))
            if form is None:
                return redirect("panel:mailing")

    choices = mailing.buttons()
    titles = {b["key"]: b["title"] for b in choices}
    draft = None
    if form is None:
        raw = request.GET.get("draft") or ""
        draft = Mailing.objects.filter(pk=int(raw), status=Mailing.DRAFT).first() if raw.isdecimal() and len(raw) < 10 else None
        form = {"id": 0, "text": "", "button": choices[1]["key"], "label": "", "who": "0", "days": ""}
        if draft is not None:
            preset = draft.days == 0 or draft.days in MAILING_DAYS
            form = {"id": draft.pk, "text": html.unescape(draft.text), "button": draft.button, "label": draft.label,
                    "who": str(draft.days) if preset else "custom", "days": "" if preset else draft.days}
    groups = [{"value": "0", "label": "هر کسی که تا حالا خرید کرده", "n": mailing.buyers().count()}]
    groups += [{"value": str(d), "label": f"خرید توی {d} روز اخیر", "n": mailing.buyers(d).count()} for d in MAILING_DAYS]
    past = list(Mailing.objects.exclude(pk=draft.pk if draft else 0).order_by("-id")[:20])
    for m in past:
        m.button_title = titles.get(m.button, m.label)
        m.seen = m.sent + m.blocked + m.failed
        m.percent = min(100, round(100 * m.seen / m.total)) if m.total else 0
    return render(request, "panel/mailing.html", {
        "page": "mailing", "form": form, "draft": draft, "groups": groups, "buttons": choices, "past": past,
        "draft_total": mailing.buyers(draft.days).count() if draft else 0, "draft_button": titles.get(draft.button, "") if draft else "",
        "draft_gone": bool(draft and draft.button not in titles), "busy": any(m.status == Mailing.SENDING for m in past),
        "max_text": mailing.MAX_TEXT, "max_label": mailing.MAX_LABEL,
    })


# --- discount codes (game/discounts.py) -------------------------------------


def _local_dt(raw: str):
    """A datetime-local field (Tehran time) → aware datetime, empty → None."""
    import datetime

    from game.creature import GameError

    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return timezone.make_aware(datetime.datetime.fromisoformat(raw))
    except ValueError:
        raise GameError("تاریخ و ساعت درست نیست.")


@staff_member_required(login_url="panel:login")
def discounts_panel(request):
    from bio_lab.models import DiscountCode
    from game import discounts
    from game.creature import GameError

    form = None
    if request.method == "POST":
        action, pk = _post_action(request), _int(request, "id")
        try:
            if action == "save":
                form = {k: request.POST.get(k, "") for k in (
                    "code", "kind", "value", "max_off", "min_order", "max_uses", "per_user", "only_user", "note",
                    "starts_at", "ends_at", "first_buy", "on_sale")}
                form["targets"] = request.POST.getlist("targets")
                form["id"] = pk
                row = DiscountCode.objects.filter(pk=pk).first() if pk else None
                if pk and row is None:
                    raise GameError("این کد پیدا نشد.")
                row = discounts.save({**form, "starts_at": _local_dt(form["starts_at"]), "ends_at": _local_dt(form["ends_at"])}, row)
                messages.success(request, f"کد {row.code} {'ذخیره شد' if pk else 'ساخته شد'}.")
            elif action in ("on", "off"):
                row = discounts.set_active(pk, action == "on")
                messages.success(request, f"کد {row.code} {'روشن' if row.active else 'خاموش'} شد.")
            elif action == "delete":
                discounts.delete(pk)
                messages.success(request, "کد پاک شد.")
            return redirect("panel:discounts")
        except GameError as exc:
            messages.error(request, str(exc))
            if form is None:
                return redirect("panel:discounts")   # else: show the form again with what was typed

    rows = discounts.report()
    if form is None:
        edit = next((r["row"] for r in rows if str(r["row"].id) == request.GET.get("edit")), None)
        local = lambda dt: timezone.localtime(dt).strftime("%Y-%m-%dT%H:%M") if dt else ""  # noqa: E731
        form = {
            "id": edit.id, "code": edit.code, "kind": edit.kind, "value": edit.value, "max_off": edit.max_off or "",
            "min_order": edit.min_order or "", "max_uses": edit.max_uses or "", "per_user": edit.per_user, "note": edit.note,
            "only_user": edit.only_user_id or "", "starts_at": local(edit.starts_at), "ends_at": local(edit.ends_at),
            "first_buy": edit.first_buy, "on_sale": edit.on_sale, "targets": edit.targets,
        } if edit else {"id": 0, "kind": "percent", "per_user": 1, "targets": []}
    return render(request, "panel/discounts.html", {
        "page": "discounts", "rows": rows, "f": form, "groups": discounts.products(), "max_percent": discounts.MAX_PERCENT,
        "sold": sum(r["sold"] for r in rows), "given": sum(r["given"] for r in rows), "used": sum(r["used"] for r in rows),
        "live": sum(r["status"] == "on" for r in rows),
    })


@staff_member_required(login_url="panel:login")
def shop_panel(request):
    """Prices of the free amount: the same rows the bot's admin menu edits."""
    from game import botconfig
    from panel import shop

    if request.method == "POST":
        try:
            if _post_action(request) == "prices":
                shop.save_prices(request.POST)
                messages.success(request, "قیمت‌ها ذخیره شد. مینی‌اپ همین الان، ربات تا 2 دقیقه‌ی دیگه.")
        except GameError as exc:
            messages.error(request, str(exc))
        return redirect("panel:shop")
    return render(request, "panel/shop.html", {"page": "shop", "prices": shop.prices(), "minimum": botconfig.get_buy_min()})


@staff_member_required(login_url="panel:login")
def offers_panel(request):
    """«پک‌ها و افرها»: every offer, shop item and pack as a card whose numbers are edited in place."""
    from game import itemshop, purchase
    from panel import shop

    if request.method == "POST":
        action, pk = _post_action(request), _int(request, "id")
        at = f"{'pack' if 'pack' in action else 'item'}-{pk}"
        try:
            if action == "quick_item":
                messages.success(request, f"«{shop.quick_item(pk, request.POST).title}» ذخیره شد.")
            elif action == "quick_pack":
                messages.success(request, f"«{shop.quick_pack(pk, request.POST)['title']}» ذخیره شد.")
            elif action == "toggle_item":
                messages.success(request, "افر روشن شد." if itemshop.toggle_item(pk) else "افر خاموش شد.")
            elif action == "toggle_pack":
                messages.success(request, "پک روشن شد." if purchase.toggle_pack(pk)["active"] else "پک خاموش شد.")
            elif action == "copy_item":
                item = shop.copy_item(pk)
                messages.success(request, "کپی ساخته شد و خاموشه. تغییرش بده و روشنش کن.")
                return redirect("panel:offer_item", item.pk)
            elif action == "delete_item":
                itemshop.delete_item(pk)
                messages.success(request, "افر پاک شد.")
            elif action == "delete_pack":
                purchase.delete_pack(pk)
                messages.success(request, "پک پاک شد.")
        except GameError as exc:
            messages.error(request, str(exc))
        return redirect(reverse("panel:offers") + f"#{at}")

    rows = shop.offers()
    groups = [("all", "همه", len(rows))] + [(k, label, sum(o["group"] == k for o in rows)) for k, label in shop.GROUPS]
    return render(request, "panel/offers.html", {
        "page": "offers", "offers": rows, "groups": [g for g in groups if g[2] or g[0] == "all"],
        "on": sum(o["active"] for o in rows), "halls": shop.halls(),
    })


@staff_member_required(login_url="panel:login")
def offer_item(request, pk: int):
    """The full form of one offer or shop item (0 = a new one)."""
    from bio_lab.models import ShopItem
    from panel import shop

    item = None
    if request.method == "POST":
        try:
            row = shop.save_item(pk, request.POST, _local_dt(request.POST.get("offer_ends_at")))
            messages.success(request, f"«{row.title}» ذخیره شد.")
            return redirect(reverse("panel:offers") + f"#item-{row.pk}")
        except GameError as exc:
            messages.error(request, str(exc))
            item = {**request.POST.dict(), "id": pk, "is_active": request.POST.get("active") != "0"}   # what was typed stays
    elif pk:
        item = ShopItem.objects.filter(pk=pk).values().first()
        if item is None:
            messages.error(request, "این افر پیدا نشد.")
            return redirect("panel:offers")
        ends = item["offer_ends_at"]
        item["offer_ends_at"] = timezone.localtime(ends).strftime("%Y-%m-%dT%H:%M") if ends else ""
        item["contents"] = item.pop("contents_json")
    else:
        item = {"id": 0, "is_active": True, "offer_period_limit": 1, "offer_cadence": "daily", "contents": json.dumps(shop.STARTER)}
    try:
        contents = json.loads(item.get("contents") or "[]")
    except ValueError:
        contents = []
    return render(request, "panel/offer_item.html", {
        "page": "offers", "i": item, "contents": contents, "kinds": shop.content_kinds(), "cadences": shop.CADENCES,
        "arts": shop.ART_LABELS.items(), "halls": shop.halls(),
    })


@staff_member_required(login_url="panel:login")
def offer_pack(request, pk: int):
    """The form of one fixed gold / diamond / DNA pack (0 = a new one)."""
    from bio_lab.models import PurchasePack
    from panel import shop

    if request.method == "POST":
        try:
            row = shop.save_pack(pk, request.POST)
            messages.success(request, f"پک «{row['title']}» ذخیره شد.")
            return redirect(reverse("panel:offers") + f"#pack-{row['id']}")
        except GameError as exc:
            messages.error(request, str(exc))
            pack = {**request.POST.dict(), "id": pk}
    else:
        pack = PurchasePack.objects.filter(pk=pk).values().first() if pk else {"id": 0}
        if pack is None:
            messages.error(request, "این پک پیدا نشد.")
            return redirect("panel:offers")
    return render(request, "panel/offer_pack.html", {"page": "offers", "p": pack})


# --- black market auctions -------------------------------------------------


@staff_member_required(login_url="panel:login")
def auctions(request):
    import datetime
    from bio_lab.models import BlackMarketAuction
    from game.blackmarket import settle_expired_auctions, admin_delete_auction

    if request.method == "POST":
        action = _post_action(request)
        try:
            if action == "create":
                title = (request.POST.get("title") or "").strip()
                item_type = (request.POST.get("item_type") or "diamonds").strip()
                bid_currency = (request.POST.get("bid_currency") or "coins").strip()
                min_bid = max(1, _int(request, "min_bid", 1000))
                ends_at_str = (request.POST.get("ends_at") or "").strip()

                if not title:
                    messages.error(request, "عنوان مزایده الزامی است.")
                    return redirect("panel:auctions")

                if not ends_at_str:
                    messages.error(request, "تاریخ و ساعت پایان مزایده الزامی است.")
                    return redirect("panel:auctions")

                try:
                    ends_at_dt = datetime.datetime.fromisoformat(ends_at_str)
                    if timezone.is_naive(ends_at_dt):
                        ends_at_dt = timezone.make_aware(ends_at_dt)
                except Exception:
                    messages.error(request, "فرمت تاریخ و زمان نامعتبر است.")
                    return redirect("panel:auctions")

                payload = {}
                if item_type == "diamonds":
                    payload["amount"] = _int(request, "diamonds_amount", 100)
                elif item_type in ("tickets", "biocrate_tickets"):
                    payload["amount"] = _int(request, "tickets_amount", 5)
                elif item_type in ("coins", "gold"):
                    payload["amount"] = _int(request, "coins_amount", 50000)
                elif item_type in ("dna", "material"):
                    payload["amount"] = _int(request, "dna_amount", 500)
                elif item_type == "speedup":
                    payload["minutes"] = _int(request, "speedup_minutes", 60)
                    payload["count"] = _int(request, "speedup_count", 1)
                elif item_type == "energy":
                    payload["amount"] = _int(request, "energy_amount", 50)
                elif item_type == "subscription":
                    payload["tier"] = (request.POST.get("vip_tier") or "silver").strip()
                    payload["days"] = max(1, _int(request, "vip_days", 30))
                elif item_type == "builder":
                    payload = {}
                elif item_type == "equipment":
                    payload["slot"] = (request.POST.get("equip_slot") or "weapon").strip()
                    payload["rarity"] = (request.POST.get("equip_rarity") or "epic").strip()
                    payload["level"] = _int(request, "equip_level", 1)
                    payload["name"] = (request.POST.get("equip_name") or "").strip()
                elif item_type == "egg":
                    payload["rarity"] = (request.POST.get("egg_rarity") or "legendary").strip()
                    payload["element"] = (request.POST.get("egg_element") or "fire").strip()
                    payload["level"] = max(1, _int(request, "egg_level", 1))
                    payload["minutes"] = max(0, _int(request, "egg_minutes", 0))
                elif item_type == "creature":
                    payload["rarity"] = (request.POST.get("creature_rarity") or "legendary").strip()
                    payload["star"] = max(1, min(5, _int(request, "creature_star", 3)))
                    payload["level"] = max(1, _int(request, "creature_level", 1))
                    payload["element"] = (request.POST.get("creature_element") or "fire").strip()
                    payload["name"] = (request.POST.get("creature_name") or "").strip()

                is_vip = request.POST.get("is_vip") == "1"
                if is_vip and "(VIP)" not in title:
                    title = f"{title} (VIP)"

                BlackMarketAuction.objects.create(
                    title=title,
                    item_type=item_type,
                    item_payload=payload,
                    bid_currency=bid_currency,
                    min_bid=min_bid,
                    current_bid=min_bid,
                    ends_at=ends_at_dt,
                )
                messages.success(request, f"مزایده «{title}» با موفقیت برای تاریخ و ساعت {ends_at_str} تنظیم شد.")

            elif action == "delete":
                auc_id = _int(request, "auction_id")
                ok, msg = admin_delete_auction(auc_id)
                if ok:
                    messages.success(request, msg)
                else:
                    messages.error(request, msg)

            elif action == "settle_now":
                auc_id = _int(request, "auction_id")
                auc = BlackMarketAuction.objects.filter(id=auc_id, is_settled=False).first()
                if auc:
                    auc.ends_at = timezone.now() - datetime.timedelta(seconds=1)
                    auc.save(update_fields=["ends_at"])
                    settle_expired_auctions()
                    messages.success(request, f"مزایده «{auc.title}» تسویه شد و جوایز به برنده واریز شد.")
                else:
                    messages.error(request, "مزایده یافت نشد یا قبلاً تسویه شده است.")

            elif action == "settle_all":
                c = settle_expired_auctions()
                messages.success(request, f"همه مزایده‌های منقضی شده تسویه شدند ({c} مورد).")

        except Exception as exc:
            messages.error(request, f"خطا: {exc}")
        return redirect("panel:auctions")

    now = timezone.now()
    settle_expired_auctions()

    active_auctions = BlackMarketAuction.objects.filter(is_settled=False, ends_at__gt=now).order_by("ends_at")
    settled_auctions = BlackMarketAuction.objects.filter(is_settled=True).order_by("-ends_at")[:30]
    tomorrow_midnight = (now + datetime.timedelta(days=1)).strftime("%Y-%m-%dT22:30")

    return render(
        request,
        "panel/auctions.html",
        {
            "page": "auctions",
            "active_auctions": active_auctions,
            "settled_auctions": settled_auctions,
            "now": now,
            "default_ends_at": tomorrow_midnight,
        },
    )


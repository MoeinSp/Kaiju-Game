"""Re-engagement push notifications — the bot's only *proactive* outbound path.

Everything else in this game is pull-based (the player opens the bot). This module
lets the bot reach back out: "your egg hatched", "you were raided", "your energy
is full". Those DMs are the single biggest retention lever a Telegram game has.

Design:

* A periodic job (bot/handlers/notify.py, driven by PTB's JobQueue) calls
  ``collect_due()`` every few minutes. That's a *sync* function: it queries the
  ORM for everything that just became notifiable, marks each one notified inside
  one transaction, and returns a list of ``(user_id, text)`` for the async job to
  send. Marking-before-send means a failed send (blocked bot) is simply lost
  rather than resent forever — the anti-spam bias is deliberate.
* Every event carries its own ``notified`` flag so nothing fires twice. Energy is
  the exception (no per-event row): it re-arms whenever the collector sees the
  player below full again, so the "energy full" DM fires once per drain/refill.
* ``notifications_on`` on the player is the master opt-out; a blocked-bot error is
  turned into an opt-out by the sender so we stop DMing someone who left.

Kept deliberately conservative: raids only notify within a short recent window (so
first run after deploy doesn't replay a player's whole raid history), and the
daily "come back" nudge is once a day, only in an evening window, and only for
players who were active in the last few days.
"""

from __future__ import annotations

import datetime
import html
import types

from django.db import transaction
from django.utils import timezone

from bio_lab.models import ArenaChest, AttackLog, BreedingJob, BuildingUpgrade, Egg, User
from bio_lab.repository import lab_display
from game import constants
from game.daily import today_str
from game.energy import _synced_energy_and_anchor, get_max_energy

# raids older than this are marked notified WITHOUT sending — avoids replaying
# history the first time the job runs (or after any downtime)
RAID_NOTIFY_WINDOW = datetime.timedelta(hours=2)


def defense_report_text(attacker_name: str, attacker_power: int, attacker_won: bool,
                        loot: int = 0, cup_change: int = 0, attacker_alliance: str | None = None,
                        loot_dna: int = 0, group_title: str | None = None, group_link: str | None = None,
                        defender_creature: str | None = None) -> str:
    """The 'you were attacked' DM body — shared by the immediate send (fired the
    instant a raid resolves) and the periodic catch-up job, so both read identically.
    The title names the attacker and every fact has its own line (owner, 2026-12-01). The names
    come HTML-escaped already (lab_display / AttackLog.attacker_label). A successful attacker
    loots gold and دی‌ان‌ای; either way the defender's cup swings, so both are shown."""
    cup_change = int(cup_change or 0)
    if attacker_won:
        lines = [f"⚔️ <b>{attacker_name} به آزمایشگاهت حمله کرد!</b>"]
    else:
        lines = [f"🛡 <b>{attacker_name} بهت حمله کرد ولی دفاعت موفق بود!</b>"]
    lines += ["", f"🏭 مهاجم: <b>{attacker_name}</b>"]
    lines.append(f"🤝 اتحاد: <b>{attacker_alliance}</b>" if attacker_alliance else "🚫 بدون اتحاد")
    if attacker_power:
        lines.append(f"💪 قدرت: <b>{attacker_power:,}</b>")
    if group_title is not None:  # a group «اتک» — say which group
        name = html.escape(group_title or "بی‌نام")
        name = f'<a href="{group_link}">{name}</a>' if group_link else name
        lines.append(f"📍 محل حمله: گروه «<b>{name}</b>»")
    if defender_creature:  # arena: who of your «تیم دفاع» fought
        lines.append(f"🛡 مدافع تو: <b>{html.escape(defender_creature)}</b>")
    result = []
    if attacker_won:
        if loot:
            result.append(f"💰 <b>{loot:,}</b> طلا غارت شد.")
        if loot_dna:
            result.append(f"🧬 <b>{loot_dna:,}</b> دی‌ان‌ای غارت شد.")
        if cup_change:
            result.append(f"🏆 <b>{abs(cup_change)}</b> کاپ از دست دادی.")
    elif cup_change:
        result.append(f"🏆 <b>+{cup_change}</b> کاپ گرفتی.")
    if result:
        lines += ["", *result]
    return "\n".join(lines)


# the once-a-day "your daily reward is waiting" nudge only fires in this local-hour
# window (Asia/Tehran) and only for players seen within this many days
NUDGE_HOUR_START = 18
NUDGE_HOUR_END = 22
NUDGE_ACTIVE_WITHIN_DAYS = 5


def _date_str_days_ago(days: int) -> str:
    return (timezone.localtime(timezone.now()) - datetime.timedelta(days=days)).strftime("%Y-%m-%d")


def collect_immediate_levelups() -> list[tuple]:
    """Drain the in-memory level-up queue (filled by lab.add_lab_xp the instant a level
    rose) and build the DM items for each user — for the per-update immediate sender.
    Sync/ORM context (run via run_db). Idempotent: _lab_levelup_item bumps
    lab_level_notified, so a user already handled by the 5-min poll yields nothing."""
    from game import lab, story

    out = []
    for uid in lab.drain_levelup_ids():
        user = User.objects.filter(id=uid).first()
        if user is None or story.bot_guided_step(user) is not None:   # see lab_level_news
            continue
        try:
            item = _lab_levelup_item(user)
        except Exception:  # noqa: BLE001
            item = None
        if item is not None:
            out.append(item)
    return out


def lab_level_news(user) -> int | None:
    """The lab level a newcomer reached since the last «آفرین» card (bot/handlers/lesson.py tells it there;
    as a message of its own it came between a tap and its result), None = no news."""
    from game import lab

    current, seen = lab.lab_level(user), user.lab_level_notified or 0
    if current != seen:
        user.lab_level_notified = current
        user.save(update_fields=["lab_level_notified"])
    return current if 0 < seen < current else None


def _lab_levelup_item(user):
    """Return a («🎉 level up») notification tuple for `user` if their lab level rose
    since we last congratulated them, else None. Marks it handled (bumps
    lab_level_notified). Item shape: (id, text, "lab_unlock", features) where features is
    a list of (emoji_key, label, menu_action) for the keyboard.

    A brand-new/uninitialised row (lab_level_notified == 0) is seeded silently to the
    current level so existing high-level players aren't spammed on first scan."""
    from game import lab
    from game.emoji import get_emoji

    current = lab.lab_level(user)
    seen = user.lab_level_notified or 0
    if seen == 0:  # uninitialised — seed silently, never notify for the starting level
        user.lab_level_notified = current
        user.save(update_fields=["lab_level_notified"])
        return None
    if current <= seen:
        return None

    crossed = lab.milestones_between(seen, current)
    user.lab_level_notified = current
    user.save(update_fields=["lab_level_notified"])
    if not user.notifications_on:
        return None

    # merge every feature opened across the crossed levels (cap the keyboard size)
    features: list[tuple[str, str, str]] = []
    for _lvl, feats in crossed:
        features.extend(feats)
    features = features[:6]

    gained = current - seen
    if gained > 1:
        # several levels at once (e.g. a big XP batch, or the poll coalesced them) —
        # one message that says how many, and lists everything opened across them.
        lines = [
            f"{get_emoji('lab')} <b>🎉 {gained} سطح ارتقا پیدا کردی!</b>",
            f"🔬 سطح آزمایشگاه: <b>{seen}</b> ⬅️ <b>{current}</b>",
        ]
    else:
        lines = [
            f"{get_emoji('lab')} <b>سطح آزمایشگاه {current}!</b>",
            "🔬 آزمایشگاهت یه پله قوی‌تر شد. 🎉",
        ]
    if features:
        lines += ["", "🔓 <b>این‌ها برات باز شد:</b>"]
        for emoji_key, label, _action in features:
            lines.append(f"{get_emoji(emoji_key)} {label}")
    nxt = lab.next_milestone_level(current)
    if nxt is not None:
        lines += ["", "──────────────", f"🗺 قابلیت بعدی توی سطح <b>{nxt}</b> باز می‌شه."]
    return (user.id, "\n".join(lines), "lab_unlock", features)


def collect_due() -> list[tuple[int, str]]:
    """Find every due notification, mark it sent, and return (user_id, text) pairs.

    Runs in sync/ORM context (via run_db); the async caller does the sending."""
    now = timezone.now()
    out: list[tuple[int, str]] = []

    with transaction.atomic():
        # ── eggs ready to hatch ───────────────────────────────────────────────
        for egg in Egg.objects.filter(notified=False, finishes_at__lte=now).select_related("owner"):
            if egg.owner.notifications_on:
                out.append((egg.owner_id, "🐣 <b>یه تخم توی غار هیولا سر باز کرد!</b> برو ببین چی ازش دراومد.", "cave"))
            egg.notified = True
            egg.save(update_fields=["notified"])

        # ── cave mating finished (go lay the egg) ─────────────────────────────
        for job in BreedingJob.objects.filter(notified=False, finishes_at__lte=now).select_related("owner"):
            if job.owner.notifications_on:
                out.append((job.owner_id, "💞 <b>جفت‌گیری توی غار تموم شد!</b> برو تخم رو بردار تا والدها آزاد شن.", "cave"))
            job.notified = True
            job.save(update_fields=["notified"])

        # ── world boss (spawn / settle), weekend tournament, festival payout ───
        # Each in its own savepoint: a failure in one must not roll back the rest.
        for _tick in ("worldboss", "tournament", "festival", "announce", "autogift"):
            try:
                with transaction.atomic():
                    if _tick == "worldboss":
                        from game import worldboss

                        out.extend(worldboss.tick())
                    elif _tick == "tournament":
                        from game import tournament

                        out.extend(tournament.tick())
                    elif _tick == "announce":
                        from game import announce

                        out.extend(announce.tick())
                    elif _tick == "autogift":
                        from game import autogift

                        out.extend(autogift.tick())
                    else:
                        from game import festival

                        out.extend(festival.tick())
            except Exception:  # noqa: BLE001
                import logging

                logging.exception("%s tick failed", _tick)

        # ── dispatch mission finished ─────────────────────────────────────────
        from game import dispatch

        out.extend(dispatch.collect_finished_notifications())

        # ── building upgrade finished ─────────────────────────────────────────
        for up in BuildingUpgrade.objects.filter(notified=False, finishes_at__lte=now).select_related(
            "owner", "building"
        ):
            if up.owner.notifications_on:
                label = constants.BUILDING_LABELS.get(up.building.building_type, "ساختمونت")
                out.append((up.owner_id, f"🏗 <b>ارتقای {label} تموم شد!</b> برو جمعش کن و بعدی رو بساز.", "buildings"))
            up.notified = True
            up.save(update_fields=["notified"])

        # ── you were raided (recent only) ─────────────────────────────────────
        cutoff = now - RAID_NOTIFY_WINDOW
        for log in AttackLog.objects.filter(defender_notified=False, defender__isnull=False).select_related(
            "defender", "attacker"
        ):
            if log.defender.notifications_on and log.created_at >= cutoff:
                attacker_name = log.attacker_label or (
                    lab_display(log.attacker) if log.attacker_id and log.attacker else "یه مهاجم"
                )
                # AttackLog.cup_delta is the ATTACKER's swing; the defender's is the
                # opposite when they lost, and the same magnitude gained when they won.
                defender_cup_change = -log.cup_delta if log.attacker_won else abs(log.cup_delta)
                attacker_alliance = (
                    log.attacker.alliance.name if (log.attacker_id and log.attacker and log.attacker.alliance_id)
                    else None
                )
                text = defense_report_text(
                    attacker_name, log.attacker_power, log.attacker_won, log.loot_gold, defender_cup_change,
                    attacker_alliance=attacker_alliance,
                    loot_dna=getattr(log, "loot_dna", 0),
                )
                # only an attack that beat the defence can be revenged (game/arena.py)
                revengeable = not log.is_fake_defender and log.attacker_id and log.attacker_won and not log.from_group
                # 4th element = the attacker's user id, for a «🔍 جزییات حریف» button
                # on the defense report (defrep_opp:<id>).
                if revengeable:
                    out.append((log.defender_id, text, f"arena_revenge:{log.id}", log.attacker_id))
                else:
                    out.append((log.defender_id, text, None, log.attacker_id))
            log.defender_notified = True
            log.save(update_fields=["defender_notified"])

        # ── energy full (once per drain/refill cycle) ─────────────────────────
        # Light rows instead of full User objects, relics for everyone in one query, and a
        # write / full load only for a player whose state really changed (2026-11-11: the
        # old per-player loop took 75s+ of a 2-core box for ~8k players every 5 minutes).
        from game import relics, story
        from game.lab import level_for_xp

        rows = [types.SimpleNamespace(**r) for r in User.objects.filter(notifications_on=True).values(
            "id", "energy", "energy_updated_at", "energy_full_notified",
            "subscription_tier", "subscription_until", "lab_xp", "lab_level_notified", "story_step", "created_at", "coach_seen")]
        relics.prewarm(r.id for r in rows)
        from game.fairplay import just_started_q

        started = set(User.objects.filter(just_started_q(), notifications_on=True).values_list("id", flat=True))
        for user in rows:
            current, _ = _synced_energy_and_anchor(user)
            max_en = get_max_energy(user)
            if current >= max_en and not user.energy_full_notified and user.id not in started:
                bar = "■" * 10
                energy_text = (
                    "⚡️ <b>مخازن انرژی تکمیل شد!</b>\n"
                    f"🔋 وضعیت انرژی: [{bar}] 100% ({max_en}/{max_en})\n"
                    "──────────────\n"
                    "⚔️ هیولایت به اوج توان بازگشته و تشنه نبرد است!\n"
                    "غنیمت‌های آرنا و شکارهای تازه منتظرند؛ همین حالا قلمروات را گسترش بده."
                )
                # 3rd element "arena" tells notify_job to hang an «آرنا» button under it
                out.append((user.id, energy_text, "arena"))
                User.objects.filter(id=user.id).update(energy_full_notified=True)
            elif current < max_en and user.energy_full_notified:
                User.objects.filter(id=user.id).update(energy_full_notified=False)

            # ── lab level-up (congratulate + show what opened up) ──────────────
            seen = user.lab_level_notified or 0
            if seen and level_for_xp(user.lab_xp) <= seen:
                continue   # nothing new — skip loading the full player
            if story.bot_guided_step(user) is not None:
                continue   # in the tutorial it came between a tap and its result; the «آفرین» card tells it
            try:
                full = User.objects.filter(id=user.id).first()
                item = _lab_levelup_item(full) if full is not None else None
                if item is not None:
                    out.append(item)
            except Exception:  # noqa: BLE001 — a level-up hiccup must not drop the whole batch
                pass

        # ── «تقویم تازه‌وارد» reminder (today's gift is waiting) ─────────────
        try:
            from game import newbie

            out.extend(newbie.collect_reminders())
            out.extend(newbie.collect_eggs())
        except Exception:  # noqa: BLE001 — a reminder hiccup must not drop the batch
            pass

        # ── «افزودن ربات به گروه»: the adder's real-player steps ──────────────
        try:
            from game import group_growth

            out.extend(group_growth.collect_adder_rewards())
        except Exception:  # noqa: BLE001
            pass

        # ── referral rewards (friend crossed the milestone → pay both) ────────
        from game import referral

        out.extend(referral.collect_rewards())

        # ── weekly alliance war settlement (top alliance's treasury bonus) ────
        from game import alliance

        out.extend(alliance.settle_war_if_needed())

        # ── one-day alliance wars whose 24h is up ─────────────────────────────
        out.extend(alliance.settle_due_wars())

        # ── «سرم آماده‌ست» (opt-in in the serum lab) ─────────────────────────
        from game import serums

        out.extend(serums.due_pings(now))

        # ── arena chests ready to open ────────────────────────────────────────
        from game.arena_chests import ARENA_CHEST_TIERS, advance_user_chests
        users_with_due_chests = list(
            ArenaChest.objects.filter(
                status="unlocking",
                unlock_finishes_at__lte=now,
            )
            .values_list("user_id", flat=True)
            .distinct()
        )
        for uid in users_with_due_chests:
            try:
                u = User.objects.get(id=uid)
                advance_user_chests(u)
            except Exception:
                pass

        ready_chests = ArenaChest.objects.filter(
            status="ready",
            notified=False,
        ).select_related("user")
        for chest in ready_chests:
            chest.notified = True
            chest.save(update_fields=["notified"])
            if chest.user.notifications_on:
                tier_cfg = ARENA_CHEST_TIERS.get(chest.chest_type, ARENA_CHEST_TIERS["silver"])
                text = (
                    f"🎁 <b>جعبه آرنا شما آماده باز کردنه!</b>\n\n"
                    f"✨ <b>{tier_cfg['name']}</b> (جایگاه {chest.slot}) آنلاک شد. وقتشه که بازش کنی و موجودات و غنایمش رو برداری!"
                )
                out.append((chest.user_id, text, "arena_chest_ready", (chest.id, chest.chest_type)))

        # ── 10:00 AM daily reminder for uncollected free bronze/silver boxes ──
        local_hour = timezone.localtime(now).hour
        FREE_BOX_NUDGE_HOUR = 10
        if local_hour >= FREE_BOX_NUDGE_HOUR:
            today = today_str()
            from game.lootbox import can_claim_free_diamond_box
            active_cutoff = _date_str_days_ago(7)
            box_candidates = User.objects.filter(
                notifications_on=True,
                last_login_day__gte=active_cutoff,
            ).exclude(last_free_box_nudge_day=today)
            for u in box_candidates:
                can_bronze = can_claim_free_diamond_box(u, "bronze")
                can_silver = can_claim_free_diamond_box(u, "silver")
                if can_bronze or can_silver:
                    boxes = []
                    unclaimed_tiers = []
                    if can_bronze:
                        boxes.append("برنزی 🥉")
                        unclaimed_tiers.append("bronze")
                    if can_silver:
                        boxes.append("نقره‌ای 🥈")
                        unclaimed_tiers.append("silver")
                    box_str = " و ".join(boxes)
                    nudge_text = (
                        f"🎁 <b>باکس هیولای رایگان امروزت آماده باز کردنه!</b>\n\n"
                        f"امروز هنوز باکس <b>{box_str}</b> رایگانت رو باز نکردی! همین الان بازش کن و موجودات جدید رو به دست بیار:"
                    )
                    out.append((u.id, nudge_text, "free_box_reminder", unclaimed_tiers))
                u.last_free_box_nudge_day = today
                u.save(update_fields=["last_free_box_nudge_day"])

        # ── daily "come back" nudge (evening window, recently-active only) ────
        if NUDGE_HOUR_START <= local_hour < NUDGE_HOUR_END:
            today = today_str()
            active_cutoff = _date_str_days_ago(NUDGE_ACTIVE_WITHIN_DAYS)
            candidates = User.objects.filter(
                notifications_on=True,
                last_login_day__isnull=False,
                last_login_day__gte=active_cutoff,  # seen in the last few days
            ).exclude(last_login_day=today).exclude(last_nudge_day=today)
            for user in candidates:
                out.append(
                    (user.id, "🎁 <b>جایزه‌ی روزانه و گردونه‌ی شانست منتظرن!</b> یه سر بزن و استریکت رو نگه دار.", "nudge")
                )
                user.last_nudge_day = today
                user.save(update_fields=["last_nudge_day"])

    return out


def set_notifications(user: User, on: bool) -> None:
    user.notifications_on = on
    user.save(update_fields=["notifications_on"])

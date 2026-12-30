"""«👹 غول سرگردان» — a server-wide boss that shows up at fixed times each day for 30 minutes.

Everyone fights the SAME boss (shared HP), each player has a few hits per boss, and if
the server brings it down together every participant is rewarded. It's the «come now»
moment of the day: short, collective, and usable by a solo player with no alliance.

How it runs:

* The boss comes at FIXED daily times (WorldBossState.spawn_times, Asia/Tehran, set from
  the admin panel; default 15:00 and 21:00). A 20-second bot job calls spawn_due() so the
  boss is up on the minute, then DMs recently-active players. The 5-minute notification
  job calls tick() to settle finished bosses (reward DMs) and as a fallback spawner.
* A hit costs 1 energy. Damage = the active creature's power (the same number every card
  shows), ×1.20 with the element advantage over the boss — the game's one element rule.
  No random swing (removed 2026-10-16): equal power always deals equal damage, and a tie
  on the leaderboard goes to whoever hit first. Each hit pays gold + دی‌ان‌ای on the spot.
* When HP reaches 0 the boss is DEAD; when the window ends it ESCAPES. Either way tick()
  settles it ONCE and pays everyone who hit it by how much of its HP the SERVER dealt
  (MILESTONES: a chest at 25%, another at 50%, another at 75%; a kill adds diamonds for
  all). The top three damage dealers get diamonds either way — more on a kill.
* HP follows a simple ladder per time window (_next_hp): killed → the next boss of that
  window is HP_STEP stronger, escaped → HP_STEP weaker, always a round number. So it
  hovers around what the server can just about kill. The very first boss of a window (or
  one far below what the players online could deal) is seeded from server_potential.
"""

from __future__ import annotations

import datetime
import math
import random

from django.db import transaction
from django.db.models import Count, F, Sum
from django.utils import timezone

from bio_lab.models import ActivityHour, Creature, User, WorldBoss, WorldBossHit, WorldBossState
from bio_lab.repository import get_active_creature, lab_display, lock_row
from game import constants
from game.creature import GameError, creature_power

DURATION_MINUTES = 30
HITS_PER_PLAYER = 3
ENERGY_COST = 1
# fixed daily spawn times (game timezone) when the admin hasn't set any
DEFAULT_SPAWN_TIMES = ((15, 0), (21, 0))  # 3 عصر و ۹ شب تهران
MAX_SPAWN_TIMES = 6
# only players seen this recently are told a boss appeared (no DM storm to dead accounts)
ANNOUNCE_ACTIVE_DAYS = 3

# reward per hit: the engine's «worldboss» prize (game/rewards.py) for the damage dealt (≈ the
# creature's power), about two hunts — the boss comes twice a day and people wait for it.

# first boss ever / fallback when there is nothing to go on
DEFAULT_HP = 120_000
MIN_HP = 60_000
# HP ladder: each boss is this much stronger than the last one of its window if that one
# was killed, this much weaker if it escaped (owner's rule, 2026-10-08).
HP_STEP = 0.05
# Seed only: with no earlier boss in the window — or one killed while far below what the
# players online could deal — start from server_potential × turnout ÷ target share.
TARGET_DAMAGE_SHARE = 0.50
DEFAULT_TURNOUT = 0.65
SEED_CATCHUP = 0.40          # a killed boss under this share of the estimate jumps to the estimate
POTENTIAL_MIN_PLAYERS = 10   # fewer online players than this → not a usable sample

# end-of-fight rewards for EVERY participant, by the share of HP the server dealt — each
# milestone reached adds its chest (so 50% pays the silver AND the golden one)
MILESTONES = ((0.25, "silver"), (0.50, "golden"), (0.75, "magical"))
KILL_DIAMONDS_ALL = 10            # a kill: these on top, for everyone
TOP3_DIAMONDS = (50, 30, 20)      # top damage dealers when it is killed
TOP3_DIAMONDS_ESCAPED = (25, 15, 10)   # …and when it escapes
KILLER_DIAMONDS = 10              # whoever landed the last hit
FULL_HITS_SPEEDUP_MINUTES = 15    # a speed-up card for spending all HITS_PER_PLAYER hits

BOSS_NAMES = (
    "گورزیلای خاکستر", "اژدهای مه‌گرفته", "غول صخره‌شکن", "کراکن اعماق", "ققنوس سیاه",
    "دیو طوفان", "هیولای بلورین", "غول آذرخش", "مار کوه‌خوار", "شبح باتلاق",
)


def _state() -> WorldBossState:
    state, _ = WorldBossState.objects.get_or_create(id=1)
    return state


def parse_times(text: str) -> list[tuple[int, int]]:
    """«17:00, 21:30» / «17 21» / «۱۷:۳۰» → [(17, 0), (21, 30)], sorted. Raises GameError
    on anything else, or when two bosses would overlap (each one stays DURATION_MINUTES)."""
    import re

    text = (text or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٫،", "0123456789.,"))
    tokens = [t for t in re.split(r"[\s,،و\-]+", text) if t]
    times = set()
    for tok in tokens:
        m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{1,2}))?", tok)
        if not m:
            raise GameError(f"«{tok}» ساعت نیست. مثل 17:00 یا 21 بنویس.")
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if h > 23 or mi > 59:
            raise GameError(f"«{tok}» ساعت درستی نیست.")
        times.add((h, mi))
    if not times:
        raise GameError("حداقل یه ساعت بفرست، مثلاً 15:00 21:00")
    if len(times) > MAX_SPAWN_TIMES:
        raise GameError(f"حداکثر {MAX_SPAWN_TIMES} غول در روز.")
    out = sorted(times)
    mins = [h * 60 + mi for h, mi in out]
    gaps = [b - a for a, b in zip(mins, mins[1:])] + [mins[0] + 1440 - mins[-1]]
    if len(out) > 1 and min(gaps) < DURATION_MINUTES:
        raise GameError(f"فاصله‌ی دو غول باید حداقل {DURATION_MINUTES} دقیقه باشه (هر غول {DURATION_MINUTES} دقیقه می‌مونه).")
    return out


def _times_text(times) -> str:
    return ",".join(f"{h:02d}:{m:02d}" for h, m in times)


def format_times(times=None) -> str:
    """«17:00 و 21:00» for the screens."""
    times = times if times is not None else spawn_times()
    parts = [f"{h:02d}:{m:02d}" for h, m in times]
    return parts[0] if len(parts) == 1 else "، ".join(parts[:-1]) + " و " + parts[-1]


def spawn_times(state: WorldBossState | None = None) -> list[tuple[int, int]]:
    state = state or _state()
    try:
        return parse_times(state.spawn_times)
    except GameError:
        return list(DEFAULT_SPAWN_TIMES)


def set_spawn_times(text: str) -> list[tuple[int, int]]:
    """Admin panel: store new daily times and re-plan the next boss (a boss that is up now
    keeps its fight)."""
    times = parse_times(text)
    with transaction.atomic():
        state = WorldBossState.objects.select_for_update().get(id=_state().id)
        state.spawn_times = _times_text(times)
        state.next_spawn_at = _next_spawn_after(timezone.now(), times=times)
        state.save(update_fields=["spawn_times", "next_spawn_at"])
    return times


def _next_spawn_after(now: datetime.datetime, new_window: bool = False, times=None) -> datetime.datetime:
    """The first fixed spawn time strictly after `now`. (`new_window` is kept for old
    callers: right after a spawn `now` is past that time, so the next one is picked anyway.)"""
    times = times if times is not None else spawn_times()
    local = timezone.localtime(now)
    for day_offset in range(0, 3):
        day = (local + datetime.timedelta(days=day_offset)).date()
        for h, m in times:
            at = timezone.make_aware(datetime.datetime.combine(day, datetime.time(h, m)), local.tzinfo)
            if at > local:
                return at
    return local + datetime.timedelta(hours=6)


def _on_schedule(moment: datetime.datetime, times) -> bool:
    local = timezone.localtime(moment)
    return (local.hour, local.minute) in times and local.second == 0


def current_boss() -> WorldBoss | None:
    """The boss that can be hit right now, if any."""
    return (
        WorldBoss.objects.filter(status=WorldBoss.ACTIVE, expires_at__gt=timezone.now())
        .order_by("-id").first()
    )


def last_boss() -> WorldBoss | None:
    return WorldBoss.objects.order_by("-id").first()


def next_spawn_at() -> datetime.datetime | None:
    """The next boss for the screens. A stored time that is past or off the fixed schedule
    (left from the old random windows, before the spawn job re-plans it) is replaced by
    the schedule's own next time, so a screen never shows a wrong hour."""
    state = _state()
    times = spawn_times(state)
    now = timezone.now()
    due = state.next_spawn_at
    if due is None or due <= now or not _on_schedule(due, times):
        return _next_spawn_after(now, times=times)
    return due


def _window_of(moment: datetime.datetime, times=None) -> int:
    """Index of the daily spawn time a moment belongs to (the nearest one) — the HP ladder
    keeps one line per time, since the evening crowd is much bigger than the afternoon one."""
    times = times if times is not None else spawn_times()
    local = timezone.localtime(moment)
    mins = local.hour * 60 + local.minute

    def dist(i):
        d = abs(mins - (times[i][0] * 60 + times[i][1]))
        return min(d, 1440 - d)

    return min(range(len(times)), key=dist)


def potential_damage(boss: WorldBoss) -> int:
    """What the players who showed up for `boss` could have dealt with ALL their hits:
    (damage per hit) × fighters × HITS_PER_PLAYER. A boss that died early cut the fight
    short, so the damage actually dealt (= its HP) says nothing about what the server can
    do — that was the old sizing bug: 80% of «damage dealt» shrank the boss every time it
    was killed (120k → 96k → 77k → 61k → 60k) instead of growing it."""
    agg = WorldBossHit.objects.filter(boss=boss, hits__gt=0).aggregate(d=Sum("damage"), h=Sum("hits"), n=Count("id"))
    if not agg["h"]:
        return 0
    return int(agg["d"] / agg["h"] * agg["n"] * HITS_PER_PLAYER)


def _online_ids(moment: datetime.datetime) -> set[int]:
    """Players who used the bot's private chat in the hour of `moment` or the one before."""
    local = timezone.localtime(moment)
    prev = local - datetime.timedelta(hours=1)
    ids: set[int] = set()
    for t in (local, prev):
        ids.update(ActivityHour.objects.filter(day=t.strftime("%Y-%m-%d"), hour=t.hour, private=True)
                   .values_list("user_id", flat=True))
    return ids


def server_potential(moment: datetime.datetime | None = None) -> int:
    """The damage the players online around `moment` would deal if EVERY one of them spent
    all their hits: Σ active-creature power × HITS_PER_PLAYER. Unlike the damage dealt to a
    past boss this isn't cut short by the boss dying — the old sizing only ever saw the
    10–17 strongest players who got their hits in first, while 55–95 were online.
    0 when the sample is too small to mean anything."""
    from game.equipment import equipped_items_map

    moment = moment or timezone.now()
    ids = _online_ids(moment)
    if len(ids) < POTENTIAL_MIN_PLAYERS:   # e.g. the metrics rows of this hour aren't flushed yet
        ids = _online_ids(moment - datetime.timedelta(days=1))
    if len(ids) < POTENTIAL_MIN_PLAYERS:
        return 0
    creatures = list(Creature.objects.filter(owner_id__in=ids, is_active=True))
    gear = equipped_items_map(creatures)
    return int(sum(creature_power(c, gear.get(c.id, [])) for c in creatures) * HITS_PER_PLAYER)


def round_hp(hp: float) -> int:
    """A boss's HP is always a round number (nearest 5,000; 1,000 for small ones)."""
    step = 5_000 if hp >= 200_000 else 1_000
    return max(MIN_HP, int(round(hp / step)) * step)


def _next_hp(now: datetime.datetime | None = None) -> int:
    """The ladder: the last boss of the SAME time window (the evening crowd is much bigger
    than the noon one) × (1 + HP_STEP) if it was killed, × (1 − HP_STEP) if it escaped,
    rounded. Seeded from server_potential when the window has no boss yet, or when the
    killed one was far too small for the players who are online now."""
    now = now or timezone.now()
    times = spawn_times()
    window = _window_of(now, times)
    last = next((b for b in WorldBoss.objects.exclude(status=WorldBoss.ACTIVE).order_by("-id")[:12]
                 if _window_of(b.spawned_at, times) == window), None)
    potential = server_potential(now)
    estimate = potential * DEFAULT_TURNOUT / TARGET_DAMAGE_SHARE if potential > 0 else 0
    if last is None:
        return round_hp(estimate or DEFAULT_HP)
    if last.status == WorldBoss.DEAD:
        hp = last.max_hp * (1 + HP_STEP)
        if last.max_hp < estimate * SEED_CATCHUP:
            hp = estimate
    else:
        hp = last.max_hp * (1 - HP_STEP)
    return round_hp(hp)


def _spawn(now: datetime.datetime, due: datetime.datetime | None = None) -> WorldBoss:
    """`due` = the scheduled time: the fight ends DURATION_MINUTES after it, as the panel said."""
    hp = _next_hp(now)
    return WorldBoss.objects.create(
        name=random.choice(BOSS_NAMES),
        element=constants.random_element(),
        max_hp=hp,
        current_hp=hp,
        expires_at=(due or now) + datetime.timedelta(minutes=DURATION_MINUTES),
    )


def my_entry(boss: WorldBoss, user: User) -> WorldBossHit | None:
    return WorldBossHit.objects.filter(boss=boss, user=user).first()


def leaderboard(boss: WorldBoss, limit: int = 5) -> list[dict]:
    rows = WorldBossHit.objects.filter(boss=boss, damage__gt=0).select_related("user").order_by("-damage", "id")[:limit]
    return [{"rank": i, "name": lab_display(r.user), "damage": r.damage, "user_id": r.user_id}
            for i, r in enumerate(rows, start=1)]


def hit_reward(damage: int) -> tuple[int, int]:
    from game.rewards import Calc

    calc = Calc(damage)
    return max(1, calc.gold("worldboss")), max(1, calc.dna("worldboss"))


@transaction.atomic
def hit(user: User) -> dict:
    """Land one hit on the current boss. Returns what happened (damage, reward, state)."""
    from game import research
    from game.energy import spend_energy
    from game.equipment import get_equipped_items
    from game.ledger import record_gain

    lock_row(user)
    boss = (
        WorldBoss.objects.select_for_update()
        .filter(status=WorldBoss.ACTIVE, expires_at__gt=timezone.now()).order_by("-id").first()
    )
    if boss is None:
        raise GameError("الان غولی توی میدون نیست. منتظر غول بعدی باش.")
    creature = get_active_creature(user)
    if creature is None:
        raise GameError("اول یه هیولای فعال انتخاب کن.")
    entry, _ = WorldBossHit.objects.select_for_update().get_or_create(boss=boss, user=user)
    if entry.hits >= HITS_PER_PLAYER:
        raise GameError(f"هر {HITS_PER_PLAYER} ضربه‌ات رو به این غول زدی.")

    spend_energy(user, ENERGY_COST, "ضربه به غول")
    research.attach_research(user, creature)
    power = creature_power(creature, get_equipped_items(creature))
    advantage = constants.is_strong_against(creature.element, boss.element)
    from game import relics

    from game import serums

    # «سرم غول‌کش» is ONE hit: the toggle on the boss screen arms it, this hit spends it.
    # (A boss is 3 hits, so a player who wants it on all three picks one per hit — that is
    # what the shelf count is for, and the screen drops back to «use» right after each hit.)
    raw = (power * (constants.ELEMENT_ADVANTAGE_POWER_FACTOR if advantage else 1.0)
           * relics.mult(user, "titan_fang")    # «نیش تایتان» (dungeon relic)
           * serums.take(user, "slayer"))
    damage = max(1, min(int(round(raw)), boss.current_hp))  # overkill doesn't count

    coins, dna = hit_reward(damage)
    user.coins += coins
    user.dna_fragments += dna
    user.save(update_fields=["energy", "energy_updated_at", "coins", "dna_fragments"])
    record_gain(user, "worldboss", coins=coins, dna=dna)

    entry.hits += 1
    entry.damage += damage
    entry.save(update_fields=["hits", "damage"])
    boss.current_hp -= damage
    killed = boss.current_hp <= 0
    if killed:
        boss.current_hp = 0
        boss.status = WorldBoss.DEAD
        boss.killer = user
    boss.save(update_fields=["current_hp", "status", "killer"])
    return {
        "boss": boss, "damage": damage, "coins": coins, "dna": dna, "advantage": advantage,
        "killed": killed, "hits_left": HITS_PER_PLAYER - entry.hits, "my_damage": entry.damage,
    }


def _chest_line(c: dict) -> str:
    parts = [f"{c['coins']:,} طلا", f"{c['dna']:,} دی‌ان‌ای"]
    if c["diamonds"]:
        parts.append(f"{c['diamonds']} الماس")
    rarity = constants.RARITY_LABELS.get(c["rarity"], c["rarity"])
    if c["creature"] is not None:
        parts.append(f"هیولای {rarity} «{c['creature'].name}»")
    elif c["item"] is not None:
        parts.append(f"تجهیزات {rarity} «{c['item'].name}»")
    if c.get("seals"):
        from game.alchemy import seal_notes

        parts += seal_notes(c["seals"])
    return f"{c['emoji']} {c['name']}: " + " + ".join(parts)


@transaction.atomic
def _settle(boss_id: int) -> list[tuple]:
    """Pay the end-of-fight rewards of one finished boss, exactly once. Returns DMs."""
    from game import reward_chests

    boss = WorldBoss.objects.select_for_update().get(id=boss_id)
    if boss.settled:
        return []
    if boss.status == WorldBoss.ACTIVE:
        boss.status = WorldBoss.ESCAPED  # the window ran out
    boss.settled = True
    boss.save(update_fields=["status", "settled"])

    from game.buildings import grant_speedup_card

    entries = list(
        WorldBossHit.objects.filter(boss=boss, damage__gt=0).select_related("user").order_by("-damage", "id")
    )
    out: list[tuple] = []
    dead = boss.status == WorldBoss.DEAD
    share = 1.0 if dead else (boss.max_hp - max(0, boss.current_hp)) / max(1, boss.max_hp)
    chests = [tier for need, tier in MILESTONES if share >= need]
    top3 = TOP3_DIAMONDS if dead else TOP3_DIAMONDS_ESCAPED
    pct = round(100 * share)
    from game import constants, forge_mats

    for rank, e in enumerate(entries, start=1):
        user = User.objects.select_for_update().get(id=e.user_id)
        for tier in chests:   # given UNOPENED — the message carries an «open» button
            reward_chests.give(user, tier, "worldboss", boss.id)
        diamonds = top3[rank - 1] if rank <= len(top3) else 0
        if dead:
            diamonds += KILL_DIAMONDS_ALL
            if boss.killer_id == user.id:
                diamonds += KILLER_DIAMONDS
        if diamonds:
            User.objects.filter(pk=user.pk).update(diamonds=F("diamonds") + diamonds)
        full_hits = e.hits >= HITS_PER_PLAYER
        if full_hits:
            grant_speedup_card(user, FULL_HITS_SPEEDUP_MINUTES, count=1)
        # Phase 2 mat drip: 1 shard everyone · top 10 get 5 · #1 gets 10
        if rank == 1:
            shards = constants.EQUIP_MAT_WORLDBOSS_FIRST_SHARD
        elif rank <= 10:
            shards = constants.EQUIP_MAT_WORLDBOSS_TOP10_SHARD
        else:
            shards = constants.EQUIP_MAT_WORLDBOSS_SHARD
        forge_mats.add(user, star_shards=shards, source="worldboss")
        if not user.notifications_on:
            continue
        lines = [
            f"🏆 <b>{boss.name} از پا دراومد!</b>" if dead
            else f"💨 <b>{boss.name} فرار کرد!</b>\nسرور <code>{boss.max_hp - max(0, boss.current_hp):,}</code> از "
                 f"<code>{boss.max_hp:,}</code> جونش رو زد (<code>{pct}%</code>).",
            f"رتبه‌ی تو: <b>{rank}</b> از <code>{len(entries)}</code>",
            f"آسیب تو: <code>{e.damage:,}</code>",
        ]
        if chests:
            from game.arena_chests import ARENA_CHEST_TIERS

            names = "، ".join(f"{ARENA_CHEST_TIERS[t]['emoji']} {ARENA_CHEST_TIERS[t]['name']}" for t in chests)
            lines.append(f"🎁 جعبه‌هات: {names}")
        if diamonds:
            lines.append(f"💎 الماس: <code>{diamonds}</code>"
                         + (" (ضربه‌ی آخر مال تو بود!)" if dead and boss.killer_id == user.id else ""))
        lines.append(f"✨ خرده‌ی ستاره: <code>+{shards}</code>")
        if full_hits:
            lines.append(f"⏱ کارت سرعت {FULL_HITS_SPEEDUP_MINUTES} دقیقه‌ای (هر {HITS_PER_PLAYER} ضربه رو زدی)")
        if not dead:
            nxt = next((need for need, _tier in MILESTONES if share < need), None)
            lines.append(f"<i>برای جعبه‌ی بعدی باید <code>{math.ceil(boss.max_hp * nxt):,}</code> جونش (<code>{round(nxt * 100)}%</code>) زده می‌شد.</i>" if nxt
                         else "<i>فقط یه قدم تا از پا درآوردنش مونده بود!</i>")
        if chests:
            lines.append("\n👇 «باز کردن جعبه‌ها» رو بزن تا ببینی چی گرفتی.")
        out.append((user.id, "\n".join(lines), "worldboss_chests" if chests else "worldboss", boss.id))
    return out


def spawn_announce(boss: WorldBoss) -> list[tuple]:
    """DMs for recently-active players when a boss just appeared."""
    since = timezone.now() - datetime.timedelta(days=ANNOUNCE_ACTIVE_DAYS)
    text = (
        f"👹 <b>غول سرگردان پیدا شد!</b>\n"
        f"<b>{boss.name}</b> — عنصر {constants.element_label(boss.element)}\n"
        f"❤️ جون: <code>{boss.max_hp:,}</code> · ⏳ فقط <b>{DURATION_MINUTES} دقیقه</b> می‌مونه\n"
        f"هر نفر {HITS_PER_PLAYER} ضربه داره؛ اگه با هم از پا درش بیارید همه جعبه می‌گیرن."
    )
    recipients = User.objects.filter(
        notifications_on=True, is_banned=False, energy_updated_at__gte=since,
    ).values_list("id", flat=True)
    return [(uid, text, "worldboss") for uid in recipients]


def tick() -> list[tuple]:
    """Called from the notification job. Settles finished bosses, spawns a due one and
    returns every DM to send: (user_id, text, "worldboss")."""
    now = timezone.now()
    out: list[tuple] = []

    finished = WorldBoss.objects.filter(settled=False).exclude(
        status=WorldBoss.ACTIVE, expires_at__gt=now
    ).values_list("id", flat=True)
    for boss_id in list(finished):
        out.extend(_settle(boss_id))
    boss = spawn_due(now)
    if boss is not None:
        out.extend(spawn_announce(boss))
    return out


@transaction.atomic
def spawn_due(now: datetime.datetime | None = None) -> WorldBoss | None:
    """Spawn the boss whose fixed time has come (called every 20 s by the bot, and by tick()).
    Caller is responsible for spawn_announce() DMs when a boss is returned."""
    now = now or timezone.now()
    state = WorldBossState.objects.select_for_update().get(id=_state().id)
    times = spawn_times(state)
    due = state.next_spawn_at
    if due is None or not _on_schedule(due, times):
        # first run, or a time left over from the old random windows / changed times
        state.next_spawn_at = _next_spawn_after(now, times=times)
        state.save(update_fields=["next_spawn_at"])
        return None
    if due > now:
        return None
    boss = None
    # a time missed by a whole fight (the bot was down) is skipped, not served late
    if now < due + datetime.timedelta(minutes=DURATION_MINUTES) and current_boss() is None:
        boss = _spawn(now, due)
    state.next_spawn_at = _next_spawn_after(max(now, due), times=times)
    state.save(update_fields=["next_spawn_at"])
    return boss


def panel_state(user: User) -> dict:
    """Everything the «غول سرگردان» screen shows."""
    from game.energy import get_max_energy, sync_energy

    boss = current_boss()
    creature = get_active_creature(user)
    data = {
        "boss": boss, "next_spawn_at": next_spawn_at(), "times": format_times(), "energy": sync_energy(user),
        "max_energy": get_max_energy(user), "has_creature": creature is not None,
    }
    if boss is not None:
        entry = my_entry(boss, user)
        data.update({
            "hits_left": HITS_PER_PLAYER - (entry.hits if entry else 0),
            "my_damage": entry.damage if entry else 0,
            "top": leaderboard(boss),
            "fighters": WorldBossHit.objects.filter(boss=boss, damage__gt=0).count(),
            "seconds_left": max(0, int((boss.expires_at - timezone.now()).total_seconds())),
            "advantage": bool(creature and constants.is_strong_against(creature.element, boss.element)),
        })
        from game import serums

        data["serum"] = serums.moment(user, "slayer")   # «سرم غول‌کش»: only if the player picks it
    from game import reward_chests

    data["unopened"] = reward_chests.unopened(user, "worldboss").count()
    if boss is None:
        prev = last_boss()
        data["last"] = None if prev is None else {
            "name": prev.name, "status": prev.status,
            "fighters": WorldBossHit.objects.filter(boss=prev, damage__gt=0).count(),
        }
    return data

from django.db import transaction
import random

from django.db.models import F
from django.utils import timezone

from bio_lab.models import Creature, Group, RaidBoss, RaidDamageLog, User
from bio_lab.repository import lock_row
from game import constants

BOSS_NAMES = ["Kaiju Prime", "Terravore", "Voltiathan", "Abyssal Warden", "Chronoclast", "Magmaw", "Frostfang"]
BOSS_BASE_HP = 700
BOSS_HP_PER_LEVEL = 0.22       # +22% base HP per raid level (linear, always beatable)
BOSS_HP_RANDOM = (0.8, 1.35)   # each spawn rolls a random size in this band
BOSS_DEF_BASE = 12
BOSS_DEF_PER_LEVEL = 1         # small def growth so it never becomes unkillable
# The kill reward is the group's payoff for hours of coordinated raiding — bumped ×10
# so felling a boss feels like a real jackpot shared across everyone who fought it.
DNA_REWARD_POOL_BASE = 600
COIN_REWARD_POOL_BASE = 3000
REWARD_PER_LEVEL = 0.18        # +18% of the reward pool per level
RAID_COOLDOWN_SECONDS = 300    # flat 5-minute cooldown between raid hits (never escalates)
RAID_DAILY_ATTACKS = 10        # per-player daily raid-attack cap

# Weekly raid ranking rewards — top players by total raid damage in the week, paid at
# the weekly reset (game.season.close_due_season → settle_weekly_raid).
RAID_WEEKLY_REWARD_BY_RANK = {
    1: {"diamonds": 60, "coins": 5000, "dna": 300},
    2: {"diamonds": 45, "coins": 3500, "dna": 220},
    3: {"diamonds": 35, "coins": 2500, "dna": 160},
    4: {"diamonds": 22, "coins": 1500, "dna": 100},
    5: {"diamonds": 22, "coins": 1500, "dna": 100},
    6: {"diamonds": 15, "coins": 1000, "dna": 70},
    7: {"diamonds": 10, "coins": 700, "dna": 50},
    8: {"diamonds": 10, "coins": 700, "dna": 50},
    9: {"diamonds": 8, "coins": 500, "dna": 40},
    10: {"diamonds": 8, "coins": 500, "dna": 40},
}


class RaidError(Exception):
    pass


def get_active_boss(alliance_id: int) -> RaidBoss | None:
    """The alliance's single active raid boss (raids are alliance-based)."""
    if not alliance_id:
        return None
    return RaidBoss.objects.filter(alliance_id=alliance_id, is_active=True).first()


def _boss_def(level: int) -> int:
    return BOSS_DEF_BASE + max(0, level - 1) * BOSS_DEF_PER_LEVEL


def spawn_boss(alliance, group=None) -> RaidBoss:
    """Spawn a boss for an ALLIANCE, scaled to the alliance's raid level. Only that
    alliance's members can fight it; felling it raises the alliance's raid level so the
    next one is tougher and pays more. `group` is just the chat the احضار was posted in."""
    if get_active_boss(alliance.id) is not None:
        raise RaidError("یک باس همین الان برای اتحادتون فعاله! اول باهاش تسویه‌حساب کنید.")
    level = max(1, alliance.raid_level)
    hp = round(BOSS_BASE_HP * (1 + (level - 1) * BOSS_HP_PER_LEVEL) * random.uniform(*BOSS_HP_RANDOM))
    return RaidBoss.objects.create(
        alliance_id=alliance.id,
        group_id=group.id if group is not None else None,
        name=random.choice(BOSS_NAMES),
        element=constants.random_element(),
        level=level,
        max_hp=hp,
        current_hp=hp,
    )


def _fmt_wait(seconds: int) -> str:
    m, s = divmod(max(0, seconds), 60)
    if m and s:
        return f"{m} دقیقه و {s} ثانیه"
    if m:
        return f"{m} دقیقه"
    return f"{s} ثانیه"


def _joined_alliance_today(user: User) -> bool:
    """True if the player joined their current alliance today (before the next midnight
    boundary). Used to gate raid attacks and war rallies for brand-new members."""
    from game.daily import today_str

    if not user.alliance_id or user.alliance_joined_at is None:
        return False
    return timezone.localtime(user.alliance_joined_at).date().isoformat() == today_str()


def hit_damage(creature: Creature, boss: RaidBoss) -> int:
    """One raid hit's damage, before the overkill cap — the shared engine (sync: reads gear)."""
    from game.combat import Fighter, build_fighter, strike, tick_bleed

    # the shared fighter (game.combat.build_fighter): card-power stats + equipment powers, so
    # crit edge / double strike / bleed / venom count here exactly like in a duel
    hitter = build_fighter(creature)
    hitter.form = random.uniform(0.88, 1.13)   # raids keep a wider per-hit swing than duels
    # Raids use your ACTIVE kaiju against a boss whose element is RANDOM and un-choosable,
    # so an unlucky matchup shouldn't cripple a strong kaiju (the "مکس بودم ولی ۴۷۸ زدم"
    # report). Keep the element ADVANTAGE bonus (1.45×) but floor the penalty at neutral —
    # element still helps when it lines up, but never punishes what you can't pick.
    boss_element = boss.element if constants.element_multiplier(creature.element, boss.element) >= 1 else creature.element
    target = Fighter(Creature(name=boss.name, element=boss_element),
                     {"hp": boss.current_hp, "atk": 0, "def": _boss_def(boss.level), "spd": 0,
                      "crit_rate": 0.0, "lifesteal": 0.0, "poison": 0},
                     boss.current_hp, is_boss=True, bleed_ticks=[])
    dmg = strike(hitter, target, random.Random())["dmg"]
    return dmg + tick_bleed(hitter, target) + tick_bleed(hitter, target)   # a bleed's two ticks land on this hit


@transaction.atomic
def attack_boss(user: User, creature: Creature, boss: RaidBoss) -> tuple[int, bool, int, int]:
    """Land one hit on the raid boss. Flat 5-minute cooldown between hits and a daily
    cap of RAID_DAILY_ATTACKS. Reward (دی‌ان‌ای + gold) is paid PER HIT, scaled by the landed
    damage. Returns (dmg, defeated, dna_gain, coin_gain, attacks_left_today)."""
    from game.daily import get_daily_count

    # serialise hits: on the player (cooldown/daily cap can't be double-tapped past) and
    # on the boss (simultaneous hits used to lose HP and could level the raid up twice)
    lock_row(user)
    lock_row(boss)
    if not boss.is_active or boss.current_hp <= 0:
        raise RaidError("این باس همین الان شکست خورد! دوباره «رید» رو بزن.")

    # a brand-new alliance member can't raid until the next midnight. The message
    # explains the surface reason (recently joined) + when it unlocks — not the
    # anti-fake motive behind it.
    if _joined_alliance_today(user):
        raise RaidError(
            "⏳ <b>چون به‌تازگی به این اتحاد پیوستی</b>، اتک رید هنوز برات فعال نیست.\n"
            "از نیمه‌شب امشب (ساعت ۰۰:۰۰) می‌تونی به باس رید اتحادت حمله کنی."
        )

    hits_today = get_daily_count(user, "raid_attack")
    if hits_today >= RAID_DAILY_ATTACKS:
        raise RaidError(
            "🚫 <b>سقف اتک روزانه‌ی رید پر شده!</b>\n\n"
            f"امروز هر <b>{RAID_DAILY_ATTACKS}</b> اتک رید‌تو زدی — فردا دوباره پر می‌شه."
        )
    # flat 5-minute cooldown since the last hit — never escalates
    last_hit = RaidDamageLog.objects.filter(user_id=user.id).order_by("-created_at").first()
    if last_hit is not None:
        elapsed = int((timezone.now() - last_hit.created_at).total_seconds())
        if elapsed < RAID_COOLDOWN_SECONDS:
            raise RaidError(
                "😮‍💨 <b>هیولات خسته‌ست!</b>\n\n"
                f"⏳ زمان تا اتک بعدی: <b>{_fmt_wait(RAID_COOLDOWN_SECONDS - elapsed)}</b>\n\n"
                f"🔁 اتک‌های امروز: <code>{hits_today}/{RAID_DAILY_ATTACKS}</code>"
            )

    dmg = hit_damage(creature, boss)
    # overkill doesn't count: cap the LANDED damage at the boss's remaining HP, so a huge
    # hit on a low-HP (weak) boss lands little → small reward. This is what makes strong
    # bosses (high HP, absorb full hits) worth far more than weak ones.
    hp_before = boss.current_hp
    dmg = min(dmg, hp_before)

    boss.current_hp = hp_before - dmg
    # per-hit reward, paid IMMEDIATELY (no end-of-raid pool): both دی‌ان‌ای and gold scale with
    # the landed damage and cap at RAID_HIT_*_MAX for a near-max-power hit (~18.7k).
    dna_gain = constants.raid_hit_dna(dmg)
    coin_gain = constants.raid_hit_coins(dmg)
    user.dna_fragments += dna_gain
    user.coins += coin_gain
    user.save(update_fields=["dna_fragments", "coins"])
    from game.ledger import record_gain

    record_gain(user, "raid", coins=coin_gain, dna=dna_gain)
    RaidDamageLog.objects.create(raid_id=boss.id, user_id=user.id, creature_id=creature.id, damage=dmg)

    defeated = boss.current_hp <= 0
    if defeated:
        boss.is_active = False
        # felling a boss levels the alliance's raid up
        from bio_lab.models import Alliance

        if boss.alliance_id:
            Alliance.objects.filter(id=boss.alliance_id).update(raid_level=F("raid_level") + 1)
    boss.save()
    # attacks left AFTER this one is recorded (the caller records it right after)
    attacks_left = max(0, RAID_DAILY_ATTACKS - hits_today - 1)
    return dmg, defeated, dna_gain, coin_gain, attacks_left


def _per_hit_totals(boss) -> dict[int, dict[str, int]]:
    """Reconstruct each attacker's ACTUAL earned reward on this boss by summing the
    per-hit دی‌ان‌ای/gold over their logged hits (rewards are paid per hit now, not pooled).
    Deterministic from the recorded landed damage, so it matches what they received."""
    totals: dict[int, dict[str, int]] = {}
    for e in RaidDamageLog.objects.filter(raid_id=boss.id):
        t = totals.setdefault(e.user_id, {"damage": 0, "dna": 0, "coins": 0})
        t["damage"] += e.damage
        t["dna"] += constants.raid_hit_dna(e.damage)
        t["coins"] += constants.raid_hit_coins(e.damage)
    return totals


def damage_leaderboard(alliance_id: int) -> dict | None:
    """Read-only standings for the ALLIANCE's active boss: each attacker's total damage
    and the reward they've ALREADY earned from it (paid per hit). None when there's no
    active boss."""
    from bio_lab.repository import display_name, lab_mention

    boss = get_active_boss(alliance_id)
    if boss is None:
        return None
    totals = _per_hit_totals(boss)
    total_damage = sum(t["damage"] for t in totals.values()) or 1

    rows = []
    for uid, t in sorted(totals.items(), key=lambda kv: kv[1]["damage"], reverse=True):
        user = User.objects.filter(id=uid).first()
        rows.append({
            "name": display_name(user) if user else str(uid),
            "mention": lab_mention(user) if user else str(uid),   # HTML: lab name linked to the player
            "damage": t["damage"],
            "share_pct": round(100 * t["damage"] / total_damage),
            "dna": t["dna"],
            "coins": t["coins"],
        })
    return {
        "boss_name": boss.name, "boss_level": boss.level,
        "hp": max(boss.current_hp, 0), "max_hp": boss.max_hp,
        "total_damage": sum(t["damage"] for t in totals.values()), "rows": rows,
    }


RAID_WEEKLY_TOP_ALLIANCES = 3   # top-N alliances (by raid level) that get weekly rewards
RAID_WEEKLY_MEMBERS_REWARDED = 15  # per rewarded alliance: its top raiders of the week (10 until 2026-12-21)
RAID_WEEKLY_SPLIT = 10             # the rank's pot is split among at most this many, so raiders
                                   # 11-15 get the same share and nobody's got smaller


def weekly_raid_share(rank: int, raiders: int = RAID_WEEKLY_MEMBERS_REWARDED) -> dict | None:
    """What each rewarded raider of the alliance at `rank` gets when `raiders` of them hit."""
    pot = RAID_WEEKLY_REWARD_BY_RANK.get(rank)
    if not pot or rank > RAID_WEEKLY_TOP_ALLIANCES or raiders < 1:
        return None
    n = min(raiders, RAID_WEEKLY_SPLIT)
    return {k: v // n for k, v in pot.items()}


def alliance_raid_members(alliance_id: int, limit: int = 10) -> list[dict]:
    """Top raiders WITHIN one alliance by total raid damage this week (logs wiped at the
    weekly reset). Used by the «جدول رید» inside the alliance section."""
    from django.db.models import Sum

    from bio_lab.repository import display_name, lab_mention, lab_plain

    agg = (
        RaidDamageLog.objects.filter(user__alliance_id=alliance_id)
        .values("user_id")
        .annotate(total=Sum("damage"))
        .order_by("-total")[:limit]
    )
    rows = []
    for i, entry in enumerate(agg, start=1):
        u = User.objects.filter(id=entry["user_id"]).first()
        rows.append({
            "rank": i, "user_id": entry["user_id"],
            "name": display_name(u) if u else str(entry["user_id"]),
            # the lab is how players are named in tables: plain for the app, linked for chat
            "lab": lab_plain(u) if u else str(entry["user_id"]),
            "mention": lab_mention(u) if u else str(entry["user_id"]),
            "damage": entry["total"] or 0,
        })
    return rows


def alliance_raid_ranking(limit: int = 10) -> list[dict]:
    """Alliances ranked by their RAID LEVEL (the social «رتبه‌بندی رید» board). At week's
    end the top-3 alliances' best raiders share the weekly reward."""
    from bio_lab.models import Alliance

    ranked = list(Alliance.objects.order_by("-raid_level", "id")[:limit])
    return [
        {"rank": i, "alliance": a, "raid_level": a.raid_level, "member_count": a.members.count()}
        for i, a in enumerate(ranked, start=1)
    ]


def reset_all_raids() -> None:
    """Wipe the raid slate: despawn every active boss, reset every alliance's (and
    group's) raid level to 1, and clear all damage logs. Used by the weekly reset and
    the one-time manual reset."""
    from bio_lab.models import Alliance

    RaidBoss.objects.filter(is_active=True).update(is_active=False)
    Alliance.objects.update(raid_level=1)
    Group.objects.update(raid_level=1)
    RaidDamageLog.objects.all().delete()


def settle_weekly_raid() -> list[tuple[int, str]]:
    """Weekly raid payout: the top-3 alliances (by raid level) each have their 15 best
    raiders each take an equal share (weekly_raid_share). Then reset every raid. Returns DMs."""
    from game.battlepass import _grant

    out: list[tuple[int, str]] = []
    for entry in alliance_raid_ranking(limit=RAID_WEEKLY_TOP_ALLIANCES):
        members = alliance_raid_members(entry["alliance"].id, limit=RAID_WEEKLY_MEMBERS_REWARDED)
        share = weekly_raid_share(entry["rank"], len(members))
        if not share or not any(share.values()):
            continue
        for m in members:
            u = User.objects.filter(id=m["user_id"]).first()
            if u is None:
                continue
            _grant(u, share)
            if u.notifications_on:
                out.append((
                    u.id,
                    f"🐲 <b>جایزه‌ی هفتگی رید اتحاد!</b>\nاتحاد <b>{entry['alliance'].name}</b> این هفته "
                    f"رتبه‌ی <b>{entry['rank']}</b> رید شد.\n"
                    f"🎁 سهم تو: {share['diamonds']}💎 + {share['coins']:,}🪙 + {share['dna']} دی‌ان‌ای",
                ))
    reset_all_raids()
    return out


def distribute_rewards(boss: RaidBoss) -> dict[int, dict[str, int]]:
    """Called when the boss falls. Rewards are ALREADY paid per hit (see attack_boss),
    so this grants NOTHING — it just returns each attacker's total damage and the دی‌ان‌ای/gold
    they earned across their hits, for the final-standings summary."""
    return _per_hit_totals(boss)

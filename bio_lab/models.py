from django.db import models
from django.utils import timezone


class User(models.Model):
    """A telegram player. NOT django.contrib.auth's User — this app has no
    login of its own; Django admin's staff accounts are a separate model."""

    id = models.BigIntegerField(primary_key=True)  # telegram user id
    username = models.CharField(max_length=64, null=True, blank=True)
    first_name = models.CharField(max_length=128, null=True, blank=True)
    lab_name = models.CharField(max_length=32, null=True, blank=True)  # first set free at /start; later renames cost diamonds
    lab_renames = models.IntegerField(default=0)  # how many paid renames so far — drives the escalating cost
    # welcome package — keep in sync with game.constants.STARTING_*
    coins = models.IntegerField(default=5000)
    # Gold sitting in the trade-hall bank. Transfers and kaiju/gear sales land here.
    # A withdrawal is added to `coins` and is the same gold as hunt or mine income.
    # unearned_coins is unused; it stayed from a split that was removed.
    bank_gold = models.IntegerField(default=0)
    unearned_coins = models.IntegerField(default=0)
    # Unused. Kept so the live database does not need another migration.
    bank_out_amount = models.IntegerField(default=0)
    bank_out_at = models.DateTimeField(null=True, blank=True)
    # Tehran date this account already received the nightly 2% bank interest.
    bank_interest_on = models.DateField(null=True, blank=True)
    # Interest already paid into the free wallet, not yet shown on the bank screen.
    bank_interest_notice = models.IntegerField(default=0)
    bank_interest_notice_days = models.IntegerField(default=0)
    dna_fragments = models.IntegerField(default=100)
    diamonds = models.IntegerField(default=100)  # premium currency: diamond collector, daily wheel, diamond boxes
    # Real-money store credit (toman) — orphan Zibal payments that couldn't attach to an order
    store_credit_toman = models.BigIntegerField(default=0)
    biocrate_tickets = models.IntegerField(default=0)  # earned by exchanging gear; opens genetic boxes free
    # «کیمیاگری» tickets (game/alchemy.py) — size = how many inputs one rite burns
    alchemy_ticket_2 = models.IntegerField(default=0)
    alchemy_ticket_4 = models.IntegerField(default=0)
    alchemy_ticket_6 = models.IntegerField(default=0)
    alchemy_pity = models.IntegerField(default=0)   # «صبر طلایی»: points since the last mythic rite (game/alchemy.py)
    gem_kaiju_claimed_on = models.DateField(null=True, blank=True)  # last day the daily gem-kaiju was bought
    # crystal/plasma twin of gem_kaiju — separate daily claim so the harder elements get a lane
    ancient_kaiju_claimed_on = models.DateField(null=True, blank=True)
    # 🧪 XP capsules — a consumable fed to a creature for instant XP. {tier: count},
    # tiers keyed by game.constants.XP_CAPSULES (small/medium/large). Bought in the
    # daily shop; «تغذیه» spends them (feeding no longer costs gold).
    xp_capsules = models.JSONField(default=dict, blank=True)

    energy = models.IntegerField(default=50)  # keep in sync with game.constants.MAX_ENERGY
    energy_updated_at = models.DateTimeField(default=timezone.now)

    # overall progress for the lab as a whole, distinct from any one creature's
    # level — see game/lab.py, which owns the curve and the award table
    lab_xp = models.IntegerField(default=0)

    login_streak = models.IntegerField(default=0)  # consecutive logins (achievements); NOT the calendar
    # Position in the 30-day login calendar (0 = not started this cycle). Independent of login_streak.
    login_calendar_day = models.IntegerField(default=0)
    last_login_day = models.CharField(max_length=10, null=True, blank=True)  # "YYYY-MM-DD" in the game timezone (game.daily.today_str)

    cup = models.IntegerField(default=0)  # arena rating; drives PvP matchmaking
    shield_until = models.DateTimeField(null=True, blank=True)  # anti-farm grace after being raided (arena)
    # Last arena find/attack. Anchors the post-shield activity guard (game/arena.py):
    # for up to 30 min after shield_until, recent activity keeps you unmatchable.
    last_arena_active_at = models.DateTimeField(null=True, blank=True)
    group_shield_until = models.DateTimeField(null=True, blank=True)  # separate 4h grace after a group «اتک»

    # «جایزه»/«کایجو» word-reward cooldown — GLOBAL per player (not per-group), so
    # joining the bot to 30 groups no longer multiplies the payout. reward_ready_at
    # is when the next claim is allowed; reward_total_claims is the lifetime count.
    reward_ready_at = models.DateTimeField(null=True, blank=True)
    reward_total_claims = models.IntegerField(default=0)
    # global cooldown on winning a group flash-drop, for the same anti-multi-group reason
    drop_claim_ready_at = models.DateTimeField(null=True, blank=True)
    # separate, stricter cooldown specifically for winning a DIAMOND VEIN drop — plus a
    # daily cap (DailyActionLog "diamond_vein") — so diamonds can't be farmed by sweeping
    # veins across dozens of groups. See game/groupdrops.claim().
    vein_claim_ready_at = models.DateTimeField(null=True, blank=True)

    # trading (game/transfer.py): a creature and an equipment transfer each carry a
    # 1-day cooldown that applies to BOTH sending and receiving, so a player (or a
    # fake account) can't rapidly funnel items around
    kaiju_transfer_ready_at = models.DateTimeField(null=True, blank=True)
    equip_transfer_ready_at = models.DateTimeField(null=True, blank=True)

    # re-engagement push (game/notifications.py). notifications_on is the master
    # opt-out; energy_full_notified fires the "energy is full" DM exactly once per
    # drain-and-refill cycle (reset when energy is spent); last_nudge_day dedups the
    # once-a-day "your daily reward is waiting" nudge.
    notifications_on = models.BooleanField(default=True)
    energy_full_notified = models.BooleanField(default=False)
    last_nudge_day = models.CharField(max_length=10, null=True, blank=True)
    # highest lab level the player has already been congratulated for (the «🎉 level up»
    # DM). 0 means uninitialised — seeded silently to the current level on first scan so
    # existing players aren't spammed for levels they passed long ago.
    lab_level_notified = models.IntegerField(default=0)
    # ── transfers (player-to-player, in groups) ──
    # transfers_enabled: when False, nobody can send this user gold/kaiju/equipment
    #   (toggled in a group with «انتقال روشن» / «انتقال خاموش»).
    # transfer_notify: whether to DM this user when they RECEIVE a transfer (toggled
    #   in the DM with /off and /on).
    transfers_enabled = models.BooleanField(default=True)
    transfer_notify = models.BooleanField(default=True)
    # «تف خاموش» / «تف روشن» — when False, nobody can send this player a friend request.
    friend_invites = models.BooleanField(default=True)
    # comma-separated notification categories the player switched OFF (see
    # bot.handlers.notify.NOTIFY_CATEGORIES: timers, attacks, events, reminders)
    notify_off = models.CharField(max_length=64, default="", blank=True)
    # "started the bot" flag for the public /api/started/ gate (used as a forced-join
    # requirement by another bot). Set True when the user runs /start. Defaults False so a
    # migration (or a bulk update) resets EVERYONE to "not started" — forcing a re-/start —
    # WITHOUT touching any game data. The API checks this flag, not mere row existence.
    started_gate = models.BooleanField(default=False)

    # referrals (game/referral.py). referred_by is the telegram id of whoever's
    # invite link brought this player in (set once, at their first /start);
    # referral_bonus_paid marks that both sides have collected the reward earned
    # when this player crossed the referral milestone.
    referred_by = models.BigIntegerField(null=True, blank=True, db_index=True)
    referral_bonus_paid = models.BooleanField(default=False)
    # 2026-11 invite system: when the link bound them (None = an invite from before it, which
    # keeps the old lab-level-3 rule), when they reached level 5 (daily cap + weekly top list), and
    # how many separate days they have played (the anti-fake gate).
    referred_at = models.DateTimeField(null=True, blank=True)
    referral_paid_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # what brought the very first update from this player (game/origin.py); "" = older than the record
    came_from = models.CharField(max_length=160, blank=True, default="")
    active_days = models.IntegerField(default=0)
    last_active_day = models.CharField(max_length=10, blank=True, default="")
    referral_step = models.IntegerField(default=0)   # growth steps of THIS invited player already paid
    # «تقویم تازه‌وارد» (game/newbie.py): gifts taken (0-7), the day of the last one and of the last reminder
    newbie_eligible = models.BooleanField(default=False)
    newbie_day = models.IntegerField(default=0)
    newbie_last = models.CharField(max_length=10, blank=True, default="")
    newbie_remind_day = models.CharField(max_length=10, blank=True, default="")
    # «پاداش اتحاد» in the alliance's home group (game/group_growth.py): the day it was last taken
    ally_base_day = models.CharField(max_length=10, blank=True, default="")

    # highest PvE campaign stage cleared (game/campaign.py); 0 = none yet
    campaign_stage = models.IntegerField(default=0)
    # «سیاه‌چال» badge shown next to the lab name (game/shadow.py BADGES); "" = none
    dungeon_badge = models.CharField(max_length=16, blank=True, default="")

    # last day the player claimed the limited-time event's daily reward
    # (game/events.py), so it can be claimed once per day during an event
    last_event_claim_day = models.CharField(max_length=10, null=True, blank=True)

    # gacha pity counter for the featured banner (game/banner.py): pulls since the
    # last legendary+; at the pity threshold the next pull is a guaranteed legendary
    banner_pity = models.IntegerField(default=0)

    # idle/AFK rewards (game/idle.py): loot accrues from this timestamp and is
    # collected on return; last_dungeon_day gates the once-a-day resource dungeon.
    idle_since = models.DateTimeField(default=timezone.now)
    last_dungeon_day = models.CharField(max_length=10, null=True, blank=True)

    # cosmetic prestige (game/titles.py): the title key the player has equipped to
    # show on their profile/leaderboards; last_shop_day gates the daily rotating shop
    title = models.CharField(max_length=32, null=True, blank=True)
    last_shop_day = models.CharField(max_length=10, null=True, blank=True)

    # ── VIP / Subscriptions (اشتراک نقره‌ای و طلایی ۳۰ روزه) ──
    subscription_tier = models.CharField(max_length=16, default="", blank=True)  # "silver", "gold" or ""
    subscription_until = models.DateTimeField(null=True, blank=True)
    last_free_box_nudge_day = models.CharField(max_length=10, null=True, blank=True)

    # how many building upgrades this player can run at once. Starts at 1 (the single
    # «کارگر»); buying the 2nd builder from the shop bumps it to 2 (game/buildings.py).
    builder_slots = models.IntegerField(default=1)

    alliance = models.ForeignKey(
        "Alliance", null=True, blank=True, on_delete=models.SET_NULL, related_name="members"
    )
    # قائم‌مقام اتحاد (چندنفره، بدون سقف). رهبر جدا روی Alliance.leader است.
    is_alliance_deputy = models.BooleanField(default=False)
    # when the player joined their CURRENT alliance — a brand-new member is gated from
    # raid attacks / war rallies until the next midnight (game/raid, game/alliance)
    alliance_joined_at = models.DateTimeField(null=True, blank=True)
    # «دعوت نگیرم»: leaders can't send this player alliance invites (game/alliance_recruit.py)
    block_alliance_invites = models.BooleanField(default=False)
    # the one-time «پاداش رشد» for joining a small alliance has been paid
    ally_bonus_claimed = models.BooleanField(default=False)

    is_banned = models.BooleanField(default=False)
    is_admin = models.BooleanField(default=False)  # granted by the owner; full panel except admin management
    receipt_blocked = models.BooleanField(default=False)
    # ── Mugen Tower (برج موگن - سیاه‌چال بی‌پایان) ──
    mugen_tower_floor = models.IntegerField(default=1)
    # when the last floor was won (game.mugen_tower.fight_mugen_floor). Only the leaderboard's
    # tie-break reads it — a player who reached the same floor earlier ranks higher. Never shown.
    mugen_tower_cleared_at = models.DateTimeField(null=True, blank=True)

    # ── Group Expeditions (اعزام کاروان گروهی) ──
    last_expedition_at = models.DateTimeField(null=True, blank=True)

    # ── Arena Plunder Alerts for Mines (غارت ۵۰٪ منابع توسط اتک آرنا) ──
    plundered_alert_gold = models.IntegerField(default=0)
    plundered_alert_dna = models.IntegerField(default=0)

    # ── Story Quests & Onboarding (خط داستانی فصلی و آموزش اولیه) ──
    story_step = models.IntegerField(default=0)
    onboarding_completed = models.BooleanField(default=False)
    # diamond-box guarantee (game/lootbox.py): opens in a row WITHOUT the box's target rarity, per tier
    box_pity = models.JSONField(default=dict, blank=True)
    # cave «شمارنده‌ی شانس» (game/breeding.py): same-rarity eggs in a row that missed the top
    # rarity, per rarity — the CAVE_PITY_MISSES+1-th one is a sure hit
    cave_pity = models.JSONField(default=dict, blank=True)
    cave_warm_at = models.DateTimeField(null=True, blank=True)  # last «گرم کن» (cooldown)
    # Mini App coach marks («راهنما») already shown — server-side, so a Telegram client that
    # wipes the web view's localStorage on every launch doesn't show them again
    coach_seen = models.JSONField(default=list, blank=True)
    # animations and long messages this player switched off in «تنظیمات» (keys of game/fx.py SWITCHES)
    fx_off = models.JSONField(default=list, blank=True)

    # Fair play in the arena (game/fairplay.py). `best_power` is a saved copy of the power of
    # the account's strongest kaiju (null = not counted yet): it only narrows a search, the
    # real number is always re-counted before it decides anything. `started_at` = when the
    # first kaiju was given (null on older rows → created_at): a group message can create
    # the row days before the player really starts.
    best_power = models.IntegerField(null=True, blank=True)
    best_power_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)

    # Whole-account handoff (game/account_transfer.py): next time this User may be the
    # *source* of a mint/transfer. Null = no cooldown yet (age gate still applies).
    account_transfer_ready_at = models.DateTimeField(null=True, blank=True)
    # Pending overwrite-confirm for account-transfer redeem (code + phrase). Survives
    # bot restarts — context.user_data alone is wiped on every deploy.
    axfer_pending = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            # arena matchmaking walks outward from the attacker's cup in both directions
            # (game.arena.find_opponent) and the season/leaderboard screens sort by cup
            models.Index(fields=["cup", "id"], name="user_cup_id_idx"),
            # Mugen Tower climbing leaderboard
            models.Index(fields=["mugen_tower_floor"], name="user_mugen_floor_idx"),
        ]

    def __str__(self) -> str:
        return self.username or self.first_name or f"Player {self.id}"


class Alliance(models.Model):
    name = models.CharField(max_length=64, unique=True)
    leader = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    deputy = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    treasury_gold = models.IntegerField(default=0)
    last_heisted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # rolling daily treasury average — sampled every few minutes (game/alliance.
    # sample_treasury_averages) so the treasury board ranks by the day's average, not a
    # single snapshot. Resets each day; avg = sum / count.
    treasury_avg_sum = models.FloatField(default=0.0)
    treasury_avg_count = models.IntegerField(default=0)
    treasury_avg_day = models.CharField(max_length=10, blank=True, default="")

    # raids are alliance-based: each alliance has ONE active boss at a time and its own
    # raid level (climbs each time the alliance fells a boss). Reset weekly.
    raid_level = models.IntegerField(default=1)

    # treasury-funded, alliance-wide buildings (game/alliance.py) — every member
    # benefits. xp/pass are the original two; fortress/barracks/vault were added
    # later. All share the buy_perk() upgrade machinery and a per-building level.
    xp_perk_level = models.IntegerField(default=0)       # آکادمی — +lab XP
    pass_perk_level = models.IntegerField(default=0)     # معبد — +battle-pass points
    fortress_level = models.IntegerField(default=0)      # دژ — less gold stolen in heists
    barracks_level = models.IntegerField(default=0)      # پادگان — +power in the 1-day war
    vault_level = models.IntegerField(default=0)         # خزانه — passive daily treasury income
    vault_collected_at = models.DateTimeField(null=True, blank=True)  # last vault income collection
    hall_level = models.IntegerField(default=0)          # تالار — +5 member capacity per level (base 10, max 30)
    # Custom flag built from a template (game/alliance_flag.py). Empty = no flag yet.
    flag = models.JSONField(default=dict, blank=True)

    # weekly alliance war: members' activity adds war points; the top alliance's
    # treasury wins a bonus at week's end. war_week scopes points to the current
    # ISO week so they reset cleanly.
    war_points = models.IntegerField(default=0)
    war_week = models.CharField(max_length=10, null=True, blank=True)

    # membership gate: auto_accept=True → anyone who meets min_join_power joins
    # instantly (the original behaviour). False → they send a request the leader or
    # deputy approves. min_join_power is the minimum active-creature power to join/request.
    auto_accept = models.BooleanField(default=True)
    min_join_power = models.IntegerField(default=0)

    # recruiting (game/alliance_recruit.py): a short ad shown on the alliance's card, a
    # «دنبال عضو» flag that lifts it in the suggestions, and the code of its invite link
    # (t.me/<bot>?start=ally_<code>; a new code revokes the old link)
    recruit_note = models.CharField(max_length=120, blank=True, default="")
    recruiting = models.BooleanField(default=False)
    invite_code = models.CharField(max_length=16, blank=True, default="")
    # «پایگاه اتحاد» — the Telegram group this alliance lives in (game/group_growth.py)
    home_group = models.OneToOneField("Group", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="home_alliance")

    def __str__(self) -> str:
        return self.name


class AllianceInvite(models.Model):
    """A leader's / deputy's invitation to one player (or the player's use of the alliance's
    invite link). Accepting it joins at once: no approval queue, no min-power gate."""

    PENDING, ACCEPTED, DECLINED, CANCELLED, EXPIRED = "pending", "accepted", "declined", "cancelled", "expired"
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="invites")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="alliance_invites")
    inviter = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    via_link = models.BooleanField(default=False)
    via_group = models.BooleanField(default=False)   # «دعوت» as a reply in a group (its own cooldown)
    status = models.CharField(max_length=10, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["user", "status"], name="allyinvite_user_status_idx"),
                   models.Index(fields=["alliance", "status"], name="allyinvite_ally_status_idx")]


class AllianceInviteBlock(models.Model):
    """«بلاک»: `user` gets no more alliance invites from `blocked` (the button under an invite)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="invite_blocks")
    blocked = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "blocked"], name="uq_invite_block")]


class AllianceBonusLog(models.Model):
    """One «پاداش رشد» paid for joining a small alliance (audit + the per-alliance daily cap)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="+")
    coins = models.IntegerField(default=0)
    treasury = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["alliance", "created_at"], name="allybonus_ally_time_idx")]


class AllianceTreasuryDeposit(models.Model):
    """One player deposit into an alliance treasury (game.alliance.deposit_treasury).

    `day` is the Tehran calendar day (game.daily.today_str) so the deposit table can
    navigate by date without timezone math on every row.
    """

    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="treasury_deposits")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    amount = models.IntegerField()
    day = models.CharField(max_length=10)  # YYYY-MM-DD Tehran
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["alliance", "day"], name="allydep_ally_day_idx"),
            models.Index(fields=["alliance", "created_at"], name="allydep_ally_time_idx"),
        ]


class AllianceBoost(models.Model):
    """A temporary alliance-wide buff bought from the treasury (game/alliance_boosts.py).

    One row per (alliance, key). Buying while still active is rejected; after expiry the
    same row is reused. Effects stop the moment `expires_at` passes — no cron needed.
    """

    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="boosts")
    key = models.CharField(max_length=24)
    expires_at = models.DateTimeField()
    bought_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    bought_at = models.DateTimeField(auto_now_add=True)
    # the price per 24h the REMAINING time was bought at (a blend when extended at another
    # price). It never goes down; when the alliance grows into a dearer tier the remaining
    # time shrinks by rate / new price and the rate rises to that price (alliance_boosts.reprice)
    rate = models.BigIntegerField(default=1_000_000)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["alliance", "key"], name="uq_alliance_boost"),
        ]
        indexes = [models.Index(fields=["alliance", "expires_at"], name="allyboost_ally_exp_idx")]


class AlchemyBuff(models.Model):
    """Short personal buffs from «کیمیاگری» (game/alchemy_buffs.py). One row per (user, key)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="alchemy_buffs")
    key = models.CharField(max_length=32)
    expires_at = models.DateTimeField(null=True, blank=True)  # null = charge-based only
    charges = models.IntegerField(default=0)  # 0 = timed-only; >0 = consume on use
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="uq_alchemy_buff"),
        ]
        indexes = [models.Index(fields=["user", "expires_at"], name="alchemy_buff_user_exp_idx")]


class Mail(models.Model):
    """«صندوق نامه»: a message to one player, shown in the bot and the Mini App. `kind` decides
    how it is drawn and which actions it has (an alliance invite: accept / decline); `data`
    carries the ids those actions need. `done` = acted on, its buttons are gone."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mails")
    kind = models.CharField(max_length=24)
    title = models.CharField(max_length=120)
    body = models.TextField(blank=True, default="")
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    done = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["user", "-created_at"], name="mail_user_recent_idx")]


class AllianceJoinRequest(models.Model):
    """A pending request to join an alliance (only used when auto_accept is off).

    A player may have several outstanding requests to different alliances at once;
    the FIRST one accepted wins and the rest are invalidated (they've joined
    elsewhere). Unique per (user, alliance) so re-sending is idempotent."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="join_requests")
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="join_requests")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "alliance"], name="uq_alliance_join_request")
        ]
        ordering = ("created_at",)

    def __str__(self) -> str:
        return f"{self.user_id} → {self.alliance_id}"


class AllianceWarState(models.Model):
    """Single-row table remembering the last week whose alliance war was settled,
    so the weekly treasury bonus is paid exactly once (mirrors SeasonState)."""

    last_settled_week = models.CharField(max_length=10, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"war settled: {self.last_settled_week or '—'}"


class AllianceWar(models.Model):
    """A one-day war between two alliances (game/alliance.py). Matchmaking pairs
    similar-strength alliances; each side starts with a base score (member power ×
    barracks bonus) and members «rally» to add more. When ends_at passes the higher
    score wins a treasury bonus. Settled exactly once by the notification job."""

    ACTIVE = "active"
    SETTLED = "settled"

    alliance_a = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="wars_as_a")
    alliance_b = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="wars_as_b")
    score_a = models.IntegerField(default=0)
    score_b = models.IntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField()
    status = models.CharField(max_length=12, default=ACTIVE)  # active | settled
    winner = models.ForeignKey(Alliance, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    notified_start = models.BooleanField(default=False)
    notified_6h = models.BooleanField(default=False)
    notified_30m = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"{self.alliance_a_id} vs {self.alliance_b_id} ({self.status})"


class AllianceWarHit(models.Model):
    """One member's rally in a war — capped at one per member per war (unique)."""

    war = models.ForeignKey(AllianceWar, on_delete=models.CASCADE, related_name="hits")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    power = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["war", "user"], name="uq_alliance_war_hit")
        ]


class AllianceWarMember(models.Model):
    """A member's weekly-war points for one alliance and ISO week — who was «active» when the
    week's winner pays each active member (game/alliance.settle_war_if_needed)."""

    week = models.CharField(max_length=10)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="+")
    points = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["week", "user", "alliance"], name="uq_alliance_war_member")
        ]


class SkinAlbum(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    shards = models.PositiveIntegerField(default=0)
    chest_day = models.DateField(null=True)
    rewarded = models.BooleanField(default=False)  # legacy Azargashasp reward
    capsule_from = models.CharField(max_length=10, blank=True, default="")  # active days up to here are spent (game/skin_capsule.py)
    claimed_species = models.JSONField(default=list, blank=True)


class SkinUnlock(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.CharField(max_length=32)
    paid = models.PositiveIntegerField()
    spent_shards = models.PositiveIntegerField(default=0)
    serial = models.PositiveIntegerField(null=True, blank=True)   # «شماره 7» of a paid exclusive, per key
    buyer_id = models.BigIntegerField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "key")
        constraints = [models.UniqueConstraint(fields=["key", "serial"], name="uq_skin_serial")]


class SkinWheel(models.Model):
    """One player's «احضار» circle for one exclusive skin (game/skin_wheel.py)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.CharField(max_length=32)
    won = models.JSONField(default=list)      # [[place, price, what came out], ...] in order
    paid = models.PositiveIntegerField(default=0)       # Tomans, before 2026-12-25
    diamonds = models.PositiveIntegerField(default=0)   # diamonds spent since then
    pick = models.BooleanField(default=False)   # a regular skin of the player's choice is waiting
    done = models.BooleanField(default=False)   # the skin came out of it
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="uq_skin_wheel")]


class Creature(models.Model):
    skin_key = models.CharField(max_length=32, blank=True, default="")
    skin_owner_id = models.BigIntegerField(null=True, blank=True)
    skin_serial = models.PositiveIntegerField(default=0)   # copy of SkinUnlock.serial while an exclusive is worn
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="creatures")
    name = models.CharField(max_length=64)  # the species/breed (نژاد) — never player-set
    # optional player-chosen display nickname (نام). Blank = show the breed. Validated in
    # game/naming.py to hold no HTML metacharacters, so it's safe to interpolate directly.
    custom_name = models.CharField(max_length=24, blank=True, default="")
    name_changes = models.IntegerField(default=0)  # renames so far — drives the rising price
    element = models.CharField(max_length=16)
    rarity = models.CharField(max_length=16, default="common")
    star_level = models.IntegerField(default=1)  # prestige tier from fusion "generations" — never player-set
    level = models.IntegerField(default=1)
    xp = models.IntegerField(default=0)

    base_hp = models.IntegerField(default=50)
    base_atk = models.IntegerField(default=10)
    base_def = models.IntegerField(default=10)
    base_spd = models.IntegerField(default=10)

    wings_lvl = models.IntegerField(default=0)
    armor_lvl = models.IntegerField(default=0)
    fangs_lvl = models.IntegerField(default=0)
    poison_lvl = models.IntegerField(default=0)
    # «فرم سیاه» level 0–5 (game/shadow.py): each level adds SHADOW_POWER_PER_LEVEL power and
    # lifts this creature's power cap by the same amount
    shadow_level = models.IntegerField(default=0)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_trained_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            # "the player's active creature" is the single hottest query in the game
            # (several times per button). Without this, `WHERE is_active AND owner_id=X
            # ORDER BY id LIMIT 1` made Postgres walk the PRIMARY KEY index and filter —
            # thousands of buffers per call. This partial index answers it in one probe.
            models.Index(fields=["owner", "id"], condition=models.Q(is_active=True),
                         name="creature_active_owner_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.name} (#{self.id})"


class Equipment(models.Model):
    """One item in a player's armory. `equipped_on` is null while sitting in
    inventory; at most one Equipment per (creature, slot) should be equipped at
    once — enforced in game/equipment.py, not here, since "slot" describes how an
    item is being used rather than a fixed column on Creature."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="equipment")
    slot = models.CharField(max_length=16)  # one of game.constants.EQUIPMENT_SLOTS
    template_key = models.CharField(max_length=32)
    name = models.CharField(max_length=64)
    rarity = models.CharField(max_length=16, default="common")
    level = models.IntegerField(default=1)  # "+1" .. "+10" (or "+25" for normal rarities)
    # Phase 2/3: special powers / sets. Empty in phase 1 — kept so later migrations aren't needed.
    perks = models.JSONField(default=list, blank=True)
    equipped_on = models.ForeignKey(
        Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="equipment_items"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.name} +{self.level} (#{self.id})"


class ForgeMaterials(models.Model):
    """Kettle of forge materials earned by melting spare gear (game/forge_mats.py)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="forge_mats")
    metal_dust = models.BigIntegerField(default=0)
    star_shards = models.IntegerField(default=0)
    star_cores = models.IntegerField(default=0)
    cosmic_fragments = models.IntegerField(default=0)
    # daily dust→shard conversions (game day key)
    dust_day = models.CharField(max_length=10, blank=True, default="")
    dust_converts = models.IntegerField(default=0)
    # weekly shard→core conversions (ISO week key)
    shard_week = models.CharField(max_length=10, blank=True, default="")
    shard_converts = models.IntegerField(default=0)
    # mythic pieces melted on a game day (EQUIP_MELT_MYTHIC_DAILY)
    mythic_melt_day = models.CharField(max_length=10, blank=True, default="")
    mythic_melts = models.IntegerField(default=0)


class PerkDiscovery(models.Model):
    """First server-wide discovery of a hybrid perk formula (game/perks.py)."""

    perk_key = models.CharField(max_length=32, unique=True)
    discoverer = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    discovered_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.perk_key} by {self.discoverer_id}"


class Building(models.Model):
    """One idle-production building the player owns. Production is computed lazily
    from `last_collected_at` (same pattern as game/energy.py's stamina regen) —
    there's no background job ticking resources up, it's all math at read time."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="buildings")
    building_type = models.CharField(max_length=32)  # one of game.constants.BUILDING_TYPES
    level = models.IntegerField(default=0)  # 0 = not built yet; only the main hall starts at 1
    last_collected_at = models.DateTimeField(default=timezone.now)
    # production accrued but not yet collected, LOCKED at the rate it was earned at.
    # Changing workers folds the current accrual in here (instead of auto-collecting it),
    # so a worker swap never loses the pending output AND a strong worker can't retro-
    # boost hours already earned. total pending = banked_pending + accrual-since-last.
    banked_pending = models.FloatField(default=0.0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "building_type"], name="uq_owner_building_type")
        ]

    def __str__(self) -> str:
        return f"{self.building_type} Lv{self.level} ({self.owner_id})"


class BuildingUpgrade(models.Model):
    """An active upgrade job. A player may run up to User.builder_slots of these at
    once (1 by default, 2 after buying the second builder) — the cap is enforced in
    game/buildings.start_upgrade, and a per-building uniqueness guard stops the same
    building being upgraded twice concurrently."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="building_upgrades")
    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name="+")
    target_level = models.IntegerField()
    started_at = models.DateTimeField(auto_now_add=True)
    finishes_at = models.DateTimeField()
    notified = models.BooleanField(default=False)  # "building upgrade finished" DM sent

    def __str__(self) -> str:
        return f"{self.building.building_type} -> Lv{self.target_level} ({self.owner_id})"


class Research(models.Model):
    """One research track a player has invested in at the 🔬 آزمایشگاه (research lab).
    `key` is one of game.research.RESEARCH_DEFS; `level` (0 = not researched) is capped
    by the research-lab building's own level. Effects (elemental/global stat buffs and
    economy bonuses) are read from these rows — see game/research.py."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="research")
    key = models.CharField(max_length=32)
    level = models.IntegerField(default=0)

    class Meta:
        unique_together = ("owner", "key")

    def __str__(self) -> str:
        return f"{self.key} Lv{self.level} ({self.owner_id})"


class ResearchUpgrade(models.Model):
    """An in-progress research job (mirrors BuildingUpgrade). Research is slow (24h +
    12h per level) and can ONLY be finished early with diamonds — speed-up cards are
    deliberately not accepted here."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="research_upgrades")
    key = models.CharField(max_length=32)
    target_level = models.IntegerField()
    started_at = models.DateTimeField(auto_now_add=True)
    finishes_at = models.DateTimeField()
    notified = models.BooleanField(default=False)

    class Meta:
        unique_together = ("owner", "key")

    def __str__(self) -> str:
        return f"{self.key} -> Lv{self.target_level} ({self.owner_id})"


class CreatureAssignment(models.Model):
    """A creature stationed in a production building to raise its output.

    OneToOne on `creature` is the whole safety story: a creature can be in
    exactly one place, so "already working somewhere else" is a database
    guarantee rather than something every call site has to remember to check.
    How many a building can hold is its level (see game/workers.py)."""

    creature = models.OneToOneField(Creature, on_delete=models.CASCADE, related_name="assignment")
    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name="workers")
    assigned_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.creature_id} @ {self.building.building_type}"


class BreedingJob(models.Model):
    """One in-progress propagation. OneToOne on owner enforces "one at a time",
    the same way BuildingUpgrade enforces the single worker.

    Parents are NOT consumed — that's what separates this from fusion, which
    burns both. They're merely busy until `finishes_at`, and game/workers.py's
    availability check keeps them out of mines and off the active slot for the
    duration."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="breeding_jobs")
    parent_a = models.ForeignKey(Creature, on_delete=models.CASCADE, related_name="+")
    parent_b = models.ForeignKey(Creature, on_delete=models.CASCADE, related_name="+")
    started_at = models.DateTimeField(auto_now_add=True)
    finishes_at = models.DateTimeField()
    notified = models.BooleanField(default=False)  # "mating done, lay the egg" DM sent

    def __str__(self) -> str:
        return f"breeding {self.parent_a_id}+{self.parent_b_id} ({self.owner_id})"


class DispatchMission(models.Model):
    """One «🧭 مأموریت اعزامی» (game/dispatch.py): an idle creature sent away on a timed
    mission. The reward is frozen at dispatch and paid on collect.

    A row stays after it's collected because (owner, offer_day, offer_idx) is ALSO the
    record that «this player already took today's offer N» — the unique constraint makes
    a double dispatch impossible. A cancelled mission keeps its row (CANCELLED), so the
    offer stays taken for the day — send → cancel can't be repeated to farm the counters.
    The creature is busy while status == ACTIVE (game.workers reads that)."""

    ACTIVE = "active"
    COLLECTED = "collected"
    CANCELLED = "cancelled"

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dispatch_missions")
    creature = models.ForeignKey(Creature, on_delete=models.CASCADE, related_name="+")
    offer_day = models.CharField(max_length=10)       # game day (Asia/Tehran) the offer belonged to
    offer_idx = models.PositiveSmallIntegerField()    # position on that day's board
    template_key = models.CharField(max_length=32)
    hours = models.PositiveSmallIntegerField()
    reward = models.JSONField(default=dict)           # frozen at dispatch (incl. the hidden bonus)
    started_at = models.DateTimeField(auto_now_add=True)
    finishes_at = models.DateTimeField()
    status = models.CharField(max_length=12, default=ACTIVE)
    notified = models.BooleanField(default=False)     # «برگشت» DM sent

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "offer_day", "offer_idx"], name="uq_dispatch_offer_once"),
        ]
        indexes = [
            models.Index(fields=["owner", "status"], name="dispatch_owner_status_idx"),
            models.Index(fields=["status", "notified", "finishes_at"], name="dispatch_due_idx"),
        ]

    def __str__(self) -> str:
        return f"dispatch {self.template_key} c{self.creature_id} ({self.owner_id}, {self.status})"


class WorldBoss(models.Model):
    """One «👹 غول سرگردان» (game/worldboss.py): a server-wide boss that appears twice a
    day for a short window. HP is shared by everyone; rewards are settled once by the
    notification job after it dies or escapes."""

    ACTIVE = "active"
    DEAD = "dead"
    ESCAPED = "escaped"

    name = models.CharField(max_length=64)
    element = models.CharField(max_length=16)
    max_hp = models.BigIntegerField()
    current_hp = models.BigIntegerField()
    spawned_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=12, default=ACTIVE)
    settled = models.BooleanField(default=False)  # end-of-fight rewards + DMs done
    killer = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        indexes = [models.Index(fields=["status", "settled"], name="worldboss_state_idx")]


class WorldBossHit(models.Model):
    """One player's total against one world boss (hits used + damage dealt)."""

    boss = models.ForeignKey(WorldBoss, on_delete=models.CASCADE, related_name="hits")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    hits = models.PositiveSmallIntegerField(default=0)
    damage = models.BigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["boss", "user"], name="uq_worldboss_hit")]
        indexes = [models.Index(fields=["boss", "-damage"], name="worldboss_hit_rank_idx")]


class WorldBossState(models.Model):
    """Singleton (id=1): when the next world boss is due."""

    next_spawn_at = models.DateTimeField(null=True, blank=True)
    # the fixed daily times (Asia/Tehran, «HH:MM,HH:MM») — set from the admin panel
    spawn_times = models.CharField(max_length=64, default="15:00,21:00")


class FestivalProgress(models.Model):
    """A player's «🎪 جشنواره» wallet for one festival (game/festival.py): coins they can
    still spend, and everything they earned (the leaderboard number)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    festival_key = models.CharField(max_length=16)  # Jalali «year-month», e.g. 1405-07
    coins = models.IntegerField(default=0)
    earned = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "festival_key"], name="uq_festival_progress")]
        indexes = [models.Index(fields=["festival_key", "-earned"], name="festival_rank_idx")]


class FestivalPurchase(models.Model):
    """How many of one festival-shop item a player has bought in one festival (limits)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    festival_key = models.CharField(max_length=16)
    item_key = models.CharField(max_length=32)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "festival_key", "item_key"], name="uq_festival_purchase")
        ]


class FestivalState(models.Model):
    """Singleton (id=1): the last festival whose leaderboard prizes were paid."""

    last_settled_key = models.CharField(max_length=16, default="", blank=True)


class SerumLab(models.Model):
    """«آزمایشگاه سرم» (game/serums.py), one row per player. The building itself is a normal
    Building («serum_lab»); this row holds what it makes: serums on the shelf, each serum's
    own level (1-5, raised here), the brewing queue, an upgrade in progress, the effects a
    player has «armed» for their next fight / hunt / boss hit, and today's use count."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True, related_name="serum_lab")
    stock = models.JSONField(default=dict)            # {kind: count} ready on the shelf
    levels = models.JSONField(default=dict)           # {kind: 1..5}; a missing kind is level 1
    queue = models.JSONField(default=list)            # kinds waiting to be brewed, in order
    paid = models.JSONField(default=list)             # DNA paid for each queued serum (refunds), same order
    brew_started_at = models.DateTimeField(null=True, blank=True)   # earliest start of what is brewing (legacy head)
    starts = models.JSONField(default=list)           # unix start of each queued serum (they brew side by side)
    upgrade_kind = models.CharField(max_length=16, blank=True, default="")
    upgrade_ends_at = models.DateTimeField(null=True, blank=True)
    armed = models.JSONField(default=dict)            # {kind: {"lvl": n, "until": unix | None}}
    used_day = models.CharField(max_length=10, blank=True, default="")
    used_count = models.PositiveSmallIntegerField(default=0)
    # «سرم آماده‌ست» DM — opt-in, at most PING_DAILY a day, only after the player brewed something
    notify = models.BooleanField(default=False)
    ping_armed = models.BooleanField(default=False)   # set by brew(); the ping goes once brewing stops
    ping_day = models.CharField(max_length=10, blank=True, default="")
    ping_count = models.PositiveSmallIntegerField(default=0)



class MerchantBoard(models.Model):
    """«تابلوی سفارش تاجر» (game/merchant.py), one row per player: three order slots (an order,
    or the time the next one arrives), today's special order, and the daily counters."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True, related_name="merchant_board")
    slots = models.JSONField(default=list)            # [order dict | {"wait_until": unix}] × 3
    special = models.JSONField(null=True, blank=True)  # today's special order (None once delivered)
    special_day = models.CharField(max_length=10, blank=True, default="")
    day = models.CharField(max_length=10, blank=True, default="")
    done_today = models.PositiveSmallIntegerField(default=0)
    diamonds_today = models.PositiveSmallIntegerField(default=0)
    done_total = models.PositiveIntegerField(default=0)
    seq = models.PositiveIntegerField(default=0)      # order ids, so a stale button can't deliver a newer order

class DungeonProfile(models.Model):
    """A player's «سیاه‌چال» wallet and record (game/dungeon.py): keys, the black-rune
    currency, and lifetime stats."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="dungeon")
    keys = models.IntegerField(default=0)
    keys_day = models.CharField(max_length=10, blank=True, default="")  # last daily refill (game day)
    # how much of today's refill came from bonuses (the «کلید سایه» relic, the gold subscription),
    # so a bonus that appears later the same day is still paid exactly once (game.dungeon.profile)
    keys_extra = models.IntegerField(default=0)
    black_runes = models.IntegerField(default=0)
    shadow_cores = models.IntegerField(default=0)   # «هسته‌ی سایه», spent on the black form
    best_difficulty = models.IntegerField(default=0)  # 0 none · 1 normal · 2 hard · 3 nightmare cleared
    runs = models.IntegerField(default=0)
    clears = models.IntegerField(default=0)
    best_room = models.IntegerField(default=0)
    # today's buys of the shop items with a daily cap (game.dungeon.SHOP «daily»): {key: n}
    shop_day = models.CharField(max_length=10, blank=True, default="")
    shop_bought = models.JSONField(default=dict, blank=True)


class DungeonRun(models.Model):
    """One trip through the dungeon. Its whole state is the JSON `state` (game/dungeon.py
    owns the schema); one ACTIVE run per player at a time."""

    ACTIVE, WON, LOST, QUIT = "active", "won", "lost", "quit"
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dungeon_runs")
    difficulty = models.CharField(max_length=16, default="normal")
    status = models.CharField(max_length=8, default=ACTIVE)
    state = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "status"], name="dungeonrun_user_status_idx")]


class EndlessScore(models.Model):
    """A player's deepest floor in the «بی‌انتها» dungeon this week (game/dungeon.py). The
    weekly table ranks by floor, ties going to whoever reached it first."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="endless_scores")
    week = models.CharField(max_length=10)        # game.season.week_key()
    best_floor = models.IntegerField(default=0)
    reached_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "week"], name="uq_endless_user_week")]
        indexes = [models.Index(fields=["week", "-best_floor", "reached_at"], name="endless_week_rank_idx")]


class EndlessWeek(models.Model):
    """One settled week of the «بی‌انتها» table: who placed where and what they got. Its unique
    `week` is the lock that pays a week exactly once."""

    week = models.CharField(max_length=10, unique=True)
    settled_at = models.DateTimeField(auto_now_add=True)
    results = models.JSONField(default=list)      # [{rank, user_id, floor, runes, cores}]


class UserRelic(models.Model):
    """An «اثر باستانی» a player holds until `expires_at` (game/relics.py). A repeat drop
    extends it; it is never permanent."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="relics")
    key = models.CharField(max_length=24)
    expires_at = models.DateTimeField()
    times = models.IntegerField(default=1)  # how many times it dropped (album)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="uq_user_relic")]


class RewardChest(models.Model):
    """A reward chest waiting to be opened by its owner (game/reward_chests.py). source tells
    where it came from ("worldboss"), ref which one (the boss id)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    chest_type = models.CharField(max_length=16)
    source = models.CharField(max_length=16)
    ref = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    opened_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "opened_at"], name="rewardchest_user_open_idx")]


class SubscriptionDiscount(models.Model):
    """A time-limited discount on a VIP subscription (game/subscription.py). tier is
    "gold", "silver" or "all". Set from the admin panel «تخفیف اشتراک»."""

    tier = models.CharField(max_length=8)
    percent = models.PositiveSmallIntegerField()
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(db_index=True)
    broadcast = models.BooleanField(default=False)
    cancelled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class GlobalSale(models.Model):
    """Store-wide % off every real-money (Toman) price: packs, custom buy, VIP,
    paid offers / ShopItem.price_toman. Gold/diamond shop prices are untouched.
    Set from the admin panel «تخفیف همگانی» (game/globalsale.py)."""

    percent = models.PositiveSmallIntegerField()
    reason = models.CharField(max_length=64, blank=True, default="")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(db_index=True)
    broadcast = models.BooleanField(default=False)
    cancelled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class DiscountCode(models.Model):
    """One «کد تخفیف» for real-money orders. All rules live in game/discounts.py; made in the web
    panel or the bot's admin menu. 0 / empty always means «no limit»."""

    PERCENT, AMOUNT = "percent", "amount"

    code = models.CharField(max_length=32, unique=True)   # game.discounts.normalize()d
    kind = models.CharField(max_length=8, default=PERCENT)
    value = models.PositiveIntegerField()                 # percent, or Toman
    max_off = models.PositiveIntegerField(default=0)      # Toman ceiling of a percent code
    min_order = models.PositiveIntegerField(default=0)
    targets = models.JSONField(default=list, blank=True)  # ["pack", "vip:gold", "item:12", …]; [] = everything but skins
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(default=0)
    per_user = models.PositiveIntegerField(default=1)
    first_buy = models.BooleanField(default=False)
    on_sale = models.BooleanField(default=False)          # also on an order that is already on sale
    only_user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    active = models.BooleanField(default=True)
    note = models.CharField(max_length=120, default="", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.code


class MiniAppError(models.Model):
    """A failure kept so the owner can see it in the admin panel (container logs are
    wiped on every deploy). kind = "server" (an API view crashed), "client" (a script error
    in the player's webview), or "bot" (an uncaught Telegram handler error). Old rows are
    pruned by telgame_site.mini.core.record_error."""

    kind = models.CharField(max_length=8)
    user_id = models.BigIntegerField(null=True, blank=True)
    where = models.CharField(max_length=120, blank=True, default="")
    message = models.CharField(max_length=300)
    detail = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class MiniAppProbe(models.Model):
    """One player's result of the Mini App reachability test (/apptest — see
    telgame_site/miniapp_views.py): which stages reached the server and how fast."""

    user_id = models.BigIntegerField(unique=True)
    sent_at = models.DateTimeField(null=True, blank=True)     # the bot sent the button
    html_at = models.DateTimeField(null=True, blank=True)     # the page request arrived
    report_at = models.DateTimeField(null=True, blank=True)   # the page's script reported
    opens = models.IntegerField(default=0)
    sdk_ok = models.BooleanField(default=False)    # Telegram.WebApp + initData present
    auth_ok = models.BooleanField(default=False)   # initData signature verified for this user
    img_ok = models.BooleanField(default=False)
    load_ms = models.IntegerField(null=True, blank=True)
    img_ms = models.IntegerField(null=True, blank=True)
    platform = models.CharField(max_length=24, default="", blank=True)
    version = models.CharField(max_length=16, default="", blank=True)
    failed_reported = models.BooleanField(default=False)   # the player tapped «باز نشد»


class AutoGift(models.Model):
    """Singleton (id=1): the admin's «شارژ همگانی خودکار» — every `interval_days` days
    every player gets this much gold / DNA / diamonds (game/autogift.py)."""

    enabled = models.BooleanField(default=False)
    interval_days = models.PositiveIntegerField(default=4)
    coins = models.BigIntegerField(default=0)
    dna = models.BigIntegerField(default=0)
    diamonds = models.IntegerField(default=0)
    last_at = models.DateTimeField(null=True, blank=True)   # when it last paid out
    runs = models.IntegerField(default=0)


class ActivityHour(models.Model):
    """One row per (player, day, hour) in which the player did anything (game/metrics.py)
    — what lets the admin stats compare «today at 15:00» with «yesterday at 15:00».
    `user_id` is a plain integer on purpose: this is a write-heavy log, not a relation."""

    user_id = models.BigIntegerField()
    day = models.CharField(max_length=10)  # "YYYY-MM-DD", game timezone
    hour = models.PositiveSmallIntegerField()
    private = models.BooleanField(default=False)  # used the private chat / a button this hour

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user_id", "day", "hour"], name="uq_activity_hour")]
        indexes = [models.Index(fields=["day", "hour"], name="activity_day_hour_idx")]


class ActionHour(models.Model):
    """How many times a game action (hunt, arena_attack, …) happened in one hour of one
    day — game/metrics.py. Lets the admin stats compare the same hour across days."""

    day = models.CharField(max_length=10)
    hour = models.PositiveSmallIntegerField()
    action = models.CharField(max_length=32)
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["day", "hour", "action"], name="uq_action_hour")]


class StatSnapshot(models.Model):
    """The game's totals at the end of one day (game/admin_stats.snapshot_today, hourly
    job; the day's last write wins) — what lets «آمار کلی» show how the economy and the
    player base moved over time, which live sums alone can't."""

    day = models.CharField(max_length=10, unique=True)   # "YYYY-MM-DD", game timezone
    users = models.IntegerField(default=0)
    creatures = models.IntegerField(default=0)
    coins = models.BigIntegerField(default=0)
    dna = models.BigIntegerField(default=0)
    diamonds = models.BigIntegerField(default=0)
    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class ButtonClick(models.Model):
    """Presses per day of one button key (`menu:hunt`, `dsp:offer`, …) — game/metrics.py."""

    day = models.CharField(max_length=10)
    key = models.CharField(max_length=48)
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["day", "key"], name="uq_button_click")]


class AnnouncementMark(models.Model):
    """«This broadcast DM was already sent» (game/announce.py) — one row per announcement
    key, e.g. `fest_start:1405-07`, so each goes out exactly once."""

    key = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Mailing(models.Model):
    """«پیام به خریدارها» (game/mailing.py): one message from the web panel to the players who paid. The bot
    sends it in id order; `last_user_id` is the last player it took, so a restart goes on from there."""
    DRAFT, SENDING, DONE, STOPPED = "draft", "sending", "done", "stopped"

    text = models.TextField()
    days = models.PositiveIntegerField(default=0)   # paid in the last N days; 0 = ever
    button = models.CharField(max_length=24, blank=True, default="")   # "deal:13", "pack:5", "store", …
    label = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=10, default=DRAFT, db_index=True)
    test = models.BooleanField(default=False)   # «send me a copy first», taken by the bot
    total = models.PositiveIntegerField(default=0)
    sent = models.PositiveIntegerField(default=0)
    blocked = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    last_user_id = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class ReferralWeekPrize(models.Model):
    """One row per ISO week whose «top inviters» prize was paid — the unique week makes the
    payout happen once even if two processes run the job (game/referral.py)."""
    week = models.CharField(max_length=10, unique=True)
    winners = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class GroupBoss(models.Model):
    """«باس گروه» — a boss that appears in one group; anyone there hits it with the button
    under its message (game/group_boss.py)."""
    ACTIVE, DEAD, ESCAPED = "active", "dead", "escaped"
    group = models.ForeignKey("Group", on_delete=models.CASCADE, related_name="bosses")
    name = models.CharField(max_length=64)
    element = models.CharField(max_length=16)
    max_hp = models.BigIntegerField()
    hp = models.BigIntegerField()
    status = models.CharField(max_length=10, default=ACTIVE, db_index=True)
    message_id = models.BigIntegerField(null=True, blank=True)
    last_hitter = models.BigIntegerField(null=True, blank=True)
    spawned_at = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField()
    settled = models.BooleanField(default=False)


class GroupBossHit(models.Model):
    boss = models.ForeignKey("GroupBoss", on_delete=models.CASCADE, related_name="hits")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    damage = models.BigIntegerField(default=0)
    hits = models.IntegerField(default=0)
    first_hit_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["boss", "user"], name="uq_groupboss_user")]


class GroupWeekScore(models.Model):
    """«لیگ گروه‌ها» — a group's points in one ISO week (game/group_war.py)."""
    group = models.ForeignKey("Group", on_delete=models.CASCADE, related_name="week_scores")
    week = models.CharField(max_length=10)
    points = models.BigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "week"], name="uq_group_week")]
        indexes = [models.Index(fields=["week", "-points"], name="groupweek_rank_idx")]


class GroupWeekPrize(models.Model):
    week = models.CharField(max_length=10, unique=True)
    winners = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class GroupWar(models.Model):
    """«جنگ گروه‌ها» — one group challenges another for 24 hours (game/group_war.py)."""
    PENDING, ACTIVE, SETTLED, EXPIRED = "pending", "active", "settled", "expired"
    code = models.CharField(max_length=8, unique=True)
    group_a = models.ForeignKey("Group", on_delete=models.CASCADE, related_name="wars_started")
    group_b = models.ForeignKey("Group", null=True, blank=True, on_delete=models.CASCADE, related_name="wars_accepted")
    created_by = models.BigIntegerField()
    status = models.CharField(max_length=10, default=PENDING, db_index=True)
    score_a = models.BigIntegerField(default=0)
    score_b = models.BigIntegerField(default=0)
    winner = models.ForeignKey("Group", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)


class FriendChallenge(models.Model):
    """«چالش رفیق» — a share link to fight the sharer's kaiju with a guest kaiju (game/challenge.py)."""
    code = models.CharField(max_length=12, unique=True)
    challenger = models.ForeignKey(User, on_delete=models.CASCADE, related_name="challenges")
    creature_name = models.CharField(max_length=64)
    element = models.CharField(max_length=16)
    power = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()


class ChallengeRun(models.Model):
    challenge = models.ForeignKey("FriendChallenge", on_delete=models.CASCADE, related_name="runs")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    round = models.IntegerField(default=0)
    my_hp = models.IntegerField(default=100)
    foe_hp = models.IntegerField(default=100)
    log = models.JSONField(default=list)
    finished = models.BooleanField(default=False)
    won = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["challenge", "user"], name="uq_challenge_user")]


class FriendLink(models.Model):
    """One row per pair. Pending does not count toward the 20-friend cap."""

    PENDING, FRIENDS, DECLINED = "pending", "friends", "declined"
    user_lo = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_lo")
    user_hi = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_hi")
    status = models.CharField(max_length=12, default=PENDING, db_index=True)
    asked_by_id = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user_lo", "user_hi"], name="uq_friend_pair")]


class FriendMark(models.Model):
    """One row per (kind, actor, target, day): a visit, a cheer, a spar, or a ping."""

    VISIT, CHEER, SPAR, PING = "visit", "cheer", "spar", "ping"
    kind = models.CharField(max_length=8)
    actor = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_marks_out")
    target = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_marks_in")
    day = models.CharField(max_length=10)
    seen = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "actor", "target", "day"], name="uq_friend_mark")]


class SpitMatch(models.Model):
    """One «تف‌بازی» match (game/spitgame.py): an invite or a place in the queue, then the
    match itself. The group message and the Mini App both play on this row, so a restart of
    either process loses nothing. `state` is the rules' dict (game/spit_rules.py) and holds
    the players' secrets: only show what its `view` returns.

    `rev` goes up whenever the group message would look different; `shown` is the `rev` it
    was last drawn with (bot/handlers/spit.py keeps them equal)."""

    INVITE, QUEUE, LIVE, DONE, OFF = "invite", "queue", "live", "done", "off"

    game = models.CharField(max_length=8, blank=True, default="")   # "" = whoever accepts picks it
    status = models.CharField(max_length=8, default=INVITE)
    a = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    b = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    solo = models.BooleanField(default=False)                        # b is the practice computer
    chat_id = models.BigIntegerField(null=True, blank=True)
    message_id = models.BigIntegerField(null=True, blank=True)
    code = models.CharField(max_length=12, null=True, blank=True, unique=True)   # an invite link
    # sent from any chat through inline mode («@bot» → a game): Telegram's id of that message.
    # «~» in front = the message can't be edited any more (the match goes on in the Mini App)
    inline_id = models.CharField(max_length=80, null=True, blank=True, unique=True)
    state = models.JSONField(default=dict)
    rev = models.PositiveIntegerField(default=1)
    shown = models.PositiveIntegerField(default=0)
    deadline = models.DateTimeField(null=True, blank=True)           # of the round / invite / queue place
    winner = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    why = models.CharField(max_length=10, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "deadline"], name="spit_status_deadline_idx"),
            models.Index(fields=["chat_id", "status"], name="spit_chat_status_idx"),
        ]


class SpitWeekPrize(models.Model):
    """One row per ISO week whose «تف‌بازی» top-3 prize was paid; the unique week makes the payout
    happen once even if two processes run the job (game/spitgame.settle_due_week)."""
    week = models.CharField(max_length=10, unique=True)
    winners = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class BotOutbox(models.Model):
    """A message the web process (Mini App) queued for the bot process to send
    (game/outbox.py) — e.g. «someone outbid you». Deleted as soon as the bot takes it."""

    kind = models.CharField(max_length=32)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class Tournament(models.Model):
    """One «🏟 جام آخر هفته» (game/tournament.py), keyed by ISO week: registration → draw
    into groups of up to 8 → three hourly knockout rounds on Friday night."""

    REGISTRATION = "registration"
    RUNNING = "running"
    FINISHED = "finished"

    week_key = models.CharField(max_length=10, unique=True)
    status = models.CharField(max_length=14, default=REGISTRATION)
    round = models.PositiveSmallIntegerField(default=0)  # the round waiting to be played (1..3)
    created_at = models.DateTimeField(auto_now_add=True)


class TournamentEntry(models.Model):
    """A player's seat in one tournament. `creature` is who they'll field in the next
    round (changeable until it starts); `place` is filled when they go out or win."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="entries")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    creature = models.ForeignKey(Creature, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    group_no = models.PositiveSmallIntegerField(default=0)   # 0 until the draw
    alive = models.BooleanField(default=True)
    place = models.PositiveSmallIntegerField(default=0)       # 1 champion, 2 runner-up, 3 semi-final, 5 earlier
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tournament", "user"], name="uq_tournament_entry")]
        indexes = [models.Index(fields=["tournament", "group_no"], name="tournament_group_idx")]


class TournamentMatch(models.Model):
    """One knockout match. `b` is NULL for a bye. The fielded creatures' power/element are
    stored at the moment the round is played, so the bracket can show why someone won."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="matches")
    group_no = models.PositiveSmallIntegerField()
    round = models.PositiveSmallIntegerField()
    slot = models.PositiveSmallIntegerField()  # winners of slots 2k and 2k+1 meet in slot k next round
    a = models.ForeignKey(TournamentEntry, on_delete=models.CASCADE, related_name="+")
    b = models.ForeignKey(TournamentEntry, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    winner = models.ForeignKey(TournamentEntry, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    power_a = models.IntegerField(default=0)
    power_b = models.IntegerField(default=0)
    element_a = models.CharField(max_length=16, default="", blank=True)
    element_b = models.CharField(max_length=16, default="", blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tournament", "group_no", "round", "slot"], name="uq_tournament_match")
        ]


class Team(models.Model):
    """A player's chosen squad of up to three creatures for 3v3 team battles
    (game/teambattle.py, used by the campaign). Slots are nullable and SET_NULL so
    fusing or releasing a creature just empties its slot rather than erroring."""

    owner = models.OneToOneField(User, on_delete=models.CASCADE, related_name="team")
    slot1 = models.ForeignKey(Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    slot2 = models.ForeignKey(Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    slot3 = models.ForeignKey(Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    def creatures(self) -> list:
        return [c for c in (self.slot1, self.slot2, self.slot3) if c is not None]

    def __str__(self) -> str:
        return f"team of {self.owner_id}"


class DefenseTeam(models.Model):
    """Up to three creatures that DEFEND this player in the arena (game/defense.py). When
    someone attacks, the one that fares best against the attacker's creature is picked
    automatically. Independent of Team: a creature may sit in both. Empty → the active
    creature defends, as before."""

    owner = models.OneToOneField(User, on_delete=models.CASCADE, related_name="defense_team")
    slot1 = models.ForeignKey(Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    slot2 = models.ForeignKey(Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    slot3 = models.ForeignKey(Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"defense team of {self.owner_id}"


class CodexEntry(models.Model):
    """One species a player has discovered (ever owned). Persistent so the Codex
    stays complete even after the creature is fused or released. Recorded lazily
    from currently-owned creatures whenever the Codex is viewed (game/codex.py)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="codex_entries")
    species = models.CharField(max_length=64)
    discovered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "species"], name="uq_codex_entry")
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.species}"


class PassProgress(models.Model):
    """A player's Battle Pass progress for one season.

    Seasons aren't a table — the key is derived from the date (game/battlepass),
    so a new month just makes a fresh row on first award and the old one is kept
    as history. `premium` is the paid track unlock; `free_claimed` /
    `premium_claimed` are the highest tier already collected on each track, so a
    claim just grants everything between there and the current tier."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="pass_progress")
    season_key = models.CharField(max_length=10)  # e.g. "2026-08"
    points = models.IntegerField(default=0)
    premium = models.BooleanField(default=False)
    free_claimed = models.IntegerField(default=0)
    premium_claimed = models.IntegerField(default=0)
    royal_claimed = models.IntegerField(default=0)  # «مسیر سلطنتی» (gold subscription track)
    skin_key = models.CharField(max_length=48, default="", blank=True)  # the exclusive picked at the last tier ("shards" = owned all three)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "season_key"], name="uq_pass_progress")
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.season_key} pts={self.points}{' ✦' if self.premium else ''}"


class AchievementClaim(models.Model):
    """Records that `user` has claimed the reward for achievement `key`.

    Achievements themselves are defined in code (game/achievements.py) and their
    progress is derived from live state, so nothing about the *definition* lives
    here — this table only remembers which one-time rewards a player has already
    taken, so they can't be claimed twice."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="achievement_claims")
    key = models.CharField(max_length=48)
    claimed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="uq_achievement_claim")
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.key}"


class Egg(models.Model):
    """An egg laid in the Monster Cave, incubating on its own timer.

    Split from BreedingJob on purpose: BreedingJob is only the *mating* phase
    (parents locked). When that finishes the parents are freed and one of these
    is laid, so the player can send a new pair into the cave while this egg keeps
    incubating — there can be several eggs at once.

    The egg's contents stay a mystery: the rarity/species roll happens at hatch,
    from the recipe frozen here at lay time (base rarity, upgrade odds, both
    parents' name/element, inherited level). Freezing the recipe means hatching
    doesn't depend on the now-freed parents, which may have been leveled, used,
    or even sent back into the cave in the meantime."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="eggs")
    base_rarity = models.CharField(max_length=16, default="common")  # the TOP attainable rarity
    upgrade_chance = models.FloatField(default=0.0)                  # P(hit base_rarity)
    # what the egg becomes on a miss. Empty for legacy eggs → hatch() falls back to
    # one tier below base_rarity (the old behaviour).
    fallback_rarity = models.CharField(max_length=16, default="", blank=True)
    parent_a_name = models.CharField(max_length=64)
    parent_a_element = models.CharField(max_length=16)
    parent_b_name = models.CharField(max_length=64)
    parent_b_element = models.CharField(max_length=16)
    inherit_level = models.IntegerField(default=1)
    started_at = models.DateTimeField(auto_now_add=True)
    finishes_at = models.DateTimeField()
    notified = models.BooleanField(default=False)  # "egg ready to hatch" DM sent
    # laid in the cave (black-market eggs are not): gives the hatch «پوسته‌ی تخم» dust
    from_cave = models.BooleanField(default=True)
    # both parents had the same rarity (and the egg can miss): counts for the cave pity
    same_rarity = models.BooleanField(default=False)

    class Meta:
        ordering = ("finishes_at",)

    def __str__(self) -> str:
        return f"egg<{self.parent_a_name}+{self.parent_b_name}> ({self.owner_id})"


class WordRewardClaim(models.Model):
    """Cooldown for the group chat's periodic reward words.

    One row per (user, group), NOT per word: «جایزه», «شانس», «گنج» and the rest
    all read and write this same timestamp, which is what makes their cooldown
    shared. Storing it per word would let someone cycle the synonyms and collect
    once per word."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="word_rewards")
    # string reference: Group is declared further down this module
    group = models.ForeignKey("Group", on_delete=models.CASCADE, related_name="word_rewards")
    last_claimed_at = models.DateTimeField()
    total_claims = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "group"], name="uq_word_reward_claim")
        ]

    def __str__(self) -> str:
        return f"{self.user_id}@{self.group_id} x{self.total_claims}"


class SpeedupCard(models.Model):
    """Consumable items that shave time off the active BuildingUpgrade. `minutes`
    is one of game.constants.SPEEDUP_MINUTES — a fixed, small set of denominations,
    so a per-(owner, minutes) counter is simpler than a row-per-card table."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="speedup_cards")
    minutes = models.IntegerField()
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "minutes"], name="uq_owner_speedup_minutes")
        ]

    def __str__(self) -> str:
        return f"{self.minutes}m x{self.count} ({self.owner_id})"


class Group(models.Model):
    id = models.BigIntegerField(primary_key=True)  # telegram chat id
    title = models.CharField(max_length=128, null=True, blank=True)
    guardian_creature = models.ForeignKey(
        Creature, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    raid_level = models.IntegerField(default=1)  # climbs each time the group fells a raid boss
    # per-group scheduled special drops at a randomised time: the diamond vein once per
    # ~24h and the energy capsule once per ~12h (game/groupdrops.due_spawns)
    next_vein_at = models.DateTimeField(null=True, blank=True)
    next_capsule_at = models.DateTimeField(null=True, blank=True)
    # who added the bot here (the FIRST adder only) and the «real players» steps they were paid
    # for (game/group_growth.py)
    added_by = models.BigIntegerField(null=True, blank=True, db_index=True)
    added_at = models.DateTimeField(null=True, blank=True)
    adder_step = models.IntegerField(default=0)
    # «باس گروه» (game/group_boss.py): when the next one may appear here
    boss_next_at = models.DateTimeField(null=True, blank=True)
    # «قفل پایگاه»: while on, only the group's admins may «ثبت پایگاه» / «حذف پایگاه» here
    # (off = anyone in an alliance may; owner, 2026-11-13)
    base_locked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.title or str(self.id)


class GroupDrop(models.Model):
    """A flash reward dropped into a group chat. The bot posts a message with a
    claim button; the FIRST member to tap it wins a random reward scaled to their
    own level/power. `claimed_by` null = still up for grabs. Reliability note:
    claiming is a button (callback query), which always reaches the bot regardless
    of group privacy mode — unlike reading a chat message."""

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="drops")
    kind = models.CharField(max_length=24)  # one of game.groupdrops.DROP_KINDS
    message_id = models.IntegerField(null=True, blank=True)  # set after posting, for expiry edits
    claimed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    claimed_at = models.DateTimeField(null=True, blank=True)  # when the winner claimed it
    reward_json = models.TextField(blank=True, default="")  # what the winner got, for display
    expires_at = models.DateTimeField()
    expired_notified = models.BooleanField(default=False)  # message edited to "expired"
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.kind}@{self.group_id} {'claimed' if self.claimed_by_id else 'open'}"


class RaidBoss(models.Model):
    # raids are alliance-based now: a boss belongs to ONE alliance and only its members
    # fight it. `group` is kept (nullable) only to know which chat the احضار was posted in.
    group = models.ForeignKey(Group, null=True, blank=True, on_delete=models.SET_NULL, related_name="raid_bosses")
    alliance = models.ForeignKey("Alliance", null=True, blank=True, on_delete=models.CASCADE, related_name="raid_bosses")
    name = models.CharField(max_length=64)
    element = models.CharField(max_length=16)
    level = models.IntegerField(default=1)  # the alliance's raid level when this boss spawned
    max_hp = models.IntegerField()
    current_hp = models.IntegerField()
    is_active = models.BooleanField(default=True)
    spawned_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.name} ({self.current_hp}/{self.max_hp})"


class RaidDamageLog(models.Model):
    raid = models.ForeignKey(RaidBoss, on_delete=models.CASCADE, related_name="damage_logs")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    creature = models.ForeignKey(Creature, on_delete=models.CASCADE)
    damage = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class GroupMembership(models.Model):
    group = models.ForeignKey(Group, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    # when they LEFT this group (None = still in, as far as we know) — game/group_presence.py
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "user"], name="uq_group_member")]


class GroupEventLog(models.Model):
    group = models.ForeignKey(Group, on_delete=models.CASCADE)
    event_key = models.CharField(max_length=32)
    day = models.CharField(max_length=10)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["group", "event_key", "day"], name="uq_group_event")
        ]


class DailyActionLog(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    action = models.CharField(max_length=32)
    day = models.CharField(max_length=10)  # "YYYY-MM-DD" in the game timezone (game.daily.today_str)
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "action", "day"], name="uq_daily_action")
        ]


class MissionClaim(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    mission_key = models.CharField(max_length=32)
    day = models.CharField(max_length=10)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "mission_key", "day"], name="uq_mission_claim")
        ]


class InteractiveBattle(models.Model):
    group = models.ForeignKey(Group, on_delete=models.CASCADE)

    player_a = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    player_b = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    creature_a = models.ForeignKey(Creature, on_delete=models.CASCADE, related_name="+")
    creature_b = models.ForeignKey(Creature, on_delete=models.CASCADE, related_name="+")

    hp_a = models.IntegerField()
    hp_b = models.IntegerField()
    skill_uses_a = models.IntegerField(default=2)
    skill_uses_b = models.IntegerField(default=2)
    shield_active_a = models.BooleanField(default=False)
    shield_active_b = models.BooleanField(default=False)
    stunned_a = models.BooleanField(default=False)
    stunned_b = models.BooleanField(default=False)
    # equipment-power state that must outlive a turn: {"a": {"revived", "undying", "bleed", "guard"}, "b": …}
    perk_state = models.JSONField(default=dict, blank=True)

    turn = models.CharField(max_length=1)  # "a" or "b"
    status = models.CharField(max_length=16, default="pending")  # pending/active/finished/declined
    log = models.TextField(default="", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class DuelLog(models.Model):
    group = models.ForeignKey(Group, on_delete=models.CASCADE)
    challenger = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    opponent = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    winner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    wager_gold = models.IntegerField(default=0)
    log_text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class AttackLog(models.Model):
    """One arena raid. `defender` is null for a bot opponent — those exist so the
    arena still works on a small player base, and `defender_label` keeps the fake
    lab name that was shown so the defender's raid history reads consistently."""

    attacker = models.ForeignKey(User, on_delete=models.CASCADE, related_name="attacks_made")
    defender = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.CASCADE, related_name="attacks_received"
    )
    # 255, not 64: lab_display() embeds a subscription badge as a full <tg-emoji …> tag
    # (~45 chars) plus the HTML-escaped lab name (up to 32 raw, more once escaped), so a
    # subscriber's label overflowed varchar(64) and every raid on them crashed silently.
    attacker_label = models.CharField(max_length=255, default="")  # attacker's lab name at raid time
    attacker_power = models.IntegerField(default=0)              # attacker's creature power at raid time
    defender_label = models.CharField(max_length=255)  # lab name shown at raid time (real or fake)
    is_fake_defender = models.BooleanField(default=False)
    attacker_won = models.BooleanField()
    loot_gold = models.IntegerField(default=0)
    loot_dna = models.IntegerField(default=0)
    cup_delta = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    defender_notified = models.BooleanField(default=False)  # "you were raided" DM sent to the defender
    revenge_taken = models.BooleanField(default=False)      # defender has revenged this attack
    # a group «اتک» (bot/handlers/group.py): reported to the defender like a raid, but never
    # revengeable — the arena revenge paid cups for a fight that happened outside the arena
    from_group = models.BooleanField(default=False)
    # when the defender took revenge for it — counts the daily per-attacker cap (game/arena.py)
    revenged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            # "recent raids on me" (arena home, revenge list) and "my arena wins"
            # (transfer gate, story quests) — both were sorting/counting hundreds of rows
            models.Index(fields=["defender", "-created_at"], name="attacklog_def_recent_idx"),
            models.Index(fields=["attacker", "attacker_won"], name="attacklog_atk_won_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.attacker_id} -> {self.defender_label} ({'W' if self.attacker_won else 'L'})"


class SeasonResult(models.Model):
    """A player's finishing position in one weekly cup season.

    Written when a season is closed out. `cup_before` is what they ended on and
    `cup_after` is the floor they were reset to — kept so the history explains
    itself without re-deriving the reset formula that was in force at the time."""

    week_key = models.CharField(max_length=10)  # ISO "YYYY-Www", e.g. 2026-W33
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="season_results")
    rank = models.IntegerField()
    cup_before = models.IntegerField()
    cup_after = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["week_key", "user"], name="uq_season_result")
        ]
        ordering = ("-week_key", "rank")

    def __str__(self) -> str:
        return f"{self.week_key} #{self.rank} — {self.user_id}"


class SeasonState(models.Model):
    """Single-row table remembering which week has already been closed out, so a
    season is never settled twice no matter how often the check runs."""

    last_closed_week = models.CharField(max_length=10, null=True, blank=True)
    # the cup season is two weeks long (game.season.season_key, the start date) — the
    # weekly alliance league / raid still settle on last_closed_week
    last_closed_season = models.CharField(max_length=10, null=True, blank=True)
    # last day the daily alliance-treasury reward was paid out (YYYY-MM-DD), so it
    # settles exactly once per day like the weekly close settles once per week
    last_treasury_day = models.CharField(max_length=10, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"last closed: {self.last_closed_week or '—'}"


class EmojiOverride(models.Model):
    """Maps a semantic key (e.g. "coin") to a Telegram Premium custom emoji, set by
    the bot owner via /set_emoji. Rendered with <tg-emoji emoji-id="..."> in HTML
    messages; falls back to `placeholder` for everyone else (non-Premium viewers
    still see `placeholder` too — Premium is what unlocks the custom graphic)."""

    key = models.CharField(max_length=32, unique=True)
    custom_emoji_id = models.CharField(max_length=64)
    placeholder = models.CharField(max_length=16)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.key} -> {self.placeholder}"


class ButtonEmojiOverride(models.Model):
    """Premium custom emoji shown as a button's leading icon, set by the owner.

    Separate from EmojiOverride on purpose: message-body emoji are rendered with
    <tg-emoji> inside HTML text, while a button icon is a bare
    `icon_custom_emoji_id` field on InlineKeyboardButton. They're different
    mechanisms with different keys, so the owner can style a button independently
    of the matching in-text emoji."""

    key = models.CharField(max_length=48, unique=True)  # one of game.button_emoji.BUTTON_EMOJI_DEFS
    custom_emoji_id = models.CharField(max_length=64)
    placeholder = models.CharField(max_length=16)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.key} -> {self.placeholder}"


class ButtonStyleOverride(models.Model):
    """Remaps one semantic button *role* to a Telegram button colour.

    Rows only exist for roles that differ from game.button_style.ROLE_DEFS, so an
    empty table means "stock palette" — which keeps the default reachable by
    deletion rather than by storing a copy of it."""

    role = models.CharField(max_length=32, unique=True)  # one of game.button_style.ROLE_DEFS
    style = models.CharField(max_length=16, blank=True)  # "" | primary | success | danger
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.role} -> {self.style or 'none'}"


class ButtonKeyStyle(models.Model):
    """Colour for one *specific* button, overriding whatever its role says.

    Keyed by game.button_emoji.BUTTON_EMOJI_DEFS — the same registry that names
    buttons for their Premium icons — so the panel can show one row per button
    with both its icon and its colour. Only buttons built with an ``emoji_key``
    can be targeted this way; everything else follows its role.

    A missing row means "follow the role". An empty ``style`` is different: it
    means the operator explicitly asked for no colour on this one button."""

    key = models.CharField(max_length=48, unique=True)
    style = models.CharField(max_length=16, blank=True)  # "" | primary | success | danger
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.key} -> {self.style or 'none'}"


class ThemeLoadout(models.Model):
    """A saved "look" of the bot — emoji + button colours, stored as one JSON blob.

    The payload is denormalised on purpose. A loadout is a *snapshot*, so it must
    keep meaning what it meant on the day it was saved; foreign keys to the live
    override tables would let editing today's theme silently rewrite yesterday's
    saved one. It also makes export/import a file copy instead of a graph walk.

    Contains no game state — see game/theme.py for why."""

    name = models.CharField(max_length=48, unique=True)
    note = models.CharField(max_length=200, blank=True, default="")
    payload = models.TextField()  # JSON, schema game.theme.SNAPSHOT_VERSION
    is_active = models.BooleanField(default=False)  # last one applied
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-is_active", "name")

    def __str__(self) -> str:
        return f"{self.name}{' ✓' if self.is_active else ''}"


class RequiredChannel(models.Model):
    """A channel players must join before using the bot at all (enforced by
    bot.middleware.enforce_force_join). Added by forwarding a message from the
    channel — chat_id/username/title come straight from that forward, never typed."""

    chat_id = models.BigIntegerField(unique=True)  # telegram channel/group id (a «bot» row: a stable synthetic id)
    kind = models.CharField(max_length=16, default="channel")  # "channel", "group" or "bot"
    username = models.CharField(max_length=64, null=True, blank=True)  # without '@'
    title = models.CharField(max_length=128, null=True, blank=True)
    invite_link = models.CharField(max_length=256, null=True, blank=True)
    reward_coins = models.IntegerField(default=0)
    reward_dna = models.IntegerField(default=0)
    reward_diamonds = models.IntegerField(default=0)
    expires_at = models.DateTimeField(null=True, blank=True)  # null = permanent
    created_at = models.DateTimeField(auto_now_add=True)
    # kind «bot»: «has this player started that other bot?» comes from ITS api (game/force_join.py
    # bot_started) — GET <api_url>?user_id=<id> with the X-API-Key header, set in the owner panel
    api_url = models.CharField(max_length=256, null=True, blank=True)
    api_key = models.CharField(max_length=128, null=True, blank=True)

    def __str__(self) -> str:
        return self.title or (f"@{self.username}" if self.username else str(self.chat_id))


class ChannelJoinClaim(models.Model):
    """Records that `user` already collected the join reward for `channel`, so
    leaving and rejoining can't be used to farm the reward repeatedly."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    channel = models.ForeignKey(RequiredChannel, on_delete=models.CASCADE)
    claimed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "channel"], name="uq_channel_join_claim")
        ]


class ShopItem(models.Model):
    """An owner-authored shop offer (game/itemshop.py). A single item OR a multi-part
    «pack» — the contents are a JSON list of reward components (coins/dna/diamonds/
    speedup/creature/equipment). Priced in coins and/or diamonds, both optional."""

    title = models.CharField(max_length=64)
    emoji = models.CharField(max_length=8, default="🎁")
    description = models.CharField(max_length=256, blank=True, default="")
    price_coins = models.IntegerField(default=0)
    price_diamonds = models.IntegerField(default=0)
    # real money (card-to-card, game/purchase.py): when set the item is bought only through a
    # receipt the owner approves, and the gold/diamond prices stay 0
    price_toman = models.BigIntegerField(default=0)
    contents_json = models.TextField(default="[]")  # list[{"type": ..., ...}]
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    max_per_user = models.IntegerField(default=0)  # 0 = unlimited; N = each player may buy at most N
    created_at = models.DateTimeField(auto_now_add=True)
    # «پیشنهاد ویژه»: also pushed in the Mini App (a once-a-day popup, a bubble on the home
    # screen, the top of the shop) until offer_ends_at. offer_discount is the «-N%» shown with
    # a crossed-out «was» price; offer_art names a picture in telgame_site/mini/static/img.
    is_offer = models.BooleanField(default=False)
    offer_ends_at = models.DateTimeField(null=True, blank=True)
    offer_discount = models.PositiveSmallIntegerField(default=0)
    offer_art = models.CharField(max_length=32, blank=True, default="")
    # rotating real-money deals in the buy store (game/paid_offers.py). Empty = classic
    # one-off «پیشنهاد ویژه». daily/weekly items sit in a pool and a deterministic pick
    # for the current Tehran day/week is shown; offer_period_limit caps buys per period.
    offer_cadence = models.CharField(max_length=12, blank=True, default="")  # "" | daily | weekly
    offer_period_limit = models.PositiveSmallIntegerField(default=1)

    def __str__(self) -> str:
        return f"{self.title} ({self.price_coins}c/{self.price_diamonds}d)"


class ShopItemPurchase(models.Model):
    """How many times a given player has bought a given owner-authored ShopItem —
    used to enforce ShopItem.max_per_user."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    item = models.ForeignKey(ShopItem, on_delete=models.CASCADE, related_name="purchases")
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "item"], name="uq_shop_purchase")]


class PaidOfferClaim(models.Model):
    """Per-period buy count for a daily/weekly paid deal (Tehran day or ISO week key)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="paid_offer_claims")
    item = models.ForeignKey(ShopItem, on_delete=models.CASCADE, related_name="period_claims")
    period_key = models.CharField(max_length=24)  # "d:2026-11-25" | "w:2026-W48"
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "item", "period_key"], name="uq_paid_offer_claim"),
        ]


class CreaturePickTicket(models.Model):
    """One unused ticket = one player-chosen creature (paid-offer «اساطیری دلخواه»).

    Granted by itemshop ``creature_pick`` components; redeemed when the player picks a
    species from ``constants.SPECIES`` (name implies element)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="creature_pick_tickets")
    rarity = models.CharField(max_length=16, default="mythic")
    # Prestige stars on redeem (login calendar day 30 = 2★; default 1).
    star_level = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)
    result_creature = models.ForeignKey(
        "Creature", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )


class BotConfig(models.Model):
    """Single-row (id=1) table of owner-tunable global settings that aren't part of
    a theme/loadout and aren't game state — e.g. the public "game group" the bot
    invites players into from the main menu. Read through an in-memory cache
    (game.botconfig) because it's consulted while building keyboards in async
    handler code, where a lazy DB query would raise SynchronousOnlyOperation."""

    group_game_url = models.CharField(max_length=256, default="", blank=True)  # https://t.me/... invite/link
    group_game_title = models.CharField(max_length=48, default="", blank=True)  # button label override
    # owner-configurable "buy in-game" button shown at the bottom of the main menu —
    # can point anywhere (a payment bot, a channel post, a site). Empty = no button.
    buy_url = models.CharField(max_length=256, default="", blank=True)
    buy_title = models.CharField(max_length=48, default="", blank=True)  # button label override
    backup_interval_hours = models.IntegerField(default=0)  # 0 = auto-backup off
    backup_last_at = models.DateTimeField(null=True, blank=True)  # last auto-backup sent
    # where auto-backups are sent; null = the owner's own DM (the default)
    backup_chat_id = models.BigIntegerField(null=True, blank=True)
    # diamonds charged for an instant full energy refill (the «شارژ انرژی» button).
    # Owner-tunable from the admin panel; read through the game.botconfig cache because
    # the refill button is built inside async handler code.
    energy_refill_diamonds = models.IntegerField(default=25)
    # ── in-bot purchase (buy gold/DNA/diamonds with real money) ───────────────
    # Toman price per unit the owner charges; 0 on a resource = not for sale.
    buy_price_per_gold = models.FloatField(default=0.0)      # Toman per 1 gold
    buy_price_per_dna = models.FloatField(default=0.0)       # Toman per 1 DNA
    buy_price_per_diamond = models.FloatField(default=0.0)   # Toman per 1 diamond
    buy_card_number = models.CharField(max_length=64, default="", blank=True)
    buy_card_holder = models.CharField(max_length=96, default="", blank=True)
    buy_min_toman = models.BigIntegerField(default=0)  # minimum purchase (0 = no minimum)
    # channel where every in-bot purchase report is posted (0/None = only the owner's DM).
    # The bot must be an admin of this channel to post there.
    buy_channel_id = models.BigIntegerField(null=True, blank=True)
    # Zibal online gateway (alongside card-to-card). Merchant is Fernet-encrypted;
    # empty + zibal_test_mode=False falls back to env ZIBAL_MERCHANT.
    zibal_enabled = models.BooleanField(default=False)
    zibal_test_mode = models.BooleanField(default=False)  # forces merchant="zibal"
    zibal_merchant_enc = models.TextField(default="", blank=True)
    # Must match the website domain registered on the Zibal merchant (e.g. https://starsino.ir).
    # Empty → PUBLIC_BASE_URL / WEBHOOK_URL.
    zibal_callback_base = models.CharField(max_length=256, default="", blank=True)
    # exclusive skins for real money (game/skin_sales.py): open?, and the day the weekly release began
    skin_sale_on = models.BooleanField(default=False)
    comeback_on = models.BooleanField(default=True)   # «هدیه‌ی برگشت» messages (game/comeback.py)
    skin_sale_start = models.DateField(null=True, blank=True)
    # the season pass (game/battlepass.py): the first season with day-by-day tiers and a skin at the end
    # ("" = every season), the owner's own choice of a season's three skins, and who gets one
    pass_timed_from = models.CharField(max_length=10, default="", blank=True)
    pass_skins = models.JSONField(default=dict, blank=True)   # {"sh_1405_11": ["simurgh_exclusive", ...]}
    pass_skin_for = models.CharField(max_length=8, default="gold")   # all / premium / gold
    # the owner's own prize sizes (game/rewards.py): {"all": percent, "rates": {key: hunts}}
    reward_rates = models.JSONField(default=dict, blank=True)
    # Owner ops hub: a Topics-enabled group where backups / purchase logs / etc. land
    # instead of the owner's DM. Receipt photos with approve buttons stay in PV.
    ops_chat_id = models.BigIntegerField(null=True, blank=True)
    ops_topics_json = models.TextField(default="", blank=True)  # {"backup": thread_id, ...}
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"group={self.group_game_url or '—'}"


class TutorialVideo(models.Model):
    """The video of one «آموزش‌ها» entry (game.tutorials.TUTORIALS), uploaded by the owner from
    the admin panel. Only the Telegram file_id is kept: the text lives in code."""

    key = models.CharField(max_length=32, unique=True)
    file_id = models.CharField(max_length=255)
    kind = models.CharField(max_length=12, default="video")  # "video" | "animation" | "document"
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"tutorial {self.key} ({self.kind})"


class DailyShopOffer(models.Model):
    """Owner-editable pricing/availability for one rotating daily-shop offer. There's
    one row per game.shop POOL key — the offer's contents/title/emoji stay defined in
    code (keyed by `key`), and the owner only tunes price / currency / on-off from the
    admin panel. Rows are seeded lazily from the code defaults on first read."""

    key = models.CharField(max_length=32, unique=True)
    cost = models.IntegerField(default=0)
    currency = models.CharField(max_length=12, default="coins")  # "coins" | "diamonds"
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.key}: {self.cost} {self.currency}{'' if self.is_active else ' (off)'}"


class DailyShopDay(models.Model):
    """A per-day schedule for the daily shop, on a repeating 3-day cycle. `slot` is
    `date.toordinal() % 3`, so the same slot recurs every 3 days — which is exactly
    the "if a day isn't set, repeat what it was 3 days ago" behaviour: a configured
    slot keeps showing until the owner reconfigures it. `offers_json` is the ordered
    list of {key, cost, currency} shown that day (first = featured). An unconfigured
    slot falls back to the default rotating pool."""

    slot = models.IntegerField(unique=True)  # date.toordinal() % 3
    offers_json = models.TextField(default="[]")  # [{"key","cost","currency"}]
    configured = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"day-slot {self.slot} ({'set' if self.configured else 'unset'})"


class DailyShopItem(models.Model):
    """The daily-shop CATALOG: every offer the shop can show, owner-managed. The 7
    built-in offers are seeded here on first use; the owner can add new ones (a kaiju,
    equipment, packs — any itemshop contents) and permanently delete any of them.
    `cost`/`currency` are the default price; per-day scheduling (DailyShopDay) can
    override price/limit per slot. `contents_json` is the itemshop reward-component
    list, granted via game.itemshop.grant_contents."""

    key = models.CharField(max_length=40, unique=True)
    emoji = models.CharField(max_length=8, default="🎁")
    title = models.CharField(max_length=64)
    contents_json = models.TextField(default="[]")  # itemshop components
    cost = models.IntegerField(default=0)
    currency = models.CharField(max_length=12, default="coins")  # "coins" | "diamonds"
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.title} ({self.key})"


class DailyShopPurchase(models.Model):
    """How many times a player has bought a given daily-shop offer TODAY — enforces the
    owner-set per-offer purchase limit (1 / 2 / unlimited). Keyed by the game-timezone
    day string so the limit resets each day."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.CharField(max_length=32)
    day = models.CharField(max_length=10)  # game.daily.today_str()
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key", "day"], name="uq_daily_shop_purchase")
        ]


class DailyResourceGain(models.Model):
    """How much gold / DNA / diamonds a player GAINED on a given day, broken down by
    source. Written by game.ledger.record_gain at the main income points; read by the
    owner's player-search to spot suspicious daily jumps (e.g. a diamond balloon).
    Positive gains only — spending is not recorded here."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    day = models.CharField(max_length=10)  # game.daily.today_str()
    source = models.CharField(max_length=32)  # 'hunt','arena','raid','mission','drop',…
    coins = models.BigIntegerField(default=0)
    dna = models.BigIntegerField(default=0)
    diamonds = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "day", "source"], name="uq_daily_resource_gain")
        ]
        indexes = [models.Index(fields=["user", "day"], name="bio_lab_dai_user_id_day_idx")]


class DailyForgeMatGain(models.Model):
    """How much forge material (dust / shards / cores) a player GAINED on a given day,
    per source (melt, dungeon, worldboss, …). Written by game.ledger.record_mat_gain."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    day = models.CharField(max_length=10)  # game.daily.today_str()
    source = models.CharField(max_length=32)  # 'melt','dungeon','worldboss',…
    metal_dust = models.BigIntegerField(default=0)
    star_shards = models.IntegerField(default=0)
    star_cores = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "day", "source"], name="uq_daily_forge_mat_gain")
        ]
        indexes = [models.Index(fields=["user", "day"], name="bio_lab_dfmg_user_day_idx")]


class StoreCreditLedger(models.Model):
    """Audit trail for User.store_credit_toman (real-money shop credit, not gold).

    ``zibal_track_id`` is unique when set so the same paid gateway track can never
    credit twice (orphan-callback / amount-mismatch paths).
    """

    REASON_CHOICES = [
        ("zibal_orphan", "zibal_orphan"),
        ("purchase_spend", "purchase_spend"),
        ("admin_adjust", "admin_adjust"),
        ("skin_duplicate", "skin_duplicate"),
        ("topup", "topup"),
        ("skin_wheel", "skin_wheel"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="store_credit_ledger")
    amount_toman = models.BigIntegerField()  # +credit / −spend
    reason = models.CharField(max_length=32, choices=REASON_CHOICES)
    zibal_track_id = models.BigIntegerField(null=True, blank=True, unique=True)
    purchase_request = models.ForeignKey(
        "PurchaseRequest", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "-created_at"], name="bio_lab_scl_user_created_idx"),
        ]


class PurchaseRequest(models.Model):
    """One in-bot purchase: the player picks how much gold/DNA/diamonds to buy, the bot
    quotes a Toman price and shows the owner's card, the player uploads a receipt photo,
    and the owner approves/rejects it. Approval grants the resources.

    Online gateway (Zibal) uses the same row: awaiting_receipt → awaiting_payment →
    pending → approved, or failed when the gateway reports unpaid."""

    STATUS_CHOICES = [
        ("awaiting_receipt", "awaiting_receipt"),
        ("awaiting_payment", "awaiting_payment"),
        ("pending", "pending"),
        ("approved", "approved"),
        ("rejected", "rejected"),
        ("failed", "failed"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="purchases")
    coins = models.BigIntegerField(default=0)
    dna = models.BigIntegerField(default=0)
    diamonds = models.BigIntegerField(default=0)
    price_toman = models.BigIntegerField(default=0)
    status = models.CharField(max_length=20, default="awaiting_receipt")
    receipt_file_id = models.CharField(max_length=256, default="", blank=True)
    # "" / "card" = card-to-card receipt; "zibal" = online gateway
    payment_method = models.CharField(max_length=16, default="", blank=True)
    zibal_track_id = models.BigIntegerField(null=True, blank=True)
    zibal_ref_number = models.CharField(max_length=64, default="", blank=True)
    zibal_card_masked = models.CharField(max_length=32, default="", blank=True)
    # Gateway checkout deadline (start_zibal sets now+15m). Verify refused >2h after this.
    zibal_expires_at = models.DateTimeField(null=True, blank=True)
    # the report message posted to the purchase-report channel, so approve/reject can
    # edit it to reflect the new status
    channel_chat_id = models.BigIntegerField(null=True, blank=True)
    channel_message_id = models.BigIntegerField(null=True, blank=True)
    subscription_tier = models.CharField(max_length=16, default="", blank=True)
    # silver → gold: how many silver days were taken off this order's price (game/subscription.py)
    upgrade_days = models.FloatField(null=True, blank=True)
    # When set, a paid VIP subscription is activated for this player instead of the buyer.
    gift_to = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="gift_purchases",
    )
    # a real-money ShopItem («پیشنهاد ویژه» / بسته‌ی ویژه): what it held when ordered, as
    # {"id", "title", "contents"} — approval grants this snapshot even if the item is edited later
    shop_item = models.ForeignKey("ShopItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    item_json = models.TextField(default="", blank=True)
    # what was ordered, for discount codes: "pack:5" / "item:12" / "vip:gold" / "custom:diamonds" / "skin:…"
    product = models.CharField(max_length=64, default="", blank=True)
    sale_percent = models.PositiveSmallIntegerField(default=0)   # the running sale already in the price
    # «کد تخفیف» on this order (game/discounts.py): price_toman is what is left to pay
    discount = models.ForeignKey(DiscountCode, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    discount_code = models.CharField(max_length=32, default="", blank=True)
    discount_off = models.BigIntegerField(default=0)
    discount_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["zibal_track_id"], name="bio_lab_pr_zibal_track_idx"),
        ]


class ArenaChest(models.Model):
    """A Clash Royale-style chest won from PvP Arena duels.
    Players have up to 4 slots. Unlocking takes real time (3h to 24h depending on tier).
    Only 1 chest can be actively unlocking at a time, but subscribed users can queue a 2nd."""

    CHEST_STATUS = [
        ("locked", "locked"),
        ("unlocking", "unlocking"),
        ("queued", "queued"),
        ("ready", "ready"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="arena_chests")
    slot = models.IntegerField()  # 1 to 4
    chest_type = models.CharField(max_length=32)  # "silver", "golden", "magical", "mega"
    cup_at_drop = models.IntegerField(default=0)  # for reward scaling based on league
    status = models.CharField(max_length=16, choices=CHEST_STATUS, default="locked")
    unlock_starts_at = models.DateTimeField(null=True, blank=True)
    unlock_finishes_at = models.DateTimeField(null=True, blank=True)
    notified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "slot"], name="uq_user_arena_chest_slot")
        ]
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["status", "unlock_finishes_at"]),
        ]


class PurchasePack(models.Model):
    """An owner-authored fixed-price real-money bundle (طلا/DNA/الماس) that a player
    buys in a single tap instead of building a custom amount with steppers.

    ``price_toman`` is the final price the player pays. ``discount_percent`` is a
    marketing badge (0–95): it doesn't change the price, it just shows a «٪ تخفیف»
    tag and a struck-through "original" price (derived as price / (1 - d/100)).
    The custom-amount flow stays available alongside these packs.
    """

    title = models.CharField(max_length=64)
    emoji = models.CharField(max_length=8, default="🎁", blank=True)
    coins = models.BigIntegerField(default=0)
    dna = models.BigIntegerField(default=0)
    diamonds = models.BigIntegerField(default=0)
    price_toman = models.BigIntegerField(default=0)
    discount_percent = models.IntegerField(default=0)
    active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.title} ({self.price_toman:,}ت)"


class BlackMarketAuction(models.Model):
    """Nightly black market auctions where players bid with gold or diamonds."""

    title = models.CharField(max_length=128)
    item_type = models.CharField(max_length=32)  # "diamonds", "lootbox", "creature", "gold", "equipment", "material"
    item_payload = models.JSONField(default=dict, blank=True)
    bid_currency = models.CharField(max_length=16, default="coins")  # "coins" or "diamonds"
    min_bid = models.IntegerField(default=1000)
    current_bid = models.IntegerField(default=0)
    highest_bidder = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="won_auctions")
    # 255: stores lab_display(), i.e. the escaped lab name PLUS the subscription badge's
    # full <tg-emoji> tag — the same overflow that silently broke AttackLog at 64
    highest_bidder_name = models.CharField(max_length=255, blank=True, default="")
    ends_at = models.DateTimeField()
    is_settled = models.BooleanField(default=False)
    winner_notified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.title} (Top Bid: {self.current_bid} {self.bid_currency})"


class GroupExpedition(models.Model):
    """Team expeditions started in telegram groups with 2-4 members."""

    STATUS_CHOICES = [
        ("recruiting", "در حال عضوگیری"),
        ("in_progress", "در حال اکتشاف"),
        ("completed", "تکمیل شده"),
        ("failed", "شکست خورده"),
        ("expired", "منقضی شده"),
    ]

    group_id = models.BigIntegerField(db_index=True)
    group_title = models.CharField(max_length=256, blank=True, default="")
    creator = models.ForeignKey(User, on_delete=models.CASCADE, related_name="created_expeditions")
    members = models.ManyToManyField(User, related_name="expeditions", blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="recruiting")
    target_name = models.CharField(max_length=128, default="دره استخوان‌های اژدها")
    difficulty = models.CharField(max_length=16, default="normal")
    total_gold = models.IntegerField(default=0)
    total_dna = models.IntegerField(default=0)
    total_diamonds = models.IntegerField(default=0)
    log_text = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"Expedition #{self.id} by {self.creator_id} in {self.group_id} ({self.status})"


class AccountTransferToken(models.Model):
    """One-shot handoff code for moving a whole game account to a new Telegram id.

    Admin creates the token (with an expiry); the buyer opens
    ``t.me/<bot>?start=axfer_<code>`` and redeems it. After a successful redeem
    the source User row is gone (see game/account_transfer.py), so we keep a
    denormalised ``source_id`` snapshot for the audit trail.
    """

    code = models.CharField(max_length=24, unique=True, db_index=True)
    source = models.ForeignKey(
        User, on_delete=models.SET_NULL, related_name="transfer_tokens",
        null=True, blank=True,  # null after source row is deleted on redeem
    )
    source_id_snapshot = models.BigIntegerField()  # survives the transfer
    created_by_id = models.BigIntegerField(null=True, blank=True)  # admin telegram id
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    redeemed_at = models.DateTimeField(null=True, blank=True)
    redeemed_by_id = models.BigIntegerField(null=True, blank=True)  # new telegram id

    class Meta:
        indexes = [
            models.Index(fields=["source", "redeemed_at", "revoked_at"], name="axfer_src_active_idx"),
        ]

    def __str__(self) -> str:
        return f"axfer {self.code} src={self.source_id_snapshot}"


class AdCampaign(models.Model):
    """One paid acquisition source the operator tracks from the web panel.

    kind:
      api_public   — the shared /api/started/ key other bots already use
      api_personal — a separate key for one partner bot's force-join check
      force_join   — a start link for a force-join deal that does not use the API
      banner       — a start link for a banner / post ad
    """

    KIND_API_PUBLIC = "api_public"
    KIND_API_PERSONAL = "api_personal"
    KIND_FORCE_JOIN = "force_join"
    KIND_BANNER = "banner"

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=16, db_index=True)
    code = models.CharField(max_length=16, unique=True)
    api_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    price_toman = models.BigIntegerField(default=0)
    note = models.CharField(max_length=200, blank=True, default="")
    is_active = models.BooleanField(default=True)
    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.kind}:{self.name}"


class AdArrival(models.Model):
    """A new player attributed to one campaign. One attribution per player."""

    campaign = models.ForeignKey(AdCampaign, on_delete=models.CASCADE, related_name="arrivals")
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="ad_arrival")
    via = models.CharField(max_length=8)  # "link" or "api"
    arrived_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["campaign", "arrived_at"], name="ad_arrival_camp_at_idx")]


class AdOpen(models.Model):
    """A /start that carried a campaign link, including returning players."""

    campaign = models.ForeignKey(AdCampaign, on_delete=models.CASCADE, related_name="opens")
    user_id = models.BigIntegerField()
    opened_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["campaign", "opened_at"], name="ad_open_camp_at_idx")]




class AbilityDuel(models.Model):
    """Only the current optional mini-app bonus fight is needed per player."""
    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE)
    token = models.UUIDField(unique=True)
    expires = models.DateTimeField()
    state = models.JSONField()


class SkillContest(models.Model):
    """Private leaderboard. One shared course for every participant."""
    host = models.ForeignKey(User, related_name="+", on_delete=models.CASCADE)
    capacity = models.PositiveSmallIntegerField(default=2)
    card_id = models.CharField(max_length=180, null=True, unique=True)
    code = models.CharField(max_length=12, unique=True)
    seed = models.CharField(max_length=32)
    game = models.CharField(max_length=12)
    expires = models.DateTimeField(db_index=True)
    # The chat card (`card_id`) shows the live table: `rev` goes up with every change, `shown` is
    # the `rev` it was last drawn with, `rich` = the bot sent it itself (Premium emoji work).
    rich = models.BooleanField(default=False)
    rev = models.PositiveIntegerField(default=0)
    shown = models.PositiveIntegerField(default=0)
    deadline = models.DateTimeField(null=True, blank=True, db_index=True)   # when time alone changes something
    done = models.BooleanField(default=False)                               # the result is final and paid
    prize = models.JSONField(default=dict)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(capacity__range=(2, 10)), name="skill_room_capacity")]


class SkillContestEntry(models.Model):
    contest = models.ForeignKey(SkillContest, related_name="entries", on_delete=models.CASCADE)
    user = models.ForeignKey(User, related_name="+", on_delete=models.CASCADE)
    run = models.JSONField(default=dict)

    class Meta:
        unique_together = ("contest", "user")


class CombatAcademy(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    stones = models.PositiveIntegerField(default=0)
    studies = models.JSONField(default=list)


class SkillBook(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    creature = models.ForeignKey(Creature, on_delete=models.CASCADE)
    ranks = models.JSONField(default=dict)
    deck = models.JSONField(default=list)

    class Meta:
        unique_together = ("user", "creature")


class SkinShow(models.Model):
    """A skin shown off in a group («رونمایی») or two of them side by side («نبرد اسکین»): game/skin_show.py."""
    chat_id = models.BigIntegerField()
    message_id = models.BigIntegerField(null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=32)
    foe = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    foe_key = models.CharField(max_length=32, blank=True, default="")
    votes = models.PositiveIntegerField(default=0)
    foe_votes = models.PositiveIntegerField(default=0)
    ends_at = models.DateTimeField(null=True, blank=True)
    closed = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["chat_id", "created"], name="skin_show_chat_idx")]


class SkinShowVote(models.Model):
    show = models.ForeignKey(SkinShow, on_delete=models.CASCADE)
    voter_id = models.BigIntegerField()   # anyone in the group, player or not
    side = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["show", "voter_id"], name="uq_skin_show_vote")]


class StoryStep(models.Model):
    """When a player finished each tutorial step (game/story.py): `step` = how many were done then. Kept from
    2026-12-25 on, so the panel can compare what two ads' players reached in the same time (panel/tutorial.py)."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    step = models.PositiveSmallIntegerField()
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "step"], name="uq_story_step")]


class ComebackGift(models.Model):
    """«هدیه‌ی برگشت» of a player who was away for a week (game/comeback.py). At most one waits per player."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True, db_index=True)   # the last message about it
    sent = models.PositiveIntegerField(default=0)
    claimed_at = models.DateTimeField(null=True, blank=True)
    rarity = models.CharField(max_length=16, blank=True, default="")   # what came out of the egg

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user"], condition=models.Q(claimed_at=None), name="uq_comeback_waiting")]

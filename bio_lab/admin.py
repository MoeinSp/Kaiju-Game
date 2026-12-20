from django.contrib import admin

from bio_lab.models import (
    AccountTransferToken,
    Alliance,
    ArenaChest,
    AttackLog,
    BlackMarketAuction,
    Building,
    BuildingUpgrade,
    ButtonEmojiOverride,
    ChannelJoinClaim,
    Creature,
    DailyActionLog,
    DuelLog,
    EmojiOverride,
    Equipment,
    Group,
    GroupEventLog,
    FriendLink,
    FriendMark,
    GroupExpedition,
    GroupMembership,
    InteractiveBattle,
    MissionClaim,
    PurchaseRequest,
    StoreCreditLedger,
    RaidBoss,
    RaidDamageLog,
    AdCampaign,
    RequiredChannel,
    SeasonResult,
    SeasonState,
    SpeedupCard,
    User,
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "username",
        "first_name",
        "lab_name",
        "coins",
        "dna_fragments",
        "diamonds",
        "cup",
        "energy",
        "login_streak",
        "alliance",
        "is_banned",
        "created_at",
    )
    list_filter = ("alliance", "is_banned")
    search_fields = ("username", "first_name", "id")
    ordering = ("-created_at",)


@admin.register(Alliance)
class AllianceAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "leader", "member_count", "treasury_gold", "last_heisted_at", "created_at")
    search_fields = ("name",)

    @admin.display(description="اعضا")
    def member_count(self, obj: Alliance) -> int:
        return obj.members.count()


@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "owner", "slot", "rarity", "level", "equipped_on", "created_at")
    list_filter = ("slot", "rarity")
    search_fields = ("name", "owner__username", "template_key")


@admin.register(EmojiOverride)
class EmojiOverrideAdmin(admin.ModelAdmin):
    list_display = ("key", "placeholder", "custom_emoji_id", "updated_at")


@admin.register(Creature)
class CreatureAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "owner", "element", "rarity", "star_level", "level", "is_active", "created_at")
    list_filter = ("element", "rarity", "star_level", "is_active")
    search_fields = ("name", "owner__username")


@admin.register(Building)
class BuildingAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "building_type", "level", "last_collected_at")
    list_filter = ("building_type",)


@admin.register(BuildingUpgrade)
class BuildingUpgradeAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "building", "target_level", "started_at", "finishes_at")


@admin.register(SpeedupCard)
class SpeedupCardAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "minutes", "count")
    list_filter = ("minutes",)


@admin.register(SeasonResult)
class SeasonResultAdmin(admin.ModelAdmin):
    list_display = ("week_key", "rank", "user", "cup_before", "cup_after", "created_at")
    list_filter = ("week_key",)


@admin.register(SeasonState)
class SeasonStateAdmin(admin.ModelAdmin):
    list_display = ("id", "last_closed_week", "updated_at")


@admin.register(ButtonEmojiOverride)
class ButtonEmojiOverrideAdmin(admin.ModelAdmin):
    list_display = ("key", "placeholder", "custom_emoji_id", "updated_at")


@admin.register(AttackLog)
class AttackLogAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "attacker",
        "defender_label",
        "is_fake_defender",
        "attacker_won",
        "loot_gold",
        "cup_delta",
        "created_at",
    )
    list_filter = ("attacker_won", "is_fake_defender")
    ordering = ("-created_at",)


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "guardian_creature", "created_at")
    search_fields = ("title",)


@admin.register(RaidBoss)
class RaidBossAdmin(admin.ModelAdmin):
    list_display = ("id", "group", "name", "element", "current_hp", "max_hp", "is_active", "spawned_at")
    list_filter = ("is_active", "element")


@admin.register(RaidDamageLog)
class RaidDamageLogAdmin(admin.ModelAdmin):
    list_display = ("id", "raid", "user", "creature", "damage", "created_at")
    ordering = ("-created_at",)


@admin.register(GroupMembership)
class GroupMembershipAdmin(admin.ModelAdmin):
    list_display = ("id", "group", "user")


@admin.register(GroupEventLog)
class GroupEventLogAdmin(admin.ModelAdmin):
    list_display = ("id", "group", "event_key", "day")
    list_filter = ("event_key",)


@admin.register(DailyActionLog)
class DailyActionLogAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "action", "day", "count")
    list_filter = ("action",)


@admin.register(MissionClaim)
class MissionClaimAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "mission_key", "day", "created_at")
    list_filter = ("mission_key",)


@admin.register(InteractiveBattle)
class InteractiveBattleAdmin(admin.ModelAdmin):
    list_display = ("id", "group", "player_a", "player_b", "status", "turn", "created_at")
    list_filter = ("status",)


@admin.register(DuelLog)
class DuelLogAdmin(admin.ModelAdmin):
    list_display = ("id", "group", "challenger", "opponent", "winner", "created_at")
    ordering = ("-created_at",)


@admin.register(AdCampaign)
class AdCampaignAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "kind", "price_toman", "is_active", "archived_at", "created_at")
    list_filter = ("kind", "is_active")


@admin.register(RequiredChannel)
class RequiredChannelAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "username", "chat_id", "reward_coins", "reward_dna", "expires_at", "created_at")


@admin.register(ChannelJoinClaim)
class ChannelJoinClaimAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "channel", "claimed_at")
    ordering = ("-claimed_at",)


@admin.register(ArenaChest)
class ArenaChestAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "slot", "chest_type", "cup_at_drop", "status", "unlock_finishes_at", "notified", "created_at")
    list_filter = ("chest_type", "status", "notified")


@admin.register(PurchaseRequest)
class PurchaseRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "subscription_tier", "price_toman", "status", "created_at", "reviewed_at")
    list_filter = ("status", "subscription_tier")


@admin.register(StoreCreditLedger)
class StoreCreditLedgerAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "amount_toman", "reason", "zibal_track_id", "purchase_request", "created_at")
    list_filter = ("reason",)
    search_fields = ("user__id", "zibal_track_id")
    ordering = ("-id",)


@admin.register(BlackMarketAuction)
class BlackMarketAuctionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "item_type",
        "bid_currency",
        "min_bid",
        "current_bid",
        "highest_bidder",
        "highest_bidder_name",
        "ends_at",
        "is_settled",
        "created_at",
    )
    list_filter = ("item_type", "bid_currency", "is_settled", "ends_at")
    search_fields = ("title", "highest_bidder_name", "highest_bidder__username")
    ordering = ("-ends_at",)
    date_hierarchy = "ends_at"


@admin.register(FriendLink)
class FriendLinkAdmin(admin.ModelAdmin):
    list_display = ("id", "user_lo", "user_hi", "status", "asked_by_id", "updated_at")
    list_filter = ("status",)


@admin.register(FriendMark)
class FriendMarkAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "actor", "target", "day", "seen")
    list_filter = ("kind", "day")


@admin.register(GroupExpedition)
class GroupExpeditionAdmin(admin.ModelAdmin):
    list_display = ("id", "target_name", "group_id", "creator", "status", "total_gold", "total_dna", "total_diamonds", "created_at")
    list_filter = ("status", "target_name")
    search_fields = ("target_name", "group_title", "creator__username")


@admin.register(AccountTransferToken)
class AccountTransferTokenAdmin(admin.ModelAdmin):
    list_display = (
        "code", "source_id_snapshot", "expires_at",
        "redeemed_at", "redeemed_by_id", "revoked_at", "created_by_id",
    )
    search_fields = ("code",)
    list_filter = ("expires_at",)
    readonly_fields = ("created_at",)


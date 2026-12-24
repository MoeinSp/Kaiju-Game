"""Premium custom-emoji icons for inline-keyboard buttons.

Deliberately separate from game.emoji (which handles message-body emoji):

* body emoji are rendered as `<tg-emoji emoji-id="...">x</tg-emoji>` inside
  parse_mode="HTML" text
* button icons are a bare `icon_custom_emoji_id` string on InlineKeyboardButton,
  with **at most one per button**, always shown before the label

Because a button can only carry one icon, these keys describe *buttons*, not
concepts — "the attack button" rather than "the battle emoji" — so the owner can
give the attack button its own icon without touching the battle emoji used in
message text.

Same caching rule as game.emoji: `refresh_cache()` after every write so lookups
never hit the DB from async handler code.
"""

from bio_lab.models import ButtonEmojiOverride

BUTTON_EMOJI_DEFS: dict[str, tuple[str, str, str]] = {
    # 5 Main Hubs (داشبورد اصلی)
    "btn_hub_battle": ("هاب نبرد و ماجراجویی", "⚔️", "nav"),
    "btn_hub_creature": ("هاب هیولا و تجهیزات", "🦖", "nav"),
    "btn_hub_base": ("هاب پایگاه و منابع", "🏰", "nav"),
    "btn_hub_shop": ("هاب فروشگاه و بازار", "🛒", "nav"),
    "btn_hub_city": ("هاب شهر و جوایز", "🌐", "nav"),
    # main navigation
    "btn_creature": ("موجود فعال", "🧬", "nav"),
    "btn_upgrade": ("ارتقا و پرورش", "🔧", "nav"),
    "btn_collection": ("کلکسیون", "🗂", "nav"),
    "btn_inventory": ("تجهیزات", "🎒", "nav"),
    "btn_missions": ("مأموریت‌ها", "🎯", "nav"),
    "btn_profile": ("پروفایل", "👤", "nav"),
    "btn_rank": ("رتبه‌بندی", "🏆", "nav"),
    "btn_back": ("بازگشت", "◀️", "nav"),
    "btn_home": ("منوی اصلی", "🏠", "nav"),
    # actions
    "btn_hunt": ("شکار انفرادی", "🏹", "action"),
    "btn_attack": ("حمله", "⚔️", "action"),
    "btn_revenge": ("انتقام", "⚔️", "action"),
    # compact icon-only buttons in group screens (raid + PvP)
    "btn_raid_table": ("جدول رید", "📊", "action"),
    "btn_raid_rank": ("رتبه‌بندی رید", "🐲", "action"),
    "btn_atk_details": ("جزییات حریف", "🔍", "nav"),
    "btn_arena": ("آرنا", "🏆", "action"),
    "btn_feed": ("تغذیه", "🍖", "action"),
    "btn_train": ("تمرین", "🏋️", "action"),
    # kaiju body-part upgrades (the «ارتقا» panel)
    "btn_wings": ("ارتقای بال‌ها", "🦋", "action"),
    "btn_armor": ("ارتقای زره", "🛡", "action"),
    "btn_fangs": ("ارتقای نیش", "🦷", "action"),
    "btn_poison": ("ارتقای غده‌ی سمی", "☠️", "action"),
    "btn_devour": ("خوردن هیولا", "🍖", "action"),
    "btn_fusion": ("فیوژن/ادغام", "🧪", "action"),
    # 🔬 research-lab: the panel button + one icon per research track
    "btn_research": ("آزمایشگاه", "🔬", "features"),
    "btn_rsch_fire": ("پژوهش آتش", "🔥", "action"),
    "btn_rsch_water": ("پژوهش آب", "💧", "action"),
    "btn_rsch_earth": ("پژوهش خاک", "🪨", "action"),
    "btn_rsch_electric": ("پژوهش برق", "⚡", "action"),
    "btn_rsch_might": ("پژوهش خشم", "⚔️", "action"),
    "btn_rsch_vigor": ("پژوهش سرزندگی", "❤️", "action"),
    "btn_breeding": ("غار هیولا", "🕳", "action"),
    "btn_forge": ("آهنگری", "⚒", "action"),
    "btn_collect": ("جمع‌آوری", "💰", "action"),
    "btn_build": ("ساخت/ارتقای ساختمون", "🏗", "action"),
    "btn_speedup": ("سریع‌تر کردن", "⚡", "action"),
    # buildings — one key per building type, so each building's tile in the
    # «ساختمون‌ها» screen can carry its own Premium icon (settable in the admin panel).
    "btn_bld_main_hall": ("ساختمون: تالار مِهر", "🏛", "buildings"),
    "btn_bld_gold_collector": ("ساختمون: جمع‌کننده طلا", "🏭", "buildings"),
    "btn_bld_diamond_collector": ("ساختمون: جمع‌کننده الماس", "💎", "buildings"),
    "btn_bld_dna_lab": ("ساختمون: آزمایشگاه دی‌ان‌ای", "🧬", "buildings"),
    "btn_bld_dust_mine": ("ساختمون: معدن خاکه", "⛏", "buildings"),
    "btn_bld_blacksmith": ("ساختمون: آهنگری", "⚒", "buildings"),
    "btn_bld_fusion_lab": ("ساختمون: تالار ادغام", "🔮", "buildings"),
    "btn_bld_trade_hall": ("ساختمون: بانک طلا", "🏦", "buildings"),
    "btn_bld_dispatch_hq": ("ساختمون: پایگاه اعزام", "🧭", "buildings"),
    "btn_bld_research_lab": ("ساختمون: آزمایشگاه", "🔬", "buildings"),
    "btn_bld_serum_lab": ("ساختمون: آزمایشگاه سرم", "🧪", "buildings"),
    # economy
    "btn_biocrate": ("باکس ژنتیکی", "📦", "economy"),
    "btn_diamond_box": ("جعبه‌ی الماسی", "💠", "economy"),
    "btn_wheel": ("گردونه‌ی شانس", "🎡", "economy"),
    "btn_today": ("امروز (کارهای آماده)", "📋", "nav"),
    "btn_buildings": ("ساختمون‌ها", "🏗", "economy"),
    "btn_alliance": ("اتحاد", "🤝", "economy"),
    "btn_deposit": ("واریز به خزانه", "💰", "economy"),
    "btn_heist": ("شبیخون", "🏴‍☠️", "economy"),
    # a section still locked behind a higher main-hall level — shown instead of the
    # section's own icon; tapping it explains the requirement rather than opening it
    "btn_locked": ("بخش قفل", "🔒", "nav"),
    # confirm / destructive
    "btn_confirm": ("تأیید", "✅", "confirm"),
    "btn_check": ("تیک و بررسی", "✔️", "confirm"),
    "btn_cancel": ("لغو", "❌", "confirm"),
    "btn_delete": ("حذف", "🗑", "confirm"),
    "btn_join": ("عضویت در کانال", "📡", "confirm"),
    "btn_recheck": ("بررسی مجدد", "🔄", "confirm"),
    # admin
    "btn_admin": ("پنل ادمین", "🛠", "admin"),
    "btn_broadcast": ("پیام همگانی", "📢", "admin"),
    "btn_report": ("گزارش", "📊", "admin"),
    "btn_charge": ("شارژ کاربر", "⚡", "admin"),
    "btn_lab": ("تنظیم سطح آزمایشگاه", "🔬", "admin"),
    # newer features — no Premium emoji yet, so these unicode fallbacks show until
    # the owner themes them in the panel (they're first-class keys now, so they can be)
    "btn_campaign": ("دانجن", "🗺", "features"),
    "btn_team": ("تیم من", "🛡", "features"),
    "btn_attack_team": ("تیم حمله (آرنا)", "⚔️", "features"),
    "btn_defense_team": ("تیم دفاع (آرنا و گروه)", "🛡", "features"),
    "btn_dungeon": ("سیاه‌چال", "🕳", "features"),
    "btn_dungeon_shop": ("فروشگاه سیاه‌چال", "🔮", "features"),
    "btn_relics": ("آثار باستانی", "🏺", "features"),
    "btn_shadow_form": ("فرم سیاه", "🌑", "features"),
    "btn_dungeon_endless": ("سیاه‌چال بی‌انتها", "🌀", "features"),
    "btn_serums": ("آزمایشگاه سرم", "🧪", "features"),
    "btn_serum_brew": ("ساخت سرم", "⚗️", "features"),
    "btn_serum_use": ("مصرف سرم", "💉", "features"),
    "btn_serum_up": ("ارتقای سرم‌ها", "⏫", "features"),
    "btn_backpack": ("انبار", "🎒", "features"),
    "btn_notify": ("اعلان", "🔔", "features"),
    "btn_merchant": ("تابلوی سفارش تاجر", "📜", "features"),
    "btn_merchant_deliver": ("تحویل سفارش", "🤝", "features"),
    "btn_league": ("لیگ رتبه‌بندی", "🎖", "features"),
    "btn_codex": ("دانشنامه", "📖", "features"),
    "btn_referral": ("دعوت دوستان", "🎁", "features"),
    "btn_friends": ("دوستان", "🤝", "features"),
    "btn_spit": ("تف‌بازی", "💦", "features"),
    "btn_spit_hide": ("تف‌بازی: قایم‌باشک تفی", "🙈", "features"),
    "btn_spit_far": ("تف‌بازی: تف دوربرد", "🎯", "features"),
    "btn_spit_luck": ("تف‌بازی: تف شانسی", "🦆", "features"),
    "btn_spit_box": ("تف‌بازی: جعبه‌ی شانسی", "🎁", "features"),
    "btn_spit_app": ("تف‌بازی: مینی‌اپ", "💦", "features"),
    "btn_spit_again": ("تف‌بازی: دوباره", "🔁", "features"),
    "btn_spit_lie": ("تف‌بازی: دروغ", "🤥", "features"),
    "btn_spit_wind": ("تف‌بازی: باد مخالف", "🌬", "features"),
    "btn_spit_me": ("تف‌بازی: وضعیت من", "👀", "features"),
    "btn_battlepass": ("پاس ماهانه", "🎟", "features"),
    "btn_events": ("رویداد", "⏳", "features"),
    "btn_banner": ("بنر ویژه", "🎰", "features"),
    "btn_shop": ("شاپ روزانه", "🛒", "features"),
    "btn_gold_shop": ("خرید طلا با الماس", "💰", "features"),
    "btn_exchange": ("مبادله طلا و دی‌ان‌ای", "🔄", "features"),
    "btn_ticket_exchange": ("مبادله تجهیزات با بلیط", "🎟", "features"),
    "btn_workers": ("مدیریت کارگران", "👷", "action"),
    "btn_next": ("صفحه بعدی", "▶️", "nav"),
    "btn_prev": ("صفحه قبلی", "◀️", "nav"),
    "btn_join_group": ("ورود به گروه بازی", "👥", "nav"),
    "btn_add_group": ("➕ افزودن به گروه", "➕", "nav"),
    "btn_buy": ("خرید درون‌بازی", "🛒", "nav"),
    "btn_idle": ("پاداش آفلاین", "💤", "features"),
    "btn_achievements": ("دستاوردها", "🏅", "features"),
    "btn_titles": ("لقب‌ها", "👑", "features"),
    "btn_cat_rewards": ("دسته‌ی جایزه‌ها", "🎁", "features"),
    "btn_cat_shop": ("دسته‌ی فروشگاه", "🛒", "features"),
    "btn_cat_social": ("دسته‌ی اجتماعی", "👥", "features"),
    # newest sections
    "btn_shield": ("خرید حفاظ", "🛡", "features"),
    "btn_casino": ("کازینو", "🎰", "features"),
    "btn_items": ("آیتم‌های ویژه", "🛍", "features"),
    "btn_skill": ("مهارت در نبرد", "✨", "action"),
    "btn_forfeit": ("تسلیم در نبرد", "🏳", "action"),
    "btn_autohunt": ("شکار خودکار", "⚡️", "action"),
    "btn_swap": ("تعویض هیولا", "🔄", "action"),
    "btn_custom_amt": ("مقدار دلخواه", "🔢", "action"),
    "btn_reset": ("صفر کردن", "♻️", "action"),
    "btn_last_season": ("نتایج فصل قبل", "🗓", "nav"),
    "btn_revenges": ("انتقام‌ها در آرنا", "⚔️", "action"),
    "btn_scout_next": ("حریف بعدی", "🔍", "action"),
    # arena chests & subscriptions
    "btn_chests": ("جعبه‌های آرنا", "📦", "features"),
    "btn_chest_silver": ("جعبه نقره‌ای", "🥈", "features"),
    "btn_chest_golden": ("جعبه طلایی", "🥇", "features"),
    "btn_chest_magical": ("جعبه جادویی", "🔮", "features"),
    "btn_chest_mega": ("جعبه مگا / امگا", "👑", "features"),
    "btn_chest_open": ("باز کردن جعبه", "🎁", "action"),
    "btn_chest_speedup": ("تسریع بازگشایی", "⚡", "action"),
    "btn_chest_start": ("شروع بازگشایی", "⏳", "action"),
    "btn_chest_queue": ("در صف گذاشتن جعبه", "📋", "action"),
    "btn_chest_rewards": ("راهنمای جوایز لیگ‌ها", "📊", "features"),
    "btn_skin": ("اسکین", "🎭", "features"),
    "btn_skin_wear": ("پوشیدن اسکین", "👘", "action"),
    "btn_skin_shop": ("گالری اسکین‌ها", "🖼", "features"),
    "btn_skin_share": ("فرستادن اسکین برای دوستان", "💌", "features"),
    "btn_skin_brag": ("رونمایی اسکین در گروه", "✨", "features"),
    "btn_skin_fire": ("خفنه (رأی به اسکین)", "🔥", "action"),
    "btn_skin_want": ("منم این اسکین رو می‌خوام", "😍", "features"),
    "btn_skin_wheel": ("گردونه‌ی اسکین", "🌀", "features"),
    "btn_skin_duel": ("نبرد اسکین", "⚔️", "features"),
    "btn_subscription": ("اشتراک ویژه VIP", "⭐", "features"),
    "btn_vip": ("اشتراک ویژه VIP", "⭐", "features"),
    "btn_sub_silver": ("خرید اشتراک نقره‌ای", "🥈", "features"),
    "btn_sub_gold": ("خرید اشتراک طلایی", "👑", "features"),
    "btn_sub_mgr": ("مدیریت اشتراک", "⭐", "admin"),
    "btn_chest_grant": ("اهدای جعبه آرنا", "📦", "admin"),
    # mugen, black market, expeditions
    "btn_mugen": ("برج موگن", "🏰", "features"),
    "btn_blackmarket": ("بازار سیاه", "🏛", "features"),
    "btn_alchemy": ("کیمیاگری", "⚗", "features"),
    "btn_expedition": ("اعزام کاروان", "⛵", "features"),
    "btn_dispatch": ("مأموریت اعزامی", "🧭", "features"),
    "btn_worldboss": ("غول سرگردان", "👹", "features"),
    "btn_festival": ("جشنواره", "🎪", "features"),
    "btn_tournament": ("جام آخر هفته", "🏟", "features"),
    "btn_exp_join": ("پیوستن به کاروان", "➕", "action"),
    "btn_exp_launch": ("حرکت کاروان", "🚀", "action"),
    "btn_bm_bid": ("ثبت پیشنهاد مزایده", "🏷", "action"),
    "btn_bm_refresh": ("بروزرسانی مزایده", "🔄", "action"),
    # additional system & alliance button keys
    "btn_war": ("جنگ اتحاد", "⚔️", "features"),
    "btn_filter": ("فیلتر", "🔍", "nav"),
    "btn_settings": ("تنظیمات", "⚙️", "admin"),
    "btn_diamond": ("الماس", "💎", "economy"),
    "btn_kick": ("اخراج عضو", "🥾", "admin"),
    "btn_members": ("لیست اعضا", "👥", "nav"),
    "btn_deputy": ("تعیین معاون", "🎖", "admin"),
    "btn_edit": ("ویرایش", "✏️", "admin"),
    "btn_search": ("جستجو", "🔎", "nav"),
    "btn_list": ("لیست", "📋", "nav"),
    "btn_energy": ("انرژی", "⚡", "economy"),
    "btn_requests": ("درخواست‌های عضویت", "📨", "admin"),
    "btn_vault": ("درآمد خزانه", "🏦", "economy"),
    "btn_hatch": ("شکستن تخم", "🐣", "action"),
    "btn_cave_warm": ("گرم کردن غار", "🔥", "action"),
    "btn_instant": ("تکمیل فوری", "⚡", "action"),
    "btn_help": ("راهنما", "📖", "nav"),
    "btn_tutorial": ("آموزش‌ها (فیلم)", "🎬", "nav"),
    "btn_stats": ("آمار کلی", "📊", "admin"),
    "btn_gift": ("هدیه به همه", "🎁", "admin"),
    "btn_discount": ("کد تخفیف", "🏷", "features"),
    "btn_chat": ("گروه بازی", "🎮", "admin"),
    "btn_recycle": ("تبدیل و بازیافت", "♻️", "action"),
    "btn_cave_info": ("اطلاعات غار", "🎲", "action"),
    "btn_time_info": ("زمان‌های غار", "⏱", "action"),
    "btn_confirm_pay": ("تأیید پرداخت", "💳", "confirm"),
    "btn_ally_join": ("عضویت در اتحاد", "➕", "action"),
    # finding / recruiting (game/alliance_recruit.py) and the «صندوق نامه»
    "btn_inbox": ("صندوق نامه", "📬", "nav"),
    "btn_ally_tab": ("تب‌های اتحادها", "⭐", "nav"),
    "btn_ally_recruit": ("جذب و دعوت", "📣", "admin"),
    "btn_ally_invite": ("دعوت بازیکن به اتحاد", "✉️", "action"),
    "btn_ally_link": ("لینک دعوت اتحاد", "🔗", "nav"),
    "btn_ally_leave": ("خروج از اتحاد", "👋", "action"),
    "btn_guardian_resign": ("استعفا از محافظ", "🚪", "action"),
    "btn_guardian_challenge": ("چالش محافظ گروه", "⚔️", "action"),
    "btn_rarity_common": ("فیلتر معمولی", "⚪", "nav"),
    "btn_rarity_uncommon": ("فیلتر غیرمعمول", "🟢", "nav"),
    "btn_rarity_rare": ("فیلتر کمیاب", "🔵", "nav"),
    "btn_rarity_epic": ("فیلتر حماسی", "🟣", "nav"),
    "btn_rarity_legendary": ("فیلتر افسانه‌ای", "🟡", "nav"),
    "btn_rarity_mythic": ("فیلتر اساطیری", "🔴", "nav"),
    "btn_rarity_titan": ("فیلتر تایتان", "🔱", "nav"),
    "btn_rarity_cosmic": ("فیلتر کیهانی", "🌌", "nav"),
    "btn_perk": ("قدرت‌های تجهیز", "✒️", "action"),
    "btn_elem_crystal": ("فیلتر کریستال", "🔮", "nav"),
    "btn_elem_plasma": ("فیلتر پلاسما", "⚛️", "nav"),
    "btn_rsch_crystal": ("پژوهش کریستال", "🔮", "features"),
    "btn_rsch_plasma": ("پژوهش پلاسما", "⚛️", "features"),
    # a creature row's «⭐ ۳ ستاره • سطح ۵» button — it used to be inferred as the VIP
    # button from its ⭐, so the VIP icon showed in front of every star count
    "btn_star": ("ستاره و سطح هیولا", "⭐", "nav"),
    "btn_speed_card": ("کارت سرعت", "⏱", "economy"),
}

BUTTON_CATEGORY_LABELS: dict[str, str] = {
    "nav": "🧭 ناوبری",
    "action": "⚔️ اکشن‌ها",
    "buildings": "🏗 ساختمون‌ها",
    "economy": "💰 اقتصاد",
    "features": "🎮 قابلیت‌های جدید",
    "confirm": "✅ تأیید و حذف",
    "admin": "🛠 مدیریت",
}

BUTTON_EMOJI_KEYS: dict[str, str] = {
    key: f"{emoji} {label}" for key, (label, emoji, _cat) in BUTTON_EMOJI_DEFS.items()
}
BUTTON_DEFAULT_EMOJI: dict[str, str] = {
    key: emoji for key, (_label, emoji, _cat) in BUTTON_EMOJI_DEFS.items()
}
BUTTON_CATEGORY_OF: dict[str, str] = {
    key: cat for key, (_label, _emoji, cat) in BUTTON_EMOJI_DEFS.items()
}

# Starts empty rather than None, and is NEVER lazily populated on read. Buttons are
# built inside async handlers, so a lazy DB load here would raise Django's
# SynchronousOnlyOperation — and a purely decorative icon must never be able to
# crash a handler. bot.main warms this once at startup (and set/clear refresh it),
# so a cold cache simply means "no custom icons yet", which degrades to the plain
# unicode fallback instead of blowing up.
_cache: dict[str, ButtonEmojiOverride] = {}


def refresh_cache() -> None:
    """Reload from the DB. Must be called from sync context (startup, or right
    after a write) — never from inside an async handler."""
    global _cache
    _cache = {o.key: o for o in ButtonEmojiOverride.objects.all()}


def get_button_icon(key: str) -> str | None:
    """The custom_emoji_id for InlineKeyboardButton.icon_custom_emoji_id, or None
    when the owner hasn't set one (the button then just shows its unicode fallback).
    Pure in-memory read — safe to call from async handler code."""
    override = _cache.get(key)
    if override is not None and override.custom_emoji_id:
        return override.custom_emoji_id
    if key == "btn_vip":
        fb = _cache.get("btn_subscription")
        if fb is not None and fb.custom_emoji_id:
            return fb.custom_emoji_id
    elif key == "btn_subscription":
        fb = _cache.get("btn_vip")
        if fb is not None and fb.custom_emoji_id:
            return fb.custom_emoji_id
    if key == "btn_scout_next":
        fb = _cache.get("btn_recheck")
        if fb is not None and fb.custom_emoji_id:
            return fb.custom_emoji_id
    return None


def get_button_label_emoji(key: str) -> str:
    """Unicode fallback for the button label. Kept even when a custom icon is set:
    clients too old for `icon_custom_emoji_id` still show a sensible label."""
    override = _cache.get(key)
    if override is not None and override.placeholder:
        return override.placeholder
    return BUTTON_DEFAULT_EMOJI.get(key, "")


def set_button_emoji(key: str, custom_emoji_id: str, placeholder: str) -> None:
    ButtonEmojiOverride.objects.update_or_create(
        key=key, defaults={"custom_emoji_id": custom_emoji_id, "placeholder": placeholder}
    )
    refresh_cache()


def clear_button_emoji(key: str) -> bool:
    deleted, _ = ButtonEmojiOverride.objects.filter(key=key).delete()
    refresh_cache()
    return deleted > 0


def category_stats(cat_keys: list[str]) -> tuple[int, int]:
    """Returns (set_count, total) for the given list of button emoji keys. Reads in-memory cache."""
    total = len(cat_keys)
    set_cnt = sum(1 for k in cat_keys if k in _cache)
    return set_cnt, total


def button_category_stats(category: str | None = None) -> tuple[int, int]:
    """Returns (set_count, total) for button emojis. Pure in-memory cache lookup."""
    if category:
        keys = [k for k, c in BUTTON_CATEGORY_OF.items() if c == category]
    else:
        keys = list(BUTTON_EMOJI_DEFS.keys())
    set_cnt = sum(1 for k in keys if k in _cache)
    return set_cnt, len(keys)


def list_button_overrides() -> list[ButtonEmojiOverride]:
    return list(ButtonEmojiOverride.objects.order_by("key"))

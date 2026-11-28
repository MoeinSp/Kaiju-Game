# گزارش فاز ۲: اصلاح‌ها + منبع مواد + قدرت‌های تجهیز

برنچ: `feature/equip-perks` (روی `feature/equip-ascension` بعد از کامیت‌های فاز ۱ و بخش الف)  
دیپلوی نشده.

## کامیت‌ها

1. `feature/equip-ascension` — فاز اول (تایتان/کیهانی/ذوب/آهنگری سخت)
2. همان برنچ — بخش الف (طلای تایتان ۱٫۵M، ادغام تجهیز، لاگ مواد)
3. `feature/equip-perks` — بخش ب + ج (منابع مواد + قدرت‌ها)

فیلتر فحش و فایل‌های `tmp_*` عمداً کامیت نشدند.

---

## فایل‌های تغییرکرده (ب + ج)

| مسیر | نقش |
|---|---|
| `game/constants.py` | ثابت‌های منابع مواد + هزینه‌/سقف قدرت‌ها |
| `game/perks.py` | **جدید** — PERKS/HYBRIDS، حکاکی/بازحکاکی/ادغام/دورگه |
| `game/perks_selftest.py` | **جدید** — تست فاز ۲ |
| `game/combat.py` | اعمال قدرت‌ها در `_simulate`/`_attack`، پرچم `boss_b` |
| `game/creature.py` | `perk_bonus` در `combat_rating` / `creature_power` |
| `game/blacksmith.py` | پد کردن جای قدرت بعد از تکامل |
| `game/forge_mats.py` | `source=` روی `add`؛ هسته کابوس با لاگ |
| `game/dungeon.py` / `bot/handlers/dungeon.py` | خاکه/خرده روی پاک‌کردن |
| `game/worldboss.py` | خرده بر اساس رتبه تسویه |
| `game/arena_chests.py` / `bot/loot_text.py` | خاکه/خرده جعبه آرنا |
| `game/alliance.py` | خاکه جعبه جنگ |
| `game/daily.py` / `bot/handlers/private.py` | ۱۰۰ خاکه ورود روزانه |
| `game/mugen_tower.py` | `boss_b=True` برای نگهبان |
| `game/emoji.py` / `game/button_emoji.py` | کلیدهای `perk_*` و `btn_perk` |
| `bot/handlers/inventory.py` | UI «✒️ قدرت‌ها» در آهنگری |
| `telgame_site/mini/api/creature.py` | نمایش قدرت‌ها (بدون ایموجی) |
| `bio_lab/models.py` + `0145_perk_discovery.py` | جدول کشف دورگه |
| `design/equip_perks_phase2_report.md` | این گزارش |

بخش الف قبلاً: `fusion.py`, `ledger.py` (`DailyForgeMatGain`/`0144`), متن فیوژن بات/مینی، تست‌های ادغام.

---

## ثابت‌ها

### منابع مواد (ب)
| ثابت | مقدار |
|---|---|
| `EQUIP_MAT_DUNGEON_SHARDS` | normal1 / hard2 / nightmare3 / endless1 |
| `EQUIP_MAT_DUNGEON_DUST` | (100, 300) |
| `EQUIP_MAT_WORLDBOSS_SHARD` | 1 |
| `EQUIP_MAT_WORLDBOSS_TOP10_SHARD` | 5 |
| `EQUIP_MAT_WORLDBOSS_FIRST_SHARD` | 10 |
| `EQUIP_MAT_ARENA_CHEST_DUST` | silver50 / golden120 / magical200 / mega300 |
| `EQUIP_MAT_ARENA_CHEST_SHARD_CHANCE` | 0.05 |
| `EQUIP_MAT_WAR_CHEST_DUST` | silver200 / golden400 / magical800 |
| `EQUIP_MAT_DAILY_LOGIN_DUST` | 100 |
| `EQUIP_SHARD_TO_CORE_WEEKLY` | 2 (بدون تغییر) |
| `EQUIP_NIGHTMARE_CORE_CHANCE` | 0.10 (بدون تغییر) |

### قدرت‌ها (ج)
| ثابت | مقدار |
|---|---|
| `EQUIP_PERK_SLOTS` | mythic1 / titan2 / cosmic3 |
| `EQUIP_PERK_ENGRAVE` | 1 هسته · 10 خرده · 5000 خاکه |
| `EQUIP_PERK_REFORGE` | 1 هسته · 10 خرده · 10000 خاکه |
| `EQUIP_PERK_REFORGE_LOCK_EXTRA_CORE` | +1 |
| `EQUIP_PERK_MERGE_DUST_PER_LEVEL` | 5000 × n |
| `EQUIP_PERK_HYBRID_CORES` | 2 |
| `EQUIP_PERK_RARITY_WEIGHTS` | 60/28/10/2 |
| `EQUIP_PERK_CAP_DODGE` | 0.25 |
| `EQUIP_PERK_CAP_DR` | 0.30 |
| `EQUIP_PERK_CAP_REFLECT` | 0.30 |
| `EQUIP_BLACKSMITH_PERK_LEVEL` | 5 |
| `EQUIP_ASCEND_TITAN["gold"]` | **1_500_000** (الف) |

---

## جدول ارزش قدرت (`PERK_POWER_VALUE`)

از خودتست فاز ۲ (واحد ≈ اثر ۱٪ آمار در `combat_rating`):

| قدرت | I | II | III |
|---|---:|---:|---:|
| stone_skin | 18 | 28 | 38 |
| sharpness | 12 | 20 | 28 |
| agility | 14 | 22 | 32 |
| double_strike | 22 | 34 | 46 |
| reflect | 16 | 24 | 32 |
| dodge | 20 | 30 | 40 |
| bleed | 14 | 22 | 30 |
| stun | 24 | 36 | 48 |
| rage | 18 | 30 | 42 |
| venom | 16 | 26 | 36 |
| phoenix | 40 | 55 | 70 |
| execute | 35 | 50 | 65 |
| barrage / undying / … | ۷۰–۸۵ (سطح واحد) | | |

شبیه‌سازی ۲۰۰۰ نبرد جدا برای تیون دقیق هر سطح انجام نشد (زمان)؛ اعداد با وزن‌های موجود `combat_rating` تخمین زده و در تست «قدرت با قدرت بالا می‌ره» تأیید شدند. برای تیون دقیق‌تر می‌شود حلقهٔ ۲۰۰۰تایی را به `perks_selftest` اضافه کرد.

---

## نمونه متن صفحات

**حکاکی (نتیجه):**  
`✨ حکاکی شد: ضربه‌ی دوبل I`

**بازحکاکی (تأیید):**  
`قدرت فعلی این جا پاک می‌شه و یه قدرت تصادفی سطح I جاش می‌آد.`

**ادغام سطح:**  
`اهداکننده باید همان قدرت با همان سطح را داشته باشد… کل اهداکننده مصرف می‌شود.`

**دورگه:**  
`🧬 رگبار ساخته شد! (اولین کشف سرور!)`

**گزارش نبرد:**  
`🔥 ققنوس فعال شد!` / `☠ اعدام!` / `💫 گیج!` / `⚡ رگبار`

**ادغام کایجو (الف):**  
`🛡 تجهیزات روی رخش موند: شمشیرA +25`  
`🎒 1 تجهیز ضعیف‌تر برگشت به انبارت`

---

## بررسی تیم‌ها بعد از فیوژن (الف-۲ — فقط گزارش)

| جا | رفتار با `delete()` والد |
|---|---|
| `Team` (تیم حمله کمپین/سیاه‌چال) | `SET_NULL` — اسلات خالی می‌شود؛ بچه خودکار اضافه نمی‌شود |
| `DefenseTeam` | `SET_NULL` — همین |
| `Group.guardian_creature` | `SET_NULL` — عنوان محافظ خالی می‌شود تا کسی دوباره بگیرد |
| `CreatureAssignment` / `BreedingJob` / `DispatchMission` | `CASCADE` — ولی فیوژن هیولای مشغول را از قبل رد می‌کند |
| موجود فعال | بچه `is_active=True`؛ بقیه خاموش |

تغییری در این بخش‌ها ندادیم.

---

## غول‌ها (`boss_ok=False`)

قدرت‌های اعدام / جلاد خشمگین / گیج‌کننده / صاعقه (گیج) روی این‌ها خاموش‌اند:

- نگهبان برج موگن (`resolve_duel(..., boss_b=True)`)
- هر دشمنی که `_is_boss=True` داشته باشد یا با `boss_b` پاس شود

**سیاه‌چال و غول جهانی** موتور جدا دارند (نه `combat._simulate`)؛ قدرت‌های تجهیز آنجا اعمال نمی‌شوند — در بخش «مطمئن نبودم» پایین.

---

## موتورهای نبرد

| موتور | وضعیت |
|---|---|
| `game/combat.py` | کامل وصل |
| مدافع آرنا / انتقام / حمله گروهی | از `resolve_duel` می‌آیند → قدرت‌ها فعالن |
| `interactive_battle.py` | موتور جدا؛ وصل نشد |
| `teambattle.py` | فقط `effective_stats`؛ قدرت‌های روی‌ضربه وصل نشد |
| `dungeon.fight` | دمیج خودش؛ وصل نشد |
| `worldboss.hit` | فرمول آسیب جدا؛ وصل نشد |

---

## تست

```text
python -m game.equip_ascension_selftest   # ALL PASSED (شامل ادغام الف)
python -m game.perks_selftest             # ALL PASSED
```

---

## مطمئن نبودم / عمداً نیمه‌کاره

1. تیون دقیق `PERK_POWER_VALUE` با ۲۰۰۰ نبرد شبیه‌سازی‌شده انجام نشد؛ جدول تخمینی است.
2. قفل کیهانی در UI بات فقط از API پشتیبانی می‌شود (`reforge(..., lock_slot=)`); دکمهٔ جدا برای انتخاب قفل در UI ساده‌سازی نشده (بازحکاکی بدون قفل از دکمه).
3. اعلان سراسری افسانه‌ای/دورگه متن را برمی‌گرداند؛ صف `outbox` مثل تکامل تایتان هنوز به گروه نمی‌فرستد مگر caller اضافه‌اش کند.
4. Mini App فقط نمایش قدرت‌هاست؛ حکاکی فقط در ربات.
5. قدرت‌ها در سیاه‌چال / غول جهانی / نبرد تعاملی / تیم‌بتل اعمال نمی‌شوند (موتور جدا).

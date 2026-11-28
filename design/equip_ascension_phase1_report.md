# گزارش فاز ۱ تجهیزات — تایتان، کیهانی، ذوب، ارتقای سخت

برنچ: `feature/equip-ascension` · Migration: `0143_forge_materials_equip_perks`  
**دیپلوی نشده.** تست: `python -m game.equip_ascension_selftest` → ALL PASSED

---

## جدول قدرت (اسلات سلاح، نسبت به اساطیری +۲۵)

| تجهیز | قدرت | نسبت |
|---|---:|---:|
| اساطیری +۲۵ | 175 | 100٪ |
| تایتان +۱ | 192 | ۱۱۰٪ |
| تایتان +۵ | 216 | ۱۲۳٪ |
| تایتان +۱۰ | 245 | ۱۴۰٪ |
| کیهانی +۱ | 271 | ۱۵۵٪ |
| کیهانی +۵ | 306 | ۱۷۵٪ |
| کیهانی +۱۰ | 350 | ۲۰۰٪ |

همه‌ی اسلات‌ها همین نسبت تقریبی را دارند (زره/طلسم/غلاف هم چک شد).

قدرت تجهیزات فعلی (common…mythic در همه‌ی سطوح نمونه) **کم نشده** — فرمول قبلی دست‌نخورده است؛ منحنی جدا فقط برای titan/cosmic است.

---

## ثابت‌های قابل تنظیم (خلاصه)

| ثابت | مقدار |
|---|---|
| `EQUIP_ASCENDED_CURVE.titan` | `(10.12, 0.0303, 10)` |
| `EQUIP_ASCENDED_CURVE.cosmic` | `(14.26, 0.0323, 10)` |
| `EQUIP_MELT_DUST` | common1 / rare3 / epic8 / legendary25 / mythic80 |
| `EQUIP_MELT_LEGENDARY_SHARD_CHANCE` | ۲۰٪ |
| `EQUIP_DUST_PER_SHARD` / سقف روزانه | ۵۰۰ / ۱۰ |
| `EQUIP_SHARDS_PER_CORE` / سقف هفتگی | ۲۵ / ۲ |
| `EQUIP_ASCEND_TITAN` | ۳ هسته، ۲۰٬۰۰۰ خاکه، ۲۵۰٬۰۰۰ طلا |
| `EQUIP_ASCEND_COSMIC` | ۱ تکه، ۱۰ هسته، ۱۰۰٬۰۰۰ خاکه، ۲٬۰۰۰٬۰۰۰ طلا |
| `EQUIP_HARD_SHARD_COST` +۲۱…+۲۵ | ۱،۲،۳،۴،۵ |
| `EQUIP_HARD_FAIL_CHANCE` | ۱۰٪…۳۰٪ |
| شکست ascended +۲…+۱۰ | ۲۰٪ → ۴۰٪ |
| `EQUIP_NIGHTMARE_CORE_CHANCE` | ۱۰٪ |
| `EQUIP_ASCEND_ANNOUNCE` | True |

---

## فایل‌های اصلی

- `game/constants.py` — `EQUIP_*` و منحنی ascended
- `bio_lab/models.py` + `0143_…` — `ForgeMaterials`، فیلد `Equipment.perks`
- `game/forge_mats.py` — کیف پول مواد / تبدیل / grant cosmic
- `game/equipment.py` — bonus جدا، ذوب، ارتقای سخت، محافظت fuse/ticket
- `game/blacksmith.py` — forge با خرده، `ascend_to_titan` / `ascend_to_cosmic`
- `game/transfer.py` / `merchant.py` / `dungeon.py` — بلاک انتقال و هوک کابوس
- `bot/handlers/inventory.py` — UI ذوب / تکامل / تبدیل
- `bot/handlers/serums.py` — مواد در انبار
- `game/emoji.py` + `button_emoji.py` — کلیدهای مواد و `btn_rarity_titan/cosmic`
- `bot/handlers/owner.py` + `itemshop.py` — دادن تکه‌ی کیهان
- Mini App: `core.css` / `core.js` / `30_creature.js` / `20_collection.js` / `mini/core.py`

---

## نمونه متن صفحات ربات

**ذوب:**  
`🔥 ذوب در کوره` → دسته (مثلاً معمولی و نایاب) → تأیید با تعداد و خاکه →  
`۳۲۴۰ تجهیز ذوب شد → ۱۸۵۰۰ خاکه، ۴۲ خرده`

**تکامل:**  
`🔱 تکامل` → انتخاب پایه اساطیری +۲۵ → دو قربانی صفحه‌بندی‌شده → تأیید با قدرت قبل/بعد و هزینه →  
`✨ تکامل به تایتان موفق!`

**ارتقای +۲۱ در آهنگری:**  
هزینه طلا + خرده + شانس شکست واضح؛ در شکست: طلا/خرده می‌سوزد، تجهیز سالم می‌ماند.

---

## تصمیم‌های خودم

1. طلای ارتقای تایتان/کیهانی: `50_000×level` و `200_000×level` (پرامپت فقط «طلا» نوشته بود).
2. خاکه کیهانی در ارتقا: `25_000×level`.
3. اعلان تایتان فقط اولین هر اسلات سرور + اولین هر بازیکن؛ کیهانی هر بار — از مسیر `outbox` گروهی مثل ارباب سایه.
4. فیلد `perks` JSON خالی برای فاز ۲/۳.
5. `# TODO(phase3)` روی هوک فصل/غول برای تکه‌ی کیهان.

---

## اجرا / تست محلی

```bash
python manage.py migrate
python -m game.equip_ascension_selftest
```

دیپلوی نکن تا اعداد قدرت و هزینه‌ها تأیید شوند.

# Kaiju wardrobes

Entry point in the mini app is the creature detail screen for any species in game.constants.SPECIES.
Before starting upgraded bot and web processes, back up the target database and run
python manage.py migrate with the matching settings. Include all 210 skin JPEGs in assets/images/kaijus.
Keep the prior release available. Reverting the migration drops ownership and chest records.
Run python manage.py test game.test_skins on a disposable test database.

Unlocks belong to accounts. Selection is per creature and ignored on a different owner or below
the lesser of level 81 and the five-star level cap for that rarity (60 common, 80 rare). Skin art runs through game.media and never modifies stats. Each species has six dedicated illustrations shared across eligible stages. The catalog and trial economy live in game/skins.py.
A free daily chest gives five shards per account per server-local day across all species; any of the player's kaiju of level 20+ opens it, long before a skin can be worn. A paid skin costs 80, 120, 120, 200 or 300 shards depending on the theme. Completing the six grants a claimable 30 diamonds once per species. Existing az_ keys and legacy reward claims are retained. No external payment.
Review economy and test on a Telegram staging account before rollout.
All 30 species have a seventh, unique illustration. After collecting all
six regular skins for that species, use the free claim button to equip it. It cannot be
gifted or crafted. The separate 30-diamond reward can be taken in either order.

## Since 2026-12-21 (owner)

This section wins over anything above that disagrees.

- Regular skins are rare. An active day is 15 hunts / arena attacks; four of them fill a capsule that opens to a skin
  the player lacks, of a species they own (game/skin_capsule.py). Each theme has its own way that makes it likelier.
  Bought outright they cost 1000 / 1400 / 1400 / 1900 / 2500 diamonds. Shard costs are unchanged. The free one («تاج پارس») opens only on
  a finished kaiju: 5 stars, the last level of its rarity, every part at its cap (`skins.free_state`).
- The 30 exclusives are sold for 500,000 Toman (game/skin_sales.py), never free, no discount, no gifts, no transfer:
  three new ones a week from the day the owner opens the sale in the bot («مدیریت» → «اسکین انحصاری»). Closed until
  then. No level needed, a serial number per copy, no power.
- No skin of any kind can be bought for somebody else (owner, 2026-12-21).
- An exclusive also shows in the bot's chat pictures; regular skins stay in the Mini App.
- Effects of every skin: telgame_site/mini/static/screens/06_skinfx.js. Gallery: 64_skins.js, api/skins.py.

# Kaiju wardrobes

Entry point in the mini app is the creature detail screen for any species in game.constants.SPECIES.
Before starting upgraded bot and web processes, back up the target database and run
python manage.py migrate with the matching settings. Include all 210 skin JPEGs in assets/images/kaijus.
Keep the prior release available. Reverting the migration drops ownership and chest records.
Run python manage.py test game.test_skins on a disposable test database.

Unlocks belong to accounts. Selection is per creature and ignored on a different owner or below
the lesser of level 81 and the five-star level cap for that rarity (60 common, 80 rare). Skin art runs through game.media and never modifies stats. Each species has six dedicated illustrations shared across eligible stages. The catalog and trial economy live in game/skins.py.
A free daily chest gives five shards per account per server-local day across all species; any of the player's kaiju of level 20+ opens it, long before a skin can be worn. A paid skin costs 80, 120, 120, 200 or 300 shards depending on the theme. Completing the six grants a claimable 30 diamonds once per species. Existing az_ keys and legacy reward claims are retained. Gifts buy a new copy for an
existing Telegram player, who can wear it on an eligible creature. No external payment.
Review economy and test on a Telegram staging account before rollout.
All 30 species have a seventh, unique illustration. After collecting all
six regular skins for that species, use the free claim button to equip it. It cannot be
gifted or crafted. The separate 30-diamond reward can be taken in either order.

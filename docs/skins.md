# Azargashasp wardrobe

Branch codex/skins. Entry point in the mini app is the creature detail screen for آذرگشسب.
Before starting upgraded bot and web processes, back up the target database and run
python manage.py migrate with the matching settings. Include all six assets/images/kaijus/az_*.jpg.
Keep the prior release available. Reverting the migration drops ownership and chest records.
Run python manage.py test game.test_skins on a disposable test database.

Unlocks belong to accounts. Selection is per creature and ignored on a different owner or below
level 81. Skin art runs through game.media and never modifies stats. The same six illustrations
serve stages 5 and 6. The catalog and trial economy live in game/skins.py.
A free daily chest gives five shards per account per server-local day. Fifty craft one paid
skin. Completing the six grants a claimable 30 diamonds once. Gifts buy a new copy for an
existing Telegram player, who can wear it on an eligible creature. No external payment.
Review economy and test on a Telegram staging account before rollout.

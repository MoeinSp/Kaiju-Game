import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from game import media


class CachePruneTests(SimpleTestCase):
    def test_old_one_off_cards_go_and_shared_art_stays(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(media, "CACHE_DIR", Path(folder)):
            old = time.time() - media.CACHE_ONE_OFF_MAX_AGE - 60
            for name, stamp in (("equip_card_a.jpg", old), ("equip_card_new.jpg", None), ("creature_x.jpg", old)):
                f = Path(folder) / name
                f.write_bytes(b"x" * 10)
                if stamp:
                    os.utime(f, (stamp, stamp))
            self.assertEqual(media.prune_cache(), (1, 10))
            self.assertEqual(sorted(os.listdir(folder)), ["creature_x.jpg", "equip_card_new.jpg"])

    def test_background_prune_is_throttled(self):
        with patch.object(media, "_last_prune", 0.0), patch.object(media, "prune_cache") as run:
            self.assertTrue(media.prune_cache_soon())
            self.assertFalse(media.prune_cache_soon())
            time.sleep(0.05)
            run.assert_called_once()

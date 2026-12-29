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

    def test_thumbs_are_trimmed_by_size_oldest_first(self):
        """They stay over deploys in a volume, so nothing else would ever empty the folder."""
        with tempfile.TemporaryDirectory() as folder, patch.object(media, "CACHE_DIR", Path(folder)), \
                patch.object(media, "THUMBS_MAX_BYTES", 25):
            thumbs = Path(folder) / "thumbs"
            thumbs.mkdir()
            for age, name in ((300, "a.webp"), (200, "b.webp"), (100, "c.webp")):
                (thumbs / name).write_bytes(b"x" * 10)
                os.utime(thumbs / name, (time.time() - age,) * 2)
            self.assertEqual(media.prune_cache(), (1, 10))
            self.assertEqual(sorted(os.listdir(thumbs)), ["b.webp", "c.webp"])

    def test_background_prune_is_throttled(self):
        with patch.object(media, "_last_prune", 0.0), patch.object(media, "prune_cache") as run:
            self.assertTrue(media.prune_cache_soon())
            self.assertFalse(media.prune_cache_soon())
            time.sleep(0.05)
            run.assert_called_once()


class SaveCardTest(SimpleTestCase):
    def test_a_card_is_never_seen_half_written(self):
        """The bot and the web share the folder: the final name appears only with the whole picture."""
        import tempfile
        from pathlib import Path

        from PIL import Image

        from game import media

        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "card.jpg"

            class Slow:
                def save(self, target, *args, **kwargs):
                    Path(target).write_bytes(b"x" * 9000)
                    assert not out.exists(), "half-written card under its final name"
                    Image.new("RGB", (64, 64)).save(target, *args, **kwargs)
            media._save_card(Slow(), out, 90)
            with Image.open(out) as im:
                im.load()
            self.assertEqual([f.name for f in Path(d).iterdir()], ["card.jpg"])

            class Broken:
                def save(self, target, *args, **kwargs):
                    Path(target).write_bytes(b"x")
                    raise OSError("disk full")
            with self.assertRaises(OSError):
                media._save_card(Broken(), Path(d) / "other.jpg", 90)
            self.assertEqual([f.name for f in Path(d).iterdir()], ["card.jpg"])

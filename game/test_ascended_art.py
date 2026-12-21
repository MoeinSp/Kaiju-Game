from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from PIL import Image

from game import media
from telgame_site.mini.core import equipment_img


class AscendedArtTests(SimpleTestCase):
    def test_art_and_urls_change_with_tier(self):
        with TemporaryDirectory() as tmp, patch.object(media, "CACHE_DIR", Path(tmp)):
            for name, slug in media.EQUIPMENT_NAME_TO_SLUG.items():
                item = SimpleNamespace(id=12, name=name, slot=media.EQUIPMENT_INFO[slug]["slot"], level=1)
                urls = set()
                for rarity in ("mythic", "titan", "cosmic"):
                    item.rarity = rarity
                    urls.add(equipment_img(item))
                    suffix = "" if rarity == "mythic" else "_" + rarity
                    with Image.open(media.EQUIPMENT_DIR / f"equip_{slug}{suffix}.jpg") as expected:
                        with Image.open(media.get_equipment_image_path(item)) as actual:
                            self.assertEqual(actual.size, (1024, 768))
                            # Compare the central art, excluding the stats overlay.
                            a = actual.crop((128, 100, 896, 590)).resize((16, 16))
                            b = expected.crop((128, 100, 896, 590)).resize((16, 16))
                            self.assertLess(max(abs(x-y) for x,y in zip(a.tobytes(), b.tobytes())), 12)
                self.assertEqual(len(urls), 3)

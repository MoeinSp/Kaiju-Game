import tempfile
from pathlib import Path
from unittest.mock import patch

from django.http import Http404
from django.test import RequestFactory, SimpleTestCase
from PIL import Image, features

from . import urls


class PictureFormatTests(SimpleTestCase):
    """The client gets the smallest format it says it can show, and an old one still gets a JPEG."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.source = root / "scene.png"
        Image.radial_gradient("L").resize((900, 900)).convert("RGB").save(self.source)
        for target, value in (("game.media.CACHE_DIR", root / "cache"), ("telgame_site.mini.urls.STATIC_DIR", root)):
            p = patch(target, value)
            p.start()
            self.addCleanup(p.stop)

    def get(self, accept, query="?s=m", **extra):
        return urls.static_file(RequestFactory().get("/app/s/scene.png" + query, HTTP_ACCEPT=accept, **extra), "scene.png")

    def body(self, resp):
        data = b"".join(resp.streaming_content)
        resp.close()
        return data

    def test_format_follows_accept(self):
        cases = [("image/webp,*/*", "image/webp", b"WEBP"), ("text/html", "image/jpeg", b"\xff\xd8\xff")]
        if features.check("avif"):
            cases.append(("image/avif,image/webp,*/*", "image/avif", b"ftypavif"))
        tags = set()
        for accept, ctype, magic in cases:
            with self.subTest(accept=accept):
                resp = self.get(accept)
                self.assertEqual(resp["Content-Type"], ctype)
                self.assertEqual(resp["Vary"], "Accept")
                self.assertIn(magic, self.body(resp)[:16])
                tags.add(resp["ETag"])
        self.assertEqual(len(tags), len(cases))

    def test_no_avif_support_falls_back_to_webp(self):
        with patch.dict(urls._CODECS, {"avif": False}):
            resp = self.get("image/avif,image/webp")
        self.assertEqual(resp["Content-Type"], "image/webp")
        resp.close()

    def test_unchanged_picture_is_304(self):
        first = self.get("image/webp")
        first.close()
        self.assertEqual(self.get("image/webp", HTTP_IF_NONE_MATCH=first["ETag"]).status_code, 304)

    def test_outside_the_folder_is_404(self):
        with self.assertRaises(Http404):
            urls.static_file(RequestFactory().get("/app/s/x"), "../secret.png")

import io
import tempfile
import threading
from pathlib import Path
from unittest import skipUnless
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
        self.get("image/avif,image/webp").close()
        urls._avif_jobs.join()   # the background encoder has finished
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

    @skipUnless(features.check("avif"), "no AVIF in this Pillow")
    def test_nobody_waits_for_avif(self):
        gate, real = threading.Event(), urls._thumb

        def slow(source, size, fmt="jpeg"):
            if fmt == "avif":
                calls.append(size)
                gate.wait(10)
            return real(source, size, fmt)
        calls = []
        with patch.object(urls, "_thumb", slow):
            for _ in range(3):   # served at once, and the picture is queued only once
                resp = self.get("image/avif,image/webp")
                self.assertEqual(resp["Content-Type"], "image/webp")
                resp.close()
            gate.set()
            urls._avif_jobs.join()
        self.assertEqual(calls, [320])
        resp = self.get("image/avif,image/webp")
        self.assertEqual(resp["Content-Type"], "image/avif")
        resp.close()

    @skipUnless(features.check("avif"), "no AVIF in this Pillow")
    def test_failed_encode_does_not_stop_the_worker(self):
        real = urls._thumb
        with patch.object(urls, "_thumb", lambda s, z, f="jpeg": 1 / 0 if f == "avif" else real(s, z, f)), \
                self.assertLogs(urls.log, "ERROR"):
            self.get("image/avif,image/webp").close()
            urls._avif_jobs.join()
        self.get("image/avif,image/webp").close()
        urls._avif_jobs.join()
        resp = self.get("image/avif,image/webp")
        self.assertEqual(resp["Content-Type"], "image/avif")
        resp.close()

    def test_quality_level_asks_for_smaller_copies(self):
        """`&q=` comes from the player's quality level (shell.html); without it nothing changes."""
        Image.new("RGB", (1200, 900), "#305080").save(self.source.with_suffix(".jpg"))

        def width(rel, query):
            resp = urls.static_file(RequestFactory().get("/app/s/" + rel + query, HTTP_ACCEPT="image/webp"), rel)
            return Image.open(io.BytesIO(self.body(resp))).width
        for query, want in (("", 1200), ("?q=l", 320), ("?q=m", 480), ("?s=m", 320), ("?s=m&q=l", 168), ("?s=m&q=m", 240),
                            ("?s=s", 168), ("?s=s&q=l", 96), ("?s=s&q=m", 120), ("?q=zzz", 1200)):
            with self.subTest(query=query):
                self.assertEqual(width("scene.jpg", query), want)
        self.assertEqual(width("scene.png", "?q=l"), 900)   # icon strips are cut by position: never resized
        resp = urls._serve_thumb(RequestFactory().get("/x?s=l&q=l", HTTP_ACCEPT="image/webp"), self.source, "private")
        self.assertEqual(Image.open(io.BytesIO(self.body(resp))).width, 320)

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

import gzip
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase, override_settings

from . import urls


@override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
class MiniShellTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        snapshot = patch.object(urls, "_shell_snapshot", None)
        snapshot.start()
        self.addCleanup(snapshot.stop)

    def test_shared_body_has_separate_responses_and_encodings(self):
        with patch.object(urls, "_static_versions", return_value={}) as versions:
            plain = urls.shell(self.factory.get("/app/?dev_user=player_one"))
            plain["X-Private"] = "private"
            packed = urls.shell(self.factory.get("/app/?dev_user=player_two", HTTP_ACCEPT_ENCODING="gzip"))
            versions.assert_called_once()
        self.assertNotIn("X-Private", packed)
        self.assertNotIn("Content-Encoding", plain)
        self.assertEqual(packed["Content-Encoding"], "gzip")
        self.assertEqual(plain.content, gzip.decompress(packed.content))
        self.assertNotIn(b"player_one", plain.content)
        self.assertEqual(packed["Cache-Control"], "no-store")
        self.assertEqual(packed["Vary"], "Accept-Encoding")

    def test_expiry_and_debug_rebuild(self):
        with patch.object(urls, "_static_versions", return_value={}) as versions:
            request = self.factory.get("/app/")
            urls.shell(request)
            urls._shell_snapshot = (0, b"expired", b"expired")
            self.assertNotEqual(urls.shell(request).content, b"expired")
            with override_settings(DEBUG=True):
                urls.shell(request)
            self.assertEqual(versions.call_count, 3)

    def test_spit_is_versioned_and_only_in_deferred_bundle(self):
        request = self.factory.get("/app/")
        html = urls.shell(request).content
        for kind in ("js", "css"):
            version, raw, _ = urls._bundle(kind, urls._SPIT[kind], "spit")
            path = f"/app/spit.{kind}?v={version}"
            self.assertIn(path.encode(), html)
            deferred = urls.bundle(self.factory.get(path), kind, "spit")
            self.assertEqual(deferred.content, raw)
            self.assertEqual(deferred["Cache-Control"], urls.IMMUTABLE)
            main = urls.bundle(request, kind).content
            for file in urls._SPIT[kind]:
                marker = f"/* {file.split('/')[-1]} */".encode()
                self.assertIn(marker, raw)
                self.assertNotIn(marker, main)
        self.assertIn(b"75_spit_entry.js", urls.bundle(request, "js").content)

    def test_feature_renderers_are_not_part_of_startup(self):
        request = self.factory.get("/app/")
        html = urls.shell(request).content
        main = urls.bundle(request, "js").content
        self.assertIn(b"K.crackEgg = function", main)
        for group, files in urls._FEATURES.items():
            with self.subTest(group=group):
                version, raw, _ = urls._bundle("js", files, group)
                url = f"/app/{group}.js?v={version}"
                self.assertIn(url.encode(), html)
                resp = urls.bundle(self.factory.get(url), "js", group)
                self.assertEqual(resp["Cache-Control"], urls.IMMUTABLE)
                self.assertEqual(raw, resp.content)
                for file in files:
                    name = file.split("/")[-1]
                    self.assertIn(name.replace(".js", "_entry.js").encode(), main)
                    self.assertNotIn(f"/* {name} */".encode(), main)
                    self.assertIn(f"/* {name} */".encode(), raw)

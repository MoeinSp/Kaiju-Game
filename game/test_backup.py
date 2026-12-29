"""The backup is written object by object: same content as before, no big copy in memory."""

import gzip
import io
import json
import tempfile
import tracemalloc
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from bio_lab.models import User
from game import backup


class StreamedBackupTest(TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        settings = override_settings(BACKUP_DIR=self.dir.name)
        settings.enable()
        self.addCleanup(settings.disable)
        User.objects.bulk_create(
            User(id=1000 + i, first_name=f"بازیکن «{i}»", lab_name='{"model": "x\n') for i in range(50))

    def names(self):
        return sorted(f.name for f in Path(self.dir.name).iterdir())

    def test_same_objects_as_a_plain_dump(self):
        plain = io.StringIO()
        call_command("dumpdata", *backup.BACKUP_APPS, *[f"--exclude={x}" for x in backup.BACKUP_EXCLUDE],
                     "--natural-foreign", "--natural-primary", stdout=plain)
        meta = backup.create_backup("auto")
        data = backup.read_payload(meta["path"])
        self.assertEqual(data["objects"], json.loads(plain.getvalue()))
        self.assertEqual(meta["manifest"]["object_count"], len(data["objects"]))
        self.assertEqual(self.names(), [meta["name"]])
        with gzip.open(meta["path"], "rt", encoding="utf-8") as fh:
            self.assertTrue(fh.read(20).startswith('{"manifest": '))

    def test_a_backup_restores(self):
        meta = backup.create_backup("auto")
        User.objects.filter(id__lt=1040).delete()
        User.objects.filter(id=1045).update(first_name="عوض شد")
        backup.restore_from_file(meta["name"])
        self.assertEqual(User.objects.filter(id__gte=1000, id__lt=1050).count(), 50)
        self.assertEqual(User.objects.get(id=1045).first_name, "بازیکن «45»")

    def test_memory_does_not_grow_with_the_database(self):
        def peak():
            tracemalloc.start()
            try:
                backup.create_backup("auto")
                return tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        peak()                                     # imports and caches
        small = peak()
        User.objects.bulk_create(User(id=5000 + i, first_name="ب" * 60) for i in range(2000))
        self.assertLess(peak() - small, 6 * 1024 * 1024)   # the text alone is ~5 MB, 10+ MB in memory

    def test_a_failed_backup_leaves_nothing(self):
        with patch.object(backup, "call_command", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
            backup.create_backup("auto")
        self.assertEqual(self.names(), [])

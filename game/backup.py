"""Whole-database backup and restore.

Deliberately different in kind from game/theme.py. A theme loadout is cosmetic
and safe to switch on a whim; a backup contains every player's gold, creatures
and buildings, so restoring one **destroys current game state** and needs an
explicit, typed confirmation from the operator.

Format: one gzipped JSON file holding a manifest plus Django's own serialised
objects::

    {"manifest": {...}, "objects": [ …django dumpdata output… ]}

Gzipped JSON rather than a raw ``pg_dump``/``.db`` copy on purpose — the point
is that a backup taken on the SQLite dev box restores onto the Postgres VPS.
That only works if the dump is engine-neutral, which Django's serialiser is and
a binary dump is not.

What's excluded and why:

* ``contenttypes`` and ``auth.Permission`` — recreated by ``migrate``. Including
  them makes restore fail on primary-key collisions the moment the target
  database has a different app/model ordering.
* ``sessions`` — restoring someone else's session cookies is pointless and
  slightly hostile. Everyone just logs in again.

``auth.User`` *is* included, so restoring onto a fresh VPS brings the panel
logins with it. That does mean a restore can change the password you're logged
in with, which is why the panel warns about it.
"""

from __future__ import annotations

import gzip
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

import django
from django.conf import settings
from django.core import serializers
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

BACKUP_FORMAT_VERSION = 1

# Everything the game owns, plus panel logins. Order matters for restore only in
# that Django resolves forward references itself, so this is just "what to dump".
BACKUP_APPS = ["bio_lab", "auth"]
BACKUP_EXCLUDE = [
    "contenttypes",
    "auth.permission",
    "sessions",
    "admin.logentry",
    "bio_lab.attacklog",
    "bio_lab.duellog",
    "bio_lab.groupeventlog",
    "bio_lab.interactivebattle",
    "bio_lab.dailyactionlog",
    "bio_lab.dailyresourcegain",
    "bio_lab.raiddamagelog",
]

_SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


class BackupError(Exception):
    """Anything that should be shown to the operator instead of a traceback."""


def backup_dir() -> Path:
    path = Path(getattr(settings, "BACKUP_DIR", Path(settings.BASE_DIR) / "backups"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_label(label: str) -> str:
    label = _SAFE_NAME.sub("-", (label or "").strip())[:40].strip("-")
    return label or "backup"


def _manifest(object_count: int, label: str) -> dict[str, Any]:
    engine = settings.DATABASES["default"]["ENGINE"].rsplit(".", 1)[-1]
    return {
        "format_version": BACKUP_FORMAT_VERSION,
        "created_at": timezone.now().isoformat(),
        "label": label,
        "django_version": django.get_version(),
        "db_engine": engine,
        "apps": BACKUP_APPS,
        "excluded": BACKUP_EXCLUDE,
        "object_count": object_count,
    }


_OBJECT_MARK = '{"model": "'
_GZIP_LEVEL = 6     # 9 (the default) costs several times the CPU for ~1% smaller files


class _Body:
    """Where dumpdata writes: straight into the compressed file, counting the objects."""

    def __init__(self, fh) -> None:
        self._fh = fh
        self.objects = 0

    def write(self, text: str) -> int:
        if text.startswith(_OBJECT_MARK):   # backup_serializer writes one object per call
            self.objects += 1
        return self._fh.write(text)

    def flush(self) -> None:
        """Nothing to do: the file is flushed when it closes."""


def create_backup(label: str = "") -> dict[str, Any]:
    """Write a new backup file and return its metadata.

    The dump goes to the disk object by object and is never held in memory. It used to be one
    string: Python keeps Persian text at 2-4 bytes a character, so once the database had grown
    it passed the bot container's 1.5 GB and the kernel killed EVERY automatic backup, ~48 a
    day from 2026-12-22 on, each after minutes of full CPU that slowed the whole game.
    It is never parsed back either: that froze the bot for 15-25 s (2026-12-03).

    The manifest must come first (describe_backup reads the head of the file) but holds the
    object count, so the objects are written to their own file and appended behind it: gzip
    members simply follow each other and every reader sees one stream."""
    label = _safe_label(label)
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    path = backup_dir() / f"{stamp}_{label}.json.gz"
    body, whole = path.with_name(path.name + ".body.part"), path.with_name(path.name + ".part")
    for old in backup_dir().glob("*.part"):      # left by a backup that was killed half-way
        if datetime.now().timestamp() - old.stat().st_mtime > 3600:
            old.unlink(missing_ok=True)
    serializers.register_serializer("kaiju_backup", "game.backup_serializer")
    try:
        with gzip.open(body, "wt", encoding="utf-8", compresslevel=_GZIP_LEVEL) as fh:
            out = _Body(fh)
            call_command(
                "dumpdata",
                *BACKUP_APPS,
                *[f"--exclude={item}" for item in BACKUP_EXCLUDE],
                "--natural-foreign",
                "--natural-primary",
                "--format=kaiju_backup",
                stdout=out,
            )
        manifest = json.dumps(_manifest(out.objects, label), ensure_ascii=False)
        with open(whole, "wb") as fh, open(body, "rb") as objects:
            fh.write(gzip.compress(('{"manifest": ' + manifest + ', "objects": ').encode("utf-8")))
            shutil.copyfileobj(objects, fh, 1 << 20)
            fh.write(gzip.compress(b"}"))
        whole.replace(path)      # the listing only ever sees a finished file
    finally:
        body.unlink(missing_ok=True)
        whole.unlink(missing_ok=True)
    return describe_backup(path)


def _read_manifest(path: Path) -> dict[str, Any] | None:
    """The manifest from the first bytes of an archive (it is written first), without
    unpacking the objects."""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        head = fh.read(64 * 1024)
    key = head.find('"manifest"')
    start = head.find("{", key) if key >= 0 else -1
    if start < 0:
        return None
    manifest, _end = json.JSONDecoder().raw_decode(head, start)
    return manifest if isinstance(manifest, dict) else None


def describe_backup(path: Path) -> dict[str, Any]:
    """Metadata for one backup file, read without loading the objects.

    Files that aren't ours (or are truncated) are reported with
    ``manifest: None`` rather than raising — a broken file in the directory
    shouldn't take the whole listing page down.
    """
    stat = path.stat()
    try:
        manifest = _read_manifest(path)
    except (OSError, ValueError, EOFError):
        manifest = None
    return {
        "name": path.name,
        "path": path,
        "size_bytes": stat.st_size,
        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone()),
        "manifest": manifest,
    }


def list_backups() -> list[dict[str, Any]]:
    return sorted(
        (describe_backup(p) for p in backup_dir().glob("*.json.gz")),
        key=lambda item: item["name"],
        reverse=True,
    )


def resolve_backup(name: str) -> Path:
    """Turn a user-supplied filename into a path inside the backup directory.

    The containment check is the security boundary: ``name`` arrives from a form
    field, and without it a crafted ``../../`` would let the panel read or delete
    arbitrary files.
    """
    candidate = (backup_dir() / Path(name).name).resolve()
    if candidate.parent != backup_dir().resolve() or not candidate.is_file():
        raise BackupError("این فایل پشتیبان پیدا نشد.")
    return candidate


def delete_backup(name: str) -> None:
    resolve_backup(name).unlink()


AUTO_BACKUPS_KEPT = 2


def prune_auto_backups(keep: int = AUTO_BACKUPS_KEPT) -> int:
    """Delete all but the newest `keep` AUTOMATIC backups (`*_auto.json.gz`). Every auto
    backup is sent to the owner on Telegram the moment it is made, so the server copy is
    only a short safety net — left alone they filled the disk (1,030 files, 4.4 GB) and
    took the database down on 2026-10-09. Manual and uploaded backups are never touched."""
    files = sorted(backup_dir().glob("*_auto.json.gz"), key=lambda f: f.name, reverse=True)
    removed = 0
    for old in files[max(0, keep):]:
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def read_payload(source: Path | BinaryIO) -> dict[str, Any]:
    """Parse and sanity-check an archive without applying it."""
    try:
        if isinstance(source, Path):
            with gzip.open(source, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
        else:
            with gzip.open(source, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
    except (OSError, ValueError, EOFError) as exc:
        raise BackupError("فایل پشتیبان خراب یا با فرمت اشتباهه (باید .json.gz باشه).") from exc

    if not isinstance(data, dict) or "objects" not in data:
        raise BackupError("ساختار فایل پشتیبان درست نیست.")
    manifest = data.get("manifest") or {}
    version = manifest.get("format_version")
    if version != BACKUP_FORMAT_VERSION:
        raise BackupError(
            f"نسخه‌ی فرمت این پشتیبان ({version}) با نسخه‌ی فعلی ({BACKUP_FORMAT_VERSION}) نمی‌خونه."
        )
    if not isinstance(data["objects"], list):
        raise BackupError("بخش objects باید یک لیست باشه.")
    return data


def _reset_sequences() -> None:
    """Advance every table's auto-increment sequence past the largest restored id.
    A plain SQL no-op on SQLite; essential on Postgres after a keyed reload."""
    from django.apps import apps
    from django.core.management.color import no_style
    from django.db import connection

    statements = connection.ops.sequence_reset_sql(no_style(), list(apps.get_models()))
    if not statements:
        return
    with connection.cursor() as cursor:
        for sql in statements:
            cursor.execute(sql)


def restore_payload(data: dict[str, Any]) -> dict[str, Any]:
    """Replace the entire database contents with `data`.

    Wrapped in one transaction so a mid-restore failure leaves the old data
    intact instead of a half-wiped database — the single most important property
    of this function. Everything is deserialised *before* the flush for the same
    reason: a malformed object should abort while the old rows are still there.
    """
    objects = list(
        serializers.deserialize("json", json.dumps(data["objects"]), ignorenonexistent=True)
    )

    with transaction.atomic():
        # flush truncates every table and re-emits post_migrate, which recreates
        # contenttypes and permissions — the two things the dump deliberately omits
        call_command("flush", "--noinput", verbosity=0)
        for obj in objects:
            obj.save()
        # CRITICAL on Postgres: the objects were re-inserted with their original
        # primary keys, but that doesn't advance the auto-increment sequences, so
        # the very next INSERT of a new row (a wheel spin, a mission log, a crate)
        # collides with a restored pk — an IntegrityError that silently breaks
        # half the game. Reset every sequence to max(pk)+1 here. (No-op on SQLite,
        # which derives the next id from the table itself.)
        _reset_sequences()

    # the restored rows include the theme tables, so the in-memory caches the bot
    # reads from are now stale; refresh them here rather than at every call site
    from game.theme import refresh_theme_caches

    refresh_theme_caches()

    return {
        "object_count": len(objects),
        "manifest": data.get("manifest") or {},
    }


def restore_from_file(name: str) -> dict[str, Any]:
    return restore_payload(read_payload(resolve_backup(name)))


def restore_from_upload(fileobj: BinaryIO) -> dict[str, Any]:
    return restore_payload(read_payload(fileobj))


def store_upload(fileobj: BinaryIO, label: str = "uploaded") -> dict[str, Any]:
    """Validate an uploaded archive and keep it alongside the local ones, so an
    operator can move a backup between machines without restoring it right away."""
    data = read_payload(fileobj)
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    path = backup_dir() / f"{stamp}_{_safe_label(label)}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    return describe_backup(path)

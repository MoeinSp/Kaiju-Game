"""«آموزش‌ها» — short how-to entries, each with an optional video the owner uploads from the admin
panel (owner 2026-12-05: «آموزش تف‌بازی با آیدی توی هر چتی … فیلمشم بگیرم توی یه بخش ربات»).

The text lives in bot/handlers/tutorials.py (it needs the bot's @username and the emoji); here
only the list and the stored video. Sync DB helpers: call them through run_db."""

from __future__ import annotations

from bio_lab.models import TutorialVideo

# key → (title, short line for the list). The key is also the deep link: /start tut_<key>.
TUTORIALS: dict[str, tuple[str, str]] = {
    "spit_inline": ("تف‌بازی با آیدی توی هر چتی", "با رفیقت توی پیوی یا هر گروهی تف‌بازی کن"),
}

KINDS = ("video", "animation", "document")


def get_video(key: str) -> tuple[str, str] | None:
    """(file_id, kind) of the entry's video, or None."""
    row = TutorialVideo.objects.filter(key=key).only("file_id", "kind").first()
    return (row.file_id, row.kind) if row else None


def videos() -> dict[str, str]:
    """key → kind, for every entry that has a video."""
    return dict(TutorialVideo.objects.values_list("key", "kind"))


def set_video(key: str, file_id: str, kind: str) -> None:
    if key not in TUTORIALS or kind not in KINDS or not file_id:
        raise ValueError(key)
    TutorialVideo.objects.update_or_create(key=key, defaults={"file_id": file_id, "kind": kind})


def clear_video(key: str) -> None:
    TutorialVideo.objects.filter(key=key).delete()

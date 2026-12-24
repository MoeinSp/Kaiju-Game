"""The tutorial became four chapters (game/story.py CHAPTERS, 2026-12-24). No step moves here: everybody in the middle
of it gets a mark, and the main menu tells them once which chapter they are in (story.chapters_news)."""

from django.db import migrations

KEY = "news_chapters"
FIRST, TOTAL = 2, 30   # the first two steps are the opening scene; 30 = finished


def forward(apps, schema_editor):
    User = apps.get_model("bio_lab", "User")
    batch = []
    for user in User.objects.filter(story_step__gte=FIRST, story_step__lt=TOTAL).only("id", "coach_seen").iterator(chunk_size=500):
        seen = list(user.coach_seen or [])
        if KEY in seen:
            continue
        user.coach_seen = seen + [KEY]
        batch.append(user)
        if len(batch) >= 500:
            User.objects.bulk_update(batch, ["coach_seen"])
            batch = []
    if batch:
        User.objects.bulk_update(batch, ["coach_seen"])


class Migration(migrations.Migration):
    dependencies = [("bio_lab", "0189_story_research_last")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]

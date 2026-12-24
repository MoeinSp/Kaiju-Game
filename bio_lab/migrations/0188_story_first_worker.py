"""«اولین کارگر» was added to the story as step 6 (game/story.py, 2026-12-24). story_step is an index into
STORY_QUESTS: everybody who had already passed that point moves one on, so nobody repeats or loses a step."""

from django.db import migrations
from django.db.models import F

NEW_STEP = 6


def forward(apps, schema_editor):
    apps.get_model("bio_lab", "User").objects.filter(story_step__gte=NEW_STEP).update(story_step=F("story_step") + 1)


def backward(apps, schema_editor):
    apps.get_model("bio_lab", "User").objects.filter(story_step__gt=NEW_STEP).update(story_step=F("story_step") - 1)


class Migration(migrations.Migration):
    dependencies = [("bio_lab", "0187_skin_wheel")]
    operations = [migrations.RunPython(forward, backward)]

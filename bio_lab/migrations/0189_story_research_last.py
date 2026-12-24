"""«اولین پژوهش» needs the main hall at level 5 but stood right after level 3, so the story stopped there for
everybody. It moved from step 23 to the very end, step 29 (game/story.py, 2026-12-24); story_step is an index: whoever had
passed it moves one back, whoever stands on it now stands on the next step. Nobody loses one."""

from django.db import migrations
from django.db.models import F

OLD, NEW = 23, 29


def forward(apps, schema_editor):
    apps.get_model("bio_lab", "User").objects.filter(story_step__gt=OLD, story_step__lte=NEW).update(story_step=F("story_step") - 1)


def backward(apps, schema_editor):
    apps.get_model("bio_lab", "User").objects.filter(story_step__gte=OLD, story_step__lt=NEW).update(story_step=F("story_step") + 1)


class Migration(migrations.Migration):
    dependencies = [("bio_lab", "0188_story_first_worker")]
    operations = [migrations.RunPython(forward, backward)]

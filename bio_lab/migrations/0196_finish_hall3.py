"""The main hall reaches level 3 in 5 seconds now (it took 19 hours): whoever is still waiting for it is done too.
The upgrade itself is applied, and announced, by the game as if its time had come (game/buildings.py)."""

from django.db import migrations
from django.utils import timezone


def forward(apps, schema_editor):
    now = timezone.now()
    apps.get_model("bio_lab", "BuildingUpgrade").objects.filter(
        building__building_type="main_hall", target_level=3, finishes_at__gt=now).update(finishes_at=now)


class Migration(migrations.Migration):
    dependencies = [("bio_lab", "0195_story_order")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]

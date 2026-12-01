import datetime

from django.db import migrations, models
from django.utils import timezone


def shield_newcomers(apps, schema_editor):
    """Players already inside their first 3 days get the group half of the newcomer shield too
    (new ones get it with their first kaiju; the arena half is computed from the dates)."""
    User = apps.get_model("bio_lab", "User")
    Creature = apps.get_model("bio_lab", "Creature")
    now = timezone.now()
    days = datetime.timedelta(days=3)
    rows = (User.objects.filter(created_at__gt=now - days)
            .filter(models.Exists(Creature.objects.filter(owner_id=models.OuterRef("pk"))))
            .only("id", "created_at", "group_shield_until"))
    for user in rows:
        until = user.created_at + days
        if user.group_shield_until is None or user.group_shield_until < until:
            User.objects.filter(id=user.id).update(group_shield_until=until)


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0146_interactivebattle_perk_state"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="best_power",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="best_power_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(shield_newcomers, migrations.RunPython.noop),
    ]

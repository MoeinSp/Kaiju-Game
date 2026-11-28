from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0145_perk_discovery"),
    ]

    operations = [
        migrations.AddField(
            model_name="interactivebattle",
            name="perk_state",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0152_forgematerials_mythic_melts"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="coach_seen",
            field=models.JSONField(blank=True, default=list),
        ),
    ]

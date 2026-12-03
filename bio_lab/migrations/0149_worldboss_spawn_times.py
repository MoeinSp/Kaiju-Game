from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0148_spit_match"),
    ]

    operations = [
        migrations.AddField(
            model_name="worldbossstate",
            name="spawn_times",
            field=models.CharField(default="17:00,21:00", max_length=64),
        ),
    ]

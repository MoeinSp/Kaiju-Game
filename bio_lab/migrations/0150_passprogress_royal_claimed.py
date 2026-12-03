from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0149_worldboss_spawn_times"),
    ]

    operations = [
        migrations.AddField(
            model_name="passprogress",
            name="royal_claimed",
            field=models.IntegerField(default=0),
        ),
    ]

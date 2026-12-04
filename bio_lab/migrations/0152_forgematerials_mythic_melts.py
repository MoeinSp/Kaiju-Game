from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0151_allianceboost_rate"),
    ]

    operations = [
        migrations.AddField(
            model_name="forgematerials",
            name="mythic_melt_day",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
        migrations.AddField(
            model_name="forgematerials",
            name="mythic_melts",
            field=models.IntegerField(default=0),
        ),
    ]

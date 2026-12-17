from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0168_alliance_treasury_deposit"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="axfer_pending",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="creaturepickticket",
            name="star_level",
            field=models.PositiveSmallIntegerField(default=1),
        ),
    ]

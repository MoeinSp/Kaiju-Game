from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0172_ad_campaigns"),
    ]

    operations = [
        migrations.AddField(
            model_name="adcampaign",
            name="archived_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]

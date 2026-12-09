from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0159_zibal_payment"),
    ]

    operations = [
        migrations.AddField(
            model_name="botconfig",
            name="zibal_callback_base",
            field=models.CharField(blank=True, default="", max_length=256),
        ),
    ]

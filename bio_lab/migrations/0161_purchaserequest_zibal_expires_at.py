from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0160_botconfig_zibal_callback_base"),
    ]

    operations = [
        migrations.AddField(
            model_name="purchaserequest",
            name="zibal_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

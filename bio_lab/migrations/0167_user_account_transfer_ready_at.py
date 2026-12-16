from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0166_store_credit"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="account_transfer_ready_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

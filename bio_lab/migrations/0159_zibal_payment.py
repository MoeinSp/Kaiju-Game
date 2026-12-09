from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0158_user_is_alliance_deputy"),
    ]

    operations = [
        migrations.AddField(
            model_name="botconfig",
            name="zibal_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="botconfig",
            name="zibal_test_mode",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="botconfig",
            name="zibal_merchant_enc",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="purchaserequest",
            name="payment_method",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="purchaserequest",
            name="zibal_track_id",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="purchaserequest",
            name="zibal_ref_number",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="purchaserequest",
            name="zibal_card_masked",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddIndex(
            model_name="purchaserequest",
            index=models.Index(fields=["zibal_track_id"], name="bio_lab_pr_zibal_track_idx"),
        ),
    ]

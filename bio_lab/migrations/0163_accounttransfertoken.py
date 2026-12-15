from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0162_cave_warm_pity"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccountTransferToken",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(db_index=True, max_length=24, unique=True)),
                ("source_id_snapshot", models.BigIntegerField()),
                ("created_by_id", models.BigIntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("redeemed_at", models.DateTimeField(blank=True, null=True)),
                ("redeemed_by_id", models.BigIntegerField(blank=True, null=True)),
                (
                    "source",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="transfer_tokens",
                        to="bio_lab.user",
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="accounttransfertoken",
            index=models.Index(fields=["source", "redeemed_at", "revoked_at"], name="axfer_src_active_idx"),
        ),
    ]

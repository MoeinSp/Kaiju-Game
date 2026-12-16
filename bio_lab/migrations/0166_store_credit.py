from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0165_alchemy_tickets_2_4_6"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="store_credit_toman",
            field=models.BigIntegerField(default=0),
        ),
        migrations.CreateModel(
            name="StoreCreditLedger",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount_toman", models.BigIntegerField()),
                (
                    "reason",
                    models.CharField(
                        choices=[
                            ("zibal_orphan", "zibal_orphan"),
                            ("purchase_spend", "purchase_spend"),
                            ("admin_adjust", "admin_adjust"),
                        ],
                        max_length=32,
                    ),
                ),
                ("zibal_track_id", models.BigIntegerField(blank=True, null=True, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "purchase_request",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="bio_lab.purchaserequest",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="store_credit_ledger",
                        to="bio_lab.user",
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="storecreditledger",
            index=models.Index(fields=["user", "-created_at"], name="bio_lab_scl_user_created_idx"),
        ),
    ]

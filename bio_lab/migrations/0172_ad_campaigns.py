from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0171_purchaserequest_gift_to"),
    ]

    operations = [
        migrations.CreateModel(
            name="AdCampaign",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80)),
                ("kind", models.CharField(db_index=True, max_length=16)),
                ("code", models.CharField(max_length=16, unique=True)),
                ("api_key", models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ("price_toman", models.BigIntegerField(default=0)),
                ("note", models.CharField(blank=True, default="", max_length=200)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name="AdArrival",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("via", models.CharField(max_length=8)),
                ("arrived_at", models.DateTimeField(auto_now_add=True)),
                ("campaign", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="arrivals", to="bio_lab.adcampaign")),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="ad_arrival", to="bio_lab.user")),
            ],
        ),
        migrations.CreateModel(
            name="AdOpen",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("user_id", models.BigIntegerField()),
                ("opened_at", models.DateTimeField(auto_now_add=True)),
                ("campaign", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="opens", to="bio_lab.adcampaign")),
            ],
        ),
        migrations.AddIndex(
            model_name="adarrival",
            index=models.Index(fields=["campaign", "arrived_at"], name="ad_arrival_camp_at_idx"),
        ),
        migrations.AddIndex(
            model_name="adopen",
            index=models.Index(fields=["campaign", "opened_at"], name="ad_open_camp_at_idx"),
        ),
    ]

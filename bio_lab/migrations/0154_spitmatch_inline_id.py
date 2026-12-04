from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0153_user_coach_seen"),
    ]

    operations = [
        migrations.AddField(
            model_name="spitmatch",
            name="inline_id",
            field=models.CharField(blank=True, max_length=80, null=True, unique=True),
        ),
    ]

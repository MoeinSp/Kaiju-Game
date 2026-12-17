from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0169_login_calendar_and_axfer_pending"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="login_calendar_day",
            field=models.IntegerField(default=0),
        ),
    ]

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0170_user_login_calendar_day"),
    ]

    operations = [
        migrations.AddField(
            model_name="purchaserequest",
            name="gift_to",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="gift_purchases",
                to="bio_lab.user",
            ),
        ),
    ]

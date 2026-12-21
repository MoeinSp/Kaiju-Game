from django.db import migrations, models


def to_gold(apps, schema_editor):
    """Only the old default: a choice of «همه» made in the panel stays."""
    apps.get_model("bio_lab", "BotConfig").objects.filter(pass_skin_for="premium").update(pass_skin_for="gold")


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0182_reward_rates"),
    ]

    operations = [
        migrations.AlterField(
            model_name="botconfig",
            name="pass_skin_for",
            field=models.CharField(default="gold", max_length=8),
        ),
        migrations.RunPython(to_gold, migrations.RunPython.noop),
    ]

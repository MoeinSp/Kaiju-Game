from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0156_tutorialvideo"),
    ]

    operations = [
        migrations.AddField(
            model_name="botconfig",
            name="ops_chat_id",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="botconfig",
            name="ops_topics_json",
            field=models.TextField(blank=True, default=""),
        ),
    ]

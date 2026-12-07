from django.db import migrations, models


def forwards(apps, schema_editor):
    User = apps.get_model("bio_lab", "User")
    Alliance = apps.get_model("bio_lab", "Alliance")
    for al in Alliance.objects.exclude(deputy_id=None).only("id", "deputy_id"):
        User.objects.filter(id=al.deputy_id, alliance_id=al.id).update(is_alliance_deputy=True)


def backwards(apps, schema_editor):
    User = apps.get_model("bio_lab", "User")
    Alliance = apps.get_model("bio_lab", "Alliance")
    User.objects.filter(is_alliance_deputy=True).update(is_alliance_deputy=False)
    for al in Alliance.objects.all().only("id"):
        dep = User.objects.filter(alliance_id=al.id, is_alliance_deputy=True).order_by("id").first()
        Alliance.objects.filter(id=al.id).update(deputy_id=dep.id if dep else None)


class Migration(migrations.Migration):

    dependencies = [
        ("bio_lab", "0157_botconfig_ops_hub"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="is_alliance_deputy",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(forwards, backwards),
    ]

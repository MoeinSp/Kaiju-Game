"""Alchemy tickets: sacrifice sizes 3/6/10 → 2/4/6."""

from django.db import migrations, models


def copy_to_new(apps, schema_editor):
    User = apps.get_model("bio_lab", "User")
    for u in User.objects.all().iterator():
        User.objects.filter(pk=u.pk).update(
            alchemy_ticket_2=int(u.alchemy_ticket_3 or 0),
            alchemy_ticket_4=int(u.alchemy_ticket_6 or 0),
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("bio_lab", "0164_alchemy_tickets_and_buffs"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="alchemy_ticket_2",
            field=models.IntegerField(default=0),
        ),
        migrations.AddField(
            model_name="user",
            name="alchemy_ticket_4",
            field=models.IntegerField(default=0),
        ),
        migrations.RunPython(copy_to_new, noop_reverse),
        # old mid (6) → legacy; old top (10) → new mid name alchemy_ticket_6
        migrations.RenameField(
            model_name="user",
            old_name="alchemy_ticket_6",
            new_name="alchemy_ticket_6_legacy",
        ),
        migrations.RenameField(
            model_name="user",
            old_name="alchemy_ticket_10",
            new_name="alchemy_ticket_6",
        ),
        migrations.RemoveField(model_name="user", name="alchemy_ticket_3"),
        migrations.RemoveField(model_name="user", name="alchemy_ticket_6_legacy"),
    ]

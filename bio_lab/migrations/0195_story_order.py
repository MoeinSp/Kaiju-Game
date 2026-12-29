"""«تالار مِهر سطح ۳» (19 hours of building) stood at step 21 and more than half of the players who reached it stopped
there. It and what depends on it moved behind the steps that can be played meanwhile (game/story.py, 2026-12-29).
story_step is an index: everybody goes to the first step they have not done, and what they had done behind it is
remembered in coach_seen as «paid:<title>», so nothing is lost and nothing is paid twice."""

from django.db import migrations

FIRST = 21
OLD = ["تالار مِهر سطح ۳", "اولین آهنگری", "طبقه‌ی ۵ برج موگن", "غول سرگردان", "دو کایجو", "اولین ادغام", "اتحاد"]
NEW = ["طبقه‌ی ۵ برج موگن", "دو کایجو", "اتحاد", "غول سرگردان", "تالار مِهر سطح ۳", "اولین آهنگری", "اولین ادغام"]
PAID, NEWS = "paid:", "news_chapters"


def moved(step, seen, old, new):
    """(new step, new coach_seen) of a player on `step` of the `old` order."""
    done = set(old[:step - FIRST]) | {k[len(PAID):] for k in seen if k.startswith(PAID)}
    at = next((i for i, title in enumerate(new) if title not in done), len(new))
    seen = [k for k in seen if not k.startswith(PAID)]
    return FIRST + at, seen + [PAID + t for t in new[at:] if t in done]


def _run(apps, old, new, news):
    User = apps.get_model("bio_lab", "User")
    rows = User.objects.filter(story_step__gte=FIRST, story_step__lt=FIRST + len(OLD)).only("id", "story_step", "coach_seen")
    batch = []
    for user in rows.iterator(chunk_size=500):
        user.story_step, user.coach_seen = moved(user.story_step, list(user.coach_seen or []), old, new)
        if news and NEWS not in user.coach_seen:
            user.coach_seen = user.coach_seen + [NEWS]
        batch.append(user)
    User.objects.bulk_update(batch, ["story_step", "coach_seen"], batch_size=500)


def forward(apps, schema_editor):
    _run(apps, OLD, NEW, True)


def backward(apps, schema_editor):
    _run(apps, NEW, OLD, False)


class Migration(migrations.Migration):
    dependencies = [("bio_lab", "0194_comeback_gift")]
    operations = [migrations.RunPython(forward, backward)]

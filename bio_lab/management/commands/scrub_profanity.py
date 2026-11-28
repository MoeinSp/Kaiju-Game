"""Find (and optionally rewrite) player-chosen names that fail the profanity filter.

Covers lab names, creature nicknames, and alliance names. Does NOT touch species
names (`Creature.name`) — those are game data, not player-typed.

    python manage.py scrub_profanity --dry-run     # report only (default)
    python manage.py scrub_profanity --apply       # rewrite to random clean names

Safe to re-run: already-clean names are left alone. --apply picks a unique
replacement for labs/alliances and clears or rewrites creature nicknames.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from bio_lab.models import Alliance, Creature, User
from bio_lab.repository import lab_name_taken
from game.profanity import (
    contains_profanity,
    random_alliance_name,
    random_creature_nick,
    random_lab_name,
)


class Command(BaseCommand):
    help = "Report / rewrite profane lab, creature, and alliance names."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true",
            help="rewrite matches to random clean names (default is dry-run)",
        )
        parser.add_argument(
            "--clear-nicks", action="store_true",
            help="with --apply, blank creature nicknames instead of randomizing them",
        )

    def handle(self, *args, **opts):
        apply = opts["apply"]
        clear_nicks = opts["clear_nicks"]
        mode = "APPLY" if apply else "DRY-RUN"
        self.stdout.write(f"scrub_profanity [{mode}]")

        lab_hits = []
        for u in User.objects.exclude(lab_name__isnull=True).exclude(lab_name="").iterator():
            if contains_profanity(u.lab_name):
                lab_hits.append(u)

        nick_hits = []
        for c in Creature.objects.exclude(custom_name="").iterator():
            if contains_profanity(c.custom_name):
                nick_hits.append(c)

        ally_hits = []
        for a in Alliance.objects.all().iterator():
            if contains_profanity(a.name):
                ally_hits.append(a)

        self.stdout.write(f"\n== آزمایشگاه‌ها ({len(lab_hits)}) ==")
        for u in lab_hits:
            self.stdout.write(f"  user={u.id}  lab={u.lab_name!r}")

        self.stdout.write(f"\n== لقب هیولا ({len(nick_hits)}) ==")
        for c in nick_hits:
            self.stdout.write(
                f"  creature={c.id} owner={c.owner_id} nick={c.custom_name!r} species={c.name!r}"
            )

        self.stdout.write(f"\n== اتحادها ({len(ally_hits)}) ==")
        for a in ally_hits:
            self.stdout.write(f"  alliance={a.id} name={a.name!r} leader={a.leader_id}")

        total = len(lab_hits) + len(nick_hits) + len(ally_hits)
        self.stdout.write(f"\nجمع: {total}")
        if not apply:
            self.stdout.write("هیچ چیزی عوض نشد (dry-run). برای اعمال: --apply")
            return

        changed = 0
        with transaction.atomic():
            for u in lab_hits:
                old = u.lab_name
                new = self._unique_lab(u.id)
                u.lab_name = new
                u.save(update_fields=["lab_name"])
                self.stdout.write(f"  LAB {u.id}: {old!r} → {new!r}")
                changed += 1
            for c in nick_hits:
                old = c.custom_name
                new = "" if clear_nicks else random_creature_nick()
                c.custom_name = new
                c.save(update_fields=["custom_name"])
                self.stdout.write(f"  NICK {c.id}: {old!r} → {new!r}")
                changed += 1
            for a in ally_hits:
                old = a.name
                new = self._unique_alliance(a.id)
                a.name = new
                a.save(update_fields=["name"])
                self.stdout.write(f"  ALLY {a.id}: {old!r} → {new!r}")
                changed += 1
        self.stdout.write(f"\nاعمال شد: {changed}")

    def _unique_lab(self, user_id: int) -> str:
        for _ in range(40):
            name = random_lab_name()[:32]
            if contains_profanity(name):
                continue
            if not lab_name_taken(name, exclude_user_id=user_id):
                return name
        return f"آزمایشگاه {user_id}"[:32]

    def _unique_alliance(self, alliance_id: int) -> str:
        for _ in range(40):
            name = random_alliance_name()[:32]
            if contains_profanity(name):
                continue
            if not Alliance.objects.filter(name__iexact=name).exclude(id=alliance_id).exists():
                return name
        return f"اتحاد {alliance_id}"[:32]

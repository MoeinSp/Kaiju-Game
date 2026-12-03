import json

from django.core.management.base import BaseCommand

from game.backup import create_backup


class Command(BaseCommand):
    help = "Write a database backup (game/backup.py) and print its name and path as JSON."

    def add_arguments(self, parser):
        parser.add_argument("label", nargs="?", default="manual")

    def handle(self, *args, **options):
        meta = create_backup(options["label"])
        self.stdout.write(json.dumps({"name": meta["name"], "path": str(meta["path"])}))

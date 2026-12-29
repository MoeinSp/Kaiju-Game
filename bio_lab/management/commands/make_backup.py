import json
import os

from django.core.management.base import BaseCommand

from game.backup import create_backup


class Command(BaseCommand):
    help = "Write a database backup (game/backup.py) and print its name and path as JSON."

    def add_arguments(self, parser):
        parser.add_argument("label", nargs="?", default="manual")

    def handle(self, *args, **options):
        if hasattr(os, "nice"):
            os.nice(10)   # the bot runs this beside itself: players come first
        meta = create_backup(options["label"])
        self.stdout.write(json.dumps({"name": meta["name"], "path": str(meta["path"])}))

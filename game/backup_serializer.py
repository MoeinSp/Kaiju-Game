"""Django's JSON dump format, written one whole object at a time.

The stock serializer uses `json.dump`, which writes every key and comma separately through a
slow pure-Python encoder. `json.dumps` gives the same text from the C encoder, so a backup
takes far less CPU from the game. Registered by game/backup.py; read back as normal JSON."""

import json

from django.core.serializers.json import Deserializer, Serializer as JsonSerializer  # noqa: F401


class Serializer(JsonSerializer):
    def end_object(self, obj):
        if not self.first:
            self.stream.write(", ")
        self.stream.write(json.dumps(self.get_dump_object(obj), **self.json_kwargs))
        self._current = None

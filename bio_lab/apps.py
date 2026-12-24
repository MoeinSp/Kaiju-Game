from django.apps import AppConfig


class BioLabConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "bio_lab"

    def ready(self):
        strict_sqlite_locks()


def strict_sqlite_locks() -> None:
    """SQLite (local runs and tests) silently ignores select_for_update; PostgreSQL refuses it outside a
    transaction. On 2026-12-24 a displaced @transaction.atomic broke every tower fight on the server while all
    local checks were green — so SQLite refuses it too. PostgreSQL is not touched."""
    from django.db import connections

    for conn in connections.all():
        if conn.vendor == "sqlite":
            for name in ("", "_of", "_nowait", "_skip_locked"):
                setattr(conn.features.__class__, "has_select_for_update" + name, True)
            conn.ops.__class__.for_update_sql = lambda self, *a, **k: ""

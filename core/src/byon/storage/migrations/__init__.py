"""Alembic migrations for the platform metadata database (byon_platform).

Migrations run as ``byon_migrator`` in a one-shot container before the API starts.
The API runs as ``byon_app`` and cannot change the schema.
"""

HEAD_REVISION = "0004"

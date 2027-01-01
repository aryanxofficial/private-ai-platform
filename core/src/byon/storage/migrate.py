"""Run platform migrations: ``python -m byon.storage.migrate`` (as byon_migrator)."""

from __future__ import annotations

import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from byon.config.settings import Settings
from byon.storage.db import url


def upgrade(settings: Settings, revision: str = "head") -> None:
    engine = create_engine(
        url(
            settings,
            settings.migrator_db_user,
            settings.migrator_db_password,
            driver="postgresql+psycopg",
        )
    )
    cfg = Config()
    cfg.set_main_option("script_location", "byon.storage:migrations")
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, revision)
    engine.dispose()


def main() -> int:
    settings = Settings()
    if settings.migrator_db_password is None:
        print("BYON_MIGRATOR_DB_PASSWORD_FILE is not set", file=sys.stderr)
        return 2
    upgrade(settings)
    print("platform database is at head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

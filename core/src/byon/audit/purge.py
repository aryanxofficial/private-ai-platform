"""``python -m byon.audit.purge [--once]``: delete expired audit payloads (§6.10).

Runs as ``byon_audit_purge``, which can only find expired rows and delete them: it
cannot read payload content and has no access to the chained ``audit_event`` table, so
purging can never break the chain. Logs how many rows were removed.
"""

from __future__ import annotations

import sys
import time

import structlog
from sqlalchemy import create_engine, text

from byon.config.settings import Settings
from byon.storage.db import url

log = structlog.get_logger("byon.audit.purge")
PURGE = text("DELETE FROM audit_payload WHERE expires_at < now()")


def purge_once(settings: Settings) -> int:
    engine = create_engine(
        url(
            settings,
            settings.purge_db_user,
            settings.purge_db_password,
            driver="postgresql+psycopg",
        )
    )
    try:
        with engine.begin() as conn:
            return int(conn.execute(PURGE).rowcount or 0)
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    settings = Settings()
    if settings.purge_db_password is None:
        print("BYON_PURGE_DB_PASSWORD_FILE is not set", file=sys.stderr)
        return 2
    while True:
        try:
            removed = purge_once(settings)
            log.info("audit.payloads_purged", removed=removed)
            print(f"purged {removed} expired payload(s)", flush=True)
        except Exception as exc:
            log.warning("audit.purge_failed", error=type(exc).__name__)
            if "--once" in args:
                return 1
        if "--once" in args:
            return 0
        time.sleep(settings.purge_interval_s)


if __name__ == "__main__":
    raise SystemExit(main())

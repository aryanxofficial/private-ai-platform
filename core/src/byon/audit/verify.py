"""``python -m byon.audit.verify``: recompute the audit chain and check it against the
signed checkpoints (architecture §6.10). Exit 0 if intact, 1 if not, 2 if misconfigured.

Runs with the API's own read access; it changes nothing.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator, Mapping
from typing import Any

from sqlalchemy import create_engine, text

from byon.audit.chain import Checkpoint, CheckpointStore, VerifyReport, verify
from byon.config.settings import Settings
from byon.storage.db import url

# Only the audit table or a copy of it (used by the tamper tests) can be named.
TABLE_RE = re.compile(r"^audit_event(_[a-z0-9_]{1,40})?$")
COLUMNS = (
    "id, ts, request_id, conversation_id, user_id, event_type, resource, decision,"
    " reason, details, content_hmac, prev_hash, hash"
)


def _rows(settings: Settings, table: str) -> Iterator[Mapping[str, Any]]:
    if not TABLE_RE.match(table):
        raise ValueError("not an audit table name")
    select = text(f"SELECT {COLUMNS} FROM {table} ORDER BY id")  # noqa: S608 - name checked
    engine = create_engine(
        url(
            settings,
            settings.platform_db_user,
            settings.platform_db_password,
            driver="postgresql+psycopg",
        )
    )
    try:
        with engine.connect() as conn:
            result = conn.execution_options(stream_results=True, yield_per=1000).execute(select)
            for row in result:
                yield dict(row._mapping)
    finally:
        engine.dispose()


def run(settings: Settings, table: str = "audit_event") -> tuple[VerifyReport, list[str]]:
    notes: list[str] = []
    checkpoints: list[Checkpoint] = []
    if settings.audit_checkpoint_path and settings.audit_checkpoint_key:
        store = CheckpointStore(
            settings.audit_checkpoint_path,
            settings.audit_checkpoint_key.get_secret_value().encode(),
        )
        checkpoints, problems = store.read()
        notes.extend(problems)
    else:
        notes.append("no checkpoint store configured: tail truncation cannot be detected")
    report = verify(_rows(settings, table), checkpoints)
    if report.problems is not None:
        # Unreadable or forged checkpoint lines are integrity problems too.
        report.problems.extend(p for p in notes if p.startswith("checkpoint line"))
    return report, notes


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    table = args[1] if len(args) == 2 and args[0] == "--table" else "audit_event"
    if args and table == "audit_event":
        print("usage: python -m byon.audit.verify [--table audit_event_<copy>]", file=sys.stderr)
        return 2
    if not TABLE_RE.match(table):
        print("not an audit table name", file=sys.stderr)
        return 2
    settings = Settings()
    if settings.platform_db_password is None:
        print("BYON_PLATFORM_DB_PASSWORD_FILE is not set", file=sys.stderr)
        return 2
    report, notes = run(settings, table)
    print(
        f"audit chain: {report.rows} events, head {report.head_id}, "
        f"{report.checkpoints} checkpoints checked"
    )
    for note in notes:
        if not note.startswith("checkpoint line"):
            print(f"note: {note}")
    if report.ok:
        print(
            "OK: chain intact and consistent with every checkpoint (tamper-evident, not immutable)"
        )
        return 0
    for problem in report.problems or []:
        print(f"FAIL: {problem}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

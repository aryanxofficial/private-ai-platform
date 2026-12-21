"""M5 acceptance: the audit log is tamper-EVIDENT (architecture §6.10).

The live chain verifies against the signed checkpoints. Tampering is shown on a copy of
the table, made and altered by the database superuser (the only one who can), so the
dev database's own chain is never touched: a modified row, a deleted interior row and
tail truncation back to the last checkpoint are all reported.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from tests.integration.conftest import compose_exec

pytestmark = pytest.mark.integration

SUPER = ("postgres", "postgres_superuser_password", "byon_platform")
COPY = "audit_event_tamper_test"
CHECKPOINTS = "/var/lib/byon/audit-checkpoints/checkpoints.jsonl"


def verify(table: str | None = None) -> Any:
    extra = ["--table", table] if table else []
    return compose_exec("api", "python", "-m", "byon.audit.verify", *extra)


def checkpointed_id() -> int:
    """Waits for at least one checkpoint and returns the last one's event id."""
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        out = compose_exec("api", "sh", "-c", f"tail -n 1 {CHECKPOINTS} 2>/dev/null")
        if out.stdout.strip():
            return int(json.loads(out.stdout)["event_id"])
        time.sleep(2)
    raise AssertionError("no audit checkpoint was written")


def run_sql(psql: Callable[..., Any], sql: str) -> str:
    out = psql(*SUPER, sql)
    assert out.returncode == 0, out.stderr
    return str(out.stdout.strip())


WRITE_EVENTS = """
import asyncio
from byon.audit.events import AuditEvent
from byon.audit.writer import AuditWriter
from byon.config.settings import Settings
from byon.storage.db import platform_engine

async def main():
    s = Settings()
    engine = platform_engine(s)
    writer = AuditWriter(engine, s.audit_hmac_key.get_secret_value().encode())
    await writer.record(*[AuditEvent("test.chain", resource="test", details={"n": i})
                          for i in range(6)])
    await engine.dispose()

asyncio.run(main())
"""


@pytest.fixture
def copy(psql: Callable[..., Any]) -> Iterator[int]:
    """A copy of the chain up to a checkpointed event, readable by the app role. Writes a
    few events through the real writer first, so the copy has rows to tamper with."""
    out = compose_exec("api", "python", "-c", WRITE_EVENTS)
    assert out.returncode == 0, out.stderr
    head = int(run_sql(psql, "SELECT max(id) FROM audit_event"))
    deadline = time.monotonic() + 45
    while (last := checkpointed_id()) < head and time.monotonic() < deadline:
        time.sleep(2)
    assert last >= head, "checkpoint did not catch up"
    run_sql(
        psql,
        f"DROP TABLE IF EXISTS {COPY}; "
        f"CREATE TABLE {COPY} AS SELECT * FROM audit_event WHERE id <= {last}; "
        f"GRANT SELECT ON {COPY} TO byon_app;",
    )
    yield last
    run_sql(psql, f"DROP TABLE IF EXISTS {COPY}")


def test_live_chain_verifies_against_signed_checkpoints() -> None:
    checkpointed_id()
    out = verify()
    assert out.returncode == 0, out.stdout + out.stderr
    assert "OK: chain intact" in out.stdout
    assert "0 checkpoints" not in out.stdout


def test_unaltered_copy_verifies(copy: int) -> None:
    out = verify(COPY)
    assert out.returncode == 0, out.stdout


def test_modified_row_is_detected(psql: Any, copy: int) -> None:
    target = run_sql(psql, f"SELECT id FROM {COPY} ORDER BY id OFFSET 1 LIMIT 1")
    run_sql(psql, f"UPDATE {COPY} SET reason = 'edited' WHERE id = {target}")
    out = verify(COPY)
    assert out.returncode == 1
    assert f"event {target}: content does not match its hash" in out.stdout


def test_deleted_interior_row_is_detected(psql: Any, copy: int) -> None:
    target = run_sql(psql, f"SELECT id FROM {COPY} ORDER BY id OFFSET 2 LIMIT 1")
    run_sql(psql, f"DELETE FROM {COPY} WHERE id = {target}")
    out = verify(COPY)
    assert out.returncode == 1
    assert "chain broken" in out.stdout


def test_tail_truncation_back_to_a_checkpoint_is_detected(psql: Any, copy: int) -> None:
    run_sql(psql, f"DELETE FROM {COPY} WHERE id >= {copy}")
    out = verify(COPY)
    assert out.returncode == 1
    assert "tail truncated" in out.stdout


def test_verifier_only_reads_audit_tables() -> None:
    out = verify("app_user")
    assert out.returncode == 2

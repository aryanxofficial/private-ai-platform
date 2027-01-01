"""M5 acceptance: opt-in payload retention (architecture §6.10).

Retention is off in the dev deployment, so the write path is exercised with the real
writer configured for retention, inside the API container. Payloads live outside the
chain: purging them leaves the chain verifiable. The purge role can do nothing else.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from tests.integration.conftest import COMPOSE, ROOT, compose_exec

pytestmark = pytest.mark.integration

SUPER = ("postgres", "postgres_superuser_password", "byon_platform")
APP = ("byon_app", "byon_app_db_password", "byon_platform")
PURGE = ("byon_audit_purge", "byon_audit_purge_db_password", "byon_platform")
CANARY = "CANARY-PAYLOAD-5531 full prompt text"

WRITE_WITH_RETENTION = f"""
import asyncio
from datetime import timedelta
from byon.audit.events import AuditEvent
from byon.audit.writer import AuditWriter
from byon.config.settings import Settings
from byon.storage.db import platform_engine

async def main():
    s = Settings()
    engine = platform_engine(s)
    writer = AuditWriter(engine, s.audit_hmac_key.get_secret_value().encode(), timedelta(days=1))
    await writer.record(AuditEvent("test.retained", resource="test", content={CANARY!r}))
    await engine.dispose()

asyncio.run(main())
"""


def sql(psql: Callable[..., Any], target: tuple[str, str, str], query: str) -> str:
    out = psql(*target, query)
    assert out.returncode == 0, out.stderr
    return str(out.stdout.strip())


def test_retained_payload_is_stored_apart_from_the_chain_and_purged(psql: Any) -> None:
    out = compose_exec("api", "python", "-c", WRITE_WITH_RETENTION)
    assert out.returncode == 0, out.stderr
    event_id = sql(psql, APP, "SELECT max(id) FROM audit_event WHERE event_type = 'test.retained'")
    assert (
        sql(psql, APP, f"SELECT content FROM audit_payload WHERE event_id = {event_id}") == CANARY
    )
    # The chained row holds only the keyed hash.
    row = sql(psql, APP, f"SELECT row_to_json(e)::text FROM audit_event e WHERE id = {event_id}")
    assert "CANARY" not in row
    assert '"content_hmac":"' in row

    # Expire it (only the superuser can change rows), then run the purge job.
    sql(
        psql,
        SUPER,
        f"UPDATE audit_payload SET expires_at = now() - interval '1 day' "
        f"WHERE event_id = {event_id}",
    )
    purge = subprocess.run(  # noqa: S603 - fixed argv
        [
            *COMPOSE,
            "run",
            "--rm",
            "-T",
            "audit-purge",
            "python",
            "-m",
            "byon.audit.purge",
            "--once",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert purge.returncode == 0, purge.stderr
    assert sql(psql, APP, f"SELECT count(*) FROM audit_payload WHERE event_id = {event_id}") == "0"
    # The event itself remains and the chain still verifies.
    assert sql(psql, APP, f"SELECT count(*) FROM audit_event WHERE id = {event_id}") == "1"
    verify = compose_exec("api", "python", "-m", "byon.audit.verify")
    assert verify.returncode == 0, verify.stdout


@pytest.mark.parametrize(
    "query",
    [
        "SELECT content FROM audit_payload",
        "SELECT * FROM audit_event",
        "DELETE FROM audit_event",
        "UPDATE audit_payload SET expires_at = now()",
        "SELECT * FROM app_user",
    ],
)
def test_purge_role_can_only_delete_expired_payloads(psql: Any, query: str) -> None:
    assert psql(*PURGE, query).returncode != 0


def test_app_role_cannot_change_or_delete_payloads(psql: Any) -> None:
    assert psql(*APP, "DELETE FROM audit_payload").returncode != 0
    assert psql(*APP, "UPDATE audit_payload SET content = 'x'").returncode != 0


def test_retention_state_is_audited_at_startup(psql: Any, http: httpx.Client) -> None:
    details = sql(
        psql,
        APP,
        "SELECT details::text FROM audit_event "
        "WHERE event_type = 'config.payload_retention_changed' ORDER BY id DESC LIMIT 1",
    )
    assert '"enabled": false' in details

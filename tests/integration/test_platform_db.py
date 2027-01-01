"""M1 platform database acceptance: migrations, least privilege, redacted audit."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration

APP = ("byon_app", "byon_app_db_password", "byon_platform")
MIGRATOR = ("byon_migrator", "byon_migrator_db_password", "byon_platform")


def auth(token_for: Callable[..., dict[str, Any]], user: str = "sales.d03") -> dict[str, str]:
    return {"Authorization": f"Bearer {token_for(user)['access_token']}"}


def test_schema_at_head_and_readiness_checks_it(
    psql: Callable[..., Any], http: httpx.Client
) -> None:
    out = psql(*APP, "SELECT version_num FROM alembic_version")
    from byon.storage.migrations import HEAD_REVISION

    assert out.stdout.strip() == HEAD_REVISION
    assert http.get("/api/readyz").json()["checks"]["platform_db"]["status"] == "ok"


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_event SET reason = 'x'",
        "DELETE FROM audit_event",
        "TRUNCATE audit_event",
        "UPDATE alembic_version SET version_num = '9999'",
        "CREATE TABLE evil (id int)",
        "DROP TABLE conversation",
    ],
)
def test_app_role_cannot_alter_audit_or_schema(psql: Callable[..., Any], sql: str) -> None:
    out = psql(*APP, sql)
    assert out.returncode != 0
    assert "permission denied" in out.stderr or "must be owner" in out.stderr, out.stderr


def test_even_the_owner_hits_the_append_only_trigger(psql: Callable[..., Any]) -> None:
    # Row-level triggers only fire on existing rows; startup always writes some. (No test
    # inserts rows directly: a row outside the writer would break the audit chain.)
    assert int(psql(*MIGRATOR, "SELECT count(*) FROM audit_event").stdout.strip()) > 0
    for sql in (
        "UPDATE audit_event SET reason = 'x'",
        "DELETE FROM audit_event",
        "TRUNCATE audit_event",
        "TRUNCATE audit_event, audit_payload",
    ):
        out = psql(*MIGRATOR, sql)
        assert out.returncode != 0, sql
        # A plain TRUNCATE is now stopped even earlier, by audit_payload's foreign key.
        assert "append-only" in out.stderr or "foreign key" in out.stderr, out.stderr


def test_session_start_audited_and_user_minimised(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], psql: Callable[..., Any]
) -> None:
    resp = http.post("/api/v1/sessions", headers=auth(token_for))
    assert resp.status_code == 201
    user_id = resp.json()["user_id"]
    row = psql(
        *APP,
        f"SELECT event_type, decision, details::text FROM audit_event WHERE user_id = '{user_id}' "
        "AND event_type = 'session.started' ORDER BY id DESC LIMIT 1",
    ).stdout.strip()
    event_type, decision, details = row.split("|", 2)
    assert (event_type, decision) == ("session.started", "allow")
    assert json.loads(details)["roles"] == ["sales_consultant"]
    columns = psql(
        *APP,
        "SELECT string_agg(column_name, ',' ORDER BY column_name) FROM information_schema.columns "
        "WHERE table_name = 'app_user'",
    ).stdout.strip()
    assert columns == "first_seen_at,id,idp_subject,last_seen_at,username"  # no e-mail, no name


def test_conversation_belongs_to_its_creator(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> None:
    created = http.post("/api/v1/conversations", headers=auth(token_for, "sales.d03"))
    assert created.status_code == 201
    cid = created.json()["id"]
    assert (
        http.get(f"/api/v1/conversations/{cid}", headers=auth(token_for, "sales.d03")).status_code
        == 200
    )
    assert (
        http.get(f"/api/v1/conversations/{cid}", headers=auth(token_for, "sales.d01")).status_code
        == 404
    )


def test_roles_synced_from_deployment(psql: Callable[..., Any]) -> None:
    out = psql(*APP, "SELECT string_agg(name, ',' ORDER BY name) FROM role")
    assert out.stdout.strip() == (
        "dealership_manager,platform_admin,regional_ops_analyst,sales_consultant,service_advisor"
    )

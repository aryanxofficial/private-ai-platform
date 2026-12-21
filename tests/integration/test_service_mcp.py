"""M4 acceptance: Service Management through MCP (ADR 0019).

The service tools go through the same gate as SQL tools (permission, platform-bound
dealership scope, audit), plus a CRM precondition for customer history. The platform can
reach only the MCP server, with its token; the Service API is not on its network.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from tests.integration.conftest import compose_exec
from tests.integration.test_chat import chat

pytestmark = pytest.mark.integration

SERVICE = ("autosphere_service_app", "autosphere_service_db_password", "autosphere_service")
BIZ = ("byon_biz_ro", "byon_biz_ro_db_password", "autosphere_biz")
SHOWCASE = "C1024"  # home dealership D03; all its visits are at D03
OPEN = "('pending','scheduled','in_progress','awaiting_parts')"


@pytest.fixture(scope="module")
def call(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> Callable[..., httpx.Response]:
    tokens: dict[str, str] = {}

    def invoke(user: str, tool: str, args: dict[str, Any]) -> httpx.Response:
        if user not in tokens:
            tokens[user] = token_for(user)["access_token"]
        return http.post(
            f"/api/v1/tools/{tool}/invoke",
            json=args,
            headers={"Authorization": f"Bearer {tokens[user]}"},
        )

    return invoke


def oracle(psql: Callable[..., Any], target: tuple[str, str, str], sql: str) -> str:
    out = psql(*target, sql)
    assert out.returncode == 0, out.stderr
    return str(out.stdout.strip())


def test_tools_are_listed_for_service_roles(http: httpx.Client, token_for: Any) -> None:
    def names(user: str) -> set[str]:
        token = token_for(user)["access_token"]
        resp = http.get("/api/v1/tools", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.text
        return {t["name"] for t in resp.json()}

    service_tools = {
        "service.get_history",
        "service.list_open_appointments",
        "service.backlog_by_dealership",
    }
    # Visible only once the pins verified against the live server.
    assert service_tools <= names("service.d03")
    assert not service_tools & names("sales.d03")


@pytest.mark.parametrize("user", ["service.d03", "manager.d03", "analyst"])
def test_history_matches_the_service_database(call: Any, psql: Any, user: str) -> None:
    expected = int(
        oracle(
            psql,
            SERVICE,
            f"SELECT count(*) FROM service.appointment WHERE customer_id = '{SHOWCASE}'",
        )
    )
    body = call(user, "service.get_history", {"customer_id": SHOWCASE}).json()
    assert body["row_count"] == expected
    assert expected >= 8


def test_history_needs_the_customer_in_crm_scope(call: Any, psql: Any) -> None:
    d01_customer = oracle(
        psql,
        BIZ,
        "SELECT p.customer_id FROM crm.v_customer_profile p "
        "WHERE p.home_dealership_id = 'D01' ORDER BY 1 LIMIT 1",
    )
    resp = call("service.d03", "service.get_history", {"customer_id": d01_customer})
    assert resp.status_code == 200
    assert resp.json()["row_count"] == 0  # same as a customer that doesn't exist
    missing = call("service.d03", "service.get_history", {"customer_id": "C9999"}).json()
    assert missing["row_count"] == 0


def test_roles_without_service_read_are_denied(call: Any) -> None:
    assert call("sales.d03", "service.get_history", {"customer_id": SHOWCASE}).status_code == 403
    assert call("admin", "service.backlog_by_dealership", {}).status_code == 403


def test_open_appointments_are_scoped_to_own_dealership(call: Any, psql: Any) -> None:
    expected = int(
        oracle(
            psql,
            SERVICE,
            "SELECT count(*) FROM service.appointment "
            f"WHERE dealership_id = 'D03' AND status IN {OPEN}",
        )
    )
    name = oracle(psql, SERVICE, "SELECT name FROM service.dealership WHERE dealership_id = 'D03'")
    body = call("service.d03", "service.list_open_appointments", {}).json()
    assert body["row_count"] == min(expected, 50)
    col = body["columns"].index("dealership_name")
    assert {r[col] for r in body["rows"]} == {name}

    waiting = call(
        "service.d03", "service.list_open_appointments", {"status": "awaiting_parts"}
    ).json()
    status = waiting["columns"].index("status")
    assert waiting["rows"]
    assert {r[status] for r in waiting["rows"]} == {"awaiting_parts"}


def test_backlog_scoped_vs_regional(call: Any, psql: Any) -> None:
    assert call("service.d03", "service.backlog_by_dealership", {}).json()["row_count"] == 1
    regional = call("analyst", "service.backlog_by_dealership", {}).json()
    dealerships = int(oracle(psql, SERVICE, "SELECT count(*) FROM service.dealership"))
    total = int(
        oracle(psql, SERVICE, f"SELECT count(*) FROM service.appointment WHERE status IN {OPEN}")
    )
    assert regional["row_count"] == dealerships
    col = regional["columns"].index("open_total")
    assert sum(r[col] for r in regional["rows"]) == total


def test_model_cannot_set_scope_arguments(call: Any) -> None:
    resp = call("service.d03", "service.backlog_by_dealership", {"scope_all": True})
    assert resp.status_code == 422


NETWORK_PROBE = """
import urllib.request, urllib.error, sys
url, token = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
body = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
req = urllib.request.Request(url, method="POST", data=body,
    headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             **({"Authorization": "Bearer " + token} if token else {})})
try:
    print(urllib.request.urlopen(req, timeout=5).status)
except urllib.error.HTTPError as e:
    print(e.code)
except OSError as e:
    print("unreachable")
"""


def test_platform_cannot_reach_the_service_api_directly() -> None:
    out = compose_exec("api", "python", "-c", NETWORK_PROBE, "http://service-api:8100/v1/backlog")
    assert out.stdout.strip() == "unreachable", out.stdout + out.stderr


def test_mcp_server_requires_the_platform_token() -> None:
    out = compose_exec("api", "python", "-c", NETWORK_PROBE, "http://mcp-service:8200/mcp")
    assert out.stdout.strip() == "401", out.stdout + out.stderr
    wrong = compose_exec(
        "api", "python", "-c", NETWORK_PROBE, "http://mcp-service:8200/mcp", "x" * 40
    )
    assert wrong.stdout.strip() == "401", wrong.stdout + wrong.stderr


def test_service_api_rejects_requests_without_its_token() -> None:
    out = compose_exec(
        "mcp-service",
        "python",
        "-c",
        "import urllib.request,urllib.error\n"
        "url = 'http://service-api:8100/v1/backlog?scope_all=true'\n"
        "try:\n"
        "    print(urllib.request.urlopen(url, timeout=5).status)\n"
        "except urllib.error.HTTPError as e:\n"
        "    print(e.code)",
    )
    assert out.stdout.strip() == "401", out.stdout + out.stderr


def test_service_calls_are_audited_without_content(call: Any, psql: Any) -> None:
    call("service.d03", "service.get_history", {"customer_id": SHOWCASE})
    rows = oracle(
        psql,
        ("byon_app", "byon_app_db_password", "byon_platform"),
        "SELECT event_type || '|' || coalesce(reason,'') || '|' || details::text FROM audit_event "
        "WHERE resource = 'tool:service.get_history' ORDER BY id DESC LIMIT 5",
    )
    assert "tool.executed|ok" in rows
    assert "dealership_id=D03" in rows
    assert SHOWCASE not in rows  # customer_id is free text: named, hashed, not stored


def test_service_history_question_end_to_end(
    http: httpx.Client, token_for: Any, psql: Any, ollama: Any
) -> None:
    """Planner -> MCP tool via the gate -> deterministic answer (D18), over the real stack."""
    events = chat(
        http, token_for("service.d03")["access_token"], f"Show the service history for {SHOWCASE}"
    )
    tables = [e for e in events if e["type"] == "table"]
    assert [t["tool"] for t in tables] == ["service.get_history"], events
    expected = int(
        oracle(
            psql,
            SERVICE,
            f"SELECT count(*) FROM service.appointment WHERE customer_id = '{SHOWCASE}'",
        )
    )
    assert len(tables[0]["rows"]) == expected
    answer = "".join(e["text"] for e in events if e["type"] == "token")
    assert answer.startswith(f"{expected} service visits match")

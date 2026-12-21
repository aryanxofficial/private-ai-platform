"""Simulated Service API and MCP server: auth, fail-closed scope, exact tool surface."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from starlette.testclient import TestClient

from autosphere.services import mcp_server, service_api

TOKEN = "t" * 32


@pytest.fixture
def secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SERVICE_API_TOKEN", "MCP_TOKEN"):
        path = tmp_path / name
        path.write_text(TOKEN + "\n")
        monkeypatch.setenv(f"{name}_FILE", str(path))


class FakeAPI:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((path, params))
        return {"columns": ["appointment_id"], "rows": [["A1"]]}


def test_service_api_requires_token(secrets: None) -> None:
    client = TestClient(service_api.create_app())
    assert client.get("/v1/backlog", params={"scope_all": "true"}).status_code == 401
    bad = {"Authorization": "Bearer " + "x" * 32}
    assert client.get("/v1/backlog", params={"scope_all": "true"}, headers=bad).status_code == 401
    assert client.get("/healthz").status_code == 200


def test_service_api_fails_closed_without_scope(secrets: None) -> None:
    client = TestClient(service_api.create_app())
    auth = {"Authorization": f"Bearer {TOKEN}"}
    assert client.get("/v1/backlog", headers=auth).status_code == 400
    assert client.get("/v1/appointments/open", headers=auth).status_code == 400
    assert client.get("/v1/customers/C1024/appointments", headers=auth).status_code == 400
    # Arguments are validated before any query runs.
    assert (
        client.get("/v1/backlog", params={"scope_value": "x; drop"}, headers=auth).status_code
        == 422
    )
    assert (
        client.get(
            "/v1/customers/1;--/appointments", params={"scope_all": "true"}, headers=auth
        ).status_code
        == 422
    )


def test_mcp_server_exposes_exactly_three_read_tools() -> None:
    asyncio.run(_exercise_mcp_server())


async def _exercise_mcp_server() -> None:
    api = FakeAPI()
    server = mcp_server.build_server(api)  # type: ignore[arg-type]
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == {"get_service_history", "list_open_appointments", "service_backlog"}
        assert (await client.list_resources()).resources == []
        assert (await client.list_prompts()).prompts == []
        result = await client.call_tool(
            "get_service_history", {"customer_id": "C1024", "scope_value": "D03"}
        )
    assert not result.is_error
    assert json.loads(result.content[0].text) == {"columns": ["appointment_id"], "rows": [["A1"]]}  # type: ignore[union-attr]
    assert api.calls == [
        ("/v1/customers/C1024/appointments", {"scope_all": False, "scope_value": "D03"})
    ]


def test_mcp_endpoint_requires_platform_token(secrets: None) -> None:
    app = mcp_server.create_app()
    client = TestClient(app, base_url="http://mcp-service:8200")
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert client.post("/mcp", json=body).status_code == 401
    assert (
        client.post("/mcp", json=body, headers={"Authorization": "Bearer nope"}).status_code == 401
    )
    assert client.get("/healthz").status_code == 200

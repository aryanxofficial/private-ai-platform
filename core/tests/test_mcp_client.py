"""MCP executor: allowlist, schema pins, argument compatibility, result validation, and
the precondition and availability rules of the tool gate."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from byon.config.deployment import DeploymentConfig, DeploymentConfigError, load_deployment
from byon.domain.principal import Principal
from byon.integrations.mcp_client import McpExecutor, schema_pin
from byon.tools.registry import ToolRegistry
from byon.tools.service import ToolContext, ToolDeniedError, ToolFailedError, ToolService
from byon.tools.sql_executor import QueryResult, ToolExecutionError

FIXTURE = Path(__file__).parent / "fixtures" / "deployment"


def make_server(variant: str = "ok", reply: Any = None) -> tuple[MCPServer, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []
    server = MCPServer("fixture")
    payload = (
        reply
        if reply is not None
        else {"columns": ["ticket_id", "state"], "rows": [["T1", "open"]]}
    )

    if variant == "extra_required":

        @server.tool()
        def list_tickets(
            state: str, region: str, scope_all: bool = False, scope_value: str | None = None
        ) -> Any:
            return payload

    elif variant == "changed":

        @server.tool()
        def list_tickets(  # type: ignore[no-redef]
            state: str | None = None,
            limit: int = 5,
            scope_all: bool = False,
            scope_value: str | None = None,
        ) -> Any:
            return payload

    elif variant != "missing":

        @server.tool()
        def list_tickets(  # type: ignore[no-redef]
            state: str | None = None, scope_all: bool = False, scope_value: str | None = None
        ) -> Any:
            calls.append({"state": state, "scope_all": scope_all, "scope_value": scope_value})
            if payload == "error":
                raise ValueError("internal detail that must not leak")
            return payload

    @server.tool()
    def unapproved_delete(ticket_id: str) -> str:
        return "deleted"

    return server, calls


def live_pin() -> str:
    server, _ = make_server()

    async def go() -> str:
        async with Client(server) as client:
            tool = next(t for t in (await client.list_tools()).tools if t.name == "list_tickets")
            return schema_pin(tool.name, dict(tool.input_schema))

    return asyncio.run(go())


def deployment(pin: str | None = None, **tool_overrides: Any) -> DeploymentConfig:
    base = load_deployment(FIXTURE).model_dump()
    base["mcp_servers"] = {
        "helpdesk": {
            "url": "http://helpdesk:9000/mcp",
            "token_secret": "helpdesk_token",
            "tools": {"list_tickets": pin or live_pin()},
        }
    }
    base["tools"]["tickets.open"] = {
        "name": "tickets.open",
        "description": "List open tickets for the caller's region.",
        "source": "mcp",
        "server": "helpdesk",
        "remote_tool": "list_tickets",
        "required_permission": "orders:read",
        "params": {"state": {"type": "string", "enum": ["open", "closed"], "label": "State"}},
        "row_scope": {"attribute": "branch_id"},
        "max_rows": 2,
        "columns": {"ticket_id": {"label": "Ticket"}, "state": {"label": "State"}},
        **tool_overrides,
    }
    return DeploymentConfig.model_validate(base)


def executor(server: MCPServer, config: DeploymentConfig) -> McpExecutor:
    @asynccontextmanager
    async def connect(name: str) -> AsyncIterator[Client]:
        async with Client(server) as client:
            yield client

    return McpExecutor(config.mcp_servers, config.tools.values(), Path("/nonexistent"), connect)


def run(ex: McpExecutor, config: DeploymentConfig, values: dict[str, Any]) -> QueryResult:
    return asyncio.run(ex.run(config.tools["tickets.open"], values))


def test_pinned_tool_runs_and_forwards_scope() -> None:
    config = deployment()
    server, calls = make_server()
    ex = executor(server, config)
    result = run(ex, config, {"state": "open", "scope_all": False, "scope_value": "B01"})
    assert result.columns == ["ticket_id", "state"]
    assert result.rows == [["T1", "open"]]
    assert calls == [{"state": "open", "scope_all": False, "scope_value": "B01"}]
    assert ex.available(config.tools["tickets.open"])


@pytest.mark.parametrize(
    ("variant", "reason"),
    [
        ("changed", "integration_pin_mismatch"),
        ("missing", "integration_tool_missing"),
    ],
)
def test_changed_or_missing_tool_is_disabled(variant: str, reason: str) -> None:
    config = deployment()
    server, _ = make_server(variant)
    ex = executor(server, config)
    with pytest.raises(ToolExecutionError) as err:
        run(ex, config, {"scope_all": True})
    assert err.value.reason == reason
    assert not ex.available(config.tools["tickets.open"])
    assert asyncio.run(ex.verify()) == {"tickets.open": reason}


def test_schema_that_requires_more_than_we_send_is_incompatible() -> None:
    server, _ = make_server("extra_required")

    async def pin() -> str:
        async with Client(server) as client:
            tool = next(t for t in (await client.list_tools()).tools if t.name == "list_tickets")
            return schema_pin(tool.name, dict(tool.input_schema))

    config = deployment(asyncio.run(pin()))
    with pytest.raises(ToolExecutionError) as err:
        run(executor(server, config), config, {"scope_all": True})
    assert err.value.reason == "integration_schema_incompatible"


@pytest.mark.parametrize(
    "reply",
    [
        {"columns": ["ticket_id", "password"], "rows": [["T1", "x"]]},  # undeclared column
        {"columns": ["ticket_id"], "rows": [[{"nested": 1}]]},  # non-scalar cell
        {"columns": ["ticket_id"], "rows": [["T1", "extra"]]},  # ragged row
        {"columns": ["ticket_id"], "rows": [["x" * 5000]]},  # oversized cell
        {"rows": []},  # wrong shape
        "error",  # tool raised: no detail forwarded
    ],
)
def test_bad_results_are_rejected(reply: Any) -> None:
    config = deployment()
    server, _ = make_server(reply=reply)
    with pytest.raises(ToolExecutionError) as err:
        run(executor(server, config), config, {"scope_all": True})
    assert err.value.reason in {"integration_bad_result", "integration_error"}
    assert "internal detail" not in str(err.value)


def test_rows_beyond_max_rows_are_truncated() -> None:
    config = deployment()
    rows = [[f"T{i}", "open"] for i in range(5)]
    server, _ = make_server(reply={"columns": ["ticket_id", "state"], "rows": rows})
    result = run(executor(server, config), config, {"scope_all": True})
    assert len(result.rows) == 2
    assert result.truncated


def test_unreachable_server_fails_closed() -> None:
    config = deployment()

    @asynccontextmanager
    async def refuse(name: str) -> AsyncIterator[Client]:
        raise OSError("connection refused")
        yield  # pragma: no cover

    ex = McpExecutor(config.mcp_servers, config.tools.values(), Path("/x"), refuse)
    assert asyncio.run(ex.verify()) == {"tickets.open": "integration_unavailable"}
    with pytest.raises(ToolExecutionError) as err:
        run(ex, config, {"scope_all": True})
    assert err.value.reason == "integration_unavailable"


def test_config_rejects_unapproved_remote_tools_and_unknown_servers() -> None:
    with pytest.raises(ValueError, match="not approved"):
        deployment(remote_tool="unapproved_delete")
    with pytest.raises(ValueError, match="unknown mcp server"):
        deployment(server="elsewhere")
    with pytest.raises(ValueError, match="sha256"):
        deployment(pin="sha256:short")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="mcp tools need"):
        deployment(columns={})


def test_mcp_servers_yaml_is_loaded(tmp_path: Path) -> None:
    import shutil

    shutil.copytree(FIXTURE, tmp_path / "d")
    (tmp_path / "d" / "config" / "mcp_servers.yaml").write_text(
        json.dumps(
            {
                "mcp_servers": {
                    "helpdesk": {
                        "url": "http://h:1/mcp",
                        "token_secret": "t",
                        "tools": {"a": "sha256:" + "0" * 64},
                    }
                }
            }
        )
    )
    assert "helpdesk" in load_deployment(tmp_path / "d").mcp_servers
    (tmp_path / "d" / "config" / "mcp_servers.yaml").write_text(
        "mcp_servers: {helpdesk: {url: 'file:///etc', token_secret: t, tools: {a: b}}}"
    )
    with pytest.raises(DeploymentConfigError):
        load_deployment(tmp_path / "d")


# --- the gate: preconditions and availability -------------------------------------


class Recorder:
    """Executor double: answers per tool, records what ran."""

    def __init__(self, rows: dict[str, list[list[Any]]], fail: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        self.rows = rows
        self.fail = fail
        self.ran: list[str] = []
        self.down: set[str] = set()

    def available(self, tool: Any) -> bool:
        return tool.name not in self.down

    async def run(self, tool: Any, values: dict[str, Any]) -> QueryResult:
        self.ran.append(tool.name)
        if tool.name in self.fail:
            raise ToolExecutionError("query_failed")
        return QueryResult(list(tool.columns) or ["x"], self.rows.get(tool.name, []), False, 1.0)


def gated(
    rows: dict[str, list[list[Any]]], fail: set[str] | None = None
) -> tuple[ToolService, Recorder, list[Any]]:
    config = deployment(
        params={"customer_id": {"type": "string", "pattern": "^C[0-9]{4}$"}},
        required=["customer_id"],
        precondition={"tool": "orders.customers", "args": {"name": "customer_id"}},
    )
    events: list[Any] = []

    class Audit:
        async def record(self, *e: Any) -> None:
            events.extend(e)

    rec = Recorder(rows, fail or set())
    return ToolService(ToolRegistry(config), rec, Audit(), config.roles), rec, events


def ctx(
    roles: frozenset[str] = frozenset({"branch_staff"}), branch: str | None = "B01"
) -> ToolContext:
    attrs = {"branch_id": branch} if branch else {}
    principal = Principal(
        subject="s", username="u", client_id="byon-web", roles=roles, attributes=attrs
    )
    return ToolContext(principal, uuid.uuid4(), uuid.uuid4())


def test_precondition_unmet_gives_neutral_empty_result() -> None:
    service, rec, events = gated({"orders.customers": []})
    result = asyncio.run(service.invoke("tickets.open", {"customer_id": "C1000"}, ctx()))
    assert result.rows == []
    assert result.columns == ["ticket_id", "state"]
    assert rec.ran == ["orders.customers"]  # the MCP tool never ran
    skipped = [e for e in events if e.event_type == "tool.skipped"]
    assert [e.reason for e in skipped] == ["precondition_unmet"]


def test_precondition_met_runs_the_tool() -> None:
    service, rec, _ = gated({"orders.customers": [["C1000"]], "tickets.open": [["T1", "open"]]})
    result = asyncio.run(service.invoke("tickets.open", {"customer_id": "C1000"}, ctx()))
    assert result.rows == [["T1", "open"]]
    assert rec.ran == ["orders.customers", "tickets.open"]


def test_precondition_source_failure_is_an_error_not_an_empty_answer() -> None:
    service, _, _ = gated({}, fail={"orders.customers"})
    with pytest.raises(ToolFailedError) as err:
        asyncio.run(service.invoke("tickets.open", {"customer_id": "C1000"}, ctx()))
    assert err.value.reason == "precondition_failed"


def test_permission_is_checked_before_the_precondition() -> None:
    service, rec, _ = gated({"orders.customers": [["C1000"]]})
    with pytest.raises(ToolDeniedError):
        asyncio.run(
            service.invoke("tickets.open", {"customer_id": "C1000"}, ctx(roles=frozenset()))
        )
    assert rec.ran == []


def test_unavailable_tools_are_hidden_from_the_planner() -> None:
    service, rec, _ = gated({})
    principal = ctx().principal
    assert "tickets.open" in {t.name for t in service.visible(principal)}
    rec.down.add("tickets.open")
    assert "tickets.open" not in {t.name for t in service.visible(principal)}

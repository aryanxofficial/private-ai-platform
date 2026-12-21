"""MCP tool execution with an allowlist and schema pins (architecture §6.5, ADR 0019).

Trust model: an MCP server is customer software the platform calls, not something it
trusts. So:

* Only tools declared in the deployment's YAML exist for the model. Their descriptions and
  argument schemas come from that reviewed YAML, never from the server.
* Each approved remote tool is pinned to the SHA-256 of its name and input schema. The pin
  is checked against the server's live listing on every call (and in the background, to
  hide tools that would fail): a changed schema disables the tool until someone reviews
  the change and updates the pin (``python -m byon.integrations.mcp_client pins``).
* Arguments are the gate-validated ones plus platform-bound scope values; the remote
  schema must accept every one and require nothing else.
* Results must be a small ``{"columns": [...], "rows": [[...]]}`` table with declared
  columns and scalar cells; anything else is rejected, not passed to the model.
* Errors from the server are not forwarded: the caller gets a reason code only.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from byon.config.deployment import DeploymentConfig, McpServerSpec, ToolSpec
from byon.config.settings import read_secret_file
from byon.domain.results import QueryResult
from byon.tools.sql_executor import ToolExecutionError

# Opens a connected client for a server name (overridable in tests).
Connect = Callable[[str], AbstractAsyncContextManager[Client]]

MAX_CELL_CHARS = 2000
MAX_COLUMNS = 50
MAX_LIST_PAGES = 10

# Request lines would put identifiers from tool arguments into the logs.
for _noisy in ("httpx2", "httpx", "mcp"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


def schema_pin(name: str, input_schema: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"name": name, "input_schema": input_schema}, sort_keys=True, separators=(",", ":")
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_compatible(tool: ToolSpec, input_schema: dict[str, Any]) -> str | None:
    """Why the remote schema can't serve ``tool``, or None if it can."""
    props = set((input_schema.get("properties") or {}).keys())
    ours = set(tool.params) | set(tool.platform_params())
    if missing := ours - props:
        return f"remote schema lacks {sorted(missing)}"
    if extra := set(input_schema.get("required") or []) - ours:
        return f"remote schema requires {sorted(extra)}"
    return None


def parse_table(payload: Any, tool: ToolSpec) -> tuple[list[str], list[list[Any]]]:
    if not isinstance(payload, dict) or set(payload) != {"columns", "rows"}:
        raise ToolExecutionError("integration_bad_result")
    columns, rows = payload["columns"], payload["rows"]
    if (
        not isinstance(columns, list)
        or not 0 < len(columns) <= MAX_COLUMNS
        or not all(isinstance(c, str) and c in tool.columns for c in columns)
        or len(set(columns)) != len(columns)
        or not isinstance(rows, list)
    ):
        raise ToolExecutionError("integration_bad_result")
    for row in rows:
        if not isinstance(row, list) or len(row) != len(columns):
            raise ToolExecutionError("integration_bad_result")
        for cell in row:
            if cell is not None and not isinstance(cell, str | int | float | bool):
                raise ToolExecutionError("integration_bad_result")
            if isinstance(cell, str) and len(cell) > MAX_CELL_CHARS:
                raise ToolExecutionError("integration_bad_result")
    return columns, rows


class McpExecutor:
    def __init__(
        self,
        servers: dict[str, McpServerSpec],
        tools: Iterable[ToolSpec],
        secrets_dir: Path,
        connect: Connect | None = None,
    ) -> None:
        self._servers = servers
        self._connect = connect
        self._tools = [t for t in tools if t.source == "mcp"]
        self._secrets_dir = secrets_dir
        # tool name -> "ok" or a reason code; unknown until the first verification.
        self.status: dict[str, str] = {t.name: "unverified" for t in self._tools}

    def available(self, tool: ToolSpec) -> bool:
        return self.status.get(tool.name) == "ok"

    @asynccontextmanager
    async def _client(self, server: str) -> AsyncIterator[Client]:
        if self._connect is not None:  # tests: an in-process server
            async with self._connect(server) as client:
                yield client
            return
        spec = self._servers[server]
        token = read_secret_file(spec.token_secret, self._secrets_dir / spec.token_secret)
        async with (
            httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {token.get_secret_value()}"},
                timeout=spec.timeout_s,
                follow_redirects=False,
            ) as http,
            Client(streamable_http_client(spec.url, http_client=http), cache=None) as client,
        ):
            yield client

    @staticmethod
    async def _listing(client: Client) -> dict[str, dict[str, Any]]:
        schemas: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        for _ in range(MAX_LIST_PAGES):
            page = await client.list_tools(cursor=cursor)
            for t in page.tools:
                schemas[t.name] = dict(t.input_schema)
            cursor = page.next_cursor
            if not cursor:
                break
        return schemas

    def _judge(self, tool: ToolSpec, schemas: dict[str, dict[str, Any]]) -> str:
        schema = schemas.get(tool.remote_tool)
        if schema is None:
            return "integration_tool_missing"
        if (
            schema_pin(tool.remote_tool, schema)
            != self._servers[tool.server].tools[tool.remote_tool]
        ):
            return "integration_pin_mismatch"
        if check_compatible(tool, schema):
            return "integration_schema_incompatible"
        return "ok"

    async def verify(self) -> dict[str, str]:
        """Check every MCP tool against its server's live listing; returns the statuses."""
        for server in {t.server for t in self._tools}:
            try:
                async with asyncio.timeout(self._servers[server].timeout_s * 2):
                    async with self._client(server) as client:
                        schemas = await self._listing(client)
            except Exception:
                schemas = None
            for tool in (t for t in self._tools if t.server == server):
                self.status[tool.name] = (
                    "integration_unavailable" if schemas is None else self._judge(tool, schemas)
                )
        return dict(self.status)

    async def run(self, tool: ToolSpec, values: dict[str, Any]) -> QueryResult:
        spec = self._servers[tool.server]
        args = {k: v for k, v in values.items() if v is not None}
        started = time.perf_counter()
        result = None
        try:
            async with asyncio.timeout(spec.timeout_s * 2):
                async with self._client(tool.server) as client:
                    verdict = self._judge(tool, await self._listing(client))
                    if verdict == "ok":
                        result = await client.call_tool(tool.remote_tool, args)
        except TimeoutError:
            raise ToolExecutionError("timeout") from None
        except Exception:
            self.status[tool.name] = "integration_unavailable"
            raise ToolExecutionError("integration_unavailable") from None
        self.status[tool.name] = verdict
        if verdict != "ok" or result is None:
            raise ToolExecutionError(verdict)
        if result.is_error:
            raise ToolExecutionError("integration_error")
        payload: Any = result.structured_content
        if not isinstance(payload, dict):
            texts = [c.text for c in result.content if isinstance(c, TextContent)]
            if len(texts) != 1 or len(texts[0].encode()) > spec.max_response_bytes:
                raise ToolExecutionError("integration_bad_result")
            try:
                payload = json.loads(texts[0])
            except ValueError:
                raise ToolExecutionError("integration_bad_result") from None
        columns, rows = parse_table(payload, tool)
        return QueryResult(
            columns,
            rows[: tool.max_rows],
            len(rows) > tool.max_rows,
            (time.perf_counter() - started) * 1000,
        )


async def current_pins(
    deployment: DeploymentConfig, secrets_dir: Path
) -> dict[str, dict[str, str]]:
    """The pins the configured servers advertise now, for review (not applied)."""
    out: dict[str, dict[str, str]] = {}
    executor = McpExecutor(deployment.mcp_servers, [], secrets_dir)
    for name, spec in deployment.mcp_servers.items():
        async with executor._client(name) as client:
            schemas = await executor._listing(client)
        out[name] = {t: schema_pin(t, schemas[t]) for t in spec.tools if t in schemas}
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m byon.integrations.mcp_client pins``: print the live pins as YAML-ready
    lines, so a reviewer can compare them with mcp_servers.yaml before updating it."""
    from byon.config.deployment import load_deployment
    from byon.config.settings import Settings

    args = argv if argv is not None else sys.argv[1:]
    if args != ["pins"]:
        print("usage: python -m byon.integrations.mcp_client pins", file=sys.stderr)
        return 2
    settings = Settings()
    deployment = load_deployment(settings.deployment_dir)
    pins = asyncio.run(current_pins(deployment, settings.secrets_dir))
    for server, tools in pins.items():
        print(f"{server}:")
        for tool, pin in tools.items():
            configured = deployment.mcp_servers[server].tools[tool]
            print(f'  {tool}: "{pin}"{"" if pin == configured else "   # CHANGED"}')
        for tool in set(deployment.mcp_servers[server].tools) - set(tools):
            print(f"  # {tool}: not advertised by the server")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

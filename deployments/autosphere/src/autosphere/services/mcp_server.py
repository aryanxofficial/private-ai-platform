"""MCP server for AutoSphere Service Management (simulated customer integration).

The bridge between the platform and the Service API. It exposes exactly three read-only
tools and nothing else: no resources, no prompts, no write operations. It authenticates
the platform with its own bearer token and calls the Service API with a different one,
so neither credential is useful on its own outside its hop.

Authorisation stays in the platform (architecture §6.4): the platform decides who may
call each tool and binds the scope arguments (``scope_all``/``scope_value``) itself. The
model never sets them; this server forwards them and the Service API fails closed when
neither is given.

Run: ``uvicorn --factory autosphere.services.mcp_server:create_app``
"""

from __future__ import annotations

import logging
import os
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from autosphere.services.common import bearer_ok, secret

OpenStatus = Literal["pending", "scheduled", "in_progress", "awaiting_parts"]

# Descriptions here are for MCP clients in general. The platform does not show them to
# its model: it uses the descriptions in its own reviewed tool YAML (ADR 0019).
INSTRUCTIONS = "Read-only access to AutoSphere service appointments. Scope arguments are required."


class ServiceAPI:
    def __init__(self, base_url: str, token: str, timeout: float = 5.0) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            follow_redirects=False,
        )

    async def get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        clean = {k: _wire(v) for k, v in params.items() if v is not None}
        response = await self._client.get(path, params=clean)
        if response.status_code == 404:
            return {"columns": [], "rows": []}
        response.raise_for_status()  # error details are not forwarded to the caller
        body = response.json()
        return {"columns": list(body["columns"]), "rows": [list(r) for r in body["rows"]]}


def _wire(value: Any) -> Any:
    return ("true" if value else "false") if isinstance(value, bool) else value


def build_server(api: ServiceAPI) -> MCPServer:
    server = MCPServer("autosphere-service", instructions=INSTRUCTIONS)

    @server.tool(description="Service appointments and work done for one customer.")
    async def get_service_history(
        customer_id: str, scope_all: bool = False, scope_value: str | None = None
    ) -> dict[str, Any]:
        return await api.get(
            f"/v1/customers/{customer_id}/appointments",
            {"scope_all": scope_all, "scope_value": scope_value},
        )

    @server.tool(description="Open service appointments, optionally for one status.")
    async def list_open_appointments(
        status: OpenStatus | None = None, scope_all: bool = False, scope_value: str | None = None
    ) -> dict[str, Any]:
        return await api.get(
            "/v1/appointments/open",
            {"status": status, "scope_all": scope_all, "scope_value": scope_value},
        )

    @server.tool(description="Open service appointments per dealership, by status.")
    async def service_backlog(
        scope_all: bool = False, scope_value: str | None = None
    ) -> dict[str, Any]:
        return await api.get("/v1/backlog", {"scope_all": scope_all, "scope_value": scope_value})

    return server


class RequireBearer:
    """ASGI middleware: every HTTP request needs the platform's MCP token."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            if scope.get("path") == "/healthz":
                await _respond(send, 200, b'{"status":"ok"}')
                return
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode("latin-1")
            if not bearer_ok(auth, self.token):
                await _respond(send, 401, b'{"error":"unauthorised"}')
                return
        await self.app(scope, receive, send)


async def _respond(send: Send, status: int, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})


def create_app() -> ASGIApp:
    logging.getLogger("httpx").setLevel(logging.WARNING)  # request lines carry customer ids
    api = ServiceAPI(
        os.environ.get("SERVICE_API_URL", "http://service-api:8100"),
        secret("SERVICE_API_TOKEN_FILE"),
    )
    hosts = [
        h.strip()
        for h in os.environ.get("MCP_ALLOWED_HOSTS", "mcp-service:8200").split(",")
        if h.strip()
    ]
    server = build_server(api)
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        max_request_body_size=64 * 1024,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts
        ),
    )
    return RequireBearer(app, secret("MCP_TOKEN_FILE"))

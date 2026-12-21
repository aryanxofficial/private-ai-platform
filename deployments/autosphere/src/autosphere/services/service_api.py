"""AutoSphere Service Management API (simulated enterprise system, read-only).

Only the MCP server talks to it, over the internal ``autosphere`` network, with its own
token. It applies the same fail-closed scope convention as the platform: a request
either says ``scope_all=true`` or names the dealership to filter on.

Run: ``uvicorn --factory autosphere.services.service_api:create_app``
"""

from __future__ import annotations

import os
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request, status

from autosphere.services.common import bearer_ok, secret

OPEN_STATUSES = ("pending", "scheduled", "in_progress", "awaiting_parts")
DEALERSHIP = r"^D[0-9]{2}$"
ScopeValue = Annotated[str | None, Query(pattern=DEALERSHIP)]
CustomerId = Annotated[str, Path(pattern=r"^C[0-9]{4}$")]
Status = Annotated[str | None, Query(alias="status", pattern="^(" + "|".join(OPEN_STATUSES) + ")$")]


def _conninfo() -> dict[str, Any]:
    return {
        "host": os.environ.get("SERVICE_DB_HOST", "postgres"),
        "port": int(os.environ.get("SERVICE_DB_PORT", "5432")),
        "dbname": os.environ.get("SERVICE_DB_NAME", "autosphere_service"),
        "user": os.environ.get("SERVICE_DB_USER", "autosphere_service_app"),
        "password": secret("SERVICE_DB_PASSWORD_FILE"),
        "connect_timeout": 5,
        "autocommit": True,
    }


def _scope(scope_all: bool, scope_value: str | None) -> tuple[bool, str | None]:
    if not scope_all and scope_value is None:
        # Fail closed: an unscoped request must say so explicitly.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "scope_value required unless scope_all")
    return scope_all, scope_value


HISTORY_SQL = """
SELECT a.appointment_id, a.scheduled_for::text, d.name, a.service_type, a.status,
       coalesce(string_agg(r.description, '; ' ORDER BY r.line_id), '') AS work_done,
       coalesce(sum(r.cost_inr), 0)::bigint AS cost_inr
FROM service.appointment a
JOIN service.dealership d ON d.dealership_id = a.dealership_id
LEFT JOIN service.repair_line r ON r.appointment_id = a.appointment_id
WHERE a.customer_id = %(customer_id)s AND (%(all)s OR a.dealership_id = %(dealership)s)
GROUP BY a.appointment_id, a.scheduled_for, d.name, a.service_type, a.status
ORDER BY a.scheduled_for
LIMIT 101
"""
HISTORY_COLUMNS = [
    "appointment_id",
    "scheduled_for",
    "dealership_name",
    "service_type",
    "status",
    "work_done",
    "cost_inr",
]

OPEN_SQL = """
SELECT a.appointment_id, a.customer_id, d.name, a.service_type, a.status, a.scheduled_for::text
FROM service.appointment a
JOIN service.dealership d ON d.dealership_id = a.dealership_id
WHERE a.status = ANY(%(statuses)s) AND (%(all)s OR a.dealership_id = %(dealership)s)
ORDER BY a.scheduled_for, a.appointment_id
LIMIT 101
"""
OPEN_COLUMNS = [
    "appointment_id",
    "customer_id",
    "dealership_name",
    "service_type",
    "status",
    "scheduled_for",
]

BACKLOG_SQL = """
SELECT d.name,
       count(*) FILTER (WHERE a.status = ANY(%(statuses)s))::bigint AS open_total,
       count(*) FILTER (WHERE a.status = 'pending')::bigint,
       count(*) FILTER (WHERE a.status = 'scheduled')::bigint,
       count(*) FILTER (WHERE a.status = 'in_progress')::bigint,
       count(*) FILTER (WHERE a.status = 'awaiting_parts')::bigint
FROM service.dealership d
LEFT JOIN service.appointment a ON a.dealership_id = d.dealership_id
WHERE (%(all)s OR d.dealership_id = %(dealership)s)
GROUP BY d.name
ORDER BY open_total DESC, d.name
"""
BACKLOG_COLUMNS = [
    "dealership_name",
    "open_total",
    "pending",
    "scheduled",
    "in_progress",
    "awaiting_parts",
]


async def _query(sql: str, params: dict[str, Any], columns: list[str]) -> dict[str, Any]:
    async with await psycopg.AsyncConnection.connect(**_conninfo()) as conn:
        await conn.execute("SET default_transaction_read_only = on")
        rows = await (await conn.execute(sql, params)).fetchall()
    return {"columns": columns, "rows": [list(r) for r in rows]}


def create_app() -> FastAPI:
    token = secret("SERVICE_API_TOKEN_FILE")
    app = FastAPI(title="AutoSphere Service Management (simulated)", docs_url=None, redoc_url=None)

    def authorised(request: Request) -> None:
        if not bearer_ok(request.headers.get("Authorization"), token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unauthorised")

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(authorised)])

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @v1.get("/customers/{customer_id}/appointments")
    async def history(
        customer_id: CustomerId, scope_all: bool = False, scope_value: ScopeValue = None
    ) -> dict[str, Any]:
        all_rows, dealership = _scope(scope_all, scope_value)
        return await _query(
            HISTORY_SQL,
            {"customer_id": customer_id, "all": all_rows, "dealership": dealership},
            HISTORY_COLUMNS,
        )

    @v1.get("/appointments/open")
    async def open_appointments(
        status_filter: Status = None, scope_all: bool = False, scope_value: ScopeValue = None
    ) -> dict[str, Any]:
        all_rows, dealership = _scope(scope_all, scope_value)
        statuses = [status_filter] if status_filter else list(OPEN_STATUSES)
        return await _query(
            OPEN_SQL,
            {"statuses": statuses, "all": all_rows, "dealership": dealership},
            OPEN_COLUMNS,
        )

    @v1.get("/backlog")
    async def backlog(scope_all: bool = False, scope_value: ScopeValue = None) -> dict[str, Any]:
        all_rows, dealership = _scope(scope_all, scope_value)
        return await _query(
            BACKLOG_SQL,
            {"statuses": list(OPEN_STATUSES), "all": all_rows, "dealership": dealership},
            BACKLOG_COLUMNS,
        )

    app.include_router(v1)
    return app

"""Executes curated SQL tools against read-only connections (architecture §6.4).

Runtime protections, on top of the load-time guard and the read-only DB role:
read-only transaction, per-tool statement timeout, a row cap enforced by wrapping the
query, and typed bind parameters only.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import URL, BigInteger, Boolean, Float, String, bindparam, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.types import TypeEngine

from byon.config.deployment import ConnectionSpec, ToolSpec
from byon.config.settings import read_secret_file

SQL_TYPES: dict[str, TypeEngine[Any]] = {
    "string": String(),
    "integer": BigInteger(),
    "number": Float(),
    "boolean": Boolean(),
}


class ToolExecutionError(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    duration_ms: float


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


class SqlExecutor:
    def __init__(self, connections: dict[str, ConnectionSpec], secrets_dir: Path) -> None:
        self._specs = connections
        self._secrets_dir = secrets_dir
        self._engines: dict[str, AsyncEngine] = {}

    def _engine(self, name: str) -> AsyncEngine:
        if name not in self._engines:
            spec = self._specs[name]
            password = read_secret_file(
                spec.password_secret, self._secrets_dir / spec.password_secret
            )
            self._engines[name] = create_async_engine(
                URL.create(
                    "postgresql+psycopg",
                    username=spec.user,
                    password=password.get_secret_value(),
                    host=spec.host,
                    port=spec.port,
                    database=spec.database,
                ),
                pool_size=3,
                max_overflow=2,
                pool_pre_ping=True,
                connect_args={"connect_timeout": 5},
            )
        return self._engines[name]

    async def run(self, tool: ToolSpec, values: dict[str, Any]) -> QueryResult:
        body = tool.sql.strip().rstrip(";")
        # max_rows is a validated int; the extra row tells us the result was cut.
        stmt = text(f"SELECT * FROM ({body}) AS byon_q LIMIT {int(tool.max_rows) + 1}")  # noqa: S608
        stmt = stmt.bindparams(
            *[bindparam(n, type_=SQL_TYPES[p.type]) for n, p in tool.params.items()],
            *[bindparam(n, type_=String()) for n in tool.bound_params],
        )
        started = time.perf_counter()
        try:
            async with self._engine(tool.connection).connect() as conn, conn.begin():
                await conn.execute(text("SET TRANSACTION READ ONLY"))
                await conn.execute(
                    text(f"SET LOCAL statement_timeout = {int(tool.timeout_s * 1000)}")
                )
                result = await conn.execute(stmt, values)
                columns = list(result.keys())
                rows = [[_json_safe(v) for v in row] for row in result.fetchall()]
        except DBAPIError as exc:
            timed_out = "statement timeout" in str(exc.orig).lower()
            raise ToolExecutionError("timeout" if timed_out else "query_failed") from None
        truncated = len(rows) > tool.max_rows
        return QueryResult(
            columns, rows[: tool.max_rows], truncated, (time.perf_counter() - started) * 1000
        )

    async def close(self) -> None:
        for engine in self._engines.values():
            await engine.dispose()

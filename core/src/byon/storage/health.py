"""Readiness check for the platform database."""

from __future__ import annotations

import psycopg

from byon.config.settings import Settings
from byon.domain.health import CheckResult, CheckStatus


async def check_platform_db(settings: Settings) -> CheckResult:
    password = settings.platform_db_password
    try:
        conn = await psycopg.AsyncConnection.connect(
            host=settings.platform_db_host,
            port=settings.platform_db_port,
            dbname=settings.platform_db_name,
            user=settings.platform_db_user,
            password=password.get_secret_value() if password else None,
            connect_timeout=max(1, int(settings.readiness_timeout_s)),
        )
    except psycopg.OperationalError:
        return CheckResult("platform_db", CheckStatus.ERROR, reason="unreachable_or_auth_failed")
    try:
        async with conn, conn.cursor() as cur:
            await cur.execute("SELECT 1")
            await cur.fetchone()
    except psycopg.Error:
        return CheckResult("platform_db", CheckStatus.ERROR, reason="query_failed")
    return CheckResult("platform_db", CheckStatus.OK)

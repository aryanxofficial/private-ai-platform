"""Liveness and readiness endpoints."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

from byon.domain.health import CheckResult, CheckStatus

ReadinessCheck = Callable[[], Awaitable[CheckResult]]


class CheckOut(BaseModel):
    status: CheckStatus
    required: bool
    reason: str | None = None


class ReadinessOut(BaseModel):
    status: Literal["ready", "degraded", "not_ready"]
    checks: dict[str, CheckOut]


router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness: the process is up. Touches no dependencies."""
    return {"status": "ok"}


async def run_checks(checks: Sequence[ReadinessCheck], timeout_s: float) -> ReadinessOut:
    async def guarded(check: ReadinessCheck) -> CheckResult:
        try:
            return await asyncio.wait_for(check(), timeout=timeout_s)
        except TimeoutError:
            name = getattr(check, "check_name", "unknown")
            return CheckResult(name, CheckStatus.ERROR, reason="timeout")

    results = await asyncio.gather(*(guarded(c) for c in checks))
    required_ok = all(r.status is CheckStatus.OK for r in results if r.required)
    all_ok = all(r.status is CheckStatus.OK for r in results)
    overall: Literal["ready", "degraded", "not_ready"] = (
        "ready" if all_ok else "degraded" if required_ok else "not_ready"
    )
    return ReadinessOut(
        status=overall,
        checks={
            r.name: CheckOut(status=r.status, required=r.required, reason=r.reason) for r in results
        },
    )


@router.get("/readyz", response_model=ReadinessOut)
async def readyz(request: Request, response: Response) -> ReadinessOut:
    """Readiness: required dependencies reachable and correctly configured."""
    result = await run_checks(request.app.state.readiness_checks, request.app.state.check_timeout_s)
    if result.status == "not_ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result

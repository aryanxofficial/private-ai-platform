"""Admin views (M6): the document inventory and the redacted audit log.

``knowledge:manage`` lists documents; ``audit:read`` reads audit events. Both are
platform permissions, checked here, and every view is itself audited. Neither returns
content: no chunk text, no payloads (those need ``audit:read_payload``, §6.10)."""

from __future__ import annotations

from typing import Any, Protocol

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from byon.api.auth import Caller, CallerDep, PlatformDep
from byon.audit.events import AuditEvent
from byon.policy.permissions import effective_permissions

router = APIRouter(prefix="/v1/admin", tags=["admin"])


class AdminQueries(Protocol):
    async def documents(self) -> list[dict[str, Any]]: ...
    async def events(
        self, limit: int, event_type: str | None = None, before: int | None = None
    ) -> list[dict[str, Any]]: ...
    async def chain_head(self) -> dict[str, Any] | None: ...


class DocumentsOut(BaseModel):
    documents: list[dict[str, Any]]


class AuditOut(BaseModel):
    events: list[dict[str, Any]]
    chain_head: dict[str, Any] | None
    last_checkpoint: dict[str, Any] | None
    retention_enabled: bool


async def _require(
    caller: Caller, svc: Any, request: Request, permission: str, view: str
) -> AdminQueries:
    allowed = permission in effective_permissions(
        caller.principal, request.app.state.deployment.roles
    )
    await svc.audit.record(
        AuditEvent(
            "admin.viewed",
            request_id=caller.request_id,
            user_id=caller.user_id,
            resource=f"admin:{view}",
            decision="allow" if allowed else "deny",
            reason="ok" if allowed else "missing_permission",
        )
    )
    if not allowed:
        raise HTTPException(403, "this request is outside your permissions")
    if svc.admin is None:
        raise HTTPException(503, "admin views are not available")
    return svc.admin  # type: ignore[no-any-return]


@router.get("/documents", response_model=DocumentsOut)
async def documents(caller: CallerDep, svc: PlatformDep, request: Request) -> DocumentsOut:
    admin = await _require(caller, svc, request, "knowledge:manage", "documents")
    return DocumentsOut(documents=await admin.documents())


@router.get("/audit", response_model=AuditOut)
async def audit(
    caller: CallerDep,
    svc: PlatformDep,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    event_type: str | None = Query(default=None, max_length=60, pattern=r"^[a-z_.]+$"),
    before: int | None = Query(default=None, ge=1),
) -> AuditOut:
    admin = await _require(caller, svc, request, "audit:read", "audit")
    store = getattr(svc, "checkpoints", None)
    last = store.last() if store is not None else None
    return AuditOut(
        events=await admin.events(limit, event_type, before),
        chain_head=await admin.chain_head(),
        last_checkpoint=(
            {"event_id": last.event_id, "written_at": last.written_at} if last else None
        ),
        retention_enabled=svc.audit.retains_payloads,
    )

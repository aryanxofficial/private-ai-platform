"""Reading retained payloads (architecture §6.10). Only exists when retention is on;
needs the separate ``audit:read_payload`` permission (not granted to platform admins by
default), and every attempt, allowed or not, is itself audited."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel

from byon.api.auth import CallerDep, PlatformDep
from byon.audit.events import AuditEvent
from byon.policy.permissions import effective_permissions

router = APIRouter(prefix="/v1/audit", tags=["audit"])
READ_PAYLOAD = "audit:read_payload"


class PayloadOut(BaseModel):
    event_id: int
    content: str


@router.get("/events/{event_id}/payload", response_model=PayloadOut)
async def read_payload(
    caller: CallerDep, svc: PlatformDep, request: Request, event_id: int = Path(ge=1)
) -> PayloadOut:
    allowed = READ_PAYLOAD in effective_permissions(
        caller.principal, request.app.state.deployment.roles
    )
    await svc.audit.record(
        AuditEvent(
            "audit.payload_read",
            request_id=caller.request_id,
            user_id=caller.user_id,
            resource=f"audit_event:{event_id}",
            decision="allow" if allowed else "deny",
            reason="ok" if allowed else "missing_permission",
        )
    )
    if not allowed:
        raise HTTPException(403, "this request is outside your permissions")
    content = await svc.audit.read_payload(event_id) if svc.audit.retains_payloads else None
    if content is None:
        raise HTTPException(404, "no retained payload for this event")
    return PayloadOut(event_id=event_id, content=content)

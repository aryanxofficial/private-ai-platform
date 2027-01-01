"""Identity endpoints: who am I, and session start (audited)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from byon.api.auth import CallerDep, PlatformDep
from byon.audit.events import AuditEvent
from byon.policy.permissions import effective_permissions

router = APIRouter(prefix="/v1", tags=["identity"])


class MeOut(BaseModel):
    subject: str
    username: str
    roles: list[str]
    attributes: dict[str, str]
    permissions: list[str]
    # The UI shows a persistent banner while full content retention is on (§6.10).
    payload_retention: bool = False


@router.get("/me", response_model=MeOut)
async def me(caller: CallerDep, svc: PlatformDep, request: Request) -> MeOut:
    p = caller.principal
    return MeOut(
        subject=p.subject,
        username=p.username,
        roles=sorted(p.roles),
        attributes=dict(p.attributes),
        permissions=sorted(effective_permissions(p, request.app.state.deployment.roles)),
        payload_retention=svc.audit.retains_payloads,
    )


class SessionOut(BaseModel):
    user_id: str


@router.post("/sessions", response_model=SessionOut, status_code=201)
async def start_session(caller: CallerDep, svc: PlatformDep) -> SessionOut:
    """Called by the UI after login, so platform use is attributable in the audit log."""
    p = caller.principal
    await svc.audit.record(
        AuditEvent(
            "session.started",
            request_id=caller.request_id,
            user_id=caller.user_id,
            decision="allow",
            details={"client_id": p.client_id, "roles": sorted(p.roles), "token_id": p.token_id},
        )
    )
    return SessionOut(user_id=str(caller.user_id))

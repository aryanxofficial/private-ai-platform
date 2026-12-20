"""Who am I: identity, platform roles, scope attributes and effective permissions."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from byon.api.auth import PrincipalDep
from byon.policy.permissions import effective_permissions

router = APIRouter(prefix="/v1", tags=["identity"])


class MeOut(BaseModel):
    subject: str
    username: str
    roles: list[str]
    attributes: dict[str, str]
    permissions: list[str]


@router.get("/me", response_model=MeOut)
async def me(principal: PrincipalDep, request: Request) -> MeOut:
    roles = request.app.state.deployment.roles
    return MeOut(
        subject=principal.subject,
        username=principal.username,
        roles=sorted(principal.roles),
        attributes=dict(principal.attributes),
        permissions=sorted(effective_permissions(principal, roles)),
    )

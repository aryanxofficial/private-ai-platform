"""Bearer-token authentication dependency."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, Request, status

from byon.api.platform import Platform
from byon.domain.principal import Principal
from byon.identity.tokens import InvalidTokenError

log = structlog.get_logger("byon.auth")

_CHALLENGE = {"WWW-Authenticate": 'Bearer error="invalid_token"'}


@dataclass(frozen=True, slots=True)
class Caller:
    principal: Principal
    user_id: uuid.UUID
    request_id: uuid.UUID


def platform(request: Request) -> Platform:
    return request.app.state.platform  # type: ignore[no-any-return]


async def current_caller(request: Request) -> Caller:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        log.info("auth.rejected", reason="missing_bearer")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required", _CHALLENGE)
    svc = platform(request)
    try:
        principal = await svc.tokens.validate(token.strip())
    except InvalidTokenError as exc:
        log.info("auth.rejected", reason=exc.reason)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token", _CHALLENGE) from None
    user_id = await svc.users.ensure(principal.subject, principal.username)
    structlog.contextvars.bind_contextvars(user_id=str(user_id))
    return Caller(principal, user_id, uuid.UUID(request.state.request_id))


CallerDep = Annotated[Caller, Depends(current_caller)]
PlatformDep = Annotated[Platform, Depends(platform)]

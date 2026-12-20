"""Bearer-token authentication dependency."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, Request, status

from byon.domain.principal import Principal
from byon.identity.tokens import InvalidTokenError, TokenValidator

log = structlog.get_logger("byon.auth")

_CHALLENGE = {"WWW-Authenticate": 'Bearer error="invalid_token"'}


async def current_principal(request: Request) -> Principal:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        log.info("auth.rejected", reason="missing_bearer")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required", _CHALLENGE)
    validator: TokenValidator = request.app.state.token_validator
    try:
        principal = await validator.validate(token.strip())
    except InvalidTokenError as exc:
        log.info("auth.rejected", reason=exc.reason)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token", _CHALLENGE) from None
    structlog.contextvars.bind_contextvars(user_sub=principal.subject)
    return principal


PrincipalDep = Annotated[Principal, Depends(current_principal)]

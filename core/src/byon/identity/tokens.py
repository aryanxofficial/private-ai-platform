"""Access-token validation and mapping to a Principal (architecture §6.2).

Every check fails closed. Callers get a single generic error; the specific reason is a
short code for logs and audit, never echoed to the client.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import jwt

from byon.config.deployment import IdentityMapping
from byon.domain.principal import Principal
from byon.identity.jwks import JwksCache, JwksUnavailableError

ALLOWED_ALGORITHMS = ("RS256", "ES256")
REQUIRED_CLAIMS = ("exp", "iat", "iss", "aud", "sub", "azp")


class InvalidTokenError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class TokenPolicy:
    issuer: str
    audience: str
    allowed_clients: frozenset[str]
    leeway_s: int = 30


class TokenValidator:
    def __init__(self, policy: TokenPolicy, jwks: JwksCache, mapping: IdentityMapping) -> None:
        self._policy = policy
        self._jwks = jwks
        self._mapping = mapping
        self._patterns = {
            name: re.compile(spec.pattern)
            for name, spec in mapping.attributes.items()
            if spec.pattern
        }

    async def validate(self, raw: str) -> Principal:
        try:
            header = jwt.get_unverified_header(raw)
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError("malformed") from exc
        alg = header.get("alg")
        if alg not in ALLOWED_ALGORITHMS:
            raise InvalidTokenError("algorithm_not_allowed")
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise InvalidTokenError("missing_kid")
        try:
            key = await self._jwks.get(kid)
        except JwksUnavailableError as exc:
            raise InvalidTokenError("jwks_unavailable") from exc
        if key is None:
            raise InvalidTokenError("unknown_kid")
        if key.algorithm_name != alg:
            raise InvalidTokenError("algorithm_key_mismatch")
        try:
            claims: dict[str, Any] = jwt.decode(
                raw,
                key=key,
                algorithms=[alg],
                audience=self._policy.audience,
                issuer=self._policy.issuer,
                leeway=self._policy.leeway_s,
                options={"require": list(REQUIRED_CLAIMS), "verify_nbf": True},
            )
        except jwt.ExpiredSignatureError as exc:
            raise InvalidTokenError("expired") from exc
        except jwt.InvalidAudienceError as exc:
            raise InvalidTokenError("wrong_audience") from exc
        except jwt.InvalidIssuerError as exc:
            raise InvalidTokenError("wrong_issuer") from exc
        except jwt.ImmatureSignatureError as exc:
            raise InvalidTokenError("not_yet_valid") from exc
        except jwt.MissingRequiredClaimError as exc:
            raise InvalidTokenError("missing_claim") from exc
        except jwt.InvalidSignatureError as exc:
            raise InvalidTokenError("bad_signature") from exc
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError("invalid") from exc

        if claims["azp"] not in self._policy.allowed_clients:
            raise InvalidTokenError("client_not_allowed")
        return self._to_principal(claims)

    def _to_principal(self, claims: dict[str, Any]) -> Principal:
        groups = claims.get(self._mapping.groups_claim) or []
        if not isinstance(groups, list) or not all(isinstance(g, str) for g in groups):
            groups = []
        roles = frozenset(r for g in groups for r in self._mapping.group_roles.get(g, ()))
        attributes: dict[str, str] = {}
        for name, spec in self._mapping.attributes.items():
            value = claims.get(spec.claim)
            pattern = self._patterns.get(name)
            if isinstance(value, str) and (pattern is None or pattern.fullmatch(value)):
                attributes[name] = value
        return Principal(
            subject=str(claims["sub"]),
            username=str(claims.get("preferred_username") or claims["sub"]),
            client_id=str(claims["azp"]),
            roles=roles,
            attributes=MappingProxyType(attributes),
            token_id=claims.get("jti"),
            expires_at=int(claims["exp"]),
        )


def parse_allowed_clients(value: str | Collection[str]) -> frozenset[str]:
    items = value.split(",") if isinstance(value, str) else value
    return frozenset(i.strip() for i in items if i.strip())

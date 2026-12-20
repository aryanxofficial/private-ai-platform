"""Role -> permission resolution (architecture §6.3). Default deny."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from byon.config.deployment import RoleSpec
from byon.domain.principal import Principal


def effective_permissions(principal: Principal, roles: Mapping[str, RoleSpec]) -> frozenset[str]:
    """Union of the permissions of the principal's roles. Unknown roles grant nothing."""
    return frozenset(p for r in principal.roles if r in roles for p in roles[r].permissions)


def grants(held: Iterable[str], required: str) -> bool:
    """True if any held permission covers ``required``.

    A trailing ``*`` segment matches exactly one segment: ``knowledge:read:*`` covers
    ``knowledge:read:policies`` but not ``knowledge:manage``.
    """
    req = required.split(":")
    for perm in held:
        parts = perm.split(":")
        if len(parts) == len(req) and all(p in ("*", r) for p, r in zip(parts, req, strict=True)):
            return True
    return False

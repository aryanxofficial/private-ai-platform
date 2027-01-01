"""The authenticated caller, as the platform understands it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class Principal:
    """Built only from a validated token plus deployment config, never from LLM output.

    ``roles`` and ``attributes`` are platform concepts: IdP groups have already been
    mapped, and claims that failed validation have been dropped.
    """

    subject: str
    username: str
    client_id: str
    roles: frozenset[str]
    attributes: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    token_id: str | None = None
    expires_at: int = 0

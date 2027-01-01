"""Health-check result types shared by the modules that own each dependency."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CheckStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Outcome of one readiness check.

    ``reason`` is a short machine-readable code (e.g. ``"issuer_mismatch"``), never an
    exception message, so readiness output can't leak hostnames or credentials.
    """

    name: str
    status: CheckStatus
    required: bool = True
    reason: str | None = None

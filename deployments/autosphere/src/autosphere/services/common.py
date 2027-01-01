"""Shared helpers for the simulated AutoSphere services (not part of the BYON core)."""

from __future__ import annotations

import hmac
import os
from pathlib import Path


def secret(env_var: str) -> str:
    """Read a secret from the file named by ``env_var`` (Compose secrets)."""
    path = os.environ.get(env_var)
    if not path:
        raise RuntimeError(f"{env_var} is not set")
    value = Path(path).read_text(encoding="utf-8").strip()
    if len(value) < 16:
        raise RuntimeError(f"{env_var}: secret is missing or too short")
    return value


def bearer_ok(header: str | None, expected: str) -> bool:
    scheme, _, token = (header or "").partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(token.strip(), expected)

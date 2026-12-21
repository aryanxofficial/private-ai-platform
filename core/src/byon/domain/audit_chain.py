"""Hashing of the tamper-evident audit chain (architecture §6.10). Pure functions, shared
by the writer, the verifier and the backfill migration."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime
from typing import Any

GENESIS = "0" * 64
# Arbitrary constant for pg_advisory_xact_lock: serialises chain writers across processes.
CHAIN_LOCK_ID = 0x42594F4E  # "BYON"
CHAINED_FIELDS = (
    "ts",
    "request_id",
    "conversation_id",
    "user_id",
    "event_type",
    "resource",
    "decision",
    "reason",
    "details",
    "content_hmac",
)


def _scalar(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="microseconds")
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def canonical(row: Mapping[str, Any]) -> str:
    """Stable JSON of the chained fields. ``details`` may be a dict or its JSON text."""
    body: dict[str, Any] = {}
    for name in CHAINED_FIELDS:
        value = row.get(name)
        if name == "details" and isinstance(value, str):
            value = json.loads(value)
        body[name] = _scalar(value)
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def link(prev_hash: str, row: Mapping[str, Any]) -> str:
    return hashlib.sha256(f"{prev_hash}\n{canonical(row)}".encode()).hexdigest()


def iter_chain(rows: Iterable[Mapping[str, Any]]) -> Iterator[tuple[int, str, str]]:
    """(id, prev_hash, hash) for rows in id order, computing a fresh chain (backfill)."""
    prev = GENESIS
    for row in rows:
        h = link(prev, row)
        yield int(row["id"]), prev, h
        prev = h

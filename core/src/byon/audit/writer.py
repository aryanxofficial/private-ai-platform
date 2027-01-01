"""Writes audit events into the tamper-evident chain (architecture §6.10). A failed write
raises: callers treat it as fail-closed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from byon.audit.chain import CHAIN_LOCK_ID, GENESIS, CheckpointStore, link
from byon.audit.events import AuditEvent, build_row

INSERT = text(
    """
    INSERT INTO audit_event
        (ts, request_id, conversation_id, user_id, event_type, resource, decision, reason,
         details, content_hmac, prev_hash, hash)
    VALUES
        (:ts, :request_id, :conversation_id, :user_id, :event_type, :resource, :decision,
         :reason, CAST(:details AS jsonb), :content_hmac, :prev_hash, :hash)
    RETURNING id
    """
)
INSERT_PAYLOAD = text(
    "INSERT INTO audit_payload (event_id, expires_at, content) VALUES (:e, :x, :c)"
)
LAST_OF_TYPE = text(
    "SELECT details FROM audit_event WHERE event_type = :t ORDER BY id DESC LIMIT 1"
)
HEAD = text("SELECT id, hash FROM audit_event ORDER BY id DESC LIMIT 1")
LOCK = text("SELECT pg_advisory_xact_lock(:k)")


class AuditWriter:
    def __init__(
        self, engine: AsyncEngine, key: bytes, payload_retention: timedelta | None = None
    ) -> None:
        if len(key) < 32:
            raise ValueError("audit HMAC key must be at least 32 bytes")
        self._engine = engine
        self._key = key
        # Off by default (§6.10): content is then only ever represented by its HMAC.
        self._retention = payload_retention

    @property
    def retains_payloads(self) -> bool:
        return self._retention is not None

    async def record(self, *events: AuditEvent) -> None:
        rows = [build_row(e, self._key) for e in events]
        async with self._engine.begin() as conn:
            # One writer at a time across processes, so the chain stays linear.
            await conn.execute(LOCK, {"k": CHAIN_LOCK_ID})
            head = (await conn.execute(HEAD)).first()
            prev = head.hash if head is not None else GENESIS
            for row in rows:
                row["ts"] = datetime.now(UTC)
                row["prev_hash"] = prev
                row["hash"] = prev = link(prev, row)
            # In order, one by one: ids follow the chain (and batches are small).
            for event, row in zip(events, rows, strict=True):
                event_id = (await conn.execute(INSERT, row)).scalar_one()
                if self._retention is not None and event.content is not None:
                    await conn.execute(
                        INSERT_PAYLOAD,
                        {"e": event_id, "x": row["ts"] + self._retention, "c": event.content},
                    )

    async def read_payload(self, event_id: int) -> str | None:
        async with self._engine.connect() as conn:
            value = (
                await conn.execute(
                    text(
                        "SELECT content FROM audit_payload WHERE event_id = :e"
                        " AND expires_at >= now()"
                    ),
                    {"e": event_id},
                )
            ).scalar()
        return str(value) if value is not None else None

    async def last_details(self, event_type: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            value = (await conn.execute(LAST_OF_TYPE, {"t": event_type})).scalar()
        return dict(value) if isinstance(value, dict) else None

    async def checkpoint(self, store: CheckpointStore, last_id: int | None) -> int | None:
        """Write the chain head to ``store`` if it moved past ``last_id``."""
        async with self._engine.connect() as conn:
            head = (await conn.execute(HEAD)).first()
        if head is None or head.id == last_id:
            return last_id
        store.append(int(head.id), str(head.hash))
        return int(head.id)

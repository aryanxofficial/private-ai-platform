"""Writes audit events. A failed write raises: callers treat it as fail-closed."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from byon.audit.events import AuditEvent, build_row

INSERT = text(
    """
    INSERT INTO audit_event
        (request_id, conversation_id, user_id, event_type, resource, decision, reason,
         details, content_hmac)
    VALUES
        (:request_id, :conversation_id, :user_id, :event_type, :resource, :decision, :reason,
         CAST(:details AS jsonb), :content_hmac)
    """
)


class AuditWriter:
    def __init__(self, engine: AsyncEngine, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("audit HMAC key must be at least 32 bytes")
        self._engine = engine
        self._key = key

    async def record(self, *events: AuditEvent) -> None:
        rows = [build_row(e, self._key) for e in events]
        async with self._engine.begin() as conn:
            await conn.execute(INSERT, rows)

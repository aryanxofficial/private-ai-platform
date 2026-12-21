"""Writes audit events into the tamper-evident chain (architecture §6.10). A failed write
raises: callers treat it as fail-closed."""

from __future__ import annotations

from datetime import UTC, datetime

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
    """
)
HEAD = text("SELECT id, hash FROM audit_event ORDER BY id DESC LIMIT 1")
LOCK = text("SELECT pg_advisory_xact_lock(:k)")


class AuditWriter:
    def __init__(self, engine: AsyncEngine, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("audit HMAC key must be at least 32 bytes")
        self._engine = engine
        self._key = key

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
            # executemany keeps order, so ids follow the chain.
            await conn.execute(INSERT, rows)

    async def checkpoint(self, store: CheckpointStore, last_id: int | None) -> int | None:
        """Write the chain head to ``store`` if it moved past ``last_id``."""
        async with self._engine.connect() as conn:
            head = (await conn.execute(HEAD)).first()
        if head is None or head.id == last_id:
            return last_id
        store.append(int(head.id), str(head.hash))
        return int(head.id)

"""Read-only queries behind the admin views (M6): documents and the redacted audit log.

Nothing here returns content: documents are listed by reference and title, audit events
are already redacted at write time (architecture §6.10)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

DOCUMENTS = text(
    """
    SELECT d.collection, c.classification, d.doc_ref, d.title, d.version, d.chunk_count,
           d.ingested_at
    FROM document d JOIN collection c ON c.name = d.collection
    ORDER BY d.collection, d.doc_ref
    """
)
EVENTS = text(
    """
    SELECT e.id, e.ts, e.event_type, e.resource, e.decision, e.reason, e.details,
           u.username, e.request_id
    FROM audit_event e LEFT JOIN app_user u ON u.id = e.user_id
    WHERE (CAST(:event_type AS text) IS NULL OR e.event_type = :event_type)
      AND (CAST(:before AS bigint) IS NULL OR e.id < :before)
    ORDER BY e.id DESC
    LIMIT :limit
    """
)
HEAD = text("SELECT id, hash, ts FROM audit_event ORDER BY id DESC LIMIT 1")


def _plain(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


class AdminReader:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def documents(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (await conn.execute(DOCUMENTS)).mappings().all()
        return [{k: _plain(v) for k, v in r.items()} for r in rows]

    async def events(
        self, limit: int, event_type: str | None = None, before: int | None = None
    ) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        EVENTS, {"limit": limit, "event_type": event_type, "before": before}
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                k: (str(v) if v is not None else None) if k == "request_id" else _plain(v)
                for k, v in r.items()
            }
            for r in rows
        ]

    async def chain_head(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(HEAD)).mappings().first()
        return {k: _plain(v) for k, v in row.items()} if row else None

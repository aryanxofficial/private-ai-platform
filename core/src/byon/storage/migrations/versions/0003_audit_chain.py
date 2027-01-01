"""Tamper-evident audit chain (architecture §6.10, M5): backfill existing rows, then
require prev_hash/hash on every row.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

from byon.domain.audit_chain import iter_chain

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SELECT = text(
    "SELECT id, ts, request_id, conversation_id, user_id, event_type, resource, decision,"
    " reason, details, content_hmac FROM audit_event ORDER BY id"
)


def upgrade() -> None:
    conn = op.get_bind()
    rows = [dict(r._mapping) for r in conn.execute(SELECT)]
    if rows:
        # The append-only trigger blocks UPDATE; the owner lifts it for this one backfill.
        op.execute("ALTER TABLE audit_event DISABLE TRIGGER audit_event_no_update_delete")
        for event_id, prev, h in iter_chain(rows):
            conn.execute(
                text("UPDATE audit_event SET prev_hash = :p, hash = :h WHERE id = :i"),
                {"p": prev, "h": h, "i": event_id},
            )
        op.execute("ALTER TABLE audit_event ENABLE TRIGGER audit_event_no_update_delete")
    op.execute(
        """
        ALTER TABLE audit_event ALTER COLUMN prev_hash SET NOT NULL;
        ALTER TABLE audit_event ALTER COLUMN hash SET NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE audit_event ALTER COLUMN prev_hash DROP NOT NULL;
        ALTER TABLE audit_event ALTER COLUMN hash DROP NOT NULL;
        """
    )

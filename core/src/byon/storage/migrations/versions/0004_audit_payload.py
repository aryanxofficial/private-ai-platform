"""Opt-in payload retention (architecture §6.10, M5): content lives here, never in the
chained audit_event, so purging it never breaks the chain.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21
"""

from __future__ import annotations

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE audit_payload (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id    bigint NOT NULL UNIQUE REFERENCES audit_event (id),
            created_at  timestamptz NOT NULL DEFAULT now(),
            expires_at  timestamptz NOT NULL,
            content     text NOT NULL
        );
        CREATE INDEX audit_payload_expires_idx ON audit_payload (expires_at);

        -- The API may write and read payloads (reads are permission-checked and audited);
        -- it can never change or delete them.
        REVOKE ALL ON audit_payload FROM byon_app;
        GRANT SELECT, INSERT ON audit_payload TO byon_app;

        -- The purge role can find expired rows and delete them, and nothing else: it
        -- cannot read content, and has no access to audit_event.
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'byon_audit_purge') THEN
                GRANT SELECT (id, expires_at), DELETE ON audit_payload TO byon_audit_purge;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE audit_payload")

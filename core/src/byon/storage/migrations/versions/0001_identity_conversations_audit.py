"""Users, roles, conversation metadata and the redacted audit log.

Revision ID: 0001
Revises:
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE app_user (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            idp_subject   text NOT NULL UNIQUE,
            username      text NOT NULL,          -- no e-mail or name: data minimisation
            first_seen_at timestamptz NOT NULL DEFAULT now(),
            last_seen_at  timestamptz NOT NULL DEFAULT now()
        );

        -- Synced from the deployment package's roles.yaml at startup.
        CREATE TABLE role (
            name        text PRIMARY KEY,
            description text NOT NULL DEFAULT ''
        );

        -- Metadata only: message content is never stored (D12).
        CREATE TABLE conversation (
            id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id          uuid NOT NULL REFERENCES app_user (id),
            created_at       timestamptz NOT NULL DEFAULT now(),
            last_activity_at timestamptz NOT NULL DEFAULT now(),
            turn_count       integer NOT NULL DEFAULT 0
        );
        CREATE INDEX conversation_user_idx ON conversation (user_id, last_activity_at DESC);

        -- Redacted by default (architecture §6.10): identifiers, decisions and keyed
        -- hashes only. prev_hash/hash are filled by the tamper-evident chain in M5.
        CREATE TABLE audit_event (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ts              timestamptz NOT NULL DEFAULT now(),
            request_id      uuid,
            conversation_id uuid,
            user_id         uuid REFERENCES app_user (id),
            event_type      text NOT NULL,
            resource        text,
            decision        text NOT NULL DEFAULT 'na' CHECK (decision IN ('allow', 'deny', 'na')),
            reason          text,
            details         jsonb NOT NULL DEFAULT '{}'::jsonb,
            content_hmac    text,
            prev_hash       text,
            hash            text
        );
        CREATE INDEX audit_event_request_idx ON audit_event (request_id);
        CREATE INDEX audit_event_user_ts_idx ON audit_event (user_id, ts);
        CREATE INDEX audit_event_type_ts_idx ON audit_event (event_type, ts);

        -- Defence in depth on top of the grants below. Not immutability: the owner or a
        -- superuser can still drop the trigger. The M5 hash chain makes that detectable.
        CREATE FUNCTION audit_event_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_event is append-only';
        END;
        $$;
        CREATE TRIGGER audit_event_no_update_delete
            BEFORE UPDATE OR DELETE ON audit_event
            FOR EACH ROW EXECUTE FUNCTION audit_event_append_only();
        CREATE TRIGGER audit_event_no_truncate
            BEFORE TRUNCATE ON audit_event
            FOR EACH STATEMENT EXECUTE FUNCTION audit_event_append_only();

        -- Explicit grants for the runtime role (default privileges give it full DML).
        REVOKE ALL ON audit_event FROM byon_app;
        GRANT SELECT, INSERT ON audit_event TO byon_app;
        REVOKE ALL ON alembic_version FROM byon_app;
        GRANT SELECT ON alembic_version TO byon_app;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE audit_event;
        DROP FUNCTION audit_event_append_only();
        DROP TABLE conversation;
        DROP TABLE role;
        DROP TABLE app_user;
        """
    )

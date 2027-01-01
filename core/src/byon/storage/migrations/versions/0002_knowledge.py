"""Collections, documents and chunks for hybrid retrieval (architecture §5.2, M2).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- Synced from the deployment package's collections.yaml.
        CREATE TABLE collection (
            name           text PRIMARY KEY,
            description    text NOT NULL DEFAULT '',
            classification text NOT NULL CHECK (classification IN ('internal', 'restricted'))
        );

        CREATE TABLE document (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            collection    text NOT NULL REFERENCES collection (name),
            source_path   text NOT NULL,
            doc_ref       text NOT NULL,
            title         text NOT NULL,
            version       text NOT NULL DEFAULT '',
            content_sha256 text NOT NULL,
            chunk_count   integer NOT NULL DEFAULT 0,
            ingested_at   timestamptz NOT NULL DEFAULT now(),
            UNIQUE (collection, source_path)
        );

        -- collection is denormalised so the ACL filter and the vector search are one
        -- indexed query (architecture §5.2).
        CREATE TABLE chunk (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id  uuid NOT NULL REFERENCES document (id) ON DELETE CASCADE,
            collection   text NOT NULL REFERENCES collection (name),
            ordinal      integer NOT NULL,
            doc_title    text NOT NULL,  -- denormalised so keyword search covers the title
            section      text NOT NULL,
            content      text NOT NULL,
            content_tsv  tsvector
                GENERATED ALWAYS AS (
                    to_tsvector('english', doc_title || ' ' || section || ' ' || content)
                ) STORED,
            embedding    vector(768) NOT NULL,
            token_count  integer NOT NULL
        );
        CREATE INDEX chunk_collection_idx ON chunk (collection);
        CREATE INDEX chunk_tsv_idx ON chunk USING gin (content_tsv);
        CREATE INDEX chunk_embedding_idx ON chunk USING hnsw (embedding vector_cosine_ops);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE chunk; DROP TABLE document; DROP TABLE collection;")

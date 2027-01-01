# ADR 0006: pgvector with Postgres full-text search

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D6

## Context
Retrieval must be filtered by document permissions. The corpus is thousands of chunks, not millions.

## Decision
Chunks and embeddings live in Postgres (pgvector HNSW). Retrieval is hybrid (vector + full-text, reciprocal rank fusion), with the collection ACL filter in the same SQL query.

## Consequences
One datastore, transactional ingestion, ACL filtering in SQL. Qdrant stays available behind a `VectorStore` interface if scale requires it.

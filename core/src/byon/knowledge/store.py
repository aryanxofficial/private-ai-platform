"""Knowledge storage and hybrid retrieval in Postgres (pgvector + full-text, D6)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from byon.config.deployment import CollectionSpec
from byon.knowledge.chunking import ParsedDocument

# Reciprocal rank fusion of a vector ranking and a keyword ranking, both pre-filtered by
# the caller's collections in the same statement.
#
# Keyword candidates match ANY content term of the question (ranked by coverage), but a
# keyword-only candidate qualifies only if it matches at least two of the question's
# terms (one if the question has a single term). A semantically close chunk qualifies on
# its own. If nothing qualifies, nothing is returned and no answer is generated.
SEARCH = text(
    """
    WITH qterms AS (
        SELECT lx
        FROM unnest(tsvector_to_array(to_tsvector('english', :query))) AS lx
        WHERE lx ~ '^[a-z0-9]+$'
    ),
    vec AS (
        SELECT id,
               row_number() OVER (ORDER BY embedding <=> CAST(:qvec AS vector)) AS rnk,
               1 - (embedding <=> CAST(:qvec AS vector)) AS sim
        FROM chunk
        WHERE collection = ANY(:collections)
        ORDER BY embedding <=> CAST(:qvec AS vector)
        LIMIT 20
    ),
    kw AS (
        SELECT c.id,
               (SELECT count(*) FROM qterms
                WHERE c.content_tsv @@ to_tsquery('english', qterms.lx)) AS matched
        FROM chunk c
        WHERE c.collection = ANY(:collections)
          AND EXISTS (SELECT 1 FROM qterms WHERE c.content_tsv @@ to_tsquery('english', qterms.lx))
    ),
    fts AS (
        SELECT id, matched, row_number() OVER (ORDER BY matched DESC, id) AS rnk
        FROM kw
        ORDER BY matched DESC
        LIMIT 20
    ),
    fused AS (
        SELECT coalesce(vec.id, fts.id) AS id,
               coalesce(1.0 / (60 + vec.rnk), 0) + coalesce(1.0 / (60 + fts.rnk), 0) AS score,
               vec.sim,
               coalesce(fts.matched, 0) AS matched
        FROM vec FULL OUTER JOIN fts ON vec.id = fts.id
    )
    SELECT c.id, d.doc_ref, d.title, c.section, c.content, c.collection,
           round(f.score::numeric, 5) AS score,
           round(coalesce(f.sim, 0)::numeric, 3) AS similarity,
           f.matched >= least(2, (SELECT count(*) FROM qterms)) AND f.matched > 0 AS keyword_match
    FROM fused f
    JOIN chunk c ON c.id = f.id
    JOIN document d ON d.id = c.document_id
    WHERE coalesce(f.sim, 0) >= :min_sim
       OR (f.matched > 0 AND f.matched >= least(2, (SELECT count(*) FROM qterms)))
    ORDER BY f.score DESC
    LIMIT :k
    """
)

UPSERT_COLLECTION = text(
    """
    INSERT INTO collection (name, description, classification) VALUES (:n, :d, :c)
    ON CONFLICT (name) DO UPDATE
    SET description = EXCLUDED.description, classification = EXCLUDED.classification
    """
)
CURRENT_SHA = text("SELECT content_sha256 FROM document WHERE collection = :c AND source_path = :p")
UPSERT_DOCUMENT = text(
    """
    INSERT INTO document
        (collection, source_path, doc_ref, title, version, content_sha256, chunk_count)
    VALUES (:c, :p, :r, :t, :v, :s, :n)
    ON CONFLICT (collection, source_path) DO UPDATE
    SET doc_ref = EXCLUDED.doc_ref, title = EXCLUDED.title, version = EXCLUDED.version,
        content_sha256 = EXCLUDED.content_sha256, chunk_count = EXCLUDED.chunk_count,
        ingested_at = now()
    RETURNING id
    """
)
INSERT_CHUNK = text(
    """
    INSERT INTO chunk
        (document_id, collection, ordinal, doc_title, section, content, embedding, token_count)
    VALUES (:d, :c, :o, :dt, :s, :t, CAST(:e AS vector), :n)
    """
)
REMOVE_MISSING = text(
    """
    DELETE FROM document WHERE collection = :c AND NOT (source_path = ANY(:p))
    RETURNING doc_ref
    """
)

COLUMNS = [
    "chunk_id",
    "doc_ref",
    "title",
    "section",
    "content",
    "collection",
    "score",
    "similarity",
    "keyword_match",
]


def vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


class KnowledgeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def sync_collections(self, collections: Mapping[str, CollectionSpec]) -> None:
        async with self._engine.begin() as conn:
            for name, spec in collections.items():
                await conn.execute(
                    UPSERT_COLLECTION, {"n": name, "d": spec.description, "c": spec.classification}
                )

    async def current_sha(self, collection: str, path: str) -> str | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(CURRENT_SHA, {"c": collection, "p": path})).one_or_none()
        return row[0] if row else None

    async def replace_document(
        self, collection: str, path: str, doc: ParsedDocument, vectors: list[list[float]]
    ) -> None:
        """New version of a document and all its chunks, in one transaction."""
        async with self._engine.begin() as conn:
            doc_id = (
                await conn.execute(
                    UPSERT_DOCUMENT,
                    {
                        "c": collection,
                        "p": path,
                        "r": doc.doc_ref,
                        "t": doc.title,
                        "v": doc.version,
                        "s": doc.sha256,
                        "n": len(doc.chunks),
                    },
                )
            ).scalar_one()
            await conn.execute(text("DELETE FROM chunk WHERE document_id = :d"), {"d": doc_id})
            await conn.execute(
                INSERT_CHUNK,
                [
                    {
                        "d": doc_id,
                        "c": collection,
                        "o": i,
                        "dt": doc.title,
                        "s": section,
                        "t": content,
                        "e": vector_literal(vec),
                        "n": len(content) // 4 + 1,
                    }
                    for i, ((section, content), vec) in enumerate(
                        zip(doc.chunks, vectors, strict=True)
                    )
                ],
            )

    async def remove_missing(self, collection: str, present: list[str]) -> list[str]:
        async with self._engine.begin() as conn:
            rows = await conn.execute(REMOVE_MISSING, {"c": collection, "p": present})
            return [r[0] for r in rows]

    async def search(
        self, query: str, query_vec: list[float], collections: list[str], k: int, min_sim: float
    ) -> list[list[Any]]:
        if not collections:
            raise ValueError("search requires an explicit, non-empty collection allowlist")
        async with self._engine.connect() as conn, conn.begin():
            # Keep HNSW recall high under the collection filter (pgvector >= 0.8).
            await conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
            rows = await conn.execute(
                SEARCH,
                {
                    "qvec": vector_literal(query_vec),
                    "query": query,
                    "collections": collections,
                    "k": k,
                    "min_sim": min_sim,
                },
            )
            return [
                [str(r[0]), r[1], r[2], r[3], r[4], r[5], float(r[6]), float(r[7]), bool(r[8])]
                for r in rows
            ]

"""Ingest the deployment package's documents: ``python -m byon.knowledge.ingest``.

Idempotent: unchanged files (same SHA-256) are skipped, changed ones are re-chunked and
re-embedded in one transaction, and documents whose files were removed are deleted.
Every change is audited (architecture §4.4).
"""

from __future__ import annotations

import asyncio
import sys

import httpx

from byon.audit.events import AuditEvent
from byon.audit.writer import AuditWriter
from byon.config.deployment import load_deployment
from byon.config.settings import Settings
from byon.knowledge.chunking import DocumentFormatError, parse_markdown
from byon.knowledge.store import KnowledgeStore
from byon.llm.embeddings import OllamaEmbedder
from byon.storage.db import platform_engine


async def ingest(settings: Settings) -> dict[str, int]:
    deployment = load_deployment(settings.deployment_dir)
    if settings.audit_hmac_key is None:
        raise RuntimeError("BYON_AUDIT_HMAC_KEY_FILE is required: ingestion is audited")
    engine = platform_engine(settings)
    counts = {"ingested": 0, "unchanged": 0, "removed": 0, "rejected": 0}
    try:
        store = KnowledgeStore(engine)
        audit = AuditWriter(engine, settings.audit_hmac_key.get_secret_value().encode())
        await store.sync_collections(deployment.collections)
        async with httpx.AsyncClient(
            base_url=settings.ollama_base_url, timeout=settings.llm_timeout_s
        ) as client:
            embedder = OllamaEmbedder(
                client,
                settings.llm_embed_model,
                settings.embed_doc_prefix,
                settings.embed_query_prefix,
            )
            for name in deployment.collections:
                folder = settings.deployment_dir / "knowledge" / name
                files = sorted(folder.glob("*.md")) if folder.is_dir() else []
                present = [str(f.relative_to(settings.deployment_dir)) for f in files]
                for path, rel in zip(files, present, strict=True):
                    raw = path.read_text(encoding="utf-8")
                    try:
                        doc = parse_markdown(raw)
                    except DocumentFormatError as exc:
                        counts["rejected"] += 1
                        print(f"REJECTED {rel}: {exc}", file=sys.stderr)
                        continue
                    if await store.current_sha(name, rel) == doc.sha256:
                        counts["unchanged"] += 1
                        continue
                    vectors = await embedder.embed_documents(
                        [f"{doc.title}: {section}\n{content}" for section, content in doc.chunks]
                    )
                    await store.replace_document(name, rel, doc, vectors)
                    counts["ingested"] += 1
                    await audit.record(
                        AuditEvent(
                            "document.ingested",
                            resource=f"document:{doc.doc_ref}",
                            decision="allow",
                            details={
                                "collection": name,
                                "chunks": len(doc.chunks),
                                "sha256": doc.sha256,
                            },
                        )
                    )
                    print(f"ingested {rel} ({len(doc.chunks)} chunks)")
                for doc_ref in await store.remove_missing(name, present):
                    counts["removed"] += 1
                    await audit.record(
                        AuditEvent(
                            "document.removed",
                            resource=f"document:{doc_ref}",
                            details={"collection": name},
                        )
                    )
    finally:
        await engine.dispose()
    return counts


def main() -> int:
    counts = asyncio.run(ingest(Settings()))
    print(", ".join(f"{k}: {v}" for k, v in counts.items()))
    return 1 if counts["rejected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

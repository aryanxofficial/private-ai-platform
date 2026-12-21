"""Executor for knowledge tools: embeds the query and runs the hybrid search over the
collections the policy allowed (bound by the platform, never chosen by the model)."""

from __future__ import annotations

import time
from typing import Any, Protocol

from byon.config.deployment import ToolSpec
from byon.domain.results import QueryResult
from byon.knowledge.store import COLUMNS, KnowledgeStore


class Embedder(Protocol):
    async def embed_query(self, text: str) -> list[float]: ...


class KnowledgeExecutor:
    def __init__(self, store: KnowledgeStore, embedder: Embedder, min_similarity: float) -> None:
        self._store = store
        self._embedder = embedder
        self._min_similarity = min_similarity

    async def run(self, tool: ToolSpec, values: dict[str, Any]) -> QueryResult:
        started = time.perf_counter()
        query = str(values["query"])
        vec = await self._embedder.embed_query(query)
        rows = await self._store.search(
            query, vec, list(values["collections"]), tool.top_k, self._min_similarity
        )
        return QueryResult(COLUMNS, rows, False, (time.perf_counter() - started) * 1000)

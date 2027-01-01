"""Embedding client for the local runtime (Ollama /api/embed through the gateway)."""

from __future__ import annotations

import httpx

from byon.llm.provider import LLMUnavailableError

EXPECTED_DIM = 768  # chunk.embedding is vector(768) (migration 0002)


class OllamaEmbedder:
    def __init__(
        self, client: httpx.AsyncClient, model: str, doc_prefix: str = "", query_prefix: str = ""
    ) -> None:
        self._client = client
        self._model = model
        self._doc_prefix = doc_prefix
        self._query_prefix = query_prefix

    async def _embed(self, inputs: list[str]) -> list[list[float]]:
        try:
            resp = await self._client.post(
                "/api/embed", json={"model": self._model, "input": inputs}
            )
            resp.raise_for_status()
            vectors = resp.json()["embeddings"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise LLMUnavailableError(type(exc).__name__) from None
        if len(vectors) != len(inputs) or any(len(v) != EXPECTED_DIM for v in vectors):
            raise LLMUnavailableError("embedding_shape_mismatch")
        return [[float(x) for x in v] for v in vectors]

    async def embed_documents(self, texts: list[str], batch: int = 16) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), batch):
            out.extend(await self._embed([self._doc_prefix + t for t in texts[i : i + batch]]))
        return out

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([self._query_prefix + text]))[0]

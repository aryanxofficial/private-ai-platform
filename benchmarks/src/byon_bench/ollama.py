"""Minimal Ollama client that records the timings the benchmark needs."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

NS = 1e9


@dataclass(frozen=True, slots=True)
class ChatResult:
    content: str
    ttft_s: float | None  # client-side: request sent -> first content token
    total_s: float
    prompt_tokens: int
    prompt_eval_s: float
    output_tokens: int
    eval_s: float
    load_s: float

    @property
    def prefill_tok_s(self) -> float | None:
        return self.prompt_tokens / self.prompt_eval_s if self.prompt_eval_s > 0 else None

    @property
    def gen_tok_s(self) -> float | None:
        return self.output_tokens / self.eval_s if self.eval_s > 0 else None


class OllamaClient:
    def __init__(
        self, base_url: str, timeout_s: float = 300.0, transport: httpx.BaseTransport | None = None
    ):
        self._http = httpx.Client(
            base_url=base_url, timeout=timeout_s, transport=transport, trust_env=False
        )

    def close(self) -> None:
        self._http.close()

    def version(self) -> str:
        return str(self._http.get("/api/version").json().get("version", "unknown"))

    def ps(self) -> list[dict[str, Any]]:
        return list(self._http.get("/api/ps").json().get("models", []))

    def show(self, model: str) -> dict[str, Any]:
        resp = self._http.post("/api/show", json={"model": model})
        resp.raise_for_status()
        return dict(resp.json())

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        options: dict[str, Any],
        fmt: dict[str, Any] | None = None,
        think: bool | None = None,
        keep_alive: str = "30m",
    ) -> ChatResult:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": options,
            "keep_alive": keep_alive,
        }
        if fmt is not None:
            body["format"] = fmt
        if think is not None:
            body["think"] = think
        started = time.perf_counter()
        ttft: float | None = None
        parts: list[str] = []
        final: dict[str, Any] = {}
        with self._http.stream("POST", "/api/chat", json=body) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise RuntimeError(f"ollama error: {chunk['error']}")
                piece = chunk.get("message", {}).get("content", "")
                if piece and ttft is None:
                    ttft = time.perf_counter() - started
                parts.append(piece)
                if chunk.get("done"):
                    final = chunk
        return ChatResult(
            content="".join(parts),
            ttft_s=ttft,
            total_s=time.perf_counter() - started,
            prompt_tokens=int(final.get("prompt_eval_count", 0)),
            prompt_eval_s=final.get("prompt_eval_duration", 0) / NS,
            output_tokens=int(final.get("eval_count", 0)),
            eval_s=final.get("eval_duration", 0) / NS,
            load_s=final.get("load_duration", 0) / NS,
        )

    def unload(self, model: str) -> None:
        """Evict a model from memory so the next model is measured on its own."""
        self._http.post("/api/chat", json={"model": model, "messages": [], "keep_alive": 0})

    def embed(self, model: str, inputs: list[str], keep_alive: str = "30m") -> tuple[int, float]:
        """Returns (number of vectors, wall seconds)."""
        started = time.perf_counter()
        resp = self._http.post(
            "/api/embed", json={"model": model, "input": inputs, "keep_alive": keep_alive}
        )
        resp.raise_for_status()
        return len(resp.json().get("embeddings", [])), time.perf_counter() - started

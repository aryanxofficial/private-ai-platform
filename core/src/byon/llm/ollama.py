"""Ollama adapter, reached only through the gateway's allowlisted /api/chat route."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from byon.llm.provider import GenerationOptions, LLMUnavailableError, Message


class OllamaProvider:
    def __init__(self, client: httpx.AsyncClient, model: str, think: bool | None = None) -> None:
        self._client = client
        self._model = model
        self._think = think

    def _body(
        self, messages: list[Message], options: GenerationOptions, stream: bool
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": stream,
            "options": {
                "num_ctx": options.num_ctx,
                "num_predict": options.max_tokens,
                "temperature": options.temperature,
            },
        }
        if self._think is not None:
            body["think"] = self._think
        return body

    async def chat_json(
        self, messages: list[Message], schema: dict[str, Any], options: GenerationOptions
    ) -> str:
        body = self._body(messages, options, stream=False) | {"format": schema}
        try:
            resp = await self._client.post("/api/chat", json=body)
            resp.raise_for_status()
            return str(resp.json()["message"]["content"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise LLMUnavailableError(type(exc).__name__) from None

    async def stream_chat(
        self, messages: list[Message], options: GenerationOptions
    ) -> AsyncIterator[str]:
        try:
            async with self._client.stream(
                "POST", "/api/chat", json=self._body(messages, options, True)
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise LLMUnavailableError("runtime_error")
                    if piece := chunk.get("message", {}).get("content"):
                        yield piece
                    if chunk.get("done"):
                        return
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMUnavailableError(type(exc).__name__) from None

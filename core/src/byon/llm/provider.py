"""LLM provider interface and the model allowlist (architecture §3.1, §7)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Collection
from dataclasses import dataclass
from typing import Any, Protocol

Message = dict[str, str]


class LLMUnavailableError(RuntimeError):
    """The runtime could not be reached or returned an error."""


class ModelNotAllowedError(ValueError):
    """The configured model is not on the allowlist (e.g. a remote/cloud model)."""


@dataclass(frozen=True, slots=True)
class GenerationOptions:
    num_ctx: int
    max_tokens: int
    temperature: float = 0.0


class LLMProvider(Protocol):
    async def chat_json(
        self, messages: list[Message], schema: dict[str, Any], options: GenerationOptions
    ) -> str:
        """Complete with output constrained to ``schema``; returns the raw JSON text."""
        ...

    def stream_chat(
        self, messages: list[Message], options: GenerationOptions
    ) -> AsyncIterator[str]:
        """Stream answer text."""
        ...


def check_model_allowed(model: str, allowlist: Collection[str]) -> None:
    """Inference must stay local: only explicitly allowed tags, and never remote-backed
    ones such as Ollama's ``*-cloud`` models, whatever the allowlist says."""
    if "cloud" in model.lower().split(":")[-1] or model.lower().endswith("-cloud"):
        raise ModelNotAllowedError(f"remote-backed model refused: {model}")
    if model not in allowlist:
        raise ModelNotAllowedError(f"model not on the allowlist: {model}")

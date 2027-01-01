"""Readiness check for the LLM runtime.

Not required for readiness: the platform still serves health, admin and auth routes
when the model runtime is down, and chat requests fail with a clear error instead.
"""

from __future__ import annotations

import httpx

from byon.config.settings import Settings
from byon.domain.health import CheckResult, CheckStatus


async def check_llm_runtime(settings: Settings, client: httpx.AsyncClient) -> CheckResult:
    try:
        response = await client.get(f"{settings.ollama_base_url}/api/version")
    except httpx.HTTPError:
        return CheckResult(
            "llm_runtime", CheckStatus.UNAVAILABLE, required=False, reason="unreachable"
        )
    if response.status_code != httpx.codes.OK:
        return CheckResult(
            "llm_runtime",
            CheckStatus.UNAVAILABLE,
            required=False,
            reason=f"http_{response.status_code}",
        )
    return CheckResult("llm_runtime", CheckStatus.OK, required=False)

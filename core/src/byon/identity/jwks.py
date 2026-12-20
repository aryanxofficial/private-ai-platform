"""Async JWKS cache.

Keys are fetched from the IdP's *internal* JWKS URL (architecture §6.2). An unknown
``kid`` triggers at most one refresh per ``min_refresh_s``, so tokens with random key
IDs can't turn the API into a request amplifier against the IdP.
"""

from __future__ import annotations

import asyncio
import time

import httpx
import jwt
from jwt import PyJWK

ALLOWED_KEY_TYPES = frozenset({"RSA", "EC"})


class JwksUnavailableError(RuntimeError):
    """The key set could not be fetched or parsed."""


class JwksCache:
    def __init__(self, url: str, client: httpx.AsyncClient, min_refresh_s: float = 30.0) -> None:
        self._url = url
        self._client = client
        self._min_refresh_s = min_refresh_s
        self._keys: dict[str, PyJWK] = {}
        self._last_fetch = float("-inf")
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        self._last_fetch = time.monotonic()
        try:
            resp = await self._client.get(self._url)
            resp.raise_for_status()
            entries = resp.json().get("keys", [])
        except (httpx.HTTPError, ValueError) as exc:
            raise JwksUnavailableError("jwks fetch failed") from exc
        keys: dict[str, PyJWK] = {}
        for entry in entries:
            # Only signing keys of asymmetric types; never accept symmetric ("oct") keys.
            if entry.get("use", "sig") != "sig" or entry.get("kty") not in ALLOWED_KEY_TYPES:
                continue
            if "kid" not in entry:
                continue
            try:
                keys[entry["kid"]] = PyJWK(entry)
            except jwt.PyJWKError:
                continue
        self._keys = keys

    async def get(self, kid: str) -> PyJWK | None:
        if kid in self._keys:
            return self._keys[kid]
        async with self._lock:
            if kid not in self._keys and time.monotonic() - self._last_fetch >= self._min_refresh_s:
                await self._refresh()
        return self._keys.get(kid)

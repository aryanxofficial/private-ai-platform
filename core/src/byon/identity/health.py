"""Readiness check for the identity provider.

Besides reachability, this verifies that the issuer advertised to the API equals the
configured public issuer. A mismatch is the classic Keycloak-in-Docker failure, and
would make every token fail validation (architecture §6.2).
"""

from __future__ import annotations

import httpx

from byon.config.settings import Settings
from byon.domain.health import CheckResult, CheckStatus


async def check_identity_provider(settings: Settings, client: httpx.AsyncClient) -> CheckResult:
    name = "identity_provider"
    discovery_url = f"{settings.oidc_internal_base_url}/.well-known/openid-configuration"
    try:
        discovery = await client.get(discovery_url)
        if discovery.status_code != httpx.codes.OK:
            return CheckResult(name, CheckStatus.ERROR, reason="discovery_failed")
        if discovery.json().get("issuer") != settings.oidc_issuer:
            return CheckResult(name, CheckStatus.ERROR, reason="issuer_mismatch")
        jwks = await client.get(settings.oidc_jwks_url)
        if jwks.status_code != httpx.codes.OK or not jwks.json().get("keys"):
            return CheckResult(name, CheckStatus.ERROR, reason="jwks_unavailable")
    except (httpx.HTTPError, ValueError):
        return CheckResult(name, CheckStatus.ERROR, reason="unreachable")
    return CheckResult(name, CheckStatus.OK)

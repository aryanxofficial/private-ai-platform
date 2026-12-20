"""Application factory. Run with: ``uvicorn --factory byon.api.app:create_app``."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

import byon
from byon.api.health import ReadinessCheck
from byon.api.health import router as health_router
from byon.api.me import router as me_router
from byon.api.middleware import RequestContextMiddleware
from byon.audit.logging import configure_logging
from byon.config.deployment import DeploymentConfig, load_deployment
from byon.config.settings import Settings
from byon.domain.health import CheckResult
from byon.identity.health import check_identity_provider
from byon.identity.jwks import JwksCache
from byon.identity.tokens import TokenPolicy, TokenValidator, parse_allowed_clients
from byon.llm.health import check_llm_runtime
from byon.storage.health import check_platform_db


def _default_checks(settings: Settings, client: httpx.AsyncClient) -> list[ReadinessCheck]:
    async def platform_db() -> CheckResult:
        return await check_platform_db(settings)

    async def identity_provider() -> CheckResult:
        return await check_identity_provider(settings, client)

    async def llm_runtime() -> CheckResult:
        return await check_llm_runtime(settings, client)

    for fn, name in (
        (platform_db, "platform_db"),
        (identity_provider, "identity_provider"),
        (llm_runtime, "llm_runtime"),
    ):
        fn.check_name = name  # type: ignore[attr-defined]
    return [platform_db, identity_provider, llm_runtime]


def create_app(
    settings: Settings | None = None,
    readiness_checks: Sequence[ReadinessCheck] | None = None,
    deployment: DeploymentConfig | None = None,
    jwks_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level, settings.log_format)
    deployment = deployment or load_deployment(settings.deployment_dir)
    token_policy = TokenPolicy(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        allowed_clients=parse_allowed_clients(settings.oidc_allowed_clients),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with (
            httpx.AsyncClient(timeout=settings.readiness_timeout_s) as client,
            httpx.AsyncClient(timeout=5.0, transport=jwks_transport) as jwks_client,
        ):
            app.state.token_validator = TokenValidator(
                token_policy, JwksCache(settings.oidc_jwks_url, jwks_client), deployment.identity
            )
            app.state.readiness_checks = (
                list(readiness_checks)
                if readiness_checks is not None
                else _default_checks(settings, client)
            )
            app.state.check_timeout_s = settings.readiness_timeout_s
            yield

    app = FastAPI(
        title="BYON Core API",
        version=byon.__version__,
        lifespan=lifespan,
        docs_url="/docs" if settings.env == "dev" else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.deployment = deployment
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health_router)
    app.include_router(me_router)
    return app

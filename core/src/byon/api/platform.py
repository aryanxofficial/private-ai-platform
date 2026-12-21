"""Runtime services the routes depend on, built once per app.

Tests substitute fakes through ``create_app(platform_factory=...)``; production builds the
real ones from settings. Keeping construction here keeps the routes free of wiring.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Protocol

import httpx

from byon.audit.events import AuditEvent
from byon.audit.writer import AuditWriter
from byon.config.deployment import DeploymentConfig
from byon.config.settings import Settings
from byon.identity.jwks import JwksCache
from byon.identity.tokens import TokenPolicy, TokenValidator, parse_allowed_clients
from byon.llm.ollama import OllamaProvider
from byon.llm.provider import check_model_allowed
from byon.orchestrator.pipeline import ChatLimits, Orchestrator
from byon.storage.conversations import Conversation, ConversationStore
from byon.storage.db import platform_engine
from byon.storage.users import UserDirectory, sync_roles
from byon.tools.registry import ToolRegistry
from byon.tools.service import ToolService
from byon.tools.sql_executor import SqlExecutor


class Users(Protocol):
    async def ensure(self, subject: str, username: str) -> uuid.UUID: ...


class Audit(Protocol):
    async def record(self, *events: AuditEvent) -> None: ...


class Conversations(Protocol):
    async def create(self, user_id: uuid.UUID) -> Conversation: ...
    async def get_owned(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> Conversation | None: ...
    async def touch(self, conversation_id: uuid.UUID) -> None: ...


@dataclass(frozen=True, slots=True)
class Platform:
    tokens: TokenValidator
    users: Users
    audit: Audit
    conversations: Conversations
    tools: ToolService
    orchestrator: Orchestrator


PlatformFactory = Callable[[Settings, DeploymentConfig], AbstractAsyncContextManager[Platform]]


def token_validator(
    settings: Settings, deployment: DeploymentConfig, client: httpx.AsyncClient
) -> TokenValidator:
    policy = TokenPolicy(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        allowed_clients=parse_allowed_clients(settings.oidc_allowed_clients),
    )
    return TokenValidator(policy, JwksCache(settings.oidc_jwks_url, client), deployment.identity)


@asynccontextmanager
async def build_platform(
    settings: Settings, deployment: DeploymentConfig
) -> AsyncIterator[Platform]:
    if settings.audit_hmac_key is None:
        raise RuntimeError("BYON_AUDIT_HMAC_KEY_FILE is required: audit cannot be disabled")
    registry = ToolRegistry(deployment)  # validates every tool's SQL; fails fast
    check_model_allowed(settings.llm_chat_model, parse_allowed_clients(settings.llm_allowed_models))
    engine = platform_engine(settings)
    executor = SqlExecutor(deployment.connections, settings.secrets_dir)
    try:
        await sync_roles(engine, {n: r.description for n, r in deployment.roles.items()})
        audit = AuditWriter(engine, settings.audit_hmac_key.get_secret_value().encode())
        tools = ToolService(registry, executor, audit, deployment.roles)
        async with (
            httpx.AsyncClient(timeout=5.0) as jwks_client,
            httpx.AsyncClient(
                base_url=settings.ollama_base_url, timeout=settings.llm_timeout_s
            ) as llm_client,
        ):
            yield Platform(
                tokens=token_validator(settings, deployment, jwks_client),
                users=UserDirectory(engine),
                audit=audit,
                conversations=ConversationStore(engine),
                tools=tools,
                orchestrator=Orchestrator(
                    OllamaProvider(llm_client, settings.llm_chat_model, settings.llm_think),
                    tools,
                    audit,
                    deployment.assistant,
                    limits_from(settings),
                ),
            )
    finally:
        await executor.close()
        await engine.dispose()


def limits_from(settings: Settings) -> ChatLimits:
    return ChatLimits(
        settings.llm_num_ctx, settings.llm_plan_max_tokens, settings.llm_answer_max_tokens
    )

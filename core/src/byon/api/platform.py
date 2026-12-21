"""Runtime services the routes depend on, built once per app.

Tests substitute fakes through ``create_app(platform_factory=...)``; production builds the
real ones from settings. Keeping construction here keeps the routes free of wiring.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import structlog

from byon.audit.events import AuditEvent
from byon.audit.writer import AuditWriter
from byon.config.deployment import DeploymentConfig, ToolSpec
from byon.config.settings import Settings
from byon.domain.results import QueryResult
from byon.identity.jwks import JwksCache
from byon.identity.tokens import TokenPolicy, TokenValidator, parse_allowed_clients
from byon.integrations.mcp_client import McpExecutor
from byon.knowledge.retriever import KnowledgeExecutor
from byon.knowledge.store import KnowledgeStore
from byon.llm.embeddings import OllamaEmbedder
from byon.llm.ollama import OllamaProvider
from byon.llm.provider import check_model_allowed
from byon.orchestrator.pipeline import ChatLimits, Orchestrator
from byon.storage.conversations import Conversation, ConversationStore
from byon.storage.db import platform_engine
from byon.storage.users import UserDirectory, sync_roles
from byon.tools.registry import ToolRegistry
from byon.tools.service import ToolService
from byon.tools.sql_executor import SqlExecutor

log = structlog.get_logger(__name__)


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


class DispatchExecutor:
    """Routes a tool call to the executor for its source (SQL, knowledge or MCP)."""

    def __init__(self, sql: SqlExecutor, knowledge: KnowledgeExecutor, mcp: McpExecutor) -> None:
        self._sql = sql
        self._knowledge = knowledge
        self._mcp = mcp

    def available(self, tool: ToolSpec) -> bool:
        return self._mcp.available(tool) if tool.source == "mcp" else True

    async def run(self, tool: ToolSpec, values: dict[str, Any]) -> QueryResult:
        if tool.source == "knowledge":
            return await self._knowledge.run(tool, values)
        if tool.source == "mcp":
            return await self._mcp.run(tool, values)
        return await self._sql.run(tool, values)


async def verify_integrations(mcp: McpExecutor, audit: Audit, interval_s: float) -> None:
    """Re-checks MCP schema pins in the background; audits every change of status."""
    last: dict[str, str] = {}
    while True:
        status = await mcp.verify()
        changed = {k: v for k, v in status.items() if last.get(k) != v}
        if changed:
            log.info("mcp.verified", tools=changed)
            with contextlib.suppress(Exception):  # the audit writer logs its own failures
                await audit.record(
                    AuditEvent(
                        "integration.verified",
                        resource="mcp",
                        decision="na",
                        reason="status_changed",
                        details={"tools": changed},
                    )
                )
        last = status
        await asyncio.sleep(interval_s)


@asynccontextmanager
async def build_platform(
    settings: Settings, deployment: DeploymentConfig
) -> AsyncIterator[Platform]:
    if settings.audit_hmac_key is None:
        raise RuntimeError("BYON_AUDIT_HMAC_KEY_FILE is required: audit cannot be disabled")
    registry = ToolRegistry(deployment)  # validates every tool's SQL; fails fast
    check_model_allowed(settings.llm_chat_model, parse_allowed_clients(settings.llm_allowed_models))
    engine = platform_engine(settings)
    sql = SqlExecutor(deployment.connections, settings.secrets_dir)
    try:
        await sync_roles(engine, {n: r.description for n, r in deployment.roles.items()})
        await KnowledgeStore(engine).sync_collections(deployment.collections)
        audit = AuditWriter(engine, settings.audit_hmac_key.get_secret_value().encode())
        async with (
            httpx.AsyncClient(timeout=5.0) as jwks_client,
            httpx.AsyncClient(
                base_url=settings.ollama_base_url, timeout=settings.llm_timeout_s
            ) as llm_client,
        ):
            embedder = OllamaEmbedder(
                llm_client,
                settings.llm_embed_model,
                settings.embed_doc_prefix,
                settings.embed_query_prefix,
            )
            knowledge = KnowledgeExecutor(
                KnowledgeStore(engine), embedder, settings.knowledge_min_similarity
            )
            mcp = McpExecutor(deployment.mcp_servers, registry, settings.secrets_dir)
            tools = ToolService(
                registry, DispatchExecutor(sql, knowledge, mcp), audit, deployment.roles
            )
            verifier = (
                asyncio.create_task(verify_integrations(mcp, audit, settings.mcp_verify_interval_s))
                if deployment.mcp_servers
                else None
            )
            try:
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
                if verifier is not None:
                    verifier.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await verifier
    finally:
        await sql.close()
        await engine.dispose()


def limits_from(settings: Settings) -> ChatLimits:
    return ChatLimits(
        settings.llm_num_ctx, settings.llm_plan_max_tokens, settings.llm_answer_max_tokens
    )

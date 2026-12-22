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
from datetime import timedelta
from typing import Any, Protocol

import httpx
import structlog

from byon.audit.chain import CheckpointStore
from byon.audit.events import AuditEvent
from byon.audit.writer import AuditWriter
from byon.config.deployment import DeploymentConfig, PayloadRetention, ToolSpec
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
from byon.storage.admin import AdminReader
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

    @property
    def retains_payloads(self) -> bool: ...

    async def read_payload(self, event_id: int) -> str | None: ...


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
    admin: AdminReader | None = None
    checkpoints: CheckpointStore | None = None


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


async def checkpoint_audit(writer: AuditWriter, store: CheckpointStore, interval_s: float) -> None:
    """Writes the audit chain head to the checkpoint store whenever it has moved."""
    last = store.last()
    last_id = last.event_id if last else None
    while True:
        try:
            last_id = await writer.checkpoint(store, last_id)
        except Exception:
            log.warning("audit.checkpoint_failed")
        await asyncio.sleep(interval_s)


RETENTION_EVENT = "config.payload_retention_changed"


async def record_retention_state(audit: AuditWriter, retention: PayloadRetention) -> None:
    """Audits every change of the payload-retention setting, including the first start."""
    state = {
        "enabled": retention.enabled,
        "retention_days": retention.retention_days,
        "justification": retention.justification,
    }
    if await audit.last_details(RETENTION_EVENT) != state:
        await audit.record(
            AuditEvent(RETENTION_EVENT, resource="config", decision="na", details=state)
        )
    if retention.enabled:
        log.warning("audit.payload_retention_enabled", retention_days=retention.retention_days)


def checkpoint_store(settings: Settings) -> CheckpointStore | None:
    if settings.audit_checkpoint_path is None:
        return None
    if settings.audit_checkpoint_key is None:
        raise RuntimeError("BYON_AUDIT_CHECKPOINT_KEY_FILE is required with a checkpoint path")
    return CheckpointStore(
        settings.audit_checkpoint_path, settings.audit_checkpoint_key.get_secret_value().encode()
    )


@asynccontextmanager
async def build_platform(
    settings: Settings, deployment: DeploymentConfig
) -> AsyncIterator[Platform]:
    if settings.audit_hmac_key is None:
        raise RuntimeError("BYON_AUDIT_HMAC_KEY_FILE is required: audit cannot be disabled")
    registry = ToolRegistry(deployment)  # validates every tool's SQL; fails fast
    check_model_allowed(settings.llm_chat_model, parse_allowed_clients(settings.llm_allowed_models))
    store = checkpoint_store(settings)
    engine = platform_engine(settings)
    sql = SqlExecutor(deployment.connections, settings.secrets_dir)
    try:
        await sync_roles(engine, {n: r.description for n, r in deployment.roles.items()})
        await KnowledgeStore(engine).sync_collections(deployment.collections)
        retention = deployment.audit.payload_retention
        audit = AuditWriter(
            engine,
            settings.audit_hmac_key.get_secret_value().encode(),
            timedelta(days=retention.retention_days)
            if retention.enabled and retention.retention_days
            else None,
        )
        await record_retention_state(audit, retention)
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
            background = (
                [
                    asyncio.create_task(
                        checkpoint_audit(audit, store, settings.audit_checkpoint_interval_s)
                    )
                ]
                if store is not None
                else []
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
                    admin=AdminReader(engine),
                    checkpoints=store,
                )
            finally:
                for task in [*background, *([verifier] if verifier else [])]:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                if store is not None:
                    with contextlib.suppress(Exception):
                        await audit.checkpoint(store, None)  # final head on shutdown
    finally:
        await sql.close()
        await engine.dispose()


def limits_from(settings: Settings) -> ChatLimits:
    return ChatLimits(
        settings.llm_num_ctx, settings.llm_plan_max_tokens, settings.llm_answer_max_tokens
    )

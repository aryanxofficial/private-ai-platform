"""The single gate every tool call goes through: authorise -> validate -> bind -> execute
-> audit (architecture §3.3). The orchestrator and the tool API both use it."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import ValidationError

from byon.audit.events import AuditEvent
from byon.config.deployment import RoleSpec, ToolSpec
from byon.domain.principal import Principal
from byon.policy.tools import (
    authorize_tool,
    bound_values,
    masked_columns,
    resolve_scope,
    visible_tools,
)
from byon.tools.masking import apply_masks
from byon.tools.registry import ToolRegistry
from byon.tools.sql_executor import QueryResult, ToolExecutionError


class AuditSink(Protocol):
    async def record(self, *events: AuditEvent) -> None: ...


class Executor(Protocol):
    async def run(self, tool: ToolSpec, values: dict[str, Any]) -> QueryResult: ...


@dataclass(frozen=True, slots=True)
class ToolContext:
    principal: Principal
    user_id: uuid.UUID
    request_id: uuid.UUID
    conversation_id: uuid.UUID | None = None


class ToolCallError(Exception):
    """Base for refusals. ``public`` is safe to show the user; ``reason`` is for audit."""

    status = 400
    public = "the request could not be completed"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ToolNotFoundError(ToolCallError):
    status = 404
    public = "unknown tool"


class ToolDeniedError(ToolCallError):
    status = 403
    public = "this request is outside your permissions"


class ToolArgsError(ToolCallError):
    status = 422
    public = "invalid tool arguments"


class ToolFailedError(ToolCallError):
    status = 502
    public = "the data source could not answer"


def audit_args(tool: ToolSpec, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Enum, numeric and boolean values are kept (they're filters, not content). Free-text
    arguments are only *named* in the audit details; their values go into the event's
    keyed hash instead (architecture §6.10)."""
    kept: dict[str, Any] = {}
    free_text: dict[str, str] = {}
    for name, value in args.items():
        if value is None:
            continue
        spec = tool.params[name]
        if spec.type == "string" and spec.enum is None:
            free_text[name] = str(value)
        else:
            kept[name] = value
    if free_text:
        kept["text_args"] = sorted(free_text)
    return kept, (json.dumps(free_text, sort_keys=True) if free_text else None)


class ToolService:
    def __init__(
        self,
        registry: ToolRegistry,
        executor: Executor,
        audit: AuditSink,
        roles: Mapping[str, RoleSpec],
    ) -> None:
        self.registry = registry
        self._executor = executor
        self._audit = audit
        self._roles = roles

    def visible(self, principal: Principal) -> list[ToolSpec]:
        return visible_tools(principal, self.registry, self._roles)

    async def _event(
        self,
        ctx: ToolContext,
        event_type: str,
        tool: str,
        decision: str,
        reason: str,
        details: dict[str, Any] | None = None,
        content: str | None = None,
    ) -> None:
        await self._audit.record(
            AuditEvent(
                event_type,
                request_id=ctx.request_id,
                user_id=ctx.user_id,
                conversation_id=ctx.conversation_id,
                resource=f"tool:{tool}",
                decision=decision,  # type: ignore[arg-type]
                reason=reason,
                details=details or {},
                content=content,
            )
        )

    async def invoke(self, name: str, raw_args: dict[str, Any], ctx: ToolContext) -> QueryResult:
        tool = self.registry.get(name)
        if tool is None:
            await self._event(ctx, "tool.denied", name[:100], "deny", "unknown_tool")
            raise ToolNotFoundError("unknown_tool")

        decision = authorize_tool(ctx.principal, tool, self._roles)
        await self._event(
            ctx, "policy.decision", name, "allow" if decision.allowed else "deny", decision.reason
        )
        if not decision.allowed:
            raise ToolDeniedError(decision.reason)

        try:
            args = self.registry.validate_args(name, raw_args)
        except ValidationError as exc:
            # Locations and error types only: the rejected values may be anything.
            problems = [
                {"field": ".".join(map(str, e["loc"])), "error": e["type"]} for e in exc.errors()
            ][:10]
            await self._event(
                ctx, "tool.rejected", name, "deny", "invalid_args", {"problems": problems}
            )
            raise ToolArgsError("invalid_args") from None

        values = {**args, **bound_values(ctx.principal, tool, self._roles)}
        kept, free_text = audit_args(tool, args)
        try:
            result = await self._executor.run(tool, values)
        except ToolExecutionError as exc:
            await self._event(
                ctx, "tool.failed", name, "allow", exc.reason, {"args": kept}, free_text
            )
            raise ToolFailedError(exc.reason) from None
        masked = masked_columns(ctx.principal, tool, self._roles)
        result = apply_masks(result, {c: tool.column_policies[c].mask for c in masked})
        details: dict[str, Any] = {
            "args": kept,
            "row_count": len(result.rows),
            "truncated": result.truncated,
            "duration_ms": round(result.duration_ms, 1),
        }
        if tool.row_scope:
            scope = resolve_scope(ctx.principal, tool, self._roles)
            details["scope"] = (
                "all"
                if scope and scope.all_rows
                else (f"{tool.row_scope.attribute}={scope.value}" if scope else "none")
            )
        if masked:
            details["masked"] = sorted(masked)
        if tool.source == "knowledge":
            # Which chunks reached the model, by ID only (architecture §6.10).
            if "chunk_id" in result.columns:
                idx = result.columns.index("chunk_id")
                details["chunk_ids"] = [str(r[idx]) for r in result.rows]
            details["collections"] = values["collections"]
        await self._event(ctx, "tool.executed", name, "allow", "ok", details, free_text)
        return result

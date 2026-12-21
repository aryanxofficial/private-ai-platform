"""The bounded request pipeline (architecture §3.1, §4):
guardrails -> plan (LLM) -> validate -> authorise + execute (tool gate) -> answer (LLM).

One planning call, at most three tool calls, one answer call. No loops: tool output can
never trigger more planning, so injected text in data has nowhere to escalate to.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import ValidationError

from byon.audit.events import AuditEvent
from byon.config.deployment import AssistantSpec
from byon.llm.provider import GenerationOptions, LLMProvider, LLMUnavailableError, Message
from byon.orchestrator.plan import Plan, plan_schema
from byon.orchestrator.prompts import answer_messages, estimated_tokens, planner_messages
from byon.tools.service import ToolCallError, ToolContext, ToolDeniedError, ToolService

MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 6
MAX_HISTORY_CHARS = 4800  # ~1,200 tokens: keeps the planner prompt inside a 4K window

OUT_OF_SCOPE = "I can't help with that using the data sources available to you."
NO_TOOLS = "No data sources are available for your role yet."
PLAN_FAILED = "I couldn't work out how to answer that. Try rephrasing the question."
UNAVAILABLE = "The assistant is temporarily unavailable."


class AuditSink(Protocol):
    async def record(self, *events: AuditEvent) -> None: ...


@dataclass(frozen=True, slots=True)
class ChatLimits:
    num_ctx: int = 4096
    plan_max_tokens: int = 256
    answer_max_tokens: int = 300


@dataclass
class _Run:
    ctx: ToolContext
    started: float = field(default_factory=time.perf_counter)
    steps_ok: int = 0
    steps_refused: int = 0
    answer: list[str] = field(default_factory=list)


Event = dict[str, Any]


class GuardrailError(ValueError):
    pass


def clean_history(history: Sequence[Mapping[str, Any]]) -> list[Message]:
    """Client-sent history is untrusted user input (D12): only role + text, only the last
    few turns, length-capped. It can change wording, never permissions."""
    turns: list[Message] = []
    for item in history[-MAX_HISTORY_TURNS:]:
        role = item.get("role")
        text = item.get("text")
        if role in ("user", "assistant") and isinstance(text, str) and text.strip():
            turns.append({"role": str(role), "content": text.strip()[:MAX_MESSAGE_CHARS]})
    while turns and sum(len(t["content"]) for t in turns) > MAX_HISTORY_CHARS:
        turns.pop(0)
    return turns


class Orchestrator:
    def __init__(
        self,
        llm: LLMProvider,
        tools: ToolService,
        audit: AuditSink,
        assistant: AssistantSpec,
        limits: ChatLimits,
    ) -> None:
        self._llm = llm
        self._tools = tools
        self._audit = audit
        self._assistant = assistant
        self._limits = limits

    async def _audit_event(self, run: _Run, event_type: str, **kwargs: Any) -> None:
        await self._audit.record(
            AuditEvent(
                event_type,
                request_id=run.ctx.request_id,
                user_id=run.ctx.user_id,
                conversation_id=run.ctx.conversation_id,
                **kwargs,
            )
        )

    async def _plan(
        self, run: _Run, messages: list[Message], schema: dict[str, Any]
    ) -> Plan | None:
        options = GenerationOptions(self._limits.num_ctx, self._limits.plan_max_tokens)
        for attempt in (1, 2):  # one retry, only for output that doesn't parse
            raw = await self._llm.chat_json(messages, schema, options)
            try:
                return Plan.model_validate_json(raw)
            except ValidationError:
                await self._audit_event(
                    run, "plan.invalid", decision="na", reason=f"attempt_{attempt}"
                )
        return None

    async def handle(
        self, ctx: ToolContext, message: str, history: Sequence[Mapping[str, Any]]
    ) -> AsyncIterator[Event]:
        run = _Run(ctx)
        question = message.strip()
        if not question or len(question) > MAX_MESSAGE_CHARS:
            raise GuardrailError("message must be 1-2000 characters")
        turns = clean_history(history)
        await self._audit_event(
            run,
            "chat.received",
            decision="na",
            details={"message_chars": len(question), "history_turns": len(turns)},
            content=question,
        )
        yield {
            "type": "meta",
            "request_id": str(ctx.request_id),
            "conversation_id": str(ctx.conversation_id),
        }

        visible = self._tools.visible(ctx.principal)
        if not visible:
            yield {"type": "notice", "message": NO_TOOLS}
            await self._finish(run, outcome="no_tools")
            yield {"type": "done"}
            return

        try:
            plan = await self._plan(
                run,
                planner_messages(visible, self._assistant, turns, question),
                plan_schema(visible),
            )
        except LLMUnavailableError as exc:
            await self._audit_event(run, "llm.unavailable", reason=str(exc))
            yield {"type": "error", "message": UNAVAILABLE}
            yield {"type": "done"}
            return
        if plan is None:
            yield {"type": "notice", "message": PLAN_FAILED}
            await self._finish(run, outcome="plan_failed")
            yield {"type": "done"}
            return

        await self._audit_event(
            run,
            "plan.created",
            decision="na",
            reason=plan.outcome,
            details={"steps": [s.tool for s in plan.steps]},
        )
        if plan.outcome == "out_of_scope" or (plan.outcome == "tools" and not plan.steps):
            yield {"type": "notice", "message": OUT_OF_SCOPE}
            await self._finish(run, outcome="out_of_scope")
            yield {"type": "done"}
            return
        if plan.outcome == "clarify":
            text = (
                plan.clarification or "Could you say a little more about what you need?"
            ).strip()
            run.answer.append(text)
            yield {"type": "token", "text": text}
            await self._finish(run, outcome="clarify")
            yield {"type": "done"}
            return

        results: list[dict[str, Any]] = []
        for step in plan.steps:
            try:
                result = await self._tools.invoke(step.tool, step.args, ctx)
            except ToolDeniedError:
                run.steps_refused += 1
                yield {
                    "type": "notice",
                    "message": "Part of this request is outside your permissions.",
                }
                continue
            except ToolCallError as exc:
                run.steps_refused += 1
                yield {
                    "type": "notice",
                    "message": f"One data source could not be used: {exc.public}.",
                }
                continue
            run.steps_ok += 1
            table = {
                "tool": step.tool,
                "columns": result.columns,
                "rows": result.rows,
                "truncated": result.truncated,
            }
            results.append(table)
            yield {"type": "table", **table}

        if results:
            budget = self._limits.num_ctx - self._limits.answer_max_tokens - 64
            messages = answer_messages(self._assistant, question, results, budget)
            if estimated_tokens("".join(m["content"] for m in messages)) > budget:
                yield {
                    "type": "notice",
                    "message": "The results are shown above; they were too large to summarise.",
                }
            else:
                try:
                    options = GenerationOptions(
                        self._limits.num_ctx, self._limits.answer_max_tokens
                    )
                    async for piece in self._llm.stream_chat(messages, options):
                        run.answer.append(piece)
                        yield {"type": "token", "text": piece}
                except LLMUnavailableError as exc:
                    await self._audit_event(run, "llm.unavailable", reason=str(exc))
                    yield {
                        "type": "error",
                        "message": "The summary could not be generated; the data is shown above.",
                    }
        await self._finish(run, outcome="answered" if results else "no_results")
        yield {"type": "done"}

    async def _finish(self, run: _Run, outcome: str) -> None:
        await self._audit_event(
            run,
            "response.completed",
            decision="na",
            reason=outcome,
            details={
                "steps_ok": run.steps_ok,
                "steps_refused": run.steps_refused,
                "duration_ms": round((time.perf_counter() - run.started) * 1000),
                "answer_chars": sum(len(p) for p in run.answer),
            },
            content="".join(run.answer) or None,
        )


def new_request_id() -> uuid.UUID:
    return uuid.uuid4()

"""The bounded request pipeline (architecture §3.1, §4):
guardrails -> plan (LLM) -> validate + check -> authorise + execute (tool gate) -> answer.

One planning call (plus at most one corrective retry), at most three tool calls, and an
answer that is composed from the rows for database tools (D18). The model writes prose
only for tools configured with ``answer_mode: llm``. No loops: tool output can never
trigger more planning, so injected text in data has nowhere to escalate to.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog
from pydantic import ValidationError

from byon.audit.events import AuditEvent
from byon.config.deployment import AssistantSpec, ToolSpec
from byon.llm.provider import GenerationOptions, LLMProvider, LLMUnavailableError, Message
from byon.llm.sanitize import sanitize_stream
from byon.orchestrator.mentions import (
    apply_mentions,
    apply_reroutes,
    document_fallback,
    question_as_search,
)
from byon.orchestrator.plan import Plan, Step, plan_schema
from byon.orchestrator.prompts import (
    answer_messages,
    conservative_tokens,
    correction_message,
    document_messages,
    estimated_tokens,
    planner_messages,
)
from byon.orchestrator.quantities import Quantity, apply_bounded, extract, missing_quantities
from byon.tools.presentation import present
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


log = structlog.get_logger("byon.chat")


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
    # Per-stage latency (M6): milliseconds since start or spent in each stage.
    timings: dict[str, float] = field(default_factory=dict)

    def since_start(self) -> float:
        return (time.perf_counter() - self.started) * 1000

    def add(self, stage: str, since: float) -> None:
        self.timings[stage] = self.timings.get(stage, 0.0) + (time.perf_counter() - since) * 1000


@dataclass(frozen=True, slots=True)
class _PlanResult:
    plan: Plan | None
    unapplied: list[Quantity] = field(default_factory=list)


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

    def _resolved_steps(self, plan: Plan) -> list[tuple[ToolSpec, dict[str, Any]]]:
        out = []
        for step in plan.steps:
            tool = self._tools.registry.get(step.tool)
            if tool is not None:
                out.append((tool, step.args))
        return out

    async def _plan(
        self,
        run: _Run,
        messages: list[Message],
        schema: dict[str, Any],
        quantities: list[Quantity],
        question: str = "",
        visible: Collection[str] = (),
        follow_up: bool = False,
    ) -> _PlanResult:
        """At most two planning calls. The second only happens when the first doesn't
        parse, or doesn't use an amount the question states (checked in code)."""
        options = GenerationOptions(self._limits.num_ctx, self._limits.plan_max_tokens)
        unapplied: list[Quantity] = []
        for attempt in (1, 2):
            raw = await self._llm.chat_json(messages, schema, options)
            try:
                plan = Plan.model_validate_json(raw)
            except ValidationError:
                await self._audit_event(run, "plan.invalid", reason=f"attempt_{attempt}")
                continue
            # Question shape and named values are checked by code where configured.
            if plan.outcome == "tools" and (
                moved := apply_reroutes(question, plan, self._tools.registry, visible)
            ):
                await self._audit_event(
                    run, "plan.corrected", reason="question_shape", details={"steps": moved}
                )
            steps = self._resolved_steps(plan) if plan.outcome == "tools" else []
            if fixed := apply_mentions(question, steps, follow_up):
                await self._audit_event(
                    run, "plan.corrected", reason="named_value", details={"params": fixed}
                )
            if searched := question_as_search(question, steps, follow_up):
                await self._audit_event(
                    run,
                    "plan.corrected",
                    reason="search_uses_question",
                    details={"tools": searched},
                )
            # Amounts with an unambiguous direction are placed by code, not the model.
            if corrected := apply_bounded(quantities, steps):
                await self._audit_event(
                    run, "plan.corrected", reason="bounded_quantity", details={"params": corrected}
                )
            unapplied = missing_quantities(quantities, steps) if steps else []
            if not unapplied:
                return _PlanResult(plan)
            await self._audit_event(
                run,
                "plan.check_failed",
                reason="quantity_not_applied",
                details={"attempt": attempt, "quantities": [q.name for q in unapplied]},
            )
            messages = [*messages, correction_message(unapplied)]
        return _PlanResult(None, unapplied)

    async def handle(
        self, ctx: ToolContext, message: str, history: Sequence[Mapping[str, Any]]
    ) -> AsyncIterator[Event]:
        run = _Run(ctx)
        async for event in self._handle(run, ctx, message, history):
            if event["type"] in ("token", "table", "notice") and "first_output" not in run.timings:
                run.timings["first_output"] = run.since_start()
            yield event

    async def _handle(
        self, run: _Run, ctx: ToolContext, message: str, history: Sequence[Mapping[str, Any]]
    ) -> AsyncIterator[Event]:
        question = message.strip()
        if not question or len(question) > MAX_MESSAGE_CHARS:
            raise GuardrailError("message must be 1-2000 characters")
        turns = clean_history(history)
        await self._audit_event(
            run,
            "chat.received",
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

        quantities = extract(question, self._assistant.quantities)
        # Context-window guard: drop the oldest history first; if the prompt still
        # wouldn't fit with room for the plan, refuse rather than let the runtime
        # truncate it silently.
        limit = self._limits.num_ctx - self._limits.plan_max_tokens - 64
        messages = planner_messages(visible, self._assistant, turns, question, quantities)
        while conservative_tokens(messages) > limit and turns:
            turns = turns[1:]
            messages = planner_messages(visible, self._assistant, turns, question, quantities)
        if conservative_tokens(messages) > limit:
            await self._audit_event(run, "guardrail.context_overflow", reason="planner_prompt")
            yield {
                "type": "error",
                "message": "This request is too long for the assistant. Try a shorter question.",
            }
            yield {"type": "done"}
            return
        planning = time.perf_counter()
        try:
            result = await self._plan(
                run,
                messages,
                plan_schema(visible),
                quantities,
                question,
                {t.name for t in visible},
                follow_up=bool(turns),
            )
            run.add("plan", planning)
        except LLMUnavailableError as exc:
            await self._audit_event(run, "llm.unavailable", reason=str(exc))
            yield {"type": "error", "message": UNAVAILABLE}
            yield {"type": "done"}
            return
        plan = result.plan
        if plan is None:
            if result.unapplied:
                stated = ", ".join(f"“{q.text}”" for q in result.unapplied)
                msg = (
                    f"I couldn't reliably apply {stated} to the search, so I haven't run it. "
                    "Please rephrase, for example with the amount as a number."
                )
                yield {"type": "notice", "message": msg}
                await self._finish(run, outcome="quantity_not_applied")
            else:
                yield {"type": "notice", "message": PLAN_FAILED}
                await self._finish(run, outcome="plan_failed")
            yield {"type": "done"}
            return

        await self._audit_event(
            run,
            "plan.created",
            reason=plan.outcome,
            details={"steps": [s.tool for s in plan.steps]},
        )
        if plan.outcome == "out_of_scope" or (plan.outcome == "tools" and not plan.steps):
            yield {"type": "notice", "message": OUT_OF_SCOPE}
            await self._finish(run, outcome="out_of_scope")
            yield {"type": "done"}
            return
        if (
            plan.outcome == "clarify"
            and not turns
            and (search := document_fallback(question, visible))
        ):
            # A substantive question the planner couldn't place: look in the documents
            # (same gate, caller's collections, cited answer or "not found") rather than
            # ask the user to rephrase. Vague or follow-up questions still get a question.
            await self._audit_event(
                run, "plan.corrected", reason="clarify_to_documents", details={"tools": [search]}
            )
            plan = Plan(outcome="tools", steps=[Step(tool=search, args={"query": question})])
        if plan.outcome == "clarify":
            text = (
                plan.clarification or "Could you say a little more about what you need?"
            ).strip()
            run.answer.append(text)
            yield {"type": "token", "text": text}
            await self._finish(run, outcome="clarify")
            yield {"type": "done"}
            return

        prose_results: list[dict[str, Any]] = []
        document_chunks: list[dict[str, Any]] = []
        sentences: list[str] = []
        for step in plan.steps:
            running = time.perf_counter()
            try:
                rows = await self._tools.invoke(step.tool, step.args, ctx)
                run.add("tools", running)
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
            tool = self._tools.registry.get(step.tool)
            if tool is None:  # invoke() succeeded, so the tool exists
                raise RuntimeError(f"tool vanished from the registry: {step.tool}")
            args = self._tools.registry.validate_args(step.tool, step.args)
            if tool.source == "knowledge":
                chunks = [dict(zip(rows.columns, r, strict=True)) for r in rows.rows]
                if not chunks and tool.presentation is not None:
                    # Nothing relevant in the caller's collections: say so, don't generate.
                    sentences.append(tool.presentation.empty)
                seen: set[tuple[str, str]] = set()
                for c in chunks:
                    key = (c["doc_ref"], c["section"])
                    if key not in seen:
                        seen.add(key)
                        yield {
                            "type": "citation",
                            "source": f"{c['doc_ref']} {c['title']}",
                            "section": c["section"],
                        }
                document_chunks.extend(chunks)
                continue
            shown = present(tool, args, rows.columns, rows.rows, rows.truncated, question)
            yield {
                "type": "table",
                "tool": step.tool,
                "title": shown.title,
                "columns": rows.columns,
                "labels": shown.labels,
                "formats": shown.formats,
                "rows": rows.rows,
                "truncated": rows.truncated,
                "filters": [{"label": f.label, "value": f.value} for f in shown.filters],
                "notes": shown.notes,
            }
            if tool.answer_mode == "llm":
                prose_results.append(
                    {
                        "tool": step.tool,
                        "columns": rows.columns,
                        "rows": rows.rows,
                        "truncated": rows.truncated,
                    }
                )
            else:
                sentences.append(shown.text)

        if sentences:
            text = " ".join(sentences)
            run.answer.append(text)
            yield {"type": "token", "text": text}
        if prose_results:
            budget = self._limits.num_ctx - self._limits.answer_max_tokens - 64
            async for event in self._prose(
                run, answer_messages(self._assistant, question, prose_results, budget)
            ):
                yield event
        if document_chunks:
            budget = self._limits.num_ctx - self._limits.answer_max_tokens - 64
            async for event in self._prose(
                run, document_messages(self._assistant, question, document_chunks, budget)
            ):
                yield event
        await self._finish(run, outcome="answered" if run.steps_ok else "no_results")
        yield {"type": "done"}

    async def _prose(self, run: _Run, messages: list[Message]) -> AsyncIterator[Event]:
        budget = self._limits.num_ctx - self._limits.answer_max_tokens - 64
        if estimated_tokens("".join(m["content"] for m in messages)) > budget:
            yield {
                "type": "notice",
                "message": "The results are shown above; they were too large to summarise.",
            }
            return
        options = GenerationOptions(self._limits.num_ctx, self._limits.answer_max_tokens)
        writing = time.perf_counter()
        try:
            async for piece in sanitize_stream(self._llm.stream_chat(messages, options)):
                run.answer.append(piece)
                yield {"type": "token", "text": piece}
            # Not "answer": that is a content field, refused in audit details (§6.10).
            run.add("generate", writing)
        except LLMUnavailableError as exc:
            await self._audit_event(run, "llm.unavailable", reason=str(exc))
            yield {
                "type": "error",
                "message": "The summary could not be generated; the data is shown above.",
            }

    async def _finish(self, run: _Run, outcome: str) -> None:
        log.info(
            "chat.completed",
            outcome=outcome,
            duration_ms=round(run.since_start()),
            timings_ms={k: round(v) for k, v in run.timings.items()},
        )
        await self._audit_event(
            run,
            "response.completed",
            reason=outcome,
            details={
                "steps_ok": run.steps_ok,
                "steps_refused": run.steps_refused,
                "duration_ms": round(run.since_start()),
                "answer_chars": sum(len(p) for p in run.answer),
                "timings_ms": {k: round(v) for k, v in run.timings.items()},
            },
            content="".join(run.answer) or None,
        )

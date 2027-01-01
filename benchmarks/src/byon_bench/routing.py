"""Routing eval: the production orchestrator against the real model, database stubbed.

    uv run byon-bench routing [--cases deployments/autosphere/eval/routing.yaml]

Runs on the Mac against Ollama on 127.0.0.1:11434. It exercises exactly what /v1/chat
does (visible tools, prompts, examples, amount extraction and checks, the retry), then
compares the tool calls that *would* have reached the database with the expected ones.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import httpx
import structlog
import yaml

from byon.config.deployment import DeploymentConfig, ToolSpec, load_deployment
from byon.domain.principal import Principal
from byon.knowledge.store import COLUMNS as KNOWLEDGE_COLUMNS
from byon.llm.ollama import OllamaProvider
from byon.orchestrator.pipeline import ChatLimits, Orchestrator
from byon.tools.registry import ToolRegistry
from byon.tools.service import ToolContext, ToolService
from byon.tools.sql_executor import QueryResult


class _RecordingExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.bound: list[dict[str, Any]] = []

    async def run(self, tool: ToolSpec, values: dict[str, Any]) -> QueryResult:
        # Only what the model can set is scored; platform-bound values (row scope,
        # collections) are recorded separately so they can be inspected.
        chosen = {k: v for k, v in values.items() if k in tool.params and v is not None}
        self.calls.append((tool.name, chosen))
        self.bound.append({k: v for k, v in values.items() if k not in tool.params})
        columns = list(KNOWLEDGE_COLUMNS) if tool.source == "knowledge" else list(tool.columns)
        return QueryResult(columns or ["value"], [], False, 0.0)


class _PlanOnlyToolService(ToolService):
    """Scores the model's plan, not platform rules: a tool's precondition (another tool
    run by the platform, as the caller, before it) would otherwise be recorded as if the
    model had chosen it, and its empty recorder result would skip the planned tool.
    Preconditions are covered by the unit and integration tests."""

    async def _precondition_met(
        self, tool: ToolSpec, args: dict[str, Any], ctx: ToolContext
    ) -> bool:
        return True


class _NullAudit:
    async def record(self, *events: Any) -> None:
        pass


@dataclass
class CaseResult:
    question: str
    role: str
    ok: bool
    outcome: str
    calls: list[tuple[str, dict[str, Any]]]
    expected: Any
    seconds: float
    reason: str = ""
    bound: list[dict[str, Any]] | None = None


def _norm(v: Any) -> Any:
    return v.strip().casefold() if isinstance(v, str) else v


def _matches(
    expected: list[dict[str, Any]], calls: list[tuple[str, dict[str, Any]]], allow: set[str]
) -> tuple[bool, str]:
    if len(calls) != len(expected):
        return False, f"expected {len(expected)} call(s), got {len(calls)}"
    for exp, (tool, args) in zip(expected, calls, strict=True):
        if tool != exp["tool"]:
            return False, f"wrong tool {tool} (expected {exp['tool']})"
        want = exp.get("args", {})
        for k, v in want.items():
            if _norm(args.get(k)) != _norm(v):
                return False, f"{tool}.{k} = {args.get(k)!r} (expected {v!r})"
        extra = set(args) - set(want) - allow
        if extra:
            return False, f"unexpected filters {sorted(extra)}"
    return True, ""


def _outcome(events: list[dict[str, Any]], calls: list[Any]) -> str:
    notices = [e["message"] for e in events if e["type"] == "notice"]
    if calls:
        return "tools"
    if any("No data sources" in n for n in notices):
        return "no_tools"
    if any("can't help" in n for n in notices):
        return "out_of_scope"
    if any("couldn't reliably apply" in n for n in notices):
        return "quantity_not_applied"
    if any(e["type"] == "token" for e in events):
        return "clarify"
    return "failed"


async def run_cases(
    spec: dict[str, Any],
    deployment: DeploymentConfig,
    ollama_url: str,
    model: str,
    think: bool | None,
    num_ctx: int,
) -> list[CaseResult]:
    defaults = spec.get("defaults", {})
    registry = ToolRegistry(deployment)
    results: list[CaseResult] = []
    async with httpx.AsyncClient(base_url=ollama_url, timeout=180) as client:
        llm = OllamaProvider(client, model, think)
        for case in spec["cases"]:
            role = case.get("role", defaults.get("role"))
            attrs = case.get("attributes", defaults.get("attributes", {}))
            principal = Principal(
                "eval", "eval", "eval", frozenset({role}), MappingProxyType(dict(attrs))
            )
            executor = _RecordingExecutor()
            tools = _PlanOnlyToolService(registry, executor, _NullAudit(), deployment.roles)
            orch = Orchestrator(
                llm, tools, _NullAudit(), deployment.assistant, ChatLimits(num_ctx=num_ctx)
            )
            ctx = ToolContext(principal, uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
            started = time.perf_counter()
            events = [e async for e in orch.handle(ctx, case["question"], [])]
            seconds = time.perf_counter() - started
            outcome = _outcome(events, executor.calls)
            if "expect" in case:
                ok, reason = _matches(
                    case["expect"], executor.calls, set(case.get("allow_args", []))
                )
                expected: Any = case["expect"]
            else:
                ok = outcome in case["outcome"]
                reason = "" if ok else f"outcome {outcome} (expected {case['outcome']})"
                expected = case["outcome"]
            results.append(
                CaseResult(
                    case["question"],
                    role,
                    ok,
                    outcome,
                    executor.calls,
                    expected,
                    seconds,
                    reason,
                    executor.bound,
                )
            )
            mark = "PASS" if ok else "FAIL"
            print(
                f"{mark}  {seconds:4.1f}s  {case['question']}"
                + (f"\n        -> {reason}" if reason else "")
            )
    return results


def main(args: Any) -> int:
    # The platform's own info logs (chat.completed, ...) would interleave with the report.
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))
    spec = yaml.safe_load(args.cases.read_text())
    deployment = load_deployment(args.deployment)
    results = asyncio.run(
        run_cases(spec, deployment, args.ollama_url, args.model, args.think, args.num_ctx)
    )
    passed = sum(r.ok for r in results)
    median = sorted(r.seconds for r in results)[len(results) // 2]
    print(
        f"\n{passed}/{len(results)} cases passed ({passed / len(results):.0%}), "
        f"model {args.model}, num_ctx {args.num_ctx}; median {median:.1f}s per question"
    )
    out = Path("var/eval") / f"routing-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([r.__dict__ for r in results], indent=2, default=str))
    print(f"Details: {out}")
    return 0 if passed == len(results) else 1

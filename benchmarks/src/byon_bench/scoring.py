"""Scores planner output against the routing set (architecture §8.5 quality metrics)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from byon_bench.prompts import TOOL_NAMES, RoutingCase


@dataclass(frozen=True, slots=True)
class PlanScore:
    valid: bool  # parseable JSON with a known outcome and known tools, <= 3 steps
    outcome_ok: bool  # tools / clarify / out_of_scope as expected
    tools_ok: bool  # required tools present, nothing outside required + allowed_extra
    args_ok: bool  # every expected argument matches (only scored when tools_ok)
    reason: str | None = None  # why a plan was invalid


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip().casefold()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _args_match(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    """Expected args must match. Unexpected args count as wrong only if non-empty,
    because an extra filter changes the answer (e.g. adding a city nobody asked for)."""
    for key, value in expected.items():
        if _norm(actual.get(key)) != _norm(value):
            return False
    extra = {k: v for k, v in actual.items() if k not in expected and v not in (None, "", [])}
    # knowledge.search is the one tool whose free-text argument is not scored.
    return not extra or set(extra) <= {"query"}


def score_plan(raw: str, case: RoutingCase) -> PlanScore:
    try:
        plan = json.loads(raw)
    except json.JSONDecodeError:
        return PlanScore(False, False, False, False, "invalid_json")
    if not isinstance(plan, dict):
        return PlanScore(False, False, False, False, "not_an_object")
    outcome = plan.get("outcome")
    steps = plan.get("steps") or []
    if (
        outcome not in {"tools", "clarify", "out_of_scope"}
        or not isinstance(steps, list)
        or len(steps) > 3
    ):
        return PlanScore(False, False, False, False, "schema")
    if any(not isinstance(s, dict) or s.get("tool") not in TOOL_NAMES for s in steps):
        return PlanScore(False, False, False, False, "unknown_tool")

    outcome_ok = outcome == case.outcome
    if case.outcome != "tools":
        return PlanScore(True, outcome_ok, outcome_ok, outcome_ok)
    if not outcome_ok:
        return PlanScore(True, False, False, False)

    used = {s["tool"] for s in steps}
    tools_ok = set(case.required) <= used <= set(case.required) | set(case.allowed_extra)
    args_ok = tools_ok and all(
        any(_args_match(expected, s.get("args") or {}) for s in steps if s["tool"] == tool)
        for tool, expected in case.required.items()
    )
    return PlanScore(True, True, tools_ok, args_ok)

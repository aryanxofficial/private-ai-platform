"""Values and question shapes the platform reads from the question itself (D18).

A small planner sometimes drops a filter the question states ("in Springfield"), adds one
it doesn't ("all open tickets" -> state=on_hold), or picks the list tool for a "how many"
question. Where the deployment marks a parameter or tool for it, code corrects the plan
deterministically and the correction is audited. Nothing here invents values: a value is
only ever one of the parameter's declared values, named in the question.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from byon.config.deployment import ParamSpec, ToolSpec
from byon.orchestrator.plan import Plan
from byon.tools.registry import ToolRegistry


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in re.split(r"[\s_]+", phrase.strip()) if w]
    # Word boundaries on both sides; a plural "s"/"es" is allowed ("widgets", "boxes").
    return re.compile(r"(?<![\w])" + r"[\s_-]+".join(words) + r"(?:e?s)?(?![\w])", re.I)


def _candidates(spec: ParamSpec) -> list[tuple[str, str]]:
    out = []
    for value in spec.match_values():
        out.append((value, value))
        out.extend((value, alias) for alias in spec.aliases.get(value, []))
    return out


def mentioned(question: str, tool: ToolSpec) -> dict[str, set[str]]:
    """Declared values each matching parameter's question names. Longer phrases win and a
    stretch of text counts once ("Widget Pro" is one product, not also "Pro")."""
    hits: list[tuple[int, int, str, str]] = []
    for name, spec in tool.params.items():
        if spec.match_question == "off":
            continue
        for value, phrase in _candidates(spec):
            for m in _phrase_pattern(phrase).finditer(question):
                hits.append((m.start(), m.end(), name, value))
    hits.sort(key=lambda h: (-(h[1] - h[0]), h[0]))
    taken: list[tuple[int, int]] = []
    found: dict[str, set[str]] = {}
    for start, end, name, value in hits:
        if any(start < e and s < end for s, e in taken):
            continue
        taken.append((start, end))
        found.setdefault(name, set()).add(value)
    return found


def apply_mentions(
    question: str, steps: list[tuple[ToolSpec, dict[str, Any]]], follow_up: bool
) -> list[str]:
    """Fill (and for "exact" params, clear) filters from the question. Returns the changed
    "tool.param" names for the audit log."""
    changed = []
    for tool, args in steps:
        named = mentioned(question, tool)
        for name, spec in tool.params.items():
            if spec.match_question == "off":
                continue
            values = named.get(name, set())
            current = args.get(name)
            if current is None and len(values) == 1:
                args[name] = next(iter(values))
                changed.append(f"{tool.name}.{name}")
            elif (
                current is not None
                and spec.match_question == "exact"
                and not follow_up
                and current not in values
            ):
                args[name] = None
                changed.append(f"{tool.name}.{name}:cleared")
    return changed


def apply_reroutes(
    question: str, plan: Plan, registry: ToolRegistry, visible: Collection[str]
) -> list[str]:
    """Move steps to the sibling tool whose shape the question has. Returns
    "from->to" for each moved step."""
    changed = []
    lowered = question.lower()
    for step in plan.steps:
        tool = registry.get(step.tool)
        if tool is None or tool.reroute is None or tool.reroute.to not in visible:
            continue
        if not any(_phrase_pattern(p).search(lowered) for p in tool.reroute.when):
            continue
        target = registry.get(tool.reroute.to)
        set_args = {k for k, v in step.args.items() if v is not None}
        if (
            target is None
            or not set_args <= set(target.params)
            or not set(target.required) <= set_args
        ):
            continue  # moving would lose a filter: keep the model's choice
        step.tool = target.name
        step.args = {k: step.args[k] for k in set_args}
        changed.append(f"{tool.name}->{target.name}")
    return changed


def question_as_search(
    question: str, steps: list[tuple[ToolSpec, dict[str, Any]]], follow_up: bool
) -> list[str]:
    """Document search uses the user's own question, not the model's rewrite of it.

    Hybrid retrieval is tuned and evaluated on questions as users ask them; a small
    model's shortened query ("CNG interval") can miss chunks the question finds. Follow-ups
    keep the model's query, which can resolve "and for EVs?" from earlier turns. A
    question longer than the parameter allows also keeps the model's query."""
    if follow_up:
        return []
    changed = []
    for tool, args in steps:
        spec = tool.params.get("query")
        if tool.source != "knowledge" or spec is None:
            continue
        if len(question) <= (spec.max_length or 200) and args.get("query") != question:
            args["query"] = question
            changed.append(tool.name)
    return changed


# Common words that carry no topic; a question needs three other words of four or more
# letters before a "clarify" plan is replaced by a document search.
_FILLER = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "while",
        "about",
        "show",
        "tell",
        "give",
        "this",
        "that",
        "these",
        "those",
        "with",
        "from",
        "have",
        "does",
        "there",
        "their",
        "other",
        "please",
        "could",
        "would",
        "should",
        "just",
        "like",
        "more",
        "some",
    }
)


def document_fallback(question: str, visible: list[ToolSpec]) -> str | None:
    """The visible document-search tool to try for a substantive question the planner
    wanted to clarify, or None (no such tool, question too vague or too long)."""
    words = [w for w in re.findall(r"[a-zA-Z]{4,}", question.lower()) if w not in _FILLER]
    if len(set(words)) < 3:
        return None
    for tool in visible:
        spec = tool.params.get("query")
        if tool.source == "knowledge" and spec and len(question) <= (spec.max_length or 200):
            return tool.name
    return None

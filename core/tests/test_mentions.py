"""Named values and question shapes corrected by code (D18)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from byon.config.deployment import DeploymentConfig, ParamSpec, ToolSpec, load_deployment
from byon.orchestrator.mentions import apply_mentions, apply_reroutes, mentioned
from byon.orchestrator.plan import Plan
from byon.tools.registry import ToolRegistry

FIXTURE_DEPLOYMENT = Path(__file__).parent / "fixtures" / "deployment"

PARAMS: dict[str, Any] = {
    "state": {
        "type": "string",
        "enum": ["open", "on_hold", "closed"],
        "match_question": "exact",
        "aliases": {"on_hold": ["waiting on customer"]},
    },
    "product": {
        "type": "string",
        "enum": ["Widget", "Widget Pro", "Pro"],
        "match_question": "fill",
    },
    "city": {
        "type": "string",
        "max_length": 40,
        "match_question": "fill",
        "vocabulary": ["Springfield", "Shelbyville"],
    },
    "priority": {"type": "string", "enum": ["low", "high"]},  # not matched
}


def tool(name: str = "tickets.list", **extra: Any) -> ToolSpec:
    return ToolSpec.model_validate(
        {
            "name": name,
            "description": "List support tickets by filters.",
            "source": "sql",
            "required_permission": "orders:read",
            "connection": "shop",
            "sql": "SELECT 1",
            "params": PARAMS,
            **extra,
        }
    )


def fixed(question: str, args: dict[str, Any], follow_up: bool = False) -> dict[str, Any]:
    args = dict(args)
    apply_mentions(question, [(tool(), args)], follow_up)
    return {k: v for k, v in args.items() if v is not None}


def test_fills_a_dropped_value_named_in_the_question() -> None:
    assert fixed("Which tickets are on hold in Springfield?", {}) == {
        "state": "on_hold",
        "city": "Springfield",
    }
    assert fixed("tickets waiting on customer", {}) == {"state": "on_hold"}


def test_longest_phrase_wins_and_text_is_used_once() -> None:
    assert mentioned("open Widget Pro tickets", tool()) == {
        "state": {"open"},
        "product": {"Widget Pro"},
    }


def test_ambiguous_mentions_are_left_to_the_model() -> None:
    assert fixed("Widgets in Springfield or Shelbyville", {}) == {"product": "Widget"}


def test_never_overrides_a_fill_value_or_touches_unmatched_params() -> None:
    assert fixed("Widget tickets", {"product": "Pro", "priority": "high"}) == {
        "product": "Pro",
        "priority": "high",
    }


def test_exact_clears_a_value_the_question_does_not_name() -> None:
    assert fixed("List all tickets", {"state": "closed"}) == {}
    assert fixed("List closed tickets", {"state": "closed"}) == {"state": "closed"}
    # Follow-ups may refer to earlier turns: nothing is cleared.
    assert fixed("and those?", {"state": "closed"}, follow_up=True) == {"state": "closed"}


def test_words_inside_other_words_do_not_match() -> None:
    assert fixed("reopened tickets", {}) == {}
    assert fixed("Prolonged issues", {}) == {}


def test_param_spec_validation() -> None:
    with pytest.raises(ValueError, match="enum or a vocabulary"):
        ParamSpec.model_validate({"type": "string", "match_question": "fill"})
    with pytest.raises(ValueError, match="unknown values"):
        ParamSpec.model_validate(
            {"type": "string", "enum": ["a"], "match_question": "fill", "aliases": {"b": ["xy"]}}
        )


def registry(**reroute: Any) -> ToolRegistry:
    base = load_deployment(FIXTURE_DEPLOYMENT).model_dump()
    base["connections"]["shop"]["allowed_relations"].append("sales.v_orders")
    counting = tool("tickets.count").model_dump()
    listing = tool("tickets.list", reroute=reroute or None).model_dump()
    sql = (
        "SELECT id FROM sales.v_orders WHERE :state IS NULL AND :product IS NULL"
        " AND :city IS NULL AND :priority IS NULL"
    )
    counting["sql"] = listing["sql"] = sql
    base["tools"].update({"tickets.count": counting, "tickets.list": listing})
    return ToolRegistry(DeploymentConfig.model_validate(base))


def plan(**args: Any) -> Plan:
    return Plan(outcome="tools", steps=[{"tool": "tickets.list", "args": args}])  # type: ignore[list-item]


def test_reroute_moves_count_questions_to_the_counting_tool() -> None:
    reg = registry(when=["how many"], to="tickets.count")
    p = plan(state="open")
    assert apply_reroutes("How many open tickets?", p, reg, {"tickets.count"}) == [
        "tickets.list->tickets.count"
    ]
    assert p.steps[0].tool == "tickets.count"
    assert p.steps[0].args == {"state": "open"}


def test_reroute_needs_the_phrase_and_a_visible_target() -> None:
    reg = registry(when=["how many"], to="tickets.count")
    assert apply_reroutes("Which tickets are open?", plan(), reg, {"tickets.count"}) == []
    assert apply_reroutes("How many tickets?", plan(), reg, set()) == []


def test_reroute_config_must_name_another_tool() -> None:
    with pytest.raises(ValueError, match="reroute"):
        registry(when=["how many"], to="tickets.list")

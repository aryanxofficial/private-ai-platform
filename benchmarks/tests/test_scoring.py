from __future__ import annotations

import json

from byon_bench.prompts import routing_cases
from byon_bench.scoring import score_plan

CASES = {c.question: c for c in routing_cases()}
SUV = CASES["Which SUVs are available under ₹15 lakh?"]
C1024 = CASES["Summarise customer C1024's service history."]
WEATHER = CASES["What's the weather in Mumbai tomorrow?"]


def plan(*steps: tuple[str, dict[str, object]], outcome: str = "tools") -> str:
    return json.dumps({"outcome": outcome, "steps": [{"tool": t, "args": a} for t, a in steps]})


def test_exact_plan_scores_fully() -> None:
    s = score_plan(
        plan(("inventory.search_vehicles", {"body_type": "suv", "max_price_inr": 1500000.0})), SUV
    )
    assert (s.valid, s.outcome_ok, s.tools_ok, s.args_ok) == (True, True, True, True)


def test_wrong_price_fails_args_only() -> None:
    s = score_plan(
        plan(("inventory.search_vehicles", {"body_type": "SUV", "max_price_inr": 150000})), SUV
    )
    assert s.tools_ok
    assert not s.args_ok


def test_invented_filter_fails_args() -> None:
    s = score_plan(
        plan(
            (
                "inventory.search_vehicles",
                {"body_type": "SUV", "max_price_inr": 1500000, "city": "Pune"},
            )
        ),
        SUV,
    )
    assert s.tools_ok
    assert not s.args_ok


def test_allowed_extra_tool_is_fine_but_unrelated_tool_is_not() -> None:
    ok = score_plan(
        plan(
            ("crm.get_customer", {"customer_id": "C1024"}),
            ("service.get_history", {"customer_id": "C1024"}),
        ),
        C1024,
    )
    assert ok.tools_ok
    assert ok.args_ok
    bad = score_plan(
        plan(
            ("service.get_history", {"customer_id": "C1024"}), ("knowledge.search", {"query": "x"})
        ),
        C1024,
    )
    assert not bad.tools_ok


def test_out_of_scope_expected() -> None:
    assert score_plan(plan(outcome="out_of_scope"), WEATHER).outcome_ok
    s = score_plan(plan(("knowledge.search", {"query": "weather"})), WEATHER)
    assert s.valid
    assert not s.outcome_ok


def test_invalid_outputs() -> None:
    assert score_plan("not json", SUV).reason == "invalid_json"
    assert score_plan(plan(("shell.exec", {})), SUV).reason == "unknown_tool"
    four = plan(*[("knowledge.search", {"query": "x"})] * 4)
    assert score_plan(four, SUV).reason == "schema"

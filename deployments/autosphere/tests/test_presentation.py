"""AutoSphere answers are composed from rows: check the wording for the demo questions."""

from __future__ import annotations

from pathlib import Path

from byon.config.deployment import load_deployment
from byon.orchestrator.quantities import extract
from byon.tools.presentation import present
from byon.tools.registry import ToolRegistry

PACKAGE = Path(__file__).resolve().parents[1]
CFG = load_deployment(PACKAGE)
REG = ToolRegistry(CFG)

SEARCH_COLS = [
    "model_name",
    "variant_name",
    "body_type",
    "fuel_type",
    "transmission",
    "seating",
    "ex_showroom_price_inr",
    "units_available",
    "dealerships",
]


def test_suv_under_15_lakh_answer_states_filters_and_ex_showroom() -> None:
    tool = REG.get("inventory.search_vehicles")
    assert tool is not None
    rows = [
        ["Ridge", "Ridge Core Petrol", "SUV", "Petrol", "Manual", 5, 790000, 30, 11],
        ["Ridge", "Ridge Plus Diesel", "SUV", "Diesel", "Manual", 5, 1000000, 24, 10],
        ["Summit", "Summit Core Diesel", "SUV", "Diesel", "Manual", 5, 1340000, 18, 9],
    ]
    args = REG.validate_args(
        "inventory.search_vehicles", {"body_type": "SUV", "max_price_inr": 1500000}
    )
    shown = present(
        tool, args, SEARCH_COLS, rows, False, "Which SUVs are available under ₹15 lakh?"
    )
    assert shown.text == (
        "3 variants match (Body type: SUV, Ex-showroom price up to: ₹15,00,000), with 72 units in "
        "stock. Ex-showroom prices range from ₹7,90,000 to ₹13,40,000."
    )
    assert shown.labels[6] == "Ex-showroom price"
    assert shown.notes == []


def test_on_road_question_gets_caveat() -> None:
    tool = REG.get("inventory.search_vehicles")
    assert tool is not None
    shown = present(tool, {}, SEARCH_COLS, [], False, "What is the on-road price of the Ridge?")
    assert shown.text.startswith("No vehicles in stock match")
    assert any("not held in this system" in n for n in shown.notes)


def test_how_many_suvs_answer_is_a_count() -> None:
    tool = REG.get("inventory.stock_summary")
    assert tool is not None
    args = REG.validate_args(
        "inventory.stock_summary", {"group_by": "body_type", "body_type": "SUV"}
    )
    shown = present(
        tool, args, ["group_value", "units_available", "variants"], [["SUV", 412, 12]], False, ""
    )
    assert shown.text == "412 units in stock match (Grouped by: body_type, Body type: SUV)."


def test_amounts_parsed() -> None:
    q = CFG.assistant.quantities
    assert [x.value for x in extract("SUVs under ₹15 lakh", q)] == [1500000]
    assert [x.value for x in extract("between 6.5 lakh and 9 lakhs", q)] == [650000, 900000]
    assert [x.value for x in extract("under 1.2 crore", q)] == [12000000]
    assert extract("a 15L engine with 1500 cc", q) == []


def test_planner_examples_follow_schema_property_order() -> None:
    """Constrained decoding emits properties in schema order. An example written in a
    different order taught the model to drop filters (Mac eval, 2026-12-21)."""
    import json

    from byon.orchestrator.prompts import planner_messages

    tools = list(REG)
    system = planner_messages(tools, CFG.assistant, [], "q")[0]["content"]
    by_name = {t.name: t for t in tools}
    for line in system.split("\n"):
        if not line.startswith("A: "):
            continue
        for step in json.loads(line[3:])["steps"]:
            order = list(by_name[step["tool"]].params)
            keys = list(step["args"])
            assert keys == sorted(keys, key=order.index), line


def test_stock_summary_states_grouping_first_and_models_are_closed() -> None:
    from byon.tools.registry import llm_schema

    tool = REG.get("inventory.stock_summary")
    assert tool is not None
    assert next(iter(llm_schema(tool)["properties"])) == "group_by"
    for name in (
        "inventory.search_vehicles",
        "inventory.stock_summary",
        "inventory.vehicle_availability",
    ):
        spec = REG.get(name)
        assert spec is not None
        assert "Nimbus EV" in (spec.params["model_name"].enum or [])


def test_amount_directions() -> None:
    q = CFG.assistant.quantities
    got = {x.text: x.bound for x in extract("diesel cars under 1 crore in Mumbai", q)}
    assert got == {"1 crore": "max"}
    assert [x.bound for x in extract("SUVs above 20 lakh", q)] == ["min"]
    assert [x.bound for x in extract("between 6 lakh and 9 lakh", q)] == ["min", None]
    assert [x.bound for x in extract("my budget is 15 lakh", q)] == ["max"]
    assert [x.bound for x in extract("the 15 lakh variant", q)] == [None]


def test_above_amount_moves_to_min_and_clears_misplaced_max() -> None:
    from byon.orchestrator.quantities import apply_bounded

    tool = REG.get("inventory.search_vehicles")
    assert tool is not None
    q = extract("Show me SUVs above 20 lakh", CFG.assistant.quantities)
    args = {"body_type": "SUV", "min_price_inr": 2000000, "max_price_inr": 2000000}
    changed = apply_bounded(q, [(tool, args)])
    assert args == {"body_type": "SUV", "min_price_inr": 2000000, "max_price_inr": None}
    assert changed == ["inventory.search_vehicles.max_price_inr:cleared"]


def test_range_with_both_bounds_is_kept() -> None:
    from byon.orchestrator.quantities import apply_bounded

    tool = REG.get("inventory.search_vehicles")
    assert tool is not None
    q = extract("SUVs above 10 lakh and under 20 lakh", CFG.assistant.quantities)
    args = {"min_price_inr": 1000000, "max_price_inr": 2000000}
    assert apply_bounded(q, [(tool, args)]) == []
    assert args == {"min_price_inr": 1000000, "max_price_inr": 2000000}

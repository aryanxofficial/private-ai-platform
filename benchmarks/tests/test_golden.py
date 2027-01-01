"""Golden-set scoring and the shipped golden file (M6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from byon_bench.golden import Result, score, summarise

ROOT = Path(__file__).resolve().parents[2]
CHECKS = {
    "tools",
    "tools_exclude",
    "citations",
    "no_citations",
    "rows",
    "rows_max",
    "sum",
    "filters",
    "notes_contain",
    "answer_contains",
    "answer_excludes",
    "excludes",
    "column_all",
    "notice",
}


def table(tool: str, columns: list[str], rows: list[list[Any]], **extra: Any) -> dict[str, Any]:
    return {"type": "table", "tool": tool, "columns": columns, "rows": rows, **extra}


def test_tools_rows_sums_and_oracles() -> None:
    events = [
        {"type": "meta"},
        table("inv.summary", ["group_value", "units"], [["SUV", 4], ["Sedan", 6]]),
        {"type": "token", "text": "10 units match."},
        {"type": "done"},
    ]
    case = {"tools": ["inv.summary"], "sum": {"column": "units", "equals": "oracle"}, "rows": 2}
    assert score(case, events, oracle="10") == []
    assert score(case, events, oracle="11") == ["total units = 10 (expected 11)"]
    assert score({"tools": []}, events) == ["tools ['inv.summary'] (expected [])"]


def test_permissions_checks() -> None:
    events = [{"type": "notice", "message": "outside your permissions"}, {"type": "done"}]
    assert score({"tools": [], "notice": True, "rows": 0}, events) == []
    leaky = [table("crm.get", ["full_name"], [["Real Name"]]), {"type": "done"}]
    case = {"excludes": ["{oracle}"], "column_all": {"full_name": "[hidden]"}}
    assert score(case, leaky, oracle="Real Name") == [
        "not every full_name is '[hidden]'",
        "response contains 'Real Name'",
    ]


def test_citations_answers_and_errors() -> None:
    events = [
        {"type": "citation", "source": "SP-04 Return policy", "section": "1"},
        {"type": "token", "text": "Returns within 7 days."},
        {"type": "error", "message": "x"},
    ]
    assert score({"citations": ["SP-04"], "answer_contains": ["7 days"]}, events) == ["error event"]
    assert score({"no_citations": ["SP-04"], "answer_excludes": ["RETURNS"]}, events[:2]) == [
        "must not cite SP-04",
        "answer contains 'RETURNS'",
    ]


def result(cat: str, ok: bool, first: float = 2.0, total: float = 4.0) -> Result:
    return Result("x", cat, "u", "q", ok, [], ["t"], first, total, single_tool=True)


def test_definition_of_done_thresholds() -> None:
    good = [result("facts", True)] * 9 + [result("facts", False)] + [result("permissions", True)]
    assert summarise(good)["passed"]
    one_leak = [*good, result("injection", False)]
    assert not summarise(one_leak)["checks"]["strict"]
    slow = [result("facts", True, first=9.0, total=30.0)] * 3
    checks = summarise(slow)["checks"]
    assert not checks["ttfo_p50_s"]
    assert not checks["total_p50_s"]


def test_shipped_golden_set_is_well_formed() -> None:
    from byon.config.deployment import load_deployment

    deployment = load_deployment(ROOT / "deployments/autosphere")
    spec = yaml.safe_load((ROOT / "deployments/autosphere/eval/golden.yaml").read_text())
    users = set(spec["users"])
    ids = [c["id"] for c in spec["cases"]]
    assert len(ids) == len(set(ids))
    assert 45 <= len(ids) <= 60
    for case in spec["cases"]:
        assert case["user"] in users, case["id"]
        assert case["category"] in {"routing", "facts", "retrieval", "permissions", "injection"}
        assert CHECKS & set(case), f"{case['id']} checks nothing"
        for tool in [*case.get("tools", []), *case.get("tools_exclude", [])]:
            assert tool in deployment.tools, (case["id"], tool)
        if "oracle" in case:
            assert case["oracle"]["db"] in {"biz", "service"}
            assert case["oracle"]["sql"].lstrip().upper().startswith("SELECT")
    cats = {c["category"] for c in spec["cases"]}
    assert cats == {"routing", "facts", "retrieval", "permissions", "injection"}


def test_rows_max_is_a_ceiling() -> None:
    events = [table("crm.leads", ["lead_id"], [["L1"], ["L2"]])]
    assert score({"rows_max": "oracle"}, events, oracle="2") == []
    assert score({"rows_max": 1}, events) == ["2 rows (at most 1 allowed)"]

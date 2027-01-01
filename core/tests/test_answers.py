"""D18: deterministic answers, applied filters, caveats, quantity checks, prose cleaning."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from byon.config.deployment import DeploymentConfigError, load_deployment
from byon.llm.sanitize import clean_head, sanitize_stream
from byon.tools.presentation import TemplateError, check_template, format_value
from byon.tools.registry import ToolRegistry

FIXTURE = Path(__file__).parent / "fixtures" / "deployment"


def events(resp: Any) -> list[dict[str, Any]]:
    out = []
    for frame in resp.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.splitlines())
        out.append({"type": lines["event"], **json.loads(lines["data"])})
    return out


def ask(c: Any, headers: dict[str, str], message: str) -> list[dict[str, Any]]:
    return events(c.post("/v1/chat", json={"message": message}, headers=headers))


@pytest.mark.parametrize(
    ("value", "fmt", "expected"),
    [
        (1500000, "inr", "₹15,00,000"),
        (12345678, "inr", "₹1,23,45,678"),
        (999, "inr", "₹999"),
        (1234567.6, "integer", "12,34,568"),
        (None, "inr", "\u2013"),
        ("SUV", "text", "SUV"),
    ],
)
def test_format_value(value: Any, fmt: str, expected: str) -> None:
    assert format_value(value, fmt) == expected


@pytest.mark.parametrize(
    "template",
    ["{price}", "{total}", "{total:secret_col}", "{row_count:x}", "{{row_count}}", "{__class__}"],
)
def test_bad_templates_rejected(template: str) -> None:
    with pytest.raises(TemplateError):
        check_template(template, ["units"])


def test_table_event_carries_presentation(app_client: Any, bearer: Any, llm: Any) -> None:
    llm.plan("tools", [("orders.search", {"status": "open", "max_total": 5000})])
    with app_client() as c:
        evs = ask(c, bearer(), "open orders under 5k")
    table = next(e for e in evs if e["type"] == "table")
    assert table["title"] == "Orders"
    assert table["labels"] == ["Order"]
    assert table["formats"] == ["integer"]
    assert table["filters"] == [
        {"label": "Status", "value": "open"},
        {"label": "Total up to", "value": "₹5,000"},
    ]
    assert table["notes"] == []


def test_caveat_only_when_question_mentions_it(app_client: Any, bearer: Any, llm: Any) -> None:
    llm.plan("tools", [("orders.search", {})])
    with app_client() as c:
        evs = ask(c, bearer(), "show orders and their refund status")
    table = next(e for e in evs if e["type"] == "table")
    assert table["notes"] == ["Refunds are not held in this system."]


def test_stated_amount_must_be_applied_retry_succeeds(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    llm.plan("tools", [("orders.search", {"status": "open"})])  # forgets the amount
    llm.plan("tools", [("orders.search", {"status": "open", "max_total": 5000})])
    with app_client() as c:
        evs = ask(c, bearer(), "open orders of 5k")  # no direction word: model must apply it
    plans = [x for x in llm.calls if x["kind"] == "plan"]
    assert len(plans) == 2
    assert "Values in the question: 5k = 5000" in plans[0]["messages"][-1]["content"]
    assert "did not use the stated value(s): 5k = 5000" in plans[1]["messages"][-1]["content"]
    assert services["executor"].calls[-1][1]["max_total"] == 5000
    assert [
        r["reason"] for r in services["audit"].rows if r["event_type"] == "plan.check_failed"
    ] == ["quantity_not_applied"]
    assert any(e["type"] == "table" for e in evs)


def test_stated_amount_never_applied_means_no_query(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    llm.plan("tools", [("orders.search", {})])
    llm.plan("tools", [("orders.search", {"max_total": 50})])  # wrong value
    with app_client() as c:
        evs = ask(c, bearer(), "orders around 5k")
    assert services["executor"].calls == []
    notice = next(e for e in evs if e["type"] == "notice")["message"]
    assert "“5k”" in notice
    assert not [e for e in evs if e["type"] == "table"]


def test_amount_irrelevant_to_tool_is_not_enforced(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    """reports.summary has no amount parameter, so a stated amount can't be 'missing'."""
    llm.plan("tools", [("reports.summary", {})])
    with app_client() as c:
        ask(c, bearer(groups=["/acme/analysts"]), "summary for orders under 5k")
    assert services["executor"].calls


def test_llm_mode_prose_is_cleaned(app_client: Any, bearer: Any, llm: Any) -> None:
    llm.plan("tools", [("reports.summary", {})])
    llm.answers.append(
        "Okay, let's see. Let me check the numbers again. There are two orders in total."
    )
    with app_client() as c:
        evs = ask(c, bearer(groups=["/acme/analysts"]), "summary")
    text = "".join(e["text"] for e in evs if e["type"] == "token")
    assert text.strip() == "There are two orders in total."
    assert [x["kind"] for x in llm.calls] == ["plan", "answer"]


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("<think>reasoning here</think>The answer is 4.", "The answer is 4."),
        ("Alright, so the user wants stock. Hmm. 12 SUVs are in stock.", "12 SUVs are in stock."),
        (
            "12 SUVs are in stock. Let me know if you need more.",
            "12 SUVs are in stock. Let me know if you need more.",
        ),
        ("<think>unfinished", ""),
    ],
)
def test_clean_head(raw: str, clean: str) -> None:
    assert clean_head(raw) == clean


def test_sanitize_stream_keeps_streaming_after_the_head() -> None:
    async def pieces() -> Any:
        yield "Okay, let me see. "
        for _ in range(60):
            yield "word "

    async def collect() -> list[str]:
        return [p async for p in sanitize_stream(pieces())]

    out = asyncio.run(collect())
    assert not "".join(out).startswith("Okay")
    assert len(out) > 10  # still streamed in pieces after the cleaned head


def test_examples_are_validated_at_load(tmp_path: Path) -> None:
    import shutil

    shutil.copytree(FIXTURE, tmp_path / "d")
    cfg = tmp_path / "d/config/deployment.yaml"
    cfg.write_text(cfg.read_text().replace("max_total: 2000", "max_total: -1"))
    with pytest.raises(DeploymentConfigError, match=r"invalid args for orders\.search"):
        ToolRegistry(load_deployment(tmp_path / "d"))


def test_unknown_quantity_rejected_at_load(tmp_path: Path) -> None:
    import shutil

    shutil.copytree(FIXTURE, tmp_path / "d")
    tools = tmp_path / "d/config/tools/orders.yaml"
    tools.write_text(tools.read_text().replace("quantity: amount", "quantity: weight"))
    with pytest.raises(DeploymentConfigError, match="unknown quantity"):
        ToolRegistry(load_deployment(tmp_path / "d"))


def test_amount_with_direction_is_placed_by_code(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    """'under 5k' -> max_total = 5000, whatever the model wrote (Mac eval: '1 crore')."""
    llm.plan("tools", [("orders.search", {"status": "open", "max_total": 50})])
    with app_client() as c:
        evs = ask(c, bearer(), "open orders under 5k")
    assert [x["kind"] for x in llm.calls] == ["plan"]  # no retry needed
    assert services["executor"].calls[-1][1]["max_total"] == 5000
    corrected = [r for r in services["audit"].rows if r["event_type"] == "plan.corrected"]
    assert json.loads(corrected[0]["details"]) == {"params": ["orders.search.max_total"]}
    assert {"label": "Total up to", "value": "\u20b95,000"} in next(
        e for e in evs if e["type"] == "table"
    )["filters"]


def test_direction_without_matching_param_is_not_forced(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    """'over 5k' is a min bound; orders.search has only a max, so code doesn't touch it
    and the existing check (amount not applied -> retry -> refuse) still applies."""
    llm.plan("tools", [("orders.search", {})])
    llm.plan("tools", [("orders.search", {})])
    with app_client() as c:
        ask(c, bearer(), "orders over 5k")
    assert services["executor"].calls == []


def test_misplaced_amount_on_opposite_bound_is_cleared(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    """Mac eval: 'SUVs above 20 lakh' came back with the amount as BOTH min and max."""
    llm.plan("tools", [("orders.search", {"max_total": 5000})])
    with app_client() as c:
        ask(c, bearer(), "orders over 5k")
    # orders.search has only a max bound: the misplaced 5000 is removed, and since no
    # param can hold the min, the stated amount is then unapplied -> retry path.
    assert all(call[1]["max_total"] != 5000 for call in services["executor"].calls)

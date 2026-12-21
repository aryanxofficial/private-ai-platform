"""M1 acceptance: "Which SUVs are available under ₹15 lakh?" through the whole stack:
gateway -> API -> planner (LLM) -> tool gate -> read-only SQL -> answer (LLM) -> SSE.

With a real Ollama on :11434 (the Mac), this exercises the chosen model. Otherwise a fake
Ollama answers through the same gateway route, which checks the plumbing in CI.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from tests.integration.fake_ollama import FakeOllama, port_in_use

pytestmark = pytest.mark.integration

APP = ("byon_app", "byon_app_db_password", "byon_platform")
BIZ = ("byon_biz_ro", "byon_biz_ro_db_password", "autosphere_biz")
QUESTION = "Which SUVs are available under ₹15 lakh?"


@pytest.fixture(scope="module")
def llm() -> Iterator[Any]:
    if port_in_use():
        yield None  # real Ollama
    else:
        with FakeOllama() as fake:
            yield fake


def chat(http: httpx.Client, token: str, message: str, **body: Any) -> list[dict[str, Any]]:
    resp = http.post(
        "/api/v1/chat",
        json={"message": message, **body},
        headers={"Authorization": f"Bearer {token}"},
        timeout=180,
    )
    assert resp.status_code == 200, resp.text
    events = []
    for frame in resp.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in frame.splitlines())
        events.append({"type": fields["event"], **json.loads(fields["data"])})
    return events


def test_suv_question_end_to_end(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], psql: Callable[..., Any], llm: Any
) -> None:
    events = chat(http, token_for("sales.d03")["access_token"], QUESTION)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "meta"
    assert kinds[-1] == "done"
    tables = [e for e in events if e["type"] == "table"]
    assert len(tables) == 1, events
    table = tables[0]
    assert table["tool"] == "inventory.search_vehicles"
    col = {c: i for i, c in enumerate(table["columns"])}
    assert table["rows"]
    # Only qualifying rows, whatever the model does (issue: rows above the budget).
    assert all(
        r[col["body_type"]] == "SUV" and r[col["ex_showroom_price_inr"]] <= 1_500_000
        for r in table["rows"]
    )
    variants = int(
        psql(
            *BIZ,
            "SELECT count(DISTINCT variant_id) FROM inventory.v_available_stock "
            "WHERE body_type = 'SUV' AND ex_showroom_price_inr <= 1500000",
        ).stdout.strip()
    )
    assert len(table["rows"]) == variants
    assert {"label": "Ex-showroom price up to", "value": "₹15,00,000"} in table["filters"]
    # The answer text is composed from the rows (D18): no narration, states ex-showroom.
    answer = "".join(e["text"] for e in events if e["type"] == "token")
    assert answer.startswith(f"{variants} variants match")
    assert "Ex-showroom" in answer
    assert "let me" not in answer.lower()

    request_id = events[0]["request_id"]
    audit = psql(
        *APP,
        "SELECT string_agg(event_type, ',' ORDER BY id) FROM audit_event "  # noqa: S608
        f"WHERE request_id = '{request_id}'",
    ).stdout.strip()
    assert audit == "chat.received,plan.created,policy.decision,tool.executed,response.completed"
    leaked = psql(
        *APP, "SELECT count(*) FROM audit_event WHERE details::text LIKE '%lakh%'"
    ).stdout.strip()
    assert leaked == "0"  # the question text is never stored, only its keyed hash

    if llm is not None:  # fake: check what crossed the gateway
        plan_call = next(r for r in llm.requests if r["body"].get("format"))
        assert plan_call["path"] == "/api/chat"
        assert plan_call["host"] == "localhost:11434"  # gateway rewrites Host for Ollama
        assert plan_call["body"]["model"] == "qwen3:4b"
        assert plan_call["body"]["options"]["num_ctx"] == 4096
        assert plan_call["body"]["think"] is False


def test_admin_gets_no_data(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], llm: Any
) -> None:
    events = chat(http, token_for("admin")["access_token"], QUESTION)
    assert not [e for e in events if e["type"] == "table"]
    assert any(e["type"] == "notice" for e in events)


def test_follow_up_uses_client_history(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], llm: Any
) -> None:
    token = token_for("sales.d03")["access_token"]
    first = chat(http, token, QUESTION)
    conversation_id = first[0]["conversation_id"]
    second = chat(
        http,
        token,
        "What about the diesel ones?",
        conversation_id=conversation_id,
        history=[
            {"role": "user", "text": QUESTION},
            {"role": "assistant", "text": "Several SUVs are in stock."},
        ],
    )
    assert second[0]["conversation_id"] == conversation_id
    assert second[-1]["type"] == "done"


def test_other_users_conversation_rejected(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], llm: Any
) -> None:
    mine = chat(http, token_for("sales.d03")["access_token"], QUESTION)[0]["conversation_id"]
    resp = http.post(
        "/api/v1/chat",
        json={"message": "hi", "conversation_id": mine},
        headers={"Authorization": f"Bearer {token_for('sales.d01')['access_token']}"},
    )
    assert resp.status_code == 404

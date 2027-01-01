"""M1 acceptance for the SQL tool path, without the LLM: the same gate the orchestrator uses."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration

APP = ("byon_app", "byon_app_db_password", "byon_platform")
BIZ = ("byon_biz_ro", "byon_biz_ro_db_password", "autosphere_biz")


def auth(token_for: Callable[..., dict[str, Any]], user: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_for(user)['access_token']}"}


def test_visible_tools_by_role(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> None:
    sales = http.get("/api/v1/tools", headers=auth(token_for, "sales.d03")).json()
    admin = http.get("/api/v1/tools", headers=auth(token_for, "admin")).json()
    service = http.get("/api/v1/tools", headers=auth(token_for, "service.d01")).json()
    crm = {"crm.get_customer", "crm.customer_purchases", "crm.search_leads", "crm.lead_pipeline"}
    inventory = {
        "inventory.search_vehicles",
        "inventory.stock_summary",
        "inventory.vehicle_availability",
    }
    assert {t["name"] for t in sales} == inventory | crm | {"knowledge.search"}
    assert admin == []  # separation of duties: no business data for platform admins
    # Service advisors: customers, service (via MCP) and documents, no inventory.
    service_tools = {
        "service.get_history",
        "service.list_open_appointments",
        "service.backlog_by_dealership",
    }
    assert {t["name"] for t in service} == crm | service_tools | {"knowledge.search"}


def test_suvs_under_15_lakh_match_sql_oracle(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], psql: Callable[..., Any]
) -> None:
    """Example question 1, minus the LLM: one row per variant, exactly the qualifying ones."""
    resp = http.post(
        "/api/v1/tools/inventory.search_vehicles/invoke",
        json={"body_type": "SUV", "max_price_inr": 1500000},
        headers=auth(token_for, "sales.d03"),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    col = {c: i for i, c in enumerate(body["columns"])}
    assert body["rows"]
    assert all(
        r[col["body_type"]] == "SUV" and r[col["ex_showroom_price_inr"]] <= 1_500_000
        for r in body["rows"]
    )
    oracle = psql(
        *BIZ,
        "SELECT count(DISTINCT variant_id), sum(units_available) FROM inventory.v_available_stock "
        "WHERE body_type = 'SUV' AND ex_showroom_price_inr <= 1500000",
    ).stdout.strip()
    variants, units = (int(x) for x in oracle.split("|"))
    assert body["row_count"] == variants
    assert sum(r[col["units_available"]] for r in body["rows"]) == units
    assert body["labels"][col["ex_showroom_price_inr"]] == "Ex-showroom price"


def test_how_many_suvs_is_a_count(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], psql: Callable[..., Any]
) -> None:
    resp = http.post(
        "/api/v1/tools/inventory.stock_summary/invoke",
        json={"group_by": "body_type", "body_type": "SUV"},
        headers=auth(token_for, "sales.d03"),
    )
    assert resp.status_code == 200, resp.text
    [[group, units, _variants]] = resp.json()["rows"]
    expected = psql(
        *BIZ, "SELECT sum(units_available) FROM inventory.v_available_stock WHERE body_type = 'SUV'"
    ).stdout.strip()
    assert (group, units) == ("SUV", int(expected))


def test_stock_by_dealership(http: httpx.Client, token_for: Callable[..., dict[str, Any]]) -> None:
    resp = http.post(
        "/api/v1/tools/inventory.stock_summary/invoke",
        json={"group_by": "dealership"},
        headers=auth(token_for, "analyst"),
    )
    assert resp.status_code == 200
    counts = [r[1] for r in resp.json()["rows"]]
    assert len(counts) == 12
    assert counts == sorted(counts, reverse=True)


def test_denied_role_gets_403_and_audit_records_why(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], psql: Callable[..., Any]
) -> None:
    resp = http.post(
        "/api/v1/tools/inventory.search_vehicles/invoke", json={}, headers=auth(token_for, "admin")
    )
    assert resp.status_code == 403
    assert "inventory" not in resp.text
    request_id = resp.headers["X-Request-ID"]
    row = psql(
        *APP,
        f"SELECT decision, reason FROM audit_event WHERE request_id = '{request_id}' "
        "AND event_type = 'policy.decision'",
    ).stdout.strip()
    assert row == "deny|missing_permission:inventory:read"


@pytest.mark.parametrize(
    "args",
    [
        {"body_type": "Spaceship"},
        {"max_price_inr": "1500000; DROP TABLE crm.customer"},
        {"city": "Pune' OR '1'='1"},
        {"dealership_id": "D01"},
        {"sql": "SELECT * FROM crm.customer"},
    ],
)
def test_malicious_or_invalid_args_rejected(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], args: dict[str, Any]
) -> None:
    resp = http.post(
        "/api/v1/tools/inventory.search_vehicles/invoke",
        json=args,
        headers=auth(token_for, "sales.d03"),
    )
    assert resp.status_code == 422


def test_executed_call_audit_is_redacted(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], psql: Callable[..., Any]
) -> None:
    resp = http.post(
        "/api/v1/tools/inventory.search_vehicles/invoke",
        json={"body_type": "Sedan", "city": "Pune"},
        headers=auth(token_for, "sales.d03"),
    )
    assert resp.status_code == 200
    out = psql(
        *APP,
        "SELECT details::text, content_hmac IS NOT NULL FROM audit_event "
        f"WHERE request_id = '{resp.headers['X-Request-ID']}' AND event_type = 'tool.executed'",
    ).stdout.strip()
    details, has_hmac = out.rsplit("|", 1)
    parsed = json.loads(details)
    assert parsed["args"] == {"body_type": "Sedan", "text_args": ["city"]}
    assert parsed["row_count"] == resp.json()["row_count"]
    assert "Pune" not in details
    assert has_hmac == "t"

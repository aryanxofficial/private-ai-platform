"""M3 acceptance: the permission matrix (architecture §9, M3 row). Every role against
every data tool, checked against SQL oracles, through the same gate the assistant uses.

Roles: sales.d03 / sales.d01 (scoped), service.d03 (scoped), manager.d03 (scoped),
analyst (all dealerships, personal data masked), admin (no business data).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration

BIZ = ("byon_biz_ro", "byon_biz_ro_db_password", "autosphere_biz")
APP = ("byon_app", "byon_app_db_password", "byon_platform")
SHOWCASE = "C1024"  # home dealership D03


@pytest.fixture(scope="module")
def call(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> Callable[..., httpx.Response]:
    tokens: dict[str, str] = {}

    def invoke(user: str, tool: str, args: dict[str, Any]) -> httpx.Response:
        if user not in tokens:
            tokens[user] = token_for(user)["access_token"]
        return http.post(
            f"/api/v1/tools/{tool}/invoke",
            json=args,
            headers={"Authorization": f"Bearer {tokens[user]}"},
        )

    return invoke


def oracle(psql: Callable[..., Any], sql: str) -> str:
    out = psql(*BIZ, sql)
    assert out.returncode == 0, out.stderr
    return str(out.stdout.strip())


@pytest.fixture(scope="module")
def d01_customer(psql: Callable[..., Any]) -> str:
    return oracle(
        psql,
        "SELECT customer_id FROM crm.v_customer_profile WHERE home_dealership_id = 'D01' ORDER BY 1 LIMIT 1",
    )


# --- crm.get_customer --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("user", "visible", "masked"),
    [
        ("sales.d03", True, False),
        ("service.d03", True, False),
        ("manager.d03", True, False),
        ("sales.d01", False, None),  # other dealership: indistinguishable from "no such customer"
        ("analyst", True, True),  # all dealerships, personal data masked
    ],
)
def test_get_customer_scope_and_masks(
    call: Any, psql: Any, user: str, visible: bool, masked: bool | None
) -> None:
    resp = call(user, "crm.get_customer", {"customer_id": SHOWCASE})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["row_count"] == (1 if visible else 0)
    if visible:
        row = dict(zip(body["columns"], body["rows"][0], strict=True))
        real_name = oracle(
            psql, f"SELECT full_name FROM crm.v_customer_profile WHERE customer_id = '{SHOWCASE}'"
        )  # noqa: S608
        if masked:
            assert row["full_name"] == "[hidden]"
            assert row["email"] == "[hidden]"
            assert row["phone"].startswith("******")
            assert real_name not in resp.text
        else:
            assert row["full_name"] == real_name


def test_scoped_user_reaches_own_dealership_only(call: Any, d01_customer: str) -> None:
    assert (
        call("sales.d01", "crm.get_customer", {"customer_id": d01_customer}).json()["row_count"]
        == 1
    )
    assert (
        call("sales.d03", "crm.get_customer", {"customer_id": d01_customer}).json()["row_count"]
        == 0
    )


def test_admin_has_no_crm_access(call: Any) -> None:
    assert call("admin", "crm.get_customer", {"customer_id": SHOWCASE}).status_code == 403


# --- purchases, leads ----------------------------------------------------------------------


def test_purchases_follow_customer_scope(call: Any, psql: Any) -> None:
    expected = int(
        oracle(
            psql, f"SELECT count(*) FROM crm.v_customer_purchases WHERE customer_id = '{SHOWCASE}'"
        )
    )  # noqa: S608
    assert (
        call("sales.d03", "crm.customer_purchases", {"customer_id": SHOWCASE}).json()["row_count"]
        == expected
    )
    assert (
        call("sales.d01", "crm.customer_purchases", {"customer_id": SHOWCASE}).json()["row_count"]
        == 0
    )
    analyst = call("analyst", "crm.customer_purchases", {"customer_id": SHOWCASE}).json()
    vin = analyst["columns"].index("vin")
    assert all(r[vin].startswith("******") for r in analyst["rows"])


@pytest.mark.parametrize(
    ("user", "dealership"), [("sales.d03", "D03"), ("sales.d01", "D01"), ("manager.d03", "D03")]
)
def test_leads_only_from_own_dealership(call: Any, psql: Any, user: str, dealership: str) -> None:
    body = call(user, "crm.search_leads", {}).json()
    ids = {r[0] for r in body["rows"]}
    allowed = set(
        oracle(
            psql,
            f"SELECT string_agg(lead_id, ',') FROM crm.v_leads WHERE dealership_id = '{dealership}'",
        ).split(",")  # noqa: S608
    )
    assert ids
    assert ids <= allowed


def test_lead_pipeline_scoped_vs_all(call: Any, psql: Any) -> None:
    mine = call("sales.d03", "crm.lead_pipeline", {"group_by": "dealership"}).json()
    assert [r[0] for r in mine["rows"]] == ["AutoSphere Whitefield"]
    everyone = call("analyst", "crm.lead_pipeline", {"group_by": "dealership"}).json()
    total = int(oracle(psql, "SELECT count(*) FROM crm.v_leads"))
    assert sum(r[1] for r in everyone["rows"]) == total
    assert len(everyone["rows"]) > 1


def test_model_cannot_widen_scope(call: Any) -> None:
    for args in ({"scope_all": True}, {"scope_value": "D01"}, {"dealership_id": "D01"}):
        assert call("sales.d03", "crm.search_leads", args).status_code == 422


# --- the rest of the matrix -------------------------------------------------------------------

MATRIX = {
    # tool: users allowed (everyone else gets 403)
    "inventory.search_vehicles": {"sales.d03", "sales.d01", "manager.d03", "analyst"},
    "crm.get_customer": {"sales.d03", "sales.d01", "service.d03", "manager.d03", "analyst"},
    "crm.lead_pipeline": {"sales.d03", "sales.d01", "service.d03", "manager.d03", "analyst"},
    "knowledge.search": {"sales.d03", "sales.d01", "service.d03", "manager.d03", "analyst"},
}
USERS = ["sales.d03", "sales.d01", "service.d03", "manager.d03", "analyst", "admin"]
ARGS = {
    "inventory.search_vehicles": {},
    "crm.get_customer": {"customer_id": SHOWCASE},
    "crm.lead_pipeline": {},
    "knowledge.search": {"query": "return policy"},
}


@pytest.mark.parametrize("tool", sorted(MATRIX))
@pytest.mark.parametrize("user", USERS)
def test_matrix(call: Any, tool: str, user: str, ollama: Any) -> None:
    expected = 200 if user in MATRIX[tool] else 403
    assert call(user, tool, ARGS[tool]).status_code == expected


def test_scope_and_masks_are_audited(call: Any, psql: Any) -> None:
    resp = call("analyst", "crm.get_customer", {"customer_id": SHOWCASE})
    out = psql(
        *APP,
        "SELECT details::text FROM audit_event WHERE event_type = 'tool.executed' "  # noqa: S608
        f"AND request_id = '{resp.headers['X-Request-ID']}'",
    ).stdout
    assert '"scope": "all"' in out
    assert (
        '"masked": ["email", "full_name", "phone", "vin"]' in out
        or '"masked": ["email", "full_name", "phone"]' in out
    )

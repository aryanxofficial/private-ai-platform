"""M1 identity acceptance: real Keycloak tokens through the gateway to /v1/me."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration

EXPECTED = {
    "sales.d03": (["sales_consultant"], {"dealership_id": "D03"}, "inventory:read"),
    "service.d01": (["service_advisor"], {"dealership_id": "D01"}, "service:read"),
    "manager.d03": (
        ["dealership_manager"],
        {"dealership_id": "D03"},
        "knowledge:read:manager_guidelines",
    ),
    "analyst": (["regional_ops_analyst"], {}, "inventory:read"),
    "admin": (["platform_admin"], {}, "audit:read"),
}


@pytest.mark.parametrize(("username", "expected"), EXPECTED.items())
def test_me_with_real_token(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], username: str, expected: Any
) -> None:
    roles, attributes, a_permission = expected
    token = token_for(username)["access_token"]
    resp = http.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["username"] == username
    assert body["roles"] == roles
    assert body["attributes"] == attributes
    assert a_permission in body["permissions"]


def test_admin_has_no_business_permissions(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> None:
    token = token_for("admin")["access_token"]
    perms = http.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).json()[
        "permissions"
    ]
    assert not [p for p in perms if p.split(":")[0] in {"inventory", "crm", "service"}]


def test_tampered_real_token_rejected(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> None:
    token = token_for("sales.d03")["access_token"]
    head, payload, sig = token.split(".")
    tampered = f"{head}.{payload}.{sig[:-4]}AAAA"
    resp = http.get("/api/v1/me", headers={"Authorization": f"Bearer {tampered}"})
    assert resp.status_code == 401


def test_id_token_is_not_accepted_as_access_token(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]]
) -> None:
    result = token_for("sales.d03")
    if "id_token" not in result:
        pytest.skip("realm did not issue an ID token for the password grant")
    resp = http.get("/api/v1/me", headers={"Authorization": f"Bearer {result['id_token']}"})
    assert resp.status_code == 401


def test_missing_token_rejected(http: httpx.Client) -> None:
    assert http.get("/api/v1/me").status_code == 401

"""M6: admin views over the real stack: permission-gated, audited, content-free."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration


def get(http: httpx.Client, token_for: Callable[..., Any], user: str, path: str) -> httpx.Response:
    token = token_for(user)["access_token"]
    return http.get(f"/api/v1/admin/{path}", headers={"Authorization": f"Bearer {token}"})


def test_platform_admin_sees_the_document_inventory(
    http: httpx.Client, token_for: Any, ingested: Any
) -> None:
    resp = get(http, token_for, "admin", "documents")
    assert resp.status_code == 200
    docs = resp.json()["documents"]
    assert {d["doc_ref"] for d in docs} >= {"SP-04", "SP-09", "SS-11"}
    assert all(d["chunk_count"] > 0 for d in docs)
    assert "content" not in docs[0]


def test_platform_admin_sees_the_redacted_audit_log(http: httpx.Client, token_for: Any) -> None:
    body = get(http, token_for, "admin", "audit?limit=20").json()
    assert body["events"]
    assert body["chain_head"]["id"] >= body["events"][0]["id"]
    assert body["retention_enabled"] is False
    assert all("content_hmac" not in e for e in body["events"])


@pytest.mark.parametrize("user", ["sales.d03", "manager.d03", "analyst"])
def test_business_roles_cannot_open_admin_views(
    http: httpx.Client, token_for: Any, user: str
) -> None:
    assert get(http, token_for, user, "documents").status_code == 403
    assert get(http, token_for, user, "audit").status_code == 403

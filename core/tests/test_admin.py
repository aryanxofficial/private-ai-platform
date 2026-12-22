"""Admin views (M6): permission-gated, audited, content-free."""

from __future__ import annotations

from typing import Any


def test_documents_need_knowledge_manage(app_client: Any, bearer: Any, fake_audit: Any) -> None:
    with app_client() as c:
        ok = c.get("/v1/admin/documents", headers=bearer(groups=["/acme/admins"]))
        denied = c.get("/v1/admin/documents", headers=bearer())
    assert ok.status_code == 200
    assert ok.json()["documents"][0]["doc_ref"] == "PB-01"
    assert denied.status_code == 403
    views = [
        (r["resource"], r["decision"]) for r in fake_audit.rows if r["event_type"] == "admin.viewed"
    ]
    assert views == [("admin:documents", "allow"), ("admin:documents", "deny")]


def test_audit_view_needs_audit_read(app_client: Any, bearer: Any) -> None:
    with app_client() as c:
        ok = c.get(
            "/v1/admin/audit",
            params={"limit": 1, "event_type": "chat.received"},
            headers=bearer(groups=["/acme/admins"]),
        )
        denied = c.get("/v1/admin/audit", headers=bearer(groups=["/acme/investigators"]))
        bad = c.get(
            "/v1/admin/audit",
            params={"event_type": "x'; drop"},
            headers=bearer(groups=["/acme/admins"]),
        )
    body = ok.json()
    assert body["events"] == [{"id": 2, "event_type": "chat.received"}]
    assert body["chain_head"]["id"] == 2
    assert body["retention_enabled"] is False
    assert denied.status_code == 403  # payload readers don't get the audit log by default
    assert bad.status_code == 422

from __future__ import annotations

import uuid
from typing import Any


def test_me_returns_roles_attributes_and_permissions(app_client: Any, bearer: Any) -> None:
    with app_client() as c:
        resp = c.get("/v1/me", headers=bearer())
    assert resp.status_code == 200
    body = resp.json()
    assert body["roles"] == ["branch_staff"]
    assert body["attributes"] == {"branch_id": "B07"}
    assert body["permissions"] == [
        "knowledge:read:internal",
        "knowledge:read:public",
        "orders:read",
        "orders:read_pii",
    ]


def test_me_requires_bearer_token(app_client: Any) -> None:
    with app_client() as c:
        resp = c.get("/v1/me")
    assert resp.status_code == 401
    assert resp.headers["WWW-Authenticate"].startswith("Bearer")


def test_invalid_token_gets_generic_error(app_client: Any, bearer: Any, capsys: Any) -> None:
    with app_client() as c:
        resp = c.get("/v1/me", headers=bearer(aud="account"))
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid token"}  # the reason is not revealed
    assert '"reason": "wrong_audience"' in capsys.readouterr().out  # ...but it is logged


def test_token_not_logged(app_client: Any, bearer: Any, capsys: Any) -> None:
    headers = bearer(aud="account")
    with app_client() as c:
        c.get("/v1/me", headers=headers)
    assert headers["Authorization"].split()[1] not in capsys.readouterr().out


def test_session_start_is_audited_without_content(
    app_client: Any, bearer: Any, services: Any
) -> None:
    with app_client() as c:
        resp = c.post("/v1/sessions", headers=bearer())
    assert resp.status_code == 201
    [row] = services["audit"].rows
    assert row["event_type"] == "session.started"
    assert row["decision"] == "allow"
    assert str(row["user_id"]) == resp.json()["user_id"]
    assert row["content_hmac"] is None


def test_conversations_are_owner_only(app_client: Any, bearer: Any, services: Any) -> None:
    with app_client() as c:
        created = c.post("/v1/conversations", headers=bearer()).json()
        own = c.get(f"/v1/conversations/{created['id']}", headers=bearer())
        other = c.get(f"/v1/conversations/{created['id']}", headers=bearer(sub="someone-else"))
        missing = c.get(f"/v1/conversations/{uuid.uuid4()}", headers=bearer())
    assert own.status_code == 200
    assert other.status_code == 404  # indistinguishable from a missing conversation
    assert missing.status_code == 404
    denials = [r for r in services["audit"].rows if r["decision"] == "deny"]
    assert [r["reason"] for r in denials] == ["not_found_or_not_owner"] * 2

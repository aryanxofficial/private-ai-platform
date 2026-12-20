from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from byon.api.app import create_app
from byon.config.settings import Settings


def client(idp: Any) -> TestClient:
    return TestClient(create_app(Settings(), readiness_checks=[], jwks_transport=idp.transport))


def test_me_returns_roles_attributes_and_permissions(idp: Any, bearer: Any) -> None:
    with client(idp) as c:
        resp = c.get("/v1/me", headers=bearer())
    assert resp.status_code == 200
    body = resp.json()
    assert body["roles"] == ["branch_staff"]
    assert body["attributes"] == {"branch_id": "B07"}
    assert body["permissions"] == ["knowledge:read:*", "orders:read"]


def test_me_requires_bearer_token(idp: Any) -> None:
    with client(idp) as c:
        resp = c.get("/v1/me")
    assert resp.status_code == 401
    assert resp.headers["WWW-Authenticate"].startswith("Bearer")


def test_invalid_token_gets_generic_error(idp: Any, bearer: Any, capsys: Any) -> None:
    with client(idp) as c:
        resp = c.get("/v1/me", headers=bearer(aud="account"))
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid token"}  # the reason is not revealed
    assert '"reason": "wrong_audience"' in capsys.readouterr().out  # ...but it is logged


def test_token_not_logged(idp: Any, bearer: Any, capsys: Any) -> None:
    headers = bearer(aud="account")
    with client(idp) as c:
        c.get("/v1/me", headers=headers)
    assert headers["Authorization"].split()[1] not in capsys.readouterr().out

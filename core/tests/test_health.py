from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from byon.api.app import create_app
from byon.config.settings import Settings
from byon.domain.health import CheckResult, CheckStatus


def _check(name: str, status: CheckStatus, *, required: bool = True):
    async def check() -> CheckResult:
        return CheckResult(name, status, required=required, reason=None if status == "ok" else "x")

    check.check_name = name
    return check


@pytest.fixture
def make_client() -> Iterator:
    clients: list[TestClient] = []

    def factory(*checks):
        client = TestClient(create_app(Settings(env="test"), readiness_checks=list(checks)))
        client.__enter__()
        clients.append(client)
        return client

    yield factory
    for c in clients:
        c.__exit__(None, None, None)


def test_healthz_is_ok_without_dependencies(make_client) -> None:
    client = make_client(_check("platform_db", CheckStatus.ERROR))
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_readyz_ready_when_all_ok(make_client) -> None:
    client = make_client(
        _check("platform_db", CheckStatus.OK), _check("llm", CheckStatus.OK, required=False)
    )
    resp = client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_readyz_degraded_when_optional_unavailable(make_client) -> None:
    client = make_client(
        _check("platform_db", CheckStatus.OK),
        _check("llm", CheckStatus.UNAVAILABLE, required=False),
    )
    resp = client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "degraded"
    assert resp.json()["checks"]["llm"]["status"] == "unavailable"


def test_readyz_not_ready_when_required_fails(make_client) -> None:
    client = make_client(
        _check("platform_db", CheckStatus.ERROR), _check("llm", CheckStatus.OK, required=False)
    )
    resp = client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json()["status"] == "not_ready"


def test_readyz_times_out_slow_check(make_client) -> None:
    import asyncio

    async def slow() -> CheckResult:
        await asyncio.sleep(5)
        return CheckResult("slow", CheckStatus.OK)

    slow.check_name = "slow"
    client = TestClient(
        create_app(Settings(env="test", readiness_timeout_s=0.05), readiness_checks=[slow])
    )
    with client:
        resp = client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json()["checks"]["slow"]["reason"] == "timeout"


def test_request_id_header_is_server_generated(make_client) -> None:
    client = make_client()
    resp = client.get("/healthz", headers={"X-Request-ID": "attacker-chosen"})
    assert resp.headers["X-Request-ID"] != "attacker-chosen"
    assert len(resp.headers["X-Request-ID"]) == 36

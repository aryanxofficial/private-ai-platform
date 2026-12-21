from __future__ import annotations

from typing import Any

import pytest


def test_list_shows_only_permitted_tools(app_client: Any, bearer: Any) -> None:
    with app_client() as c:
        staff = c.get("/v1/tools", headers=bearer()).json()
        analyst = c.get("/v1/tools", headers=bearer(groups=["/acme/analysts"])).json()
    assert [t["name"] for t in staff] == [
        "docs.search",
        "orders.search",
        "orders.for_my_branch",
        "orders.customers",
    ]
    assert [t["name"] for t in analyst] == ["reports.summary"]
    assert "branch" not in str(staff[2]["parameters"])


def test_invoke_disabled_by_default(app_client: Any, bearer: Any) -> None:
    with app_client() as c:
        assert (
            c.post("/v1/tools/orders.search/invoke", json={}, headers=bearer()).status_code == 404
        )


@pytest.fixture
def tool_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYON_ENABLE_TOOL_API", "true")


@pytest.mark.usefixtures("tool_api")
def test_invoke_maps_refusals_to_generic_errors(app_client: Any, bearer: Any) -> None:
    with app_client() as c:
        ok = c.post("/v1/tools/orders.search/invoke", json={"status": "open"}, headers=bearer())
        denied = c.post("/v1/tools/reports.summary/invoke", json={}, headers=bearer())
        bad = c.post("/v1/tools/orders.search/invoke", json={"status": "x"}, headers=bearer())
        unknown = c.post("/v1/tools/nope.nope/invoke", json={}, headers=bearer())
    assert ok.status_code == 200
    assert ok.json()["rows"] == [[1], [2]]
    assert (denied.status_code, denied.json()["detail"]) == (
        403,
        "this request is outside your permissions",
    )
    assert "missing_permission" not in denied.text  # the internal reason stays in the audit log
    assert bad.status_code == 422
    assert unknown.status_code == 404

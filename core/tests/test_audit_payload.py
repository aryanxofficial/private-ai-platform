"""Opt-in payload retention (architecture §6.10): config rules and the read endpoint."""

from __future__ import annotations

from typing import Any

import pytest

from byon.config.deployment import PayloadRetention


def test_retention_is_off_by_default() -> None:
    assert PayloadRetention().enabled is False


@pytest.mark.parametrize(
    "raw",
    [
        {"enabled": True},
        {"enabled": True, "retention_days": 7},
        {"enabled": True, "justification": "incident 42 investigation"},
        {"enabled": True, "retention_days": 90, "justification": "incident 42 investigation"},
        {"enabled": True, "retention_days": 0, "justification": "incident 42 investigation"},
    ],
)
def test_enabling_needs_a_bounded_period_and_a_justification(raw: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"retention_days|justification"):
        PayloadRetention.model_validate(raw)


def test_valid_opt_in() -> None:
    r = PayloadRetention.model_validate(
        {"enabled": True, "retention_days": 7, "justification": "incident 42 investigation"}
    )
    assert r.retention_days == 7


def test_me_reports_retention_off(app_client: Any, bearer: Any) -> None:
    with app_client() as c:
        assert c.get("/v1/me", headers=bearer()).json()["payload_retention"] is False


def test_reading_payloads_needs_its_own_permission_and_is_audited(
    app_client: Any, bearer: Any, fake_audit: Any
) -> None:
    with app_client() as c:
        denied = c.get("/v1/audit/events/5/payload", headers=bearer(groups=["/acme/admins"]))
        allowed = c.get(
            "/v1/audit/events/5/payload", headers=bearer(groups=["/acme/investigators"])
        )
    assert denied.status_code == 403  # platform admins don't get it by default
    assert allowed.status_code == 404  # retention is off: nothing to read
    reads = [r for r in fake_audit.rows if r["event_type"] == "audit.payload_read"]
    assert [(r["decision"], r["reason"]) for r in reads] == [
        ("deny", "missing_permission"),
        ("allow", "ok"),
    ]

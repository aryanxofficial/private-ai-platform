from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from byon.config.deployment import DeploymentConfigError, load_deployment
from byon.domain.principal import Principal
from byon.tools.registry import ToolRegistry, llm_schema
from byon.tools.service import (
    ToolArgsError,
    ToolContext,
    ToolDeniedError,
    ToolNotFoundError,
    ToolService,
)

FIXTURE = Path(__file__).parent / "fixtures" / "deployment"


def principal(*roles: str, **attrs: str) -> Principal:
    return Principal(
        subject="s", username="u", client_id="c", roles=frozenset(roles), attributes=attrs
    )


@pytest.fixture
def setup(fake_audit: Any, fake_executor: Any) -> Any:
    deployment = load_deployment(FIXTURE)
    return (
        ToolService(ToolRegistry(deployment), fake_executor, fake_audit, deployment.roles),
        fake_audit,
        fake_executor,
    )


def ctx(p: Principal) -> ToolContext:
    return ToolContext(p, uuid.uuid4(), uuid.uuid4())


def invoke(svc: ToolService, name: str, args: dict[str, Any], p: Principal) -> Any:
    return asyncio.run(svc.invoke(name, args, ctx(p)))


def test_visible_tools_follow_permissions(setup: Any) -> None:
    svc, _, _ = setup
    assert [t.name for t in svc.visible(principal("analyst"))] == ["reports.summary"]
    staff = [t.name for t in svc.visible(principal("branch_staff", branch_id="B07"))]
    assert staff == ["docs.search", "orders.search", "orders.for_my_branch", "orders.customers"]
    # Scoped tool hidden when the scope attribute is missing.
    assert [t.name for t in svc.visible(principal("branch_staff"))] == [
        "docs.search",
        "orders.search",
    ]
    assert svc.visible(principal()) == []


def test_allowed_call_executes_and_is_audited(setup: Any) -> None:
    svc, audit, executor = setup
    result = invoke(
        svc,
        "orders.search",
        {"status": "open", "max_total": 500.0, "note": "SECRET-NOTE"},
        principal("branch_staff"),
    )
    assert result.rows == [[1], [2]]
    assert executor.calls == [
        ("orders.search", {"status": "open", "max_total": 500, "note": "SECRET-NOTE"})
    ]
    types = [r["event_type"] for r in audit.rows]
    assert types == ["policy.decision", "tool.executed"]
    executed = audit.rows[-1]
    details = json.loads(executed["details"])
    assert details["args"] == {"status": "open", "max_total": 500, "text_args": ["note"]}
    assert details["row_count"] == 2
    assert "SECRET-NOTE" not in json.dumps(audit.rows, default=str)
    assert executed["content_hmac"]  # free text kept only as a keyed hash


def test_denied_call_never_reaches_the_database(setup: Any) -> None:
    svc, audit, executor = setup
    with pytest.raises(ToolDeniedError):
        invoke(svc, "orders.search", {}, principal("analyst"))
    assert executor.calls == []
    assert audit.rows[-1]["decision"] == "deny"
    assert audit.rows[-1]["reason"] == "missing_permission:orders:read"


def test_unknown_tool(setup: Any) -> None:
    svc, audit, _ = setup
    with pytest.raises(ToolNotFoundError):
        invoke(svc, "shell.exec", {}, principal("admin"))
    assert audit.rows[-1]["reason"] == "unknown_tool"


@pytest.mark.parametrize(
    "args",
    [
        {"status": "deleted"},  # not in enum
        {"max_total": -5},  # below minimum
        {"max_total": "lots"},  # wrong type
        {"note": "x" * 41},  # too long
        {"unexpected": 1},  # extra keys are rejected
        {"branch": "B99"},  # LLM trying to set a platform-bound param on another tool
    ],
)
def test_invalid_args_rejected_before_execution(setup: Any, args: dict[str, Any]) -> None:
    svc, audit, executor = setup
    with pytest.raises(ToolArgsError):
        invoke(svc, "orders.search", args, principal("branch_staff"))
    assert executor.calls == []
    assert audit.rows[-1]["reason"] == "invalid_args"
    assert "x" * 41 not in json.dumps(audit.rows, default=str)


def test_bound_param_comes_from_principal_and_cannot_be_overridden(setup: Any) -> None:
    svc, _, executor = setup
    p = principal("branch_staff", branch_id="B07")
    invoke(svc, "orders.for_my_branch", {}, p)
    assert executor.calls[-1] == ("orders.for_my_branch", {"branch": "B07"})
    with pytest.raises(ToolArgsError):
        invoke(svc, "orders.for_my_branch", {"branch": "B01"}, p)


def test_scoped_tool_denied_without_attribute(setup: Any) -> None:
    svc, audit, executor = setup
    with pytest.raises(ToolDeniedError):
        invoke(svc, "orders.for_my_branch", {}, principal("branch_staff"))
    assert audit.rows[-1]["reason"] == "missing_scope_attribute:branch_id"
    assert executor.calls == []


def test_llm_schema_hides_bound_params(setup: Any) -> None:
    svc, _, _ = setup
    schema = llm_schema(svc.registry.get("orders.for_my_branch"))
    assert schema["properties"] == {}
    assert schema["additionalProperties"] is False


def test_unsafe_tool_sql_fails_deployment_load(tmp_path: Path) -> None:
    import shutil

    shutil.copytree(FIXTURE, tmp_path / "d")
    (tmp_path / "d/config/tools/evil.yaml").write_text(
        "tools:\n  - name: evil.drop\n    description: definitely harmless\n    source: sql\n"
        "    required_permission: orders:read\n    connection: shop\n"
        "    sql: DROP TABLE sales.v_orders\n"
    )
    with pytest.raises(DeploymentConfigError, match=r"evil.drop: must be a SELECT"):
        ToolRegistry(load_deployment(tmp_path / "d"))

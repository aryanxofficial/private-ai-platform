"""M3: row scopes are fail-closed and resolved from the granting roles; masks apply
before results go anywhere."""

from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from byon.config.deployment import DeploymentConfigError, load_deployment
from byon.domain.principal import Principal
from byon.policy.tools import authorize_tool, bound_values, resolve_scope
from byon.tools.masking import mask_value
from byon.tools.registry import ToolRegistry
from byon.tools.service import ToolArgsError, ToolContext, ToolDeniedError, ToolService
from byon.tools.sql_executor import QueryResult

FIXTURE = Path(__file__).parent / "fixtures" / "deployment"
CFG = load_deployment(FIXTURE)
TOOL = CFG.tools["orders.customers"]


def who(*roles: str, **attrs: str) -> Principal:
    return Principal("s", "u", "c", frozenset(roles), MappingProxyType(attrs))


def test_scoped_role_binds_own_value() -> None:
    p = who("branch_staff", branch_id="B07")
    assert bound_values(p, TOOL, CFG.roles) == {"scope_all": False, "scope_value": "B07"}


def test_unscoped_role_sees_all_rows() -> None:
    assert bound_values(who("auditor"), TOOL, CFG.roles) == {"scope_all": True, "scope_value": None}


def test_union_of_roles_unscoped_wins() -> None:
    scope = resolve_scope(who("branch_staff", "auditor", branch_id="B07"), TOOL, CFG.roles)
    assert scope is not None
    assert scope.all_rows


@pytest.mark.parametrize(
    ("principal", "reason"),
    [
        (who("branch_staff"), "no_row_scope:branch_id"),  # scoped role, attribute missing
        (
            who("region_staff", region_id="R1"),
            "no_row_scope:branch_id",
        ),  # scoped by another attribute
        (who("analyst"), "missing_permission:orders:read"),
    ],
)
def test_denials(principal: Principal, reason: str) -> None:
    decision = authorize_tool(principal, TOOL, CFG.roles)
    assert (decision.allowed, decision.reason) == (False, reason)


def test_bound_values_never_open_an_unresolved_scope() -> None:
    with pytest.raises(PermissionError):
        bound_values(who("branch_staff"), TOOL, CFG.roles)


@pytest.mark.parametrize(
    ("value", "kind", "masked"),
    [
        ("+91 01234 56789", "last4", "******6789"),
        ("a@b.com", "redact", "[hidden]"),
        (None, "redact", None),
        ("12", "last4", "[hidden]"),
    ],
)
def test_mask_value(value: Any, kind: str, masked: Any) -> None:
    assert mask_value(value, kind) == masked


class _Exec:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    async def run(self, tool: Any, values: dict[str, Any]) -> QueryResult:
        self.values = values
        return QueryResult(
            ["id", "email", "phone"], [[1, "a@b.com", "+91 01234 56789"]], False, 1.0
        )


def run(principal: Principal, args: dict[str, Any], audit: Any) -> tuple[QueryResult, _Exec]:
    ex = _Exec()
    svc = ToolService(ToolRegistry(CFG), ex, audit, CFG.roles)
    ctx = ToolContext(principal, uuid.uuid4(), uuid.uuid4())
    return asyncio.run(svc.invoke("orders.customers", args, ctx)), ex


def test_masks_apply_without_pii_permission(fake_audit: Any) -> None:
    result, _ex = run(who("auditor"), {}, fake_audit)
    assert result.rows == [[1, "[hidden]", "******6789"]]
    details = json.loads(fake_audit.rows[-1]["details"])
    assert details["masked"] == ["email", "phone"]
    assert details["scope"] == "all"
    assert "a@b.com" not in json.dumps(fake_audit.rows, default=str)


def test_no_masks_with_pii_permission(fake_audit: Any) -> None:
    result, ex = run(who("branch_staff", branch_id="B07"), {}, fake_audit)
    assert result.rows == [[1, "a@b.com", "+91 01234 56789"]]
    assert ex.values["scope_value"] == "B07"
    assert json.loads(fake_audit.rows[-1]["details"])["scope"] == "branch_id=B07"


@pytest.mark.parametrize("args", [{"scope_all": True}, {"scope_value": "B01"}])
def test_model_cannot_set_scope(fake_audit: Any, args: dict[str, Any]) -> None:
    with pytest.raises(ToolArgsError):
        run(who("branch_staff", branch_id="B07"), args, fake_audit)


def test_scoped_role_without_attribute_is_denied_before_sql(fake_audit: Any) -> None:
    with pytest.raises(ToolDeniedError):
        run(who("branch_staff"), {}, fake_audit)


def test_sql_must_use_both_scope_params(tmp_path: Path) -> None:
    shutil.copytree(FIXTURE, tmp_path / "d")
    tools = tmp_path / "d/config/tools/orders.yaml"
    tools.write_text(
        tools.read_text().replace("WHERE (:scope_all OR branch_id = :scope_value)", "WHERE TRUE")
    )
    with pytest.raises(DeploymentConfigError, match="declared but unused"):
        ToolRegistry(load_deployment(tmp_path / "d"))


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            "connection: shop\n    params:\n      name",
            "connection: nowhere\n    params:\n      name",
            "unknown connection",
        ),
        ("row_scope: {attribute: branch_id}", "row_scope: {attribute: shoe_size}", "not mapped"),
    ],
)
def test_tool_references_are_validated(tmp_path: Path, old: str, new: str, message: str) -> None:
    shutil.copytree(FIXTURE, tmp_path / "d")
    tools = tmp_path / "d/config/tools/orders.yaml"
    assert old in tools.read_text()
    tools.write_text(tools.read_text().replace(old, new))
    with pytest.raises(DeploymentConfigError, match=message):
        load_deployment(tmp_path / "d")


def test_unknown_collection_rejected(tmp_path: Path) -> None:
    shutil.copytree(FIXTURE, tmp_path / "d")
    docs = tmp_path / "d/config/tools/docs.yaml"
    docs.write_text(docs.read_text().replace("[public, internal, secret]", "[public, nonexistent]"))
    with pytest.raises(DeploymentConfigError, match="unknown collections"):
        load_deployment(tmp_path / "d")

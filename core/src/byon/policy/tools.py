"""Tool authorisation (architecture §6.3). Runs before every execution; the LLM's
choice of tool is a request, never a permission."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from byon.config.deployment import RoleSpec, ToolSpec
from byon.domain.principal import Principal
from byon.policy.permissions import effective_permissions, grants


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    reason: str

    @classmethod
    def allow(cls) -> Decision:
        return cls(True, "permitted")

    @classmethod
    def deny(cls, reason: str) -> Decision:
        return cls(False, reason)


def allowed_collections(
    principal: Principal, tool: ToolSpec, roles: Mapping[str, RoleSpec]
) -> list[str]:
    """Collections of a knowledge tool this principal may read (architecture §6.5)."""
    held = effective_permissions(principal, roles)
    return [c for c in tool.collections if grants(held, f"knowledge:read:{c}")]


@dataclass(frozen=True, slots=True)
class Scope:
    """How a row-scoped tool is bound for this caller."""

    all_rows: bool
    value: str | None


def resolve_scope(
    principal: Principal, tool: ToolSpec, roles: Mapping[str, RoleSpec]
) -> Scope | None:
    """Row scope from the roles that actually grant the tool's permission.

    Any granting role without a scope attribute (e.g. a regional analyst) sees all rows.
    Otherwise every granting role is scoped, and the caller sees rows matching their own
    attribute. Returns None (deny) if a scoped role's attribute is missing, or if a
    granting role is scoped by a different attribute than the tool understands."""
    if tool.row_scope is None:
        raise ValueError(f"{tool.name} has no row scope")
    granting = [
        roles[r]
        for r in principal.roles
        if r in roles and grants(roles[r].permissions, tool.required_permission)
    ]
    if any(r.scope_attribute is None for r in granting):
        return Scope(all_rows=True, value=None)
    if any(r.scope_attribute != tool.row_scope.attribute for r in granting):
        return None
    value = principal.attributes.get(tool.row_scope.attribute)
    return Scope(all_rows=False, value=value) if value else None


def masked_columns(principal: Principal, tool: ToolSpec, roles: Mapping[str, RoleSpec]) -> set[str]:
    held = effective_permissions(principal, roles)
    return {col for col, p in tool.column_policies.items() if not grants(held, p.unless_permission)}


def authorize_tool(principal: Principal, tool: ToolSpec, roles: Mapping[str, RoleSpec]) -> Decision:
    if tool.source == "knowledge":
        if not allowed_collections(principal, tool, roles):
            return Decision.deny("no_permitted_collections")
        return Decision.allow()
    if not grants(effective_permissions(principal, roles), tool.required_permission):
        return Decision.deny(f"missing_permission:{tool.required_permission}")
    for bound in tool.bound_params.values():
        if bound.attribute not in principal.attributes:
            return Decision.deny(f"missing_scope_attribute:{bound.attribute}")
    if tool.row_scope and resolve_scope(principal, tool, roles) is None:
        return Decision.deny(f"no_row_scope:{tool.row_scope.attribute}")
    return Decision.allow()


def visible_tools(
    principal: Principal, tools: Iterable[ToolSpec], roles: Mapping[str, RoleSpec]
) -> list[ToolSpec]:
    """Only tools the principal may run are ever shown to the planner (fewer choices,
    and nothing to talk the model into)."""
    return [t for t in tools if authorize_tool(principal, t, roles).allowed]


def bound_values(
    principal: Principal, tool: ToolSpec, roles: Mapping[str, RoleSpec]
) -> dict[str, Any]:
    """Platform-filled parameters. Call only after authorize_tool allowed the call.
    For knowledge tools this is the collection allowlist: the model never chooses it."""
    values: dict[str, Any] = {
        name: principal.attributes[b.attribute] for name, b in tool.bound_params.items()
    }
    if tool.source == "knowledge":
        values["collections"] = allowed_collections(principal, tool, roles)
    if tool.row_scope:
        scope = resolve_scope(principal, tool, roles)
        if scope is None:  # authorize_tool denies first; never bind an open scope
            raise PermissionError("row scope unresolved")
        values[tool.row_scope.all_param] = scope.all_rows
        values[tool.row_scope.value_param] = scope.value
    return values

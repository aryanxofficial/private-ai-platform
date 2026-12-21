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
    return values

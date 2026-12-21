"""Deployment package loading (architecture §8.3).

A deployment package is a directory of YAML files describing one customer: identity
mapping, roles and (later) tools, collections and MCP servers. The core validates it at
startup and fails fast; it never imports the package's code.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PERMISSION_RE = re.compile(r"^[a-z_]+(:[a-z_*]+)+$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AttributeSpec(_Strict):
    claim: str
    pattern: str | None = None

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str | None) -> str | None:
        if value is not None:
            re.compile(value)
        return value


class IdentityMapping(_Strict):
    groups_claim: str = "groups"
    group_roles: dict[str, list[str]] = Field(default_factory=dict)
    attributes: dict[str, AttributeSpec] = Field(default_factory=dict)


class RoleSpec(_Strict):
    description: str = ""
    scope_attribute: str | None = None
    permissions: list[str]

    @field_validator("permissions")
    @classmethod
    def _well_formed(cls, perms: list[str]) -> list[str]:
        bad = [p for p in perms if not PERMISSION_RE.match(p)]
        if bad:
            raise ValueError(f"malformed permissions: {bad}")
        return perms


TOOL_NAME_RE = r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$"
IDENT_RE = r"^[a-z][a-z0-9_]*$"


class ConnectionSpec(_Strict):
    """A read-only database connection for SQL tools. The password comes from a secret
    file named here; the file name is not secret, its content is."""

    kind: Literal["postgres"] = "postgres"
    host: str
    port: int = 5432
    database: str
    user: str
    password_secret: str = Field(pattern=IDENT_RE)
    # Every relation a tool's SQL may reference ("schema.name"). Checked at load time.
    allowed_relations: list[str]


class ParamSpec(_Strict):
    """An argument the LLM may fill. A deliberately small subset of JSON Schema."""

    type: Literal["string", "integer", "number", "boolean"]
    description: str = ""
    enum: list[str | int] | None = None
    minimum: float | None = None
    maximum: float | None = None
    max_length: int | None = Field(default=None, ge=1, le=500)
    pattern: str | None = None


class BoundParam(_Strict):
    """A parameter the platform fills from the Principal. Never visible to the LLM."""

    attribute: str


class ToolSpec(_Strict):
    name: str = Field(pattern=TOOL_NAME_RE)
    description: str = Field(min_length=10, max_length=300)
    source: Literal["sql"]
    required_permission: str = Field(pattern=PERMISSION_RE.pattern)
    connection: str
    params: dict[str, ParamSpec] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=list)
    bound_params: dict[str, BoundParam] = Field(default_factory=dict)
    sql: str
    max_rows: int = Field(default=50, ge=1, le=200)
    timeout_s: float = Field(default=5.0, gt=0, le=10)

    @model_validator(mode="after")
    def _params_consistent(self) -> ToolSpec:
        names = set(self.params) | set(self.bound_params)
        if len(names) != len(self.params) + len(self.bound_params):
            raise ValueError(f"{self.name}: a parameter is both LLM-filled and platform-bound")
        if not set(self.required) <= set(self.params):
            raise ValueError(f"{self.name}: required lists unknown params")
        bad = [n for n in names if not re.match(IDENT_RE, n)]
        if bad:
            raise ValueError(f"{self.name}: invalid parameter names {bad}")
        return self


class AssistantSpec(_Strict):
    """Deployment-specific guidance for prompts (units, vocabulary). The core prompts stay
    generic; anything customer-specific is added here."""

    planner_hints: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=10
    )
    answer_hints: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=10
    )


class DeploymentConfig(_Strict):
    name: str
    display_name: str = ""
    description: str = ""
    identity: IdentityMapping
    roles: dict[str, RoleSpec]
    connections: dict[str, ConnectionSpec] = Field(default_factory=dict)
    tools: dict[str, ToolSpec] = Field(default_factory=dict)
    assistant: AssistantSpec = Field(default_factory=AssistantSpec)

    @model_validator(mode="after")
    def _references_resolve(self) -> DeploymentConfig:
        unknown = {r for rs in self.identity.group_roles.values() for r in rs} - set(self.roles)
        if unknown:
            raise ValueError(f"group_roles references undefined roles: {sorted(unknown)}")
        for name, role in self.roles.items():
            if role.scope_attribute and role.scope_attribute not in self.identity.attributes:
                raise ValueError(
                    f"role {name}: scope_attribute {role.scope_attribute!r} is not mapped"
                )
        return self


class DeploymentConfigError(RuntimeError):
    """The deployment package is missing, unreadable or invalid."""


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DeploymentConfigError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise DeploymentConfigError(f"{path} must contain a mapping")
    return data


def load_deployment(directory: Path) -> DeploymentConfig:
    config_dir = directory / "config"
    raw = _read_yaml(config_dir / "deployment.yaml") | _read_yaml(config_dir / "roles.yaml")
    tools: dict[str, Any] = {}
    for path in sorted((config_dir / "tools").glob("*.yaml")):
        for entry in _read_yaml(path).get("tools", []):
            name = entry.get("name") if isinstance(entry, dict) else None
            if not isinstance(name, str) or name in tools:
                raise DeploymentConfigError(f"{path}: missing or duplicate tool name {name!r}")
            tools[name] = entry
    raw["tools"] = tools
    try:
        return DeploymentConfig.model_validate(raw)
    except ValueError as exc:
        raise DeploymentConfigError(f"invalid deployment package {directory}: {exc}") from exc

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
    # Presentation and checks (D18): how the applied filter is shown to the user, and
    # which quantity extracted from the question it must agree with.
    label: str | None = Field(default=None, max_length=60)
    format: Literal["text", "integer", "inr"] = "text"
    quantity: str | None = Field(default=None, pattern=IDENT_RE)
    # Which side of a range this parameter is; lets the platform place a stated amount
    # ("under 1 million" -> the max param) without relying on the model.
    bound: Literal["min", "max"] | None = None


ValueFormat = Literal["text", "integer", "inr", "date"]


class ColumnSpec(_Strict):
    label: str = Field(max_length=60)
    format: ValueFormat = "text"


class Caveat(_Strict):
    """A fixed note shown when the question mentions any of ``when`` (case-insensitive),
    e.g. asking for on-road prices when only ex-showroom prices exist."""

    when: list[Annotated[str, Field(min_length=2, max_length=40)]] = Field(min_length=1)
    text: str = Field(max_length=300)


class Presentation(_Strict):
    """Deterministic answer composition (D18). Templates may use {row_count}, {filters},
    {total:col}, {min:col}, {max:col} and {value:col} (first row); values are formatted
    by the column's format. No expressions, no code."""

    title: str = Field(max_length=80)
    summary: str = Field(max_length=300)
    empty: str = Field(max_length=300)
    notes: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=5)
    caveats: list[Caveat] = Field(default_factory=list, max_length=5)


class RowScope(_Strict):
    """Row-level scope (architecture §6.3), fail-closed by construction.

    The platform binds two parameters the model never sees: ``all_param`` is true only
    when the caller holds an *unscoped* role granting the tool, and ``value_param`` is the
    caller's scope attribute. Tool SQL must read ``(:all_param OR col = :value_param)``, so a
    missing value matches nothing rather than everything.
    """

    attribute: str
    all_param: str = Field(default="scope_all", pattern=IDENT_RE)
    value_param: str = Field(default="scope_value", pattern=IDENT_RE)


class ColumnPolicy(_Strict):
    """Mask a result column unless the caller holds ``unless_permission``. Applied by the
    platform before rows reach the model, the answer or the UI."""

    mask: Literal["redact", "last4"]
    unless_permission: str = Field(pattern=PERMISSION_RE.pattern)


class BoundParam(_Strict):
    """A parameter the platform fills from the Principal. Never visible to the LLM."""

    attribute: str


class CollectionSpec(_Strict):
    description: str = Field(max_length=200)
    classification: Literal["internal", "restricted"] = "internal"


class ToolSpec(_Strict):
    name: str = Field(pattern=TOOL_NAME_RE)
    description: str = Field(min_length=10, max_length=300)
    source: Literal["sql", "knowledge"]
    # sql tools: the permission required. knowledge tools: a nominal value; access is
    # per collection (knowledge:read:<collection>).
    required_permission: str = Field(pattern=PERMISSION_RE.pattern)
    connection: str = ""
    # knowledge tools: the collections it searches (filtered to the caller's permissions).
    collections: list[str] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=10)
    params: dict[str, ParamSpec] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=list)
    bound_params: dict[str, BoundParam] = Field(default_factory=dict)
    row_scope: RowScope | None = None
    column_policies: dict[str, ColumnPolicy] = Field(default_factory=dict)
    sql: str = ""
    max_rows: int = Field(default=50, ge=1, le=200)
    timeout_s: float = Field(default=5.0, gt=0, le=10)
    # Display labels and formats for result columns; columns not listed are shown as text.
    columns: dict[str, ColumnSpec] = Field(default_factory=dict)
    presentation: Presentation | None = None
    # "template": the platform writes the answer from the rows (default, D18).
    # "llm": the model summarises the rows (only for tools that need prose).
    answer_mode: Literal["template", "llm"] = "template"

    def platform_params(self) -> list[str]:
        """Parameters the platform fills; never part of the model-facing schema."""
        scope = [self.row_scope.all_param, self.row_scope.value_param] if self.row_scope else []
        return [*self.bound_params, *scope]

    @model_validator(mode="after")
    def _params_consistent(self) -> ToolSpec:
        names = set(self.params) | set(self.platform_params())
        if len(names) != len(self.params) + len(self.platform_params()):
            raise ValueError(f"{self.name}: a parameter is both LLM-filled and platform-bound")
        if not set(self.required) <= set(self.params):
            raise ValueError(f"{self.name}: required lists unknown params")
        bad = [n for n in names if not re.match(IDENT_RE, n)]
        if bad:
            raise ValueError(f"{self.name}: invalid parameter names {bad}")
        if self.source == "sql" and (not self.sql or not self.connection or self.collections):
            raise ValueError(f"{self.name}: sql tools need sql and connection, and no collections")
        if self.source == "knowledge":
            if self.sql or self.connection or not self.collections or self.bound_params:
                raise ValueError(
                    f"{self.name}: knowledge tools need collections and no sql/connection"
                )
            if set(self.params) != {"query"} or self.answer_mode != "llm":
                raise ValueError(
                    f"{self.name}: knowledge tools take one 'query' param and answer_mode llm"
                )
        return self


class QuantitySpec(_Strict):
    """Deterministic extraction of amounts from the question, e.g. "2.5 million" -> 2500000.
    ``pattern`` must have two groups: the number and the unit (a key of ``units``)."""

    name: str = Field(pattern=IDENT_RE)
    pattern: str = Field(max_length=300)
    units: dict[str, float] = Field(min_length=1)
    # Words that, right before an amount, say which bound it is ("under" -> max).
    bounds: dict[Literal["min", "max"], list[Annotated[str, Field(max_length=30)]]] = Field(
        default_factory=dict
    )

    @field_validator("pattern")
    @classmethod
    def _two_groups(cls, value: str) -> str:
        if re.compile(value).groups != 2:
            raise ValueError("quantity pattern needs exactly two groups: number and unit")
        return value


class ExampleStep(_Strict):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class PlanExample(_Strict):
    """A worked example shown to the planner when its tools are visible to the caller."""

    question: str = Field(max_length=200)
    outcome: Literal["tools", "clarify", "out_of_scope"] = "tools"
    steps: list[ExampleStep] = Field(default_factory=list, max_length=3)


class AssistantSpec(_Strict):
    """Deployment-specific guidance for prompts (units, vocabulary). The core prompts stay
    generic; anything customer-specific is added here."""

    examples: list[PlanExample] = Field(default_factory=list, max_length=12)
    quantities: list[QuantitySpec] = Field(default_factory=list, max_length=5)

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
    collections: dict[str, CollectionSpec] = Field(default_factory=dict)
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
        attributes = set(self.identity.attributes)
        for tool in self.tools.values():
            if tool.source == "sql" and tool.connection not in self.connections:
                raise ValueError(f"tool {tool.name}: unknown connection {tool.connection!r}")
            if unknown_collections := set(tool.collections) - set(self.collections):
                raise ValueError(
                    f"tool {tool.name}: unknown collections {sorted(unknown_collections)}"
                )
            unmapped = {b.attribute for b in tool.bound_params.values()} - attributes
            if tool.row_scope and tool.row_scope.attribute not in attributes:
                unmapped.add(tool.row_scope.attribute)
            if unmapped:
                raise ValueError(
                    f"tool {tool.name}: attributes not mapped from tokens {sorted(unmapped)}"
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
    if (config_dir / "collections.yaml").exists():
        raw["collections"] = _read_yaml(config_dir / "collections.yaml").get("collections", {})
    try:
        return DeploymentConfig.model_validate(raw)
    except ValueError as exc:
        raise DeploymentConfigError(f"invalid deployment package {directory}: {exc}") from exc

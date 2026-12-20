"""Deployment package loading (architecture §8.3).

A deployment package is a directory of YAML files describing one customer: identity
mapping, roles and (later) tools, collections and MCP servers. The core validates it at
startup and fails fast; it never imports the package's code.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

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


class DeploymentConfig(_Strict):
    name: str
    display_name: str = ""
    description: str = ""
    identity: IdentityMapping
    roles: dict[str, RoleSpec]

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
    try:
        return DeploymentConfig.model_validate(raw)
    except ValueError as exc:
        raise DeploymentConfigError(f"invalid deployment package {directory}: {exc}") from exc

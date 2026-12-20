"""Tool registry: validated tool definitions, typed argument models, LLM-facing schemas."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, create_model

from byon.config.deployment import DeploymentConfig, DeploymentConfigError, ParamSpec, ToolSpec
from byon.tools.sql_guard import UnsafeSqlError, check_tool_sql


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _annotation(spec: ParamSpec) -> Any:
    if spec.enum is not None:
        base: Any = Literal[tuple(spec.enum)]
    elif spec.type == "string":
        base = Annotated[
            str, StringConstraints(max_length=spec.max_length or 200, pattern=spec.pattern)
        ]
    elif spec.type in ("integer", "number"):
        python_type = int if spec.type == "integer" else float
        base = Annotated[python_type, Field(ge=spec.minimum, le=spec.maximum)]
    else:
        base = bool
    return base


def build_args_model(tool: ToolSpec) -> type[BaseModel]:
    fields: dict[str, Any] = {}
    for name, spec in tool.params.items():
        ann = _annotation(spec)
        if name in tool.required:
            fields[name] = (ann, Field(description=spec.description))
        else:
            fields[name] = (ann | None, Field(default=None, description=spec.description))
    model_name = "Args_" + tool.name.replace(".", "_")
    return create_model(model_name, __base__=_Args, **fields)


def llm_schema(tool: ToolSpec) -> dict[str, Any]:
    """JSON schema of the LLM-fillable arguments only. Bound params never appear."""
    props: dict[str, Any] = {}
    for name, spec in tool.params.items():
        prop: dict[str, Any] = {"type": spec.type}
        for key, value in (
            ("description", spec.description or None),
            ("enum", spec.enum),
            ("minimum", spec.minimum),
            ("maximum", spec.maximum),
            ("maxLength", spec.max_length),
            ("pattern", spec.pattern),
        ):
            if value is not None:
                prop[key] = value
        props[name] = prop
    schema: dict[str, Any] = {"type": "object", "properties": props, "additionalProperties": False}
    if tool.required:
        schema["required"] = list(tool.required)
    return schema


class ToolRegistry:
    def __init__(self, deployment: DeploymentConfig) -> None:
        self._tools = dict(deployment.tools)
        self._args: dict[str, type[BaseModel]] = {}
        for name, tool in self._tools.items():
            conn = deployment.connections[tool.connection]
            try:
                check_tool_sql(tool.sql, conn.allowed_relations, [*tool.params, *tool.bound_params])
            except UnsafeSqlError as exc:
                raise DeploymentConfigError(f"tool {name}: {exc}") from exc
            self._args[name] = build_args_model(tool)

    def __iter__(self) -> Iterator[ToolSpec]:
        return iter(self._tools.values())

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def validate_args(self, name: str, raw: dict[str, Any]) -> dict[str, Any]:
        """Raises pydantic.ValidationError. Unknown keys (including bound params) fail."""
        return self._args[name].model_validate(raw).model_dump()

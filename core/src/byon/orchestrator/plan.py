"""The plan: the only structured thing the LLM produces (architecture §3.2). It names
visible tools and fills their LLM-facing arguments; everything else is decided in code."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from byon.config.deployment import ToolSpec
from byon.tools.registry import llm_schema

MAX_STEPS = 3


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["tools", "clarify", "out_of_scope"]
    steps: list[Step] = Field(default_factory=list, max_length=MAX_STEPS)
    clarification: str | None = Field(default=None, max_length=200)


def plan_schema(tools: list[ToolSpec]) -> dict[str, Any]:
    """Constrains generation: each step must be one *visible* tool with its own arguments."""
    variants = [
        {
            "type": "object",
            "properties": {"tool": {"type": "string", "enum": [t.name]}, "args": llm_schema(t)},
            "required": ["tool", "args"],
        }
        for t in tools
    ]
    steps: dict[str, Any] = {"type": "array", "maxItems": MAX_STEPS}
    if variants:
        steps["items"] = {"anyOf": variants}
    else:
        steps["maxItems"] = 0
    return {
        "type": "object",
        "properties": {
            "outcome": {"type": "string", "enum": ["tools", "clarify", "out_of_scope"]},
            "steps": steps,
            "clarification": {"type": "string", "maxLength": 200},
        },
        "required": ["outcome", "steps"],
    }

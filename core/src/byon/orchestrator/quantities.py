"""Deterministic extraction of amounts from the question (D18).

Small models misread units ("2.5 million") often enough to matter. The platform parses them
with the deployment's patterns, tells the planner the exact values, and checks the plan
against them before anything runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from byon.config.deployment import QuantitySpec, ToolSpec


@dataclass(frozen=True, slots=True)
class Quantity:
    name: str
    text: str
    value: int


def extract(question: str, specs: list[QuantitySpec]) -> list[Quantity]:
    found: list[Quantity] = []
    for spec in specs:
        units = {k.lower(): v for k, v in spec.units.items()}
        for match in re.finditer(spec.pattern, question, flags=re.IGNORECASE):
            number, unit = match.group(1), match.group(2)
            factor = units.get(unit.lower()) if unit else None
            if factor is None:
                continue
            try:
                found.append(
                    Quantity(spec.name, match.group(0).strip(), round(float(number) * factor))
                )
            except ValueError:
                continue
    return found


def missing_quantities(
    quantities: list[Quantity], steps: list[tuple[ToolSpec, dict[str, Any]]]
) -> list[Quantity]:
    """Quantities the question states but no step uses, for tools that accept them."""
    missing = []
    for q in quantities:
        relevant = [
            (tool, args)
            for tool, args in steps
            if any(p.quantity == q.name for p in tool.params.values())
        ]
        if not relevant:
            continue
        used = any(
            args.get(name) == q.value
            for tool, args in relevant
            for name, p in tool.params.items()
            if p.quantity == q.name
        )
        if not used:
            missing.append(q)
    return missing

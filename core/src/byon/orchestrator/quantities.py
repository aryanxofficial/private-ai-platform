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
    bound: str | None = None  # "min" / "max" when a direction word precedes the amount


def _bound(before: str, spec: QuantitySpec) -> str | None:
    """Direction from the words right before the amount, e.g. "under" -> max."""
    words = re.sub(r"[^a-z0-9 ]+", " ", before.lower()).split()[-4:]
    tail = " ".join(words)
    for bound, phrases in spec.bounds.items():
        for phrase in phrases:
            if tail == phrase.lower() or tail.endswith(" " + phrase.lower()):
                return bound
    return None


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
                value = round(float(number) * factor)
            except ValueError:
                continue
            bound = _bound(question[: match.start()], spec)
            found.append(Quantity(spec.name, match.group(0).strip(), value, bound))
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


def apply_bounded(
    quantities: list[Quantity], steps: list[tuple[ToolSpec, dict[str, Any]]]
) -> list[str]:
    """Set range parameters from amounts whose direction is unambiguous ("under 1 million"
    -> max_price = 1000000), overriding whatever the model wrote. If the model put that
    same amount on the opposite bound (e.g. "above 2 million" also as the max), and the
    question states no such amount for that bound, the misplaced value is removed.
    Returns the changed "tool.param" names, for the audit log."""
    changed = []
    stated = {(q.name, q.bound, q.value) for q in quantities}
    for q in quantities:
        if q.bound is None:
            continue
        opposite = "min" if q.bound == "max" else "max"
        for tool, args in steps:
            for name, p in tool.params.items():
                if p.quantity != q.name:
                    continue
                if p.bound == q.bound and args.get(name) != q.value:
                    args[name] = q.value
                    changed.append(f"{tool.name}.{name}")
                elif (
                    p.bound == opposite
                    and args.get(name) == q.value
                    and (q.name, opposite, q.value) not in stated
                    and (q.name, None, q.value) not in stated
                ):
                    args[name] = None
                    changed.append(f"{tool.name}.{name}:cleared")
    return changed

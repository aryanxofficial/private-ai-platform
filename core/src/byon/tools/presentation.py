"""Deterministic presentation of tool results (D18).

The model decides *what* to query. What the user reads about the result (counts, totals,
applied filters, labels, caveats) is computed here from the rows and the tool's YAML spec,
so it can't be hallucinated, padded with narration, or drift from the table.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from byon.config.deployment import ToolSpec

NO_VALUE = "\u2013"  # en dash for missing values
PLACEHOLDER = re.compile(r"\{([a-z_]+)(?::([a-z_][a-z0-9_]*))?\}")
SIMPLE = frozenset({"row_count", "filters"})
WITH_COLUMN = frozenset({"total", "min", "max", "value"})


class TemplateError(ValueError):
    pass


def check_template(template: str, columns: Sequence[str]) -> None:
    """Load-time validation: only known placeholders, and only declared columns."""
    stripped = PLACEHOLDER.sub("", template)
    if "{" in stripped or "}" in stripped:
        raise TemplateError(f"unsupported placeholder syntax in {template!r}")
    for name, column in PLACEHOLDER.findall(template):
        if name in SIMPLE and not column:
            continue
        if name in WITH_COLUMN and column:
            if column not in columns:
                raise TemplateError(f"{{{name}:{column}}} refers to an undeclared column")
            continue
        raise TemplateError(f"unknown placeholder {{{name}{':' + column if column else ''}}}")


def _indian_grouping(n: int) -> str:
    sign, digits = ("-", str(-n)) if n < 0 else ("", str(n))
    if len(digits) <= 3:
        return sign + digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ",".join([*groups, tail])


def format_value(value: Any, fmt: str) -> str:
    if value is None:
        return NO_VALUE
    if fmt == "inr" and isinstance(value, int | float):
        return "₹" + _indian_grouping(round(value))
    if fmt == "integer" and isinstance(value, int | float):
        return _indian_grouping(round(value))
    if fmt == "date" and isinstance(value, date):
        return value.isoformat()
    return str(value)


@dataclass(frozen=True, slots=True)
class AppliedFilter:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class Presented:
    title: str
    text: str
    labels: list[str]
    formats: list[str]
    filters: list[AppliedFilter] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def applied_filters(tool: ToolSpec, args: Mapping[str, Any]) -> list[AppliedFilter]:
    out = []
    for name, value in args.items():
        if value is None or name not in tool.params:
            continue
        spec = tool.params[name]
        out.append(
            AppliedFilter(spec.label or name.replace("_", " "), format_value(value, spec.format))
        )
    return out


def _render(
    template: str,
    tool: ToolSpec,
    columns: list[str],
    rows: list[list[Any]],
    filters: list[AppliedFilter],
) -> str:
    index = {c: i for i, c in enumerate(columns)}

    def numbers(col: str) -> list[float]:
        i = index.get(col)
        return [r[i] for r in rows if i is not None and isinstance(r[i], int | float)]

    def sub(match: re.Match[str]) -> str:
        name, col = match.group(1), match.group(2)
        if name == "row_count":
            return _indian_grouping(len(rows))
        if name == "filters":
            return ", ".join(f"{f.label}: {f.value}" for f in filters) or "no filters"
        fmt = tool.columns[col].format if col in tool.columns else "text"
        if name == "value":
            i = index.get(col)
            return format_value(rows[0][i] if rows and i is not None else None, fmt)
        if fmt == "date" and name in ("min", "max"):
            # ISO dates (as tools return them) order correctly as strings.
            i = index.get(col)
            dates = [str(r[i]) for r in rows if i is not None and r[i] is not None]
            return (min if name == "min" else max)(dates) if dates else NO_VALUE
        values = numbers(col)
        if not values:
            return NO_VALUE
        result = {"total": sum(values), "min": min(values), "max": max(values)}[name]
        return format_value(result, fmt)

    return PLACEHOLDER.sub(sub, template)


def present(
    tool: ToolSpec,
    args: Mapping[str, Any],
    columns: list[str],
    rows: list[list[Any]],
    truncated: bool,
    question: str,
) -> Presented:
    filters = applied_filters(tool, args)
    labels = [tool.columns[c].label if c in tool.columns else c.replace("_", " ") for c in columns]
    formats: list[str] = [tool.columns[c].format if c in tool.columns else "text" for c in columns]
    spec = tool.presentation
    if spec is None:
        text = f"{len(rows)} result(s)." if rows else "Nothing matched."
        return Presented(tool.name, text, labels, formats, filters)
    text = _render(spec.summary if rows else spec.empty, tool, columns, rows, filters)
    notes = list(spec.notes)
    lowered = question.lower()
    notes += [c.text for c in spec.caveats if any(w.lower() in lowered for w in c.when)]
    if truncated:
        notes.append(f"Showing the first {len(rows)} results; narrow the filters to see the rest.")
    return Presented(spec.title, text, labels, formats, filters, notes)

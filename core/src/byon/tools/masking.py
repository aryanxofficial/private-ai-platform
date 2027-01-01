"""Column masking (architecture §6.3). Applied to rows before they reach the model, the
deterministic answer, the audit log or the UI."""

from __future__ import annotations

import re
from typing import Any

from byon.domain.results import QueryResult

HIDDEN = "[hidden]"


def mask_value(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind == "last4":
        digits = re.sub(r"\D", "", str(value))
        return f"******{digits[-4:]}" if len(digits) >= 4 else HIDDEN
    return HIDDEN


def apply_masks(result: QueryResult, masks: dict[str, str]) -> QueryResult:
    """``masks`` maps column name -> mask kind, for columns the caller may not see."""
    if not masks:
        return result
    index = {i: masks[c] for i, c in enumerate(result.columns) if c in masks}
    rows = [
        [mask_value(v, index[i]) if i in index else v for i, v in enumerate(r)] for r in result.rows
    ]
    return QueryResult(result.columns, rows, result.truncated, result.duration_ms)

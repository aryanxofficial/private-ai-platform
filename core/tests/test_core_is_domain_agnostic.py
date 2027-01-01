"""The reusable core must not contain customer- or industry-specific terms (DoD #6)."""

from __future__ import annotations

import re
from pathlib import Path

CORE_SRC = Path(__file__).resolve().parents[1] / "src" / "byon"
BANNED = re.compile(r"\b(autosphere|dealerships?|vehicles?|vin|suvs?|automotive|lakh)\b", re.I)


def test_core_source_has_no_domain_terms() -> None:
    offenders = [
        f"{path.relative_to(CORE_SRC)}:{lineno}: {line.strip()}"
        for path in CORE_SRC.rglob("*.py")
        for lineno, line in enumerate(path.read_text().splitlines(), start=1)
        if BANNED.search(line)
    ]
    assert not offenders, "domain terms found in core:\n" + "\n".join(offenders)

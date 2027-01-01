from __future__ import annotations

import json
import uuid

import pytest

from byon.audit.events import AuditContentError, AuditEvent, build_row, content_hmac

KEY = b"k" * 32
CANARY = "CANARY-PROMPT-22b1"


def test_content_is_hashed_never_stored() -> None:
    row = build_row(AuditEvent("chat.received", request_id=uuid.uuid4(), content=CANARY), KEY)
    assert CANARY not in json.dumps(row, default=str)
    assert row["content_hmac"] == content_hmac(KEY, CANARY)


def test_hmac_depends_on_key() -> None:
    assert content_hmac(KEY, CANARY) != content_hmac(b"x" * 32, CANARY)


@pytest.mark.parametrize(
    "details",
    [
        {"prompt": CANARY},
        {"step": {"answer": CANARY}},
        {"items": [{"rows": [1, 2]}]},
        {"note": "x" * 500},
    ],
)
def test_content_in_details_is_rejected(details: dict[str, object]) -> None:
    with pytest.raises(AuditContentError):
        build_row(AuditEvent("x", details=details), KEY)


def test_identifiers_and_counts_are_fine() -> None:
    row = build_row(
        AuditEvent(
            "tool.executed",
            details={"tool": "inventory.search", "row_count": 12, "chunk_ids": ["a", "b"]},
        ),
        KEY,
    )
    assert json.loads(row["details"])["row_count"] == 12


def test_writer_requires_strong_key() -> None:
    from byon.audit.writer import AuditWriter

    with pytest.raises(ValueError, match="32 bytes"):
        AuditWriter(engine=None, key=b"short")  # type: ignore[arg-type]

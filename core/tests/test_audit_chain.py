"""Tamper-evident audit chain: what the verifier detects, and what it cannot."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from byon.audit.chain import GENESIS, CheckpointStore, canonical, iter_chain, link, verify

KEY = b"k" * 32


def make_chain(n: int = 6) -> list[dict[str, Any]]:
    start = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
    rows: list[dict[str, Any]] = []
    prev = GENESIS
    for i in range(1, n + 1):
        row: dict[str, Any] = {
            "id": i * 2,  # identity gaps (rolled-back inserts) are normal
            "ts": start + timedelta(seconds=i, microseconds=i),
            "request_id": uuid.uuid4(),
            "conversation_id": None,
            "user_id": uuid.uuid4(),
            "event_type": "tool.executed",
            "resource": "tool:orders.search",
            "decision": "allow",
            "reason": "ok",
            "details": {"row_count": i, "duration_ms": 1.5 * i, "args": {"status": "open"}},
            "content_hmac": None,
        }
        row["prev_hash"] = prev
        row["hash"] = prev = link(prev, row)
        rows.append(row)
    return rows


def test_intact_chain_verifies() -> None:
    report = verify(make_chain())
    assert report.ok
    assert report.rows == 6


def test_details_as_json_text_or_object_hash_the_same() -> None:
    row = make_chain(1)[0]
    as_text = {**row, "details": json.dumps(row["details"])}
    assert canonical(as_text) == canonical(row)


def test_timestamps_compare_in_utc() -> None:
    row = make_chain(1)[0]
    shifted = {**row, "ts": row["ts"].astimezone(datetime.now().astimezone().tzinfo)}
    assert canonical(shifted) == canonical(row)


@pytest.mark.parametrize(
    ("field", "value"),
    [("decision", "deny"), ("details", {"row_count": 999}), ("user_id", uuid.uuid4())],
)
def test_modified_row_is_detected(field: str, value: Any) -> None:
    rows = make_chain()
    rows[2][field] = value
    report = verify(rows)
    assert not report.ok
    assert any("event 6" in p and "modified" in p for p in report.problems or [])


def test_deleted_interior_row_is_detected() -> None:
    rows = make_chain()
    del rows[3]
    report = verify(rows)
    assert any("chain broken" in p for p in report.problems or [])


def test_inserted_row_is_detected() -> None:
    rows = make_chain()
    forged = {**rows[2], "id": 7, "reason": "forged"}
    forged["hash"] = link(forged["prev_hash"], forged)  # even with a valid own hash
    rows.insert(3, forged)
    assert not verify(rows).ok


def test_rehashing_everything_after_a_change_is_caught_by_a_checkpoint(tmp_path: Path) -> None:
    rows = make_chain()
    store = CheckpointStore(tmp_path / "cp.jsonl", KEY)
    store.append(rows[4]["id"], rows[4]["hash"])
    rows[1]["reason"] = "rewritten"
    for event_id, prev, h in iter_chain(rows):  # attacker recomputes the whole chain
        row = next(r for r in rows if r["id"] == event_id)
        row["prev_hash"], row["hash"] = prev, h
    assert verify(rows).ok  # without checkpoints the rewrite is invisible...
    checkpoints, _ = store.read()
    report = verify(rows, checkpoints)
    assert any("chain rewritten" in p for p in report.problems or [])  # ...not with them


def test_tail_truncation_back_to_a_checkpoint_is_detected(tmp_path: Path) -> None:
    rows = make_chain()
    store = CheckpointStore(tmp_path / "cp.jsonl", KEY)
    store.append(rows[-1]["id"], rows[-1]["hash"])
    checkpoints, _ = store.read()
    report = verify(rows[:-2], checkpoints)
    assert any("tail truncated" in p for p in report.problems or [])


def test_tail_after_the_last_checkpoint_is_a_known_blind_spot(tmp_path: Path) -> None:
    rows = make_chain()
    store = CheckpointStore(tmp_path / "cp.jsonl", KEY)
    store.append(rows[2]["id"], rows[2]["hash"])
    checkpoints, _ = store.read()
    assert verify(rows[:-2], checkpoints).ok  # documented: §6.10 "does not detect"


def test_forged_or_damaged_checkpoints_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "cp.jsonl"
    store = CheckpointStore(path, KEY)
    store.append(10, "a" * 64)
    with path.open("a") as fh:
        fh.write(
            json.dumps({"event_id": 12, "hash": "b" * 64, "written_at": "x", "sig": "0"}) + "\n"
        )
        fh.write("not json\n")
    good, problems = store.read()
    assert [cp.event_id for cp in good] == [10]
    assert problems == ["checkpoint line 2: bad signature", "checkpoint line 3: unreadable"]
    assert CheckpointStore(path, b"x" * 32).read()[0] == []  # another key verifies nothing

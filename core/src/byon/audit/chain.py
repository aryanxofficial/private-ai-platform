"""Tamper-evident audit chain (architecture §6.10). Tamper-EVIDENT, not immutable.

Each ``audit_event`` row stores ``hash = SHA-256(prev_hash || "\\n" || canonical(row))``,
written under a Postgres advisory lock so the chain is linear. The chain head is
periodically written as an HMAC-signed checkpoint to a file outside the database.
``python -m byon.audit.verify`` recomputes the chain and checks it against the
checkpoints. What this detects: a modified row, a deleted or inserted interior row, and
truncation of the tail back to the last checkpoint. What it does not: rewriting the whole
chain after the last checkpoint by someone who also holds the checkpoint key, and events
that were never written.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from byon.domain.audit_chain import CHAIN_LOCK_ID, GENESIS, canonical, iter_chain, link

__all__ = [
    "CHAIN_LOCK_ID",
    "GENESIS",
    "Checkpoint",
    "CheckpointStore",
    "VerifyReport",
    "canonical",
    "iter_chain",
    "link",
    "verify",
]


# --- checkpoints ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Checkpoint:
    event_id: int
    hash: str
    written_at: str

    def payload(self) -> str:
        return f"{self.event_id}|{self.hash}|{self.written_at}"

    def sign(self, key: bytes) -> str:
        return hmac.new(key, self.payload().encode(), hashlib.sha256).hexdigest()


class CheckpointStore:
    """Append-only JSON-lines file of signed chain heads, on its own volume."""

    def __init__(self, path: Path, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("checkpoint key must be at least 32 bytes")
        self.path = path
        self._key = key

    def append(self, event_id: int, head_hash: str) -> Checkpoint:
        cp = Checkpoint(event_id, head_hash, datetime.now(UTC).isoformat(timespec="seconds"))
        line = json.dumps(
            {
                "event_id": cp.event_id,
                "hash": cp.hash,
                "written_at": cp.written_at,
                "sig": cp.sign(self._key),
            },
            separators=(",", ":"),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
        return cp

    def read(self) -> tuple[list[Checkpoint], list[str]]:
        """Valid checkpoints in file order, and problems (bad lines, bad signatures)."""
        good: list[Checkpoint] = []
        problems: list[str] = []
        if not self.path.exists():
            return good, problems
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                cp = Checkpoint(int(raw["event_id"]), str(raw["hash"]), str(raw["written_at"]))
                sig = str(raw["sig"])
            except (ValueError, KeyError, TypeError):
                problems.append(f"checkpoint line {n}: unreadable")
                continue
            if not hmac.compare_digest(sig, cp.sign(self._key)):
                problems.append(f"checkpoint line {n}: bad signature")
                continue
            good.append(cp)
        return good, problems

    def last(self) -> Checkpoint | None:
        good, _ = self.read()
        return good[-1] if good else None


# --- verification ----------------------------------------------------------------------


@dataclass
class VerifyReport:
    rows: int = 0
    head_id: int | None = None
    checkpoints: int = 0
    problems: list[str] | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


def verify(
    rows: Iterable[Mapping[str, Any]], checkpoints: Iterable[Checkpoint] = (), limit: int = 20
) -> VerifyReport:
    """``rows`` in id order, each with id, prev_hash, hash and the chained fields."""
    problems: list[str] = []
    report = VerifyReport(problems=problems)
    hashes: dict[int, str] = {}
    wanted = {cp.event_id: cp for cp in checkpoints}
    prev = GENESIS
    for row in rows:
        report.rows += 1
        event_id = int(row["id"])
        if row.get("prev_hash") != prev:
            problems.append(
                f"event {event_id}: chain broken (a row before it was removed, inserted or altered)"
            )
        if row.get("hash") != link(row.get("prev_hash") or "", row):
            problems.append(f"event {event_id}: content does not match its hash (row modified)")
        prev = str(row.get("hash"))
        if event_id in wanted:
            hashes[event_id] = prev
        report.head_id = event_id
        if len(problems) >= limit:
            problems.append("stopping after too many problems")
            return report
    for cp in wanted.values():
        report.checkpoints += 1
        if report.head_id is None or cp.event_id > report.head_id:
            problems.append(
                f"checkpoint at event {cp.event_id} is beyond the last row "
                f"({report.head_id}): tail truncated"
            )
        elif cp.event_id not in hashes:
            problems.append(f"checkpoint at event {cp.event_id}: that row is missing")
        elif hashes[cp.event_id] != cp.hash:
            problems.append(f"checkpoint at event {cp.event_id}: hash differs (chain rewritten)")
    return report

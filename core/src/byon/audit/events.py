"""Audit events: redacted by default (architecture §6.10, RQ1).

An event records who, what, when, the decision and why. Content (prompts, answers,
retrieved text, result rows) never goes into ``details``: it is represented only by a
keyed hash in ``content_hmac``. ``build_row`` enforces this, so a mistake fails loudly
in tests instead of silently writing content to the audit log.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from byon.audit.logging import CONTENT_FIELDS

MAX_DETAILS_BYTES = 4096
MAX_DETAIL_STRING = 200

Decision = Literal["allow", "deny", "na"]


class AuditContentError(ValueError):
    """An event tried to carry content in its details."""


@dataclass(frozen=True, slots=True)
class AuditEvent:
    event_type: str
    request_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    resource: str | None = None
    decision: Decision = "na"
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    # Hashed with the audit key and then discarded; never stored.
    content: str | None = None


def content_hmac(key: bytes, content: str) -> str:
    return hmac.new(key, content.encode("utf-8"), hashlib.sha256).hexdigest()


def _check_details(value: Any, path: str = "details") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k).lower() in CONTENT_FIELDS:
                raise AuditContentError(
                    f"{path}.{k}: content fields are not allowed in audit details"
                )
            _check_details(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check_details(v, f"{path}[{i}]")
    elif isinstance(value, str) and len(value) > MAX_DETAIL_STRING:
        raise AuditContentError(
            f"{path}: string longer than {MAX_DETAIL_STRING} chars looks like content"
        )


def build_row(event: AuditEvent, key: bytes) -> dict[str, Any]:
    _check_details(event.details)
    details = json.dumps(event.details, default=str, separators=(",", ":"))
    if len(details.encode()) > MAX_DETAILS_BYTES:
        raise AuditContentError("details too large")
    return {
        "request_id": event.request_id,
        "conversation_id": event.conversation_id,
        "user_id": event.user_id,
        "event_type": event.event_type,
        "resource": event.resource,
        "decision": event.decision,
        "reason": event.reason,
        "details": details,
        "content_hmac": content_hmac(key, event.content) if event.content is not None else None,
    }

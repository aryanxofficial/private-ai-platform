"""Structured JSON logging with content redaction on by default (architecture §6.10).

Application logs follow the same rule as the audit log: identifiers, decisions and
counts are fine; prompt, answer and retrieved text are not. Any log field whose name
is in ``CONTENT_FIELDS`` is replaced before rendering, so a careless
``log.info("x", prompt=...)`` can't leak content.
"""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

REDACTED = "[redacted]"

CONTENT_FIELDS = frozenset(
    {
        "prompt",
        "response",
        "answer",
        "question",
        "content",
        "text",
        "messages",
        "history",
        "query",
        "body",
        "chunk_text",
        "rows",
    }
)


def redact_content(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in event_dict.keys() & CONTENT_FIELDS:
        event_dict[key] = REDACTED
    return event_dict


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    renderer: Any = (
        structlog.processors.JSONRenderer()
        if fmt == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_content,
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )

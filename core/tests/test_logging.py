from __future__ import annotations

import json

import pytest
import structlog
from fastapi.testclient import TestClient

from byon.api.app import create_app
from byon.audit.logging import REDACTED, configure_logging, redact_content
from byon.config.settings import Settings

CANARY = "CANARY-PROMPT-7f3a9c"


def test_redact_processor_replaces_content_fields() -> None:
    event = {
        "event": "x",
        "prompt": CANARY,
        "answer": CANARY,
        "tool": "inventory.search",
        "count": 3,
    }
    out = redact_content(None, "info", dict(event))
    assert out["prompt"] == REDACTED
    assert out["answer"] == REDACTED
    assert out["tool"] == "inventory.search"
    assert out["count"] == 3


def test_rendered_logs_never_contain_content(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")
    structlog.get_logger("t").info("chat.received", prompt=CANARY, question=CANARY, user_id="u1")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert CANARY not in line
    assert json.loads(line)["user_id"] == "u1"


def test_access_log_omits_query_string(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(create_app(Settings(env="test"), readiness_checks=[])) as client:
        client.get(f"/healthz?q={CANARY}")
    out = capsys.readouterr().out
    assert "http.request" in out
    assert CANARY not in out

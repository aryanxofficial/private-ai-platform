from __future__ import annotations

import pytest

from byon.config.deployment import AssistantSpec
from byon.llm.provider import ModelNotAllowedError, check_model_allowed
from byon.orchestrator.prompts import answer_messages, estimated_tokens


def test_answer_prompt_trims_rows_to_fit_budget() -> None:
    results = [
        {
            "tool": "t.x",
            "columns": ["a", "b"],
            "rows": [["x" * 40, i] for i in range(500)],
            "truncated": False,
        }
    ]
    msgs = answer_messages(AssistantSpec(), "q?", results, budget_tokens=1200)
    assert estimated_tokens(msgs[0]["content"] + msgs[1]["content"]) <= 1200
    assert '"total_rows":500' in msgs[1]["content"]
    assert "<tool_results>" in msgs[1]["content"]


@pytest.mark.parametrize(
    "model", ["gpt-oss:120b-cloud", "qwen3:4b-cloud", "deepseek:cloud", "llama3:8b"]
)
def test_model_allowlist(model: str) -> None:
    with pytest.raises(ModelNotAllowedError):
        check_model_allowed(
            model, {"qwen3:4b", "gpt-oss:120b-cloud", "deepseek:cloud", "qwen3:4b-cloud"}
        )


def test_allowed_model_passes() -> None:
    check_model_allowed("qwen3:4b", {"qwen3:4b"})

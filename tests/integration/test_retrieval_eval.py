"""M2 acceptance: retrieval recall@5 >= 0.85 on the AutoSphere eval set (architecture §9)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
import yaml

from tests.integration.conftest import ROOT

pytestmark = pytest.mark.integration

CASES = yaml.safe_load((ROOT / "deployments/autosphere/eval/retrieval.yaml").read_text())["cases"]


def test_recall_at_5(
    http: httpx.Client, token_for: Callable[..., dict[str, Any]], ingested: Any
) -> None:
    headers = {"Authorization": f"Bearer {token_for('manager.d03')['access_token']}"}
    misses = []
    for case in CASES:
        resp = http.post(
            "/api/v1/tools/knowledge.search/invoke",
            json={"query": case["question"]},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        refs = [row[body["columns"].index("doc_ref")] for row in body["rows"]]
        if case["doc"] not in refs[:5]:
            misses.append(f"{case['question']} -> {refs}")
    recall = 1 - len(misses) / len(CASES)
    print(f"recall@5 = {recall:.2f}")
    assert recall >= 0.85, "\n".join(misses)

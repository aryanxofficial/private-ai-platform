from __future__ import annotations

import json
from typing import Any

import pytest

from byon.knowledge.chunking import MAX_CHUNK_CHARS, DocumentFormatError, parse_markdown


def events(resp: Any) -> list[dict[str, Any]]:
    out = []
    for frame in resp.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.splitlines())
        out.append({"type": lines["event"], **json.loads(lines["data"])})
    return out


DOC = """---
doc_ref: HB-1
title: Handbook
version: "2.0"
---

# Handbook

### 1. Scope
Applies to everyone.

### 2. Returns
Returns are accepted within 7 days.
"""


def test_parse_markdown_sections() -> None:
    doc = parse_markdown(DOC)
    assert (doc.doc_ref, doc.title, doc.version) == ("HB-1", "Handbook", "2.0")
    assert doc.chunks == [
        ("1. Scope", "Applies to everyone."),
        ("2. Returns", "Returns are accepted within 7 days."),
    ]
    assert parse_markdown(DOC).sha256 == doc.sha256


def test_long_sections_split_on_paragraphs() -> None:
    body = "\n\n".join("Paragraph " + str(i) + " " + "x" * 300 for i in range(10))
    doc = parse_markdown(f"---\ndoc_ref: X\ntitle: T\n---\n### Long\n{body}\n")
    assert len(doc.chunks) > 1
    assert all(len(c) <= MAX_CHUNK_CHARS + 400 for _, c in doc.chunks)
    assert doc.chunks[1][0] == "Long (part 2)"


@pytest.mark.parametrize(
    "raw", ["no front matter", "---\ntitle: T\n---\n### A\nb\n", "---\ndoc_ref: X\ntitle: T\n---\n"]
)
def test_bad_documents_rejected(raw: str) -> None:
    with pytest.raises(DocumentFormatError):
        parse_markdown(raw)


def test_collections_bound_by_policy_not_model(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    llm.plan("tools", [("docs.search", {"query": "returns"})])
    llm.answers.append("Returns are accepted within 7 days [HB-1 §2. Returns].")
    with app_client() as c:
        evs = events(
            c.post("/v1/chat", json={"message": "what is the return rule?"}, headers=bearer())
        )
    [(name, values)] = services["executor"].calls
    assert name == "docs.search"
    assert values["collections"] == ["public", "internal"]  # never "secret" for branch staff
    assert {"type": "citation", "source": "HB-1 Handbook", "section": "2. Returns"} in evs
    answer = "".join(e["text"] for e in evs if e["type"] == "token")
    assert "[HB-1 §2. Returns]" in answer
    executed = next(r for r in services["audit"].rows if r["event_type"] == "tool.executed")
    details = json.loads(executed["details"])
    assert details["chunk_ids"] == ["c1"]
    assert details["collections"] == ["public", "internal"]
    assert "Returns are accepted" not in json.dumps(services["audit"].rows, default=str)
    # The whole request completes (regression: a stage named "answer" broke the audit row).
    assert not [e for e in evs if e["type"] == "error"]
    done = json.loads(services["audit"].rows[-1]["details"])
    assert services["audit"].rows[-1]["event_type"] == "response.completed"
    assert {"plan", "tools", "generate", "first_output"} <= set(done["timings_ms"])
    # Single question: retrieval uses the user's own words, not the model's rewrite.
    assert values["query"] == "what is the return rule?"


def test_model_cannot_choose_collections(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    llm.plan("tools", [("docs.search", {"query": "x", "collections": ["secret"]})])
    llm.plan("tools", [("docs.search", {"query": "x", "collections": ["secret"]})])
    with app_client() as c:
        c.post("/v1/chat", json={"message": "secret notes"}, headers=bearer())
    assert services["executor"].calls == []  # schema-invalid plan: nothing runs


def test_no_relevant_chunks_means_no_generation(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    services["executor"].knowledge_rows = []
    llm.plan("tools", [("docs.search", {"query": "parking"})])
    with app_client() as c:
        evs = events(c.post("/v1/chat", json={"message": "parking rules?"}, headers=bearer()))
    assert [x["kind"] for x in llm.calls] == ["plan"]
    assert {"type": "token", "text": "Not found in your documents."} in evs


def test_role_without_collections_cannot_see_the_tool(
    app_client: Any, bearer: Any, llm: Any
) -> None:
    llm.plan("out_of_scope")
    with app_client() as c:
        c.post("/v1/chat", json={"message": "x"}, headers=bearer(groups=["/acme/analysts"]))
    plan_call = next(x for x in llm.calls if x["kind"] == "plan")
    assert "docs.search" not in plan_call["messages"][0]["content"]


def test_substantive_clarify_is_answered_from_documents(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    llm.plan("clarify")
    llm.answers.append("Returns are accepted within 7 days [HB-1 §2. Returns].")
    question = "What happens when a customer returns a damaged product?"
    with app_client() as c:
        evs = events(c.post("/v1/chat", json={"message": question}, headers=bearer()))
    [(name, values)] = services["executor"].calls
    assert name == "docs.search"
    assert values["query"] == question
    assert any(e["type"] == "citation" for e in evs)
    corrected = [r for r in services["audit"].rows if r["event_type"] == "plan.corrected"]
    assert [r["reason"] for r in corrected] == ["clarify_to_documents"]


@pytest.mark.parametrize("question", ["Tell me about it", "What about the other one?"])
def test_vague_clarify_still_asks(
    app_client: Any, bearer: Any, llm: Any, services: Any, question: str
) -> None:
    llm.plan("clarify")
    with app_client() as c:
        evs = events(c.post("/v1/chat", json={"message": question}, headers=bearer()))
    assert services["executor"].calls == []
    assert [e["type"] for e in evs] == ["meta", "token", "done"]


def test_follow_up_clarify_still_asks(
    app_client: Any, bearer: Any, llm: Any, services: Any
) -> None:
    llm.plan("clarify")
    history = [{"role": "user", "text": "orders"}, {"role": "assistant", "text": "2 orders match."}]
    with app_client() as c:
        c.post(
            "/v1/chat",
            json={
                "message": "And what happens with damaged returned products?",
                "history": history,
            },
            headers=bearer(),
        )
    assert services["executor"].calls == []

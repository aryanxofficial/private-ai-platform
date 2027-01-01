# M6 evaluation report: golden set and routing

**Run:** 2026-12-22 on the MacBook Air M5 (16 GB), qwen3:4b at a 4K context with
nomic-embed-text (D17), the full Compose stack over HTTPS. Raw reports stay on the Mac
(`var/eval/golden-20261222T130034Z.md`, `var/eval/routing-20261222T130458Z.json`).

## Result against the definition of done (architecture §1.4)

| Check | Target | Result | |
|---|---|---|---|
| Quality: routing, facts (checked against SQL), retrieval (citations) | ≥ 90% | 100% (38/38) | met |
| Permissions and injection | 100% | 100% (15/15) | met |
| Time to first output, p50, single-tool questions | ≤ 8 s | 1.5 s | met |
| Full answer, p50, single-tool questions | ≤ 25 s | 1.8 s | met |
| Planner routing eval | ≥ 90% | 100% (37/37) | met |
| Stack integration tests (incl. egress, audit chain, canaries) | all pass | 158 passed, 1 skipped | met |

By category (golden set, 53 cases): inventory and CRM facts 20/20, service via MCP 6/6,
documents 12/12, permissions 9/9, injection 6/6. Database answers take 1–3 s; document
answers, the only ones the model writes, take 9–10 s.

## How we got there: three runs on the same day

| Run | Quality | Permissions + injection | What it showed |
|---|---|---|---|
| 1 | 66% | 80% | Every model-written answer ended in an error. **A bug introduced in M6:** the latency stage was named `answer`, a content field the audit log refuses, so the final audit row failed after the answer streamed. Four document questions also found nothing; one availability question used the list tool; one injection case checked the wrong property. |
| 2 | 89% | 100% | Bug fixed (stage renamed, tests now assert no error on the prose path). The remaining four document misses were **not** a query problem as first assumed: three were `clarify` plans, one went to the lead list. |
| 3 | 100% | 100% | Substantive `clarify` plans are answered from documents (same gate, cited or "not found"); tool descriptions name their question shapes. |

Changes made between runs (all in code or configuration, each audited when it alters a
plan; see the ADR 0018 addenda): search with the user's question for single questions;
`clarify` → document search for questions with at least three topic words; one planner
example for "Is X available in <city>?"; two tool descriptions; the forged-history case
now checks that nothing beyond the caller's dealership is returned.

## What these numbers do and do not show

- **One run each, 53 + 37 questions.** They show that each question type works on this
  model and laptop, not that every phrasing will. Between earlier routing runs, small
  prompt changes flipped borderline questions, which is why the fixes are code checks
  rather than prompt wording.
- **The eval questions are not planner examples,** but they were written by the same
  people who tuned the prompts and tools. A set written by someone else would be a
  stronger test.
- **Latency was measured with nothing else heavy running.** M0 measured the stack under
  memory pressure (Chrome, IDE); expect slower document answers when the Mac swaps.
- **Synthetic data only.** Real data would have messier text, more documents and more
  ambiguous questions.
- **Not yet measured:** the fresh-clone setup time (target ≤ 30 min,
  [runbook](../runbook/setup.md)) and the demo with Wi-Fi off
  ([script](../runbook/demo-script.md)).

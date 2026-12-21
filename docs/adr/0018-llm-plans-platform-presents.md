# ADR 0018: The LLM plans; the platform presents

- **Status:** Accepted (2026-12-21)
- **Decision ID:** D18

## Context
First manual tests with qwen3:4b (D17) showed four problems:
1. "How many SUVs do we have?" was routed to a per-dealership stock tool whose output had
   no body type.
2. Answers opened with narration ("Okay, let's see…", "Let me check again").
3. For "Which SUVs are available under ₹15 lakh?", the answer text listed variants above
   the budget.
4. Numbers and price basis (ex-showroom vs on-road) were not reliably stated.

The table rows were always correct, because SQL filtered them. The errors came from (a) tool
choice and (b) the model rewriting the rows as prose.

## Decision
- **Planning stays with the LLM; presentation moves to code.** For tools with
  `answer_mode: template` (the default), the answer text, table title, column labels and
  formats, applied filters and caveats come from the rows and the tool's `presentation`
  spec in the deployment package. Templates only support `{row_count}`, `{filters}`,
  `{total|min|max|value:column}`, and are validated at load.
- **Amounts are parsed by code.** Deployment-defined `quantities` (e.g. lakh/crore) are
  extracted from the question, given to the planner as exact values, and checked against
  the plan. One corrective retry; if the amount still isn't applied, nothing runs and the
  user is asked to rephrase.
- **One tool per question shape** (list / count-by / where-available) with descriptions
  that say when to use them, plus validated `examples` shown to the planner.
- **Caveats are configuration.** E.g. an on-road price question gets a fixed note that
  only ex-showroom prices exist.
- Model prose remains only for `answer_mode: llm` tools (document answers in M2). It is
  stripped of `<think>` blocks and leading narration before it reaches the user.

## Consequences
Database answers can't contain numbers that aren't in the rows, can't drift from the
table, and read the same every time. Wording is less flexible: it is whatever the
deployment's templates say. The routing eval (`make eval-routing`) measures planner
accuracy on real questions, including the reported failures, and runs in minutes.

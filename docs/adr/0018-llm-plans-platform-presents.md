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

## Addendum (2026-12-21, M4 eval): named values and question shape
The M4 routing eval on the Mac showed the remaining errors are of three kinds, and that
small prompt changes flip borderline cases between runs: a dropped filter the question
states ("in Bengaluru"), an added filter it doesn't ("all open appointments" →
status=pending), and a list tool chosen for a "how many" question. Each is now checked
by code where the deployment opts in, and every correction is audited as
`plan.corrected`:
- `match_question: fill` on a parameter: if the plan leaves it empty and the question
  names exactly one of its declared values (enum or `vocabulary`, plus `aliases`), the
  platform sets it. `exact` also removes a value the question doesn't name (single
  questions only; follow-ups may refer to earlier turns).
- `reroute` on a tool: a plan on a list tool for a question with a counting phrase moves
  to the named sibling tool, only if it is visible and accepts every argument set.
Values are never invented: only declared values named in the question are used. Risk:
`exact` can remove a value the model inferred from a synonym that is not listed as an
alias; the applied filters are shown with every table, so this is visible to the user.

## Addendum (2026-12-22, M6 golden set): document search uses the question
In the first golden run, four document questions found nothing although the retrieval
eval (which searches with the questions themselves) finds all of them. Single questions
now search with the user's own words instead of the model's rewrite of them; follow-ups
keep the model's query so it can resolve earlier turns. Audited as `plan.corrected`
(`search_uses_question`). The same run exposed a bug, not a model issue: a latency stage
named `answer` is a content field, so the final audit row was refused and the request
ended with an error after the answer had streamed; renamed to `generate`, with tests.

**Correction, second golden run.** The four missed document questions were not a query
problem: three were planned as `clarify` (a service advisor sees service tools and
documents and the 4B model hesitated) and one ("who is allowed to take a test drive")
went to the lead list. The question-as-query change stays (it matches how retrieval is
evaluated), and two further changes address the actual cause:
- A `clarify` plan for a single, substantive question (at least three topic words) is
  answered by the visible document-search tool instead, through the same gate, with
  citations or "not found". Vague questions ("Tell me about it") and follow-ups still
  get a clarifying question. Audited as `plan.corrected` (`clarify_to_documents`).
- The document and lead-list tool descriptions now say which question shapes belong to
  each ("who may", "what happens when" → documents).

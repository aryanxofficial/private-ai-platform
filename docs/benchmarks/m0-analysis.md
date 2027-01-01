# M0 benchmark: analysis and decision path

Source: [m0-report.md](m0-report.md) (full run, 2026-12-20, MacBook Air M5 16 GB).

## What the run established

| Finding | Evidence | Consequence |
|---|---|---|
| **qwen3:4b routes best and is fastest** | 100% correct outcome and tools, 89.7% correct arguments; plan p50 1.7 s; prefill 505 tok/s; generation 29 tok/s, holding 28.7 after a 15-minute soak | Leading candidate |
| qwen3:8b routes well but is too slow on this machine | 95% tools, 90% arguments, but prefill 294 tok/s gives 14.9 s TTFT on a 4.4K-token prompt | Quality fallback only, if 4B answers prove too weak |
| llama3.1:8b is out | 80.4% correct tools (below 85%), 65.1% correct arguments | Rejected |
| Embedding speed is a tie | nomic-embed-text 89.0 vs embeddinggemma 86.4 vectors/s | Keep nomic-embed-text (D14): smaller |
| Generation throttles only slightly | 4B: 31.4 → 28.7 tok/s over 15 min | Thermals are not the bottleneck |

## What the run did not establish

1. **The mixed-workload numbers are invalid.** The harness kept one database connection idle
   inside a transaction while waiting for the LLM. The read-only role's
   `idle_in_transaction_session_timeout = 10s` (our own hardening) killed the session, so
   almost every later iteration failed at once. This was a harness bug, now fixed
   (autocommit). The platform's SQL executor is not affected: it opens a short
   transaction per tool call.
2. **The swap numbers can't be attributed.** 9–14 GB of swap growth after warm-up is far
   more than any model (3.9–6.2 GB resident) can explain. Memory pressure stayed at
   `warn`, and generation speed held steady, so the model itself wasn't being paged; other
   programs were. The run had no baseline without a model and no per-program breakdown,
   so it can't say which. Both are now recorded.
3. **TTFT failed because of prompt size, not just speed.** The "large" prompt was 4.4K
   tokens. TTFT is roughly prompt tokens ÷ prefill speed: 4,373 ÷ 505 ≈ 8.7 s, which is
   exactly what was measured.

## Proposed decision (D17, provisional until the targeted run)

| Setting | Value | Why |
|---|---|---|
| Chat model | `qwen3:4b`, thinking off | Best routing, fastest, smallest |
| Context window | `num_ctx` 4096 | Saves about 0.6 GB of KV cache against 8K; enough for the MVP's bounded prompts |
| RAG context budget | ~2,000 tokens of chunks (about 4–5 sections) | Fits 4K with the system prompt, question and a 300-token answer. Expected TTFT ≈ 2.4K ÷ 505 ≈ 5 s |
| Planner prompt | ~1,050 tokens (measured) | Fits easily; its stable prefix is cacheable |
| Embedding model | `nomic-embed-text` | Tie on speed; smaller |
| Fallback | `qwen3:8b` at 4K if M2/M6 evals show 4B answers too weak | Routing quality was already acceptable |

What a 4K window costs: no long multi-document answers, at most about 6 turns of
history, and tool results summarised from at most about 20 rows. The UI still shows the
full table from the rows. That is acceptable for the MVP and is documented as a limitation.

## Why a short targeted run instead of none

Adopting 4B at 4K without measuring would rest on two untested assumptions: that a
2K-token RAG prompt meets the 6 s TTFT target, and that the swap came from the
environment rather than the stack. Testing them takes about 30 minutes
(`make bench-targeted`), not 3 hours:

- **Baseline (3 min):** the stack and your desktop, with no model loaded.
- **Planning (5 min):** routing at 4K, to confirm nothing broke.
- **Synthesis (10 min):** 2K-token RAG prompts, for TTFT and soak.
- **Mixed (5 min):** with the harness fix.

Pass criteria are unchanged. If swap growth is still large during the baseline, the
problem is the environment (browser, IDE, OrbStack limit), not the model choice. The
report's largest-programs table will show which.

## Targeted run result (2026-12-21)

Source: [m0-targeted-report.md](m0-targeted-report.md). `qwen3:4b` at `num_ctx` 4096 with a
2,000-token RAG budget, plus the harness fixes.

| Question | Answer from the run |
|---|---|
| Does routing hold at 4K? | Yes: 100% valid plans, outcomes and tools, 89.5% arguments (89.7% at 8K). Plan p50 1.3 s |
| Does a 2K RAG prompt meet the TTFT target? | Yes: 3.6 s p50, 4.2 s p95 (target ≤ 6 s). Prefill 565 tok/s, close to the 2.4K ÷ 505 ≈ 5 s estimate, a little better |
| Is generation fast enough after a soak? | Yes: 24.2 tok/s in the last 5 minutes (target ≥ 12). It throttles more than in the full run (31 → 24), see below |
| Does the mixed workload work now? | Yes: 0 errors; 16.0 s p50 end-to-end, most of it spent generating a ~300-token benchmark answer. The product's answers are capped at three sentences, so they are shorter |
| Where does the swap come from? | **The desktop, not the stack.** See below |

### Memory attribution

- The platform's own footprint is about **4.5 GB**: the model runner at 3.3–3.4 GB (down
  from 4.0 GB at 8K) and the containers at 1.1 GB. That is within the §8.1 budget.
- **Google Chrome peaked at 5.8 GB**, more than the model. A second browser (Brave), a
  dictation app, and Claude's desktop app added about 1.8 GB more.
- 6.6 GB of swap was **already in use before the model loaded**, and didn't grow during
  the baseline. It grew once the model and workloads added about 3.5 GB on top of that
  desktop.
- Memory pressure never went past `warn`. The extra throttling (31 → 24 tok/s) matches
  paging competition. It is still twice the target.

The 256 MB criterion therefore fails because of what else was open. Running the stack
plus Chrome at 5.8 GB plus a second browser on 16 GB is the problem, not the model or
the architecture.

## Decision: D17 accepted

`qwen3:4b` (thinking off), `num_ctx` 4096, ~2,000-token RAG budget, `nomic-embed-text`,
with `qwen3:8b` as the quality fallback. Every model-related criterion passes. The
memory criterion is reframed as an environment requirement rather than a model property:

- **Demo and benchmark environment:** one browser with few tabs, no second browser, the
  OrbStack VM capped at 4 GB. The M6 re-benchmark checks the swap criterion under that
  environment and reports it. We don't claim "fits in 16 GB alongside a 6 GB browser".
- Answer quality of the 4B model is not measured by this benchmark. M2 and M6 evals
  check it, and the fallback exists for that reason.

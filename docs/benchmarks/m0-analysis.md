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

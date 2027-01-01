# ADR 0017: qwen3:4b at a 4K context

- **Status:** Accepted (2026-12-21)
- **Decision ID:** D17 (resolves O3)

## Context
The full M0 run (3 chat models, 8K context) found no model passing every §8.5 criterion.
qwen3:4b routed best (100% correct tools) and was fastest, but its 4.4K-token prompts gave
8.7 s to first token, and swap growth couldn't be attributed. A targeted run tested
qwen3:4b at 4K with a 2,000-token RAG budget, a no-model baseline and per-program memory.

## Decision
Use qwen3:4b with thinking off at `num_ctx` 4096, a RAG context budget of about 2,000
tokens, and nomic-embed-text for embeddings. Keep qwen3:8b as the fallback if evals show
4B answers are too weak. The model allowlist contains only these two tags.

## Consequences
TTFT 3.6 s p50, plan 1.3 s, 24 tok/s after a soak; platform footprint about 4.5 GB. A 4K
window limits answers to a few documents, about 6 turns of history and roughly 20 summarised
rows (the UI still shows full tables). Swap growth was caused by desktop load (a 5.8 GB
browser plus a second browser), so demos and the M6 re-benchmark run with one browser and
the OrbStack VM capped at 4 GB.

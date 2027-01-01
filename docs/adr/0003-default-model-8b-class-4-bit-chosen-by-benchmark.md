# ADR 0003: Default model: 8B class, 4-bit, chosen by benchmark

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D3

## Context
The target machine is a MacBook Air M5 with 16 GB of unified memory, shared by macOS, the IDE, a browser, the container VM and the model.

## Decision
The default chat model is an 8B-class instruct model at Q4_K_M with an 8K context. Models of 14B and above are rejected for this machine. The specific model is chosen from the M0 benchmark (§8.5), run under realistic memory pressure.

## Consequences
The model's quality ceiling is a known limitation, mitigated by constrained JSON plans, curated tools and evals. Open item O3 closes with the M0 report.

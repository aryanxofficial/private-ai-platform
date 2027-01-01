# ADR 0013: OrbStack as the container runtime

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D13

## Context
Memory on the 16 GB Mac is the tightest resource.

## Decision
Use OrbStack for development and benchmarks. The Compose files stay runtime-neutral, so Docker Desktop also works.

## Consequences
Lower memory overhead. Benchmark reports record the runtime and its version.

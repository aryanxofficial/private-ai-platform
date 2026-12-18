# ADR 0011: Keycloak from M1, no runtime identity stub

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D11

## Context
Security is a core requirement. A temporary identity stub would have to be built and then removed.

## Decision
Real Keycloak login is part of the first vertical slice (M1). The realm is minimal and kept as code, with passwords generated at bootstrap. Unit tests use a signed-token fixture; the running app accepts only tokens from the configured issuer.

## Consequences
M1 is the largest milestone, split into five reviewable checkpoints. No throwaway authentication code.

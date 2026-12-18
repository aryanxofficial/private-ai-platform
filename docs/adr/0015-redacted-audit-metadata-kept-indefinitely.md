# ADR 0015: Redacted audit metadata kept indefinitely

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D15

## Context
Redacted audit rows are small, and deleting from a hash chain would require checkpointed archival.

## Decision
Redacted `audit_event` rows are kept indefinitely in the MVP. Opt-in payloads have mandatory expiry.

## Consequences
A configurable retention and archival policy is a later deployment setting, decided by each customer.

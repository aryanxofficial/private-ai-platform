# ADR 0010: Read-only MVP

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D10

## Context
Write actions need confirmation flows, idempotency and rollback.

## Decision
No tool in the MVP can write to business systems.

## Consequences
A large reduction in risk. Write tools are a later phase, with human-in-the-loop approval.

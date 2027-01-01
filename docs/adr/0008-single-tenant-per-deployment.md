# ADR 0008: Single tenant per deployment

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D8

## Context
BYON is installed inside each customer's own network. Multi-tenancy is a SaaS concern.

## Decision
No `tenant_id` columns. Customer specifics live in a deployment package (`deployments/<name>/`), loaded at runtime and never imported by the core.

## Consequences
Simpler data model and stronger isolation. Hosting several customers in one installation would need a redesign, which is deliberately out of scope.

# ADR 0001: Modular monolith core with separate demo services

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D1

## Context
BYON needs a clear module structure, but the MVP runs on one laptop and has one team. Microservices would add network hops, deployment units and failure modes without a scaling need.

## Decision
The platform core is one FastAPI application with strict internal module boundaries, enforced by import-linter. Customer-side systems (the AutoSphere Service API and its MCP server) run as separate containers because they simulate *external* systems.

## Consequences
One deployable to reason about, debug and secure. Boundaries are checked in CI, so a module can be split out later. Scaling is vertical only in the MVP.

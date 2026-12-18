# ADR 0004: Curated parameterised query tools instead of text-to-SQL

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D4

## Context
Free-form text-to-SQL is unreliable with an 8B model, and it makes the "no destructive or unrestricted SQL" requirement a filtering problem.

## Decision
The LLM selects from SQL tools defined in reviewed deployment config and supplies only typed parameters. SQL is validated with sqlglot at load time and executed with bind parameters, under a read-only role, with timeouts and row limits.

## Consequences
Safe by construction and reliable. Each new question type needs a tool definition (YAML). Constrained text-to-SQL remains a post-MVP option for analysts.

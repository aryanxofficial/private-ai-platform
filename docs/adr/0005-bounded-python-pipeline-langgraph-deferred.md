# ADR 0005: Bounded Python pipeline; LangGraph deferred

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D5

## Context
MVP questions need at most one planning round and three tool calls. Agent loops are harder to test, audit and bound.

## Decision
The orchestrator is an explicit pipeline: guardrails → plan → validate → authorise → execute → synthesise. Steps are pure functions over a typed state object.

## Consequences
Easy to unit-test and explain. Migrating to LangGraph becomes mechanical if write actions with human approval or multi-turn loops are added.

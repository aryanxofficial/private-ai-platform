# ADR 0009: Service Management via REST + MCP; CRM and Inventory via SQL tools

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D9

## Context
The MVP must demonstrate fragmented enterprise systems and MCP integration without wrapping everything in MCP for no gain.

## Decision
CRM and Inventory are queried through curated SQL tools. Service Management is a separate mock REST API exposed to the platform through an MCP server with an allowlist and pinned tool schemas.

## Consequences
Shows both integration styles realistically. Cross-system questions need multi-step plans (M4).

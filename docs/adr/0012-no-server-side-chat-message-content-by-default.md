# ADR 0012: No server-side chat message content by default

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D12

## Context
Stored chat messages would contain exactly the text that redacted audit logging keeps out.

## Decision
The browser holds the current conversation in memory and sends the last few turns with each request. The server stores conversation metadata and redacted audit events only. Saved history is a future opt-in.

## Consequences
Strong privacy default. A page reload starts a new conversation. Client-sent history is treated as untrusted user input.

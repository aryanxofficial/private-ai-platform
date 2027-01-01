# ADR 0016: HTTP on loopback until M5, then local HTTPS

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D16

## Context
TLS affects Keycloak hostnames, redirect URIs and SPA origins. Plain HTTP on 127.0.0.1 is acceptable during development.

## Decision
M0–M4 use HTTP bound to 127.0.0.1. M5 switches the gateway to HTTPS using Caddy's internal CA and updates the Keycloak and SPA origins.

## Consequences
Simpler early milestones. M5 includes TLS acceptance tests.

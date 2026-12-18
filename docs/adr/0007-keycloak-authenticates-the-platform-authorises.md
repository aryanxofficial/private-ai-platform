# ADR 0007: Keycloak authenticates; the platform authorises

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D7

## Context
Enterprises bring their own identity providers. Putting permission logic in the IdP would tie BYON to Keycloak.

## Decision
Keycloak (OIDC) proves identity and supplies claims (groups, `dealership_id`). All authorisation (tool, row, column and collection) happens in the platform's policy module, from mappings in deployment config.

## Consequences
Swapping the IdP is a configuration change. The platform must validate tokens strictly and map claims carefully, with default deny.

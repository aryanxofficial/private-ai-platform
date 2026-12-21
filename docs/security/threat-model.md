# BYON threat model (M5)

Scope: the local MVP stack (`infra/compose`) with the AutoSphere deployment package, on
one developer machine. This document maps each threat to its control and to the test
that shows the control works. "Tested" means a test in this repository fails if the
control breaks; it does not mean the threat is impossible.

## Assets
- Business data: CRM (customer PII), inventory, service history (synthetic here).
- Restricted documents (e.g. manager discount guidelines).
- User prompts and answers (never stored by default, D12).
- Credentials: database roles, MCP and Service API tokens, audit keys, Keycloak admin.
- The audit trail itself.

## Trust boundaries
1. Browser → gateway (`https://localhost:8443`, loopback only).
2. Gateway → API / Keycloak (internal `core` network).
3. API → LLM (gateway allowlist route to the host's Ollama; no other egress).
4. API → databases (separate read-only roles per purpose).
5. API → MCP server → Service API (internal networks, one token per hop).
6. LLM output → platform (treated as untrusted: a plan to validate, never code or SQL).

## Threats, controls and evidence

| # | Threat | Control | Evidence (tests) |
|---|--------|---------|------------------|
| T1 | Data leaves the machine | `core`/`autosphere` networks are `internal`; only the gateway has a bridge network, and it proxies only fixed upstreams; Ollama endpoints allowlisted (no pull/push) | `test_stack.py`: no internet egress from api, postgres, keycloak, service-api, mcp-service; model-management endpoints 403; only gateway ports published |
| T2 | Prompt injection in documents | Retrieved text is delimited as untrusted; tools visible to the planner are the caller's only; plan is schema-validated | `test_knowledge.py::test_injection_document_cannot_escalate`; restricted canary never shown to sales |
| T3 | Prompt injection in tool / MCP output | Database and service answers are composed from rows by code (D18): tool output never reaches the planner; MCP results must be a validated table | `test_injection.py::test_injected_service_record_cannot_steer_the_assistant`; `test_mcp_client.py` bad-result cases |
| T4 | Exfiltration through rendered output | No markdown/HTML rendering of model or tool text; strict CSP (`img-src 'self'`, `connect-src 'self'`) | web `components.test.tsx` (inert markdown image, escaped HTML); `test_stack.py::test_spa_is_served_with_strict_csp` |
| T5 | Unauthorised tool use / privilege escalation | Single gate: permission → argument validation → platform-bound scope → execute → mask → audit; no write tools; scope arguments rejected if the model supplies them | `test_permission_matrix.py`, `test_service_mcp.py`, `test_tool_service.py`, `test_chat.py::test_injected_history_cannot_grant_tools` |
| T6 | Free-form SQL | No text-to-SQL; curated SQL checked by sqlglot at load (relations allowlist, single SELECT, no functions with side effects), read-only role and transaction, timeouts, row caps | `test_sql_guard.py`, `test_stack.py` read-only role tests |
| T7 | MCP tool definition change ("rug pull") or injected descriptions | Descriptions come from our YAML; remote schemas pinned by SHA-256, checked on every call and in the background; mismatch disables the tool | `test_mcp_client.py` (changed, missing, incompatible); `test_services.py::test_configured_pins_match_the_mcp_server` |
| T8 | Cross-dealership data access | Row scopes bound from the token, fail-closed SQL convention; Service API also refuses unscoped calls; CRM precondition for service history | `test_permission_matrix.py`, `test_service_mcp.py`, `test_row_scope.py` |
| T9 | PII exposure to roles without `crm:read_pii` | Column masks applied before rows reach model, answer or UI | `test_permission_matrix.py` masks; `test_injection.py::test_masked_canary_customer_reveals_no_pii` |
| T10 | Content or PII in logs and audit | Redacted audit (IDs, decisions, keyed hashes); content fields rejected in audit details; Postgres and gateway log redaction | `test_injection.py::test_canaries_never_reach_audit_rows_or_logs`; `test_stack.py` DB and gateway log tests; `test_audit_events.py` |
| T11 | Audit tampering | Append-only grants and trigger; hash chain + HMAC-signed checkpoints on a separate volume; `make audit-verify` | `test_audit_chain.py` (unit + integration: modified row, deleted row, tail truncation, forged checkpoints) |
| T12 | Over-retention of content | Retention off by default; enabling needs ≤30 days and a justification; content stored apart from the chain; DELETE-only purge role; reads need `audit:read_payload` and are audited | `test_audit_payload.py` (unit + integration) |
| T13 | Token forgery / confusion | RS256/ES256 only, issuer/audience/azp allowlists, JWKS refresh rate-limited; issuer pinned to the HTTPS origin | `test_tokens.py`, `test_identity.py`, `test_stack.py::test_login_metadata_is_https` |
| T14 | Network sniffing / mixed content | HTTPS only at the gateway (local CA); HTTP only redirects | `test_stack.py::test_plain_http_only_redirects_to_https`, `test_https_certificate_is_from_the_local_ca_only` |
| T15 | Forged conversation history | History is untrusted user input; tools and permissions recomputed from the token each request; conversation IDs bound to the user | `test_chat.py` (core and integration) |
| T16 | Secrets in the repository | File-based Compose secrets generated per machine; gitleaks in CI | CI secret scan job |

## Residual risks (accepted for the MVP, revisit before any real deployment)
- **The gateway can reach the internet.** It sits on the `edge` bridge to publish ports
  and reach the host's Ollama. Its configuration proxies only fixed upstreams, but a
  compromised gateway container would have egress. Mitigation later: host firewall rule
  or a dedicated egress proxy.
- **Ollama runs on the host**, outside Compose (ADR 0002). It must stay bound to
  127.0.0.1 and have no models pulled from untrusted sources; the platform cannot pull.
- **Audit chain limits** (§6.10): a database superuser can rewrite everything after
  the last checkpoint, and someone holding the checkpoint key and volume can rewrite
  more. Tamper-evident, not immutable. Shipping checkpoints off-host (WORM/SIEM) is a
  deployment-phase task.
- **Local CA**: its private key lives on the `caddy_data` volume; anyone with Docker
  access on the machine can issue certificates for it. Remove the trusted root from the
  keychain when the project is removed. The browser E2E test accepts the certificate
  without checking it (the integration tests check it).
- **Model behaviour**: named-value corrections (ADR 0018 addendum) can remove a value
  the model inferred from an unlisted synonym; applied filters are always shown.
- **Postgres row-level security is not enabled** (optional in M5): scoping is enforced
  by the platform's SQL convention and roles, tested by the permission matrix. RLS would
  add a second layer in the database; deferred, noted for the deployment phase.
- **Dev conveniences** that must not reach production: the dev-only tool invoke API
  (`BYON_ENABLE_TOOL_API`), the `byon-e2e` client with password grant, Keycloak dev-file
  store.

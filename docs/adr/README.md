# Architecture Decision Records

Approved 2026-12-18. See `docs/architecture/architecture.md` §10.2 for the decision table and the review requirements RQ1–RQ4.

| ADR | Decision | ID |
|-----|----------|----|
| [0001](0001-modular-monolith-core-with-separate-demo-services.md) | Modular monolith core with separate demo services | D1 |
| [0002](0002-ollama-runs-natively-on-the-macos-host.md) | Ollama runs natively on the macOS host | D2 |
| [0003](0003-default-model-8b-class-4-bit-chosen-by-benchmark.md) | Default model: 8B class, 4-bit, chosen by benchmark | D3 |
| [0004](0004-curated-parameterised-query-tools-instead-of-text-to-sql.md) | Curated parameterised query tools instead of text-to-SQL | D4 |
| [0005](0005-bounded-python-pipeline-langgraph-deferred.md) | Bounded Python pipeline; LangGraph deferred | D5 |
| [0006](0006-pgvector-with-postgres-full-text-search.md) | pgvector with Postgres full-text search | D6 |
| [0007](0007-keycloak-authenticates-the-platform-authorises.md) | Keycloak authenticates; the platform authorises | D7 |
| [0008](0008-single-tenant-per-deployment.md) | Single tenant per deployment | D8 |
| [0009](0009-service-management-via-rest-mcp-crm-and-inventory-via-sql-tools.md) | Service Management via REST + MCP; CRM and Inventory via SQL tools | D9 |
| [0010](0010-read-only-mvp.md) | Read-only MVP | D10 |
| [0011](0011-keycloak-from-m1-no-runtime-identity-stub.md) | Keycloak from M1, no runtime identity stub | D11 |
| [0012](0012-no-server-side-chat-message-content-by-default.md) | No server-side chat message content by default | D12 |
| [0013](0013-orbstack-as-the-container-runtime.md) | OrbStack as the container runtime | D13 |
| [0014](0014-english-only-mvp.md) | English-only MVP | D14 |
| [0015](0015-redacted-audit-metadata-kept-indefinitely.md) | Redacted audit metadata kept indefinitely | D15 |
| [0016](0016-http-on-loopback-until-m5-then-local-https.md) | HTTP on loopback until M5, then local HTTPS | D16 |
| [0017](0017-qwen3-4b-at-4k-context.md) | qwen3:4b at a 4K context | D17 |
| [0018](0018-llm-plans-platform-presents.md) | The LLM plans; the platform presents | D18 |
| [0019](0019-mcp-tools-pinned-in-config-through-the-same-gate.md) | MCP tools pinned in reviewed config, through the same gate | D19 |

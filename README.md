# Private AI Platform — BYON (Bring Your Own Network)

BYON is a reusable AI infrastructure platform that companies deploy inside their own controlled environment (private cloud/VPC, on-premises, or Kubernetes). It combines local LLM inference, permission-aware document search (RAG), curated access to business databases and APIs, approved MCP tools, authentication with platform-owned authorisation, and redacted, tamper-evident audit logging.

The MVP is demonstrated with **AutoSphere Motors**, a fictional automotive company with **synthetic data only**. AutoSphere-specific configuration, data and services live in `deployments/autosphere/`. The reusable core never imports them.

> **Status:** Milestone 0 (foundations and model benchmark) is in progress. Nothing here is production-ready, and performance numbers are estimates until the M0 benchmark report is published.

## Documents
- [Architecture (approved baseline)](docs/architecture/architecture.md)
- [Architecture Decision Records](docs/adr/README.md)

## Roadmap

| Milestone | Scope | Status |
|-----------|-------|--------|
| M0 | Foundations, CI, Compose stack, synthetic data, model benchmark | In progress |
| M1 | Walking skeleton with real login (database question end to end) | Planned |
| M2 | Document RAG with citations and collection ACLs | Planned |
| M3 | Fine-grained authorisation (row scopes, column masks) | Planned |
| M4 | Service Management via REST + MCP, multi-step questions | Planned |
| M5 | Security hardening and privacy proof | Planned |
| M6 | Evaluation, observability and demo | Planned |

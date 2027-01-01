# Private AI Platform — BYON (Bring Your Own Network)

BYON is a reusable AI infrastructure platform that companies deploy inside their own controlled environment (private cloud/VPC, on-premises, or Kubernetes). It combines local LLM inference, permission-aware document search (RAG), curated access to business databases and APIs, approved MCP tools, authentication with platform-owned authorisation, and redacted, tamper-evident audit logging.

The MVP is demonstrated with **AutoSphere Motors**, a fictional automotive company with **synthetic data only**. AutoSphere-specific configuration, data and services live in `deployments/autosphere/`. The reusable core never imports them.

> **Status:** milestones M0–M6 are done on the Mac (two manual M6 checks pending); see the roadmap below. This is a local MVP on synthetic data. It is not production-ready: the [threat model](docs/security/threat-model.md) lists what a real deployment still needs.

## Quick start (macOS)

Prerequisites: [OrbStack](https://orbstack.dev) (or Docker Desktop), `uv`, `make`. Ollama runs natively on the host ([ADR 0002](docs/adr/0002-ollama-runs-natively-on-the-macos-host.md)) and isn't needed to start the stack.

```bash
make bootstrap   # generates ./var: local secrets, Keycloak realm with dev users, synthetic data
```

```bash
make up          # builds and starts the stack (gateway, api, keycloak, postgres, MCP + service API); waits until healthy
```

Then load the documents (needs Ollama with `nomic-embed-text` on the host):

```bash
make ingest
```

The first time, run `make trust-ca` so the browser trusts the gateway's local certificate authority (it asks for your macOS password). Then open https://localhost:8443 and sign in as one of the dev users; http://localhost:8080 only redirects there. Useful commands:

| Command | What it does |
|---------|--------------|
| `make test` | Unit tests (no stack needed) |
| `make test-integration` | Integration tests against the running stack |
| `make lint` | ruff, mypy (strict) and import-boundary contracts |
| `make web-check` | Web UI typecheck, tests and build |
| `make test-e2e` | Browser login and data-tool check (Playwright) |
| `make down` / `make reset` | Stop the stack / stop it and delete the database volume |
| `make bench-up`, `make bench` | M0 benchmark; see the [runbook](docs/runbook/m0-benchmark.md) |
| `make eval-routing` | ~2 min: planner routing eval against the real model (needs Ollama) |
| `make eval-golden` | 53 end-to-end questions through the stack; writes a definition-of-done report |
| `make audit-verify` | Recompute the audit hash chain and check it against the signed checkpoints |
| `make trust-ca` | Trust the gateway's local certificate authority (once per machine) |
| `make mcp-pins` | Show the live MCP schema pins to review against `mcp_servers.yaml` |

Dev user passwords are generated on each machine by `make bootstrap`: printed once, and stored in `var/keycloak/users.json` (gitignored). Passwords from another machine won't work. To show one:

```bash
python3 -c "import json; print(json.load(open('var/keycloak/users.json'))['sales.d03'])"
```

## Repository layout

```
core/                    reusable platform (Python package `byon`); never imports deployments/
deployments/autosphere/  demo customer: schemas, synthetic data generator, Keycloak realm template
benchmarks/              M0 benchmark harness (`byon-bench`)
infra/compose/           Compose stack, gateway config, Postgres init scripts
web/                     React + TypeScript UI (PKCE login, chat shell, data tools)
tests/integration/       tests against the running stack
tests/e2e/               browser end-to-end check
docs/                    architecture, ADRs, runbooks, benchmark reports
```

## Documents
- [Architecture (approved baseline)](docs/architecture/architecture.md)
- [Architecture Decision Records](docs/adr/README.md)
- [Setup runbook: fresh clone to demo](docs/runbook/setup.md)
- [Demo script](docs/runbook/demo-script.md)
- [Adding a new customer](docs/guides/new-customer.md)
- [Threat model](docs/security/threat-model.md)
- [M0 benchmark runbook](docs/runbook/m0-benchmark.md)

## Roadmap

| Milestone | Scope | Status |
|-----------|-------|--------|
| M0 | Foundations, CI, Compose stack, synthetic data, model benchmark | Done: D17 accepted ([analysis](docs/benchmarks/m0-analysis.md)) |
| M1 | Walking skeleton with real login (database question end to end) | Done: acceptance passed on the Mac with qwen3:4b (routing eval 23/24, then fixed) |
| M2 | Document RAG with citations and collection ACLs | Done except the admin upload endpoint: retrieval, ACLs, canary and injection checks pass with real models |
| M3 | Fine-grained authorisation (row scopes, column masks) | Done: permission matrix passes on the Mac with real models (114 passed); routing eval scoring fixed for scoped tools |
| M4 | Service Management via REST + MCP, multi-step questions | Done: on the Mac with qwen3:4b, stack tests 130 passed (1 skipped) and routing eval 37/37 after code checks for named values and question shape ([ADR 0019](docs/adr/0019-mcp-tools-pinned-in-config-through-the-same-gate.md), [ADR 0018 addendum](docs/adr/0018-llm-plans-platform-presents.md)) |
| M5 | Security hardening and privacy proof | Done: on the Mac with qwen3:4b, stack tests 153 passed (1 skipped), `make audit-verify` OK (269 events, 15 checkpoints), routing eval 37/37; HTTPS via local CA; [threat model](docs/security/threat-model.md) lists accepted risks (Postgres RLS deferred) |
| M6 | Evaluation, observability and demo | Done except two manual checks: golden set 53/53 and routing 37/37 on the Mac, p50 first output 1.5 s ([report](docs/benchmarks/m6-golden-report.md)); fresh-clone timing and the Wi-Fi-off demo not yet measured |

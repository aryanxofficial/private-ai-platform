# BYON developer commands. Run from the repository root.
COMPOSE ?= docker compose -f infra/compose/compose.yaml $(COMPOSE_EXTRA)

.PHONY: help sync bootstrap up down reset ps logs ingest mcp-pins audit-verify trust-ca lint test test-integration test-e2e web-check check

help:
	@echo "sync | bootstrap | up | down | reset | ps | logs | lint | test | test-integration | check"

sync:              ## install the Python workspace
	uv sync --all-packages

bootstrap: sync    ## generate local secrets, Keycloak realm and seed data under ./var
	uv run python scripts/bootstrap.py

up:                ## build and start the stack, wait until healthy
	$(COMPOSE) up -d --build --wait

down:              ## stop the stack (keeps the database volume)
	$(COMPOSE) down

reset:             ## stop the stack and DELETE the database volume (re-seeds on next up)
	$(COMPOSE) down -v

trust-ca:  ## export the gateway's local CA root to var/caddy-root.crt and trust it (macOS login keychain)
	$(COMPOSE) cp gateway:/data/caddy/pki/authorities/local/root.crt var/caddy-root.crt
	@if [ "$$(uname)" = "Darwin" ]; then \
	  security add-trusted-cert -r trustRoot -k "$$HOME/Library/Keychains/login.keychain-db" var/caddy-root.crt && \
	  echo "Trusted. Restart the browser, then open https://localhost:8443"; \
	else echo "Exported var/caddy-root.crt; add it to your browser or OS trust store."; fi

audit-verify:  ## recompute the audit hash chain and check it against the signed checkpoints
	$(COMPOSE) exec -T api python -m byon.audit.verify

mcp-pins:  ## print the live MCP schema pins to review against mcp_servers.yaml
	$(COMPOSE) exec -T api python -m byon.integrations.mcp_client pins

ingest:            ## (re)ingest the deployment's documents; unchanged files are skipped
	$(COMPOSE) run --rm -T api python -m byon.knowledge.ingest

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs --tail=200

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run lint-imports

test:              ## unit tests (no stack needed)
	uv run pytest

test-integration:  ## integration tests against the running stack (make up first)
	uv run pytest -m integration tests/integration

test-e2e:          ## browser login + data tool, against the running stack (Playwright)
	cd tests/e2e && npm install --no-audit --no-fund && npx playwright install chromium && node login.cjs

web-check:         ## typecheck, unit-test and build the web UI
	cd web && npm ci --no-audit --no-fund && npm run typecheck && npm test && npm run build

check: lint test

# --- M0 benchmark (run on the Mac; see docs/runbook/m0-benchmark.md) ---------------
BENCH_COMPOSE ?= docker compose -f infra/compose/compose.yaml -f infra/compose/compose.bench.yaml $(COMPOSE_EXTRA)
BENCH_PROFILE ?= benchmarks/profile.m0.yaml
# Keep the Mac awake during long runs (no-op where caffeinate doesn't exist).
CAFFEINATE := $(shell command -v caffeinate >/dev/null 2>&1 && echo "caffeinate -i")

.PHONY: bench-up bench-down bench-check bench-quick bench bench-targeted eval-routing eval-golden

bench-up:          ## full stack + 400 MB ballast + Postgres on 127.0.0.1:55432
	$(BENCH_COMPOSE) up -d --build --wait

bench-down:
	$(BENCH_COMPOSE) down

bench-check:       ## verify Ollama, models, Postgres and the ballast before a long run
	uv run byon-bench check --profile $(BENCH_PROFILE)

bench-quick:       ## 1 minute per workload: harness smoke test, not a result
	$(CAFFEINATE) uv run byon-bench run --profile $(BENCH_PROFILE) --quick

bench:             ## full protocol: about 3 hours, unattended
	$(CAFFEINATE) uv run byon-bench run --profile $(BENCH_PROFILE)

bench-targeted:    ## ~30 min: qwen3:4b at 4K context, with memory baseline (docs/benchmarks/m0-analysis.md)
	uv run byon-bench check --profile benchmarks/profile.m0-qwen3-4b-4k.yaml
	$(CAFFEINATE) uv run byon-bench run --profile benchmarks/profile.m0-qwen3-4b-4k.yaml

eval-golden:       ## ~5-10 min on the Mac: 50 end-to-end questions through the running stack, DoD report
	uv run byon-bench golden

eval-routing:      ## ~2 min on the Mac: planner routing eval against real Ollama (D18)
	uv run byon-bench routing

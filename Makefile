# BYON developer commands. Run from the repository root.
COMPOSE ?= docker compose -f infra/compose/compose.yaml $(COMPOSE_EXTRA)

.PHONY: help sync bootstrap up down reset ps logs lint test test-integration check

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

check: lint test

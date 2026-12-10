SHELL := /bin/bash
COMPOSE ?= docker compose
UV := uv run --project src/backend --extra dev

.PHONY: help up down restart status logs migrate revision seed test test-backend test-integration test-support lint fmt check ai-scan

help:
	@echo "Timber Intelligence Platform"
	@echo ""
	@echo "  make up            Build, migrate and start (delegates to ./app.sh start)"
	@echo "  make down          Stop the stack (volumes preserved)"
	@echo "  make restart       Recreate services"
	@echo "  make status        Show service status"
	@echo "  make logs          Follow logs"
	@echo "  make migrate       Apply Alembic migrations"
	@echo "  make revision m=   Create an Alembic revision"
	@echo "  make seed          Load demo seed data"
	@echo "  make test          Backend + integration tests"
	@echo "  make lint          Ruff + frontend lint"
	@echo "  make ai-scan       Phase 1 boundary scan (no AI imports/calls)"

up:
	./app.sh start

down:
	./app.sh stop

restart:
	./app.sh restart

status:
	./app.sh status

logs:
	./app.sh logs

migrate:
	$(COMPOSE) run --rm --no-deps api alembic upgrade head

revision:
	@test -n "$(m)" || (echo "usage: make revision m='message'" && exit 1)
	$(COMPOSE) run --rm --no-deps api alembic revision --autogenerate -m "$(m)"

seed:
	$(COMPOSE) run --rm --no-deps api python -m app.seed load

test: test-backend test-integration test-support

test-backend:
	$(UV) pytest tests/backend -q

test-integration:
	$(UV) pytest tests/integration -q

test-support:
	uv run --no-project --with pytest pytest tests/support -q

lint:
	cd src/backend && uv run --extra dev ruff check app migrations ../../tests/backend ../../tests/integration ../../tests/support
	cd src/backend && uv run --extra dev ruff format --check app migrations ../../tests/backend ../../tests/integration ../../tests/support
	cd src/frontend && npm run lint

fmt:
	cd src/backend && uv run --extra dev ruff format app migrations ../../tests/backend ../../tests/integration ../../tests/support

check: lint test ai-scan

ai-scan:
	./scripts/check_phase1_boundaries.sh

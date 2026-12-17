# Works with make on macOS and on Linux (CI). Recipes stay POSIX sh.
.DEFAULT_GOAL := help

COMPOSE := docker compose
FAST_TESTS := not slow and not integration and not ml and not live and not stack
CI_TESTS := not ml and not live and not stack
# Override when 8000 is taken on your machine: make api API_PORT=8001
API_PORT ?= 8000
WEB_PORT ?= 3000

.PHONY: help db db-down migrate seed api models web worker up-full down logs psql test test-int test-stack e2e lint audit fmt typecheck gen-api annotate annotate-down demo demo-down

help: ## Show this help
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

db: ## Start Postgres in Docker and wait until it is healthy
	$(COMPOSE) up -d --wait db

db-down: ## Stop Postgres (data is kept)
	$(COMPOSE) stop db

migrate: ## Apply database migrations, then let the app role log in (both as the owner)
	cd backend && uv run alembic upgrade head && uv run paroles admin enable-app-role

seed: ## Create the import bot accounts as the owner (safe to run again)
	cd backend && uv run paroles admin seed

api: ## Run the API natively with reload (http://localhost:8000, or API_PORT=...); models from the cache only (make models)
	cd backend && HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 uv run uvicorn paroles.asgi:create_app --factory --reload --no-access-log --port $(API_PORT)

models: ## Download the weights of the models the settings name, once (needs the ml extra; make api then runs offline)
	cd backend && uv run paroles index warm-up

web: ## Run the web app natively with reload (http://localhost:3000, or WEB_PORT=...); it calls the API on API_PORT
	cd frontend && NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_API_URL=http://localhost:$(API_PORT) pnpm dev --port $(WEB_PORT)

worker: ## Check the contributions that wait (S21): read their source, then publish, refuse or hold them
	cd backend && uv run paroles contributions work

up-full: ## Build and start everything in Docker (CI / prod-like)
	$(COMPOSE) --profile full up -d --build --wait

down: ## Stop and remove all containers (data is kept)
	$(COMPOSE) --profile full down

logs: ## Follow container logs
	$(COMPOSE) --profile full logs -f --tail=100

annotate: ## Start Label Studio for the evaluation set (http://127.0.0.1:8080, docs/ops/annotation.md)
	$(COMPOSE) --profile annotation up -d --wait label-studio

annotate-down: ## Stop Label Studio (annotations are kept in its volume)
	$(COMPOSE) --profile annotation stop label-studio

psql: ## Open psql in the db container
	$(COMPOSE) exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

test: ## Fast tests (no Docker, no network)
	cd backend && uv run pytest -m "$(FAST_TESTS)"

test-int: ## All CI tests, including integration (needs Docker running)
	cd backend && uv run pytest -m "$(CI_TESTS)"

test-stack: ## Build the production images and run them (Docker; minutes, downloads the model weights)
	cd backend && uv run pytest -m stack

# macOS: keep the machine awake while the end-to-end tests run (an idle sleep fails them).
# Empty where caffeinate does not exist (Linux CI).
AWAKE := $(shell command -v caffeinate >/dev/null 2>&1 && echo caffeinate -i)

e2e: ## End-to-end tests of the web app in a browser (needs Docker; first: pnpm exec playwright install chromium)
	cd frontend && $(AWAKE) pnpm e2e

lint: ## Backend: ruff, mypy --strict, import-linter. Frontend: eslint, tsc, prettier --check
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports
	cd frontend && pnpm lint && pnpm typecheck && pnpm format:check

audit: ## Known vulnerabilities of the locked dependencies (asks OSV and the npm registry)
	cd backend && uv audit --locked --preview-features audit-command
	cd frontend && pnpm audit --prod

fmt: ## Format and autofix
	cd backend && uv run ruff format . && uv run ruff check --fix .
	cd frontend && pnpm format && pnpm lint --fix

typecheck: ## mypy --strict and tsc
	cd backend && uv run mypy src
	cd frontend && pnpm typecheck

gen-api: ## Export the OpenAPI document to docs/schemas/, then regenerate the client in frontend/src/lib/api
	cd backend && uv run python -m paroles.api.contract ../docs/schemas/openapi.json
	cd frontend && pnpm gen:api

demo: ## The site on a public dump, apart from development (DEMO_VERSION=vX.Y.Z DEMO_DUMP=… DEMO_SHA256=…)
	./scripts/demo.sh

demo-down: ## Stop the demo (its data is kept; docker volume rm paroles-demo_pgdata removes it)
	docker compose --file docker-compose.demo.yml --project-name paroles-demo down

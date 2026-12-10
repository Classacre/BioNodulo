# Local checks for a POSIX shell (Git Bash on Windows). CI also tests a second
# Python version, the browser workflows and the desktop shell.
#
# PY is the project's virtual environment when there is one (POSIX or Windows
# layout); pass PY=<interpreter> to use another, e.g. from a git worktree.

PY := $(firstword $(wildcard .venv/bin/python .venv/Scripts/python.exe) python)
WEB := web

.DEFAULT_GOAL := help

.PHONY: help dev dev-backend dev-web test test-py test-web lint lint-py \
        lint-web build build-web typecheck e2e e2e-ci verify install catalog \
        catalog-check locks-check ci

help: ## List available targets
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install: ## Install python (dev) + web dependencies
	$(PY) -m pip install -e ".[dev]"
	cd $(WEB) && npm ci

catalog: ## Regenerate node index/metadata and the catalog lock
	$(PY) scripts/gen_node_index.py
	$(PY) scripts/compile_catalog.py

catalog-check: ## Fail if the node index, catalog lock or template environment locks are stale
	$(PY) scripts/gen_node_index.py --check
	$(PY) scripts/compile_catalog.py --check
	$(PY) scripts/audit_template_environment_locks.py --known-failure robust_designer.json

locks-check: ## Fail if pixi.lock or uv.lock no longer match their manifests (fetches the pinned pixi if absent)
	$(PY) -c 'import sys; from bionodulo.environments.pixi import install_managed_pixi; sys.exit(0 if install_managed_pixi() else 1)'
	@set -e; pixi="$$($(PY) -c 'from bionodulo.environments.pixi import managed_pixi_path; print(managed_pixi_path())')"; \
	  "$$pixi" list --locked --no-install -e worker --platform linux-64 > /dev/null; \
	  "$$pixi" list --locked --no-install --platform linux-64 > /dev/null; \
	  echo "pixi.lock matches pixi.toml"
	uv lock --check

dev: ## Run the backend on 8765 and Vite on 5173
	@set -eu; \
	  trap 'kill "$$backend" 2>/dev/null || true' EXIT INT TERM; \
	  $(PY) main.py --dev --port 8765 --project-root workspace & backend=$$!; \
	  cd $(WEB) && npm run dev

dev-backend: ## Run the reloadable backend used by Vite's proxy
	$(PY) main.py --dev --port 8765 --project-root workspace

dev-web: ## Run Vite on 5173 (expects the backend on 8765)
	cd $(WEB) && npm run dev

test: test-py test-web ## Run backend + frontend test suites

test-py: ## Run the Python test suite (CI: pytest tests/)
	$(PY) -m pytest tests/ --tb=short

test-web: ## Run the frontend unit tests (CI: npm test)
	cd $(WEB) && npm test

lint: lint-py lint-web ## Lint backend + frontend

lint-py: ## Ruff lint (CI: ruff check bionodulo tests server.py main.py)
	$(PY) -m ruff check bionodulo tests server.py main.py

lint-web: ## ESLint the web sources (CI: npm run lint)
	cd $(WEB) && npm run lint

typecheck: ## Ratcheted mypy on the backend (fails if the error count grows)
	$(PY) scripts/mypy_ratchet.py

build: build-web ## Type-check + build the frontend (CI: npm run build)

build-web:
	cd $(WEB) && npm run build

e2e: ## Run the Playwright end-to-end suite (auto-starts the dev server)
	cd $(WEB) && npm run test:e2e

e2e-ci: ## Run browser tests with CI settings
	CI=true $(MAKE) e2e

verify: lint typecheck test build ## Local lint, type-check ratchet, unit tests and frontend build

ci: ## The checks of CI's Python quality, Python and Frontend jobs, in that order
	$(PY) -m ruff check bionodulo tests server.py main.py
	$(PY) scripts/mypy_ratchet.py
	$(MAKE) catalog-check locks-check PY="$(PY)"
	$(PY) -m compileall -q bionodulo server.py main.py
	$(PY) -m pytest tests/ -q --tb=short -n auto
	cd $(WEB) && npm run lint && npm run lint:i18n && npm run lint:css && \
	  npm run test:dependencies && npm test && npm run build && node scripts/check-bundle-size.mjs

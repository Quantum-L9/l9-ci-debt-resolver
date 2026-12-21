# Repository-owned implementation of the make-v2 execution phases.
#
# CI parity:
#   setup     -> the "Set up Python" and install steps of l9-lint-test.yml
#   validate  -> byte-compile and import the package, check the resolver
#                schemas, list capabilities (once per PR, in Core; L6)
#   check     -> ruff check, ruff format --check, strict mypy (a failure fails)
#   test-fast -> the bounded pull-request selection
#   test      -> the full pytest suite with its 85% coverage floor (Core's
#                nightly full suite runs it; the floor's one owner, L6)
#
# Core runs each phase as its own make process, so every recipe resolves the
# environment it needs rather than relying on state a previous phase exported.

PYTHON ?= python3
VENV := $(CURDIR)/.venv
BIN := $(VENV)/bin
export PATH := $(BIN):$(PATH)

.PHONY: repo-setup repo-validate repo-check repo-test-fast repo-test

repo-setup: ## Create .venv and install the project with dev extras
	@test -x "$(BIN)/python" || $(PYTHON) -m venv "$(VENV)"
	@"$(BIN)/pip" install --quiet --upgrade pip
	@"$(BIN)/pip" install --quiet -e ".[dev]"

repo-validate: ## Byte-compile and import the package; resolver schemas; capabilities
	@python -m compileall -q src
	@python -c "import l9_debt_resolver"
	@python scripts/validate_resolver_schemas.py
	@l9-debt-resolver capabilities

repo-check: ## Ruff lint, format check, strict mypy
	@ruff check .
	@ruff format --check .
	@mypy src --show-error-codes --pretty --install-types --non-interactive

repo-test-fast: ## Bounded pull-request selection
	pytest tests/contracts tests/classification tests/feedback tests/resilience -q

repo-test: ## Full pytest suite with the 85% coverage floor
	pytest -q --cov=l9_debt_resolver --cov-report=term-missing --cov-fail-under=85

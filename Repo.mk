# Repository-owned implementation of the make-v2 execution phases.
#
# CI parity:
#   setup     -> every workflow's install step (.venv from uv.lock)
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

# Dependencies come from uv.lock and nowhere else: `uv sync --locked` installs
# the versions and hashes it records and fails when pyproject.toml has outgrown
# it, instead of resolving again. --inexact keeps pip and uv in the environment.
# `python -m uv` is the uv installed by hash above. Where Core's expense judge
# follows a recipe, it refuses ./.venv/bin/uv as a script missing from the tree.
repo-setup: ## Create .venv and install the project with dev extras from uv.lock
	@test -x "$(BIN)/python" || $(PYTHON) -m venv "$(VENV)"
	@"$(BIN)/python" -m pip install --quiet --disable-pip-version-check --require-hashes --only-binary :all: -r requirements/uv-bootstrap.txt
	@UV_PROJECT_ENVIRONMENT="$(VENV)" UV_PYTHON_DOWNLOADS=never "$(BIN)/python" -m uv sync --quiet --locked --inexact --extra dev --python "$(BIN)/python"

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

# RES-CI-DEDUP: every main push runs the full suite once, in RESOLVER-P0

Campaign: CI constellation patch waves 2–5 (Wave 2, deduplicated). Lane RES-CI-DEDUP.
Amends the RES-CI-EFFICIENCY contract held by `tests/contracts/test_phase_workflow_ci.py`.
Base: `main` `c597f1e5` (#116, RES-CI-EFFICIENCY). Change: PR #117 commit `13f6d71`.

## Acceptance

**Accepted by the repository owner on 2026-12-19.** The decision was recorded in the CI-constellation working session that cleared the GAR merge blockers. It accepts the amended contract below in place of RES-CI-EFFICIENCY's rule that every phase workflow keeps a `Full suite` step.

## Context (main c597f1e)

- The seven RESOLVER-P0..P6 phase workflows each ran `Full suite` on every main push. Each used the same command, `pytest --cov=l9_debt_resolver --cov-report=term-missing --cov-fail-under=85`.
- Each run had the same install (`python -m pip install -e '.[dev]' -r requirements-ci.txt`), Python 3.11, runner (`ubuntu-latest`) and triggers (`pull_request`, `push` to `main`, no path filters).
- So one main push ran the same verification seven times. The step was already skipped on pull requests (`if: github.event_name != 'pull_request'`).

An earlier candidate kept all seven steps and added a cross-workflow receipt protocol to skip six of them. That protocol was a script, an artifact upload, `actions: read`, and GitHub API polling. GAR rejected it as a second receipt-reuse mechanism beside l9-ci-core's (Core AGENTS.md §76). This change removes the duplicated work instead.

## Decision

- RESOLVER-P0 Foundation (`.github/workflows/phase-0-foundation.yml`) is the sole full-suite owner. It keeps `Full suite` with its condition and exact command.
- RESOLVER-P1..P6 drop their duplicate `Full suite` step. Each keeps its own checkout, Python setup, install, schema validation, phase tests, Ruff, Mypy and capabilities gates.
- No permission, token, artifact, script or network call is added.

## Amended contract (what the test still pins)

`tests/contracts/test_phase_workflow_ci.py`:

- **Unchanged:**
  - the seven workflows exist;
  - each has one-resolution install and PR-only cancellation;
  - each keeps its triggers and its single `validate` job identity;
  - each keeps Ruff (`ruff check .`), Mypy (`mypy src`) and Capabilities (`l9-debt-resolver capabilities`);
  - no `continue-on-error`.
- **Owner:** `phase-0-foundation.yml` steps equal `OWNER_GATE_STEPS`, which is `GATE_STEPS` plus `Full suite` after `Phase tests`. `Full suite` keeps `if: github.event_name != 'pull_request'` and the exact 85% command (`FULL_SUITE`).
- **Others:** P1..P6 steps equal `GATE_STEPS` (no `Full suite`).
- **New invariant:** `test_every_main_push_runs_the_full_suite_exactly_once`. Exactly one phase workflow runs a `--cov=` suite, it is P0, and P0's trigger has no path filter.

## Evidence

- **Local:** `tests/contracts/test_phase_workflow_ci.py`, 24 passed on the change. The new invariant fails against `main`'s workflows, which is the negative control: seven runners where one is expected.
- **actionlint:** no findings on the changed workflows.
- **PR #117 head `8d06fb9`:** all seven `validate` jobs green, for example [P0](https://github.com/Quantum-L9/l9-ci-debt-resolver/actions/runs/50412676012/job/155542811976). Pull-request runs do not exercise the push-only step. The first main push after merge is the live proof that P0 alone runs it.
- **Same pattern in l9-ci-debt-lsp:** PR #129, LSP-CI-DEDUP, with P3 as owner.

## Trade-off

A full-suite failure on a main push turns one workflow red instead of seven. The suite, environment and floor are identical, so no verification is lost.

## Rollback

Revert the RES-CI-DEDUP commit. That restores the step in P1..P6 and the original contract test together.

## Amendment 2026-12-21 — L6 single ownership, TEST-NIGHTLY

l9-ci-core campaign CI-SELECTIVE-REUSE-01, lane L6 (one verification owner per
obligation per event), with two founder decisions (2026-12-21): TEST-NIGHTLY (no
test phase on a pull request, the merge queue or a push, the whole suite nightly),
and that the rule covers each repository's own local workflows. It supersedes the
"every other gate stays in every workflow" clause above.

| Obligation | Before | Owner now |
|---|---|---|
| Schema validation (`schemas/resolver/*.json`, Draft 2020-12) | 7 identical inline steps, PR + push | `Repo.mk` `repo-validate` → `scripts/validate_resolver_schemas.py`: Core's required check on a PR into main; `L9 Lint and Test` `make validate` on push, dispatch and a PR into another base |
| `l9-debt-resolver capabilities` | 7 steps | `repo-validate`, same two owners |
| `ruff check .`, `mypy src` | 7 phase steps + `l9-lint-test.yml` (ruff, format, advisory mypy) | `repo-check` (ruff check, ruff format --check, `mypy src`; a failure fails), same two owners |
| Full suite with the 85% floor | P0 on every push | `repo-test`, which Core's `nightly-full-suite.yml` runs each night |
| Phase tests | 7 workflows, PR + push | the same 7 workflows, on dispatch and a PR into another base; nightly, every phase test runs inside `repo-test` |

Unchanged: the seven workflows, their names, single `validate` job, install line
and concurrency. `RESOLVER-P1 Live Log Acquisition` is untouched. The contract
`tests/contracts/test_phase_workflow_ci.py` now pins this ownership
(`test_every_retired_phase_gate_has_one_owner_in_the_contract`,
`test_the_coverage_floor_has_one_owner`,
`test_lint_and_test_runs_the_contract_only_where_core_does_not`).
Local evidence (2026-12-21): `make setup`, `make validate`, `make check` pass on a
fresh `.venv`; the contract test passes (26). The 85% command passed in P0 on
main's last three pushes (2bb85f22, c597f1e5, 97643b39).

## 2026-12-29 correction: lint and types run on every pull request again

The table above names Core's required check as the owner of `repo-validate` and
`repo-check` on a pull request into main. Core's check has not been required on
this repository since 2026-12-21: organization ruleset 21895545 requires no
workflow (`rules/branches/main`, read 2026-12-29), and no `Analyze (central
Core)` run exists on a pull request here since that day. With the job skipped
and Core absent, a pull request into main merged with no lint, type or schema
check.

`L9 Lint and Test` `lint` therefore has no `if`: it runs `make setup`, `make
validate` and `make check` on every pull request, push and dispatch. The
contract test is now `test_lint_runs_the_contract_on_every_pull_request`. Tests
are unchanged. When Core's check is required here again, the skip returns and
Core is the one owner.

## 2026-12-29 correction: the install line reads `uv.lock`

The amendment above says the seven workflows keep their install line. They no
longer do: each one runs `make setup`, which installs from `uv.lock` with
`uv sync --locked`, and puts `.venv/bin` on the path. The old line resolved
again on every run and bypassed the lock. `tests/contracts/test_locked_install.py`
holds this.

# RES-MYPY-PIN: the resolver's blocking mypy gate runs the Core-lock version, with witnesses

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign
CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER), lane RES-MYPY-PIN. Brief sha256
`a967788189f3b4c77cb032c8bdbfd8135a2b7c6c0efe84fe15124e6c7768752d`. Base `main` `989def38`.

Gate cleared by the S-MYPY v2 receipt: auditor-1 found zero errors at every pin under mypy 2.3.0
(PASS). Resolver `main` `989def38` also had 0 errors under 2.3.0.

## Context (main 989def38)

- `Repo.mk:32` `@mypy src --show-error-codes --pretty --install-types --non-interactive` is already
  blocking: it has no `-` prefix.
- mypy was declared `mypy>=1.11,<2` in `requirements-ci.txt:8` and in the pyproject dev extra
  (`:20`). `uv.lock` resolved it to `1.20.2`, so the blocking gate ran a version the fleet did not
  measure.
- Core lock: `Quantum-L9/l9-ci-core` `.github/actions/install-consumer-ci/toolchain-lock.json:3`
  `"mypy": "2.3.0"`. This was re-verified at l9-ci-core `main`
  `39b03bac9ef68d618989fc142424f0d860e30d38`, the same commit the S-MYPY receipt used.

## Objective (from the brief)

1. Align the resolver's mypy pin to the Core lock (`mypy==2.3.0`) everywhere it is declared:
   `requirements-ci.txt`, the pyproject dev extra, and `uv.lock`. The lock is regenerated with the
   repository's own tool, not hand-edited. The gated version must equal the measured version.
   - If the workflow's `command -v mypy || pip install mypy` fallback could install a different
     version, report it as a CTO-QUESTION; do not edit the workflow.
   - If 2.3.0 changes any type-stub requirement, adjust only what is needed and say why.
2. Keep `Repo.mk:32` blocking (`@mypy`). No other `Repo.mk` line is touched.
3. Witnesses, as an automated test:
   - known-bad: one deliberate type error, in a fixture module outside `src`. Running the gate
     command on it exits non-zero and names the error code.
   - known-good: the clean `src` tree passes under the pinned version with exit 0.
4. A test asserts that the declared mypy pin equals the Core lock value recorded here. The
   l9-ci-core SHA is named, and nothing is fetched from the network at test time.

## Acceptance

- [x] mypy is pinned `==2.3.0` in every declaration (`requirements-ci.txt`, pyproject `dev`), and
  `uv.lock` agrees. Tests assert each one equals the documented Core lock value.
- [x] Known-bad witness: the gate command on the deliberate error exits 1 (red). Known-good: `src`
  exits 0 (green). Both are automated tests.
- [x] `make check` passes at the PR head under mypy 2.3.0. The test run prints the mypy version.
- [x] No existing test is skipped, weakened or deleted.
- [ ] The full CI is green on the published head.
- [ ] Both witnesses run in pull-request CI. See *Open question*.

## Implementation

| File | Change |
|---|---|
| `requirements-ci.txt` | `mypy>=1.11,<2` → `mypy==2.3.0`, with a comment naming the Core lock and this spec |
| `pyproject.toml` | dev extra `mypy>=1.11,<2` → `mypy==2.3.0`. No other pin changes. |
| `uv.lock` | Regenerated with `uv lock` (uv 0.11.32). The only changes: `mypy` `1.20.2` → `2.3.0`, and the new mypy dependency `ast-serialize` `0.13.1`. The lockfile header (`version = 1`, `revision = 3`) is unchanged. |
| `tests/fixtures/mypy_witness/known_bad.py` | A module with exactly one `[return-value]` error and no third-party imports, so `--install-types` never needs the network |
| `tests/toolchain/test_mypy_pin.py` | Six tests, described below |

The six tests in `tests/toolchain/test_mypy_pin.py`:

- `requirements-ci.txt` pins `CORE_LOCK_MYPY`.
- Every pyproject mypy declaration pins it.
- `uv.lock` resolves it.
- The installed mypy is that version. The test prints `[RES-MYPY-PIN] mypy <version> (Core lock 2.3.0)`
  to the CI log.
- Known-bad witness: the gate command on the fixture exits 1, with `[return-value]` and
  `Found 1 error in 1 file`.
- Known-good witness: the gate command on `src` exits 0 with `Success: no issues found`.

The witnesses run `sys.executable -m mypy <target> --show-error-codes --pretty --install-types
--non-interactive`, which is `Repo.mk:32` with the target as the only variable. The repository's
`[tool.mypy]` (strict) applies to both.

`CORE_LOCK_MYPY = "2.3.0"` is a constant. Its source, named in the test, is
`Quantum-L9/l9-ci-core@39b03bac9ef68d618989fc142424f0d860e30d38:.github/actions/install-consumer-ci/toolchain-lock.json:3`.

Decisions recorded:

- **Type stubs: no change.** The only third-party imports in `src` are `jsonschema` and
  `referencing`. The dev extra's `types-jsonschema` covers the first, and `referencing` ships its
  own types. mypy 2.3.0 needs no new stub, and `src` imports no `yaml`.
- **Workflow fallback: no different version possible.** In `l9-lint-test.yml:66-70`,
  `pip install -r requirements-ci.txt` runs first and installs `mypy==2.3.0`. Then
  `command -v mypy >/dev/null 2>&1 || pip install mypy` finds mypy and does nothing. The fallback
  could fire only if `requirements-ci.txt` were absent, and it is tracked. The Test Suite job
  (`:113-115`) installs `requirements-ci.txt` and then `-e ".[dev]"`, and both say `==2.3.0`. No
  CTO-QUESTION was needed for the fallback, and the workflow is not edited.
- **`Repo.mk`: not touched.** Line 32 stays `@mypy …` (blocking).

## Witness commands and exits (local, Python 3.11.18, mypy 2.3.0)

| Witness | Command | Exit | Output |
|---|---|---|---|
| known-bad | `mypy tests/fixtures/mypy_witness/known_bad.py --show-error-codes --pretty --install-types --non-interactive` | **1** | `error: Incompatible return value type (got "str", expected "int")  [return-value]`; `Found 1 error in 1 file (checked 1 source file)` |
| known-good | `mypy src --show-error-codes --pretty --install-types --non-interactive` | **0** | `Success: no issues found in 102 source files` |
| gate | `make check` (`repo-check`: ruff check, ruff format --check, `@mypy src …`) | **0** | `Success: no issues found in 102 source files` |

Red before, green after, for the pin tests:

- At base `989def38` (that tree with this lane's tests copied in): 3 failed, 3 passed. The three
  declaration tests fail against `mypy>=1.11,<2` and the lock's `1.20.2`.
- At the PR head: 6 passed.
- In a venv holding mypy 1.20.2,
  `test_the_installed_mypy_is_the_core_lock_version` fails with "the blocking gate would run mypy
  1.20.2, not the Core lock 2.3.0".

## Open question: pull-request CI placement

`tests/toolchain/` (this lane's write path) is not collected by any pull-request job:

- The Test Suite job (`l9-lint-test.yml`) runs `make test-fast`, which is
  `Repo.mk:35` `pytest tests/contracts tests/classification tests/feedback tests/resilience -q`.
- `phase-0-foundation.yml:41` runs `tests/contracts tests/runtime tests/architecture` on pull
  requests.
- The full `pytest --cov` (`:44`, and the other phase workflows) runs only on push, because of
  `if: github.event_name != 'pull_request'`.

So the witnesses run in CI after merge, not before. Running them on pull requests needs one of two
changes, and both are outside this lane's write paths:

- move the test under `tests/contracts/`; or
- add `tests/toolchain` to `Repo.mk` `repo-test-fast`.

This is held for the CTO.

## Evidence

- `tests/toolchain`: 6 passed.
- `make check`: exit 0.
- `ruff check` and `ruff format --check`: clean.
- The full suite was not run in session (the gate refuses it); CI owns it.

Authority: coding-agent mode ACTIVE, projection `l9.projection/coding-agent-execution@1`
ADMITTED_AND_CURRENT, bundle `@acbd296b0714`. Applied:

- L9-ASSURANCE-001: a pin is verified by tests, not asserted.
- L9-UNKNOWN-001: the PR-CI placement gap is stated, not assumed away.

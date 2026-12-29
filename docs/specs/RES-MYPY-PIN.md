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
- [x] The full CI is green on the published head: 26 non-skipped checks green at `70a17fd`.
- [x] Both witnesses run in pull-request CI. They live in `tests/contracts/`, which both
  pull-request jobs collect (RMP-D2). The jobs and steps that collected them at the PR head are
  recorded under *Pull-request CI placement*.

## Implementation

| File | Change |
|---|---|
| `requirements-ci.txt` | `mypy>=1.11,<2` → `mypy==2.3.0`, with a comment naming the Core lock and this spec |
| `pyproject.toml` | dev extra `mypy>=1.11,<2` → `mypy==2.3.0`. No other pin changes. |
| `uv.lock` | Regenerated with `uv lock` (uv 0.11.32). The only changes: `mypy` `1.20.2` → `2.3.0`, and the new mypy dependency `ast-serialize` `0.13.1`. The lockfile header (`version = 1`, `revision = 3`) is unchanged. |
| `tests/fixtures/mypy_witness/known_bad.py` | A module with exactly one `[return-value]` error and no third-party imports, so `--install-types` never needs the network |
| `tests/contracts/test_mypy_pin.py` | Six tests, described below (moved from `tests/toolchain/` under RMP-D2) |

The six tests in `tests/contracts/test_mypy_pin.py`:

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

## Pull-request CI placement (CTO decision RMP-D2)

The brief's first write path, `tests/toolchain/`, was not collected by any pull-request job:

- The Test Suite job (`l9-lint-test.yml`) runs `make test-fast`, which is
  `Repo.mk:35` `pytest tests/contracts tests/classification tests/feedback tests/resilience -q`.
- `phase-0-foundation.yml:41` runs `tests/contracts tests/runtime tests/architecture` on pull
  requests.
- The full `pytest --cov` (`:44`, and the other phase workflows) runs only on push, because of
  `if: github.event_name != 'pull_request'`.

The CTO decided (RMP-D2) to move the tests to `tests/contracts/test_mypy_pin.py`, which both
pull-request jobs collect. The fixture stays in `tests/fixtures/mypy_witness/`, and the
`tests/toolchain/` copy is removed so nothing is duplicated. `Repo.mk` is untouched.

Collected at the PR head (#99, head `70a17fdafd36ba02e8854f4a15b234ede6728fd1`, pull-request
event). Each log prints the version line from
`test_the_installed_mypy_is_the_core_lock_version`, which shows `tests/contracts/test_mypy_pin.py`
was collected and run:

| Workflow / job | Run / job id | Step | Log evidence |
|---|---|---|---|
| L9 lint/test (`l9-lint-test.yml`) / Test Suite | run `48208668164`, job `147978979819` | `make test-fast` (`pytest tests/contracts tests/classification tests/feedback tests/resilience -q`) | line 263 `[RES-MYPY-PIN] mypy 2.3.0 (Core lock 2.3.0)`; line 268 `240 passed` |
| RESOLVER-P0 Foundation (`phase-0-foundation.yml`) / validate | run `48208668242`, job `147978980178` | `pytest tests/contracts tests/runtime tests/architecture` | line 333 `[RES-MYPY-PIN] mypy 2.3.0 (Core lock 2.3.0)`; line 344 `69 passed` |
| Organization CI (Core) / Analyze (central Core) | run `48208668065`, job `147978980105` | `make check`, then `make test-fast` | line 503 `+ make check`; line 506 `Success: no issues found in 102 source files` (the blocking `Repo.mk:32` gate); line 514 `[RES-MYPY-PIN] mypy 2.3.0 (Core lock 2.3.0)`; line 519 `240 passed` |

All 26 non-skipped checks at `70a17fd` were green; 3 were skipped.

## Overlap waiver (CTO decision RMP-D1)

`make pr`'s overlap gate blocked publication over a textual conflict with a foreign PR, so the lane
is published with `PR_OVERLAP=ignore`. The justification, verbatim from the CTO's decision:

- The overlap is with a foreign Dependabot PR, Quantum-L9/l9-ci-debt-resolver#73 @ e85d04af
  (`pyproject.toml`, `requirements-ci.txt`, `uv.lock`). It is 21 behind main and dormant 3 days.
- Its target (mypy 2.4.0, `<3`) departs from the Core lock (2.3.0 at l9-ci-core 39b03bac). This
  lane implements the master's S-MYPY follow-on order to equal the Core lock, so it supersedes #73.
- #73 is not touched. Dependabot rebases or closes it.
- The base probe against main must still pass. Ignore covers only the #73 overlap; any conflict
  with main or with another PR is a new CTO-QUESTION.

The lane does not stack on #73. The resolver worktree has no `.l9/cto-mode/decisions.json`, so the
record is the environment variable plus this justification here and in the PR body.

## Evidence

- `tests/contracts/test_mypy_pin.py`: 6 passed.
- `make check`: exit 0.
- `ruff check` and `ruff format --check`: clean.
- The full suite was not run in session (the gate refuses it); CI owns it.

Authority: coding-agent mode ACTIVE, projection `l9.projection/coding-agent-execution@1`
ADMITTED_AND_CURRENT, bundle `@acbd296b0714`. Applied:

- L9-ASSURANCE-001: a pin is verified by tests, not asserted.
- L9-UNKNOWN-001: PR-CI collection is claimed only from the run logs cited above.

## 2026-12-29 correction: no workflow installs `requirements-ci.txt`

The Test Suite job and the phase workflows described above now run `make setup`,
which installs `mypy==2.3.0` from `uv.lock`. `requirements-ci.txt` still carries
the same pin, and `tests/contracts/test_mypy_pin.py` still holds all three equal.

# RES-CLASSIFY-NOISE: log noise and generic signals do not drive classification (D-C)

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE rev 4. Lane brief sha256
`c327e4e2adc8ef0cb9a448721e4e030d9fcfa38ab3ae3efbd80261223c6174e5`. Base
`main` `77552d38`.

Evidence: PR #90 receipt `docs/evidence/RES-ACQ-WITNESS-2026-12-08.md` at
`30d28ab3`, defect D-C. On real run `Quantum-L9/l9-ci-core` `47301120016`
(attempt 1), all four failed jobs classified `compilation` at 0.45. The cause
was log noise: `if-no-files-found: error` followed by a timestamp matched
`compiler_error` across a newline. Hash tokens such as `sha256` matched
`ruff_failure`. The resulting 0.45/0.45 tie was then broken alphabetically. The
real failure is a code-scanning ratchet, which no rule recognises.

## Objective (from the brief)

1. `classification/rules.py` `compiler_error` must not match across line
   boundaries, and must not match GitHub Actions input echo lines
   (`if-no-files-found: error`, `with:` blocks) or timestamps.
2. `classification/rules.py` `ruff_failure` must not match `sha256` or other
   hex or hash tokens. It matches ruff's real output shapes only, verified
   against ruff's documentation.
3. `classification/engine.py`: an equal-score tie is not broken alphabetically
   and silently. It is surfaced as ambiguous/unknown, with both candidates in
   the trace and lower confidence, using the existing trace model.
4. When no rule has real evidence, the result is the existing
   unknown/unclassified outcome, not the strongest weak match. A generic
   non-zero exit code alone never yields a specific category.

Out of scope: a new category (for example a code-scanning ratchet class), or
any schema enum change. That is a seam-6 contract question held by the master.

## Acceptance

- A fixture built from the real failed job log of run `47301120016` is
  redacted with the resolver's existing `LogRedactor`.
  - At `77552d38` it classifies `compilation` 0.45. That failure is shown.
  - After the change it does not classify `compilation`. It is unknown, with a
    trace naming why.
- A log with `sha256:<hex>` and no ruff output does not classify as ruff.
- A real compiler error and a real ruff failure still classify correctly.
  Existing positive tests are unchanged and green.
- A tie case yields ambiguous/unknown with both candidates in the trace.
- No existing test is skipped, weakened or deleted. The full suite is green in
  CI.

## Implementation

| Item | Change |
|---|---|
| 1 | `compiler_error`: `error[ \t]+` followed by a case-sensitive code `[A-Z]{1,3}\d{3,5}` on the same line (MSVC `error C2065`, C# `error CS0103`). `\s` could cross a newline. The optional single letter let a bare year such as `2026` match. `TS<nnnn>` is excluded, because the TypeScript compiler diagnostic belongs to the established `typescript_compile` rule (auditor finding on `73d458ed`). `fatal error:`, `compilation failed` and `could not compile` are unchanged. |
| 2 | `ruff_failure`: case-sensitive. It matches only the documented shapes: concise and pre-0.12 full `path.py:L:C: CODE …`; 0.12+ full `CODE [*] …` followed by a `--> path.py:L:C` line; and the summary `Found N error(s).` / `Found N errors (X fixed, Y remaining).`. A GitHub Actions timestamp prefix is allowed. |
| 3 | `RootCauseClassifier.classify`: when two or more categories share the top score (tolerance `1e-9`), the category is `unsupported`. Confidence becomes `min(0.49, score / number_of_tied_categories)`, and a limitation names every tied category and the score. `matched_signals` keeps every candidate's signals. The existing ≥ 0.70 conflict rule is unchanged for untied scores. |
| 4 | No change was needed. No rule matches a generic `Process completed with exit code N`, and the existing rule already forces `unsupported` when there is no failed-log signal. A test now pins this. |

Ruff shapes, Context7 `/astral-sh/ruff` and `/websites/astral_sh_ruff`,
checked 2026-12-08:

- `docs/tutorial.md`: `src/numbers/calculate.py:5:80: E501 Line too long (90 > 79)` and `Found 1 error.`.
- `docs.astral.sh/ruff/tutorial`: `…:1:1: UP035 [*] Import from …` and `[*] 1 fixable with \`--fix\`.`.
- `changelogs/0.12.x.md`, 0.12.9 "Improve rendering of the `full` output format": `F401 [*] \`pathlib\` imported but unused` then `  --> unused.py:8:19`.

The `Found N errors (X fixed, Y remaining).` form is ruff's after `--fix`. It is
the only shape not quoted from a fetched page.

Trace model: `schemas/resolver/classification-trace.schema.json` already
carries `unsupported` in the category enum, a free-text `limitations` array,
and every candidate in `matched_signals`. No schema field or enum value was
added.

## Evidence

- Fixture `tests/fixtures/classification/run-47301120016-job-144932703045.log`
  holds lines 557, 1095–1105, 1126, 3290–3297 and 3431–3434 of the job log,
  redacted with `LogRedactor` (class `UNIX_PATH`). The source was
  `GET repos/Quantum-L9/l9-ci-core/actions/jobs/144932703045/logs`, sha256
  `078b6dad5132d8b33511a4670e1a72b05e95f7a170fc1aa73204d3b4e290c973` (3442
  lines; the same hash the witness recorded). Provenance is in the sibling
  `.provenance.json`.
- At `77552d38` (`git archive` plus this lane's test file): the fixture gives
  `compilation 0.45 ['compiler_error', 'ruff_failure']`, and
  `tests/classification/test_noise.py` gives 12 failed, 14 passed.
- After the change, all four full real job logs (`144932703011`,
  `144932703045`, `144932703055`, `144932703067`) classify `unsupported`, with
  no failed-log signal.
- Scoped runs: `tests/contracts tests/classification tests/feedback
  tests/resilience` gave 128 passed; `tests/acquisition tests/activation
  tests/delegation tests/correlation` gave 151 passed. `ruff check`,
  `ruff format --check` and strict `mypy src` are clean. The full suite was not
  run in-session (gate); CI owns it.

Authority: coding-agent mode ACTIVE, projection
`l9.projection/coding-agent-execution@1` ADMITTED_AND_CURRENT, bundle
`@acbd296b0714` at `Quantum-L9/.github@0203266d`. Applied: L9-UNKNOWN-001 (an
unrecognised failure stays `unsupported`, and a tie is not coerced into a
category) and l9.contract/unknown-and-degradation@1.

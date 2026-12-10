# RES-REF-ADVANCE-2: the feedback workflow runs the resolver that carries #95, #98 and #99

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign
CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER), lane RES-REF-ADVANCE-2, under master ruling
FW-M7. CTO: session_013kCcgMvqKMVk33q725REEE. Brief sha256
`ab3eb012c612548d1c1ad4b69b6fdc0a4f996792c6fb6447da626af06cfbd35b`. Base `main` `f0992088`.

## Context (main f0992088)

- `.github/workflows/resolver-feedback.yml:54` pinned
  `RESOLVER_REF: "858d42f50f9eee8810a5b4a639501ea27fd3c1da"`, which is main's merge of #96. The
  comment at `:49-53` explained it.
- That pin predates three merges:
  - #95 RES-SUBJECT-UNBOUND;
  - #98 RES-MECH-PSEUDONYM (the drain-path privacy validation and mechanism pseudonyms);
  - #99 RES-MYPY-PIN.
- So the workflow ran a resolver without the mechanism-pseudonym privacy fix.
- The previous advance was RES-REF-ADVANCE (#97); see `docs/specs/RES-REF-ADVANCE.md`.

## Objective (from the brief)

1. Advance `RESOLVER_REF` to resolver main `f0992088…`, as the full 40-character SHA, or to main's
   tip if main has moved by the time the lane starts.
   - Update the comment at `:49-53` to name the new SHA and what it carries.
   - Change no other line of the workflow.
2. Add a witness: an automated test that reads `RESOLVER_REF` from the workflow and asserts that
   the pinned commit contains the merge commits of #95, #98 and #99. This spec names those SHAs
   with their REST evidence.
   - The test does not fetch from the network at CI time. It uses either (a) a recorded REST
     ancestry fixture, or (b) `git merge-base --is-ancestor`, but only if CI's checkout has full
     history.
   - Known-bad witness: the same assertion against the old pin `858d42f5` fails.
3. The test runs in the PR's CI, under `tests/contracts/`. This spec names the job and step that
   collected it at the PR head.
4. actionlint, zizmor and sha-pins stay green. Every action stays SHA-pinned.

## Acceptance

- [x] `RESOLVER_REF` names a resolver main commit that contains the merges of #95, #98 and #99.
  Each SHA and its REST evidence are cited below.
- [x] The witness test passes at the PR head and fails on the old pin `858d42f5`.
- [x] CI collected the witness at head `1513b19`: workflow `RESOLVER-P0 Foundation`
  (`.github/workflows/phase-0-foundation.yml`), job `validate`, step
  `pytest tests/contracts tests/runtime tests/architecture` (run 48212651246, job 147992489532).
  The log line reads `tests/contracts/test_resolver_ref_pin.py .......`, and the step ends with
  `76 passed`.
- [x] The workflow diff is limited to `RESOLVER_REF` and its comment.
- [x] actionlint, zizmor and sha-pins are green locally. No existing test is skipped, weakened or
  deleted.
- [x] CI is green on head `1513b19`. All 29 check runs ended success or skipped. The skipped
  runs are the `Publish analysis (Core)` branches that `no-publication` short-circuits.

## The pin

`RESOLVER_REF` is now `f09920887e5ecd4200d6f91fb86c3846cf57d2db`, resolver main's merge of #99.
At lane start, `GET repos/Quantum-L9/l9-ci-debt-resolver/commits/main` returned exactly this
SHA, so main had not moved. The comment block names it and what it carries.

Required merges (REST evidence: `GET repos/Quantum-L9/l9-ci-debt-resolver/pulls/<n>`, field
`merge_commit_sha`):

| PR | Lane | merge_commit_sha | merged_at |
|---|---|---|---|
| #95 | RES-SUBJECT-UNBOUND | `fdc2913204ac50a1aee4f19fe3c1245d6f328714` | 2026-12-08T21:00:59Z |
| #98 | RES-MECH-PSEUDONYM | `c41a6f35b77929c01611b34956b4a97683b9e495` | 2026-12-09T01:48:56Z |
| #99 | RES-MYPY-PIN | `f09920887e5ecd4200d6f91fb86c3846cf57d2db` | 2026-12-09T02:16:52Z |

Ancestry (REST evidence: `GET repos/Quantum-L9/l9-ci-debt-resolver/compare/<merge>...<ref>`,
captured 2026-12-09T02:20:41Z):

| ref | #95 | #98 | #99 |
|---|---|---|---|
| `f0992088` (new pin) | `ahead` 3, behind 0, base `fdc29132` | `ahead` 1, behind 0, base `c41a6f35` | `identical`, base `f0992088` |
| `858d42f5` (old pin) | `behind` 1 | `behind` 3 | `behind` 4 |

The old pin lacks all three merges, not only #98 and #99. #95 merged at 21:00:59Z, after #96
(`858d42f5`).

## Witness

Fixture: `tests/contracts/fixtures/resolver_ref_ancestry.json`, schema
`l9.resolver-ref-ancestry/v1`. It records:

- the three `pulls/<n>` merge SHAs;
- the six `compare` results above, each with the exact REST path as its `evidence`;
- the capture time and the capturing lane.

Option (a) was chosen because CI checks out with `git fetch --depth=1` (for example
`l9-lint-test.yml` "Checkout immutable event revision"), so there is no history for
`git merge-base`.

Test: `tests/contracts/test_resolver_ref_pin.py`, 7 tests.

- Reads the single `RESOLVER_REF` (a full 40-hex SHA) from the workflow, and requires recorded
  ancestry for it.
- A merge counts as an ancestor only if the record's `status` is `ahead` or `identical`, its
  `behind_by` is 0, its `merge_base_commit` is the merge itself, and its `base` and `head` match
  the merge and the ref.
- Asserts no required merge is missing at `RESOLVER_REF`.
- Known-bad: the same check on `858d42f5` reports #98 and #99 missing. #95 is missing too.
- Per merge, a tampered record (`behind_by` 1, `status` `diverged`, or a foreign merge base) is
  rejected, against a control that the real record is accepted.

Red and green:

| Tree | Result |
|---|---|
| PR head | 7 passed |
| main `f0992088` (old pin), with this lane's test and fixture copied in | `RESOLVER_REF 858d42f5… lacks the merges of #['95', '98', '99']` |

At main, 4 tests fail: the containment test and the three tamper tests, whose control reads the
old pin. 3 pass.

Refreshing the fixture: when `RESOLVER_REF` is next advanced, re-capture the `compare` records
for the new ref, or the test fails with "no recorded ancestry". That failure is intended, because
the fixture must name the commit actually pinned.

## Workflow checks (local)

- **actionlint 1.7.12** on `resolver-feedback.yml`: exit 0.
- **zizmor 1.30.1 `--offline`:** "No findings to report. Good job! (1 suppressed)", identical to
  main. The earlier lane recorded the same result with 1.33.1.
- **sha-pins:** 3 `uses:` lines, all pinned to 40-hex SHAs; none changed.
- **Diff:** `RESOLVER_REF` and its comment block only. Five comment lines became five, and the
  ref line changed.

## FW-M7: stale planned claim on the workflow

The claims check shows a planned claim on `.github/workflows/resolver-feedback.yml`: campaign
CI-CONSTELLATION-V4-A1, lane RES-FEEDBACK, CTO session_017xwbxy1rCKHi1faryYJ1wy.

- **It is stale.** That lane merged as #85 → `fbad1941` (plus #86 and #88), and the claim has no
  PR and no live writer.
- **The master ruled proceed (FW-M7).** The CTO's attempt to release the claim was refused by the
  host, so it stays recorded here.
- **If `make pr`'s overlap gate cites it,** the lane stops and reports a CTO-BLOCKER with the
  exact text.

## Evidence

- `tests/contracts/test_resolver_ref_pin.py`: 7 passed.
- `ruff check` and `ruff format --check`: clean.
- The full suite was not run in session (the gate refuses it); CI owns it.

Authority: coding-agent mode ACTIVE, projection `l9.projection/coding-agent-execution@1`
ADMITTED_AND_CURRENT, bundle `@acbd296b0714`. Applied: L9-EVIDENCE-001. The fixture attests only
the REST responses it records, with their paths and capture time.

# OIC-C1: every open issue in this repository gets one disposition

Campaign: ORG-ISSUE-CONVERGENCE-01, cycle 1, lane OIC-C1. Base `main` `a32bd4c1`.

Brief-SHA256: 6fdce677ae296c072382fd69f05a08b97c213a4fb42ef8fb26932cabd82e0f57

The digest is over the brief as the lane received it, from its `Brief-Kind:` line to the last line
of `## DECISIONS`, with one final newline.

## Requirements

- Every issue open at the start of the run has exactly one disposition, with evidence: FIXED,
  ALREADY SATISFIED, DUPLICATE, SUPERSEDED, ACTIVE CAMPAIGN, STANDING TRACKER, ARCHIVED or BLOCKED.
- An issue is closed only after the current code at the tip of `main` confirms it, and the closing
  comment names the tip, the inspected paths and the observed facts.
- An issue whose fix is only on an open pull request stays open.
- Each code change carries a test that fails on the base and passes on the head.
- `make validate`, `make check` and the targeted tests pass on the published head, and required CI
  is green there.

## Dispositions

Three issues were open on 2026-12-24.

| Issue | Disposition | Evidence |
|---|---|---|
| #129, the phase workflow contract test covers less than its comment says | FIXED by this change; open until it merges | At `a32bd4c1`, each of the six forms the issue lists passes the check. See below. |
| #110, Nightly findings (Core central scan) | STANDING TRACKER | The body starts with `<!-- l9-nightly-findings -->`; Core rewrites it every night. Its one counted finding, alert 11 in `resolver-feedback.yml`, belongs to another campaign that owns that file. |
| #84, L9 CTO lane registry | STANDING TRACKER | Label `l9-cto-registry`; it holds one comment per campaign and describes no defect. |

## Change for #129

The issue offered two repairs: narrow the comment, or widen the check. This widens the check, and
the comment now says what the check reads and what it does not. Only
`tests/contracts/test_phase_workflow_ci.py` changes; no workflow does.

| Form the issue lists | Refused by |
|---|---|
| `git` split over two lines | the backslash-newline is removed first, as the shell does |
| `gh api .../tarball/$REF` | any `gh` command |
| `pip install git+https://...@$REF` | any `git` other than `git [-C <dir>] rev-parse` |
| `curl` of an archive | any `curl` or `wget`, and any literal URL |
| a job that calls a reusable workflow | any job-level `uses` |
| a local composite action given a run-time revision | any local action |

- `git` is now an allow list of one subcommand, because a list of refused subcommands is what left
  the gaps.
- A called workflow and a local action are refused whatever they are given: their steps are in
  another file, which this check does not read. No phase workflow uses either one.
- The issue asked for one known-bad case per form in
  `test_the_checkout_rule_refuses_known_bad_steps`. Five are there. The called workflow is a job and
  not a step, so it has its own test, `test_the_checkout_rule_refuses_a_called_workflow`.

## Limits

The check reads the text of the workflow. A script that a step calls, or a program that opens its
own connection, is left to review. Whether a third-party action is pinned to a commit is checked by
Core's `sha-pins` scan, not here.

## Acceptance

| Criterion | Evidence |
|---|---|
| The new cases fail on the base | New cases against the check at `a32bd4c1`: 11 failed, 47 passed. |
| Each part of the rule is held by a test (audit finding F-134-1) | Dropping `git`, `gh`, `curl`, `wget`, the URL rule, the line join, the local action rule or the called workflow rule makes at least one test fail. |
| They pass on the head, and the real workflows still pass | `pytest tests/contracts`: 133 passed. |

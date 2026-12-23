# RES-WITNESS-CHECKOUT: the round-trip witness runs one reviewed l9-pr-repair commit

Campaign: OVERNIGHT-2026-12-23-LEARNING, lane L6-WITNESS-CHECKOUT. Base `main` `3c80143b`.

Brief-SHA256: f6526cea6fb66384a48590edddd9ff63fe832129174dbd7fef05ebf29e2bd55b

The digest is over the brief as the lane received it, from its `Brief-Kind:` line to the last line
of `## DECISIONS`, with one final newline.

## Problem

Core's nightly scan of 2026-12-23 (issue #110) reported three new CodeQL findings in
`.github/workflows/phase-6-pr-repair-delegation.yml`: `actions/cache-poisoning/poisonable-step`
twice (alerts 12 and 13) and `actions/untrusted-checkout/medium` once (alert 14).

They have one cause. The job `round-trip-witness` checked out `Quantum-L9/l9-pr-repair` at
`${{ inputs.pr_repair_ref }}`, a ref the dispatcher types, and then ran that checkout's code
(`uv sync`, then `python -m pr_repair`). A `workflow_dispatch` run on `main` can write caches that
later `main` runs read. So a branch nobody had reviewed could run there.

## Change

- `phase-6-pr-repair-delegation.yml`: the dispatch input is gone. The checkout names the commit
  `9c2531b0ce06ab50db9be0650b8c2d690e7a84ed`, which is l9-pr-repair `v0.5.0`. It is on that
  repository's `main` and contains the `propose` command (`src/pr_repair/cli.py`). Triggers, the
  `validate` job, concurrency, permissions and action pins are unchanged.
- `scripts/witness/delegation_round_trip.sh` is unchanged. The evidence still records both exact
  revisions; the l9-pr-repair one is still read from the checkout, not from the pin's text.
- `tests/contracts/test_phase_workflow_ci.py`: the assertion that recorded the input is replaced by
  two stronger ones. The dispatch of each listed phase workflow takes no input. In every
  `phase-*.yml`, no step takes `ref` or `repository` from any expression, another repository is
  checked out only at a full commit, and no run step fetches a revision with `git` or `gh`.
- `REPAIR-LOOP.md` no longer tells a person to pass `pr_repair_ref`.
  `docs/repair-authority-v0.1.md` never named the input, and what it says is still true, so it is
  unchanged.

## Designs considered

| Design | Decision |
|---|---|
| An exact reviewed commit in the workflow | **Chosen.** What runs is fixed by a reviewed file in this repository. A witness result can be reproduced from the workflow's own commit. |
| The literal branch `main` | Rejected. It also clears the findings, but the code that runs then changes without any change here, and two runs of one workflow commit can run different code. |
| Keep the input and check it (an allow list, or "is it on `main`?") | Rejected. It needs a run step that decides trust before the code runs, which is more to get wrong, and the finding would remain. |
| Rename the input, or fetch the typed ref in a run step | Rejected. That hides the behaviour from the scanner and keeps it. |
| Remove the job and run the script only by hand | Rejected. It loses the native CI evidence. |

## Moving the pin

Nothing moves the pin by itself, and this change enables no automation for it. Dependabot does not
update a checkout's `ref`. When a newer l9-pr-repair revision should be witnessed (a release, or a
change to `propose` or to either delegation contract), open a pull request here that:

1. replaces the commit and its version comment;
2. shows that the commit is on l9-pr-repair's `main`, in a clone of that repository:
   `git fetch origin main && git merge-base --is-ancestor <commit> origin/main`. GitHub also serves
   commits that exist only in a fork under the parent repository's name, so a commit that merely
   resolves is not enough;
3. shows `scripts/witness/delegation_round_trip.sh` passing locally against that commit.

An unmerged l9-pr-repair branch is witnessed by running the script locally, never in this job.

## Limits

- The witness no longer follows l9-pr-repair's `main`. A run proves the round trip for the pinned
  commit only. ADR-RESOLVER-030 Amendment 1 asks for evidence on the current mains of both
  repositories, so evidence offered for that condition needs the pin moved first.
- A person with write access can still dispatch this workflow from another branch of this
  repository. That runs in that branch's cache scope, not `main`'s.
- Alert 11 (`resolver-feedback.yml`) is outside this lane and is still reported.

## Acceptance

| Criterion | Evidence |
|---|---|
| No phase workflow checks out a run-time ref; the test fails if one does | `test_no_phase_workflow_checks_out_a_revision_chosen_at_run_time`. Against the workflow at `3c80143b` it fails, naming `${{ inputs.pr_repair_ref }}`. |
| The three findings are gone | CodeQL CLI 2.27.7, `actions-security-extended` suite, all 11 Actions files. Before: the three findings, plus alert 11. After: alert 11 only. |
| The witness passes against the pinned commit | Local run; output in the pull request. |
| actionlint; `pytest tests/contracts tests/delegation` | Clean; pass. |

# RES-ABSENT-SUBJECT — an explicit SDK-evidence absence stays reportable for an explicit subject

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER). CTO: session_013kCcgMvqKMVk33q725REEE.
Repository: Quantum-L9/l9-ci-debt-resolver, base main `e6956bfca50735322d018e99174134a6852a7322`.

## Amendment A1 of RES-REF-ADVANCE

This lane is amendment A1 of RES-REF-ADVANCE (CTO answer and directive, 2026-12-08).

**Write paths:**

- `src/l9_debt_resolver/correlation/service.py`, the absence path only;
- `tests/correlation/`;
- this spec.

**Why it is a separate PR.** `RESOLVER_REF` must name a main commit, so this fix merges first. RES-REF-ADVANCE (local, unpublished) then merges main, re-pins `RESOLVER_REF` to that merge, and publishes.

**Path claim.** The path's previous claim, RES-SUBJECT-ATTEMPT (#92), is merged. No open PR touches these paths (REST scan of the open PRs on 2026-12-08), and RES-SUBJECT-UNBOUND does not touch them.

## Defect

RES-REF-ADVANCE found it while advancing `RESOLVER_REF` to a resolver that carries #92.

- **What fails.** At `e6956bfc`, `build-feedback-event --no-sdk-evidence <reason>` raises `SubjectBindingError: subject_knowledge_mismatch` for evidence that carries an explicit cross-repository subject with a declared `--snapshot-id`.
- **Cause.** `RepositoryCorrelationService.correlate` applied the declared snapshot-id check to `AbsentSDKKnowledge`, whose snapshot id is `snapshot_absent_…`.
- **Impact.** Every central nightly job whose own bundle could not be located would lose its feedback event. That covers an expired, missing or unusable artifact, and the PR-lookup fallback.

## Constraints (CTO, FW-D7 binding)

- `build-feedback-event --no-sdk-evidence <reason>` must succeed for evidence with an explicit cross-repository subject. With no SDK knowledge there is nothing to mismatch.
- `SnapshotMismatchError` is never weakened: supplied knowledge must still equal the evaluated subject, and a mismatch still raises.
- The execution identity stays the Core run's.
- Tests cover four cases:
  1. absence plus an explicit cross-repository subject now succeeds (fail before at `e6956bfc`, pass after);
  2. knowledge supplied and matching the subject;
  3. knowledge supplied and mismatching the subject, which still raises;
  4. same-repository absence, unchanged.

## Change (`src/l9_debt_resolver/correlation/service.py`)

- **Absence detection.** `_supplies_no_knowledge(provider)` recognises the explicit absence by what supplied it: `cli.AbsentSDKKnowledge`, which only `build-feedback-event --no-sdk-evidence <reason>` builds. It never looks at snapshot strings.
  - The first version (`b125c34c`) matched the two string marks `snapshot_absent_` and `no SDK evidence:`.
  - The auditor showed that a supplied knowledge document can carry both from its producer, and then skips the declared snapshot-id check (`test_audit_supplied_knowledge_with_absence_marks_still_raises`, `9b7fc059`). That weakened FW-D7.
  - Detecting by provider type closes the gap: such a document is held to the subject and raises.
- **What changes for an absence.**
  - The declared snapshot-id check is skipped.
  - No "sdk evidence bound to the scanned subject" limitation is added, because nothing was bound.
  - The absence is still opened at the evaluated subject (or at the host, without one), as before.
- **What does not change.** The subject target, `SnapshotMismatchError` for supplied knowledge, and the provenance and ambiguity checks.

## Tests (`tests/correlation/test_absent_subject.py`)

| Case | Test | `e6956bfc` | This branch |
|---|---|---|---|
| 1. Absence + explicit cross-repository subject | `TestAbsenceWithExplicitSubject::test_the_absence_is_correlated_without_a_mismatch`, `::test_build_feedback_event_publishes_the_absence` (real CLI; event carries `no SDK evidence: artifact_expired`; `attempt_number` 1) | fail (`subject_knowledge_mismatch`) | pass |
| 1. The absence is opened at the subject | `TestSameRepositoryAbsenceUnchanged::test_the_absence_with_a_subject_is_opened_at_that_subject` | fail | pass |
| 2. Knowledge matching the subject | `TestSuppliedKnowledgeUnchanged::test_knowledge_matching_the_subject_is_bound` | pass | pass |
| 3. Knowledge mismatching the subject still raises | `::test_knowledge_mismatching_the_subject_still_raises`, `::test_a_declared_snapshot_other_than_the_knowledge_still_raises` | pass | pass |
| 4. Same-repository absence unchanged | `TestSameRepositoryAbsenceUnchanged::test_an_absence_without_a_subject_is_unchanged`, `::test_the_absence_is_opened_at_the_host_when_no_subject_is_bound` | pass | pass |

**At `e6956bfc`:** 3 failed and 5 passed. **On this branch:** 8 passed, plus the auditor's test, which passes with detection by provider type.

**Affected groups:** acquisition, providers, sdk, correlation, activation, feedback, architecture, contracts, classification and runtime, 438 passed. `ruff check`, `ruff format --check` and `mypy src` are clean. The full suite was not run locally (the gate refuses it), so CI runs it.

**Cross-check with RES-REF-ADVANCE (local `a829d81`):** with this `service.py`, its `tests/feedback/test_feedback_sink_lookup.py` passes 14/14. That includes `test_an_unlocatable_bundle_with_an_explicit_subject_still_publishes_an_absence`, which fails without it.

## Ordering

1. This PR merges into main.
2. RES-REF-ADVANCE merges main, re-pins `RESOLVER_REF` to that main merge commit, and publishes.

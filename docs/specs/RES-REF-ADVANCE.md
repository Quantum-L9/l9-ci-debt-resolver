# RES-REF-ADVANCE — the feedback workflow runs the resolver that binds subject and attempt, per bundle

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER). CTO: session_013kCcgMvqKMVk33q725REEE.
Repository: Quantum-L9/l9-ci-debt-resolver, base main `f3e8062f`, merged with main `e6956bfc`.
Brief sha256: `42f331db77abb074aadc01ad5a0cb88bf07abacde83e6b6d50825bcd73b22ddd`.

## Status: unblocked by RES-ABSENT-SUBJECT (#96)

This lane found a resolver defect.

- **Defect.** At `f3e8062f` and `e6956bfc`, `build-feedback-event --no-sdk-evidence <reason>` raised `SubjectBindingError: subject_knowledge_mismatch` for evidence carrying an explicit cross-repository subject.
- **Impact.** Every central nightly job whose bundle could not be located would lose its feedback event once `RESOLVER_REF` ran #92's resolver.
- **Resolution.** Fixed as amendment A1, RES-ABSENT-SUBJECT, PR #96, merged as `858d42f5`. It went in a separate PR because `RESOLVER_REF` must name a main commit.
- **Ordering.** This branch then merged main and re-pinned to `858d42f5`.
- **Test.** `TestPerBundleKnowledge::test_an_unlocatable_bundle_with_an_explicit_subject_still_publishes_an_absence` now passes.

## OBJECTIVE (copied from the brief)

1. Advance `RESOLVER_REF` to the main merge commit that contains #92 (and #94 if needed). Name the exact SHA and say why it is that one.
2. Per-bundle knowledge pass:
   - For each located finding bundle of the failed run at the pinned attempt, build SDK knowledge separately.
   - Bind each one to its own evaluated subject (repository and revision from the bundle `snapshot`), using #92's explicit subject binding.
   - Never bind to the host run's head.
   - Never merge bundles from different subjects into one knowledge document.
3. Where a located bundle cannot be bound to a subject, the event carries the existing absence handling that applies.
   - Do NOT add `subject_unbound`; RES-SUBJECT-UNBOUND owns that, after #93.
   - If no existing reason is truthful, write a CTO-QUESTION and keep the rest.
4. Execution provenance (Core run, run_attempt, job) stays the event's execution identity. Do not replace it with the subject.
5. actionlint, zizmor and sha-pins stay green. Every action stays SHA-pinned.

## Acceptance (copied from the brief)

| Acceptance | Evidence |
|---|---|
| `RESOLVER_REF` names a main commit that contains #92; the spec cites the SHA and REST evidence that it is on main | `858d42f50f9eee8810a5b4a639501ea27fd3c1da`, main's merge of #96 (RES-ABSENT-SUBJECT). `GET repos/Quantum-L9/l9-ci-debt-resolver/commits/858d42f5` gives the subject line "fix(correlation): an explicit SDK-evidence absence no longer mismatches an explicit subject (RES-ABSENT-SUBJECT) (#96)". `GET …/compare/858d42f5...main` returned `identical`. It contains #92's merge `04a2702a0df8c0e4febb2d6bd036d499211843be` (`git merge-base --is-ancestor` true). Why this commit: it is the first main commit with both #92's subject binding and #96's absence fix, both of which the per-bundle pass needs. It is also the commit this workflow version is based on ("Bump both together", `resolver-feedback.yml:49`). Earlier pins were `f3e8062f`, then `e6956bfc` (CTO directive), each superseded |
| Run 47301120016 attempt 1 has 4 bundles; a dry run against recorded REST responses and artifacts shows 4 separate knowledge documents, each bound to its own subject repository and revision, no SnapshotMismatchError, and the execution identity unchanged | Committed: `TestPerBundleKnowledge::test_four_bundles_four_knowledge_documents_each_bound_to_its_subject`, using the 4 real bundles and the real resolver CLI. Live, see the next section |
| For a single-bundle PR-analysis run, behaviour is unchanged | `tests/feedback/test_feedback_sdk_lookup.py` and `test_feedback_workflow_bundles.py` pass unchanged |
| A bundle whose subject cannot be bound never falls back to the host head | `test_a_bundle_without_an_explicit_subject_never_falls_back_to_the_host`, `test_a_subject_record_for_another_revision_is_not_bound` |
| actionlint, zizmor and sha-pins green; no test skipped, weakened or deleted; CI green | actionlint 1.7.12 exit 0; zizmor 1.33.1 "No findings (1 suppressed)", same as main; `uses:` unchanged (3, all SHA-pinned). CI: on the PR |

### Live dry run (REST GET only, no publish)

`resolver-feedback.yml`'s own "Acquire failed run", "Locate SDK finding bundle" and "Build feedback event" scripts were run for `Quantum-L9/l9-ci-core` run 47301120016, attempt 1. They used the resolver at `858d42f5`, the pinned `RESOLVER_REF`, and live REST, and every step exited 0. The same run at `f3e8062f` gave the same bindings.

| Evidence (job) | Execution identity (unchanged) | Knowledge, bound subject |
|---|---|---|
| 144932703045 | l9-ci-core `e59d14cb`, run 47301120016, attempt 1, `nightly-sink.yml` | Cognitive.Engine.Graphs `7e7911e7`, 40 findings |
| 144932703067 | same | Cursor-Governance `a5a0c85b`, 44 findings |
| 144932703055 | same | l9-ci-sdk `e9407b71`, 0 findings |
| 144932703011 | same | l9-ci-core `e59d14cb` (the host's own leg, bound directly), 2 findings |

- Four events were built, with no `SnapshotMismatchError`.
- All four carry the same `repository_pseudonym`, the host.
- All four have `attempt_number: 1`.
- The three cross-repository events carry the hashed "sdk evidence bound to the scanned subject" limitation.

Observed but outside this lane:

- `correlation.finding_ids` is empty: nightly logs carry no stack frames.
- `failure.category` is `unsupported` at `858d42f5`. It was `compilation` at `f3e8062f`, before #91 (D-C).

## Design (`.github/workflows/resolver-feedback.yml`)

- **`RESOLVER_REF`** is advanced to `f3e8062f…`, with its reason inline.
- **Acquisition is pinned to `--run-attempt "${ATTEMPT_NUMBER}"`**, the caller's `workflow_run.run_attempt`. The evidence then records that attempt, and `build-feedback-event --attempt-number` agrees with it.
- **One record per evidence bundle** when the failed run carries its own bundles. The lookup output is `sdk-evidence=per_bundle`, and each record is `sdk/per-bundle/<evidence>.json`:
  - `mode: subject`: the evidence's explicit subject record (`binding: explicit`, from acquisition) names the same repository and revision as the located bundle's `snapshot.revision`. `build-sdk-knowledge` then runs on that bundle alone, with `--repository <subject>`, giving one knowledge document per bundle.
  - Otherwise `mode: absent` with an existing reason:
    - `revision_unbound` when there is no explicit subject, or it names another revision;
    - `artifact_missing`, `artifact_expired`, `artifact_download_failed`, `artifact_missing_finding_bundle` or `artifact_not_a_finding_bundle` for that job's artifact;
    - `knowledge_build_failed`;
    - `no_analysis_run` for a non-nightly job.

  Nothing ever binds to the host head.
- **"Build feedback event"** passes each evidence bundle its own record. `--repository` stays the host, so the execution identity is unchanged.
- **The PR-analysis path is unchanged.**

## Tests (existing workflow test file)

`tests/feedback/test_feedback_sink_lookup.py`:

- **Changed:** one assertion in `test_the_nightly_bundle_of_the_failed_run_is_selected`. A located run now reports `per_bundle` at run level, and the bundle's own record `{"mode": "absent", "reason": "revision_unbound"}` is asserted in its place, because that fixture has no explicit subject.
- **Added:** 4 tests in `TestPerBundleKnowledge`, one of which fails (see Status).
- **Fixtures:**
  - `core-nightly-{l9-ci-core,l9-ci-sdk,cursor-governance}-finding-bundle.json`: the run's real bundles (artifacts 15824556397, 15823488617, 15825400082), trimmed to at most one finding, each validated against l9-ci-sdk `finding-bundle.schema.json` at `7de738e9`.
  - `core-nightly-47301120016-sdk-invocations.json`: each job's real redacted `Executing SDK command:` line.

## Results

- **Affected groups** after merging main `858d42f5`: acquisition, providers, sdk, correlation, activation, feedback, architecture, contracts, classification and runtime, 443 passed and 0 failed. `tests/feedback/test_feedback_sink_lookup.py` passes 14/14.
- **Lint and types:** `ruff check` and `mypy src` are clean.
- **Against main's workflow:** the per-bundle and witness tests fail.

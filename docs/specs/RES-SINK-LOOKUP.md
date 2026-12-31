# RES-SINK-LOOKUP — the feedback workflow locates the failed run's own finding bundle (D-E)

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER). CTO: session_013kCcgMvqKMVk33q725REEE.
Repository: Quantum-L9/l9-ci-debt-resolver, base main `77552d38`.
Brief sha256: `de59aa12256dc3bc52894c282d349596c6685cbf4e21ade08754e1aec5fb7f79`.

Evidence: PR #90 receipt (D-E).

- `.github/workflows/resolver-feedback.yml:169-195,245` looks only for an `l9-analysis.yml` run and the artifact `l9-semgrep-pr-semgrep-<run_id>-<attempt>`.
- A nightly-sink run therefore gets `no_analysis_run` while its own bundle exists, as artifact `l9-semgrep-nightly-<slug>-<run_id>-<attempt>` with member `l9/nightly-<slug>/finding-bundle.json`.
- Real witness: Core run 47301120016, attempt 1.

## Stale claim (recorded per master [M-3](b))

`.github/workflows/resolver-feedback.yml` carried a registry claim:

- campaign CI-CONSTELLATION-V4-A1, lane RES-FEEDBACK;
- cto session_017xwbxy1rCKHi1faryYJ1wy;
- state planned, pr null.

RES-FEEDBACK merged as #85 (`fbad1941`), and the owning session is not found. The claim is stale, and no live writer holds the path (D18). The master dispositioned it ([M-6] / FW-D9; notice in registry comment https://github.com/Quantum-L9/l9-ci-debt-resolver/issues/84#issuecomment-7519913017).

## OBJECTIVE (copied from the brief)

1. Before the PR-analysis lookup, look first in the failed run itself, at the same `run_id` and `run_attempt`, for SDK finding-bundle artifacts matching the nightly naming.
   - Verify the artifact and member names against l9-ci-core's nightly sink workflow at a pinned SHA, and name that SHA.
   - Keep the existing PR-analysis lookup as the fallback.
2. Pin the attempt: use the failed run's `run_attempt` from the workflow_run payload. Never use "latest".
3. Only when neither source has a bundle may the absence reason be `no_analysis_run`. Use only the reasons the current feedback event schema already allows; do not change the schema (another lane owns it).
   - If separating "none exists" from "not located" needs a new reason value, write a CTO-QUESTION and keep the rest.
4. Actionlint, zizmor and sha-pins must stay green. Any new action is SHA-pinned.

## Acceptance (copied from the brief) and where each is met

| # | Acceptance | Test | main `77552d38` | This branch |
|---|---|---|---|---|
| A1 | For run 47301120016 attempt 1, the lookup's selection logic, exercised by a test or a dry-run script against recorded REST responses, selects the nightly bundle artifact and member. At main it yields `no_analysis_run` | `tests/feedback/test_feedback_sink_lookup.py::TestWitnessRun::test_the_nightly_bundle_of_the_failed_run_is_selected` (also `test_each_failed_nightly_job_selects_its_own_artifact`) | reason `no_analysis_run` | selects `l9-semgrep-nightly-quantum-l9-cognitive-engine-graphs-47301120016-1` (id 15824114727), member `l9/nightly-quantum-l9-cognitive-engine-graphs/finding-bundle.json`, revision `7e7911e7` |
| A2 | For a PR-analysis run shape, the existing lookup still selects `l9-semgrep-pr-semgrep-*` | unchanged `tests/feedback/test_feedback_sdk_lookup.py` (all pass, e.g. `test_the_latest_analysis_attempt_names_the_artifact`); `TestPullRequestShapeUnchanged` shows a non-nightly job never requests the run's own artifacts | pass | pass |
| A3 | A requested attempt 1 never selects an attempt-2 artifact | `TestAttemptPinning` (both tests) | n/a (no own-run lookup) | attempt-2 artifact never downloaded or selected |
| A4 | actionlint, zizmor and sha-pins are green. No existing test is skipped, weakened or deleted, and CI is green | see below | — | CI |

The new test file run against main's workflow: 10 failed. On this branch: 10 passed. All `tests/feedback` pass: 87 passed (77 existing, unchanged, plus 10 new).

Lint:

- `actionlint` 1.7.12 on the workflow: exit 0.
- `zizmor --offline` 1.33.1: "No findings to report (1 suppressed)", the same as on main.
- No `uses:` was added; the count is 3 before and after, so nothing new needs a SHA pin.

## Pinned names (l9-ci-core)

Verified in `.github/workflows/nightly-sink.yml` at `e59d14cb153bb84a08267ff907baf1a95772092d`, the revision run 47301120016 ran, and unchanged at main `2ec625781a3f652cca2770526b1c68a772b79d04`:

| Name | Source |
|---|---|
| job `Nightly ${{ matrix.repository }}` | line 68 |
| matrix id `nightly-${{ matrix.slug }}` | line 84 |
| artifact `l9-semgrep-${MATRIX_ID}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}` | line 213 |
| upload of `artifacts/l9/<matrix_id>/` (member `l9/<matrix_id>/finding-bundle.json`) | lines 574-580 |
| slug `re.sub(r"[^a-z0-9]+", "-", repository.lower()).strip("-")` | `tools/promotion_canary.py:1427` |

The witness artifact's member matches: `l9/nightly-quantum-l9-cognitive-engine-graphs/finding-bundle.json`.

## Design (`.github/workflows/resolver-feedback.yml`, step "Locate SDK finding bundle")

### 1. The failed run's own nightly bundles come first

- **Which jobs.** For each evidence bundle whose failed job is named `Nightly <owner/name>`, the expected artifact is `l9-semgrep-nightly-<slug>-<run_id>-<attempt>` and the member is `l9/nightly-<slug>/finding-bundle.json`.
  - Without such a job, the run's own artifacts are never requested, so ordinary runs are unchanged.
- **Listing.** `GET actions/runs/<run_id>/artifacts?per_page=100&page=N`, at most 10 pages.
- **Exact names only.** The name carries the run id and the attempt, so another attempt's artifact is never selected. An artifact whose `workflow_run.id` differs from the run is also never selected.
- **Verification.** Each selected artifact is downloaded, and its member must be an `l9.finding-bundle/v1` object. The selection is recorded in `sdk/own-run.json`: job, subject repository, artifact id and name, member, `snapshot.revision`, finding count.

### 2. The attempt

The attempt is `inputs.attempt-number`. The listener template passes `github.event.workflow_run.run_attempt` (`docs/templates/resolver-feedback-listener.yml:38`), and "latest" is never used. A value that is not a positive integer makes the own-run lookup unavailable.

### 3. Fallback and reasons

All reasons are existing `NO_SDK_EVIDENCE_REASONS`; the feedback event schema is unchanged.

- **Bundle located in the run itself.** The PR-analysis lookup is skipped and the event reason is `revision_unbound`.
  - The bundle describes the scanned subject (for example CEG `7e7911e7`), not the failed run's head (Core `e59d14cb`).
  - Binding it requires the resolver's explicit subject binding (RES-SUBJECT-ATTEMPT, #92). `RESOLVER_REF` (`0e392ae5`) does not carry it, so the knowledge is not built or bound, and the event says so instead of claiming there is no analysis.
- **Bundle found but unusable.** The first reason found: `artifact_download_failed`, `artifact_missing_finding_bundle` or `artifact_not_a_finding_bundle`.
- **Otherwise, the existing PR-analysis lookup runs unchanged.** If it ends in `no_analysis_run` but the own-run lookup was unavailable, or a nightly job's artifact was missing or expired, the reason becomes `lookup_unavailable`, `artifact_missing` or `artifact_expired`. So `no_analysis_run` is used only when neither source has a bundle.

## Decisions and follow-ups

- **Located but not yet bindable: `revision_unbound`.**
  - The existing reasons cannot say "a bundle exists in the run but this resolver pin cannot bind its subject".
  - The nearest honest value is `revision_unbound`: the knowledge revision is not bound to the failed head. It is not `no_analysis_run`, which would be false.
  - Separating "located, unbindable" from "unbound" needs a new reason value in the feedback-event schema (another lane), so it is raised as a CTO-QUESTION.
- **Using the bundle** (building the knowledge and binding it to the subject) needs `RESOLVER_REF` advanced to a resolver that carries RES-SUBJECT-ATTEMPT (#92), then a per-bundle knowledge pass in "Build feedback event". That is a follow-up after #92 merges.
- **Not addressed here:** no trigger exists for Core's nightly (path (a) of #90). Core has no listener that calls this workflow; this lane changes only the lookup.

## Tests

Two files:

- `tests/feedback/test_feedback_sink_lookup.py` (new, 10 tests). It reuses the existing workflow harness (`tests/feedback/test_feedback_workflow_bundles.py::_Job`), which runs the step's script against recorded REST responses.
- Fixtures:
  - `tests/feedback/fixtures/core-nightly-47301120016-artifacts.json`: the recorded `GET …/runs/47301120016/artifacts`, trimmed to the fields read plus dates; all 15 artifacts kept.
  - `tests/feedback/fixtures/core-nightly-ceg-finding-bundle.json`: artifact 15824114727's bundle, trimmed to one finding.

No existing test was changed.

## Addition of 2026-12-31: a repository's own nightly (RESOLVER-PREFIX)

Campaign ADOPT-12-27, lane RESOLVER-PREFIX.

**The miss.** "Which jobs" above matched the whole job name against `Nightly <owner/name>`. That is the name only when the sink runs directly, as in Core. Core's `self-nightly.yml` calls `nightly-sink.yml` from its job `sink`, and a repository calls `self-nightly.yml` from a job of its own workflow. No leg of such a run was recognized, so its bundle was never looked for and the event said `no_analysis_run`.

**The real form.** GitHub names a job of a called workflow `<calling job> / <job>`, once per level of calling. The job listings of two real self-nightly runs of a private repository (one dispatched, one scheduled) both show the leg as `<calling job> / sink / Nightly <owner/name>`, where `<owner/name>` is the repository the run belongs to. Both also carry the artifact under its unchanged name, `l9-semgrep-nightly-<slug>-<run_id>-<attempt>`.

**The rule** (`nightly_subject` in the step "Locate SDK finding bundle"):

| Job name | Nightly leg |
|---|---|
| `Nightly <owner/name>` | yes, for any repository, exactly as before |
| `<calling job> / … / Nightly <owner/name>`, at any depth | only when `<owner/name>` is the failed run's own repository |
| anything else, including a name that only contains the text | no |

- The number and the names of the calling jobs are not fixed. The outer one is the calling repository's choice, and Core may rename the inner one.
- A self nightly scans only the repository it runs in (l9-ci-core `docs/self-nightly.md`), so a called leg that names another repository is refused.
- A repository can still name an unrelated called job `Nightly <its own name>`. The name cannot tell that job apart, but the exact artifact name does: without that artifact the pull-request lookup decides, as for any other job.

**The same assumption elsewhere: none.** In `src`, a job name is only copied, sorted or listed in a limitation. Receipts are bound by job id (`acquisition/core_receipt.py`), and the subject comes from the SDK invocation in the log (`acquisition/subject.py`). In `resolver-feedback.yml` the lookup step is the only reader of a job name, and the later steps use the names it recorded.

**Tests:** `tests/feedback/test_feedback_self_nightly_lookup.py`. The called forms fail on main at `e325696`. The refusals also hold there, because main refuses every called name; they guard the new rule.

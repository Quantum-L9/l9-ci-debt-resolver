# RES-SUBJECT-ATTEMPT — acquisition binds the scanned subject and the exact attempt (D-A, D-B)

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE rev 4. CTO: session_013kCcgMvqKMVk33q725REEE.
Repository: Quantum-L9/l9-ci-debt-resolver, base main `77552d38`.
Brief sha256: `f4d7015e261f87e2427faeb33da6babbcdefdf492eb3f0750f482ca499f60dd5`.

Evidence:

- PR #90 receipt `docs/evidence/RES-ACQ-WITNESS-2026-12-08.md` at `30d28ab3`, defects D-A and D-B.
- Real witness: Core run 47301120016, job 144932703045, attempt 1.
  - The workflow repository's commit is Core `e59d14cb`.
  - The scanned subject is CEG `7e7911e7`.

## OBJECTIVE (copied from the brief)

### 1. D-A (subject)

Failed-run acquisition must record the run's host repository and commit separately from the scanned subject repository and commit.

Correlation must bind the SDK knowledge snapshot to the subject, not the host, so that a central (Core-hosted) run correlates with the bundle that run produced (`acquisition/service.py:191-195`, `sdk/document_adapter.py:51-63`, `correlation/service.py:33-36`).

- The subject is taken from evidence the run carries, i.e. the finding bundle's `snapshot` repository and revision. Verify those field names against l9-ci-sdk at a pinned SHA and name it.
- The subject is never taken from a caller flag alone.
- When host and subject differ and no subject evidence exists, correlation is refused with an explicit reason. It must never silently bind the host commit.

### 2. D-B (attempt)

Acquisition pins `run_attempt` (`providers/github/parser.py:24-57`, `providers/github/provider.py:112`).

- Use the attempt-scoped jobs endpoint, or `filter=all` filtered to the requested attempt.
- A re-run with a newer attempt must never replace the requested one.
- The attempt is derived from the run when not given, and recorded in the evidence.
- `cli.py:449-453` must no longer default `attempt_number` to 1 when the evidence carries the real attempt. Keep the flag as an explicit override that must agree with the evidence, or refuse.

### Out of scope

- `.github/workflows/**`, and the feedback event schema `schemas/resolver/intelligence-feedback-event.schema.json`.
- `schemas/resolver/evidence-bundle.schema.json` and `failed-run-reference.schema.json`, unless no other repository consumes them.

## Acceptance (copied from the brief) and where each is met

| # | Acceptance | Test | Base `77552d38` | This branch |
|---|---|---|---|---|
| A1 | A test built from the real run's shape (host Core e59d14cb, subject CEG 7e7911e7, bundle snapshot = CEG) correlates the bundle with the run, with no SnapshotMismatchError. It fails at 77552d38 and passes after the change | `tests/correlation/test_subject_binding.py::TestRealRunShape::test_a_central_run_correlates_with_the_bundle_it_produced` | `SnapshotMismatchError: SDK snapshot does not match repository revision` | correlates; snapshot `7e7911e7` |
| A2 | A test where host differs from subject and there is no subject evidence is refused with a named reason. It never binds the host commit | `TestRefusals::test_no_subject_evidence_is_refused_with_a_named_reason`, `test_a_caller_named_repository_alone_cannot_bind`; `tests/sdk/test_document_adapter_subject.py` | no named reason (module absent) | `SubjectBindingError`, reason `subject_evidence_missing` |
| A3 | A test where a run has attempts 1 and 2 and attempt 1 is requested gets attempt-1 jobs and logs only. The recorded attempt is 1 | `tests/providers/github/test_attempt_pinning.py::TestRequestedAttempt::test_attempt_one_gets_attempt_one_jobs_and_logs_only` | fails (`TypeError: … unexpected keyword argument 'run_attempt'`) | passes |
| A4 | A test where the `attempt_number` override disagrees with the evidence is refused | `tests/acquisition/test_attempt_and_subject_provenance.py::TestFeedbackAttemptNumber::test_a_disagreeing_override_is_refused` | fails (at base nothing records an attempt and `--attempt-number` is taken as given, default 1) | refused; no event written |
| A5 | No existing test is skipped, weakened or deleted. The full resolver test suite is green in CI | see below | — | CI |
| A6 | Every SDK field name used is cited against l9-ci-sdk at a named SHA in the spec | see "SDK field names" | — | — |

### A1 known-bad and known-good

Known-bad at base: the same real pair (`tests/correlation/fixtures`) through `RepositoryCorrelationService` at `git archive 77552d38` prints `REFUSED SnapshotMismatchError SDK snapshot does not match repository revision` (exit 1). On this branch it prints `CORRELATED snapshot 7e7911e76e139d6c35d4d5e15c6190502327a753` (exit 0).

The new test files fail against the base sources:

- `test_attempt_pinning.py` and `test_attempt_and_subject_provenance.py`: 28 failed.
- `test_subject_binding.py` and `test_document_adapter_subject.py` cannot be collected at base, because `acquisition.subject` does not exist there.

On this branch all 48 new tests pass.

The same chain also ran end to end on the real run, using this branch's code: `acquire-github-run --repository Quantum-L9/l9-ci-core --run-id 47301120016` (REST GET only), then `build-sdk-knowledge` on the full artifact 15824114727 bundle, then `correlate-classify`.

- Acquisition exits 0. The CEG job's evidence keeps the execution identity `Quantum-L9/l9-ci-core@e59d14cb`, run 47301120016, attempt 1, job 144932703045, `.github/workflows/nightly-sink.yml`. It also carries the explicit subject `Quantum-L9/Cognitive.Engine.Graphs@7e7911e7`.
- Correlation exits 0 at snapshot `7e7911e7`.

### A5: existing tests

`tests/acquisition/test_service.py` and `tests/acquisition/test_evidence_bundle.py` hold fakes of the `AcquisitionProvider` protocol. They gained only the new `run_attempt` keyword, and their `FailedRun` now reports attempt 1. No assertion changed (`git diff 77552d38 -- tests`: +8/−2, all in signatures and constructors).

The affected groups pass locally: `tests/acquisition tests/providers tests/sdk tests/correlation tests/activation tests/feedback tests/architecture tests/contracts tests/classification tests/runtime`, 337 passed.

`ruff check`, `ruff format --check` and `mypy src` are clean. The full suite was not run locally (the gate refuses it), so it is CI's.

## SDK field names (A6)

Verified against l9-ci-sdk at `7de738e9d33193f2ca72bbd6f8de4d1b92f5011c`. That is the SDK revision the witness run provisioned: job log lines 212, 266, 330 and 354 `sdk-revision:`.

| Field | Where in the SDK | Use here |
|---|---|---|
| `schema` = `l9.finding-bundle/v1` | `l9_ci/schemas/v1/finding-bundle.schema.json` line 23 | adapter contract check (unchanged) |
| `snapshot.revision` (optional in the SDK schema) | same file, lines 38-58 | the subject revision the knowledge describes |
| `snapshot.snapshot_id` (required) | same file, lines 38-58 | must equal the `--snapshot-id` the log declares |
| `snapshot.repository_root` (required; a local path) | same file, lines 38-58 | **not** a repository identity; not used |

The witness bundle (artifact 15824114727) validates against that schema with 0 errors. The committed fixture, trimmed to one finding, also validates with 0 errors.

**The bundle carries no repository identity.** `snapshot` has only `snapshot_id`, `repository_root`, `revision` and `dirty`, and `additionalProperties` is false. So "the finding bundle's snapshot repository" does not exist in the SDK contract.

The decision recorded here:

- **Subject revision and snapshot**: from the bundle (`snapshot.revision`, `snapshot.snapshot_id`).
- **Subject repository**: from the failed job's own log, where the SDK prints the invocation that produced the bundle. Witness log line 622: `Executing SDK command: … --snapshot-id 7e7911e7… --repository Quantum-L9/Cognitive.Engine.Graphs --revision 7e7911e7…`. The line survives redaction, as acquisition's own bundle shows.
- **The knowledge document's repository** comes from the caller flag `build-sdk-knowledge --repository`. It is accepted for a subject only when the log declares the same repository. Correlation binds the knowledge to the subject only when the log declaration, the knowledge repository, the knowledge revision and (when declared) the snapshot id all agree.

## Operator decision FW-D7 (CTO directive, binding)

1. **Two identities stay distinct, and both are bound explicitly.**
   - **Execution provenance** is the run that executed: repository, run id, `run_attempt`, job id, workflow path and workflow revision. For run 47301120016 the workflow revision is head_sha `e59d14cb`.
   - **Evaluated subject** is what was scanned (CEG `7e7911e7`).
   - The evidence bundle's `repository` and `revision` stay the execution identity. Both identities are recorded as explicit records in `evidence.artifact_provenance`: `execution` and `subject`.
   - The subject never replaces the execution identity.
2. **`SnapshotMismatchError` is not weakened.**
   - The SDK snapshot must equal the evaluated subject. Every subject refusal is a `SubjectBindingError`, a subclass of `SnapshotMismatchError`.
   - Host differing from subject is accepted only through the explicit `subject` record. Correlation never infers a subject from the log on its own: a log that declares CEG, without the record, is refused `subject_evidence_missing` (`test_a_log_declaration_without_the_explicit_binding_is_refused`).
3. **`run_attempt` is pinned, and `filter=latest` is gone from the code.**
   - The service always uses the attempt-scoped endpoints.
   - A provider call without an attempt lists `filter=all` and is refused when the jobs span more than one attempt (`test_an_unpinned_listing_spanning_attempts_is_refused`).
4. **Producer-owned structured evidence first.** Core PR #449's Analyze receipt was read at l9-ci-core `2ec625781a3f652cca2770526b1c68a772b79d04`: `docs/analyze-receipt.md` and `.l9/core-analyze-receipt.schema.json`, schema `l9.core-analyze-receipt/v3`.
   - It carries `repository`, `run_id`, `run_attempt`, `job`, `matrix_id`, `tested_revision`, `core_sha`, `workflow_path` and `workflow_blob`.
   - It is uploaded only by org-ci's Analyze job (`org-ci.yml:3265-3330`, artifact `l9-core-analyze-receipt-<run_id>-<run_attempt>-<matrix_id>`).
   - `nightly-sink.yml` at `2ec62578` uploads none, and run 47301120016 has 0 `l9-core-analyze-receipt-*` artifacts (`GET …/runs/47301120016/artifacts`).
   - Its `repository` is the GitHub context, i.e. the host, so even where it exists it cannot name a central job's subject repository.
   - The witness run therefore has no receipt field to take. Each field below names the source it was taken from.

### Field sources

| Identity | Field | Source used | Receipt field (org-ci Analyze runs only) |
|---|---|---|---|
| execution | repository | REST `GET actions/runs/{id}`: the request path, cross-checked against `repository.full_name` when present | `repository` |
| execution | run id | REST run `id` | `run_id` |
| execution | run attempt | REST run `run_attempt`, or `GET actions/runs/{id}/attempts/{n}` | `run_attempt` |
| execution | job id | REST `GET actions/runs/{id}/attempts/{n}/jobs` `id` | `job` (a job key, not the REST id) |
| execution | workflow path | REST run `path` | `workflow_path` |
| execution | workflow revision | REST run or attempt `head_sha` | `core_sha` |
| subject | repository | log line `Executing SDK command: … --repository <owner/name>` (witness log line 622). No structured field carries it: the receipt is absent and names the host, and the SDK bundle has no repository | — |
| subject | revision | log line `--revision`, which must equal SDK bundle `snapshot.revision` through the knowledge snapshot | `tested_revision` (host repository only) |
| subject | snapshot id | log line `--snapshot-id`, which must equal SDK bundle `snapshot.snapshot_id` | — |

The records carry these sources: `execution.sources` (`acquisition/subject.py` `EXECUTION_SOURCES`) and `subject.sources`.

Reading the receipt for org-ci runs is not implemented here. In those runs the subject repository is the host, and the existing merge-commit rule binds the knowledge. Whether the receipt's `tested_revision` should replace that rule is listed as a finding below.

## Design

### Subject (D-A)

`src/l9_debt_resolver/acquisition/subject.py`:

- `declared_subjects` reads only `Executing SDK command:` lines that name both a well-formed `owner/name` repository and a full 40-hex revision. Workflow script lines such as `--repository "${REPOSITORY}"` are not declarations.
- `correlation_target` moves off the host only through the explicit `subject` record that acquisition wrote. The record must equal what the log declares (`subject_provenance_conflict` otherwise), and it must name a repository other than the host. Otherwise the target is the host.
  - A same-repository record keeps the host binding, so the pull-request merge-commit rule (`cli.MergeCommitBoundSDKKnowledge`) is unaffected.

Named refusals (`SubjectBindingError`, a `SnapshotMismatchError` subclass carrying `reason`):

| Reason | When |
|---|---|
| `subject_evidence_missing` | the knowledge names another repository and the evidence has no explicit subject binding for it (raised by `DocumentSDKKnowledgeProvider.open_repository_snapshot`) |
| `subject_knowledge_mismatch` | a subject is declared and the knowledge's repository, revision or snapshot id is not it |
| `subject_ambiguous` | the log declares more than one subject |
| `subject_provenance_conflict` | the subject recorded at acquisition disagrees with the log |

Acquisition records host and subject separately:

- The execution identity stays the evidence bundle's `repository` and `revision`. It is also written as `evidence.artifact_provenance.execution`: `{repository, run_id, run_attempt, job_id, workflow_path, workflow_revision, sources}`.
- The declared subject goes into `evidence.artifact_provenance.subject`: `{binding: "explicit", source, repository, revision, snapshot_id, sources}`. `l9.ci-run-evidence/v1` types `artifact_provenance` as an open `object`.

Correlation records the binding as a limitation with every identifier hashed, as the merge-commit binding already does, so the feedback event carries no raw repository names or commits.

### Attempt (D-B)

- `parse_run` reads `run_attempt` and refuses a malformed one.
- `identify_failed_run(run_attempt=n)` reads `/actions/runs/{id}/attempts/{n}` when `n` is not the latest. It refuses an attempt that does not exist yet.
- `retrieve_failed_jobs(run_attempt=n)` lists `/actions/runs/{id}/attempts/{n}/jobs`. That endpoint was confirmed over REST on run 47301120016: six jobs, each with `run_attempt: 1`.
- A job of another attempt on that listing, failed or not, is refused rather than filtered.
- `FailedLogAcquisitionService` always pins an attempt:
  - the requested one, or else the one the run reports;
  - it refuses a run that reports none;
  - it rechecks every job's attempt.
- The attempt joins the acquisition, evidence and retrieval identities, so attempts get distinct ids. It is recorded in `evidence.artifact_provenance.run_attempt`.
- `acquire-github-run --run-attempt N` is new.
- `build-feedback-event --attempt-number` now defaults to the attempt the evidence records.
  - A disagreeing value is refused.
  - Evidence acquired before this change records no attempt; only then are the flag, or 1, used.
- `filter=latest` is no longer requested anywhere. A direct provider call without an attempt lists `filter=all` and is refused when its jobs span more than one attempt.

### Schemas

No schema file changed. `evidence-bundle.schema.json` and `failed-run-reference.schema.json` needed no change. No consumer was found in l9-ci-debt-intelligence at `31a8da77`: a grep for `artifact_provenance|evidence-bundle|acquisition-report|failed-run-reference|ci-run-evidence` over `*.py`, `*.json`, `*.yaml` and `*.yml` returned nothing.

## Disposition of the other paths #90 exposed

| Path | Disposition | Owner | Evidence |
|---|---|---|---|
| (a) No feedback trigger for Core's central nightly | **Finding, not fixed here.** Nothing calls `resolver-feedback.yml` for a failed nightly-sink run: Core has no `workflow_run` listener and no call to it. Fixing it needs a workflow, either Core's or a resolver listener. Workflows are outside this lane, and `resolver-feedback.yml` is held by a registry claim | l9-ci-core owner (`nightly-sink.yml`) together with the resolver feedback-workflow lane | `GET repos/Quantum-L9/l9-ci-core/contents/.github/workflows` at main `2ec62578`: 28 workflows, none naming `resolver-feedback` or `workflow_run` (RES-ACQ-WITNESS command 13) |
| (b) Artifact discovery for nightly bundles | **Finding, not fixed here.** The nightly bundle is `l9-semgrep-<matrix_id>-<run_id>-<run_attempt>` with `matrix_id = nightly-<slug>` (`nightly-sink.yml:84,213` at `2ec62578`), member `l9/<matrix_id>/finding-bundle.json`, uploaded by the failed run itself. The only locator, in `resolver-feedback.yml:169-245`, knows `l9-analysis.yml` and `l9-semgrep-pr-semgrep-*` only. This lane's subject binding is what makes such a bundle correlatable once it is located | resolver feedback-workflow lane (D-E) | run 47301120016 artifact 15824114727 `l9-semgrep-nightly-quantum-l9-cognitive-engine-graphs-47301120016-1` |
| (c) Correlation through the PR-only SDK lookup (D-E) | **Finding, not fixed here.** The lookup keys on the run's `head_sha` in the run's own repository and filters to `l9-analysis.yml`. For a central run it reports `no_analysis_run` although the run carries the evidence. With this lane, the subject the lookup must target is in `artifact_provenance.subject` | D-E lane (CTO-assigned) | `resolver-feedback.yml:169-186`; RES-ACQ-WITNESS command 12 |
| (d) Receipt-based subject for org-ci runs | **Finding.** For same-repository org-ci runs, the Analyze receipt's `tested_revision` could bind merge-commit analyses without the commit-document rule. Not needed for D-A | resolver owner | Core `docs/analyze-receipt.md` at `2ec62578` |

## Follow-ups outside this lane

- **`.github/workflows/resolver-feedback.yml:30-34, 370`.** The workflow passes `--attempt-number ${{ inputs.attempt-number }}`, default 1. For a re-run attempt acquired with this change, that default now disagrees with the evidence and the event is refused rather than mislabelled. The workflow should stop passing a default, or pass the run's real attempt. Workflows are out of scope for this lane.
- **D-C, D-D and D-E** are separate lanes: classification noise, the mechanism/owner field, and the PR-only SDK lookup.

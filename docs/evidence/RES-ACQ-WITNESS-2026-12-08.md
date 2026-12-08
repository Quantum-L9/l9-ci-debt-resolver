# RES-ACQ-WITNESS — resolver failed-run acquisition on one real failed run

Outcome: the resolver at `77552d38` acquires run `47301120016` correctly at the
run and job level, and gets the same log bytes as a direct REST download. It
then gets three things wrong on this run:

- It binds the evidence to the workflow repository's commit (Core `e59d14cb`)
  instead of the scanned repository's commit (CEG `7e7911e7`), so the run's own
  `l9.finding-bundle/v1` cannot be correlated with it.
- It labels all four failed jobs `compilation` at confidence 0.45, because of
  log noise (`if-no-files-found: error` followed by a timestamp). The real
  failure is a code-scanning ratchet, and no rule recognises it.
- It has no field for the cause or its owner.

No acceptance case moves to PASS. E01, E02 and E09 are BLOCKED for this run;
E10 and V01–V05 stay IMPLEMENTED_NOT_RUN.

Lane: RES-ACQ-WITNESS (campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE rev 4).
This is evidence only: no product code changed. Nothing was published to the
feedback ingress, and no production store was touched.

Authority: coding-agent mode ACTIVE. Projection `l9.projection/coding-agent-execution@1`
is ADMITTED_AND_CURRENT, bundle `@acbd296b0714`, authority checkout
`Quantum-L9/.github@0203266d`. Applied invariants: L9-EVIDENCE-001 (this
receipt attests only to what it observed), L9-ASSURANCE-001 (implemented is not
verified) and L9-UNKNOWN-001 (missing evidence stays UNKNOWN). D23 still
applies: every status below needs a repeat by a different agent before it
counts.

## Identity (REST, 2026-12-08)

| Item | Value | Source |
|---|---|---|
| Repository of the run | `Quantum-L9/l9-ci-core` (the run is in Core, as the brief assumed) | `GET repos/Quantum-L9/l9-ci-core/actions/runs/47301120016` → `repository.full_name` |
| Run id | `47301120016`, "Nightly findings sink (Core)", `.github/workflows/nightly-sink.yml`, event `schedule`, run_number 18, conclusion `failure` | same |
| run_attempt | `1`, the only attempt. `GET …/runs/47301120016/attempts/1` → `{"id":47301120016,"run_attempt":1,"head_sha":"e59d14cb…","conclusion":"failure"}`. `GET …/attempts/2` → HTTP 404 | attempts API |
| head_sha (run) | `e59d14cb153bb84a08267ff907baf1a95772092d`: Core's own revision, branch `main` | run document |
| Job id | `144932703045` "Nightly Quantum-L9/Cognitive.Engine.Graphs", `run_attempt: 1`, `head_sha: e59d14cb…`, conclusion `failure`. The failed step is 53, "Update the nightly findings issue and apply the ratchet" | `GET …/actions/jobs/144932703045` |
| Subject repository and revision | `Quantum-L9/Cognitive.Engine.Graphs` at `7e7911e76e139d6c35d4d5e15c6190502327a753`. This comes from the bundle's `snapshot.revision`, and from the job log line 622 `--repository Quantum-L9/Cognitive.Engine.Graphs --revision 7e7911e7…` | artifact `15824114727`, job log |
| Finding bundle | artifact `15824114727` `l9-semgrep-nightly-quantum-l9-cognitive-engine-graphs-47301120016-1`, `expired: false`, expires `2026-12-18T08:51:58Z`, `workflow_run.head_sha: e59d14cb…`; zip sha256 `049a4f2b…5267`; member `l9/nightly-quantum-l9-cognitive-engine-graphs/finding-bundle.json` sha256 `c5b05a1c…85f7` | `GET …/runs/47301120016/artifacts`, `…/artifacts/15824114727/zip` |
| SDK pin of the producing run | `7de738e9d33193f2ca72bbd6f8de4d1b92f5011c` (job log lines 212, 266, 330, 354 `sdk-revision:`) | job log |
| Job log | 3442 lines, raw sha256 `078b6dad5132d8b33511a4670e1a72b05e95f7a170fc1aa73204d3b4e290c973`. The resolver's `log_sha256` for this job is the same value | `GET …/actions/jobs/144932703045/logs` |

The other failed jobs of the same attempt are `144932703011` (Core), `144932703055` (SDK) and `144932703067` (Cursor-Governance). `144932623207` (plan) and `144932703046` (EIE) succeeded (`GET …/runs/47301120016/jobs?filter=all`, total 6).

Failure, quoted from the job log:

- Line 3432 (abridged): `"categories": {… "codeql-actions": {"previous": 11, "rose": true, …}, … "python": {"open": [1113 … 1201], "previous": 36, "rose": true}}, "new": [1197, 1198, 1199, 1200, 1201], "ratchet": "fail"`.
- Line 3433: `##[error]ratchet failed: a tool's open count rose, or the dependency audit is incomplete, and the central finding-waiver ledger does not cover it (issue #642)`.
- Line 3434: `##[error]Process completed with exit code 1.`

## Commands and exit codes

Scratch only: `<scratch>/rest`, `<scratch>/witness` (resolver `git archive 77552d38`, editable install into a scratch venv, Python 3.12) and `<scratch>/sdkschemas` (`git archive 7de738e9 l9_ci/schemas/v1`).

| # | Command (abridged) | Exit |
|---|---|---|
| 1 | `gh api repos/Quantum-L9/l9-ci-core/actions/runs/47301120016` | 0 |
| 2 | `gh api …/runs/47301120016/jobs?filter=all&per_page=100` | 0 |
| 3 | `gh api …/runs/47301120016/attempts/1`, then `…/attempts/2` | 0, then 1 (HTTP 404) |
| 4 | `gh api …/actions/jobs/144932703045`, then `…/jobs/144932703045/logs` | 0, 0 |
| 5 | `gh api …/runs/47301120016/artifacts`, then `…/artifacts/{15824114727,15824426641}/zip` | 0, 0 |
| 6 | `GITHUB_TOKEN=<sentinel> l9-debt-resolver acquire-github-run --repository Quantum-L9/l9-ci-core --run-id 47301120016 --emit-bundles <scratch>/bundles` (REST GET only) | 0: `terminal_state: evidence_ready`, 4 failed jobs, 4 bundles |
| 7 | `l9-debt-resolver build-sdk-knowledge <CEG finding-bundle.json> --repository Quantum-L9/Cognitive.Engine.Graphs` | 0: revision `7e7911e7…`, 40 findings, 19 entities |
| 8 | `l9-debt-resolver correlate-classify --evidence-bundle <CEG evidence bundle> --SDK-knowledge <step 7 output>` | 1: `SnapshotMismatchError: SDK snapshot does not match repository revision` |
| 9 | `python -I classify.py <each of the 4 evidence bundles>` (`ResolverCorrelationRuntime` with `AbsentSDKKnowledge("revision_unbound")`) | 0 |
| 10 | `l9-debt-resolver build-feedback-event --evidence-bundle <CEG bundle> --no-sdk-evidence no_analysis_run --repository Quantum-L9/l9-ci-core --run-id 47301120016 --branch main --attempt-number 1 --output <scratch>/event-ceg.json`, with a throwaway local pseudonym key. Not published | 0 |
| 11 | `python -I val.py <sdkschemas@7de738e9> <CEG finding-bundle.json>` (jsonschema Draft 2020-12, `$ref` registry from the pinned schema directory) | 0: `errors 0` |
| 12 | `gh api "repos/Quantum-L9/l9-ci-core/actions/runs?head_sha=e59d14cb…&per_page=100"` | 0: 20 runs, none with `path == .github/workflows/l9-analysis.yml` |
| 13 | `gh api repos/Quantum-L9/l9-ci-core/contents/.github/workflows` and a grep of each file for `resolver-feedback` or `workflow_run` | 0: no match in 28 workflows |

Transport note: on this surface, REST GET against l9-ci-core and l9-ci-sdk returned HTTP 403 until both were attached with `add_repo(access: push)`. The anonymous lane serves git reads only. Both were used for GET only: nothing was branched, pushed or written in either repository.

## 1. Acquisition: entry point and identifiers

Entry point: `l9-debt-resolver acquire-github-run` (`src/l9_debt_resolver/cli.py:355-387`, `cli.py:517-536`, `cli.py:775-795`), which calls `FailedLogAcquisitionService.acquire_with_bundles` (`src/l9_debt_resolver/acquisition/service.py:100-224`).

In CI, `.github/workflows/resolver-feedback.yml:74-97` invokes it. That is a `workflow_call` that a `workflow_run` listener has to call from inside the failed repository (`resolver-feedback.yml:1-6`).

| Identifier | Keyed on? | Where |
|---|---|---|
| subject repository | **No.** `--repository` is the repository that owns the run, here Core. The scanned repository (CEG) appears only in the job name | `cli.py:356-360`, `service.py:122-129` |
| run id | Yes: path parameter, `acquisition_id`, `evidence_id`, `retrieval_id` | `providers/github/provider.py:88-91`, `service.py:198-205`, `provider.py:177-188`, `provider.py:220-231` |
| job id | Yes: one evidence and one bundle per failed job | `provider.py:150-155`, `provider.py:220-235` |
| run_attempt | **No.** `parse_run` does not read `run_attempt`. Jobs are listed with `filter=latest`. No identity material contains the attempt | `providers/github/parser.py:24-57`, `provider.py:109-115` (line 112), `provider.py:220-226` |
| head_sha | Read and required, then written as the bundle `revision` | `parser.py:31-36`, `service.py:191-195`, `acquisition/evidence_bundle.py:104-111` |
| workflow | `workflow_id` is parsed but not emitted. The report has no workflow or head field | `parser.py:45-54`, `acquisition/models.py:146-167` |

What follows for this run:

- **Attempt.** There is one attempt, so nothing is confused here. In general, though, the resolver cannot pin an attempt. A later acquisition of a re-run run id returns the latest attempt's jobs (`filter=latest`), with identities that do not record which attempt they came from.
- **Attempt number in the event.** `attempt_number` in the feedback event comes from the caller (`cli.py:449-453` default 1; `resolver-feedback.yml:30-34` default 1). It is never derived from the run.
- **Revision.** The head SHA is pinned, but it is the wrong commit for this class of run. The bundle says `repository: Quantum-L9/l9-ci-core`, `revision: e59d14cb…` (scratch bundle `evidence_927e9577…`). The code that failed is CEG `7e7911e7`.

## 2. Bundle correlation (`l9.finding-bundle/v1`)

**SDK field names**, verified at the run's pinned SDK, `Quantum-L9/l9-ci-sdk@7de738e9d33193f2ca72bbd6f8de4d1b92f5011c`:

- `l9_ci/schemas/v1/finding-bundle.schema.json`:
  - top-level `schema` (const `l9.finding-bundle/v1`, line 23), `snapshot` (line 38), `findings` (line 93, items `finding.schema.json`);
  - `snapshot` requires `snapshot_id` and `repository_root`; `revision` is optional (lines 38-58).
- `finding.schema.json`:
  - requires `finding_id`, `category`, `locations`, `fingerprint`, among others;
  - `canonical_rule_id` is optional (line 73).
- `source-location.schema.json`: requires `normalized_path`; `start_line` is optional.

The adapter reads exactly these names: `src/l9_debt_resolver/sdk/finding_bundle_adapter.py:61` (contract), `:132-145` (`schema`, `snapshot.revision`, `snapshot.snapshot_id`), `:109` (`normalized_path`), `:319-341` (`finding_id`, `canonical_rule_id`, `category`, `confidence`, `fingerprint`, `provider_id`).

The adapter is stricter than the SDK schema: it refuses a bundle without `snapshot.revision` (`finding_bundle_adapter.py:142-144`), but the SDK schema allows one.

The real artifact validates against the pinned SDK schema with 0 errors (command 11). `build-sdk-knowledge` accepts it (command 7: 40 findings; 38 are `L9-PYTHON-BROAD-EXCEPT`).

**Locating the bundle: no.** The only locator is the workflow step at `resolver-feedback.yml:99-320`. For this run it fails in three independent ways:

1. **No trigger.** Core has no listener (command 13), so `resolver-feedback.yml` would never run for this failure.
2. **Wrong run and artifact name.** The lookup lists `actions/runs?head_sha=<run head>` in the failed run's repository, filtered to `path == .github/workflows/l9-analysis.yml` (`resolver-feedback.yml:169-184`). It then expects the artifact `l9-semgrep-pr-semgrep-<run_id>-<attempt>` and the member `l9/pr-semgrep/finding-bundle.json` (`resolver-feedback.yml:195`, `:245`). Core at `e59d14cb` has no `l9-analysis.yml` run (command 12), so the reason would be `no_analysis_run` (`resolver-feedback.yml:186`). The real bundle is in the failed run itself, under `l9-semgrep-nightly-<slug>-<run_id>-<attempt>` and member `l9/nightly-<slug>/finding-bundle.json`.
3. **Revision binding refuses it.** Even if the bundle were handed over, `DocumentSDKKnowledgeProvider.open_repository_snapshot` requires the repository and revision to match the evidence bundle (`src/l9_debt_resolver/sdk/document_adapter.py:51-63`, called from `correlation/service.py:33-36`). The evidence bundle says Core `e59d14cb` and the knowledge says CEG `7e7911e7`, so the call fails with `SnapshotMismatchError` (command 8). The merge-commit binding (`cli.py:153-211`) does not apply: a different repository is not a merge parent.

So findings are never bound to the same run, attempt and SHA. For a central nightly run, the resolver has no notion of "the subject commit this job scanned".

## 3. Classification for this run

Path: `ResolverCorrelationRuntime.execute` → `RootCauseClassifier.classify` (`src/l9_debt_resolver/classification/engine.py:27-132`). Signals are regexes over the whole redacted log (`engine.py:141-150`, rules in `classification/rules.py:15-172`), plus the failed-step name (`engine.py:151-161`, `rules.py:173-201`).

Observed with the SDK knowledge absent, which is the only path open (command 9):

| Job | Category | Confidence | Eligibility |
|---|---|---|---|
| `144932703045` CEG | `compilation` | 0.45 | `unsupported` |
| `144932703011` Core | `compilation` | 0.45 | `unsupported` |
| `144932703055` SDK | `compilation` | 0.45 | `unsupported` |
| `144932703067` Cursor-Governance | `compilation` | 0.45 | `unsupported` |

For the CEG job, the matched signals were:

- `compiler_error` (compilation, 0.45), at log lines 1102 and 3294. Both lines are `if-no-files-found: error`, followed on the next line by a timestamp starting `2026-12-04T…`. The pattern `\berror\s+[A-Z]?\d{3,5}\b` (`rules.py:53-63`) lets `\s` span the newline and matches the year `2026`. This is upload-artifact step input echo: noise, not a compiler.
- `ruff_failure` (lint_failure, 0.45), with 30 matches. The first is at line 324, an SDK capability-inventory JSON line. The case-insensitive `\b[A-Z]{1,4}\d{3,4}\b.+` (`rules.py:82-90`) matches `sha256`.

The two signals tie at 0.45. The tie is broken alphabetically (`engine.py:48-56`), so `compilation` wins. The conflict rule fires only when the runner-up reaches ≥ 0.70 (`engine.py:57-64`), so the tie is not reported as a conflict.

Yes, log noise drives the misclassification. The actual failure marker, `##[error]ratchet failed …` (line 3433), matches no rule. The failed step name "Update the nightly findings issue and apply the ratchet" matches no `COMMAND_RULES` entry. The log also carries advisory `##[error]` noise that did not match a rule here: Biome "File content differs from formatting output" (lines 1574-1581) and gitleaks "secret is in the tree" (lines 1958-1964).

The bucket `low` and eligibility `unsupported` (`engine.py:83-84`) stop any repair, so the error stays harmless only by accident of the score. The category emitted to Intelligence is wrong: the event says `"category": "compilation"` (command 10).

The category enum has no code-scanning or ratchet class (`schemas/resolver/classification-trace.schema.json:36-48`).

## 4. Causal mechanism and owner

Evidence, from the log and artifacts:

- The run failed on the Core nightly ratchet for CEG (issue #642): `python` open went 36→40 (new alerts 1198-1201) and `codeql-actions` went 11→12 (new alert 1197) (log line 3432).
- The `python` rise matches `L9-PYTHON-BROAD-EXCEPT`. The CEG bundle in this run holds 38 such findings at `7e7911e7`. T-PROBE recorded 34 at the two previous nightlies (`evidence/T-PROBE-RECEIPT-2026-12-04.md`, Deliverable 2). I did not re-download those two artifacts, so the 34→38 diff is cited, not re-observed here.
- `codeql-actions` is an independent co-cause. Its alert content was not read: UNKNOWN.

The fixing owner is the CEG maintainers (code), under a ratchet owned by l9-ci-core (`nightly-sink.yml`, issue #642).

The resolver has **no field** for mechanism or owner:

- The classification trace carries `category`, `confidence`, `matched_signals` and `failed_command` (`schemas/resolver/classification-trace.schema.json`).
- The feedback event's `failure` object is `fingerprint`, `category`, `confidence_bucket`, `repeated`, `attempt_number`, `observed_fingerprint_changed`, with `additionalProperties: false` (`schemas/resolver/intelligence-feedback-event.schema.json:90-92`).

For this run it would hold `compilation`, `low`, fingerprint `failure_b05d9e67…`, `attempt_number 1`, and a pseudonym of `Quantum-L9/l9-ci-core` rather than CEG.

## 5. Feedback path

The path is `build-feedback-event` → `publish-feedback`, which goes `FeedbackDeliveryService.submit` → `FeedbackOutbox.enqueue` (state `pending`) → HTTPS transport:

- `cli.py:706-767`, `cli.py:635-655`
- `src/l9_debt_resolver/feedback/delivery.py:52-63`
- `src/l9_debt_resolver/feedback/outbox.py:28-42`

The workflow builds and publishes one event per evidence bundle, which was RES-FEEDBACK #85 (`resolver-feedback.yml:361-402`). The workflow pins `RESOLVER_REF` `0e392ae5` (`resolver-feedback.yml:50`), not `77552d38`. That is consistent with the lane's follow-up rule, and not a defect found here.

The event is marked observation-only:

- `observed_failure_outcome` sets `terminal_state: new_failure` and adds the limitation "no resolution was attempted: this event reports an observed and classified failure only, so remediation, rerun and validation fields carry no outcome" (`src/l9_debt_resolver/feedback/observation.py:38-44`, `:46-77`).
- `build-feedback-event` passes `remediation_class=None`, `validation_result="not_run"`, `validation_result_id=None`, `graph_delta_accepted=None` (`cli.py:737-749`).

The local event (command 10) confirms all of this: `event_type: new_failure`, `resolution.remediation_class: null`, `validation.result: not_run`.

Repair would be distinguished by a non-`new_failure` terminal state. This run never reaches one, because eligibility is `unsupported`.

For this run, no feedback would be sent at all: Core has no listener (command 13). Whether any run in this window reached the ingress is UNKNOWN: Intelligence was not read.

## 6. Gap table

| Case | Status for this run | Exact missing evidence |
|---|---|---|
| E01 | BLOCKED | The adapter half reproduces locally (commands 7 and 11: the public SDK schema at `7de738e9` validates the bundle; the adapter reads only public field names). The bundle cannot enter feedback for a Core-hosted nightly run: there is no listener (command 13), the lookup expects `l9-analysis.yml` and `l9-semgrep-pr-semgrep-*` (`resolver-feedback.yml:175,195,245`), and the revision binding refuses it (command 8). Needed: an acquisition that names the subject repository and commit, plus a listener for the sink. Owner: RES-FEEDBACK / Resolver owner |
| E02 | BLOCKED | Binding of the producer, commit and check fails. The evidence names Core `e59d14cb`; the producer bundle names CEG `7e7911e7` (`document_adapter.py:57-63`). Needed: subject-revision keyed correlation |
| E09 | BLOCKED | A bundle with ≥1 finding now exists for a real failed run: artifact `15824114727`, 40 findings, retained until 2026-12-18. It cannot reach the knowledge document through the workflow, for the reasons under E01. Local `build-sdk-knowledge` only proves the projection, not E09 |
| E10 | IMPLEMENTED_NOT_RUN | Reproduced locally only: the event carries `no SDK evidence: no_analysis_run` (command 10), and no workflow run did this. For this run the absence would also be **misleading**, because SDK evidence exists but the lookup cannot see it. Needed: a real listener run, and an absence reason that separates "none exists" from "not located" |
| V01 | IMPLEMENTED_NOT_RUN | No repair was attempted (eligibility `unsupported`). There is only fixture-level evidence (#87 `75f656c0`, an ancestor of `77552d38`). Needed: a real failure-to-repair witness |
| V02 | IMPLEMENTED_NOT_RUN | Same as V01. Validation was not reached on this run |
| V03 | IMPLEMENTED_NOT_RUN | Same. Also, the original failure here is a ratchet over a central nightly, and no `original_failure` step exists that could be replayed inside CEG |
| V04 | IMPLEMENTED_NOT_RUN | The class `L9-PYTHON-BROAD-EXCEPT` has no resolver category (`classification-trace.schema.json:36-48`), so this repair would be unsupported. The case is not exercised on a real source |
| V05 | IMPLEMENTED_NOT_RUN | Same as V01: no observed pre-patch failure or post-patch pass on a real run |

## Defects found (routed to the CTO; nothing fixed in this lane)

- **D-A, wrong subject.** Acquisition keys the repository and revision on the run's host repository, not on the scanned repository. Central (Core) runs therefore can never correlate with their SDK bundles (`service.py:191-195`, `document_adapter.py:57-63`).
- **D-B, no attempt pinning.** `run_attempt` is ignored, and `filter=latest` silently picks the newest attempt (`parser.py:24-57`, `provider.py:112`). The event's `attempt_number` is caller-supplied (`cli.py:449-453`).
- **D-C, noise-driven classification.** `compiler_error` spans newlines and matches `error\n2026…`. `ruff_failure` matches `sha256` (`rules.py:53-63`, `rules.py:82-90`). A 0.45/0.45 tie is resolved alphabetically and not flagged (`engine.py:48-64`). All four jobs of this run are labelled `compilation`.
- **D-D, no ratchet class, mechanism or owner field.** See the category enum and `failure` `additionalProperties: false`, cited above.
- **D-E, lookup is PR-only.** The SDK lookup knows only `l9-analysis.yml` and `l9-semgrep-pr-semgrep-*`, so a nightly-sink bundle is reported as `no_analysis_run`.

## Residuals

- Live REST evidence for `codeql-actions` alert 1197, and for CEG alerts 1198-1201: not read, UNKNOWN. CEG REST was not attached in this session.
- Intelligence ingress state for this run: not read, UNKNOWN.
- D23: a different agent must repeat commands 1-13 before any status above counts.

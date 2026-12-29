# RES-RECEIPT-CLASSIFY — classification reads Core's Analyze receipt; one missing-credential rule (2026-12-29)

Repository: Quantum-L9/l9-ci-debt-resolver. Decision record: `docs/architecture/ADRs/ADR-RESOLVER-032-core-receipt-classifies.md`. No resolver contract changes version.

## Why

The operator's instructions, verbatim:

> build receipt-based classification in the resolver, along with the single missing-credential rule

> the event loader silently drops a different optional field (the evaluated repository's pseudonym). It can't be reached today because nothing emits that field through this path, it should be fixed before something does. include it in the classifier work!

Evidence: the first record-only harvest of failed pull-request runs (2026-12-29, one private repository, 4 runs).

| Runs | What failed | Category before |
|---|---|---|
| 3 | a bot-triggered job with no private-read credential or token. Failed steps: "Require the private-read credential", "Decide whether the proof can run (GH_TOKEN present, else fail …)" | `unsupported`, low |
| 1 | Core's check `Analyze (central Core)`, at step "Enforce repository verification" | `dependency`, low (not verified) |

Cause, in the code: `classification/rules.py` matched about a dozen fixed log phrases at weight 0.45, and `classification/engine.py` answered `unsupported` when none matched. Core's check already writes a structured record of each job, `l9.core-analyze-receipt/v4`, and classification did not read it.

Correction to the brief this work started from: acquisition did **not** download the receipt before this change (only `ownership/core_receipt.py` read one, from a file a caller supplies), and the producer writes **v4**, not v3, at l9-ci-core `c7be32c3ffd8e4441dc1181ca1d8a05e21a40391`. Acquisition now downloads it.

## The receipt fields read

From the producer (`tools/analyze_receipt.py`, `.l9/core-analyze-receipt.schema.json`, `run-repository-verification/run.py`). The receipt names **no failed command**.

| Field | Producer's values | Kept as |
|---|---|---|
| `schema`, `repository`, `run_id`, `run_attempt` | identity | checked, then dropped (`schema` kept) |
| `verdict.job_status` | `success`, `failure`, `cancelled` | the value, else `unknown` |
| `verdict.failure_kind` | `none`, `contract`, `command`, `infrastructure` | the value, else `unknown` |
| `verdict.repository_verification` | `pass`, `not_applicable`, `fail` | the value, else `unknown` |
| `verdict.omission_gate` | `fails`, `reported`, null | the value |
| `phases[].phase` | `setup`, `validate`, `check`, `test`, `test-fast` | the value, else `other` |
| `phases[].status` | `pass`, `fail`, `not_run`, `unknown` | the value |
| `phases[].counts.failed`, `.errored` | integers from the phase's pytest sessions | boolean `tests_failed` |
| `phases[].counts.reason` | free text | boolean `stopped_at_ceiling`: it begins "the phase ran and was stopped at its ceiling" |
| `selected_suite.action` | `nightly` when the test phase is left to the nightly | boolean `test_phase_deferred` |

## Privacy reduction

`acquisition/core_receipt.py` `reduce_core_receipt` keeps the closed-vocabulary values above, the receipt's sha256, and nothing else: no reason text, test identity, revision, path or command. `parse_core_receipt_facts` accepts a recorded block only in exactly that shape; a block with any other key or value is ignored whole. Every limitation the receipt can add to a trace is a fixed sentence, so nothing from a private repository reaches the feedback event by this path.

## How the facts travel

1. `providers/github/provider.py` `retrieve_core_receipts` lists the run's artifacts and downloads the one named `l9-core-analyze-receipt-<run_id>-<run_attempt>-<matrix_id>`, member `l9-core-analyze-receipt.json`. More than one match, an expired artifact, a failed request or an unreadable archive gives nothing.
2. `acquisition/service.py` binds it only when the binding is forced: the attempt has exactly one failed job, there is exactly one receipt, it is valid for this repository, run and attempt, and it records its own job as failed. The receipt carries no REST job id, so nothing weaker can name the job.
3. The reduced block is recorded as `evidence.artifact_provenance.core_receipt`. `artifact_provenance` is an open object of `l9.ci-run-evidence/v1`, where `subject` and `execution` already live. `l9.evidence-bundle/v1` and `l9.acquisition-report/v1` are unchanged.
4. `classification/core_receipt.py` `receipt_signals` reads the block from the bundle.

## The mapping

Source `core_receipt`, weight 0.70. The receipt must record its own job as failed. First match:

| Receipt fact | Category |
|---|---|
| `omission_gate: fails` | none. A Core selection defect: ADR-RESOLVER-029 attributes it |
| `failure_kind: infrastructure` | `infrastructure` |
| `failure_kind: contract` | `configuration` |
| one phase `fail`, `tests_failed` | `test_failure`, whatever the phase |
| one phase `fail`: `test`, `test-fast` | `test_failure` |
| one phase `fail`: `setup` | `dependency` |
| one phase `fail`: `check` | `lint_failure` and `type_failure`, 0.35 each |
| one phase `fail`: `validate` | `configuration` |
| no phase failed and verification did not fail | none, with a limitation: the job failed outside its phases |
| anything else | none, with a limitation |

- `check`: the receipt names no tool, so both candidates are kept. A failed-log signature (`ruff_failure`, `mypy_failure`, …) or the step-name hint decides. With none, the existing tie rule answers `unsupported` and names both.
- `validate`: the phase runs the repository's own contract and manifest validators, and the receipt names no command. `configuration` ("the repository or CI configuration was rejected") is the closest existing category. When the phase's pytest sessions recorded a failure it is `test_failure` instead.
- A phase stopped at its ceiling and a test phase left to the nightly add a limitation and no category. Core does not fail a job for either.

## Precedence

- The receipt decides the candidate categories. Other signals add to a candidate's score. None of them can outvote the receipt.
- A failed-log signal for another category is recorded as the limitation `failed-log signals disagree with the Core receipt: <categories>; the receipt decides`, and stays in the trace.
- Explicit sources are now `failed_log`, `core_receipt` and `failed_step`. A category resting on none of them is still `unsupported`.
- Eligibility-neutral: see below.
- `core_receipt` signals are no part of the failure fingerprint. One failure seen with a receipt (pull request) and without (nightly sink, which uploads none) keeps one fingerprint when the category agrees.
- Bucket thresholds, `ADR-RESOLVER-012` and every existing rule are unchanged.

## Eligibility is never raised

The operator asked for classification, not for widening what may be remediated. `classification/engine.py` classifies each bundle a second time without the receipt and without the credential rule, and caps remediation eligibility at that result (`unsupported` < `approval_required` < `automatic`). Category and confidence are not capped, so the two are separated only at this point: confidence still comes from the full score, eligibility from the lower of the two. A receipt plus a pytest signature scores 0.99 (`very_high`) and stays `approval_required`, as the log alone had it. When the cap applies, the fixed limitation `remediation eligibility is not raised by the Core receipt or the credential rule; it is what the failed log alone supports` is recorded. A disagreeing receipt can lower eligibility; nothing raises it.

## Limitation strings are closed

Every limitation this change adds is a fixed sentence (`classification/core_receipt.py` `LIMITATION_*`, `engine.py` `ELIGIBILITY_NOT_RAISED`). One has a variable part: `failed-log signals disagree with the Core receipt: <names>; the receipt decides`, where the names are category names from the closed category vocabulary. No repository text, step name, path, command or log fragment is interpolated. Test: `test_every_new_limitation_is_a_fixed_closed_string`.

## The missing-credential rule

One rule, `rules.CREDENTIAL_PRECONDITION`: category `infrastructure`, weight 0.70. It fires only when **no** rule of `RULES` matches the log (the job ran nothing that reported a failure) and one anchor names the gate:

- `failed_step`: the failed step GitHub reports names a credential (`credential`, `token`, `secret`, or a `*_TOKEN`, `*_SECRET`, `*_KEY`, `*_PAT` name) and a gate word (`require`, `requires`, `required`, `present`, `absent`, `missing`, `available`, `unavailable`).
- `failed_log`: a GitHub Actions error annotation line (`##[error]` or `::error…::`) says a credential is absent (`not set`, `not present`, `not available`, `missing`, `empty`, …, or `missing`/`no`/`without` before the noun).

Not matched (tests in `tests/classification/test_credential_precondition.py`): a failing unit test whose assertion says "token missing", the same text as an error annotation beside pytest output, a gate-named step whose job ran tests that failed, ordinary output outside an annotation, an annotation that names no absence, and step names such as "Test token refresh" or "Require a clean worktree".

## Before and after

Synthetic fixtures (`tests/fixtures/core_analyze_receipt_synthetic/`, accepted by the producer's own `analyze_receipt.py validate` at `c7be32c3`). "Before" is the same bundle without the receipt.

| Case | Before | After |
|---|---|---|
| credential gate step, both harvest step names | `unsupported`, low | `infrastructure`, medium |
| `setup` failed, log names a missing module | `dependency`, low | `dependency`, very_high |
| `setup` failed, log names nothing | `unsupported`, low | `dependency`, medium |
| `test` failed, pytest output | `test_failure`, medium | `test_failure`, very_high |
| `test` failed, log names nothing | `unsupported`, low | `test_failure`, medium |
| `check` failed, ruff output | `lint_failure`, low | `lint_failure`, medium |
| `check` failed, mypy output | `type_failure`, low | `type_failure`, medium |
| `check` failed, log names nothing | `unsupported`, low | `unsupported`, low (tie, both named) |
| `validate` failed | `unsupported`, low | `configuration`, medium |
| `failure_kind: infrastructure` | `unsupported`, low | `infrastructure`, medium |
| all phases passed, job failed; ceiling stop | `unsupported`, low | `unsupported`, low, with the limitation |

## No change without a receipt or a credential gate

- No receipt artifact, an unusable one, two failed jobs or a provider that offers none: acquisition output is byte-identical (`tests/acquisition/test_core_receipt_binding.py`).
- A bundle without the block classifies to the identical trace (`tests/classification/test_core_receipt.py`).
- The golden event and the workflow byte-identity tests of `tests/contracts/test_observed_stage.py` pass unchanged. No existing fixture changed.
- One more read per acquisition with exactly one failed job: the run's artifact listing. `tests/providers/github/test_attempt_pinning.py`'s fake GitHub gained that route.

## The loader fix

`feedback/loader.py` and the outbox parser rebuilt a `FeedbackEvent` field by field and left `subject_pseudonym` out. Both now use `feedback/models.py` `feedback_event_from_document`, which carries every optional property and refuses one that is not a string. `tests/feedback/test_optional_field_round_trip.py` reads the optional top-level properties from the schema and fails when one is not carried byte for byte through build, write, load, outbox and load.

## The workflow

`resolver-feedback.yml` is unchanged. Its acquire step already runs `acquire-github-run` with a token that reads the failed run's artifacts (`actions: read`, or `L9_ACQUIRE_TOKEN`), for runs of any workflow, in publishing and build-only runs alike. Only a run of Core's check has a receipt. A caller gets the new signal when its `resolver_revision` reaches a revision that contains this change.

## Not claimed

- That the harvest's fourth run was `dependency`. Its receipt was not read here.
- That the two harvest step names stand for every credential gate, or what their logs say. The log lines in the tests are synthetic.
- Any binding for a run with more than one failed job or more than one receipt (Core's own matrix runs).
- That a job-level `continue-on-error` cannot make a receipt's `job_status: failure` belong to a job GitHub reports as passed.
- Receipts of any schema but v4.
- That a consumer has accepted the new limitation sentences. They are free-text limitations like the existing ones.

## Addition 2026-12-29: each receipt goes to the job that wrote it

Supersedes, for a receipt that names its job, step 2 of "How the facts travel", the sentence "More than one match … gives nothing" of step 1, and the third point of "Not claimed". Everything else above stands: the facts kept, the mapping, the precedence and the eligibility cap (ADR-RESOLVER-032) are unchanged.

Core now writes `l9-core-analyze-receipt-job.json` (`l9.core-analyze-receipt-job/v1`) beside the receipt in the same artifact (l9-ci-core `docs/specs/RECEIPT-JOB-IDENTITY-AND-RUNNERS.md`, slice 1). `check_run_id` is the job's REST id, the `job_id` acquisition already holds.

`acquisition/core_receipt.py` `bind_core_receipts` decides:

| Receipt | Bound to |
|---|---|
| Its document is for this repository's run and attempt, carries this receipt's sha256, and names a failed job | that job, and no other |
| Its document names no job, a job that is not among the failed ones, another run, or another receipt; or cannot be read | nothing, not even when the run has one failed job |
| Two receipts name one job | nothing |
| It has no document | the one failed job, only when the run has one failed job and one receipt, as before |
| It does not record its own job as failed | nothing |

- Two failed jobs with two receipts give two bound signals. A failed job without a receipt keeps the evidence it has today.
- The document names the run's repository, so the receipt's own `repository` is not compared: on a nightly or canary leg it is the repository the leg tested. No repository name is recorded, as before.
- The reduced block is byte-identical to the one the same receipt gave before. Nothing new is recorded, and no contract changes.
- `retrieve_core_receipts` downloads every receipt artifact of the attempt, at most 100 (Core's nightly run 52499109446 has 27, 2.3 MB together). When there are several, one that names no job is left out, and one that cannot be read no longer hides the others.
- An acquisition with several failed jobs now also reads the artifact listing, as one with a single failed job already did.

Not claimed: a real run that carries the document. The tests use synthetic receipts; Core's writer was also run locally and its output bound by this code.

Tests: `tests/acquisition/test_core_receipt_binding.py`. No fixture changed.

# Changelog

Release notes for `l9-ci-debt-resolver`. Each release has a dated
`## X.Y.Z - YYYY-MM-DD` section, read by Core's release engine
(`Quantum-L9/l9-ci-core` `tools/l9_release`).

## Unreleased

- Classification recognises seven gates and services that end a job in words of
  their own: Core's code-scanning, secret, dependency and action-pin checks, its
  judge of the pull-request test command, a refused git access and a request
  limit. They are read only where nothing else matched and Core's receipt gives no
  category, so what was recognised
  keeps its category and fingerprint, and remediation eligibility is never
  raised. A trace also names the causes that were not chosen
  (`docs/specs/RES-GATE-RULES.md`, ADR-RESOLVER-033, 2027-01-01).
- Fixed: `resolver-feedback.yml` recognizes a nightly leg when a repository runs
  Core's nightly in its own run. GitHub then puts the calling jobs' names in
  front (`<calling job> / sink / Nightly <owner/name>`), so the run's own
  finding bundle was never looked for and the event said `no_analysis_run`. A
  called leg counts only when it names the run's own repository. The direct
  form is read exactly as before (`docs/specs/RES-SINK-LOOKUP.md`, addition of
  2026-12-31).
- CI installs from `uv.lock`. `make setup`, the phase workflows and
  `resolver-feedback.yml` ran a fresh `pip` resolution, so two runs of one
  commit could test different versions. They now run `uv sync --locked`, which
  fails when the lock is stale. `tests/contracts/test_locked_install.py` holds
  every install step to it.
- Each Core Analyze receipt is bound to the failed job that wrote it. Core
  writes the job's id beside the receipt (`l9.core-analyze-receipt-job/v1`), so
  a run with several failed jobs, and a nightly or canary leg that judges
  another repository, now get their receipt signals. A receipt that names no
  job, or a job that did not fail, adds nothing. A receipt without the id is
  read exactly as before (`docs/specs/RES-RECEIPT-CLASSIFY.md`, addition of
  2026-12-29).
- Classification reads Core's Analyze receipt. When a failed run of Core's
  check has exactly one failed job and one valid `l9.core-analyze-receipt/v4`
  for that run and attempt, `acquire-github-run` downloads it and records its
  closed-vocabulary facts in `evidence.artifact_provenance.core_receipt`. The
  failed phase then decides the category (`test`: `test_failure`, `setup`:
  `dependency`, `validate`: `configuration`, `check`: `lint_failure` or
  `type_failure` by the log's tool signature), at confidence `medium` or
  higher. Remediation eligibility is never raised: it stays what the failed
  log alone supports. One new rule classifies a
  job that stopped at a missing credential or token as `infrastructure`. A run
  without a receipt or a credential gate is classified exactly as before, and
  no contract changes (`docs/specs/RES-RECEIPT-CLASSIFY.md`,
  ADR-RESOLVER-032, 2026-12-29).
- Fixed: an event read back from a file or from the outbox keeps
  `subject_pseudonym`. The loader and the outbox parser left it out. Nothing
  emitted the field through that path.
- A feedback event can say where the failure was seen: the optional
  `observed_stage` (`pull_request`, `merge_group`, `push`, `schedule`,
  `manual`), derived from the failed run's own GitHub event. It is no part of
  the event id. Off by default: `build-feedback-event` states it only with
  `--observed-stage-from-acquisition`, `publish-feedback` and `drain-feedback`
  send it only with `--allow-observed-stage`, and `resolver-feedback.yml` only
  with `include-observed-stage: true` (default `false`). Leave it off for a
  publishing run until the deployed ingress accepts the property. The
  acquisition report gains the run's `run_event`, and the build-only record
  always names the derived `observed_stage`. Existing callers build
  byte-identical events (`docs/specs/RES-OBSERVED-STAGE.md`, 2026-12-29).
- `resolver-feedback.yml` takes `publish` (boolean, default `true`). With
  `publish: false` it builds the events and sends nothing: no drain, no
  publish, no outbox. A reduced record of what was built is kept as the
  artifact `resolver-feedback-built-<slug>-<run id>-<attempt>-<caller run id>-<caller attempt>`.
  The optional secret `L9_ACQUIRE_TOKEN` reads a failed run in another
  repository than the caller. Existing callers are unaffected
  (`docs/specs/RES-BUILD-ONLY.md`, 2026-12-29).
- `make check` passes again with rpds-py 2026.12.2: mypy no longer reads its
  stub, which uses Python 3.12 syntax (#136).

## 0.10.0 - 2026-12-24

Everything merged after 0.9.0. A minor release in the 0.x series: the feedback
path gains re-sending of earlier undelivered events, and `drain-feedback`
changes its exit code. A caller that relied on `drain-feedback` exiting 0 when
a record was not delivered must now read exit 2.

### Added

- A feedback event can name the repository a central run's job evaluated, as
  `subject_pseudonym` (ADR-RESOLVER-024, amendment of 2026-12-23).
  `repository_pseudonym` stays the repository whose run failed (FW-D7). Off by
  default until the deployed consumer reads it.
- `resolver-feedback.yml` sends earlier undelivered events again before this
  run's own. It reads the `resolver-feedback-outbox` artifacts of earlier runs
  in the calling repository and drains them with `drain-feedback`, which gains
  `--absorb`, `--retry-exhausted` and `--stop-when-unavailable`. The job summary
  states how many were sent again, delivered and still undelivered. What is
  still owed is uploaded again, and the job fails while any remains.

### Fixed

- The feedback outbox reaches its artifact. It was kept in a hidden directory,
  which upload-artifact leaves out, so the artifact of a failed run held
  `acquisition.json` only and no undelivered event could be recovered from it.
- The receipt of a feedback event the endpoint refused for good records the
  endpoint's HTTP status in `provider_status`. It was null, so a refused token
  (401) and a refused event (422) read the same.
- `drain-feedback` exits 2 when a record it tried was not delivered, as
  `publish-feedback` does; it exited 0 whatever the receipts said. The receipts
  are still printed, and `resolver-feedback.yml` reads them on exit 2.
- The round-trip witness of `phase-6-pr-repair-delegation.yml` checks out
  `l9-pr-repair` at one reviewed commit (v0.5.0). It took a ref typed into the
  dispatch. A contract test refuses a phase workflow that picks a revision at
  run time.

## 0.9.0 - 2026-12-23

A minor release in the 0.x series: the delegation request contract changes (v1
to v2). Its counterpart is `l9-pr-repair` 0.5.0. The feedback path that runs in
production is unchanged.

### Changed

- **`l9.pr-repair-request/v2` replaces v1** (ADR-RESOLVER-030 Amendment 2). The
  request states `classification.evidence_id_hashes`, the digests an operation
  must cite to be accepted, so a delegate can answer from the request alone.
  The evidence is part of the request id and the idempotency key. v1 is
  withdrawn: nothing deployed builds, stores or answers one. Delegation stays
  `unsupported`.
- The delegation witness reads the path token and the evidence hash from the
  request, and shows that the delegate refuses to sign an operation citing
  evidence the request does not state.

### Fixed

- README, ROADMAP and `docs/repair-authority-v0.1.md` said no delegate
  implements the protocol. `l9-pr-repair` has implemented it since 2026-12-16;
  it is still not deployed.

## 0.8.0 - 2026-12-22

Everything merged after 0.7.0. A minor release in the 0.x series: the
capability document's `schema_version` changes (v1 to v2) and the failure
fingerprint moves to version 2, so a 0.7.0 fingerprint and a 0.8.0 fingerprint
of the same failure differ by design.

### Fixed

- **A delegated proposal is held to the request's `maximum_changed_lines`.**
  The request stated the limit and nothing enforced it:
  `convert_proposal_to_remediation_plan` checked changed files only, and the
  transaction's own bound is the resolver's policy default. Acceptance now
  counts the lines the proposal would change, with the same positional counter
  the transaction uses, and refuses a proposal over the request's limit.
- **The listener template is a valid caller.**
  `docs/templates/resolver-feedback-listener.yml` omitted `resolver_revision`,
  which the reusable workflow requires and validates, so a copied listener
  failed at the call. It now passes it, and names the two secrets instead of
  inheriting every secret. `tests/contracts/test_listener_template.py` holds
  the template to the workflow's own declaration.

### Changed

- **ADR-RESOLVER-030 Amendment 1: stage 3 no longer requires `l9-pr-repair` to
  remove its own loop** (owner decisions FO-22 and D3). Delegation may be
  advertised after a signed round trip witnessed on the deployed path, with
  PR_Repair's own loop shown inert on it and a request contract that carries
  evidence identity. The status is unchanged: `delegation_status` stays
  `unsupported`, and its `reason` names what is still missing.
- **The capability document is `l9.resolver-capabilities/v2`.** It did not
  conform to v1, which fixes `phase` to `RESOLVER-P0` and has no
  `delegation_status`. v2 describes the document as emitted and refuses a
  `delegation_status` that disagrees with the `PR_Repair_delegation` grant. The
  v1 schema is kept unedited. Only `schema_version` changes in the output.

### Added

- **Core tool defects are attributed to Core from Core's own Analyze receipt
  (CI-CONVERGENCE CI-B05, ADR-RESOLVER-029).**
  `l9_debt_resolver.ownership.attribute_core_receipt` reads an
  `l9.core-analyze-receipt/v4` and emits an `l9.owner-attribution/v1` record
  (`category: core_tool_defect`, owner `Quantum-L9/l9-ci-core` at the
  receipt's `core_sha`, subject at the tested revision). It does this only
  when an authoritatively selected, scoped test was not collected and the
  omission gate failed. Anything else is not attributed, and nothing is
  inferred from a job log. It is witnessed by the genuine Cursor-Governance
  run 49619495557 receipt (Core `26eefb36`), with genuine unscoped and
  empty-selection receipts as negatives. This is attribution only: no
  root-cause classification, and nothing becomes blocking.
- **`attribute-core-receipt` CLI entry point** for that attribution: it
  writes the record validated against `owner-attribution.schema.json`, writes
  nothing (and says so) when the receipt supports no attribution, and fails
  closed on an unreadable receipt.
- **`observe-incident` and `accept-proposal` CLI entry points.** Opt-in
  callers of code that had none: `observe-incident` builds an
  `l9.pr-repair-request/v1` and its `l9.incident-observation/v1`
  (ADR-RESOLVER-031), and `accept-proposal` verifies a signed
  `l9.pr-repair-proposal/v1` against the stored request and writes the
  `l9.remediation-plan/v1` it converts to (ADR-RESOLVER-028). Keys come from
  environment variables only. No workflow runs either, nothing is applied to
  a workspace, and `PR_Repair_delegation` stays `false`.
- **Direct tests for the repeated-edit guard** (`retry_guard`): restart,
  racing threads and processes, scope independence, and the pinned limitation
  that an edit differing only in whitespace is a different claim.
- **Classification categories declare a total mapping into the constellation
  failure vocabulary.** `l9_debt_resolver.classification.failure_class`
  declares an `l9.observability.failure-class-mapping.v1` document mapping
  every `l9.ci-failure-classification/v1` category to an l9-observability-core
  `FailureClass` (its ADR-0001). A declaration only; no artifact changes.

### Changed

- **The failure fingerprint survives a rerun (fingerprint version 2,
  ADR-RESOLVER-019 amended).** It hashed the raw job log and snapshot-bound
  finding ids, so every run of one failure was a new failure and
  `repeated_failure` could not be reached. It is now built from the category,
  the normalised command, the matched signals, the entity and contract ids and
  the findings' rule ids. The wire form is unchanged; a version 1 and a
  version 2 fingerprint never compare equal.
- **The feedback event identity names the occurrence (ADR-RESOLVER-024
  amended).** It also hashes the classification's evidence ids (one run, one
  job, one log), so a recurring failure is one fingerprint across several
  events instead of one event delivered once. Event ids for a given input
  differ from 0.7.0.
- **The schema accepts `correlation.canonical_rule_ids`; it is not emitted
  yet.** It is gated by `FeedbackEmissionPolicy` until the consumer confirms
  it.
- **The feedback workflow runs the caller's `resolver_revision`** (CI-MESH,
  docs/specs/CI-MESH-RESOLVER-REVISION.md). The hard-coded `RESOLVER_REF` is
  gone: `resolver-feedback.yml` now takes a required `resolver_revision` input
  (a full 40-hex SHA, the same commit the caller's `uses:` ref names), checks
  it out, and refuses one that does not descend from `RESOLVER_FLOOR`
  (`dfe813bc`, the previous pin). Callers pin the pair through Core's binding
  engine (class `workflow-ref`), so it advances without hand edits. Breaking
  for callers that move their `uses:` ref past this change: they must pass the
  input.
- **The feedback workflow runs the resolver at `dfe813bc`** (RES-REF-ADVANCE-3),
  so Core's nightly feedback and the Intelligence listener get #105 and #113.
- **ADR-RESOLVER-030: `PR_Repair` becomes the bounded proposer** (exit 1 of
  `docs/repair-authority-v0.1.md`), staged. Delegation still reports
  `unsupported` until `PR_Repair` drops its executor after one proven round
  trip.

## 0.7.0 - 2026-12-11

First tagged release. No `vX.Y.Z` tag existed before this one, so this section
covers the repository history from the consolidated resolver build (2026-07-19)
through the version declared in `pyproject.toml`.

### Added

- Consolidated CI debt resolver (RESOLVER-P0..P6): foundation, live and log
  acquisition, repository correlation, bounded remediation, remote resolution,
  intelligence feedback and PR repair delegation, with acceptance gates under
  `.l9/`.
- Feedback carries real SDK evidence for a failed run, or a named absence (#86),
  and publishes one feedback event per evidence bundle (#85).
- Additive `failure.mechanism` and `code_scanning_ratchet` fields, emission off
  by default (#93); `subject_unbound` absence reason, emission off by default
  (#95); the subject-binding resolver binds each located bundle to its own
  subject (#97).

### Fixed

- Transports: unwrapped socket errors are retried (GitHub acquisition #106,
  PR_Repair delegation #107) or classified as retryable delivery failures
  (feedback #105); `Authorization` is dropped on a cross-host redirect (#52).
- Acquisition binds the scanned subject and pins the run attempt (#92) and
  assesses a real GitHub Actions log as complete (#50).
- Feedback looks for the failed run's own nightly finding bundle first (#94),
  runs both validators on both paths (#48), and `failure.mechanism` never undoes
  the repository pseudonym (#98).
- Correlation: an explicit SDK-evidence absence no longer mismatches an explicit
  subject (#96). Classification: log noise and ties no longer pick a category
  (#91).
- Validation: independent fail-before/pass-after repair validation (#87).
  Remediation rolls back on cancellation, not only on `Exception` (#49).
- Feedback workflow runs from an editable checkout (#77).

### Changed

- Coherent lint and type tooling (#5); PR_Repair delegation documented as
  unsupported in v0.1 (#38); dependency updates (ruff).

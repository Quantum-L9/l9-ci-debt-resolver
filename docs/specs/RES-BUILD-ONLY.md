# RES-BUILD-ONLY — the feedback workflow can build without publishing (2026-12-29)

Repository: Quantum-L9/l9-ci-debt-resolver. Workflow: `.github/workflows/resolver-feedback.yml`.

## What it is for

Core (Quantum-L9/l9-ci-core) is to add a nightly harvester that finds failed pull-request runs in other repositories and hands each to this workflow. For the first week it records only. The operator's instruction, verbatim:

> one week of harvested events compared against the failures I classified by hand here, before anything is forwarded. go-ahead -> touch the intelligence repository's own campaign enabling and improving the intelligence loop

Forwarding stays off until the operator decides. Nothing in this repository turns it on: a caller sends events only by leaving `publish` at its default.

## Interface

| Addition | Kind | Default | Effect |
|---|---|---|---|
| `publish` | input, boolean | `true` | `false` is build-only |
| `L9_ACQUIRE_TOKEN` | secret, optional | not passed | reads the failed run's repository |

A caller that passes neither runs the same steps with the same outcomes as before. The required inputs (`run-id`, `resolver_revision`) and the required secrets (`L9_FEEDBACK_TOKEN`, `L9_FEEDBACK_PSEUDONYM_KEY`) are unchanged, so a build-only caller still passes both secrets.

## Build-only (`publish: false`)

| Step | Publishing | Build-only |
|---|---|---|
| Drain earlier undelivered feedback | runs | skipped |
| Acquire, locate SDK bundle, build | run | run |
| Publish feedback | runs | skipped |
| Preserve the outbox | as before | skipped |
| Record what was built, Keep the built-event record | skipped | run |

- No outbox directory is written and none is uploaded, so no later run can drain and send anything from a build-only run.
- `L9_FEEDBACK_TOKEN` is in the environment of the drain and publish steps only, so no build-only step holds it.
- A revision that is not 40 hex characters, or does not contain the floor, fails the job as before. So does an acquisition that does not end `evidence_ready` or `clean`.
- A run with no usable evidence (`clean`) succeeds and leaves a record with no events.

## The record

Artifact name: `resolver-feedback-built-<repository slug>-<run id>-<attempt>-<caller run id>-<caller attempt>`. The slug is Core's matrix slug (lower case, every other run of characters a `-`). One artifact per failed run and caller attempt, so a matrix that calls this workflow many times in one run does not collide. Retention is 14 days. The artifact holds one file, `feedback-built/record.json`:

| Field | Content |
|---|---|
| `schema` | `l9.resolver-feedback-built-record/v1` |
| `published` | `false` |
| `target` | `repository`, `run_id`, `run_attempt`, as the caller passed them |
| `acquisition` | `terminal_state` (null when acquisition left no report), `bundle_count` |
| `sdk_evidence` | `status` and `reason` of the SDK lookup |
| `event_count`, `events` | one entry per built event |
| `observed_stage` | the stage derived for the failed run, or `null` (`RES-OBSERVED-STAGE.md`) |

Each entry of `events` keeps `event_id`, `event_type`, `fingerprint`, `category`, `confidence_bucket`, `terminal_state`, `validation_result`, and the counts `finding_count`, `contract_count`, `entity_count`, `related_test_count`, `limitation_count`. The record is written whenever acquisition ran, also when the job fails. A value that is not of its contract shape fails the step and no record is kept.

## Why the events themselves are not uploaded

The caller may be a public repository and the failed run's repository may be private.

- A built event carries no log line, path, branch, commit or job name: the privacy validator refuses those keys and value shapes (`src/l9_debt_resolver/feedback/privacy.py`).
- It does carry strings the resolver takes from other documents and does not prove opaque: `limitations`, `correlation.finding_ids`, `correlation.contract_ids` and `correlation.capability_profile`.
- It carries `repository_pseudonym`, a keyed hash. The artifact name and the caller's job log name the repository in clear, so an uploaded event would publish which repository the pseudonym stands for, for every event that pseudonym is on.

So the record leaves out both pseudonyms, the idempotency key, the hashed provenance and every free-text or SDK-supplied string, and keeps counts in their place. Forwarding an event later means building it again from the run: the event id is derived from the evidence, so a rebuild with the same pseudonym key gives the same id.

In build-only the SDK lookup detail (job names, subject repositories, head branch) is not printed to the job log, and the head branch is not passed to the build step. The branch is no part of an event in either mode. The caller's job log still shows the repository, the run id and the head commit it was called with.

## The acquire token

`Acquire failed run` and `Locate SDK finding bundle` are the two steps that read the failed run's repository (run, attempts, jobs, logs, artifacts, commits). Each takes `secrets.L9_ACQUIRE_TOKEN || github.token` in its own `env:`. The token is not set at workflow or job level and is not written into a script. The drain reads the calling repository's own artifacts and keeps `github.token`.

## Tests

`tests/contracts/test_feedback_build_only.py`: the interface, each gate, the token's reach, and the workflow's own scripts run in both modes.

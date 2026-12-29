# RES-OBSERVED-STAGE — the feedback event can say where the failure was seen (2026-12-29)

Repository: Quantum-L9/l9-ci-debt-resolver. Contract: `schemas/resolver/intelligence-feedback-event.schema.json` (`l9.intelligence-feedback-event/v1`, version unchanged).

## Why

The operator's instruction, verbatim:

> Build The fix is to carry the stage (pull request, merge queue, nightly) in the event and have the analytics count per stage. That is an addition to the event contract in the resolver and a matching change in the intelligence analytics. It is small, but it is a contract change, so I would not call it a quick fix or slip it in.

Evidence in this repository:

- Feedback events have come from nightly failures only. A harvest of failed pull-request runs is starting, build-only for a week (`docs/specs/RES-BUILD-ONLY.md`).
- The event identity carries the evidence ids and the attempt number (`src/l9_debt_resolver/feedback/builder.py`, `identity_material`). One failure seen on a pull request and again at night is two events with one `failure.fingerprint` (ADR-RESOLVER-024).
- Nothing in the event says where the failure was seen. A consumer that counts one event as one occurrence cannot tell "caught before merge" from "reached the default branch".

The matching change in the Intelligence analytics is not in this repository.

## The contract

One optional top-level property:

| Property | Type | Values | Absent |
|---|---|---|---|
| `observed_stage` | string, closed enum | `pull_request`, `merge_group`, `push`, `schedule`, `manual` | not stated |

- Additive. Every event that validated before still validates. `null`, a number and any other string are refused.
- `observed_stage` is no part of `event_id` or `idempotency_key`. The evidence already names the run, so an event built with the stage and one built without it are the same event. This follows `subject_pseudonym` and `failure.mechanism`, which are no part of the identity either.
- Consequence: an event the ingress already holds is not updated by sending it again with the stage. The ingress answers 409 and keeps what it has.

## Where the stage comes from

The stage is derived from the failed run's own GitHub `event`. No caller passes a stage.

1. `acquire-github-run` reads the run document at the pinned attempt. Its report (`l9.acquisition-report/v1`) now carries that document's `event` as the optional `run_event`. The evidence-bundle contract is unchanged.
2. `src/l9_debt_resolver/feedback/observed_stage.py` maps it:

| Run `event` | `observed_stage` |
|---|---|
| `pull_request`, `pull_request_target` | `pull_request` |
| `merge_group` | `merge_group` |
| `push` | `push` |
| `schedule` | `schedule` |
| `workflow_dispatch`, `repository_dispatch` | `manual` |
| anything else, missing, not a string | none: the property is left out |

Nothing is guessed. A run started by `workflow_run`, `workflow_call` or `release` states no stage.

## Opt-in

Off everywhere by default. Without the options below every command builds and sends what it did before.

| Where | Opt-in | Default |
|---|---|---|
| `build-feedback-event` | `--observed-stage-from-acquisition <acquisition report>` | not given: the event never carries the property |
| `publish-feedback`, `drain-feedback` | `--allow-observed-stage` | not given: an event that carries the property is refused |
| `resolver-feedback.yml` | input `include-observed-stage` (boolean) | `false` |

- The build option takes the report `acquire-github-run` printed for the same run. A report for another repository or run id fails the command and no event is written. A report with no `run_event`, or one outside the table, builds the event without the property.
- The switch is `FeedbackEmissionPolicy.observed_stage` (`src/l9_debt_resolver/feedback/emission.py`). The builder, the outbox and the delivery service refuse the property while it is off. They refuse; they do not strip.
- Unlike the other switches in that policy, this one can be set from the CLI. That is this spec's decision: the opt-in is a caller's, per run.
- With `include-observed-stage: true` the workflow passes the three options, each only when the installed resolver revision names it in `--help`. An older revision builds events without the property and prints a warning.
- An opted-in event that could not be delivered stays in the outbox artifact. A later run sends it again only if it is opted in too. A run that is not leaves that record where it is.

## Deployment precondition

The deployed Intelligence ingress validates events strictly. An event carrying a property it does not know is quarantined.

**No caller sets `include-observed-stage` for a publishing run until the deployed ingress accepts the field.** Nothing in this repository sets it.

Build-only runs (`publish: false`) send nothing, so they may set it or not.

## The build-only record

`feedback-built/record.json` gains one top-level field, in every build-only run, whatever `include-observed-stage` says:

| Field | Content |
|---|---|
| `observed_stage` | the stage derived for the failed run, or `null` |

`null` means: no acquisition report, no `run_event` in it, an event outside the table, or a resolver revision that predates the table. The record is not an event and is not published, so the harvest week can count stages while no published event carries the property. The record's shape checks are unchanged: a value outside its contract shape fails the step and no record is kept.

## Existing paths are unchanged

- `tests/fixtures/contracts/feedback-event-before-observed-stage.golden.json` was written by the builder at `4d89599`, before this change, with a fixed clock. The builder of this change produces the same bytes and the same `event_id`.
- With `include-observed-stage` at its default, the workflow's command lines are the ones it ran before: no `--help` probe and no new option.
- `acquisition.json` gains `run_event`. It is not an event and is not sent to the ingress.

## Tests

`tests/contracts/test_observed_stage.py`: the schema fixtures, the derivation table, the report binding, byte identity without the option, the property with it, the refusals, publish and drain, the workflow input and its gates, and the build-only record.

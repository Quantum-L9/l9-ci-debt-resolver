# RES-SUBJECT-UNBOUND: a distinct, emission-gated absence reason for an unbound subject

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign
CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER). Lane brief sha256
`285ca586784e5bdc505c5cddd5b1db9e383e4096bd1c9c367c19a9a0e132c7ac`. Base `main`
`83161338`.

Master decision: FW-M2 as amended in [M-12] (seam 6), under FW-D8.

- The reason is a value in the Python tuple `NO_SDK_EVIDENCE_REASONS` in
  `src/l9_debt_resolver/cli.py`. It is not a schema change: the feedback event
  carries it as free text in `limitations`, as `no SDK evidence: <reason>`.
- How Intelligence parses that prefix is **UNKNOWN**, because CTO-INTELLIGENCE
  is not launched. The default-off emission gate covers it.
- The design basis is proposal (a) from the #93 A2 question.

## Objective (from the brief)

1. Add `subject_unbound` to `NO_SDK_EVIDENCE_REASONS`.
2. Emission stays **off** by default. Extend `FeedbackEmissionPolicy`
   (`src/l9_debt_resolver/feedback/emission.py`, from #93) with a switch for
   this reason, default `False`.
   - With the default, a built feedback event, an outbox record and a delivery
     attempt never carry the limitation `no SDK evidence: subject_unbound`.
   - The gate is enforced at the same points #93 gates.
   - It refuses with a named reason, and never silently rewrites the value to
     another reason.
3. No producer emits it yet, and no workflow changes:
   `.github/workflows/resolver-feedback.yml` belongs to RES-REF-ADVANCE.
4. Emission turns on only after Intelligence does three things: qualifies the
   representation, deploys the compatible consumer, and proves ingress
   compatibility (FW-D8). None of that is this lane.

## The three meanings, side by side

| Reason | A finding bundle was located in the run? | What failed |
|---|---|---|
| `no_analysis_run` | No. None exists: no analysis run produced one for this failure. | Nothing to bind |
| `revision_unbound` | Yes | The bundle's revision does not match the run head, and no merge-commit binding to the head holds |
| `subject_unbound` (new) | Yes | This resolver version could not bind the subject the bundle evaluated, such as a central nightly run in one repository scanning another repository at another commit |

`subject_unbound` is about *which repository and commit the bundle evaluated*.
`revision_unbound` is about *which commit*, with the subject already given.
`no_analysis_run` says there was nothing to evaluate.

## Acceptance

- [x] Every existing `NO_SDK_EVIDENCE_REASONS` value is still accepted by the
  CLI. Each of the 12 still builds a schema-valid event through
  `build-feedback-event --no-sdk-evidence <reason>`.
- [x] `subject_unbound` is accepted by the CLI: it is in the argparse choices,
  and `AbsentSDKKnowledge("subject_unbound")` constructs and names it.
- [x] An unknown value is still rejected, both by argparse (`SystemExit`) and
  by `AbsentSDKKnowledge` (`SDKContractError`).
- [x] With the default policy, building an event with
  `--no-sdk-evidence subject_unbound` is refused, and so are enqueueing and
  delivering one. Each refusal is asserted with its named reason
  (`subject_unbound absence reason emission is disabled`).
- [x] With the switch explicitly on (in a test only), the event validates
  against the unchanged schema and is delivered.
- [x] #93's gate tests pass unchanged.
- [x] No existing test is skipped or deleted. One existing test changes, under
  the CTO's ruling; see *Existing test change* below.
- [ ] CI is green on the published head.

## Implementation

**`src/l9_debt_resolver/cli.py`.** `subject_unbound` is appended to
`NO_SDK_EVIDENCE_REASONS`, and a comment names the gate. The argparse
`choices` and `AbsentSDKKnowledge` validation both read the tuple, so neither
needed its own change.

**`src/l9_debt_resolver/feedback/emission.py`.** It adds the following:

- the constants `SUBJECT_UNBOUND` and
  `SUBJECT_UNBOUND_LIMITATION = "no SDK evidence: subject_unbound"`;
- the policy field `subject_unbound_absence_reason: bool = False`;
- a check in `enforce_emission_policy` that refuses a document whose
  `limitations` contain that exact string. It runs before the existing
  `failure` checks, so it applies even to a document without `failure`.

- `gated_absence_reasons(policy)`, which returns the `--no-sdk-evidence`
  reasons a policy refuses to emit. With the default policy that is exactly
  `{"subject_unbound"}`.

The CLI does not import the constant, because `feedback` must not depend on
`cli`. A test pins that the two spellings agree.

**Enforcement points.** These are unchanged from #93. Each already calls
`enforce_emission_policy`, so the new check reaches all of them:

| Point | Refuses |
|---|---|
| `feedback/builder.py` `build_feedback_event` | After privacy validation |
| `feedback/outbox.py` `FeedbackOutbox.enqueue` | Before anything is written |
| `feedback/delivery.py` `FeedbackDeliveryService.submit` | Before enqueue |
| `feedback/delivery.py` `FeedbackDeliveryService._deliver_record` (also used by `drain`) | Before any state change or transport call |

No producer emits the reason. The workflow is untouched, and no code path
selects `subject_unbound` on its own.

**Tests.** `tests/feedback/test_subject_unbound.py` holds 24 tests.
`tests/feedback/test_feedback_sdk_binding.py` already covers
`--no-sdk-evidence`; one of its tests changes (below).
`tests/feedback/test_emission_policy.py`, #93's gate tests, is unchanged and
passes.

## Existing test change (CTO answer, option (a))

`tests/feedback/test_feedback_sdk_binding.py::test_every_absence_reason_builds_a_valid_event`
iterated every value of `NO_SDK_EVIDENCE_REASONS` and required each to build an
event. With `subject_unbound` in the tuple and refused by default, as this
brief requires, it failed by construction. That was the only failure in
`tests/feedback` and `tests/contracts`.

**Classification: test defect.** The test encoded "every reason builds an
event", and the operator's FW-D8 gate deliberately changes that contract for
gated reasons. The file has no auditor-committed tests; its history is builder
commit `0e392ae` (#86) only.

The CTO approved option (a) on three conditions, all met:

1. The loop is derived from `NO_SDK_EVIDENCE_REASONS` minus
   `gated_absence_reasons(DEFAULT_EMISSION_POLICY)`, read from the policy
   rather than a hard-coded list. A future reason is therefore built and
   checked unless the policy gates it. The test asserts the gated set equals
   exactly `{"subject_unbound"}` and is a subset of the CLI tuple.
2. The existing assertion is unchanged: each non-gated reason builds a
   schema-valid event (`_build` validates against the schema) carrying
   `no SDK evidence: <reason>`. Added: each gated reason is refused under the
   default policy with the named error `<reason> absence reason emission is
   disabled`. Also added: turning the switch on empties the gated set.
3. The switch-on case that builds and delivers a schema-valid event is
   `test_enabled_switch_builds_a_schema_valid_event` in
   `tests/feedback/test_subject_unbound.py`.

## Evidence

- `tests/feedback/test_subject_unbound.py`: 24 passed.
- Scoped run (`tests/feedback`, `contracts`, `classification`, `resilience`,
  `activation`, `acquisition`, `correlation`, `sdk`, `providers`,
  `delegation`): 453 passed, on a branch with `main` `e6956bfc` merged in.
- `ruff check`, `ruff format --check` and strict `mypy src` are clean.
- The full suite was not run in session (the gate refuses it); CI owns it.

Authority: coding-agent mode ACTIVE, projection
`l9.projection/coding-agent-execution@1` ADMITTED_AND_CURRENT, bundle
`@acbd296b0714` at `Quantum-L9/.github@0203266d`. Applied:

- L9-UNKNOWN-001: the consumer's parsing stays UNKNOWN, and the gate refuses
  rather than rewrites.
- L9-PROMOTION-001: CLI acceptance does not promote the reason to emitted.

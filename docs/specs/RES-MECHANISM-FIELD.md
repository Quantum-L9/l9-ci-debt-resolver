# RES-MECHANISM-FIELD: additive failure mechanism and ratchet category (D-D)

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign
CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER). Lane brief sha256
`5183518238c9cfd6972353b112862cd9421f0bc30753dfb34842595df5a53f3b`. Base `main`
`77552d38`.

Master decision [M-3](c), seam 6: the resolver owns the producer schema
`l9://resolver/intelligence-feedback-event/v1`.

Evidence: PR #90 receipt, defect D-D.

- `schemas/resolver/intelligence-feedback-event.schema.json` sets `failure` to
  `additionalProperties: false`, so it has no field for the gate mechanism.
- `schemas/resolver/classification-trace.schema.json` has a category enum with
  no code-scanning ratchet class.

## Objective (from the brief)

1. Add an optional `failure.mechanism` object `{class, owner, evidence_ref}` to
   the feedback event schema. The change is additive: nothing that is valid
   today becomes invalid.
2. Add the category `code_scanning_ratchet` additively to the category enum(s)
   and to the matching Python enum or model, including the classification trace
   and every schema or model that mirrors the category list.
3. **Emission stays off.**
   - No code path may put `mechanism` or `code_scanning_ratchet` on the wire:
     the outbox, delivery, or any published event.
   - Both sit behind an explicit default-off switch.
   - A test proves the default emits neither.
   - No classification rule produces `code_scanning_ratchet`.
   - Emission turns on only after the master relays CTO-INTELLIGENCE's
     confirmation, at a named SHA, that the consumer accepts it.
4. The consumer side (`Quantum-L9/l9-ci-debt-intelligence`) is **UNKNOWN**:
   CTO-INTELLIGENCE is not launched. V04 and E09 for `L9-PYTHON-BROAD-EXCEPT`
   stay unsupported until that confirmation.
5. Operator decision FW-D8 keeps four concepts separate in the schema, its
   descriptions and this spec:

   | Concept | Meaning | Where |
   |---|---|---|
   | Gate failure mechanism | What made the gate fail, e.g. a ratchet count that rose | `failure.mechanism` |
   | Underlying findings | The SDK findings the gate counted | not this field (correlation `finding_ids`) |
   | Established root cause | Why the failure happened | not represented by this lane |
   | Remediation owner | Who fixes the findings | not represented by this lane |

   `mechanism` is neither the root cause nor the owner of the findings.
   `mechanism.owner` is the owner of the gate mechanism, and the schema
   `description` says so.
6. Turning emission on requires three things:
   - Intelligence qualifies both the old and the new representation.
   - Intelligence deploys the compatible consumer through its existing path.
   - Intelligence proves ingress compatibility.

   None of that is this lane. The master relays it when it exists.

## Acceptance

- [x] A valid fixture carrying `failure.mechanism` validates. Two fixtures: a
  known owner, and an unknown (`null`) owner.
- [x] Invalid fixtures are rejected: a missing `class`, a wrong type (both
  `class: 7` and `mechanism` as a string), and an unknown property inside
  `mechanism`.
- [x] A v1 document without `mechanism` still validates. This is the existing
  `tests.feedback.test_file_transport.event()` document, unchanged.
- [x] `code_scanning_ratchet` validates in every schema and model that lists
  categories, and every other existing category still validates.
- [x] With the default configuration, a built feedback event and its outbox
  record (in memory and on disk) contain neither `mechanism` nor
  `code_scanning_ratchet`.
- [x] No existing test is skipped, weakened or deleted.
- [ ] The full suite is green in CI.

## Implementation

**Schema: `failure.mechanism`.** Added in
`schemas/resolver/intelligence-feedback-event.schema.json`, under
`$defs.failure.properties.mechanism`. It is optional and not added to
`failure.required`.

| Field | Type | Notes |
|---|---|---|
| object | closed (`additionalProperties: false`) | All of `class`, `owner`, `evidence_ref` are required, so a present object always says what is unknown |
| `class` | string, `^[a-z][a-z0-9_]{0,99}$` | |
| `owner` | string or `null` | Owner of the gate mechanism; `null` when unknown |
| `evidence_ref` | string or `null` | Opaque reference; `null` when unknown |

`failure` stays closed for every other key.

**Category schemas.** `code_scanning_ratchet` is inserted before `unsupported`
in the two schemas that mirror the category list:

- `schemas/resolver/classification-trace.schema.json`
- `schemas/resolver/ci-failure-classification.schema.json`

`failure.category` in the feedback schema is a free string (`maxLength: 100`),
so it needs no change.

**Category models.** Neither Python model holding a category has a category
enum, so neither needed a change:

- `classification.models.ClassificationTrace.category`
- `contracts.models.FailureClassification.category`

The one Python category set is `classification/engine.py` `_ALLOWED_CATEGORIES`.
That file is owned by RES-CLASSIFY-NOISE and excluded by the brief, and it
deliberately stays without the new category: it filters the categories that SDK
metadata may contribute, so adding the category there would create a production
route for it. A test pins that no rule, command rule or SDK metadata route
yields `code_scanning_ratchet`.

`.l9/classification-policy.yaml` and `.l9/repository-correlation-contract.yaml`
also list categories. They are updated under Amendment A1 below.

**Emission switch** (`src/l9_debt_resolver/feedback/emission.py`):

- `FeedbackEmissionPolicy(failure_mechanism=False, code_scanning_ratchet_category=False)`
  and `DEFAULT_EMISSION_POLICY`.
- `enforce_emission_policy` raises the new `FeedbackEmissionError`
  (`feedback/errors.py`). It refuses rather than strips, so the event never
  silently says less than it was built with (L9-UNKNOWN-001).
- The switch is a constructor or keyword argument, never an environment
  variable, so turning it on is a reviewed code change.

Where the gate is enforced:

| Path | Where it refuses |
|---|---|
| `build_feedback_event` | After privacy validation |
| `FeedbackOutbox.enqueue` | Before anything is written |
| `FeedbackDeliveryService.submit` | Before enqueue |
| `FeedbackDeliveryService._deliver_record` (also used by `drain`) | Before any state change or transport call |

Every send path goes through `FeedbackDeliveryService`, including `cli.py`
`publish-feedback` via the loader. The builder takes `emission_policy` as a
keyword with a default-off value, and the CLI passes none.

## Amendment A1 (CTO decision after AUDIT FAIL at `13ec44e5`)

Brief sha256 `833446d85a06f6e395c752839b8a47026def7254d35d63bf9e923ea346e0fcce`.
The auditor's finding F1 (comment 7520874961) was contract drift:
`.l9/repository-correlation-contract.yaml` `classification.categories` mirrored
the classification-trace enum exactly at base, and after this PR it did not.
The audit test is
`test_audit_correlation_contract_mirrors_the_trace_category_enum` in the
contracts schema tests.

The lane's write paths now also include:

- `.l9/repository-correlation-contract.yaml`, `classification.categories` only;
- `.l9/classification-policy.yaml`, the category partition only.

Changes:

- `classification.categories` gains `code_scanning_ratchet` before
  `unsupported`, so it mirrors the trace-schema enum exactly, in the same
  order.
- `classification-policy.yaml` gains `code_scanning_ratchet` in
  `unsupported_categories`. This is fail-closed: a class that no rule produces
  and nothing emits gets no automatic or approval-gated remediation.
- Every category is in exactly one of `automatic_categories`,
  `approval_required_categories` and `unsupported_categories`, and the three
  together equal the trace enum.
- The auditor's commit `13ec44e5` is in the branch (fast-forward, no rebase),
  and its test file is unmodified by this amendment.

## Evidence

- `tests/contracts/test_mechanism_schema.py` (34 tests) and
  `tests/feedback/test_emission_policy.py` (13 tests): 47 passed.
- Against base `77552d38` with this lane's tests and fixtures copied in:
  - the schema tests give 10 failed, 24 passed. The 24 that pass are the
    backward-compatibility controls (v1 without `mechanism`, the existing
    categories, unknown-category rejection, a closed `failure`);
  - the emission tests do not import, because `feedback.emission` is absent.
- Scoped run: `tests/contracts`, `classification`, `feedback`, `resilience`,
  `acquisition`, `activation`, `delegation` and `correlation` gave 300 passed.
- `ruff check`, `ruff format --check` and strict `mypy src` are clean.
- The full suite was not run in session (the gate refuses it); CI owns it.

Authority: coding-agent mode ACTIVE, projection
`l9.projection/coding-agent-execution@1` ADMITTED_AND_CURRENT, bundle
`@acbd296b0714` at `Quantum-L9/.github@0203266d`. Applied:

- L9-UNKNOWN-001: the consumer state stays UNKNOWN, and `null` owner and
  `evidence_ref` stay explicit.
- L9-PROMOTION-001: schema acceptance does not promote the field to emitted.
- `l9.contract/authority-boundary@1`: emission is not self-enabled.

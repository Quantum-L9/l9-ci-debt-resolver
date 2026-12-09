# RES-MECH-PSEUDONYM: failure.mechanism never undoes the repository pseudonym

Campaign: CI-CONSTELLATION-OPERATIONAL-CONVERGENCE (reporting campaign
CI-CONSTELLATION-OPERATIONAL-CONVERGENCE-RESOLVER). CTO:
`session_013kCcgMvqKMVk33q725REEE`. Master ruling FW-M4, raised by an auditor
on Intelligence #129. Lane brief sha256
`840bf778328df0a20c278a647d70dbe8fd630ea4a47a8a1b725ada21e4e250d2`. Base `main`
`989def38`.

## Defect (from the brief)

The optional `failure.mechanism` object from #93 (schema
`schemas/resolver/intelligence-feedback-event.schema.json` at `989def38`) carries
two values in cleartext beside `repository_pseudonym`:

- `owner`, for example `Quantum-L9/l9-ci-core`;
- `evidence_ref`, for example `run:47301120016/job:…`.

When the owner is the subject repository, or the run identifies it, the
pseudonym is undone. Emission is off (FW-D8), so nothing has leaked. This lane
gates turning mechanism emission on.

Observed at `989def38`:

- The privacy validator accepts `tests/fixtures/contracts/feedback-event-mechanism.valid.json`, which has the cleartext owner `Quantum-L9/l9-ci-core` and the evidence reference `run:47301120016/job:144932703045#L3433`.
- `build_feedback_event` has no mechanism input. No producer path existed, so the only way to put a mechanism on an event was by hand, in cleartext.

## Objective (from the brief)

1. **Fix at the producer.** Pseudonymise `mechanism.owner` and
   `mechanism.evidence_ref` keyed like `repository_pseudonym`: the same key
   material and the same minimum length, through the `identity.py` helpers. No
   second keyed-hash scheme.
2. **Cleartext only if provably non-identifying.** A value may stay cleartext
   only if it provably can never equal or encode a repository, run, job,
   attempt, SHA or path. That proof is documented here and tested.
3. **Privacy validator.** `feedback/privacy.py` refuses a built event whose
   mechanism carries a repository slug, a run or job id, or a SHA in cleartext.
   This is defence in depth beside the producer fix.
4. **Schema.** Tighten the `description` text. Add a `pattern` only if it stays
   additive for the v1 field. A change that is not purely descriptive or
   additive is a CTO-QUESTION: this is the seam-6 contract, and Intelligence is
   adding consumer-side redaction (INT-MECH-REDACT) in parallel.
5. **Emission default.** Emission stays off by default. The switch default does
   not change.

## Decisions (lane-local)

- **D1 — producer input and wire form.**
  - `build_feedback_event` takes an optional `mechanism: GateMechanism | None`,
    defined in `feedback/models.py`. It holds the cleartext observation:
    `mechanism_class`, `owner` and `evidence_ref`.
  - The builder emits `{"class", "owner", "evidence_ref"}`:
    - `owner` is `mechanism_owner_<64 hex>`;
    - `evidence_ref` is `mechanism_evidence_<64 hex>`;
    - `None` stays `null`, which means unknown.
  - With no mechanism, the event is byte-for-byte what it was before, apart
    from `occurred_at`.
  - The mechanism is not part of `identity_material`, so `event_id` and
    `idempotency_key` are unchanged.
- **D2 — one keyed-hash scheme.**
  - `identity._keyed_digest` is HMAC-SHA256 under the feedback pseudonym key.
    It enforces the existing 32-byte minimum, now named
    `PSEUDONYM_KEY_MINIMUM_BYTES`.
  - `repository_pseudonym`, `mechanism_owner_pseudonym` and
    `mechanism_evidence_pseudonym` all use it.
  - `repository_pseudonym` keeps its unlabelled material, so every
    repository pseudonym already issued is unchanged.
  - Each mechanism field prefixes a domain label (`l9.feedback.mechanism.owner\0`,
    `l9.feedback.mechanism.evidence_ref\0`) to its material, for two reasons:
    - a gate owner that is the subject repository does not reproduce
      `repository_pseudonym`, so a consumer cannot join the two;
    - an owner and an evidence reference with the same text get different
      pseudonyms.
- **D3 — `class` is the only cleartext value, and it comes from a closed set.**
  - `emission.MECHANISM_CLASSES = {"code_scanning_ratchet"}`. The builder and
    the privacy validator both refuse any other class; neither rewrites it
    (L9-UNKNOWN-001).
  - Non-identifying proof for `code_scanning_ratchet`:
    - it is a fixed literal in the source, never taken from input;
    - it contains no `/`, no digit run, and no hex run of seven or more
      characters;
    - none of its words (`code`, `scanning`, `ratchet`) is a repository, run,
      job, attempt, SHA, commit or path token;
    - it is identical for every repository and every run, so it carries zero
      bits about either.
  - `test_every_cleartext_class_is_non_identifying` checks this for every
    member, and fails if a member is added without its own proof here.
- **D4 — the privacy validator checks shape.**
  - When `failure.mechanism` is present:
    - it must be an object;
    - `class` must be in `MECHANISM_CLASSES`;
    - `owner` and `evidence_ref` must each be `null` or match
      `^<prefix>[0-9a-f]{64}$` for that field's prefix.
  - A repository slug, a run or job id, a SHA (short or full), a path, a URL,
    a `repository_` pseudonym, or the other field's pseudonym is refused,
    because none of them has the required shape.
  - The check runs wherever `validate_feedback_event` runs:
    - in the builder;
    - in `FeedbackDeliveryService.submit`;
    - in `FeedbackDeliveryService._deliver_record`, the one path to the
      transport, which `drain()` also uses (audit F1 on `0a8e502e`: a cleartext
      mechanism stored through an enabled outbox was delivered by `drain()`);
    - in the publish loader;
    - in the `validate` CLI.
  - `FeedbackOutbox.enqueue` checks only the emission switch, as before. The
    outbox is local state, not the wire, and #93's unchanged default-off test
    `test_default_drain_refuses_a_stored_record_and_leaves_it` stores such a
    record through an enabled outbox. Every route from it to the transport is
    validated.
- **D5 — order of checks in `submit`.** `FeedbackDeliveryService.submit` now
  checks emission before privacy. A switched-off field is refused as switched
  off, whatever it carries, so the default-off #93 test keeps its
  `FeedbackEmissionError`. A field that is switched on must then pass privacy.
- **D6 — the schema changes descriptions only.**
  - The `class`, `owner` and `evidence_ref` descriptions now state the
    pseudonym form and why.
  - No `pattern` was added. A pattern on `owner` or `evidence_ref` would make
    today's schema-valid documents invalid, including #93's cleartext fixtures,
    so it is not additive.
  - Privacy enforcement lives in the producer's validator, which is not a
    schema contract change.
- **D7 — emission default unchanged.** `FeedbackEmissionPolicy()` still has
  `failure_mechanism=False`. The default build refuses a mechanism even after
  it has been pseudonymised.

## Existing test changed (classified)

`tests/feedback/test_emission_policy.py::test_enabled_delivery_sends_the_mechanism`
asserted that, with the switch on, a mechanism carrying the cleartext owner
`Quantum-L9/l9-ci-core` and `run:…/job:…` is delivered. That assertion is the
defect this lane removes, so it is a **test defect**: it encoded the wrong
contract.

- Its input is now `PSEUDONYMISED_MECHANISM`, the keyed wire form of the same
  observation. Its assertion is unchanged: the event is delivered, and the
  transport receives exactly that mechanism.
- A sibling test, `test_enabled_delivery_refuses_a_cleartext_mechanism`, keeps
  the old input and asserts that it is now refused before the transport, with
  nothing written to the outbox.
- Every default-off test from #93 and #95 runs unchanged, including the shared
  `MECHANISM` constant.
- No test was skipped, weakened or deleted.

## Acceptance

- [x] **Known-bad, producer.**
  - With the subject repository as `owner` and a `run:<id>/job:<id>`
    `evidence_ref`, a built event (switch on, in a test) carries neither
    cleartext value. Both are pseudonyms keyed like `repository_pseudonym`.
  - Tests: `test_a_built_mechanism_carries_neither_cleartext_value` and
    `test_the_owner_pseudonym_is_keyed_but_not_the_repository_pseudonym`.
  - At `989def38` the builder has no mechanism input.
- [x] **Known-bad, validator.**
  - The privacy validator refuses a hand-made event that carries those values
    in cleartext.
  - Tests: `tests/privacy/test_mechanism_privacy.py` (slugs, run/job/attempt
    ids, SHAs, paths, URLs, the wrong pseudonym), and
    `test_the_cleartext_fixture_is_schema_valid_but_refused`.
  - At `989def38` the validator accepts that fixture.
- [x] **Known-good.**
  - A mechanism with pseudonymised values validates against the v1 schema and
    passes privacy (`feedback-event-mechanism-pseudonymised.valid.json`), and
    it builds.
  - `null` owner and evidence stay `null`.
  - The one cleartext value, `class`, is shown non-identifying by
    `test_every_cleartext_class_is_non_identifying`.
- [x] **Stability.** The same input gives a stable pseudonym, and a different
  key gives a different one. A key shorter than 32 bytes is refused, exactly as
  for `repository_pseudonym`.
- [x] **Emission default unchanged.** The default-off tests from #93 and #95
  pass unchanged. `test_the_default_build_still_refuses_a_mechanism`.
- [x] **No test weakened.** No existing test is skipped, weakened or deleted;
  the one input change is classified above.
- [ ] **CI.** The full suite is green in CI.

## Not in this lane

- Turning emission on. That still needs Intelligence's confirmation at a named
  revision (RES-MECHANISM-FIELD objective 6).
- Consumer-side redaction (INT-MECH-REDACT).
- A schema `pattern` for the pseudonym form. See D6: adding one would be a
  CTO-QUESTION, because it is not additive.

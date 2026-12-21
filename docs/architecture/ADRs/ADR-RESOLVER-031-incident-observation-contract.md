# ADR-RESOLVER-031: The resolver owns the incident observation contract and its identity scheme

- Status: Accepted
- Date: 2026-12-19
- Decision owner: repository owner (decision of 2026-12-19, CI constellation shared-diagnosis pilot, GAR finding F3)
- Counterparts: l9-ci-debt-intelligence ADR-INTEL-034 (candidate and review contracts); l9-pr-repair ADR-003 (reviewed diagnosis citation)

> **Note 2026-12-21 (founder decision FO-21): this path is unwired.** Learning comes only from CI failures and the fixes that resolved them, never from reviews or comments. `observe-incident` writes no observation unless `L9_INCIDENT_OBSERVATION_ENABLED=1` is set; it is off by default, and then needs no observation key. Nothing is deleted (FO-22).

## Decision

**Contract.** The resolver owns `l9.incident-observation/v1`, at `schemas/resolver/incident-observation.schema.json`. `l9_debt_resolver.delegation.incident.observe` emits it and validates every row against that schema before returning it.

**When an observation is built.** Only from trusted local acquisition output for one completed failed job, together with its matching, live `l9.pr-repair-request/v1`. The classifier is replayed against the local evidence. An observation forms only when all of these hold:
- the runtime log is complete and of the `RUNTIME_LOG` authority class;
- a linked SDK contract and an explicit log signal exist;
- the command matches;
- the classification is `approval_required`;
- the exact error text appears in the redacted log;
- no limitation is recorded anywhere;
- the request's own identity fields are reproduced exactly (pseudonym, snapshot hash, fingerprint, request id).

Anything else raises and no observation is emitted.

**Fields.** The row holds digests and HMAC tags only:

| Field | Value |
|---|---|
| `repo` | the repository pseudonym, as in the request |
| `snapshot` | the request's snapshot hash |
| `request` | SHA-256 of the exact request's canonical JSON |
| `expires` | the request's expiry |
| `evidence` | HMAC commitment to the local evidence |
| `symptom` | HMAC of provider, command, category, matched log signals, literal error signatures, contract ids, capability profile and language families |
| `mac` | HMAC over the row |

No raw log, error text, path, token or command leaves the resolver.

**Identity scheme.**
- **Algorithm:** HMAC-SHA256 under a dedicated observation key.
- **Key:** at least 32 bytes. It must never equal the repository pseudonym key, and the callback key is never reused for it.
- **Domain separation:** each tag is HMAC(key, `domain` + `\0` + canonical JSON), where canonical JSON means sorted keys and compact separators. The domains are `evidence-v1`, `symptom-v1` and `observation-v1`. `mac` is the `observation-v1` tag over every other field.
- **What `symptom` deliberately excludes:** repository-specific fingerprints, so the same cause in distinct repositories yields the same `symptom`.
- **What the HMAC proves:** it authenticates the shared key domain, not an individual producer. Transport and provenance checks still apply.
- **Changing the scheme** (domains, inputs or key rules) is a new contract version, never an edit of `/v1`.

**Consumers.**
- l9-ci-debt-intelligence reads observations through its consumer view and groups them into `l9.incident-candidate/v1` (ADR-INTEL-034). Observations are never corpus records.
- l9-pr-repair sees observation rows, minus `mac`, as members of `l9.incident-review/v1` (ADR-003).

## Consequences

- The module is dormant and opt-in. No workflow, CLI command or runtime path calls it.
- Activation still needs three things, none provisioned:
  - the observation key;
  - the shared pseudonym domain and key epoch across participating repositories;
  - an authorized trusted caller.
- `tests/delegation/test_incident_observation.py` holds the contract (schema conformance, the exact MAC construction, no raw evidence) and the refusals (key rules, expiry, truncated log, foreign request, pre-contract format).

## Amendment 2026-12-19: an opt-in CLI caller

This amends the first consequence above. The decision, the contract and the identity scheme are unchanged.

- `l9-debt-resolver observe-incident` now calls `observe`. It builds a fresh `l9.pr-repair-request/v1` with `build_pr_repair_request` from one evidence bundle and SDK knowledge document, and writes the request and its observation. A refusal writes neither.
- The module remains dormant in workflows. No workflow and no runtime path calls the command; an operator has to run it.
- Keys are read only from environment variables, never from flags: `L9_FEEDBACK_PSEUDONYM_KEY` (repository pseudonym), `L9_INCIDENT_OBSERVATION_KEY` (observation) and `L9_PR_REPAIR_PATH_TOKEN_KEY` (path tokens). A missing or short key fails closed.
- These remain operator-owned and unprovisioned:
  - the observation key;
  - the shared pseudonym domain and key epoch across participating repositories;
  - a trusted workflow caller.
- `tests/delegation/test_delegation_cli.py` holds the command: the request and observation it writes, the missing-key and refusal paths, and that a refusal leaves no partial output.

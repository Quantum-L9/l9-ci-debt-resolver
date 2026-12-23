# REPAIR-LOOP — U0 census, plan and evidence (CI learning and prevention mesh)

| | |
|---|---|
| Lane | REPAIR-LOOP (master CTO ledger L-6, `CC-LAUNCH-REPAIR`) |
| Mandate | Quantum-L9/Cursor-Governance `docs/campaigns/ci-learning-mesh/CI-LEARNING-PREVENTION-MESH-MANDATE.md`, sha256 `d3e0b7b5b28a24053f6ca70b607c1a878acd5a22e545463837038f73988b006f`, on main since `b9f43529` (#2267). Verified byte-for-byte before work began. |
| Work packages | U2 (one bounded repair loop), U3 (shared cross-repository diagnosis), this lane's share of X03–X06 and X12 |
| Writes | `l9-ci-debt-resolver`, `l9-pr-repair`; in `l9-ci-debt-intelligence` only the ADR-INTEL-034 incident-candidate and review modules and their CLI |
| Census date | 2026-12-21 |
| Binding mode | coding-agent, `l9.projection/coding-agent-execution@1` ADMITTED_AND_CURRENT (bundle `acbd296b0714`, `.github` `368f0118`) |

Where this document and the mandate differ, the mandate wins.

## U0 — census

### Revisions under inspection

| Repository | main at census | Mandate's inspected head | Same |
|---|---|---|---|
| l9-ci-debt-resolver | `f31a90eefb6858c70e1c02b27340384af0eed99b` | `f31a90ee…` | yes |
| l9-pr-repair | `90380a62b747727a78d822570e2e0bf878c82018` | `90380a62…` | yes |
| l9-ci-debt-intelligence | `928c13f9075b9f604c28c056f3abcda86e39a406` | `928c13f9…` | yes |

### Edges, by level reached

Levels follow mandate U0: implemented, integrated, released, deployed/installed, operationally witnessed, or blocked.

| Edge | Contract | Level at census | Evidence |
|---|---|---|---|
| Resolver builds the delegation request | `l9.pr-repair-request/v1` (resolver-owned) | implemented, **no caller** | `delegation/builder.py`. No CLI path until draft resolver#118. |
| PR Repair answers with a signed proposal | `l9.pr-repair-proposal/v1` | implemented (ADR-002 stage 1, pr-repair #124), **no caller** | `pr_repair/delegation/proposer.py`. No CLI path until draft pr-repair#126. |
| Resolver verifies the proposal, re-enters P3 | ADR-RESOLVER-028/030 | implemented (library), **no caller** | `runtime/delegation_service.py`. `accept-proposal` only in draft #118. |
| Advertised delegation capability | `resolver_capabilities()` | `PR_Repair_delegation: false`, `unsupported`, which is right. The **reason text was false**: "no delegate implements". | `runtime/capabilities.py`. |
| PR Repair executor, verifier and push path | ADR-002 stage 3 | **present** (workflow hard-codes `PR_FIX_ALLOW_PUSH: '0'`, `contents: read`) | `GOVERNANCE.md`, `.github/workflows/pr-repair.yml`. |
| Repeated or no-progress edit suppression | retry guard | implemented on both sides | resolver `retry_guard.py` / `remediation/transaction.py:132`; pr-repair `retry_guard.py` (Wave 5, `775b5d5`). |
| Resolver terminal outcome to Intelligence | `l9.intelligence-feedback-event/v1` | diagnosis-only events integrated through Core's `resolver-feedback` (INT-INTEL-RESOLVER); **no repair-outcome event has ever been produced** | `feedback/observation.py:38`: an observed-only event is `new_failure` with an explicit "no resolution was attempted" limitation. |
| Resolver emits incident observations | `l9.incident-observation/v1` (ADR-RESOLVER-031) | implemented, dormant, no caller until #118 | `delegation/incident.py`. |
| Intelligence groups observations into candidates | `l9.incident-candidate/v1` (ADR-INTEL-034) | library merged (#180), **no caller** until draft intelligence#181 | `incident.py`. |
| Review admission and active-review register | `l9.incident-review/v1` | **not provisioned**; reviewer authority is human and operator-owned | ADR-INTEL-034, PR Repair ADR-003. |
| PR Repair cites a reviewed diagnosis | ADR-003 | implemented, dormant | `pr_repair/delegation/incident.py`. |
| Shared observation key and pseudonym epoch | ADR-RESOLVER-031 identity scheme | **not provisioned** | ADR-RESOLVER-031 Consequences. |

### Open work found and reconciled

| PR | Branch | State | Disposition |
|---|---|---|---|
| l9-ci-debt-resolver#118 | `claude-code-mobile/ecstatic-rubin-34v0q4` | draft, idle since 2026-12-19 | Carried with credit onto this lane's branch. The history-only `.gitleaksignore` entry is dropped (see the commit). The CTO closes the draft. |
| l9-pr-repair#126 | same | draft, idle since 2026-12-19 | Carried with credit onto this lane's pr-repair branch. The CTO closes the draft. |
| l9-ci-debt-intelligence#181 | same | draft, idle since 2026-12-19 | Its incident-CLI commit `acd7723` is carried with credit. Its publication commit `2d6214c` (`publish-defense-pack.yml` empty-pack guard, `MANIFEST.sha256`, publication tests) is **outside this lane**: routed to INTEL-LEARNING. |
| l9-pr-repair#115 | `agent/l3-repair/cnv11-witness` | open, "DO NOT MERGE", 2026-12-12 | Predates ADR-002 and exercises PR Repair's own executor loop (T1). Superseded by the ADR-002 proposer witness below. Reported for the CTO to close. |

## Decisions recorded (lane-local)

- **D1. Carry, don't rebuild.** The three Wave 4 drafts already hold the missing callers. They are carried onto lane branches with credit rather than re-implemented (mandate: use existing machinery). The governance gate refuses cherry-picking another author's commits, so each draft's diff is three-way applied onto current main, reviewed, and committed by this lane with the original PR named.
- **D2. Stage 2 is witnessed in isolation, offline.** `scripts/witness/delegation_round_trip.sh` uses a synthetic workspace, the committed incident fixtures, and keys generated for the run and discarded with it. It touches no live PR and provisions no secret. CI runs it on dispatch only (`RESOLVER-P6 PR Repair Delegation`, job `round-trip-witness`). Both repositories are public, so the second checkout needs no credential.
- **D3. The remediation approval in the witness is a labelled fixture** (`witness-fixture-synthetic-workspace`) for a synthetic workspace. It is not, and is never reported as, a human approval of a real repair.
- **D4. Delegation stays `unsupported`.** ADR-RESOLVER-030 grants it only after stage 3. Only the reason text changes, because stage 1 made the old text untrue.

## U2 — evidence

Witness run, local, 2026-12-21. Revisions: resolver lane branch `0affd21` + working changes, pr-repair lane branch `bd7a2da`, intelligence lane branch `4a9ae5c`.

| Step | Result |
|---|---|
| Resolver `observe-incident` builds `l9.pr-repair-request/v1` and its observation | ok |
| l9-pr-repair `propose` signs `l9.pr-repair-proposal/v1` | ok |
| Foreign callback key | refused: "proposal callback signature is invalid"; nonce not spent |
| Edited after signing | refused: signature invalid; nonce not spent |
| Wrong scope (path outside the request) | refused: "the stored request does not match the local evidence" |
| Wrong head (evidence for another revision) | refused: "SDK snapshot does not match repository revision" |
| Valid proposal | accepted: delegation record `proposal_accepted`; `l9.remediation-plan/v1` written; workspace bytes unchanged |
| Replay of the accepted proposal | refused: "delegation record is already terminal" |
| Workspace moved since the request (second request) | refused: "proposal file hash mismatch". The nonce **is** spent; this is the resolver's pinned single-use design. |
| P3 re-entry (`remediate-offline`) | edit applied, validation rejected, rolled back. See F-2. |
| Second attempt of the same effective edit | refused: `repeated_or_empty_remediation`; workspace unchanged |

Native CI evidence: run `round-trip-witness` by dispatch. It takes no input: it runs the reviewed l9-pr-repair commit written in `.github/workflows/phase-6-pr-repair-delegation.yml`. To witness another l9-pr-repair revision, move that commit by pull request once the revision is on l9-pr-repair's main (`docs/specs/RES-WITNESS-CHECKOUT.md`, "Moving the pin"); before that, run the script locally.

## U3 — evidence

The same witness, step 8, with `INTELLIGENCE_CLI` set:
- the same failure observed in two distinct repositories gives two different repository pseudonyms and one equal `symptom`;
- l9-ci-debt-intelligence `group-incident-candidates` produces exactly one `l9.incident-candidate/v1` with two members;
- observations authenticated under a different key are refused ("observation integrity failure").

No review is created. A candidate is a proposal for review, never a diagnosis.

## Findings

| ID | Finding | Owner | Smallest unblocker |
|---|---|---|---|
| F-1 | `l9.pr-repair-request/v1` carries no evidence identity, but the converter accepts an operation only when it cites the SHA-256 of a local evidence id (`delegation/converter.py:75-84`). A delegate that sees only the request cannot produce an acceptable proposal. The resolver's own tests and this witness supply the hash out of band. | l9-ci-debt-resolver (contract owner) | **Closed 2026-12-22**: `l9.pr-repair-request/v2` carries `classification.evidence_id_hashes` (ADR-RESOLVER-030 Amendment 2). |
| F-2 | Every observation-backed request comes from a contract-linked classification (ADR-RESOLVER-031 requires a linked SDK contract). The resulting plan therefore carries `expected_contract_ids`, and P3 cannot observe a contract-id delta (`validation/service.py`, `CONTRACT_DELTA_UNOBSERVED`), so P3 fails closed. No delegated repair of such a failure can validate offline. | l9-ci-sdk (route SDK-EVAL-API) | An SDK contract-id analyzer, or an SDK-issued validation result. |
| F-3 | `resolver_capabilities()` does not conform to `schemas/resolver/resolver-capabilities.schema.json`. The schema fixes `phase` to `RESOLVER-P0` and sets `additionalProperties: false`; the document reports `RESOLVER-P6` and carries `delegation_status`. | l9-ci-debt-resolver | **Closed 2026-12-22**: `l9.resolver-capabilities/v2` (#125, carrying #121). |
| F-4 | The publication half of draft intelligence#181 (`2d6214c`) is still unpublished. | INTEL-LEARNING | That lane carries or drops it. |

## Exit conditions and X rows

| Item | Disposition |
|---|---|
| Proposer has no side effects; independent pushes off | **PASS**. pr-repair `tests/delegation/test_bounded_proposer.py::test_proposer_imports_no_mutation_machinery`; `pr-repair.yml` hard-codes `PR_FIX_ALLOW_PUSH: '0'` and `contents: read`. |
| Signed round trip; wrong-head, wrong-scope and invalid proposals refused | **PASS (isolated witness)**, U2 table above. |
| Chosen edit validated, applied through the authorized path, rerun and verified | **BLOCKED** by F-2 for contract-linked failures, owner l9-ci-sdk. A live repair branch and rerun also needs founder approval (live PR mutation). |
| Repeated or no-progress edits suppressed | **PASS**, witness step 7 and resolver `tests/remediation/test_retry_guard.py`. |
| Resolver alone sends the terminal outcome; durable readback | **Resolver side PASS by construction**: only `l9-ci-debt-resolver` builds `l9.intelligence-feedback-event/v1`; PR Repair holds `PR_Repair_terminal_state_authority: false`. A repair-outcome event with readback is **BLOCKED**: no live repair has run (approval plus F-2). |
| Retire PR Repair executor, verifier and push path, then enable delegation | **NOT STARTED**: stage 3, gated on stage 2's native CI evidence. Enabling delegation in a deployed runtime needs founder approval. |
| Delegation status truthful | **PASS** after this change: still `unsupported`; reason states the stage. |
| X03 Core → Resolver → Intelligence | Resolver semantics **PASS**: observed-only events are `new_failure` with a "no resolution was attempted" limitation, never success. Durable C1 readback is U1 (INTEL-LEARNING). |
| X04 Resolver ↔ PR Repair | **PARTIAL**: isolated round trip PASS; validated repair BLOCKED (F-2); live trip needs approval. |
| X05 Independent evidence | Resolver validation is local and not an admission. No receipt here qualifies a new enforced action. Exact-head binding is enforced (wrong-head refused). **No new enforced action**, so nothing to qualify. |
| X06 Shared diagnosis | **PARTIAL**: two-repository candidate PASS (witness step 8). Review admission, active-review register and shared key epoch are **BLOCKED** (human reviewer authority and secret provisioning need the founder). Citation refusals are covered by pr-repair `tests/delegation/test_incident_reference.py`. |
| X12 Integration and governance | One repair authority is preserved: PR Repair grants all false; resolver holds mutation and terminal state. `make pr` is untouched. No other lane's files are touched. |

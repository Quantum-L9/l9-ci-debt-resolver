# ADR-RESOLVER-030: PR_Repair becomes the bounded proposer (exit 1)
- Status: Accepted
- Date: 2026-12-16
- Decision owner: repository owner (CI-constellation integration plan of
  2026-12-16, decision 2: "PR Repair as a bounded proposer")
- Refines: ADR-RESOLVER-025; resolves the open choice in `docs/repair-authority-v0.1.md`
## Decision
Of the two exits `docs/repair-authority-v0.1.md` allows, exit 1 is taken:
`l9-pr-repair` becomes the bounded proposer behind `l9.pr-repair-request/v1` and
`l9.pr-repair-proposal/v1`. Delegation is not retired, and these contracts are not
withdrawn.

The transition is staged:
1. `l9-pr-repair` implements the request -> proposal path, proposal-only, with its
   push path still off (`contents: read`, `PR_FIX_ALLOW_PUSH '0'`). Its own executor
   stays until one round trip is proven.
2. One round trip is proven: a request this resolver built is answered by a
   schema-valid, signed proposal that this resolver verifies and re-enters through
   P3 (ADR-RESOLVER-028).
3. `l9-pr-repair` then removes its executor, verification and push path. Only then
   does `delegation_status` move to `supported` and the capability grant return to
   `true`.
## Consequences
- Until step 3, `resolver_capabilities()` keeps reporting
  `PR_Repair_delegation: false`, `delegation_status: unsupported`, and the file and
  HTTPS transports as inert. `tests/activation/test_runtime_services.py` still holds
  that, unchanged: a decision is not a delivered capability.
- `tests/fixtures/delegation/pr-repair-request.recorded.json` is a recorded request
  from `build_pr_repair_request`, for the delegate's cross-repository witness.
- ADR-RESOLVER-025 to 028 stand unchanged: the delegate proposes, never concludes;
  paths are tokenized; callbacks are signed and single-use; proposals re-enter P3.

## Amendment 1 (2026-12-22): stage 3 no longer requires retiring PR_Repair's loop

- Decision owner: repository owner. Two recorded decisions: FO-22 (2026-12-21,
  "retire nothing in l9-pr-repair"; PR Repair ADR-002 stage 3 stopped) and D3 of
  campaign CI-INTELLIGENCE-LOOP-CONVERGENCE-01 (2026-12-22, "also pursue
  delegation": enable it without retiring PR_Repair's legacy loop).
- Status of delegation today: unchanged. `PR_Repair_delegation` stays `false`
  and `delegation_status` stays `unsupported`. This amendment changes the
  condition for moving them, not their current value.

Step 3 as written made delegation depend on `l9-pr-repair` removing its
executor, verification and push path. FO-22 stopped that removal, which left
delegation with no reachable exit. Step 3 is replaced by:

3. `delegation_status` moves to `supported`, and the grant returns to `true`,
   only when all of these are witnessed on the current mains of both
   repositories:
   - **A signed round trip on the deployed path.** A request this resolver
     built for a real, eligible finding is answered by a signed proposal that
     this resolver verifies, re-enters through P3 (ADR-RESOLVER-028) and
     concludes with a terminal outcome this resolver emits. The isolated
     witness of step 2 does not satisfy this.
   - **PR_Repair's own loop is inert on that path.** `PR_REPAIR_ENABLED` unset,
     `dry_run` at its default, `PR_FIX_ALLOW_PUSH: '0'`. This resolver stays
     the only executor, verifier and terminal-outcome authority; ADR-RESOLVER-025
     to 028 stand unchanged.
   - **The request contract is sufficient and enforced.** The request carries
     the evidence identity `convert_proposal_to_remediation_plan` requires, and
     the request's `maximum_changed_lines` is enforced when a proposal is
     accepted.

Open against that condition on 2026-12-22:

- No round trip on the deployed path is witnessed. A live signed round trip
  needs the callback key provisioned in the secret store (owner action).
- A *validated* repair is still not reachable for an observation-backed plan:
  P3 cannot observe a contract-id delta (REPAIR-LOOP finding F-2, route
  SDK-EVAL-API, owner l9-ci-sdk).
- The request contract does not yet carry evidence identity (REPAIR-LOOP
  finding F-1). It needs a versioned request contract in both repositories.
  Closed by Amendment 2.
- `maximum_changed_lines` is enforced at acceptance as of this amendment.

## Amendment 2 (2026-12-22): the request states the evidence a proposal must cite

- Decision owner: repository owner (plan W5a and decision D3 of campaign
  CI-INTELLIGENCE-LOOP-CONVERGENCE-01, approved 2026-12-22).
- Status of delegation: unchanged, `unsupported`.

`l9.pr-repair-request/v1` never told the delegate which evidence it was about,
while `convert_proposal_to_remediation_plan` accepts an operation only when it
cites the SHA-256 of a local evidence identity. A delegate that sees only the
request could not produce an acceptable proposal; the isolated witness passed
because the hash was handed to it on the side.

`l9.pr-repair-request/v2` replaces v1:

- `classification.evidence_id_hashes` (required, at least one) carries those
  digests. They are digests of opaque identities, and the proposal contract
  already carried them back, so the privacy boundary is unchanged.
- The evidence is part of the request identity. Since fingerprint version 2 one
  failure keeps one fingerprint across runs, so without it two runs would share
  a request id and an idempotency key while asking for different citations.
- `maximum_changed_lines` stays the resolver's to count. The delegate receives
  no original text, so it cannot; the schema says so.

v1 is withdrawn, not kept beside v2: nothing deployed builds, stores or answers
one. `l9.pr-repair-proposal/v1` is unchanged. The witness reads the token and
the evidence hash from the request, and shows that `l9-pr-repair` refuses to
sign an operation citing evidence the request does not state.

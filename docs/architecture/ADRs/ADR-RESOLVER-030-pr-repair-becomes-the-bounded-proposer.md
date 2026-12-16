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

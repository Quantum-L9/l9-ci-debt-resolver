# Repair authority in constellation v0.1

## The decision

| System | v0.1 role |
|---|---|
| `l9-ci-debt-resolver` | The debt pipeline's repair planner and local applier. Sole repair authority. |
| `PR_Repair` | A standalone pull-request assistant. Not part of the debt pipeline. |

Resolver → PR_Repair delegation is **unsupported** in v0.1.

## Why

This repository defines a careful delegation boundary in
`l9.pr-repair-request/v1` and `l9.pr-repair-proposal/v1`. It is not a sketch:
paths are pseudonymised to `path_<sha256>` tokens, constraints pin
`remote_authority_granted` to `false`, `protected_paths_enforced` and
`validation_required` to `true`, and the proposal `status` enum admits only
`proposed` or `unsupported` — a delegate may propose, never conclude. The
resolver then re-verifies `expected_file_sha256` and `expected_text_sha256`
before applying anything.

When this was decided the protocol had no delegate: neither contract token
appeared in `PR_Repair` or in any other repository in the constellation. (It has
one since 2026-12-16; see the stage status below.) `PR_Repair` instead ran a parallel loop with its own finding
model, clustering, classification, approval gate, protected-path policy,
worktree isolation, patch generator, patch applier, verification, learning, and
rollback.

Two systems each built as the organisation's repair owner is a resolvable
problem only if someone resolves it. v0.1 resolves it by scope rather than by
integration: the resolver keeps debt-pipeline repair, and `PR_Repair` is
documented as a separate product. Nothing is deleted on either side.

## What this repository asserts

`resolver_capabilities()` reports `PR_Repair_delegation: false` and carries a
`delegation_status` block naming the two unimplemented contracts. The file and
HTTPS delegation transports remain implemented and tested — they are real code
— and are listed there as `inert_transports`, because a transport with no
delegate on the far end carries nothing.

`tests/activation/test_runtime_services.py` holds this: no PR_Repair authority
grant may be true, every transport must be declared inert, and the delegation
status must stay `unsupported`.

## What would change the decision

Either outcome is acceptable; leaving both systems claiming repair ownership is
not.

1. **`PR_Repair` becomes a bounded proposer.** It implements
   `l9.pr-repair-request/v1` and `l9.pr-repair-proposal/v1` and drops its own
   executor, verification, and push path. `delegation_status` then moves to
   `supported` and the capability grant returns to `true`.
2. **Delegation is retired.** If `PR_Repair` stays independent, this
   repository's delegation phase is removed rather than left dormant, and these
   contracts are withdrawn.

Until one of those happens, the delegation code stays in place and reports
itself unavailable — which is accurate, and cheaper to reverse than a deletion.

## Decision taken (2026-12-16)

Exit 1 is taken: `PR_Repair` becomes the bounded proposer
([ADR-RESOLVER-030](architecture/ADRs/ADR-RESOLVER-030-pr-repair-becomes-the-bounded-proposer.md)).
The transition is staged. `PR_Repair` first implements the request -> proposal
path with its push path still off; one round trip is then proven; only after its
executor, verification and push path are removed does `delegation_status` move to
`supported`. Until then this repository keeps reporting delegation
`unsupported` and its transports inert, as above.

## Stage status (2026-12-21, REPAIR-LOOP lane)

1. **Stage 1, done.** l9-pr-repair #124 shipped the proposer with push off.
2. **Stage 2, witnessed in isolation.** `scripts/witness/delegation_round_trip.sh`
   (CI: `RESOLVER-P6 PR Repair Delegation`, job `round-trip-witness`, dispatch
   only) runs a request built here through l9-pr-repair's own `propose` command
   and back through `accept-proposal` and P3, and checks seven refusals:
   foreign signature, edit after signing, wrong scope, wrong head, moved
   workspace, replay, and a repeated effective edit. P3 re-entry is proven. A
   *validated* repair is not, because every observation-backed plan expects a
   contract id and P3 cannot observe a contract-id delta (route SDK-EVAL-API).
   It fails closed and rolls back. See
   `docs/campaigns/ci-learning-mesh/REPAIR-LOOP.md`, finding F-2.
3. **Stage 3, amended and not met.** ADR-RESOLVER-030 Amendment 1 (2026-12-22)
   no longer requires PR_Repair to remove its executor, verification and push
   path (owner decisions FO-22 and D3). It requires a signed round trip
   witnessed on the deployed path, PR_Repair's own loop shown inert on it, and
   a request contract that carries evidence identity. The third is met since
   `l9.pr-repair-request/v2` (Amendment 2, 2026-12-22). The first two are not
   witnessed, so `delegation_status` stays `unsupported`, and its `reason`
   field says so.

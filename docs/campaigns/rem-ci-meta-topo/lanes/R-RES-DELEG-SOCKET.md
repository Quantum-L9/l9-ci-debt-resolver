# R-RES-DELEG-SOCKET: retry unwrapped socket errors in PR_Repair delegation

Brief-SHA256: c4ce833b0623617d794697332a3059b1828a27ea9cb3806043df054cc30385e1

Campaign `rem-ci-meta-topo`, lane R-RES (Quantum-L9/l9-ci-debt-resolver).
Focus: repair containment, specifically the delegation of a bounded repair to
PR_Repair.

This is the third sibling of R-RES-FEEDBACK-SOCKET (#105) and R-RES-ACQ-SOCKET
(#106). Revalidating the 2026-12-09 feedback dead letters found the same defect
class in each HTTPS transport. The rule is one bounded change per PR, so this
transport is its own PR.

## Defect

`urllib.request.urlopen` wraps an `OSError` raised while it *sends* the request
in `URLError` (CPython `urllib/request.py`, `AbstractHTTPHandler.do_open`). It
does not wrap errors raised by `h.getresponse()` or later while the body is
read. Those reach `HTTPSPRRepairTransport._deliver_sync`
(`src/l9_debt_resolver/delegation/http_transport.py`) raw:

- `TimeoutError` (read timeout);
- `ConnectionResetError` (peer reset);
- `http.client.RemoteDisconnected`;
- `http.client.BadStatusLine`;
- `http.client.IncompleteRead`.

The transport mapped only `HTTPError` and `URLError`.
`PRRepairDelegationService.submit` catches only `DelegationPermanentError` and
`DelegationRetryableError`. So one slow or reset PR_Repair response did three
things:

- It was not retried, although `URLError` is retried.
- It was not dead-lettered: the record got no `delegation_delivery_failed`
  terminal state.
- It escaped `submit` as an unclassified exception and left the ledger record
  in its pre-delivery state.

**Root cause:** the error classification in `HTTPSPRRepairTransport`, the
upstream owner of the mapping from transport failure to delegation error.

## Fix

Any remaining `OSError` or `http.client.HTTPException` now raises
`DelegationRetryableError`, the mapping `URLError` already had. The clause comes
after the `HTTPError` and `URLError` clauses, which are both `OSError`
subclasses, so their handling is unchanged. Nothing else changes: the retry
count, the backoff, the ledger states, the request schema, the callback handling
and the PR_Repair contract.

Paths:

- `src/l9_debt_resolver/delegation/http_transport.py`
- `tests/resilience/test_delegation_transport_socket_errors.py` (new)
- this spec

## Acceptance criteria

- Reproduced at base: `tests/resilience/test_delegation_transport_socket_errors.py`
  fails at base `07ce748a` with 10 failed.
- It passes at the PR head. No existing test, assertion or coverage is removed,
  skipped or weakened.
- Nearest group: `tests/resilience`, `tests/activation` and `tests/delegation`,
  133 passed. `ruff check`, `ruff format --check` and `mypy src` are clean.
- The fix sits in the delegation HTTPS transport and touches only the paths
  named above.
- Every check on the PR head is green; the evidence is on the PR.
- Downstream consumers: the change is internal to the resolver and affects only
  which exception `deliver()` raises. PR_Repair (Quantum-L9/l9-pr-repair)
  receives the same request with the same `Idempotency-Key` on a retry, as
  it already does after a `URLError` or a retryable status. The transport
  treats an HTTP 409 reply as success (`SUCCESS` set). Whether PR_Repair
  deduplicates a repeated key server-side was not verified from this
  repository, and this change does not alter that behaviour. Nothing touches
  l9-pr-repair's L3 mutation-scope paths.

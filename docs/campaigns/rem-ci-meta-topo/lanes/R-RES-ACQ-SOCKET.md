# R-RES-ACQ-SOCKET: retry unwrapped socket errors in failure acquisition

Brief-SHA256: c4ce833b0623617d794697332a3059b1828a27ea9cb3806043df054cc30385e1

Campaign `rem-ci-meta-topo`, lane R-RES (Quantum-L9/l9-ci-debt-resolver).
Focus: failure acquisition. This is a sibling of R-RES-FEEDBACK-SOCKET (#105).
Both were found while revalidating the 2026-12-09 feedback dead letters, which
were classified external there. It is one bounded change per PR, so this one
is separate.

## Defect

`urllib.request.urlopen` wraps an `OSError` raised while it *sends* the request
in `URLError` (CPython `urllib/request.py`, `AbstractHTTPHandler.do_open`). It
does not wrap errors raised by `h.getresponse()` or later while the body is
read. Those reach `GitHubTransport._request`
(`src/l9_debt_resolver/providers/github/transport.py`) raw:

- `TimeoutError`, a read timeout;
- `ConnectionResetError`, a peer reset;
- `http.client.RemoteDisconnected`;
- `http.client.BadStatusLine`;
- `http.client.IncompleteRead`.

The transport mapped only `HTTPError` and `URLError`. `with_retry`
(`src/l9_debt_resolver/acquisition/retry.py`) retries only `RetrySignal`, so a
single slow or reset response from the GitHub API:

- was never retried, although `URLError` (connect failure) is retried under the
  bounded `RetryPolicy`;
- aborted acquisition of the failed run's logs with an unclassified exception
  instead of `RetryExhaustedError`.

**Root cause:** the error classification in `GitHubTransport._request`, the
upstream owner of the mapping from transport failure to retry signal.

## Fix

Any remaining `OSError` or `http.client.HTTPException` now raises
`RetrySignal(status=503)`, the mapping `URLError` already had. The clause comes
after the `HTTPError` and `URLError` clauses (both are `OSError` subclasses),
so their handling is unchanged. Nothing else changes: `RetryPolicy`, backoff,
the authentication and authorization mapping, and the redirect policy.

Paths:

- `src/l9_debt_resolver/providers/github/transport.py`
- `tests/resilience/test_acquisition_transport_socket_errors.py` (new)
- this spec

## Acceptance criteria

- **Reproduced at base.** The test file
  `tests/resilience/test_acquisition_transport_socket_errors.py` fails at base
  `07ce748a` (10 failed). The transient cases are not retried, and the
  persistent cases escape as raw exceptions instead of `RetryExhaustedError`
  after the policy's attempts.
- **Passes at head.** The same file passes at the PR head. No existing test,
  assertion or coverage is removed, skipped or weakened.
- **Nearest group.** `tests/resilience`, `tests/activation`,
  `tests/acquisition` and `tests/providers`: 186 passed. `ruff check`,
  `ruff format --check` and `mypy src` are clean.
- **Upstream owner.** The fix sits in the GitHub provider transport and touches
  only the paths named above.
- **Checks.** Every check on the PR head is green (evidenced on the PR).
- **Downstream consumers.** The change is internal: which exception
  `get_bytes` / `get_json` raise. These errors now surface as the
  `RetryExhaustedError` that callers already receive for a persistent
  `URLError`. No contract, schema or public interface changes.

## Related finding, not in this PR

`src/l9_debt_resolver/delegation/http_transport.py` (the PR_Repair delegation
transport) has the same `URLError`-only gap. It is reported to the CTO
separately, because delegation is repair containment and touches a different
consumer.

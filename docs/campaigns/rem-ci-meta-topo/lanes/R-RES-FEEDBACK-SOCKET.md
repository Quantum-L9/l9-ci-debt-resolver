# R-RES-FEEDBACK-SOCKET: classify unwrapped socket errors in feedback delivery

Brief-SHA256: c4ce833b0623617d794697332a3059b1828a27ea9cb3806043df054cc30385e1

Campaign `rem-ci-meta-topo`, lane R-RES (Quantum-L9/l9-ci-debt-resolver).
Focus: failure acquisition and feedback delivery.

## Seed finding and its classification

Seed: the RESOLVER Feedback Listener in Quantum-L9/l9-ci-debt-intelligence
dead-lettered every delivery between 2026-12-09 00:55Z and 02:55Z.

- Example: run 48216949782, job 148007092108, resolver ref `0e392ae5`.
- The receipt reads `status: dead_letter`, `attempt_count: 5`,
  `provider_status: null`, `limitations: ["retry_attempts_exhausted"]`.

Classification: **external** (the feedback endpoint was unreachable). The
evidence:

- `provider_status` is null on every attempt. The transport sets a status only
  from an HTTP response, so no attempt received one: each failure was a
  `URLError`, the transport's "endpoint is unavailable" path.
- Every sampled run spends the same 166–169 s between the start of
  `Publish feedback` and its receipt: jobs for runs 48200456613, 48213641816,
  48215796187 and 48216949782.
- That interval is five connection attempts at the transport's 30 s timeout
  (`timeout_seconds=30.0`) plus about 15 s of backoff (1 + 2 + 4 + 8 s from
  `initial_delay_seconds=1.0`).
- The same listener published to the same endpoint with HTTP 201 on
  2026-12-04 (Intelligence `docs/evidence/INT-LIVE-REPEAT-2026-12-09.md`). Its
  failures stop after 02:55Z: every later listener run is `skipped` because no
  watched workflow failed.

The resolver behaved as designed: it retried, backed off, then dead-lettered
with the provider status it never received. The retry policy, timeout and the
dead-letter record are not defects. The cause of the outage lies outside this
repository and is UNKNOWN from here.

## Defect found while revalidating

`urllib.request.urlopen` wraps an `OSError` raised while it *sends* the request
in `URLError` (CPython `urllib/request.py`, `AbstractHTTPHandler.do_open`). It
does not wrap errors raised by `h.getresponse()` or later while the body is
read. Those errors reach `HTTPSFeedbackTransport._deliver_sync` raw:

- `TimeoutError`, a read timeout;
- `ConnectionResetError`, a peer reset;
- `http.client.RemoteDisconnected`;
- `http.client.BadStatusLine`;
- `http.client.IncompleteRead`.

The transport caught only `HTTPError` and `URLError`, and
`FeedbackDeliveryService._deliver_record` catches only
`PermanentDeliveryError` and `RetryableDeliveryError`. Such an error therefore:

- escaped the retry policy, so one slow or reset response was never retried;
- aborted `publish` with a traceback instead of a receipt;
- left the outbox record in state `delivering`, with no receipt and no dead
  letter.

**Root cause:** the error classification in
`src/l9_debt_resolver/feedback/http_transport.py`, the upstream owner of the
mapping from transport failure to delivery error.

## Fix

`HTTPSFeedbackTransport._deliver_sync` now classifies any remaining `OSError`
or `http.client.HTTPException` as `RetryableDeliveryError` with no status code.
The `except` clause comes after the `HTTPError` and `URLError` clauses (both are
`OSError` subclasses), so their handling is unchanged.

Nothing else changes: the retry policy, timeouts, receipts, the schema and the
feedback contract. A persistent connection failure now ends exactly as an
unreachable endpoint does: `dead_letter`, `retry_attempts_exhausted`,
`provider_status: null`.

Paths:

- `src/l9_debt_resolver/feedback/http_transport.py`
- `tests/resilience/test_feedback_transport_socket_errors.py` (new)
- this spec

## Acceptance criteria

- **Reproduced at base.** The test file
  `tests/resilience/test_feedback_transport_socket_errors.py` fails at base
  `07ce748a` (10 failed: the raw exceptions escape `deliver()` and `submit()`).
- **Passes at head.** The same file passes at the PR head. No existing test,
  assertion or coverage is removed, skipped or weakened.
- **Nearest group.** `tests/resilience`, `tests/feedback` and
  `tests/activation/test_http_transports.py`: 189 passed. `ruff check`,
  `ruff format --check` and `mypy src` are clean.
- **Idempotent retry (CTO R-24, L24 learning loop).** A delivery retried after
  a socket error re-sends the same event: the same `Idempotency-Key`, a
  byte-identical body (same SHA-256 content hash) and the same
  `feedback_event_id`, so ingest de-duplicates instead of recording a second
  event. Two tests cover this:
  - `test_retry_after_socket_error_resends_identical_event` drives the
    in-memory retry loop: one socket error, then a 201.
  - `test_drained_retry_resends_identical_event` covers `drain()`, which
    reloads the record from the outbox on disk.

  Both pass, and no difference was found, so no product change was needed.
- **Upstream owner.** The fix sits in the feedback HTTPS transport and touches
  only the paths named above.
- **Checks.** Every check on the PR head is green (evidenced on the PR).
- **Downstream consumers.** The changed behaviour is internal to the resolver:
  which exceptions `deliver()` raises. No public contract changes, and the
  feedback event and receipt schemas are untouched (the contract is frozen).
  - The one caller, the reusable `.github/workflows/resolver-feedback.yml`
    used by consumer listeners such as l9-ci-debt-intelligence's, now receives
    a dead-letter receipt where it used to receive a traceback. Its
    `[ "${failed}" -eq 0 ]` gate treats both as a failed publish, so its
    outcome is the same.

## Related findings, not in this PR (one bounded change per PR)

`src/l9_debt_resolver/delegation/http_transport.py` (line ~101) and
`src/l9_debt_resolver/providers/github/transport.py` (line ~192) have the same
`URLError`-only classification gap. Each is reported to the CTO as its own
finding.

# Delegation fixtures

`pr-repair-request.recorded.json` is one `l9.pr-repair-request/v2` document produced by
`l9_debt_resolver.delegation.builder.build_pr_repair_request` through the
`tests/activation/test_builders_and_converter.py::_delegation_setup` pipeline
(repository `Quantum-L9/example`, allowed path `src/app.py`, test pseudonym and
path-token keys), recorded on 2026-12-22 for
version 2 of the contract (first recorded on 2026-12-16 for version 1). The builder draws a fresh nonce and the
current time, so the bytes are a recorded instance, not a regenerable output; its
timestamps are past, so a consumer that enforces `expires_at` must use an injected
clock. It is the request a delegate (l9-pr-repair, ADR-RESOLVER-030) answers in its
cross-repository witness. Nothing in it identifies a real repository or path: both
are keyed HMAC pseudonyms.

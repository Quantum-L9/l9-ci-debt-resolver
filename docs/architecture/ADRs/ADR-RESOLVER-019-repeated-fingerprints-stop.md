# ADR-RESOLVER-019: Repeated failure fingerprints stop the loop
- Status: Accepted
- Phase: RESOLVER-P4
## Decision
When a rerun produces the same failure fingerprint, the attempt terminates as
`repeated_failure`.
The resolver does not perform unbounded speculative retries.

## Amendment (2026-12-22): what the fingerprint is made of

The decision above could not fire. The fingerprint hashed the raw job log and
the SDK finding ids. A job log carries timestamps and a finding id is bound to
its snapshot, so every run of one failure produced a new fingerprint: the 56
Resolver records in Intelligence's staging snapshot `snapshot-293b0783f1f1`
held 56 distinct fingerprints, and `repeated_failure` was unreachable.

Fingerprint version 2 (`classification.engine.FAILURE_FINGERPRINT_VERSION`) is
built only from what survives a rerun:

- the classified category;
- the normalised failed command;
- the matched signal names and their sources;
- the correlated entity ids and contract ids;
- the rule ids of the correlated findings, in place of their finding ids.

The version is part of the hashed material, so a version 1 and a version 2
fingerprint never compare equal. The wire form is unchanged
(`^failure_[0-9a-f]{64}$`). Consumers tell the two apart by
`resolver_version`: version 2 starts with the first release after 0.7.0.

Two failures that agree on every member above are one failure. That is coarser
than a log hash and it errs toward stopping: a rerun that fails the same way
terminates as `repeated_failure` (ADR-RESOLVER-020 still bounds attempts).

Because the fingerprint no longer changes between runs, the feedback event
identity now names the occurrence itself (ADR-RESOLVER-024, amended the same
day).

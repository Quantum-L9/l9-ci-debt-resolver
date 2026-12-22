# ADR-RESOLVER-024: Feedback delivery is idempotent
- Status: Accepted
- Phase: RESOLVER-P5
## Decision
Event identity and idempotency keys are deterministic for a resolution outcome.
HTTP 409 is treated as successful duplicate acknowledgement.

## Amendment (2026-12-22): the event identity names the occurrence

With a run-stable failure fingerprint (ADR-RESOLVER-019, amended the same
day), the event identity must separate occurrences itself. It now also hashes
the evidence ids of the classification. An evidence id names one run, one job
and one log, so:

- the same failure on two runs is two events that share one fingerprint;
- two jobs of one run are two events, so a central run that evaluates one
  subject per job never has two subjects' failures merged into one event;
- a rebuild from the same evidence is still the same event.

Before this amendment two jobs shared an event id only when their raw logs
were byte-identical, which a real job log never is. Every observed job was
already one event in practice; that is now the stated grain. Whether several
observations of one fingerprint inside one run count once or more is the
consumer's counting policy, not the producer's identity.

The schema also accepts `correlation.canonical_rule_ids`: the SDK canonical
rule ids of the correlated findings. Finding ids are snapshot-bound and cannot
attribute an outcome to a rule across revisions. The list stays off the wire
until the consumer confirms it (`feedback.emission.FeedbackEmissionPolicy`).

Not in this amendment: naming the evaluated subject of a central run on the
event. `repository_pseudonym` stays the execution identity (operator decision
FW-D7: the subject never replaces it).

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

## Amendment (2026-12-23): the event can name the evaluated subject

On the first night with run-stable fingerprints, all thirteen failure events
named one repository: Core, which ran the jobs. Nine of them were findings of
nine different repositories. A consumer that asks where a failure recurs saw one
repository failing nine times.

FW-D7 keeps the two identities distinct and explicit, so the event gets a second
field, `subject_pseudonym`, and `repository_pseudonym` keeps its meaning. The
value is the explicit subject acquisition records from the job's log, under the
same key, so it equals the pseudonym that repository's finding bundles carry. A
job whose evidence names no subject, such as Core's full-suite jobs today, has no
such field: nothing is inferred from a job name.

It is not part of the event identity, which the evidence ids already settle. It
stays off the wire until the deployed consumer reads it. A consumer that ignored
it would file the failure under the wrong repository for good, because it keeps
only a digest of the event.

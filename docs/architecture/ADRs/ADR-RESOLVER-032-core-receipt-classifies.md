# ADR-RESOLVER-032: Core's Analyze receipt is an explicit classification signal
- Status: Accepted
- Phase: RES-RECEIPT-CLASSIFY (2026-12-29)
## Decision
When an acquired run carries a valid Core Analyze receipt
(`l9.core-analyze-receipt/v4`) for its one failed job, classification reads it
as an explicit signal, source `core_receipt`, weight 0.70. The receipt decides
the candidate categories; failed-log signals add to a candidate and cannot
outvote it, and a disagreement is recorded as a limitation. One further rule,
`credential_precondition`, classifies a job that stopped at a credential gate
before doing its work as `infrastructure`, from the failed step GitHub reports
(source `failed_step`) or from an error annotation in the failed log.
`failed_log`, `core_receipt` and `failed_step` are the explicit sources: a
category resting on none of them stays `unsupported`. Mapping, reduction and
evidence: `docs/specs/RES-RECEIPT-CLASSIFY.md`.
## Rationale
The first harvest of failed pull-request runs (2026-12-29) classified four of
four as `unsupported` or low confidence, because classification read log
phrases only. Core already records, per job, which phase failed and what kind
of failure it was. That record is the producer's own statement, not an
inference from text.
## Consequences
- ADR-RESOLVER-001 and ADR-RESOLVER-011 stand: classification still requires
  the complete current failed log, and a receipt is bound only to the run and
  attempt it names. A missing, unreadable or foreign receipt contributes
  nothing.
- ADR-RESOLVER-012 stands. Remediation eligibility above `unsupported` still
  requires a failed-log tool signature: a receipt alone classifies and
  authorizes no repair.
- ADR-RESOLVER-019 stands. `core_receipt` signals are no part of the failure
  fingerprint.
- ADR-RESOLVER-029 stands. An omission-gate failure is attributed there and is
  given no category here.
- The receipt is reduced to closed-vocabulary facts before it is recorded
  (ADR-RESOLVER-005). No contract version changes.
- The job name is never read (AGENTS.md: no classification from job names).

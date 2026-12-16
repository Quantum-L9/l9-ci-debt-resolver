# ADR-RESOLVER-029: Core tool defects are attributed from Core's receipt
- Status: Accepted
- Phase: CI-CONVERGENCE-2026-12-13 (CI-B05, MC-A309; follow-on to W1, MC-A242)
## Decision
The resolver attributes a CI failure to Core only from Core's own Analyze
receipt (`l9.core-analyze-receipt/v4`), never from a job log. One rule:
when the scope tool authoritatively selected a scoped test set
(`selected_suite.selection: authoritative`, `action: scoped`) and Core's runner
did not collect at least one selected test (`completeness.status: omitted`,
`complete: false`, `missing >= 1`, `verdict.omission_gate: fails`), the failure
is a `core_tool_defect` owned by `Quantum-L9/l9-ci-core` at the receipt's
`core_sha`. The record is `l9.owner-attribution/v1`
(`schemas/resolver/owner-attribution.schema.json`), produced by
`l9_debt_resolver.ownership.attribute_core_receipt`.
## Rationale
CI-CONVERGENCE W1 (Cursor-Governance#2139) fed Cursor-Governance run
49619495557 through acquisition. The acquisition bound the subject to the run's
`head_sha`, recorded no owner, and the classification schema has no owner field
and no Core category. The failure was Core's: a selected test that Core's
collection ignored (fixed by l9-ci-core #621). Under an authoritative
selection the selected set is Core's decision, so a selected test that Core
did not collect is Core's selection and collection disagreeing. The receipt
names the exact Core revision that ran (`core_sha`), and it binds the revision
Core tested (`tested_revision`), not the run's `head_sha`.
## Consequences
- Unscoped, non-authoritative and empty selections, complete collections,
  and omission gates that did not fail are not attributed.
- The owner revision comes only from `core_sha`. A receipt without it fails
  closed.
- Every attribution states its limitation: the receipt records that selected
  tests were not collected but not why. A consumer-side import or collection
  error in a selected test file would present the same receipt facts.
- This is attribution, not root-cause classification. Classification still
  requires current SDK knowledge for the subject revision (ADR-RESOLVER-009,
  ADR-RESOLVER-011) and is not performed or implied. Nothing becomes blocking.

## Entry point (2026-12-16)

`l9-debt-resolver attribute-core-receipt <receipt.json> [--output PATH]` is the
consumer entry point. It emits the record `attribute_core_receipt` produces,
validated against `schemas/resolver/owner-attribution.schema.json`. A receipt
that supports no attribution writes nothing and says so on stderr (exit 0); a
receipt the adapter cannot read exits non-zero. The intended first consumer is
Core's PR-path receipt listener (l9-ci-core M130 seam 2), which records the
attribution in shadow; nothing in this repository consumes it.

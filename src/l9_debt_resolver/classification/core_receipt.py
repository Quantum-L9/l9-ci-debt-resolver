"""Classification signals from Core's Analyze receipt (RES-RECEIPT-CLASSIFY).

The receipt is Core's own structured record of what the failed job did
(`l9.core-analyze-receipt/v4`). Acquisition reduces it to closed-vocabulary
facts (`acquisition.core_receipt`) and records them in
`evidence.artifact_provenance.core_receipt`. This module maps those facts to
the existing category vocabulary. It reads nothing else and guesses nothing: a
missing or unreadable block yields no signal and no limitation.

Mapping (ADR-RESOLVER-032)
--------------------------
The receipt must record its own job as failed. Then, first match:

* `verdict.omission_gate: fails`: none. A Core selection defect, attributed
  by ADR-RESOLVER-029.
* `verdict.failure_kind: infrastructure`: `infrastructure`.
* `verdict.failure_kind: contract`: `configuration`.
* Exactly one phase `fail` whose pytest sessions recorded a failed or errored
  test: `test_failure`.
* Exactly one phase `fail`, by name: `test` and `test-fast` are
  `test_failure`; `setup` is `dependency`; `validate` is `configuration`;
  `check` is `lint_failure` and `type_failure`, half the weight each.
* Anything else: none.

The receipt names no failed command, so `check` cannot be told apart here: both
candidates are kept at half weight and a failed-log tool signature decides. With
none the engine's tie rule answers `unsupported`.

A phase Core stopped at its ceiling, a test phase left to the nightly and a
receipt whose verification passed while the job failed are not failures of the
change: they add a limitation and no category.
"""

from __future__ import annotations

from typing import Any

from l9_debt_resolver.acquisition.core_receipt import (
    PROVENANCE_KEY,
    TEST_PHASES,
    parse_core_receipt_facts,
)

from .models import ClassificationSignal

RECEIPT_SOURCE = "core_receipt"
#: Decides alone at the `medium` confidence bucket (0.70), the lowest score
#: ADR-RESOLVER-012 calls more than unsupported.
RECEIPT_WEIGHT = 0.70

LIMITATION_OMISSION = (
    "Core receipt: the omission gate failed the job; a Core selection defect "
    "is attributed by owner attribution, not classified here"
)
LIMITATION_VERIFICATION_PASSED = (
    "Core receipt: repository verification did not fail; the job failed "
    "outside its phases"
)
LIMITATION_NO_SINGLE_PHASE = (
    "Core receipt: no single failed phase is recorded; the receipt names no category"
)
LIMITATION_UNMAPPED_PHASE = (
    "Core receipt: the failed phase is not one of Core's facade phases"
)
LIMITATION_CHECK_AMBIGUOUS = (
    "Core receipt: the check phase failed and the receipt names no tool; "
    "lint_failure and type_failure are both candidates"
)
LIMITATION_CEILING = (
    "Core receipt: a phase was stopped at its ceiling and left to the nightly; "
    "a stop is not a failure of the change"
)
LIMITATION_DEFERRED = (
    "Core receipt: the test phase was left to the nightly and did not run"
)

_PHASE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "setup": ("dependency",),
    "validate": ("configuration",),
    "check": ("lint_failure", "type_failure"),
    **{phase: ("test_failure",) for phase in TEST_PHASES},
}


def receipt_signals(
    artifact_provenance: Any,
) -> tuple[tuple[ClassificationSignal, ...], tuple[str, ...]]:
    """The receipt's signals and limitations for one evidence item."""
    if not isinstance(artifact_provenance, dict):
        return (), ()
    facts = parse_core_receipt_facts(artifact_provenance.get(PROVENANCE_KEY))
    if facts is None or facts["job_status"] != "failure":
        return (), ()
    limitations: list[str] = []
    phases = facts["phases"]
    if any(phase["stopped_at_ceiling"] for phase in phases):
        limitations.append(LIMITATION_CEILING)
    if facts["test_phase_deferred"]:
        limitations.append(LIMITATION_DEFERRED)

    def result(
        signal: str | None, categories: tuple[str, ...] = ()
    ) -> tuple[tuple[ClassificationSignal, ...], tuple[str, ...]]:
        weight = RECEIPT_WEIGHT / len(categories) if categories else 0.0
        return (
            tuple(
                ClassificationSignal(
                    signal=signal or "",
                    category=category,
                    weight=weight,
                    source=RECEIPT_SOURCE,
                )
                for category in categories
            ),
            tuple(limitations),
        )

    if facts["omission_gate"] == "fails":
        limitations.append(LIMITATION_OMISSION)
        return result(None)
    kind = facts["failure_kind"]
    if kind == "infrastructure":
        return result("core_receipt_failure_kind_infrastructure", ("infrastructure",))
    if kind == "contract":
        return result("core_receipt_failure_kind_contract", ("configuration",))
    failed = [phase for phase in phases if phase["status"] == "fail"]
    if not failed and (kind == "none" or facts["repository_verification"] == "pass"):
        limitations.append(LIMITATION_VERIFICATION_PASSED)
        return result(None)
    if len(failed) != 1:
        limitations.append(LIMITATION_NO_SINGLE_PHASE)
        return result(None)
    phase = failed[0]
    name = phase["phase"]
    if phase["tests_failed"]:
        return result(f"core_receipt_phase_{name}_tests_failed", ("test_failure",))
    categories = _PHASE_CATEGORIES.get(name)
    if categories is None:
        limitations.append(LIMITATION_UNMAPPED_PHASE)
        return result(None)
    if len(categories) > 1:
        limitations.append(LIMITATION_CHECK_AMBIGUOUS)
    return result(f"core_receipt_phase_{name}_failed", categories)

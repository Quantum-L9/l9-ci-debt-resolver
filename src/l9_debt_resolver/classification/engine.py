from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)
from l9_debt_resolver.correlation.models import (
    EvidenceBundle,
    RepositoryCorrelation,
)

from .core_receipt import RECEIPT_SOURCE, receipt_signals
from .models import (
    ClassificationSignal,
    ClassificationTrace,
)
from .rules import (
    COMMAND_RULES,
    CREDENTIAL_PRECONDITION,
    GATE_RULES,
    RULES,
    TIME_LIMIT,
)

#: The failed step GitHub reports, read by the one precondition rule.
STEP_SOURCE = "failed_step"
#: Sources that are explicit evidence of what failed. A category resting on
#: none of them (a step-name tool hint, SDK metadata) stays `unsupported`.
#: `core_receipt` is Core's structured record of the failed job and
#: `failed_step` the gate the job stopped at (ADR-RESOLVER-032).
EXPLICIT_SOURCES = frozenset({"failed_log", RECEIPT_SOURCE, STEP_SOURCE})
#: Rules that classify and never widen what may be remediated.
_NEUTRAL_RULES = frozenset(
    {CREDENTIAL_PRECONDITION.name, *(rule.name for rule in GATE_RULES)}
)


class RootCauseClassifier:
    AUTOMATIC_MINIMUM = 0.90
    APPROVAL_MINIMUM = 0.70

    async def classify(
        self,
        *,
        bundle: EvidenceBundle,
        correlation: RepositoryCorrelation,
    ) -> ClassificationTrace:
        return await self._classify(
            bundle=bundle,
            correlation=correlation,
            structured=True,
        )

    async def _classify(
        self,
        *,
        bundle: EvidenceBundle,
        correlation: RepositoryCorrelation,
        structured: bool,
    ) -> ClassificationTrace:
        """`structured=False` is the classification of before ADR-RESOLVER-032:
        no Core receipt, no credential rule and no gate rule. Its eligibility is
        the ceiling of the structured one."""
        if bundle.evidence.log_completeness != "complete":
            raise ValueError("classification requires complete runtime-log evidence")
        receipt, receipt_limitations = (
            receipt_signals(getattr(bundle.evidence, "artifact_provenance", None))
            if structured
            else ((), ())
        )
        signals = self._collect_signals(
            bundle=bundle,
            correlation=correlation,
            precondition=structured,
            # A job its receipt classifies was recognised before the gate rules:
            # one more signal would change its fingerprint.
            gates=structured and not receipt,
        )
        if receipt:
            signals = _sorted_signals((*signals, *receipt))
        category_scores: dict[str, float] = defaultdict(float)
        for signal in signals:
            category_scores[signal.category] += signal.weight
        limitations = {*correlation.limitations, *receipt_limitations}
        receipt_categories = {signal.category for signal in receipt}
        if receipt_categories:
            # The receipt decides the candidates (ADR-RESOLVER-032). Other
            # signals add to a candidate's score, so a tool signature settles
            # an ambiguous phase, but none of them can outvote the receipt. A
            # failed-log signal for another category is recorded, not obeyed.
            disagreeing = sorted(
                {
                    signal.category
                    for signal in signals
                    if signal.source == "failed_log"
                    and signal.category not in receipt_categories
                }
            )
            if disagreeing:
                limitations.add(
                    "failed-log signals disagree with the Core receipt: "
                    + ", ".join(disagreeing)
                    + "; the receipt decides"
                )
            category_scores = defaultdict(
                float,
                {
                    name: score
                    for name, score in category_scores.items()
                    if name in receipt_categories
                },
            )
        if not category_scores:
            category = "unsupported"
            confidence = 0.0
            limitations.add("no supported root-cause signal was detected")
        else:
            ranked = sorted(
                category_scores.items(),
                key=lambda value: (
                    -value[1],
                    value[0],
                ),
            )
            category, raw_score = ranked[0]
            confidence = min(0.99, raw_score)
            tied = tuple(
                name
                for name, score in ranked
                if abs(score - raw_score) <= _SCORE_TIE_TOLERANCE
            )
            if len(tied) > 1:
                # An equal score is no evidence for either category. The
                # alphabetical sort order must not pick one: report the
                # ambiguity, split the score across the tied candidates and
                # leave every candidate's signals in the trace.
                category = "unsupported"
                confidence = min(0.49, raw_score / len(tied))
                limitations.add(
                    "ambiguous root-cause signals: "
                    + ", ".join(tied)
                    + f" tie at score {raw_score:.4f}; no category was chosen"
                )
            elif (
                len(ranked) > 1
                and ranked[1][1] >= 0.70
                and abs(raw_score - ranked[1][1]) < 0.15
            ):
                category = "unsupported"
                confidence = min(confidence, 0.49)
                limitations.add("conflicting high-confidence root-cause signals")
        explicit_log_signal = any(
            signal.source in EXPLICIT_SOURCES for signal in signals
        )
        if not explicit_log_signal and category != "unsupported":
            category = "unsupported"
            confidence = min(confidence, 0.49)
            limitations.add(
                "classification lacks an explicit failed-log tool signature"
            )
        if structured:
            limitations |= _other_causes(
                category, signals, bundle.redacted_log, decided=bool(receipt_categories)
            )
        if category == "infrastructure":
            confidence = min(confidence, 0.89)
            eligibility = "unsupported"
        elif category == "security_failure":
            eligibility = "approval_required"
        elif category == "unsupported":
            eligibility = "unsupported"
        elif confidence >= self.AUTOMATIC_MINIMUM:
            eligibility = "automatic"
        elif confidence >= self.APPROVAL_MINIMUM:
            eligibility = "approval_required"
        else:
            eligibility = "unsupported"
        if receipt or any(signal.signal in _NEUTRAL_RULES for signal in signals):
            # Eligibility-neutral (ADR-RESOLVER-032, -033): the receipt, the
            # credential rule and the gate rules classify; they never widen what may
            # be remediated. Eligibility is capped at what the same evidence gets
            # without them. Category and confidence are not capped.
            without = (
                await self._classify(
                    bundle=bundle,
                    correlation=correlation,
                    structured=False,
                )
            ).remediation_eligibility
            if _ELIGIBILITY_ORDER[eligibility] > _ELIGIBILITY_ORDER[without]:
                eligibility = without
                limitations.add(ELIGIBILITY_NOT_RAISED)
        affected_entities = tuple(
            entity.entity_id for entity in correlation.repository_entities
        )
        related_tests = tuple(entity.entity_id for entity in correlation.related_tests)
        applicable_contracts = tuple(
            contract.contract_id for contract in correlation.applicable_contracts
        )
        finding_ids = tuple(
            finding.finding_id for finding in correlation.correlated_findings
        )
        failure_fingerprint = namespaced_identity(
            "failure_",
            _fingerprint_material(
                category=category,
                failed_command=bundle.evidence.failed_command,
                signals=signals,
                correlation=correlation,
            ),
        )
        classification_material = {
            "failure_fingerprint": failure_fingerprint,
            "snapshot_id": (correlation.repository_snapshot_id),
            "signals": [signal.as_dict() for signal in signals],
            "confidence": round(confidence, 4),
            "eligibility": eligibility,
        }
        return ClassificationTrace(
            classification_id=namespaced_identity(
                "classification_",
                classification_material,
            ),
            failure_fingerprint=failure_fingerprint,
            category=category,
            confidence=round(confidence, 4),
            evidence_ids=(bundle.evidence.evidence_id,),
            matched_signals=signals,
            failed_command=bundle.evidence.failed_command,
            repository_snapshot_id=(correlation.repository_snapshot_id),
            affected_entities=affected_entities,
            related_tests=related_tests,
            applicable_contracts=applicable_contracts,
            correlated_finding_ids=finding_ids,
            remediation_eligibility=eligibility,
            limitations=tuple(sorted(limitations)),
        )

    def _collect_signals(
        self,
        *,
        bundle: EvidenceBundle,
        correlation: RepositoryCorrelation,
        precondition: bool = True,
        gates: bool = True,
    ) -> tuple[ClassificationSignal, ...]:
        signals: list[ClassificationSignal] = []
        for rule in RULES:
            if rule.pattern.search(bundle.redacted_log):
                signals.append(
                    ClassificationSignal(
                        signal=rule.name,
                        category=rule.category,
                        weight=rule.weight,
                        source="failed_log",
                    )
                )
        command = bundle.evidence.failed_command or ""
        if precondition and not signals:
            # The one precondition rule: no tool signature anywhere in the
            # log, and a credential gate named by the failed step or by an
            # error annotation.
            gate = CREDENTIAL_PRECONDITION
            source = (
                STEP_SOURCE
                if gate.step.search(command)
                else "failed_log"
                if gate.annotation.search(bundle.redacted_log)
                else None
            )
            if source is not None:
                signals.append(
                    ClassificationSignal(
                        signal=gate.name,
                        category=gate.category,
                        weight=gate.weight,
                        source=source,
                    )
                )
            elif gates:
                signals.extend(
                    ClassificationSignal(
                        signal=rule.name,
                        category=rule.category,
                        weight=rule.weight,
                        source="failed_log",
                    )
                    for rule in GATE_RULES
                    if rule.pattern.search(bundle.redacted_log)
                )
        for pattern, category in COMMAND_RULES:
            if pattern.search(command):
                signals.append(
                    ClassificationSignal(
                        signal="failed_command_tool",
                        category=category,
                        weight=0.20,
                        source="failed_command",
                    )
                )
        if correlation.repository_entities:
            entity_categories = _metadata_categories(
                entity.metadata for entity in correlation.repository_entities
            )
            for category in entity_categories:
                signals.append(
                    ClassificationSignal(
                        signal="SDK_entity_category",
                        category=category,
                        weight=0.10,
                        source="SDK_entity",
                    )
                )
        contract_categories = _metadata_categories(
            contract.metadata for contract in correlation.applicable_contracts
        )
        for category in contract_categories:
            signals.append(
                ClassificationSignal(
                    signal="SDK_contract_category",
                    category=category,
                    weight=0.05,
                    source="SDK_contract",
                )
            )
        finding_categories = _metadata_categories(
            finding.metadata for finding in correlation.correlated_findings
        )
        for category in finding_categories:
            signals.append(
                ClassificationSignal(
                    signal="SDK_finding_category",
                    category=category,
                    weight=0.10,
                    source="SDK_finding",
                )
            )
        return _sorted_signals(signals)


def _sorted_signals(
    signals: Iterable[ClassificationSignal],
) -> tuple[ClassificationSignal, ...]:
    return tuple(
        sorted(
            signals,
            key=lambda signal: (
                signal.category,
                signal.source,
                signal.signal,
                signal.weight,
            ),
        )
    )


_SCORE_TIE_TOLERANCE = 1e-9

_ELIGIBILITY_ORDER = {"unsupported": 0, "approval_required": 1, "automatic": 2}
#: Fixed sentence: recorded when the structured signals would have raised
#: remediation eligibility and the cap kept it where it was.
ELIGIBILITY_NOT_RAISED = (
    "remediation eligibility is not raised by the Core receipt, the "
    "credential rule or a gate rule; it is what the failed log alone supports"
)
#: Fixed sentence: a time limit is a cause and no category.
TIME_LIMIT_REACHED = (
    "the failed log also says Core stopped a phase at its time limit; "
    "that names no category"
)


def _other_causes(
    category: str,
    signals: tuple[ClassificationSignal, ...],
    log: str,
    *,
    decided: bool,
) -> set[str]:
    """What else the failed log reports. An event has one category; the others are
    named here instead of being dropped. ``decided``: the Core receipt chose, and its
    own limitation already names the log's disagreement."""

    said: set[str] = set()
    if TIME_LIMIT.search(log):
        said.add(TIME_LIMIT_REACHED)
    others = sorted(
        {
            signal.category
            for signal in signals
            if signal.source == "failed_log" and signal.category != category
        }
    )
    if others and category != "unsupported" and not decided:
        said.add(
            "the failed log also carries signals for: "
            + ", ".join(others)
            + "; one category is chosen per event"
        )
    return said


FAILURE_FINGERPRINT_VERSION = 2


def _fingerprint_material(
    *,
    category: str,
    failed_command: str | None,
    signals: tuple[ClassificationSignal, ...],
    correlation: RepositoryCorrelation,
) -> dict[str, Any]:
    """What makes two observations the same failure (ADR-RESOLVER-019).

    Every member is stable across reruns of one failure. The raw-log hash and
    SDK finding ids are deliberately absent: a job log carries timestamps and
    a finding id is bound to its snapshot, so either one made every run a new
    failure and ADR-RESOLVER-019 could never fire. Findings contribute their
    rule ids, which survive a new snapshot.
    """
    return {
        "fingerprint_version": FAILURE_FINGERPRINT_VERSION,
        "category": category,
        "failed_command": _normalize_command(failed_command),
        # The receipt is how one observation was read, not what failed: only a
        # run of Core's check carries one, so it stays out and the same
        # failure seen with and without a receipt keeps one fingerprint
        # wherever the category agrees.
        "signals": sorted(
            {
                f"{signal.source}:{signal.signal}"
                for signal in signals
                if signal.source != RECEIPT_SOURCE
            }
        ),
        "entity_ids": sorted(
            {entity.entity_id for entity in correlation.repository_entities}
        ),
        "contract_ids": sorted(
            {contract.contract_id for contract in correlation.applicable_contracts}
        ),
        "rule_ids": sorted(
            {finding.rule_id for finding in correlation.correlated_findings}
        ),
    }


_ALLOWED_CATEGORIES = {
    "configuration",
    "dependency",
    "compilation",
    "test_failure",
    "lint_failure",
    "type_failure",
    "generated_file_drift",
    "security_failure",
    "infrastructure",
    "unsupported",
}


def _metadata_categories(
    metadata_values: Iterable[dict[str, Any]],
) -> tuple[str, ...]:
    categories: set[str] = set()
    for metadata in metadata_values:
        value = metadata.get("CI_failure_category")
        if isinstance(value, str) and value in _ALLOWED_CATEGORIES:
            categories.add(value)
    return tuple(sorted(categories))


def _normalize_command(
    value: str | None,
) -> str | None:
    if value is None:
        return None
    return re.sub(r"\s+", " ", value.strip())[:2000]

from __future__ import annotations

from datetime import UTC, datetime

from l9_debt_resolver.classification.models import (
    ClassificationTrace,
)
from l9_debt_resolver.correlation.models import (
    RepositoryCorrelation,
)
from l9_debt_resolver.resolution.models import (
    ResolutionOutcome,
)

from .emission import (
    CANONICAL_RULE_IDS_FIELD,
    DEFAULT_EMISSION_POLICY,
    MECHANISM_CLASSES,
    MECHANISM_FIELD,
    FeedbackEmissionPolicy,
    enforce_emission_policy,
)
from .errors import FeedbackPrivacyError
from .identity import (
    feedback_event_id,
    idempotency_key,
    mechanism_evidence_pseudonym,
    mechanism_owner_pseudonym,
    repository_pseudonym,
    stable_hash,
)
from .models import FeedbackEvent, GateMechanism
from .privacy import validate_feedback_event

TERMINAL_EVENT_TYPES = {
    "clean": "resolution_succeeded",
    "repeated_failure": "repeated_failure",
    "new_failure": "new_failure",
    "attempt_limit_reached": "attempt_limit_reached",
    "remote_operation_failed": "remote_operation_failed",
    "rerun_timeout": "rerun_timeout",
    "validation_failed": "validation_failed",
    "unsupported": "unsupported",
}


def utc_now() -> str:
    return (
        datetime.now(UTC)
        .isoformat()
        .replace(
            "+00:00",
            "Z",
        )
    )


def build_feedback_event(
    *,
    repository: str,
    pseudonym_key: bytes,
    provider: str,
    resolver_version: str,
    attempt_number: int,
    classification_trace: ClassificationTrace,
    correlation: RepositoryCorrelation,
    resolution_outcome: ResolutionOutcome,
    remediation_class: str | None,
    changed_file_count: int,
    changed_line_count: int | None,
    validation_result: str,
    validation_result_id: str | None,
    validation_step_count: int,
    validation_duration_bucket: str,
    graph_delta_accepted: bool | None,
    remediation_plan_id: str | None,
    emission_policy: FeedbackEmissionPolicy = DEFAULT_EMISSION_POLICY,
    mechanism: GateMechanism | None = None,
    subject_repository: str | None = None,
    observed_stage: str | None = None,
) -> FeedbackEvent:
    classification = classification_trace
    event_type = TERMINAL_EVENT_TYPES.get(
        resolution_outcome.terminal_state,
        "unsupported",
    )
    repository_id = repository_pseudonym(
        repository=repository,
        pseudonym_key=pseudonym_key,
    )
    observed = resolution_outcome.observed_failure_fingerprint
    failure_mechanism = (
        None
        if mechanism is None
        else _pseudonymised_mechanism(mechanism, pseudonym_key=pseudonym_key)
    )
    evidence_id_hashes = sorted(
        hashed
        for hashed in (stable_hash(value) for value in classification.evidence_ids)
        if hashed is not None
    )
    identity_material = {
        "repository_pseudonym": repository_id,
        "failure_fingerprint": (classification.failure_fingerprint),
        # The occurrence. A failure fingerprint is stable across runs
        # (ADR-RESOLVER-019), so without the evidence a later run of the same
        # failure would be the first run's event again and be dropped as a
        # duplicate delivery. An evidence id names one run, job and log, so
        # each observed job is one event, jobs that evaluated different
        # subjects in one central run are never merged, and a rebuild from the
        # same evidence is still the same event (ADR-RESOLVER-024).
        "evidence_id_hashes": evidence_id_hashes,
        "attempt_number": attempt_number,
        "terminal_state": (resolution_outcome.terminal_state),
        "rerun_id_hash": stable_hash(resolution_outcome.rerun_id),
        "validation_result_id_hash": stable_hash(validation_result_id),
    }
    event_id = feedback_event_id(identity_material)
    event = FeedbackEvent(
        event_id=event_id,
        idempotency_key=idempotency_key(identity_material),
        event_type=event_type,
        repository_pseudonym=repository_id,
        provider=provider,
        resolver_version=resolver_version,
        occurred_at=utc_now(),
        failure={
            "fingerprint": (classification.failure_fingerprint),
            "category": classification.category,
            "confidence_bucket": _confidence_bucket(classification.confidence),
            "repeated": (resolution_outcome.terminal_state == "repeated_failure"),
            "attempt_number": attempt_number,
            "observed_fingerprint_changed": (
                None
                if observed is None
                else observed != classification.failure_fingerprint
            ),
            **(
                {}
                if failure_mechanism is None
                else {MECHANISM_FIELD: failure_mechanism}
            ),
        },
        resolution={
            "terminal_state": (resolution_outcome.terminal_state),
            "remediation_class": remediation_class,
            "changed_file_count": max(
                0,
                changed_file_count,
            ),
            "changed_line_bucket": (_changed_line_bucket(changed_line_count)),
            "remote_push_performed": (resolution_outcome.commit_sha is not None),
            "rerun_observed": (resolution_outcome.rerun_id is not None),
        },
        validation={
            "result": validation_result,
            "result_id_hash": stable_hash(validation_result_id),
            "step_count": max(
                0,
                validation_step_count,
            ),
            "duration_bucket": (validation_duration_bucket),
            "graph_delta_accepted": (graph_delta_accepted),
        },
        correlation={
            "capability_profile": list(sorted(set(correlation.capability_profile))),
            "finding_ids": list(
                sorted(
                    {
                        reference.finding_id
                        for reference in (correlation.correlated_findings)
                    }
                )
            ),
            "contract_ids": list(
                sorted(
                    {
                        reference.contract_id
                        for reference in (correlation.applicable_contracts)
                    }
                )
            ),
            "language_families": list(
                sorted({frame.language_family for frame in (correlation.stack_frames)})
            ),
            "entity_count": len(correlation.repository_entities),
            "related_test_count": len(correlation.related_tests),
            **(
                {CANONICAL_RULE_IDS_FIELD: _canonical_rule_ids(correlation)}
                if emission_policy.canonical_rule_ids
                else {}
            ),
        },
        provenance={
            "snapshot_id_hash": stable_hash(correlation.repository_snapshot_id),
            "evidence_id_hashes": evidence_id_hashes,
            "classification_id_hash": (stable_hash(classification.classification_id)),
            "remediation_plan_id_hash": (stable_hash(remediation_plan_id)),
            "attempt_id_hash": stable_hash(resolution_outcome.attempt_id),
            "rerun_id_hash": stable_hash(resolution_outcome.rerun_id),
        },
        limitations=tuple(
            sorted(
                {
                    *classification.limitations,
                    *correlation.limitations,
                    *resolution_outcome.limitations,
                }
            )
        ),
        subject_pseudonym=(
            repository_pseudonym(
                repository=subject_repository,
                pseudonym_key=pseudonym_key,
            )
            if subject_repository is not None and emission_policy.subject_pseudonym
            else None
        ),
        # No part of ``identity_material``: the evidence already names the run,
        # so an event built with the stage and one built without it are the
        # same event (RES-OBSERVED-STAGE). Given but switched off is refused
        # below, never dropped.
        observed_stage=observed_stage,
    )
    document = event.as_dict()
    validate_feedback_event(document)
    enforce_emission_policy(document, emission_policy)
    return event


def _canonical_rule_ids(
    correlation: RepositoryCorrelation,
) -> list[str]:
    """The SDK canonical rule ids of the correlated findings, and only those.

    A finding id is bound to its snapshot, so it cannot join a failure to the
    rule that caught it across revisions; the canonical rule id can. A finding
    the SDK gave no canonical id contributes nothing: its provider rule id is
    not a canonical identity and is never promoted to one (L9-UNKNOWN-001).
    """
    found: set[str] = set()
    for reference in correlation.correlated_findings:
        value = reference.metadata.get("canonical_rule_id")
        if isinstance(value, str) and value:
            found.add(value)
    return sorted(found)


def _pseudonymised_mechanism(
    mechanism: GateMechanism,
    *,
    pseudonym_key: bytes,
) -> dict[str, str | None]:
    """The wire form of ``failure.mechanism`` (RES-MECH-PSEUDONYM).

    ``owner`` and ``evidence_ref`` can name the subject repository or the run
    that identifies it, so both leave only as keyed pseudonyms under the same
    key as ``repository_pseudonym``. ``class`` stays cleartext because it must
    come from the closed set ``MECHANISM_CLASSES``; anything else is refused,
    never rewritten (L9-UNKNOWN-001).
    """
    if mechanism.mechanism_class not in MECHANISM_CLASSES:
        raise FeedbackPrivacyError(
            "failure.mechanism.class is not a known gate mechanism class: "
            f"expected one of {sorted(MECHANISM_CLASSES)}"
        )
    return {
        "class": mechanism.mechanism_class,
        "owner": mechanism_owner_pseudonym(
            owner=mechanism.owner,
            pseudonym_key=pseudonym_key,
        ),
        "evidence_ref": mechanism_evidence_pseudonym(
            evidence_ref=mechanism.evidence_ref,
            pseudonym_key=pseudonym_key,
        ),
    }


def _confidence_bucket(
    confidence: float,
) -> str:
    if confidence >= 0.95:
        return "very_high"
    if confidence >= 0.90:
        return "high"
    if confidence >= 0.70:
        return "medium"
    return "low"


def _changed_line_bucket(
    count: int | None,
) -> str:
    if count is None:
        return "unknown"
    if count <= 0:
        return "0"
    if count <= 10:
        return "1_10"
    if count <= 50:
        return "11_50"
    if count <= 100:
        return "51_100"
    if count <= 250:
        return "101_250"
    if count <= 500:
        return "251_500"
    return "gt_500"

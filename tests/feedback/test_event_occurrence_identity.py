"""One failure seen on two runs is two events that share one fingerprint.

The failure fingerprint is stable across runs (ADR-RESOLVER-019). The event
identity therefore has to carry the occurrence itself, or the second night of a
recurring failure would be the first night's event again and the ingress would
drop it as a duplicate delivery: recurrence would be invisible exactly where it
is real. A rebuild from the same evidence must still be the same event
(ADR-RESOLVER-024).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.classification.models import ClassificationTrace
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.correlation.models import RepositoryCorrelation
from l9_debt_resolver.feedback.builder import build_feedback_event
from l9_debt_resolver.feedback.emission import (
    CANONICAL_RULE_IDS_FIELD,
    SUBJECT_PSEUDONYM_FIELD,
    FeedbackEmissionPolicy,
    enforce_emission_policy,
)
from l9_debt_resolver.feedback.errors import FeedbackEmissionError
from l9_debt_resolver.feedback.models import FeedbackEvent
from l9_debt_resolver.feedback.observation import observed_failure_outcome
from l9_debt_resolver.sdk.models import SDKFindingReference
from tests.feedback.test_observed_failure_outcome import (
    KEY,
    REPOSITORY,
    _classification,
    _correlation,
)

RULES_ON = FeedbackEmissionPolicy(canonical_rule_ids=True)
BROAD_EXCEPT = "L9-PYTHON-BROAD-EXCEPT"
SCHEMA = "intelligence-feedback-event.schema.json"


def _observed(*, run_id: str, job: str) -> ClassificationTrace:
    """The same failure, observed in one job of one run."""
    return dataclasses.replace(
        _classification(),
        evidence_ids=("evidence_" + (run_id + job).ljust(64, "0")[:64],),
    )


def _build(*, run_id: str, job: str = "1", **overrides: Any) -> FeedbackEvent:
    classification = _observed(run_id=run_id, job=job)
    arguments: dict[str, Any] = {
        "repository": REPOSITORY,
        "pseudonym_key": KEY,
        "provider": "github_actions",
        "resolver_version": "0.8.0",
        "attempt_number": 1,
        "classification_trace": classification,
        "correlation": _correlation(),
        "resolution_outcome": observed_failure_outcome(
            classification=classification,
            repository=REPOSITORY,
            run_id=run_id,
            branch="main",
        ),
        "remediation_class": None,
        "changed_file_count": 0,
        "changed_line_count": 0,
        "validation_result": "not_run",
        "validation_result_id": None,
        "validation_step_count": 0,
        "validation_duration_bucket": "unknown",
        "graph_delta_accepted": None,
        "remediation_plan_id": None,
    }
    arguments.update(overrides)
    return build_feedback_event(**arguments)


def _finding(*, digit: str, canonical: str | None) -> SDKFindingReference:
    metadata: dict[str, Any] = {"provider_rule_id": "python.lang.broad-except"}
    if canonical is not None:
        metadata["canonical_rule_id"] = canonical
    return SDKFindingReference(
        finding_id="fn_semgrep_" + digit * 64,
        rule_id=canonical or "python.lang.broad-except",
        severity="error",
        entity_ids=(),
        evidence_ids=(),
        metadata=metadata,
    )


def _with_findings(*findings: SDKFindingReference) -> RepositoryCorrelation:
    return dataclasses.replace(_correlation(), correlated_findings=findings)


def test_two_runs_of_one_failure_are_two_events_with_one_fingerprint() -> None:
    monday = _build(run_id="51017257432")
    tuesday = _build(run_id="51038246324")

    assert monday.failure["fingerprint"] == tuesday.failure["fingerprint"]
    assert monday.event_id != tuesday.event_id
    assert monday.idempotency_key != tuesday.idempotency_key


def test_two_jobs_of_one_run_are_never_merged_into_one_event() -> None:
    """A central run evaluates one subject per job; nothing here names it."""
    first = _build(run_id="51017257432", job="1")
    second = _build(run_id="51017257432", job="2")

    assert first.failure["fingerprint"] == second.failure["fingerprint"]
    assert first.event_id != second.event_id


def test_a_rebuild_from_the_same_evidence_is_the_same_event() -> None:
    first = _build(run_id="51017257432")
    second = _build(run_id="51017257432")

    assert first.event_id == second.event_id
    assert first.idempotency_key == second.idempotency_key


def test_canonical_rule_ids_stay_off_the_wire_by_default() -> None:
    correlation = _with_findings(_finding(digit="1", canonical=BROAD_EXCEPT))

    document = _build(run_id="1", correlation=correlation).as_dict()

    assert CANONICAL_RULE_IDS_FIELD not in document["correlation"]


def test_canonical_rule_ids_name_only_canonical_identities_when_enabled() -> None:
    correlation = _with_findings(
        _finding(digit="1", canonical=BROAD_EXCEPT),
        _finding(digit="2", canonical=BROAD_EXCEPT),
        # No canonical id: the provider rule id is never promoted to one.
        _finding(digit="3", canonical=None),
    )

    document = _build(
        run_id="1", correlation=correlation, emission_policy=RULES_ON
    ).as_dict()

    assert document["correlation"][CANONICAL_RULE_IDS_FIELD] == [BROAD_EXCEPT]
    SchemaValidator(schema_root() / SCHEMA).validate(document)


def test_a_document_carrying_rule_ids_is_refused_while_the_gate_is_off() -> None:
    document = _build(
        run_id="1",
        correlation=_with_findings(),
        emission_policy=RULES_ON,
    ).as_dict()
    assert document["correlation"][CANONICAL_RULE_IDS_FIELD] == []

    with pytest.raises(FeedbackEmissionError, match="canonical_rule_ids"):
        enforce_emission_policy(document)


def test_the_schema_declares_the_rule_id_list_as_optional() -> None:
    schema = json.loads(Path(schema_root() / SCHEMA).read_text(encoding="utf-8"))
    correlation = schema["$defs"]["correlation"]

    assert CANONICAL_RULE_IDS_FIELD in correlation["properties"]
    assert CANONICAL_RULE_IDS_FIELD not in correlation["required"]


def test_a_document_naming_a_subject_is_refused_while_the_gate_is_off() -> None:
    subject_on = FeedbackEmissionPolicy(subject_pseudonym=True)
    named = _build(
        run_id="1", subject_repository="Acme/other", emission_policy=subject_on
    ).as_dict()
    SchemaValidator(schema_root() / SCHEMA).validate(named)

    with pytest.raises(FeedbackEmissionError, match="subject_pseudonym"):
        enforce_emission_policy(named)

    # Evidence that names no subject says nothing, rather than naming the host.
    unnamed = _build(run_id="1", emission_policy=subject_on).as_dict()
    assert SUBJECT_PSEUDONYM_FIELD not in unnamed

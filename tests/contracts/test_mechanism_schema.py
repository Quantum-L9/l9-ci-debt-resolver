"""RES-MECHANISM-FIELD: additive `failure.mechanism` and `code_scanning_ratchet`.

Both additions are schema-only. Nothing valid before them may become invalid,
and the new shapes must be accepted exactly as specified. Emission is a
separate, default-off switch, tested in ``tests/feedback/test_emission_policy.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from l9_debt_resolver.contracts.errors import SchemaValidationError
from l9_debt_resolver.contracts.models import FailureClassification
from l9_debt_resolver.contracts.schema import SchemaValidator
from tests.feedback.test_file_transport import event
from tests.feedback.test_observed_failure_outcome import _classification

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "resolver"
FIXTURES = ROOT / "tests" / "fixtures" / "contracts"
FEEDBACK_SCHEMA = SCHEMAS / "intelligence-feedback-event.schema.json"

# The category set at base 77552d38, before this lane. Every one of these must
# keep validating; `code_scanning_ratchet` is added beside them.
EXISTING_CATEGORIES = (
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
)
NEW_CATEGORY = "code_scanning_ratchet"
CATEGORY_SCHEMAS = (
    "classification-trace.schema.json",
    "ci-failure-classification.schema.json",
)


def _load(name: str) -> dict[str, Any]:
    value: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return value


def test_v1_event_without_mechanism_still_validates() -> None:
    document = json.loads(json.dumps(event().as_dict()))
    assert "mechanism" not in document["failure"]
    SchemaValidator(FEEDBACK_SCHEMA).validate(document)


@pytest.mark.parametrize(
    "name",
    [
        "feedback-event-mechanism.valid.json",
        "feedback-event-mechanism-unknown-owner.valid.json",
    ],
)
def test_event_with_mechanism_validates(name: str) -> None:
    document = _load(name)
    assert set(document["failure"]["mechanism"]) == {"class", "owner", "evidence_ref"}
    SchemaValidator(FEEDBACK_SCHEMA).validate(document)


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("feedback-event-mechanism-missing-class.invalid.json", "class"),
        ("feedback-event-mechanism-wrong-type.invalid.json", "class"),
        ("feedback-event-mechanism-not-object.invalid.json", "mechanism"),
        ("feedback-event-mechanism-unknown-property.invalid.json", "root_cause"),
    ],
)
def test_invalid_mechanism_is_rejected(name: str, reason: str) -> None:
    with pytest.raises(SchemaValidationError) as caught:
        SchemaValidator(FEEDBACK_SCHEMA).validate(_load(name))
    assert reason in str(caught.value)


def test_mechanism_description_keeps_the_four_concepts_separate() -> None:
    """FW-D8: mechanism is not root cause, findings, or remediation owner."""
    schema = json.loads(FEEDBACK_SCHEMA.read_text(encoding="utf-8"))
    mechanism = schema["$defs"]["failure"]["properties"]["mechanism"]
    description = mechanism["description"]
    assert "NOT the established root cause" in description
    assert "underlying findings" in description
    assert "remediation owner" in description
    owner = mechanism["properties"]["owner"]["description"]
    assert "Owner of the gate mechanism" in owner
    assert "not the owner of the underlying findings" in owner


def test_failure_object_stays_closed() -> None:
    document = json.loads(json.dumps(event().as_dict()))
    document["failure"]["root_cause"] = "anything"
    with pytest.raises(SchemaValidationError):
        SchemaValidator(FEEDBACK_SCHEMA).validate(document)


@pytest.mark.parametrize("schema_name", CATEGORY_SCHEMAS)
def test_category_enum_is_a_superset(schema_name: str) -> None:
    schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
    enum = schema["properties"]["category"]["enum"]
    assert set(enum) == {*EXISTING_CATEGORIES, NEW_CATEGORY}


@pytest.mark.parametrize("category", (*EXISTING_CATEGORIES, NEW_CATEGORY))
def test_classification_trace_accepts_every_category(category: str) -> None:
    document = _classification().as_dict()
    document["category"] = category
    SchemaValidator(SCHEMAS / "classification-trace.schema.json").validate(document)


@pytest.mark.parametrize("category", (*EXISTING_CATEGORIES, NEW_CATEGORY))
def test_failure_classification_accepts_every_category(category: str) -> None:
    model = FailureClassification(
        classification_id="classification_" + "a" * 64,
        failure_fingerprint="failure_" + "b" * 64,
        category=category,
        confidence=0.45,
        evidence_ids=("evidence_" + "c" * 64,),
        failed_command=None,
        repository_snapshot_id="snapshot-1",
        affected_entities=(),
        remediation_eligibility="unsupported",
        limitations=(),
    )
    SchemaValidator(SCHEMAS / "ci-failure-classification.schema.json").validate(
        model.as_dict()
    )


def test_unknown_category_is_still_rejected() -> None:
    document = _classification().as_dict()
    document["category"] = "code_scanning"
    with pytest.raises(SchemaValidationError):
        SchemaValidator(SCHEMAS / "classification-trace.schema.json").validate(document)


# --- Auditor findings (independent audit of PR #93 at 45c431a5) --------------
# Criterion (CTO relay, operator decision FW-D8 / master [M-3](c), and the lane
# brief's objective 2): `code_scanning_ratchet` is added in every schema and
# model that lists or mirrors the category list. The repository correlation
# contract's `classification.categories` mirrors the classification-trace enum
# exactly at base 77552d38 (ten categories, same order); after this PR the
# schema has eleven and the contract ten, so the two category authorities
# disagree.

AUDIT_CONTRACT = ROOT / ".l9" / "repository-correlation-contract.yaml"


def test_audit_correlation_contract_mirrors_the_trace_category_enum() -> None:
    contract = yaml.safe_load(AUDIT_CONTRACT.read_text(encoding="utf-8"))
    schema = json.loads(
        (SCHEMAS / "classification-trace.schema.json").read_text(encoding="utf-8")
    )
    enum = schema["properties"]["category"]["enum"]
    assert contract["classification"]["categories"] == enum

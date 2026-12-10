"""RES-MECH-PSEUDONYM: the privacy validator refuses a cleartext failure.mechanism.

Defence in depth beside the producer: a hand-made event whose mechanism names a
repository, a run or job, a SHA or a path is refused wherever the validator
runs (builder, delivery submit, publish loader, ``validate`` CLI).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.contracts.schema import SchemaValidator
from l9_debt_resolver.feedback.errors import FeedbackPrivacyError
from l9_debt_resolver.feedback.identity import (
    mechanism_evidence_pseudonym,
    mechanism_owner_pseudonym,
)
from l9_debt_resolver.feedback.privacy import validate_feedback_event

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "contracts"
FEEDBACK_SCHEMA = (
    ROOT / "schemas" / "resolver" / "intelligence-feedback-event.schema.json"
)
KEY = b"k" * 32
SHA = "989def385b1a49e450163bec87627a2c962ea705"


def _event(
    name: str = "feedback-event-mechanism-pseudonymised.valid.json",
) -> dict[str, Any]:
    value: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return value


def _with_mechanism(**mechanism: Any) -> dict[str, Any]:
    document = _event()
    document["failure"]["mechanism"] = {
        **document["failure"]["mechanism"],
        **mechanism,
    }
    return document


def test_the_pseudonymised_fixture_passes_schema_and_privacy() -> None:
    document = _event()
    SchemaValidator(FEEDBACK_SCHEMA).validate(copy.deepcopy(document))
    validate_feedback_event(document)
    mechanism = document["failure"]["mechanism"]
    assert mechanism["owner"] == mechanism_owner_pseudonym(
        owner="Quantum-L9/l9-ci-core", pseudonym_key=KEY
    )
    assert mechanism["evidence_ref"] == mechanism_evidence_pseudonym(
        evidence_ref="run:47301120016/job:144932703045#L3433", pseudonym_key=KEY
    )


def test_the_cleartext_fixture_is_schema_valid_but_refused() -> None:
    """The #93 fixture is the known-bad: v1-schema-valid, never emittable."""
    document = _event("feedback-event-mechanism.valid.json")
    SchemaValidator(FEEDBACK_SCHEMA).validate(copy.deepcopy(document))
    with pytest.raises(FeedbackPrivacyError, match=r"mechanism\.owner"):
        validate_feedback_event(document)


@pytest.mark.parametrize(
    "owner",
    [
        "Quantum-L9/l9-ci-core",
        "Quantum-L9/l9-assurance",
        "l9-ci-core",
        "repository_" + "c" * 64,
        SHA,
        "mechanism_owner_" + "A" * 64,
        "mechanism_owner_" + "a" * 63,
        "mechanism_evidence_" + "a" * 64,
        "",
        7,
    ],
)
def test_a_cleartext_owner_is_refused(owner: Any) -> None:
    with pytest.raises(FeedbackPrivacyError, match=r"mechanism\.owner"):
        validate_feedback_event(_with_mechanism(owner=owner))


@pytest.mark.parametrize(
    "evidence_ref",
    [
        "run:47301120016/job:144932703045#L3433",
        "run:47301120016",
        "job:144932703045",
        "attempt:3",
        SHA,
        SHA[:12],
        "src/l9_debt_resolver/feedback/builder.py#L10",
        "https://github.com/Quantum-L9/l9-ci-core/actions/runs/47301120016",
        "mechanism_owner_" + "a" * 64,
    ],
)
def test_a_cleartext_evidence_ref_is_refused(evidence_ref: str) -> None:
    with pytest.raises(FeedbackPrivacyError, match=r"mechanism\.evidence_ref"):
        validate_feedback_event(_with_mechanism(evidence_ref=evidence_ref))


@pytest.mark.parametrize(
    "mechanism_class", ["l9_ci_core", "run_47301120016", "unknown", None, 3]
)
def test_a_class_outside_the_closed_set_is_refused(mechanism_class: Any) -> None:
    with pytest.raises(FeedbackPrivacyError, match=r"mechanism\.class"):
        validate_feedback_event(_with_mechanism(**{"class": mechanism_class}))


@pytest.mark.parametrize("mechanism", ["code_scanning_ratchet", [], None, 1])
def test_a_mechanism_that_is_not_an_object_is_refused(mechanism: Any) -> None:
    document = _event()
    document["failure"]["mechanism"] = mechanism
    with pytest.raises(FeedbackPrivacyError, match="not an object"):
        validate_feedback_event(document)


def test_null_owner_and_evidence_are_accepted() -> None:
    validate_feedback_event(_with_mechanism(owner=None, evidence_ref=None))


def test_an_event_without_a_mechanism_is_unaffected() -> None:
    document = _event()
    del document["failure"]["mechanism"]
    validate_feedback_event(document)

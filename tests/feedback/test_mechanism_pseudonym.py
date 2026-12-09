"""RES-MECH-PSEUDONYM: failure.mechanism never undoes the repository pseudonym.

The producer emits ``mechanism.owner`` and ``mechanism.evidence_ref`` only as
pseudonyms keyed like ``repository_pseudonym``. ``mechanism.class`` stays in
cleartext only because it comes from a closed set of gate mechanism names, none
of which can name or encode a repository, run, job, attempt, SHA or path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.contracts.schema import SchemaValidator
from l9_debt_resolver.feedback.emission import (
    MECHANISM_CLASSES,
    FeedbackEmissionPolicy,
)
from l9_debt_resolver.feedback.errors import (
    FeedbackEmissionError,
    FeedbackPrivacyError,
)
from l9_debt_resolver.feedback.identity import (
    mechanism_evidence_pseudonym,
    mechanism_owner_pseudonym,
    repository_pseudonym,
)
from l9_debt_resolver.feedback.models import FeedbackEvent, GateMechanism
from tests.feedback.test_emission_policy import _build
from tests.feedback.test_observed_failure_outcome import KEY, REPOSITORY

ROOT = Path(__file__).resolve().parents[2]
FEEDBACK_SCHEMA = (
    ROOT / "schemas" / "resolver" / "intelligence-feedback-event.schema.json"
)
ENABLED = FeedbackEmissionPolicy(failure_mechanism=True)
OTHER_KEY = b"z" * 32
RUN_ID = "47301120016"
JOB_ID = "144932703045"
EVIDENCE_REF = f"run:{RUN_ID}/job:{JOB_ID}#L3433"
# The subject repository is the gate owner: the case that undid the pseudonym.
SUBJECT_OWNED = GateMechanism(
    mechanism_class="code_scanning_ratchet",
    owner=REPOSITORY,
    evidence_ref=EVIDENCE_REF,
)
OWNER_SHAPE = re.compile(r"^mechanism_owner_[0-9a-f]{64}$")
EVIDENCE_SHAPE = re.compile(r"^mechanism_evidence_[0-9a-f]{64}$")


def _built(mechanism: GateMechanism, **overrides: Any) -> FeedbackEvent:
    return _build(mechanism=mechanism, emission_policy=ENABLED, **overrides)


def _wire(event: FeedbackEvent) -> str:
    return json.dumps(event.as_dict(), sort_keys=True)


def test_a_built_mechanism_carries_neither_cleartext_value() -> None:
    built = _built(SUBJECT_OWNED)
    mechanism = built.failure["mechanism"]
    wire = _wire(built)
    for cleartext in (REPOSITORY, "l9-assurance", EVIDENCE_REF, RUN_ID, JOB_ID):
        assert cleartext not in wire, cleartext
    assert OWNER_SHAPE.match(mechanism["owner"])
    assert EVIDENCE_SHAPE.match(mechanism["evidence_ref"])
    assert mechanism == {
        "class": "code_scanning_ratchet",
        "owner": mechanism_owner_pseudonym(owner=REPOSITORY, pseudonym_key=KEY),
        "evidence_ref": mechanism_evidence_pseudonym(
            evidence_ref=EVIDENCE_REF, pseudonym_key=KEY
        ),
    }


def test_a_built_mechanism_validates_against_the_v1_schema() -> None:
    SchemaValidator(FEEDBACK_SCHEMA).validate(json.loads(_wire(_built(SUBJECT_OWNED))))


def test_the_owner_pseudonym_is_keyed_but_not_the_repository_pseudonym() -> None:
    """Same key material, a separate domain: no join to repository_pseudonym."""
    built = _built(SUBJECT_OWNED)
    owner = built.failure["mechanism"]["owner"]
    subject = repository_pseudonym(repository=REPOSITORY, pseudonym_key=KEY)
    assert built.repository_pseudonym == subject
    assert owner != subject
    assert owner.removeprefix("mechanism_owner_") != subject.removeprefix("repository_")


def test_the_same_input_gives_a_stable_pseudonym() -> None:
    first = _built(SUBJECT_OWNED).failure["mechanism"]
    second = _built(SUBJECT_OWNED).failure["mechanism"]
    assert first == second


def test_a_different_key_gives_a_different_pseudonym() -> None:
    first = _built(SUBJECT_OWNED).failure["mechanism"]
    second = _built(SUBJECT_OWNED, pseudonym_key=OTHER_KEY).failure["mechanism"]
    assert first["class"] == second["class"]
    assert first["owner"] != second["owner"]
    assert first["evidence_ref"] != second["evidence_ref"]


def test_the_two_fields_never_share_a_pseudonym() -> None:
    same = GateMechanism("code_scanning_ratchet", owner="x", evidence_ref="x")
    mechanism = _built(same).failure["mechanism"]
    assert mechanism["owner"].split("_")[-1] != mechanism["evidence_ref"].split("_")[-1]


@pytest.mark.parametrize("key", [b"", b"k" * 31])
def test_a_short_key_is_refused_like_the_repository_pseudonym(key: bytes) -> None:
    for call in (
        lambda: mechanism_owner_pseudonym(owner="o", pseudonym_key=key),
        lambda: mechanism_evidence_pseudonym(evidence_ref="e", pseudonym_key=key),
        lambda: repository_pseudonym(repository="o", pseudonym_key=key),
    ):
        with pytest.raises(ValueError, match="at least 32 bytes"):
            call()


def test_an_unknown_owner_and_evidence_stay_null() -> None:
    unknown = GateMechanism("code_scanning_ratchet", owner=None, evidence_ref=None)
    built = _built(unknown)
    assert built.failure["mechanism"] == {
        "class": "code_scanning_ratchet",
        "owner": None,
        "evidence_ref": None,
    }
    SchemaValidator(FEEDBACK_SCHEMA).validate(json.loads(_wire(built)))


@pytest.mark.parametrize(
    "mechanism_class",
    ["l9_ci_core", "run_47301120016", "quantum_l9_l9_assurance", "a" * 40],
)
def test_a_class_outside_the_closed_set_is_refused(mechanism_class: str) -> None:
    """A free-form class could encode a repository or run, so it is not emitted."""
    with pytest.raises(FeedbackPrivacyError, match=r"mechanism\.class"):
        _built(GateMechanism(mechanism_class, owner=None, evidence_ref=None))


def test_the_default_build_still_refuses_a_mechanism() -> None:
    """Emission stays off: pseudonymising does not turn the switch on."""
    with pytest.raises(FeedbackEmissionError, match="mechanism"):
        _build(mechanism=SUBJECT_OWNED)


def test_no_mechanism_leaves_the_event_unchanged() -> None:
    without = _build().as_dict()
    explicit = _build(mechanism=None).as_dict()
    for document in (without, explicit):
        del document["occurred_at"]
    assert "mechanism" not in without["failure"]
    assert without == explicit


# Every cleartext value kept on the wire must be provably non-identifying.
IDENTIFYING = (
    re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"),  # owner/repository slug, path
    re.compile(r"\d{6,}"),  # run, job or attempt id
    re.compile(r"\b[0-9a-f]{7,64}\b"),  # git SHA, short or full
    re.compile(r"(?i)\b(?:run|job|attempt|sha|commit|repo|repository)\b"),
)


@pytest.mark.parametrize("mechanism_class", sorted(MECHANISM_CLASSES))
def test_every_cleartext_class_is_non_identifying(mechanism_class: str) -> None:
    assert re.fullmatch(r"[a-z][a-z0-9_]{0,99}", mechanism_class)
    for pattern in IDENTIFYING:
        assert not pattern.search(mechanism_class), (mechanism_class, pattern.pattern)
    for word in mechanism_class.split("_"):
        assert word not in {"run", "job", "attempt", "sha", "commit", "repo", "path"}
    assert mechanism_class in {"code_scanning_ratchet"}, (
        "a new cleartext class needs its own non-identifying proof in "
        "docs/specs/RES-MECH-PSEUDONYM.md before it joins MECHANISM_CLASSES"
    )

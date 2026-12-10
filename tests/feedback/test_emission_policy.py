"""RES-MECHANISM-FIELD: emission of the new shapes stays off by default.

The schema accepts `failure.mechanism` and `code_scanning_ratchet`, but no
default code path may put either on the wire (built event, outbox record,
delivery) until the consumer confirms it accepts them.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.classification import engine, rules
from l9_debt_resolver.feedback.builder import build_feedback_event
from l9_debt_resolver.feedback.delivery import FeedbackDeliveryService
from l9_debt_resolver.feedback.emission import (
    CODE_SCANNING_RATCHET,
    DEFAULT_EMISSION_POLICY,
    FeedbackEmissionPolicy,
    enforce_emission_policy,
)
from l9_debt_resolver.feedback.errors import (
    FeedbackEmissionError,
    FeedbackPrivacyError,
)
from l9_debt_resolver.feedback.identity import (
    mechanism_evidence_pseudonym,
    mechanism_owner_pseudonym,
)
from l9_debt_resolver.feedback.models import DeliveryResponse, FeedbackEvent
from l9_debt_resolver.feedback.outbox import FeedbackOutbox
from tests.feedback.test_file_transport import event
from tests.feedback.test_observed_failure_outcome import (
    KEY,
    REPOSITORY,
    _classification,
    _correlation,
    _outcome,
)

MECHANISM = {
    "class": "code_scanning_ratchet",
    "owner": "Quantum-L9/l9-ci-core",
    "evidence_ref": "run:47301120016/job:144932703045#L3433",
}
# RES-MECH-PSEUDONYM: the wire form of MECHANISM. Its owner and evidence_ref
# are keyed pseudonyms; MECHANISM itself is the cleartext observation, which the
# privacy validator refuses on any event.
PSEUDONYMISED_MECHANISM = {
    "class": MECHANISM["class"],
    "owner": mechanism_owner_pseudonym(owner=MECHANISM["owner"], pseudonym_key=KEY),
    "evidence_ref": mechanism_evidence_pseudonym(
        evidence_ref=MECHANISM["evidence_ref"], pseudonym_key=KEY
    ),
}
NOW = "2026-12-08T00:00:00Z"


class _RecordingTransport:
    name = "recording"

    def __init__(self) -> None:
        self.delivered: list[FeedbackEvent] = []

    async def deliver(self, event: FeedbackEvent) -> DeliveryResponse:
        self.delivered.append(event)
        return DeliveryResponse(
            transport=self.name,
            status_code=202,
            duplicate=False,
            response_body_sha256=None,
        )


def _build(**overrides: Any) -> FeedbackEvent:
    arguments: dict[str, Any] = {
        "repository": REPOSITORY,
        "pseudonym_key": KEY,
        "provider": "github_actions",
        "resolver_version": "0.7.0",
        "attempt_number": 1,
        "classification_trace": _classification(),
        "correlation": _correlation(),
        "resolution_outcome": _outcome(),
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


def _with_failure(base: FeedbackEvent, **failure: Any) -> FeedbackEvent:
    merged = copy.deepcopy(base.failure)
    merged.update(failure)
    return dataclasses.replace(base, failure=merged)


def _wire_text(path: Path) -> str:
    return "\n".join(
        item.read_text(encoding="utf-8") for item in sorted(path.glob("*.json"))
    )


def test_default_policy_is_off() -> None:
    assert DEFAULT_EMISSION_POLICY == FeedbackEmissionPolicy()
    assert DEFAULT_EMISSION_POLICY.failure_mechanism is False
    assert DEFAULT_EMISSION_POLICY.code_scanning_ratchet_category is False


def test_default_built_event_and_outbox_record_carry_neither(tmp_path: Path) -> None:
    built = _build()
    document = built.as_dict()
    assert "mechanism" not in document["failure"]
    assert document["failure"]["category"] != CODE_SCANNING_RATCHET

    record = FeedbackOutbox(directory=tmp_path).enqueue(built, now=NOW)
    record_document = record.as_dict()
    assert "mechanism" not in record_document["event"]["failure"]
    on_disk = _wire_text(tmp_path)
    assert on_disk
    assert '"mechanism"' not in on_disk
    assert CODE_SCANNING_RATCHET not in on_disk


def test_default_build_refuses_a_ratchet_category() -> None:
    trace = dataclasses.replace(_classification(), category=CODE_SCANNING_RATCHET)
    with pytest.raises(FeedbackEmissionError, match="code_scanning_ratchet"):
        _build(classification_trace=trace)


def test_enabled_build_allows_the_ratchet_category() -> None:
    trace = dataclasses.replace(_classification(), category=CODE_SCANNING_RATCHET)
    policy = FeedbackEmissionPolicy(code_scanning_ratchet_category=True)
    built = _build(classification_trace=trace, emission_policy=policy)
    assert built.failure["category"] == CODE_SCANNING_RATCHET


@pytest.mark.parametrize(
    "failure",
    [{"mechanism": MECHANISM}, {"category": CODE_SCANNING_RATCHET}],
)
def test_default_outbox_refuses_and_writes_nothing(
    tmp_path: Path, failure: dict[str, Any]
) -> None:
    with pytest.raises(FeedbackEmissionError):
        FeedbackOutbox(directory=tmp_path).enqueue(
            _with_failure(event(), **failure), now=NOW
        )
    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize(
    "failure",
    [{"mechanism": MECHANISM}, {"category": CODE_SCANNING_RATCHET}],
)
def test_default_delivery_refuses_before_the_transport(
    tmp_path: Path, failure: dict[str, Any]
) -> None:
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path), transport=transport
    )
    with pytest.raises(FeedbackEmissionError):
        asyncio.run(service.submit(_with_failure(event(), **failure)))
    assert transport.delivered == []
    assert list(tmp_path.glob("*.json")) == []


def test_default_drain_refuses_a_stored_record_and_leaves_it(tmp_path: Path) -> None:
    enabled = FeedbackEmissionPolicy(failure_mechanism=True)
    stored = FeedbackOutbox(directory=tmp_path, emission_policy=enabled).enqueue(
        _with_failure(event(), mechanism=MECHANISM), now=NOW
    )
    before = _wire_text(tmp_path)
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path), transport=transport
    )
    with pytest.raises(FeedbackEmissionError, match="mechanism"):
        asyncio.run(service.drain())
    assert transport.delivered == []
    assert _wire_text(tmp_path) == before
    assert stored.state == "pending"


def test_enabled_delivery_sends_the_mechanism(tmp_path: Path) -> None:
    enabled = FeedbackEmissionPolicy(failure_mechanism=True)
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path, emission_policy=enabled),
        transport=transport,
        emission_policy=enabled,
    )
    receipt = asyncio.run(
        service.submit(_with_failure(event(), mechanism=PSEUDONYMISED_MECHANISM))
    )
    assert receipt.status == "delivered"
    assert transport.delivered[0].failure["mechanism"] == PSEUDONYMISED_MECHANISM


def test_enabled_delivery_refuses_a_cleartext_mechanism(tmp_path: Path) -> None:
    """RES-MECH-PSEUDONYM: the switch never sends a cleartext owner or run."""
    enabled = FeedbackEmissionPolicy(failure_mechanism=True)
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path, emission_policy=enabled),
        transport=transport,
        emission_policy=enabled,
    )
    with pytest.raises(FeedbackPrivacyError, match="mechanism"):
        asyncio.run(service.submit(_with_failure(event(), mechanism=MECHANISM)))
    assert transport.delivered == []
    assert list(tmp_path.glob("*.json")) == []


def test_enforce_ignores_a_document_without_failure() -> None:
    enforce_emission_policy({"schema_version": "x"})


def test_no_classification_path_produces_the_ratchet_category() -> None:
    """No rule and no SDK metadata route may yield the new category."""
    assert CODE_SCANNING_RATCHET not in {rule.category for rule in rules.RULES}
    assert CODE_SCANNING_RATCHET not in {
        category for _, category in rules.COMMAND_RULES
    }
    assert CODE_SCANNING_RATCHET not in engine._ALLOWED_CATEGORIES


def test_mechanism_fixture_is_schema_shaped() -> None:
    fixture = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "contracts"
        / "feedback-event-mechanism.valid.json"
    )
    document = json.loads(fixture.read_text(encoding="utf-8"))
    assert document["failure"]["mechanism"] == MECHANISM


# --- Auditor findings (independent audit of PR #98 at 0a8e502e) -------------
# Criterion (CTO relay, FW-M4 focus 1): failure.mechanism never undoes or
# bypasses the repository pseudonym; no cleartext repository identity reaches
# an emitted event through the mechanism values. #98 runs the privacy
# validator at build and at `submit`, but `FeedbackOutbox.enqueue` and the
# drain path (`_deliver_record`) check only the emission switch. With the
# switch on, a cleartext mechanism stored in the outbox is delivered by drain.


def test_audit_enabled_drain_never_delivers_a_cleartext_mechanism(
    tmp_path: Path,
) -> None:
    enabled = FeedbackEmissionPolicy(failure_mechanism=True)
    try:
        FeedbackOutbox(directory=tmp_path, emission_policy=enabled).enqueue(
            _with_failure(event(), mechanism=MECHANISM), now=NOW
        )
    except FeedbackPrivacyError:
        pass  # refusing at the outbox is an acceptable outcome
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path, emission_policy=enabled),
        transport=transport,
        emission_policy=enabled,
    )
    try:
        asyncio.run(service.drain())
    except FeedbackPrivacyError:
        pass  # refusing at delivery is an acceptable outcome
    assert transport.delivered == [], (
        "a cleartext failure.mechanism reached the transport"
    )

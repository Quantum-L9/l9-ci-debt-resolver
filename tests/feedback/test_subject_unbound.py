"""RES-SUBJECT-UNBOUND: a distinct absence reason that stays off the wire.

`subject_unbound` means an SDK finding bundle was located in the run, but this
resolver version could not bind the subject that bundle evaluated. The CLI
accepts it as a `--no-sdk-evidence` reason, and it would reach Intelligence as
the free-text limitation "no SDK evidence: subject_unbound". How Intelligence
parses that prefix is UNKNOWN, so by default every path that puts an event on
the wire refuses it, with a named reason.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.feedback.builder import build_feedback_event
from l9_debt_resolver.feedback.delivery import FeedbackDeliveryService
from l9_debt_resolver.feedback.emission import (
    DEFAULT_EMISSION_POLICY,
    SUBJECT_UNBOUND,
    SUBJECT_UNBOUND_LIMITATION,
    FeedbackEmissionPolicy,
)
from l9_debt_resolver.feedback.errors import FeedbackEmissionError
from l9_debt_resolver.feedback.models import DeliveryResponse, FeedbackEvent
from l9_debt_resolver.feedback.outbox import FeedbackOutbox
from l9_debt_resolver.sdk.errors import SDKContractError
from tests.feedback.test_feedback_workflow_bundles import (
    ASSERTION_LOG,
    REPOSITORY,
    RUN_ID,
    _bundle,
)
from tests.feedback.test_file_transport import event
from tests.feedback.test_observed_failure_outcome import (
    KEY,
    _classification,
    _correlation,
    _outcome,
)

# The closed reason set at base 83161338, before this lane.
EXISTING_REASONS = (
    "no_analysis_run",
    "analysis_run_incomplete",
    "analysis_run_not_successful",
    "artifact_missing",
    "artifact_expired",
    "artifact_missing_finding_bundle",
    "artifact_not_a_finding_bundle",
    "revision_unbound",
    "revision_binding_unverified",
    "lookup_unavailable",
    "artifact_download_failed",
    "knowledge_build_failed",
)
NOW = "2026-12-08T00:00:00Z"
REFUSAL = "subject_unbound absence reason emission is disabled"
ENABLED = FeedbackEmissionPolicy(subject_unbound_absence_reason=True)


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


def _cli_build(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reason: str
) -> tuple[int, Path]:
    evidence = tmp_path / "evidence.json"
    evidence.write_text(
        json.dumps(_bundle(log=ASSERTION_LOG, job_id="1")), encoding="utf-8"
    )
    output = tmp_path / f"event-{reason}.json"
    monkeypatch.setenv("L9_FEEDBACK_PSEUDONYM_KEY", "k" * 32)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "l9-debt-resolver",
            "build-feedback-event",
            "--evidence-bundle",
            str(evidence),
            "--repository",
            REPOSITORY,
            "--run-id",
            RUN_ID,
            "--output",
            str(output),
            "--no-sdk-evidence",
            reason,
        ],
    )
    return cli.main(), output


def _with_subject_unbound(base: FeedbackEvent) -> FeedbackEvent:
    return dataclasses.replace(
        base, limitations=(*base.limitations, SUBJECT_UNBOUND_LIMITATION)
    )


def _validate(document: dict[str, Any]) -> None:
    SchemaValidator(schema_root() / "intelligence-feedback-event.schema.json").validate(
        document
    )


def test_the_reason_set_is_the_old_set_plus_subject_unbound() -> None:
    assert cli.NO_SDK_EVIDENCE_REASONS == (*EXISTING_REASONS, SUBJECT_UNBOUND)
    assert SUBJECT_UNBOUND_LIMITATION == "no SDK evidence: subject_unbound"


def test_the_switch_defaults_off() -> None:
    assert DEFAULT_EMISSION_POLICY.subject_unbound_absence_reason is False


@pytest.mark.parametrize("reason", EXISTING_REASONS)
def test_every_existing_reason_still_builds_a_valid_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reason: str
) -> None:
    code, output = _cli_build(monkeypatch, tmp_path, reason)
    assert code == 0
    document = json.loads(output.read_text(encoding="utf-8"))
    assert f"no SDK evidence: {reason}" in document["limitations"]
    _validate(document)


def test_the_cli_accepts_subject_unbound() -> None:
    knowledge = cli.AbsentSDKKnowledge(SUBJECT_UNBOUND)
    snapshot = asyncio.run(
        knowledge.open_repository_snapshot(repository=REPOSITORY, revision="a" * 40)
    )
    assert SUBJECT_UNBOUND_LIMITATION in snapshot.limitations


def test_an_unknown_reason_is_still_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(SDKContractError):
        cli.AbsentSDKKnowledge("subject_not_bound")
    with pytest.raises(SystemExit):
        _cli_build(monkeypatch, tmp_path, "subject_not_bound")


def test_default_cli_build_refuses_subject_unbound(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(FeedbackEmissionError, match=REFUSAL):
        _cli_build(monkeypatch, tmp_path, SUBJECT_UNBOUND)
    assert not (tmp_path / f"event-{SUBJECT_UNBOUND}.json").exists()


def _build_with_reason(policy: FeedbackEmissionPolicy) -> FeedbackEvent:
    correlation = dataclasses.replace(
        _correlation(), limitations=(SUBJECT_UNBOUND_LIMITATION,)
    )
    return build_feedback_event(
        repository=REPOSITORY,
        pseudonym_key=KEY,
        provider="github_actions",
        resolver_version="0.7.0",
        attempt_number=1,
        classification_trace=_classification(),
        correlation=correlation,
        resolution_outcome=_outcome(),
        remediation_class=None,
        changed_file_count=0,
        changed_line_count=0,
        validation_result="not_run",
        validation_result_id=None,
        validation_step_count=0,
        validation_duration_bucket="unknown",
        graph_delta_accepted=None,
        remediation_plan_id=None,
        emission_policy=policy,
    )


def test_default_build_refuses_subject_unbound() -> None:
    with pytest.raises(FeedbackEmissionError, match=REFUSAL):
        _build_with_reason(DEFAULT_EMISSION_POLICY)


def test_default_outbox_refuses_subject_unbound_and_writes_nothing(
    tmp_path: Path,
) -> None:
    with pytest.raises(FeedbackEmissionError, match=REFUSAL):
        FeedbackOutbox(directory=tmp_path).enqueue(
            _with_subject_unbound(event()), now=NOW
        )
    assert list(tmp_path.glob("*.json")) == []


def test_default_delivery_refuses_subject_unbound_before_the_transport(
    tmp_path: Path,
) -> None:
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path), transport=transport
    )
    with pytest.raises(FeedbackEmissionError, match=REFUSAL):
        asyncio.run(service.submit(_with_subject_unbound(event())))
    assert transport.delivered == []
    assert list(tmp_path.glob("*.json")) == []


def test_default_drain_refuses_a_stored_subject_unbound_record(
    tmp_path: Path,
) -> None:
    FeedbackOutbox(directory=tmp_path, emission_policy=ENABLED).enqueue(
        _with_subject_unbound(event()), now=NOW
    )
    before = sorted(
        path.read_text(encoding="utf-8") for path in tmp_path.glob("*.json")
    )
    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path), transport=transport
    )
    with pytest.raises(FeedbackEmissionError, match=REFUSAL):
        asyncio.run(service.drain())
    assert transport.delivered == []
    after = sorted(path.read_text(encoding="utf-8") for path in tmp_path.glob("*.json"))
    assert after == before


def test_the_refusal_never_rewrites_the_reason(tmp_path: Path) -> None:
    """Refused, not swapped for `revision_unbound` or dropped."""
    built = _build_with_reason(ENABLED)
    assert SUBJECT_UNBOUND_LIMITATION in built.limitations
    assert "no SDK evidence: revision_unbound" not in built.limitations


def test_enabled_switch_builds_a_schema_valid_event(tmp_path: Path) -> None:
    built = _build_with_reason(ENABLED)
    document = built.as_dict()
    assert SUBJECT_UNBOUND_LIMITATION in document["limitations"]
    _validate(document)

    transport = _RecordingTransport()
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path, emission_policy=ENABLED),
        transport=transport,
        emission_policy=ENABLED,
    )
    receipt = asyncio.run(service.submit(built))
    assert receipt.status == "delivered"
    assert SUBJECT_UNBOUND_LIMITATION in transport.delivered[0].limitations


def test_the_subject_unbound_switch_does_not_open_the_other_gates() -> None:
    from l9_debt_resolver.feedback.emission import enforce_emission_policy

    with pytest.raises(FeedbackEmissionError, match="mechanism"):
        enforce_emission_policy(
            {"failure": {"mechanism": {}}, "limitations": []}, ENABLED
        )

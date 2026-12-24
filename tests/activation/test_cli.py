from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.classification.models import ClassificationTrace
from l9_debt_resolver.contracts.errors import SchemaValidationError
from l9_debt_resolver.contracts.models import CIRunEvidence
from l9_debt_resolver.feedback.http_transport import HTTPSFeedbackTransport
from l9_debt_resolver.remediation.errors import ValidationFailedError
from tests.correlation.test_service import SDK_document
from tests.feedback.test_file_transport import event
from tests.runtime.test_remediation_rollback import plan, trace


def _run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    monkeypatch.setattr(sys, "argv", ["l9-debt-resolver", *argv])
    return cli.main()


def _stdout_json(capsys: pytest.CaptureFixture[str]) -> Any:
    captured = capsys.readouterr()
    return json.loads(captured.out.strip())


def _evidence_bundle_document() -> dict[str, Any]:
    raw_hash = hashlib.sha256(b"log").hexdigest()
    return {
        "schema_version": "l9.evidence-bundle/v1",
        "repository": "Quantum-L9/example",
        "revision": "abcdef1234567",
        "redacted_log": (
            'File "/home/runner/work/repo/repo/src/app.py", '
            "line 42, in execute\n"
            "AssertionError\n"
            "Error: Process completed with exit code 1.\n"
        ),
        "evidence": {
            "evidence_id": "evidence_" + "a" * 64,
            "provider": "github_actions",
            "run_id": "100",
            "job_id": "200",
            "job_name": "tests",
            "failed_command": "pytest",
            "conclusion": "failure",
            "log_sha256": raw_hash,
            "log_size_bytes": 3,
            "log_completeness": "complete",
            "authority_class": "RUNTIME_LOG",
            "artifact_provenance": {
                "source": "github_actions_job_log",
                "retrieval_id": "retrieval_" + "b" * 64,
                "retrieved_at": "2026-07-18T00:00:00Z",
            },
            "observed_at": "2026-07-18T00:00:00Z",
            "limitations": [],
        },
        "failed_job": {
            "provider": "github_actions",
            "run_id": "100",
            "job_id": "200",
            "name": "tests",
            "status": "completed",
            "conclusion": "failure",
            "started_at": None,
            "completed_at": None,
            "runner_name": None,
            "labels": [],
            "failed_steps": [
                {"number": 1, "name": "pytest", "conclusion": "failure"},
            ],
        },
    }


def _ci_run_evidence_document() -> dict[str, Any]:
    return CIRunEvidence(
        evidence_id="evidence_" + "a" * 64,
        provider="github_actions",
        run_id="100",
        job_id="200",
        job_name="tests",
        failed_command="pytest",
        conclusion="failure",
        log_sha256=hashlib.sha256(b"log").hexdigest(),
        log_size_bytes=3,
        log_completeness="complete",
        authority_class="RUNTIME_LOG",
        artifact_provenance={},
        observed_at="2026-07-19T00:00:00Z",
        limitations=(),
    ).as_dict()


# The original failure is observed, not asserted: it fails on the unpatched
# ``value = 'old'`` and passes once the plan writes ``value = 'new'``.
_REPRODUCES_ORIGINAL_FAILURE = [
    "python3",
    "-c",
    "import pathlib; raise SystemExit("
    + "0 if \"'new'\" in pathlib.Path('src/app.py').read_text() else 1)",
]
_NEVER_FAILS = ["python3", "-c", "raise SystemExit(0)"]


def _sdk_validation_document(
    *,
    original_failure: list[str] | None = None,
    supplied_result_id: str | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema_version": "l9.sdk-validation-document/v1",
        "validation_plan": {
            "validation_plan_id": "validation-plan-1",
            "repository_snapshot_id": "snapshot-1",
            "classification_id": ("classification_" + "a" * 64),
            "remediation_plan_id": ("remediation_plan_" + "1" * 64),
            "full_gate_required": False,
            "limitations": [],
            "steps": [
                {
                    "step_id": "original",
                    "kind": "original_failure",
                    "command": original_failure or _REPRODUCES_ORIGINAL_FAILURE,
                },
                {
                    "step_id": "test",
                    "kind": "targeted_test",
                    "command": ["python3", "-c", "raise SystemExit(0)"],
                },
                {
                    "step_id": "contract",
                    "kind": "affected_contract",
                    "command": ["python3", "-c", "raise SystemExit(0)"],
                },
                {"step_id": "graph", "kind": "graph_delta", "command": None},
            ],
        },
    }
    if supplied_result_id is not None:
        document["validation_result_id"] = supplied_result_id
    return document


def _write(path: Path, value: Any) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_build_parser_returns_parser() -> None:
    parser = cli.build_parser()
    assert isinstance(parser, argparse.ArgumentParser)


def test_load_classification_trace_round_trips(tmp_path: Path) -> None:
    source = trace()
    path = _write(tmp_path / "trace.json", source.as_dict())
    loaded = cli._load_classification_trace(path)
    assert isinstance(loaded, ClassificationTrace)
    assert loaded.classification_id == source.classification_id
    assert loaded.category == source.category
    assert loaded.matched_signals == source.matched_signals
    assert loaded.remediation_eligibility == source.remediation_eligibility


def test_capabilities(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run(monkeypatch, ["capabilities"]) == 0
    payload = _stdout_json(capsys)
    assert payload["schema_version"] == "l9.resolver-capabilities/v2"


def test_validate_valid_document(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    document = _write(tmp_path / "evidence.json", _ci_run_evidence_document())
    code = _run(
        monkeypatch,
        ["validate", "ci-run-evidence", str(document)],
    )
    assert code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "valid"
    assert payload["schema"] == "ci-run-evidence"
    assert payload["schema_version"] == "l9.resolver-contract-validation/v1"


def test_validate_invalid_document_raises(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    document = _write(
        tmp_path / "bad.json",
        {"schema_version": "l9.ci-run-evidence/v1", "unexpected": True},
    )
    with pytest.raises(SchemaValidationError):
        _run(monkeypatch, ["validate", "ci-run-evidence", str(document)])


def test_correlate_classify(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    bundle_path = _write(
        tmp_path / "bundle.json",
        _evidence_bundle_document(),
    )
    sdk_path = _write(tmp_path / "sdk.json", SDK_document())
    code = _run(
        monkeypatch,
        [
            "correlate-classify",
            "--evidence-bundle",
            str(bundle_path),
            "--SDK-knowledge",
            str(sdk_path),
        ],
    )
    payload = _stdout_json(capsys)
    assert payload["schema_version"] == ("l9.correlation-classification-result/v1")
    category = payload["classification"]["category"]
    assert code == (0 if category != "unsupported" else 2)


def test_acquire_github_run_success(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_acquire(**_: Any) -> dict[str, Any]:
        return {"terminal_state": "evidence_ready"}

    monkeypatch.setattr(cli, "acquire_github_run", fake_acquire)
    code = _run(
        monkeypatch,
        [
            "acquire-github-run",
            "--repository",
            "Quantum-L9/example",
            "--run-id",
            "100",
        ],
    )
    assert code == 0
    assert _stdout_json(capsys)["terminal_state"] == "evidence_ready"


def test_acquire_github_run_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_acquire(**_: Any) -> dict[str, Any]:
        return {"terminal_state": "insufficient_log_evidence"}

    monkeypatch.setattr(cli, "acquire_github_run", fake_acquire)
    code = _run(
        monkeypatch,
        [
            "acquire-github-run",
            "--repository",
            "Quantum-L9/example",
            "--run-id",
            "100",
        ],
    )
    assert code == 2
    capsys.readouterr()


def test_remediate_offline(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    target = workspace / "src/app.py"
    target.parent.mkdir(parents=True)
    before = "value = 'old'\n"
    target.write_text(before, encoding="utf-8")

    trace_path = _write(tmp_path / "trace.json", trace().as_dict())
    plan_doc = _remediation_plan_document(before)
    plan_path = _write(tmp_path / "plan.json", plan_doc)
    sdk_path = _write(
        tmp_path / "sdk-validation.json",
        _sdk_validation_document(),
    )

    code = _run(
        monkeypatch,
        [
            "remediate-offline",
            "--workspace",
            str(workspace),
            "--classification-trace",
            str(trace_path),
            "--remediation-plan",
            str(plan_path),
            "--SDK-validation",
            str(sdk_path),
        ],
    )
    payload = _stdout_json(capsys)
    assert payload["status"] == "validated"
    assert code == 0
    assert target.read_text(encoding="utf-8") == "value = 'new'\n"
    transcript = payload["validation_transcript"]
    # validation_result_id is SDK-owned; Resolver never mints it.
    assert transcript["validation_result_id"] is None
    assert any(
        limitation.startswith("SDK validation result unavailable")
        for limitation in transcript["limitations"]
    )
    assert transcript["steps"][0]["step_id"] == "original:pre_patch"
    assert transcript["steps"][0]["exit_code"] == 1


@pytest.mark.parametrize(
    ("sdk_overrides", "plan_contract_ids"),
    [
        pytest.param(
            {"original_failure": _NEVER_FAILS}, (), id="never-reproducing-failure"
        ),
        pytest.param(
            {"supplied_result_id": "validation-result-1"},
            (),
            id="supplied-result-id",
        ),
        pytest.param({}, ("contract-1",), id="unobservable-contract-ids"),
    ],
)
def test_remediate_offline_rejects_unproven_repair(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sdk_overrides: dict[str, Any],
    plan_contract_ids: tuple[str, ...],
) -> None:
    workspace = tmp_path / "workspace"
    target = workspace / "src/app.py"
    target.parent.mkdir(parents=True)
    before = "value = 'old'\n"
    target.write_text(before, encoding="utf-8")
    trace_path = _write(tmp_path / "trace.json", trace().as_dict())
    plan_path = _write(
        tmp_path / "plan.json",
        _remediation_plan_document(before, expected_contract_ids=plan_contract_ids),
    )
    sdk_path = _write(
        tmp_path / "sdk-validation.json",
        _sdk_validation_document(**sdk_overrides),
    )
    with pytest.raises(ValidationFailedError):
        _run(
            monkeypatch,
            [
                "remediate-offline",
                "--workspace",
                str(workspace),
                "--classification-trace",
                str(trace_path),
                "--remediation-plan",
                str(plan_path),
                "--SDK-validation",
                str(sdk_path),
            ],
        )
    assert target.read_text(encoding="utf-8") == before


def test_publish_feedback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    event_path = _write(tmp_path / "event.json", event().as_dict())
    outbox = tmp_path / "outbox"
    destination = tmp_path / "delivered"
    code = _run(
        monkeypatch,
        [
            "publish-feedback",
            "--event",
            str(event_path),
            "--outbox",
            str(outbox),
            "--transport",
            "json-file",
            "--destination",
            str(destination),
        ],
    )
    payload = _stdout_json(capsys)
    assert payload["status"] in {"delivered", "duplicate"}
    assert code == 0


def test_drain_feedback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    outbox = tmp_path / "outbox"
    destination = tmp_path / "delivered"
    code = _run(
        monkeypatch,
        [
            "drain-feedback",
            "--outbox",
            str(outbox),
            "--transport",
            "json-file",
            "--destination",
            str(destination),
        ],
    )
    assert code == 0
    assert isinstance(_stdout_json(capsys), list)


def test_drain_feedback_absorbs_and_retries_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    from l9_debt_resolver.feedback.outbox import FeedbackOutbox
    from tests.feedback.test_file_transport import event

    # An exhausted dead letter, as a run leaves it when the endpoint is down.
    earlier = tmp_path / "earlier"
    record = FeedbackOutbox(directory=earlier).enqueue(
        event(), now="2026-12-24T00:00:00Z"
    )
    document = record.as_dict()
    document.update(
        state="dead_letter",
        attempt_count=5,
        next_attempt_at=None,
        receipt={
            "receipt_id": "feedback_receipt_" + "e" * 64,
            "event_id": record.event.event_id,
            "idempotency_key": record.event.idempotency_key,
            "transport": "https",
            "status": "dead_letter",
            "attempt_count": 5,
            "provider_status": None,
            "delivered_at": None,
            "response_body_sha256": None,
            "limitations": ["retry_attempts_exhausted"],
        },
    )
    (earlier / f"{record.record_id}.json").write_text(
        json.dumps(document), encoding="utf-8"
    )
    arguments = [
        "drain-feedback",
        "--outbox",
        str(tmp_path / "outbox"),
        "--absorb",
        str(earlier),
        "--retry-exhausted",
        "--stop-when-unavailable",
        "--transport",
        "json-file",
        "--destination",
        str(tmp_path / "delivered"),
    ]
    assert _run(monkeypatch, arguments) == 0
    (receipt,) = _stdout_json(capsys)
    assert receipt["status"] == "delivered"
    assert receipt["event_id"] == record.event.event_id
    # A second drain of the same inputs sends nothing.
    assert _run(monkeypatch, arguments) == 0
    assert _stdout_json(capsys) == []


class _DrainIngress:
    """Stands in for the ingress; nothing here opens a connection."""

    name = "https"

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def deliver(self, feedback_event: object) -> object:
        del feedback_event
        raise self._error


@pytest.mark.parametrize(
    ("error_kind", "limitation"),
    [
        ("permanent", "PermanentDeliveryError"),
        ("retryable", "retry_attempts_exhausted"),
    ],
)
def test_drain_feedback_exits_2_when_a_record_is_not_delivered(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    error_kind: str,
    limitation: str,
) -> None:
    import functools

    from l9_debt_resolver.feedback.errors import (
        PermanentDeliveryError,
        RetryableDeliveryError,
    )
    from l9_debt_resolver.feedback.outbox import FeedbackOutbox
    from tests.feedback.test_file_transport import event

    outbox = tmp_path / "outbox"
    FeedbackOutbox(directory=outbox).enqueue(event(), now="2026-12-24T00:00:00Z")
    error: Exception = (
        PermanentDeliveryError("non-retryable feedback HTTP response 422")
        if error_kind == "permanent"
        else RetryableDeliveryError("feedback endpoint is unavailable")
    )
    monkeypatch.setattr(cli, "_feedback_transport", lambda **_: _DrainIngress(error))
    monkeypatch.setattr(
        cli,
        "FeedbackDeliveryService",
        functools.partial(
            cli.FeedbackDeliveryService,
            maximum_attempts=2,
            initial_delay_seconds=0,
            maximum_delay_seconds=0,
        ),
    )
    code = _run(
        monkeypatch,
        [
            "drain-feedback",
            "--outbox",
            str(outbox),
            "--transport",
            "https",
            "--destination",
            "https://feedback.example/ingest",
        ],
    )
    # The receipts are still printed: the exit code adds to them, as it does
    # for publish-feedback.
    (receipt,) = _stdout_json(capsys)
    assert receipt["status"] == "dead_letter"
    assert receipt["limitations"] == [limitation]
    assert code == 2


def test_feedback_transport_https_requires_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("L9_FEEDBACK_TOKEN", raising=False)
    with pytest.raises(ValueError):
        cli._feedback_transport(
            transport_name="https",
            destination="https://feedback.example/ingest",
            token_environment="L9_FEEDBACK_TOKEN",
        )


def test_feedback_transport_https_with_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("L9_FEEDBACK_TOKEN", "secret-token")
    transport = cli._feedback_transport(
        transport_name="https",
        destination="https://feedback.example/ingest",
        token_environment="L9_FEEDBACK_TOKEN",
    )
    assert isinstance(transport, HTTPSFeedbackTransport)


def _remediation_plan_document(
    before: str,
    *,
    expected_contract_ids: tuple[str, ...] = (),
) -> dict[str, Any]:
    source = plan(before)
    operation = source.operations[0]
    return {
        "schema_version": "l9.remediation-plan/v1",
        "plan_id": source.plan_id,
        "classification_id": source.classification_id,
        "failure_fingerprint": source.failure_fingerprint,
        "repository_snapshot_id": source.repository_snapshot_id,
        "repository_revision": source.repository_revision,
        "remediation_class": source.remediation_class,
        "evidence_ids": list(source.evidence_ids),
        "justification": source.justification,
        "operations": [
            {
                "operation_id": operation.operation_id,
                "path": operation.path,
                "expected_file_sha256": operation.expected_file_sha256,
                "expected_text": operation.expected_text,
                "replacement_text": operation.replacement_text,
                "replacement_sha256": operation.replacement_sha256,
                "evidence_ids": list(operation.evidence_ids),
                "justification": operation.justification,
            }
        ],
        "expected_changed_paths": list(source.expected_changed_paths),
        "expected_package_boundaries": list(source.expected_package_boundaries),
        # Resolver observes no contract ids, so a plan that expects them is
        # unverifiable (unavailable); the known-good plan declares none.
        "expected_contract_ids": list(expected_contract_ids),
        "expected_dependency_edges": list(source.expected_dependency_edges),
        "validation_plan_id": source.validation_plan_id,
        "approval": None,
    }

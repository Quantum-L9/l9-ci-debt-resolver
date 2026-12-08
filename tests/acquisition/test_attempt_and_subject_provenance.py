"""RES-SUBJECT-ATTEMPT: the attempt and the analysed subject reach the evidence.

D-B: `build-feedback-event --attempt-number` used to default to 1 whatever
attempt was acquired. It now reads the attempt the evidence records, and a
caller value that disagrees with it is refused.

D-A: acquisition records the subject the failed job's own log declares in the
evidence provenance, beside the host repository and commit the bundle names.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.acquisition.evidence_bundle import build_evidence_bundle
from l9_debt_resolver.acquisition.models import FailedJob, FailedStep
from l9_debt_resolver.contracts.models import CIRunEvidence
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.providers.github.provider import GitHubActionsProvider
from l9_debt_resolver.providers.github.transport import HTTPResponse

ROOT = Path(__file__).resolve().parents[2]
CEG_LOG = (ROOT / "tests/correlation/fixtures/core-nightly-ceg-job.log").read_bytes()
LOG = "FAILED tests/test_app.py::test_value - AssertionError\n"


def _job(attempt: int | None = None) -> FailedJob:
    return FailedJob(
        provider="github_actions",
        run_id="100",
        job_id="200",
        name="tests",
        status="completed",
        conclusion="failure",
        started_at=None,
        completed_at=None,
        runner_name=None,
        labels=(),
        failed_steps=(FailedStep(number=1, name="pytest", conclusion="failure"),),
        run_attempt=attempt,
    )


def _evidence_bundle(path: Path, attempt: int | None) -> Path:
    provenance: dict[str, Any] = {
        "source": "github_actions_job_log",
        "retrieval_id": "retrieval_" + "b" * 64,
        "retrieved_at": "2026-12-08T00:00:00Z",
    }
    if attempt is not None:
        provenance["run_attempt"] = attempt
    evidence = CIRunEvidence(
        evidence_id="evidence_" + "a" * 64,
        provider="github_actions",
        run_id="100",
        job_id="200",
        job_name="tests",
        failed_command="pytest",
        conclusion="failure",
        log_sha256=hashlib.sha256(LOG.encode()).hexdigest(),
        log_size_bytes=len(LOG),
        log_completeness="complete",
        authority_class="RUNTIME_LOG",
        artifact_provenance=provenance,
        observed_at="2026-12-08T00:00:00Z",
        limitations=(),
    )
    bundle = build_evidence_bundle(
        repository="Quantum-L9/example",
        revision="a" * 40,
        evidence=evidence,
        redacted_log=LOG,
        failed_job=_job(attempt),
    )
    SchemaValidator(schema_root() / "evidence-bundle.schema.json").validate(bundle)
    path.write_text(json.dumps(bundle), encoding="utf-8")
    return path


def _build_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bundle: Path, *extra: str
) -> dict[str, Any]:
    output = tmp_path / "event.json"
    monkeypatch.setenv("L9_FEEDBACK_PSEUDONYM_KEY", "k" * 32)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "l9-debt-resolver",
            "build-feedback-event",
            "--evidence-bundle",
            str(bundle),
            "--no-sdk-evidence",
            "no_analysis_run",
            "--repository",
            "Quantum-L9/example",
            "--run-id",
            "100",
            "--output",
            str(output),
            *extra,
        ],
    )
    assert cli.main() == 0
    event: dict[str, Any] = json.loads(output.read_text(encoding="utf-8"))
    return event


class TestFeedbackAttemptNumber:
    def test_the_evidence_attempt_is_recorded_without_a_flag(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        bundle = _evidence_bundle(tmp_path / "bundle.json", attempt=2)
        event = _build_event(monkeypatch, tmp_path, bundle)
        assert event["failure"]["attempt_number"] == 2

    def test_an_agreeing_override_is_accepted(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        bundle = _evidence_bundle(tmp_path / "bundle.json", attempt=2)
        event = _build_event(monkeypatch, tmp_path, bundle, "--attempt-number", "2")
        assert event["failure"]["attempt_number"] == 2

    def test_a_disagreeing_override_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        bundle = _evidence_bundle(tmp_path / "bundle.json", attempt=2)
        with pytest.raises(SystemExit, match="disagrees with the evidence"):
            _build_event(monkeypatch, tmp_path, bundle, "--attempt-number", "1")
        assert not (tmp_path / "event.json").exists()

    def test_evidence_without_an_attempt_keeps_the_explicit_value(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # Bundles acquired before attempt pinning record none; the caller's
        # value is all there is, as before.
        bundle = _evidence_bundle(tmp_path / "bundle.json", attempt=None)
        event = _build_event(monkeypatch, tmp_path, bundle, "--attempt-number", "3")
        assert event["failure"]["attempt_number"] == 3


class TestAcquireCommand:
    def test_run_attempt_reaches_acquisition(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        seen: dict[str, Any] = {}

        async def fake_acquire(**arguments: Any) -> dict[str, Any]:
            seen.update(arguments)
            return {"terminal_state": "evidence_ready"}

        monkeypatch.setattr(cli, "acquire_github_run", fake_acquire)
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "l9-debt-resolver",
                "acquire-github-run",
                "--repository",
                "Quantum-L9/example",
                "--run-id",
                "100",
                "--run-attempt",
                "1",
            ],
        )
        assert cli.main() == 0
        capsys.readouterr()
        assert seen["run_attempt"] == 1


class _LogTransport:
    async def get_bytes(
        self, path: str, *, accept: str = "application/vnd.github+json"
    ) -> HTTPResponse:
        del path, accept
        return HTTPResponse(
            status=200,
            headers={"content-length": str(len(CEG_LOG))},
            body=CEG_LOG,
        )


class TestSubjectProvenance:
    @pytest.mark.asyncio
    async def test_the_declared_subject_is_recorded_beside_the_host(self) -> None:
        provider = GitHubActionsProvider(token="token")
        provider._transport = _LogTransport()  # type: ignore[assignment]
        acquired = await provider.retrieve_failed_log(
            repository="Quantum-L9/l9-ci-core",
            run_id="47301120016",
            job=_job(attempt=1),
        )
        provenance = acquired.evidence.artifact_provenance
        assert provenance["run_attempt"] == 1
        subject = provenance["subject"]
        assert subject["binding"] == "explicit"
        assert subject["source"] == "sdk_invocation_log"
        assert subject["repository"] == "Quantum-L9/Cognitive.Engine.Graphs"
        assert subject["revision"] == "7e7911e76e139d6c35d4d5e15c6190502327a753"
        assert subject["snapshot_id"] == "7e7911e76e139d6c35d4d5e15c6190502327a753"
        # Every field names its source: here the SDK invocation log line,
        # because no producer-owned structured field carries it for this job.
        assert set(subject["sources"]) == {"repository", "revision", "snapshot_id"}
        assert all(
            value.startswith("log:'Executing SDK command:'")
            for value in subject["sources"].values()
        )
        SchemaValidator(schema_root() / "ci-run-evidence.schema.json").validate(
            acquired.evidence.as_dict()
        )

    @pytest.mark.asyncio
    async def test_a_log_declaring_nothing_records_no_subject(self) -> None:
        class Plain(_LogTransport):
            async def get_bytes(
                self, path: str, *, accept: str = "application/vnd.github+json"
            ) -> HTTPResponse:
                body = LOG.encode()
                return HTTPResponse(
                    status=200, headers={"content-length": str(len(body))}, body=body
                )

        provider = GitHubActionsProvider(token="token")
        provider._transport = Plain()  # type: ignore[assignment]
        acquired = await provider.retrieve_failed_log(
            repository="Quantum-L9/example", run_id="100", job=_job(attempt=1)
        )
        assert "subject" not in acquired.evidence.artifact_provenance

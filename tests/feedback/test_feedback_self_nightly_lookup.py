"""RESOLVER-PREFIX: a nightly leg is recognized in a repository's own nightly too.

Core's `self-nightly.yml` calls `nightly-sink.yml`, and a repository calls
`self-nightly.yml` from a job of its own workflow. GitHub names a job of a
called workflow `<calling job> / <job>`, once per level of calling, so the sink
job "Nightly <owner/name>" appears there as
"<caller> / sink / Nightly <owner/name>". The lookup matched the whole name
against the direct form only, so the bundle that such a run carries was never
looked for and the event said `no_analysis_run`.

The form was read from the job listings of two real self-nightly runs. The run
here is synthetic: `Quantum-L9/example` is the harness's own repository.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.acquisition.subject import declared_subject
from tests.feedback.test_feedback_sink_lookup import (
    CEG_BUNDLE,
    _archive,
    _nightly_bundle,
    _own_run,
    _requested,
)
from tests.feedback.test_feedback_workflow_bundles import (
    ASSERTION_LOG,
    HEAD_SHA,
    REPOSITORY,
    RUN_ID,
    _Job,
    _validate,
)

LEG = f"Nightly {REPOSITORY}"
CALLED_LEG = f"night / sink / {LEG}"
MATRIX_ID = "nightly-quantum-l9-example"
ARTIFACT = f"l9-semgrep-{MATRIX_ID}-{RUN_ID}-1"
ARTIFACT_ID = 7001
MEMBER = f"l9/{MATRIX_ID}/finding-bundle.json"
OWN_LISTING = f"actions/runs/{RUN_ID}/artifacts?per_page=100&page=1"


def _finding_bundle() -> bytes:
    """A real sink bundle, moved to the commit of the synthetic run."""
    bundle = json.loads(CEG_BUNDLE)
    bundle["snapshot"]["revision"] = HEAD_SHA
    return json.dumps(bundle).encode()


def _evidence(job_name: str) -> dict[str, Any]:
    """Evidence as acquisition writes it, with the explicit subject record."""
    snapshot = json.loads(CEG_BUNDLE)["snapshot"]["snapshot_id"]
    log = (
        f"Executing SDK command: l9-ci analyze --snapshot-id {snapshot} "
        f"--repository {REPOSITORY} --revision {HEAD_SHA}\n{ASSERTION_LOG}"
    )
    bundle = _nightly_bundle(job_name, job_id="200")
    bundle["redacted_log"] = log
    evidence = bundle["evidence"]
    evidence["run_id"] = bundle["failed_job"]["run_id"] = RUN_ID
    evidence["log_sha256"] = hashlib.sha256(log.encode()).hexdigest()
    evidence["log_size_bytes"] = len(log.encode())
    subject = declared_subject(log)
    assert subject is not None
    evidence["artifact_provenance"].update(run_attempt=1, subject=subject.as_dict())
    return bundle


def _self_nightly(tmp_path: Path, job_name: str) -> _Job:
    """One failed job of a run that carries its own nightly bundle."""
    job = _Job(tmp_path, [_evidence(job_name)])
    job.routes[OWN_LISTING] = {
        "artifacts": [{"id": ARTIFACT_ID, "name": ARTIFACT, "expired": False}]
    }
    archive = _archive(tmp_path, "own.zip", {MEMBER: _finding_bundle()})
    job.routes[f"actions/artifacts/{ARTIFACT_ID}/zip"] = {"file": str(archive)}
    return job


@pytest.mark.parametrize(
    "job_name",
    [
        LEG,
        CALLED_LEG,
        f"night / {LEG}",
        # The calling job's name is the repository's own choice.
        f"L9 nightly (own / run) / sink / {LEG}",
    ],
)
def test_the_direct_and_the_called_form_resolve_to_the_same_repository(
    tmp_path: Path, job_name: str
) -> None:
    job = _self_nightly(tmp_path, job_name)

    outputs = job.run(until="Locate SDK finding bundle")

    own = _own_run(job)
    (selection,) = own["selections"]
    assert selection["job_name"] == job_name
    assert selection["subject_repository"] == REPOSITORY
    assert selection["artifact_name"] == ARTIFACT
    assert selection["member"] == MEMBER
    (record,) = own["records"].values()
    assert record["mode"] == "subject"
    assert record["subject_repository"] == REPOSITORY
    assert record["subject_revision"] == HEAD_SHA
    assert outputs["sdk-evidence"] == "per_bundle"
    assert not any("head_sha=" in url for url in _requested(job))


def test_the_event_of_a_called_leg_carries_the_runs_own_sdk_evidence(
    tmp_path: Path,
) -> None:
    job = _self_nightly(tmp_path, CALLED_LEG)

    job.run(until="Build feedback event")

    (built,) = job.invocations("build-feedback-event")
    assert "--SDK-knowledge" in built
    assert "--no-sdk-evidence" not in built
    (path,) = (job.root / "feedback-events").glob("event_*.json")
    event = json.loads(path.read_text("utf-8"))
    _validate(event)
    assert event["correlation"]["capability_profile"], event["limitations"]


@pytest.mark.parametrize(
    "job_name",
    [
        pytest.param(
            "night / sink / Nightly Quantum-L9/another", id="another-repository"
        ),
        pytest.param(f"night / sink / {LEG}-two", id="own-name-as-a-prefix"),
        pytest.param(f"night / sink / {LEG} / Publish", id="leg-is-only-a-caller"),
        pytest.param(f"night / sink / {LEG} (retry)", id="text-after-the-name"),
        pytest.param(f"night / sink / Weekly {LEG}", id="text-before-nightly"),
        pytest.param(f"Report on {LEG}", id="text-without-a-separator"),
        pytest.param(f"night/{LEG}", id="slash-without-spaces"),
        pytest.param(f" / {LEG}", id="no-calling-job"),
        pytest.param(f"night / suite / Full suite {REPOSITORY}", id="full-suite-leg"),
        pytest.param(f"night / sink / nightly {REPOSITORY}", id="other-case"),
        pytest.param("night / sink / Nightly deep tests", id="no-repository"),
    ],
)
def test_a_look_alike_name_is_not_a_nightly_leg(tmp_path: Path, job_name: str) -> None:
    # The run does carry a nightly bundle, so only the name can refuse it.
    job = _self_nightly(tmp_path, job_name)

    outputs = job.run(until="Locate SDK finding bundle")

    own = _own_run(job)
    assert own["status"] == "not_nightly"
    assert own["selections"] == []
    assert not any(f"actions/runs/{RUN_ID}/artifacts" in u for u in _requested(job))
    assert outputs["sdk-absence-reason"] == "no_analysis_run"

"""Build-only mode of the feedback workflow, and the optional acquire token.

`resolver-feedback.yml` takes `publish` (default true). With `publish: false`
the chain stops after the build: nothing is drained, nothing is published, no
outbox is written or uploaded, and a reduced record of what was built is kept
as an artifact of the calling run (docs/specs/RES-BUILD-ONLY.md, 2026-12-29).
The optional secret `L9_ACQUIRE_TOKEN` reads a failed run in another
repository than the caller.

The declaration tests hold the caller interface: a caller that passes neither
gets the workflow it had. The behaviour tests run the workflow's own scripts,
read from the YAML, through the harness of
`tests/feedback/test_feedback_workflow_bundles.py`.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.feedback.test_feedback_workflow_bundles import (
    ASSERTION_LOG,
    HOST_RUN_ID,
    IMPORT_LOG,
    REPOSITORY,
    RUN_ID,
    WORKFLOW,
    _bundle,
    _Job,
    _steps,
)

ACQUIRE_TOKEN = "${{ secrets.L9_ACQUIRE_TOKEN || github.token }}"
CALLER_TOKEN = "${{ github.token }}"
DRAIN = "Drain earlier undelivered feedback"
RECORD = "Record what was built"
KEEP = "Keep the built-event record"
# The steps that read the failed run's repository through the GitHub API.
TARGET_READERS = {
    "Acquire failed run": "GITHUB_TOKEN",
    "Locate SDK finding bundle": "GH_TOKEN",
}
ARTIFACT = f"resolver-feedback-built-quantum-l9-example-{RUN_ID}-1-{HOST_RUN_ID}-1"
EVENT_FIELDS = {
    "event_id",
    "event_type",
    "fingerprint",
    "category",
    "confidence_bucket",
    "terminal_state",
    "validation_result",
    "finding_count",
    "contract_count",
    "entity_count",
    "related_test_count",
    "limitation_count",
}


def _document() -> dict[Any, Any]:
    document: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document


def _call() -> dict[str, Any]:
    """`on` parses as True under YAML 1.1."""
    return dict(_document()[True]["workflow_call"])


def _condition(step: dict[str, Any]) -> str:
    return " ".join(str(step.get("if", "")).split())


# --- the caller interface ---------------------------------------------------


def test_publish_is_an_optional_boolean_that_defaults_to_true() -> None:
    publish = _call()["inputs"]["publish"]
    assert publish["type"] == "boolean"
    assert publish["default"] is True
    assert not publish.get("required")


def test_existing_callers_owe_nothing_new() -> None:
    call = _call()
    assert set(call["inputs"]) == {
        "run-id",
        "repository",
        "attempt-number",
        "resolver_revision",
        "publish",
        # Optional, default false (tests/contracts/test_observed_stage.py).
        "include-observed-stage",
    }
    required_inputs = {n for n, spec in call["inputs"].items() if spec.get("required")}
    assert required_inputs == {"run-id", "resolver_revision"}
    assert set(call["secrets"]) == {
        "L9_FEEDBACK_TOKEN",
        "L9_FEEDBACK_PSEUDONYM_KEY",
        "L9_ACQUIRE_TOKEN",
    }
    required_secrets = {
        n for n, spec in call["secrets"].items() if spec.get("required")
    }
    assert required_secrets == {"L9_FEEDBACK_TOKEN", "L9_FEEDBACK_PSEUDONYM_KEY"}
    assert call["secrets"]["L9_ACQUIRE_TOKEN"]["required"] is False


# --- what build-only switches off and on ------------------------------------


def test_build_only_gates_off_every_step_that_sends_or_keeps_an_outbox() -> None:
    steps = _steps()
    assert _condition(steps[DRAIN]) == "inputs.publish"
    assert _condition(steps["Publish feedback"]) == (
        "inputs.publish && steps.acquire.outputs.usable == 'true'"
    )
    assert _condition(steps["Preserve the outbox"]).startswith(
        "always() && inputs.publish && (failure() ||"
    )
    # Fails only on what the drain reported, and the drain did not run.
    assert _condition(steps["Fail while earlier feedback is still undelivered"]) == (
        "steps.drain.outputs.remaining != '' && steps.drain.outputs.remaining != '0'"
    )


def test_the_ingress_token_reaches_only_steps_that_need_publish() -> None:
    holders = [
        name
        for name, step in _steps().items()
        if "L9_FEEDBACK_TOKEN" in json.dumps(step)
    ]
    assert holders == [DRAIN, "Publish feedback"]
    for name in holders:
        assert _condition(_steps()[name]).startswith("inputs.publish"), name


def test_only_gated_steps_write_or_upload_the_outbox() -> None:
    for name, step in _steps().items():
        if "resolver-feedback-outbox" in json.dumps(step):
            assert "inputs.publish" in _condition(step), name
            assert "!inputs.publish" not in _condition(step), name


def test_build_only_gates_on_the_record_and_its_artifact() -> None:
    steps = _steps()
    assert _condition(steps[RECORD]) == (
        "always() && !inputs.publish && (steps.acquire.outcome == 'success' || "
        "steps.acquire.outcome == 'failure')"
    )
    keep = steps[KEEP]
    assert _condition(keep) == (
        "always() && !inputs.publish && steps.built.outputs.artifact-name != ''"
    )
    assert keep["with"]["name"] == "${{ steps.built.outputs.artifact-name }}"
    # The record only: never the events, the evidence or the acquisition report.
    assert keep["with"]["path"] == "feedback-built/record.json"
    assert keep["with"]["retention-days"] <= 14
    assert "overwrite" not in keep["with"]
    names = list(steps)
    assert names.index("Build feedback event") < names.index(RECORD) < names.index(KEEP)
    # No credential of any kind is in the record step's environment.
    assert "secrets." not in json.dumps(steps[RECORD])
    assert "github.token" not in json.dumps(steps[RECORD])


# --- the acquire token ------------------------------------------------------


def test_the_acquire_token_reads_the_failed_run_and_nothing_else() -> None:
    document = _document()
    steps = _steps()
    holders = {
        name: step for name, step in steps.items() if "L9_ACQUIRE_TOKEN" in str(step)
    }
    assert set(holders) == set(TARGET_READERS)
    for name, variable in TARGET_READERS.items():
        env = steps[name]["env"]
        # Falls back to the caller's token when the secret is not passed.
        assert env[variable] == ACQUIRE_TOKEN, name
        assert [k for k, v in env.items() if "L9_ACQUIRE_TOKEN" in str(v)] == [variable]
        # Never written into the script, where it could be echoed.
        assert "L9_ACQUIRE_TOKEN" not in steps[name]["run"]
    # Not at workflow or job level, where every step would inherit it.
    assert "L9_ACQUIRE_TOKEN" not in str(document.get("env", {}))
    assert "L9_ACQUIRE_TOKEN" not in str(document["jobs"]["feedback"].get("env", {}))


def test_every_step_that_reads_the_failed_runs_repository_uses_it() -> None:
    for name, step in _steps().items():
        script = str(step.get("run", ""))
        reads_target = "acquire-github-run" in script or (
            "api.github.com/repos/" in script
            and "REPOSITORY" in (step.get("env") or {})
        )
        assert reads_target == (name in TARGET_READERS), name


def test_the_calling_repositorys_outbox_is_read_with_the_callers_token() -> None:
    drain = _steps()[DRAIN]
    assert drain["env"]["GH_TOKEN"] == CALLER_TOKEN
    assert drain["env"]["HOST_REPOSITORY"] == "${{ github.repository }}"
    assert "HOST_REPOSITORY" in drain["run"] and "'REPOSITORY'" not in drain["run"]


def test_the_acquire_token_is_used_when_passed_and_the_callers_otherwise(
    tmp_path: Path,
) -> None:
    probe = {
        "name": "probe",
        "env": {"GITHUB_TOKEN": ACQUIRE_TOKEN},
        "run": 'printf %s "$GITHUB_TOKEN" > token.txt',
    }
    job = _Job(tmp_path, [])
    job._step(probe)
    assert (job.root / "token.txt").read_text() == "token-not-used"
    job.secrets["L9_ACQUIRE_TOKEN"] = "acquire-token"
    job._step(probe)
    assert (job.root / "token.txt").read_text() == "acquire-token"


# --- the scripts, run -------------------------------------------------------


def _build_only(tmp_path: Path, bundles: list[dict[str, Any]]) -> _Job:
    job = _Job(tmp_path, bundles)
    job.publish = False
    return job


def _record(job: _Job) -> dict[str, Any]:
    job._step(_steps()[RECORD])
    record: dict[str, Any] = json.loads(
        (job.root / "feedback-built" / "record.json").read_text("utf-8")
    )
    return record


def test_build_only_builds_every_event_and_sends_none(tmp_path: Path) -> None:
    job = _build_only(
        tmp_path,
        [
            _bundle(log=ASSERTION_LOG, job_id="200"),
            _bundle(log=IMPORT_LOG, job_id="201"),
        ],
    )
    outputs = job.run()

    assert outputs["usable"] == "true"
    assert len(job.invocations("build-feedback-event")) == 2
    assert job.invocations("publish-feedback") == []
    assert job.invocations("drain-feedback") == []
    # Nothing a later run could drain and send.
    assert not (job.root / "resolver-feedback-outbox").exists()
    assert not list(job.root.rglob("feedback_outbox_*.json"))

    record = _record(job)
    assert job.outputs()["artifact-name"] == ARTIFACT
    assert record["schema"] == "l9.resolver-feedback-built-record/v1"
    assert record["published"] is False
    assert record["target"] == {
        "repository": REPOSITORY,
        "run_id": RUN_ID,
        "run_attempt": 1,
    }
    assert record["acquisition"] == {
        "terminal_state": "evidence_ready",
        "bundle_count": 2,
    }
    assert record["sdk_evidence"] == {"status": "absent", "reason": "no_analysis_run"}
    assert record["event_count"] == 2
    built = {
        event["event_id"]: event
        for event in (
            json.loads(path.read_text("utf-8"))
            for path in (job.root / "feedback-events").glob("event_*.json")
        )
    }
    assert {item["event_id"] for item in record["events"]} == set(built)
    for item in record["events"]:
        event = built[item["event_id"]]
        assert set(item) == EVENT_FIELDS
        assert item["fingerprint"] == event["failure"]["fingerprint"]
        assert item["category"] == event["failure"]["category"]
        assert item["terminal_state"] == "new_failure"
        assert item["validation_result"] == "not_run"
        assert item["limitation_count"] == len(event["limitations"])
    # Neither pseudonym, no free text and no hashed provenance leaves the runner.
    text = json.dumps(record)
    assert "repository_" not in text
    for event in built.values():
        assert event["repository_pseudonym"] not in text
        assert event["idempotency_key"] not in text
        for limitation in event["limitations"]:
            assert limitation not in text


def test_build_only_keeps_the_lookup_detail_out_of_the_job_log(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    job = _build_only(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])
    job.routes[f"actions/runs/{RUN_ID}"]["head_branch"] = "private/branch-name"
    job.run()
    _record(job)

    printed = "".join(capfd.readouterr())
    assert "private/branch-name" not in printed
    assert "head_branch" not in printed
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--branch") == "unknown"


def test_publishing_still_prints_the_lookup_and_passes_the_branch(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    job = _Job(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])
    job.run()

    assert '"head_branch": "main"' in "".join(capfd.readouterr())
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--branch") == "main"
    assert len(job.invocations("publish-feedback")) == 1


def test_the_branch_is_no_part_of_the_event(tmp_path: Path) -> None:
    """Build-only and publishing build the same event from the same evidence."""
    events = []
    for publish in (True, False):
        scratch = tmp_path / str(publish)
        scratch.mkdir()
        job = _Job(scratch, [_bundle(log=ASSERTION_LOG, job_id="200")])
        job.publish = publish
        job.run()
        (path,) = (job.root / "feedback-events").glob("event_*.json")
        event = json.loads(path.read_text("utf-8"))
        event.pop("occurred_at")
        events.append(event)
    assert events[0] == events[1]


def test_build_only_with_no_usable_evidence_records_that_and_succeeds(
    tmp_path: Path,
) -> None:
    job = _build_only(tmp_path, [])
    job.env["SHIM_TERMINAL_STATE"] = "clean"
    outputs = job.run()

    assert outputs["usable"] == "false"
    assert job.invocations("build-feedback-event") == []
    record = _record(job)
    assert record["acquisition"] == {"terminal_state": "clean", "bundle_count": 0}
    assert record["sdk_evidence"] == {"status": None, "reason": None}
    assert record["event_count"] == 0 and record["events"] == []
    assert job.outputs()["artifact-name"] == ARTIFACT


def test_an_acquisition_that_left_no_report_is_recorded_as_unknown(
    tmp_path: Path,
) -> None:
    job = _build_only(tmp_path, [])
    record = _record(job)

    assert record["acquisition"] == {"terminal_state": None, "bundle_count": None}
    assert record["events"] == []


def test_a_built_value_outside_its_contract_shape_is_not_recorded(
    tmp_path: Path,
) -> None:
    job = _build_only(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])
    job.run()
    (path,) = (job.root / "feedback-events").glob("event_*.json")
    event = json.loads(path.read_text("utf-8"))
    event["failure"]["category"] = "src/private/module.py failed"
    path.write_text(json.dumps(event), encoding="utf-8")

    with pytest.raises(subprocess.CalledProcessError):
        job._step(_steps()[RECORD])
    assert not (job.root / "feedback-built" / "record.json").exists()
    assert "artifact-name" not in job.outputs()


def test_a_malformed_revision_still_fails_before_anything_runs() -> None:
    steps = _steps()
    names = list(steps)
    guard = steps["Require the resolver revision"]
    assert names.index("Require the resolver revision") == 0
    assert "if" not in guard
    assert "exit 2" in guard["run"]
    # The record needs acquisition to have run, so a refused revision leaves none.
    assert "steps.acquire.outcome" in _condition(steps[RECORD])

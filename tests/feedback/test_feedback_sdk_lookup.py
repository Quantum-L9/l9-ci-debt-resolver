"""The feedback workflow finds the failed run's SDK evidence; it never writes it.

At the pin, `resolver-feedback.yml` hand-wrote `findings: []` for every failed
run, although the repository's own L9 Analysis run uploads a real
`l9.finding-bundle/v1` for the same head commit (campaign finding NF17). The
"Locate SDK finding bundle" step replaces that with a lookup:

    failed run head_sha
    -> actions/runs?head_sha=<sha>, path == .github/workflows/l9-analysis.yml
    -> artifact l9-semgrep-pr-semgrep-<run_id>-<attempt>
    -> l9/pr-semgrep/finding-bundle.json
    -> l9-debt-resolver build-sdk-knowledge

Each way of not finding a bundle is an explicit absence with a reason. The
fixture `l9-analysis-46599440582-finding-bundle.json` is the real bundle from
Resolver L9 Analysis run 46599440582 (artifact 15462163690), the analysis of
failed run 46599440005's head 5ea41a6b. Its snapshot.revision is the
pull-request merge commit, not the head, and is carried through unchanged.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tests.feedback.test_feedback_workflow_bundles import (
    ASSERTION_LOG,
    HEAD_SHA,
    ROOT,
    RUN_ID,
    _bundle,
    _Job,
    _validate,
)

HERE = Path(__file__).resolve().parent
WITNESS = HERE / "fixtures" / "l9-analysis-46599440582-finding-bundle.json"
WITNESS_REVISION = "325237cfc457bce334ab59ffd6b3e0983565b47a"
NATIVE = ROOT / "tests" / "fixtures" / "sdk" / "native-finding-bundle.json"
ANALYSIS = ".github/workflows/l9-analysis.yml"
MEMBER = "l9/pr-semgrep/finding-bundle.json"
RUNS = f"actions/runs?head_sha={HEAD_SHA}&per_page=100"


def _analysis_run(
    run_id: int,
    *,
    attempt: int = 1,
    conclusion: str | None = "success",
    status: str = "completed",
    path: str = ANALYSIS,
    head_sha: str = HEAD_SHA,
) -> dict[str, Any]:
    return {
        "id": run_id,
        "run_attempt": attempt,
        "status": status,
        "conclusion": conclusion,
        "path": path,
        "head_sha": head_sha,
        "event": "pull_request",
    }


def _artifact_name(run_id: int, attempt: int = 1) -> str:
    return f"l9-semgrep-pr-semgrep-{run_id}-{attempt}"


def _archive(tmp_path: Path, members: dict[str, bytes]) -> Path:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    path = tmp_path / "artifact.zip"
    path.write_bytes(buffer.getvalue())
    return path


def _merge_commit(revision: str, *parents: str) -> dict[str, Any]:
    return {"sha": revision, "parents": [{"sha": parent} for parent in parents]}


def _serve(
    job: _Job,
    tmp_path: Path,
    *,
    runs: list[dict[str, Any]],
    artifacts: dict[int, list[dict[str, Any]]] | None = None,
    archive: Path | None = None,
) -> None:
    job.routes[RUNS] = {"workflow_runs": runs}
    # The witness bundle was analysed at the merge of HEAD_SHA into the base.
    job.routes[f"commits/{WITNESS_REVISION}"] = _merge_commit(
        WITNESS_REVISION, "b" * 40, HEAD_SHA
    )
    native = json.loads(NATIVE.read_text("utf-8"))["snapshot"]["revision"]
    job.routes[f"commits/{native}"] = _merge_commit(native, "b" * 40, HEAD_SHA)
    for run_id, items in (artifacts or {}).items():
        for item in items:
            route = f"actions/runs/{run_id}/artifacts?name={item['name']}&per_page=100"
            job.routes[route] = {"artifacts": items}
            if archive is not None:
                job.routes[f"actions/artifacts/{item['id']}/zip"] = {
                    "file": str(archive)
                }


def _job(tmp_path: Path) -> _Job:
    return _Job(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])


def _knowledge(job: _Job) -> dict[str, Any]:
    return json.loads((job.root / "sdk-knowledge.json").read_text("utf-8"))


def test_the_witness_bundle_becomes_the_knowledge_document(tmp_path: Path) -> None:
    job = _job(tmp_path)
    archive = _archive(tmp_path, {MEMBER: WITNESS.read_bytes()})
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(46599440582)],
        artifacts={
            46599440582: [
                {"id": 15462163690, "name": _artifact_name(46599440582)},
            ]
        },
        archive=archive,
    )

    outputs = job.run(until="Locate SDK finding bundle")

    assert outputs["sdk-evidence"] == "present"
    assert outputs["sdk-absence-reason"] == ""
    assert outputs["analysis-run-id"] == "46599440582"
    assert outputs["head-sha"] == HEAD_SHA
    # The analysed commit is recorded as it is, never rewritten to the head.
    assert outputs["analysis-revision"] == WITNESS_REVISION
    (built,) = job.invocations("build-sdk-knowledge")
    assert built[1] == "sdk/finding-bundle.json"
    document = _knowledge(job)
    assert document["schema_version"] == "l9.sdk-knowledge-document/v1"
    assert document["revision"] == WITNESS_REVISION
    assert document["findings"] == []


def test_findings_in_the_bundle_reach_the_knowledge_document(
    tmp_path: Path,
) -> None:
    native = json.loads(NATIVE.read_text("utf-8"))
    assert native["findings"], "fixture must carry findings"
    job = _job(tmp_path)
    archive = _archive(tmp_path, {MEMBER: NATIVE.read_bytes()})
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(700)],
        artifacts={700: [{"id": 9, "name": _artifact_name(700)}]},
        archive=archive,
    )

    outputs = job.run(until="Locate SDK finding bundle")

    assert outputs["sdk-evidence"] == "present"
    document = _knowledge(job)
    assert len(document["findings"]) == len(native["findings"])
    assert document["revision"] == native["snapshot"]["revision"]


def test_the_latest_analysis_attempt_names_the_artifact(tmp_path: Path) -> None:
    job = _job(tmp_path)
    archive = _archive(tmp_path, {MEMBER: WITNESS.read_bytes()})
    _serve(
        job,
        tmp_path,
        runs=[
            _analysis_run(600),
            _analysis_run(701, attempt=2),
            _analysis_run(800, path=".github/workflows/org-ci.yml"),
            _analysis_run(900, head_sha="f" * 40),
        ],
        artifacts={701: [{"id": 11, "name": _artifact_name(701, 2)}]},
        archive=archive,
    )

    outputs = job.run(until="Locate SDK finding bundle")

    assert outputs["sdk-evidence"] == "present"
    assert outputs["analysis-run-id"] == "701"


@pytest.mark.parametrize(
    ("runs", "artifacts", "reason"),
    [
        ([], {}, "no_analysis_run"),
        (
            [_analysis_run(800, path=".github/workflows/org-ci.yml")],
            {},
            "no_analysis_run",
        ),
        (
            [_analysis_run(701, status="in_progress", conclusion=None)],
            {},
            "analysis_run_incomplete",
        ),
        (
            [_analysis_run(701, conclusion="failure")],
            {},
            "analysis_run_not_successful",
        ),
        ([_analysis_run(701)], {701: []}, "artifact_missing"),
        (
            [_analysis_run(701)],
            {701: [{"id": 5, "name": _artifact_name(701), "expired": True}]},
            "artifact_expired",
        ),
    ],
)
def test_each_way_of_not_finding_a_bundle_is_an_explicit_absence(
    tmp_path: Path,
    runs: list[dict[str, Any]],
    artifacts: dict[int, list[dict[str, Any]]],
    reason: str,
) -> None:
    job = _job(tmp_path)
    _serve(job, tmp_path, runs=runs, artifacts=artifacts)
    for run_id, items in artifacts.items():
        if not items:
            route = (
                f"actions/runs/{run_id}/artifacts?name={_artifact_name(run_id)}"
                "&per_page=100"
            )
            job.routes[route] = {"artifacts": []}

    outputs = job.run(until="Locate SDK finding bundle")

    assert outputs["sdk-evidence"] == "absent"
    assert outputs["sdk-absence-reason"] == reason
    assert job.invocations("build-sdk-knowledge") == []
    assert not (job.root / "sdk-knowledge.json").exists()


@pytest.mark.parametrize(
    ("members", "reason"),
    [
        ({"l9/pr-semgrep/gate-result.json": b"{}"}, "artifact_missing_finding_bundle"),
        # An evidence bundle where the finding bundle should be is refused: the
        # finding-bundle adapter never sees an l9.evidence-bundle/v1.
        (
            {MEMBER: json.dumps(_bundle(log=ASSERTION_LOG, job_id="1")).encode()},
            "artifact_not_a_finding_bundle",
        ),
    ],
)
def test_an_artifact_without_a_finding_bundle_is_an_absence(
    tmp_path: Path, members: dict[str, bytes], reason: str
) -> None:
    job = _job(tmp_path)
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(701)],
        artifacts={701: [{"id": 5, "name": _artifact_name(701)}]},
        archive=_archive(tmp_path, members),
    )

    outputs = job.run(until="Locate SDK finding bundle")

    assert outputs["sdk-evidence"] == "absent"
    assert outputs["sdk-absence-reason"] == reason
    assert job.invocations("build-sdk-knowledge") == []


def _served_witness(tmp_path: Path, bundle: bytes | None = None) -> _Job:
    job = _job(tmp_path)
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(46599440582)],
        artifacts={
            46599440582: [
                {"id": 15462163690, "name": _artifact_name(46599440582)},
            ]
        },
        archive=_archive(tmp_path, {MEMBER: bundle or WITNESS.read_bytes()}),
    )
    return job


def test_a_merge_commit_of_the_head_binds_the_knowledge(tmp_path: Path) -> None:
    job = _served_witness(tmp_path)

    outputs = job.run(until="Locate SDK finding bundle")

    assert outputs["sdk-evidence"] == "present"
    assert outputs["sdk-binding"] == "merge_commit"
    commit = json.loads((job.root / "sdk" / "knowledge-commit.json").read_text())
    assert commit["sha"] == WITNESS_REVISION


def test_knowledge_at_the_head_itself_needs_no_binding(tmp_path: Path) -> None:
    bundle = json.loads(WITNESS.read_text("utf-8"))
    bundle["snapshot"]["revision"] = HEAD_SHA
    bundle["snapshot"]["snapshot_id"] = HEAD_SHA
    job = _served_witness(tmp_path, json.dumps(bundle).encode())

    outputs = job.run()

    assert outputs["sdk-binding"] == "direct"
    assert not (job.root / "sdk" / "knowledge-commit.json").exists()
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--SDK-knowledge") == "sdk-knowledge.json"
    assert "--sdk-knowledge-for-head" not in built


@pytest.mark.parametrize(
    ("commit", "reason"),
    [
        # The head is not a parent: some other commit's analysis.
        (_merge_commit(WITNESS_REVISION, "b" * 40, "c" * 40), "revision_unbound"),
        # One parent is not a merge commit, even if it is the head.
        (_merge_commit(WITNESS_REVISION, HEAD_SHA), "revision_unbound"),
        # The commit could not be read: the relation is never assumed.
        (None, "revision_binding_unverified"),
    ],
)
def test_knowledge_that_cannot_be_bound_to_the_head_is_an_absence(
    tmp_path: Path, commit: dict[str, Any] | None, reason: str
) -> None:
    job = _served_witness(tmp_path)
    if commit is None:
        del job.routes[f"commits/{WITNESS_REVISION}"]
    else:
        job.routes[f"commits/{WITNESS_REVISION}"] = commit

    outputs = job.run()

    assert outputs["sdk-evidence"] == "absent"
    assert outputs["sdk-absence-reason"] == reason
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--no-sdk-evidence") == reason
    (event,) = job.published_events()
    assert f"no SDK evidence: {reason}" in event["limitations"]


def test_the_witness_reaches_the_published_event_bound_to_its_head(
    tmp_path: Path,
) -> None:
    job = _served_witness(tmp_path)

    outputs = job.run()

    assert outputs["sdk-binding"] == "merge_commit"
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--SDK-knowledge") == "sdk-knowledge.json"
    assert job.flag(built, "--sdk-knowledge-for-head") == HEAD_SHA
    assert job.flag(built, "--sdk-knowledge-commit") == "sdk/knowledge-commit.json"
    (event,) = job.published_events()
    _validate(event)
    merge = hashlib.sha256(WITNESS_REVISION.encode()).hexdigest()
    head = hashlib.sha256(HEAD_SHA.encode()).hexdigest()
    assert (
        f"sdk evidence bound via PR merge commit sha256:{merge} (parent sha256:{head})"
    ) in event["limitations"]
    assert not any(item.startswith("no SDK evidence") for item in event["limitations"])


def test_a_run_without_analysis_publishes_an_explicit_absence(tmp_path: Path) -> None:
    job = _job(tmp_path)
    _serve(job, tmp_path, runs=[])

    job.run()

    assert not (job.root / "sdk-knowledge.json").exists()
    assert not (job.root / "sdk-knowledge-pinned.json").exists()
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--no-sdk-evidence") == "no_analysis_run"
    (event,) = job.published_events()
    _validate(event)
    assert "no SDK evidence: no_analysis_run" in event["limitations"]
    assert event["correlation"]["finding_ids"] == []


def test_bundle_findings_reach_the_event_correlation(tmp_path: Path) -> None:
    # The failed log names a file the native bundle has a finding in, so the
    # finding is correlated into the event (E09 on a fixture; a real failed run
    # with a non-empty bundle is still needed for acceptance). The bundle is
    # analysed at the head itself, so no merge-commit binding is involved.
    log = (
        'File "/home/runner/work/repo/repo/src/pr_repair/repair/repair_executor.py", '
        "line 60, in run\n"
        "RuntimeError: repair failed\n"
        "Error: Process completed with exit code 1.\n"
    )
    native = json.loads(NATIVE.read_text("utf-8"))
    native["snapshot"]["revision"] = HEAD_SHA
    native["snapshot"]["snapshot_id"] = HEAD_SHA
    job = _Job(tmp_path, [_bundle(log=log, job_id="200")])
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(700)],
        artifacts={700: [{"id": 9, "name": _artifact_name(700)}]},
        archive=_archive(tmp_path, {MEMBER: json.dumps(native).encode()}),
    )

    outputs = job.run()

    assert outputs["sdk-binding"] == "direct"
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--SDK-knowledge") == "sdk-knowledge.json"
    (event,) = job.published_events()
    _validate(event)
    assert event["correlation"]["finding_ids"]
    assert event["correlation"]["entity_count"] >= 1


# Audit #86 (RES-KNOWLEDGE, auditor-2): the SDK lookup is evidence about the
# failure, never a precondition for reporting it. Before this PR the workflow
# made no GitHub API call between acquisition and publication; now any HTTP
# error in "Locate SDK finding bundle" (set -euo pipefail around curl -f) fails
# the job, and the failed run's feedback is never published. The lane requires
# an unavailable bundle to be recorded as an explicit no-SDK-evidence outcome.
@pytest.mark.parametrize(
    "missing_route",
    [
        RUNS,  # the head_sha lookup itself errors
        "actions/artifacts/5/zip",  # listed live, gone at download (expiry race, 410)
    ],
)
def test_audit_an_unreachable_sdk_lookup_still_publishes_the_feedback(
    tmp_path: Path, missing_route: str
) -> None:
    job = _job(tmp_path)
    archive = _archive(tmp_path, {MEMBER: WITNESS.read_bytes()})
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(701)],
        artifacts={701: [{"id": 5, "name": _artifact_name(701)}]},
        archive=archive,
    )
    del job.routes[missing_route]

    job.run()

    (event,) = job.published_events()
    _validate(event)


@pytest.mark.parametrize(
    ("failing_route", "reason"),
    [
        (RUNS, "lookup_unavailable"),
        (
            f"actions/runs/701/artifacts?name={_artifact_name(701)}&per_page=100",
            "lookup_unavailable",
        ),
        ("actions/artifacts/5/zip", "artifact_download_failed"),
    ],
)
def test_each_lookup_api_failure_is_a_named_absence(
    tmp_path: Path, failing_route: str, reason: str
) -> None:
    job = _job(tmp_path)
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(701)],
        artifacts={701: [{"id": 5, "name": _artifact_name(701)}]},
        archive=_archive(tmp_path, {MEMBER: WITNESS.read_bytes()}),
    )
    del job.routes[failing_route]

    outputs = job.run()

    assert outputs["sdk-evidence"] == "absent"
    assert outputs["sdk-absence-reason"] == reason
    assert job.invocations("build-sdk-knowledge") == []
    (event,) = job.published_events()
    _validate(event)


def test_a_bundle_the_resolver_cannot_read_is_a_named_absence(
    tmp_path: Path,
) -> None:
    # Declares l9.finding-bundle/v1 but has no snapshot revision, which
    # build-sdk-knowledge refuses: the feedback still goes out.
    bundle = json.loads(WITNESS.read_text("utf-8"))
    del bundle["snapshot"]["revision"]
    job = _served_witness(tmp_path, json.dumps(bundle).encode())

    outputs = job.run()

    assert outputs["sdk-evidence"] == "absent"
    assert outputs["sdk-absence-reason"] == "knowledge_build_failed"
    assert len(job.invocations("build-sdk-knowledge")) == 1
    assert not (job.root / "sdk-knowledge.json").exists()
    (event,) = job.published_events()
    _validate(event)


# Audit #86 recheck at 91945eec (auditor-2): the first lookup call, the failed
# run itself (`actions/runs/<run-id>`, read for head_sha and head_branch), is
# still `api ... > sdk/failed-run.json` under set -euo pipefail, and "Build
# feedback event" reads head_branch from that file. One transient API error
# there still drops the run's feedback, the same finding as before. A bundle
# member that is not JSON aborts the step the same way.
@pytest.mark.parametrize("case", ["failed_run_unreachable", "bundle_not_json"])
def test_audit_recheck_no_lookup_failure_drops_the_feedback(
    tmp_path: Path, case: str
) -> None:
    job = _job(tmp_path)
    member = WITNESS.read_bytes() if case != "bundle_not_json" else b"{not json"
    _serve(
        job,
        tmp_path,
        runs=[_analysis_run(701)],
        artifacts={701: [{"id": 5, "name": _artifact_name(701)}]},
        archive=_archive(tmp_path, {MEMBER: member}),
    )
    if case == "failed_run_unreachable":
        from tests.feedback import test_feedback_workflow_bundles as workflow

        del job.routes[f"actions/runs/{workflow.RUN_ID}"]

    job.run()

    (event,) = job.published_events()
    _validate(event)


def test_an_unreadable_failed_run_keys_the_lookup_on_the_bundle_revision(
    tmp_path: Path,
) -> None:
    job = _served_witness(tmp_path)
    del job.routes[f"actions/runs/{RUN_ID}"]

    outputs = job.run()

    # Acquisition wrote the run's head_sha into every evidence bundle.
    assert outputs["head-sha"] == HEAD_SHA
    assert outputs["head-branch"] == "unknown"
    assert outputs["sdk-evidence"] == "present"
    (built,) = job.invocations("build-feedback-event")
    assert job.flag(built, "--branch") == "unknown"
    (event,) = job.published_events()
    _validate(event)


def test_bundles_that_disagree_on_the_revision_are_not_guessed_between(
    tmp_path: Path,
) -> None:
    other = _bundle(log=ASSERTION_LOG, job_id="201")
    other["revision"] = "e" * 40
    job = _Job(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200"), other])
    _serve(job, tmp_path, runs=[])
    del job.routes[f"actions/runs/{RUN_ID}"]

    with pytest.raises(subprocess.CalledProcessError):
        job.run(until="Locate SDK finding bundle")
    assert job.invocations("build-feedback-event") == []


@pytest.mark.parametrize(
    ("member", "reason"),
    [
        (b"{not json", "artifact_not_a_finding_bundle"),
        (b"[]", "artifact_not_a_finding_bundle"),
    ],
)
def test_a_bundle_member_that_is_not_a_json_object_is_a_named_absence(
    tmp_path: Path, member: bytes, reason: str
) -> None:
    job = _served_witness(tmp_path, member)

    outputs = job.run()

    assert outputs["sdk-absence-reason"] == reason
    assert job.invocations("build-sdk-knowledge") == []
    (event,) = job.published_events()
    _validate(event)


def test_a_listing_that_is_not_json_is_lookup_unavailable(tmp_path: Path) -> None:
    job = _served_witness(tmp_path)
    garbage = tmp_path / "garbage.html"
    garbage.write_text("<html>rate limited</html>", encoding="utf-8")
    job.routes[RUNS] = {"file": str(garbage)}

    outputs = job.run()

    assert outputs["sdk-absence-reason"] == "lookup_unavailable"
    (event,) = job.published_events()
    _validate(event)

"""RES-SINK-LOOKUP (D-E): the feedback workflow looks in the failed run itself first.

At `77552d38` the "Locate SDK finding bundle" step looked only for the
repository's L9 Analysis run at the failed head (`l9-analysis.yml`,
`l9-semgrep-pr-semgrep-<run_id>-<attempt>`). A Core nightly-sink run carries its
own bundle, so it was reported `no_analysis_run` although that bundle existed.

The witness is real: Core run 47301120016, attempt 1, job 144932703045
"Nightly Quantum-L9/Cognitive.Engine.Graphs".

* `fixtures/core-nightly-47301120016-artifacts.json` is the recorded
  `GET repos/Quantum-L9/l9-ci-core/actions/runs/47301120016/artifacts` response.
  It is trimmed to the fields the step reads plus dates; the 15 artifacts are
  unchanged.
* `fixtures/core-nightly-ceg-finding-bundle.json` is artifact 15824114727's
  `l9/nightly-quantum-l9-cognitive-engine-graphs/finding-bundle.json`, trimmed
  to one finding (with `summary` recounted).

The names are those of l9-ci-core `nightly-sink.yml` at `e59d14cb` (the run's
own revision) and `2ec62578`:

* job `Nightly ${{ matrix.repository }}` (line 68);
* matrix id `nightly-${{ matrix.slug }}` (line 84);
* artifact `l9-semgrep-${MATRIX_ID}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}`
  (line 213), uploaded with `artifacts/l9/<matrix_id>/`.

The slug is `re.sub(r"[^a-z0-9]+", "-", repository.lower()).strip("-")`
(`tools/promotion_canary.py:1427`).
"""

from __future__ import annotations

import copy
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tests.feedback import test_feedback_workflow_bundles as workflow
from tests.feedback.test_feedback_workflow_bundles import ASSERTION_LOG, _bundle, _Job

HERE = Path(__file__).resolve().parent
LISTING = json.loads(
    (HERE / "fixtures" / "core-nightly-47301120016-artifacts.json").read_text("utf-8")
)
CEG_BUNDLE = (HERE / "fixtures" / "core-nightly-ceg-finding-bundle.json").read_bytes()

RUN = "47301120016"
CEG_JOB = "Nightly Quantum-L9/Cognitive.Engine.Graphs"
CEG_ARTIFACT = "l9-semgrep-nightly-quantum-l9-cognitive-engine-graphs-47301120016-1"
CEG_ARTIFACT_ID = 15824114727
CEG_MEMBER = "l9/nightly-quantum-l9-cognitive-engine-graphs/finding-bundle.json"
CEG_REVISION = "7e7911e76e139d6c35d4d5e15c6190502327a753"
OWN_LISTING = f"actions/runs/{RUN}/artifacts?per_page=100&page=1"


@pytest.fixture(autouse=True)
def _witness_run(monkeypatch: pytest.MonkeyPatch) -> None:
    # The harness evaluates `inputs.run-id` from this module global.
    monkeypatch.setattr(workflow, "RUN_ID", RUN)


def _nightly_bundle(job_name: str, job_id: str = "144932703045") -> dict[str, Any]:
    bundle = _bundle(log=ASSERTION_LOG, job_id=job_id)
    bundle["failed_job"]["name"] = job_name
    bundle["evidence"]["job_name"] = job_name
    return bundle


def _archive(tmp_path: Path, name: str, members: dict[str, bytes]) -> Path:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member, data in members.items():
            archive.writestr(member, data)
    path = tmp_path / name
    path.write_bytes(buffer.getvalue())
    return path


def _job(tmp_path: Path, *job_names: str) -> _Job:
    bundles = [
        _nightly_bundle(name, job_id=str(144932703045 + index))
        for index, name in enumerate(job_names or (CEG_JOB,))
    ]
    return _Job(tmp_path, bundles)


def _own_run(job: _Job) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(
        (job.root / "sdk" / "own-run.json").read_text("utf-8")
    )
    return result


def _requested(job: _Job) -> list[str]:
    calls = (job.root.parent / "curl.jsonl").read_text("utf-8").splitlines()
    return [json.loads(line) for line in calls]


class TestWitnessRun:
    def test_the_nightly_bundle_of_the_failed_run_is_selected(
        self, tmp_path: Path
    ) -> None:
        """Known-bad at 77552d38: `no_analysis_run`. Known-good: selected."""
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = LISTING
        archive = _archive(tmp_path, "ceg.zip", {CEG_MEMBER: CEG_BUNDLE})
        job.routes[f"actions/artifacts/{CEG_ARTIFACT_ID}/zip"] = {"file": str(archive)}

        outputs = job.run(until="Locate SDK finding bundle")

        (selection,) = _own_run(job)["selections"]
        assert selection["artifact_name"] == CEG_ARTIFACT
        assert selection["artifact_id"] == CEG_ARTIFACT_ID
        assert selection["member"] == CEG_MEMBER
        assert selection["subject_repository"] == "Quantum-L9/Cognitive.Engine.Graphs"
        assert selection["analysis_revision"] == CEG_REVISION
        assert selection["finding_count"] == 1
        # Located, so not "no analysis run". It is not bound to the run head
        # at this RESOLVER_REF, and the event names exactly that.
        assert outputs["sdk-evidence"] == "absent"
        assert outputs["sdk-absence-reason"] == "revision_unbound"
        assert outputs["analysis-run-id"] == RUN
        assert outputs["analysis-revision"] == CEG_REVISION
        # The PR-analysis lookup is not consulted once the run's own bundle
        # decided the outcome.
        assert not any("head_sha=" in url for url in _requested(job))

    def test_the_event_records_the_located_but_unbound_bundle(
        self, tmp_path: Path
    ) -> None:
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = LISTING
        archive = _archive(tmp_path, "ceg.zip", {CEG_MEMBER: CEG_BUNDLE})
        job.routes[f"actions/artifacts/{CEG_ARTIFACT_ID}/zip"] = {"file": str(archive)}

        job.run(until="Build feedback event")

        (built,) = job.invocations("build-feedback-event")
        assert built[built.index("--no-sdk-evidence") + 1] == "revision_unbound"

    def test_each_failed_nightly_job_selects_its_own_artifact(
        self, tmp_path: Path
    ) -> None:
        core_job = "Nightly Quantum-L9/l9-ci-core"
        job = _job(tmp_path, CEG_JOB, core_job)
        job.routes[OWN_LISTING] = LISTING
        ceg = _archive(tmp_path, "ceg.zip", {CEG_MEMBER: CEG_BUNDLE})
        core = _archive(
            tmp_path,
            "core.zip",
            {"l9/nightly-quantum-l9-l9-ci-core/finding-bundle.json": CEG_BUNDLE},
        )
        job.routes[f"actions/artifacts/{CEG_ARTIFACT_ID}/zip"] = {"file": str(ceg)}
        job.routes["actions/artifacts/15824556397/zip"] = {"file": str(core)}

        job.run(until="Locate SDK finding bundle")

        selected = {
            item["job_name"]: item["artifact_name"]
            for item in _own_run(job)["selections"]
        }
        assert selected == {
            CEG_JOB: CEG_ARTIFACT,
            core_job: "l9-semgrep-nightly-quantum-l9-l9-ci-core-47301120016-1",
        }


class TestAttemptPinning:
    def test_attempt_one_never_selects_an_attempt_two_artifact(
        self, tmp_path: Path
    ) -> None:
        listing = copy.deepcopy(LISTING)
        rerun = {
            **next(a for a in listing["artifacts"] if a["name"] == CEG_ARTIFACT),
            "id": 99,
            "name": CEG_ARTIFACT[: -len("-1")] + "-2",
        }
        listing["artifacts"].append(rerun)
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = listing
        good = _archive(tmp_path, "ceg.zip", {CEG_MEMBER: CEG_BUNDLE})
        job.routes[f"actions/artifacts/{CEG_ARTIFACT_ID}/zip"] = {"file": str(good)}
        job.routes["actions/artifacts/99/zip"] = {"file": str(good)}

        job.run(until="Locate SDK finding bundle")

        assert [s["artifact_id"] for s in _own_run(job)["selections"]] == [
            CEG_ARTIFACT_ID
        ]
        assert not any("artifacts/99/" in url for url in _requested(job))

    def test_only_an_attempt_two_artifact_is_not_this_attempts_bundle(
        self, tmp_path: Path
    ) -> None:
        listing = {
            "artifacts": [
                {
                    **next(
                        a for a in LISTING["artifacts"] if a["name"] == CEG_ARTIFACT
                    ),
                    "name": CEG_ARTIFACT[: -len("-1")] + "-2",
                }
            ]
        }
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = listing

        outputs = job.run(until="Locate SDK finding bundle")

        assert _own_run(job)["selections"] == []
        assert outputs["sdk-absence-reason"] == "artifact_missing"


class TestAbsences:
    def test_an_unreadable_own_listing_never_reads_as_no_analysis_run(
        self, tmp_path: Path
    ) -> None:
        # No route for the run's artifact listing: the API call fails, and the
        # PR-analysis fallback finds no run. Neither source was proven empty.
        job = _job(tmp_path)

        outputs = job.run(until="Locate SDK finding bundle")

        assert outputs["sdk-evidence"] == "absent"
        assert outputs["sdk-absence-reason"] == "lookup_unavailable"

    def test_an_expired_nightly_bundle_is_named(self, tmp_path: Path) -> None:
        listing = copy.deepcopy(LISTING)
        for item in listing["artifacts"]:
            if item["name"] == CEG_ARTIFACT:
                item["expired"] = True
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = listing

        outputs = job.run(until="Locate SDK finding bundle")

        assert outputs["sdk-absence-reason"] == "artifact_expired"

    def test_an_artifact_without_the_member_is_named(self, tmp_path: Path) -> None:
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = LISTING
        archive = _archive(tmp_path, "ceg.zip", {"l9/other/finding-bundle.json": b"{}"})
        job.routes[f"actions/artifacts/{CEG_ARTIFACT_ID}/zip"] = {"file": str(archive)}

        outputs = job.run(until="Locate SDK finding bundle")

        assert outputs["sdk-absence-reason"] == "artifact_missing_finding_bundle"

    def test_a_member_that_is_not_a_finding_bundle_is_named(
        self, tmp_path: Path
    ) -> None:
        job = _job(tmp_path)
        job.routes[OWN_LISTING] = LISTING
        evidence = json.dumps(_bundle(log=ASSERTION_LOG, job_id="1")).encode()
        archive = _archive(tmp_path, "ceg.zip", {CEG_MEMBER: evidence})
        job.routes[f"actions/artifacts/{CEG_ARTIFACT_ID}/zip"] = {"file": str(archive)}

        outputs = job.run(until="Locate SDK finding bundle")

        assert outputs["sdk-absence-reason"] == "artifact_not_a_finding_bundle"


class TestPullRequestShapeUnchanged:
    def test_a_non_nightly_job_never_reads_the_runs_own_artifacts(
        self, tmp_path: Path
    ) -> None:
        # The ordinary shape ("tests" job, PR analysis): no own-run listing is
        # requested, and the existing lookup decides exactly as before.
        job = _Job(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])

        outputs = job.run(until="Locate SDK finding bundle")

        assert _own_run(job)["status"] == "not_nightly"
        assert not any(f"actions/runs/{RUN}/artifacts" in u for u in _requested(job))
        assert outputs["sdk-absence-reason"] == "no_analysis_run"

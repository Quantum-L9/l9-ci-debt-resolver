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
import hashlib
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
        # Located, so not "no analysis run": each evidence bundle gets its own
        # record (RES-REF-ADVANCE). This fixture's evidence carries no explicit
        # subject record, so the bundle is not bound -- never to the run head --
        # and its record names exactly that.
        assert outputs["sdk-evidence"] == "per_bundle"
        assert outputs["sdk-absence-reason"] == ""
        (record,) = _own_run(job)["records"].values()
        assert record == {"mode": "absent", "reason": "revision_unbound"}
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


# ---------------------------------------------------------------------------
# RES-REF-ADVANCE: one knowledge document per located bundle, bound to its own
# subject by the real resolver at RESOLVER_REF (the harness runs the real
# `build-sdk-knowledge` and `build-feedback-event`; only acquisition and
# publication are stubbed).
#
# All four failed jobs of run 47301120016 attempt 1 and their real bundles:
# the four `fixtures/core-nightly-*-finding-bundle.json` are the run's artifacts
# (15824114727 CEG, 15824556397 l9-ci-core, 15823488617 l9-ci-sdk, 15825400082
# Cursor-Governance), each trimmed to at most one finding; every one validates
# against l9-ci-sdk `finding-bundle.schema.json` at 7de738e9.
# `fixtures/core-nightly-47301120016-sdk-invocations.json` holds each job's
# real, redacted `Executing SDK command:` line from its acquired log.
# ---------------------------------------------------------------------------

HOST = "Quantum-L9/l9-ci-core"
HOST_SHA = "e59d14cb153bb84a08267ff907baf1a95772092d"
INVOCATIONS = json.loads(
    (HERE / "fixtures" / "core-nightly-47301120016-sdk-invocations.json").read_text(
        "utf-8"
    )
)
SUBJECTS = {
    "Nightly Quantum-L9/Cognitive.Engine.Graphs": (
        "Quantum-L9/Cognitive.Engine.Graphs",
        CEG_REVISION,
        CEG_ARTIFACT_ID,
        "cognitive-engine-graphs",
        "ceg",
    ),
    "Nightly Quantum-L9/l9-ci-core": (
        "Quantum-L9/l9-ci-core",
        HOST_SHA,
        15824556397,
        "l9-ci-core",
        "l9-ci-core",
    ),
    "Nightly Quantum-L9/l9-ci-sdk": (
        "Quantum-L9/l9-ci-sdk",
        "e9407b71054eca7d2c1c2fdef9e63e6dbf268a02",
        15823488617,
        "l9-ci-sdk",
        "l9-ci-sdk",
    ),
    "Nightly Quantum-L9/Cursor-Governance": (
        "Quantum-L9/Cursor-Governance",
        "a5a0c85bccc5f7ccb57f19f18d6de759178b77c6",
        15825400082,
        "cursor-governance",
        "cursor-governance",
    ),
}
CLOSING = (
    "2026-12-04T08:54:57.1215990Z ##[error]ratchet failed\n"
    "2026-12-04T08:54:57.1373537Z ##[error]Process completed with exit code 1.\n"
)


def _acquired_bundle(job_name: str, *, explicit_subject: bool = True) -> dict[str, Any]:
    """An evidence bundle as acquisition at RESOLVER_REF writes it."""
    from l9_debt_resolver.acquisition.subject import (
        EXECUTION_SOURCES,
        declared_subject,
    )

    job_id = INVOCATIONS[job_name]["job_id"]
    log = INVOCATIONS[job_name]["invocation"] + "\n" + CLOSING
    bundle = _nightly_bundle(job_name, job_id=job_id)
    bundle["repository"], bundle["revision"] = HOST, HOST_SHA
    bundle["redacted_log"] = log
    bundle["evidence"]["run_id"] = bundle["failed_job"]["run_id"] = RUN
    bundle["evidence"]["log_sha256"] = hashlib.sha256(log.encode()).hexdigest()
    bundle["evidence"]["log_size_bytes"] = len(log.encode())
    provenance = bundle["evidence"]["artifact_provenance"]
    provenance["run_attempt"] = 1
    provenance["execution"] = {
        "repository": HOST,
        "run_id": RUN,
        "run_attempt": 1,
        "job_id": job_id,
        "workflow_path": ".github/workflows/nightly-sink.yml",
        "workflow_revision": HOST_SHA,
        "sources": dict(EXECUTION_SOURCES),
    }
    if explicit_subject:
        subject = declared_subject(log)
        assert subject is not None
        provenance["subject"] = subject.as_dict()
    return bundle


def _serve_all(job: _Job, tmp_path: Path) -> None:
    job.routes[OWN_LISTING] = LISTING
    for repository, _, artifact_id, slug_tail, fixture in SUBJECTS.values():
        data = (
            HERE / "fixtures" / f"core-nightly-{fixture}-finding-bundle.json"
        ).read_bytes()
        member = f"l9/nightly-quantum-l9-{slug_tail}/finding-bundle.json"
        archive = _archive(tmp_path, f"{artifact_id}.zip", {member: data})
        job.routes[f"actions/artifacts/{artifact_id}/zip"] = {"file": str(archive)}
        del repository


class TestPerBundleKnowledge:
    @pytest.fixture(autouse=True)
    def _core_host(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The failed run's host: Core at its own revision.
        monkeypatch.setattr(workflow, "REPOSITORY", HOST)
        monkeypatch.setattr(workflow, "HEAD_SHA", HOST_SHA)

    def test_four_bundles_four_knowledge_documents_each_bound_to_its_subject(
        self, tmp_path: Path
    ) -> None:
        job = _Job(tmp_path, [_acquired_bundle(name) for name in SUBJECTS])
        _serve_all(job, tmp_path)

        outputs = job.run(until="Build feedback event")

        assert outputs["sdk-evidence"] == "per_bundle"
        records = _own_run(job)["records"]
        assert len(records) == 4
        knowledge_paths = set()
        for record in records.values():
            assert record["mode"] == "subject", record
            knowledge = json.loads((job.root / record["knowledge"]).read_text("utf-8"))
            job_name = next(
                name
                for name, subject in SUBJECTS.items()
                if subject[0] == record["subject_repository"]
            )
            repository, revision = SUBJECTS[job_name][:2]
            # Bound to its own subject, never to the host head (unless the
            # subject is the host itself, as for Core's own leg).
            assert (knowledge["repository"], knowledge["revision"]) == (
                repository,
                revision,
            )
            assert knowledge["snapshot"]["revision"] == revision
            knowledge_paths.add(record["knowledge"])
        # Four separate documents: no two subjects share one.
        assert len(knowledge_paths) == 4

        built = job.invocations("build-feedback-event")
        assert len(built) == 4
        assert {args[args.index("--SDK-knowledge") + 1] for args in built} == (
            knowledge_paths
        )
        # No SnapshotMismatchError: the real resolver built every event, and
        # each carries its knowledge's capability profile.
        events = [
            json.loads(path.read_text("utf-8"))
            for path in sorted((job.root / "feedback-events").glob("event_*.json"))
        ]
        assert len(events) == 4
        for event in events:
            workflow._validate(event)
            assert event["correlation"]["capability_profile"], event["limitations"]
            assert event["failure"]["attempt_number"] == 1
        # The execution identity is the event's identity: one host, one
        # pseudonym, whatever subject each bundle evaluated.
        assert len({event["repository_pseudonym"] for event in events}) == 1
        subject_bound = [
            event
            for event in events
            if any(
                item.startswith("sdk evidence bound to the scanned subject")
                for item in event["limitations"]
            )
        ]
        # Three cross-repository subjects; Core's own leg binds directly.
        assert len(subject_bound) == 3

    def test_a_bundle_without_an_explicit_subject_never_falls_back_to_the_host(
        self, tmp_path: Path
    ) -> None:
        names = list(SUBJECTS)
        bundles = [
            _acquired_bundle(names[0], explicit_subject=False),
            *(_acquired_bundle(name) for name in names[1:]),
        ]
        job = _Job(tmp_path, bundles)
        _serve_all(job, tmp_path)

        job.run(until="Build feedback event")

        records = _own_run(job)["records"]
        unbound = [r for r in records.values() if r["mode"] != "subject"]
        assert unbound == [{"mode": "absent", "reason": "revision_unbound"}]
        built = job.invocations("build-feedback-event")
        absent = [args for args in built if "--no-sdk-evidence" in args]
        assert len(absent) == 1
        assert absent[0][absent[0].index("--no-sdk-evidence") + 1] == "revision_unbound"
        assert "--SDK-knowledge" not in absent[0]

    def test_a_subject_record_for_another_revision_is_not_bound(
        self, tmp_path: Path
    ) -> None:
        bundle = _acquired_bundle(next(iter(SUBJECTS)))
        bundle["evidence"]["artifact_provenance"]["subject"]["revision"] = "f" * 40
        job = _Job(tmp_path, [bundle])
        _serve_all(job, tmp_path)

        job.run(until="Locate SDK finding bundle")

        (record,) = _own_run(job)["records"].values()
        assert record == {"mode": "absent", "reason": "revision_unbound"}

    def test_an_unlocatable_bundle_with_an_explicit_subject_still_publishes_an_absence(
        self, tmp_path: Path
    ) -> None:
        """Found on this lane (RES-REF-ADVANCE): at RESOLVER_REF f3e8062f the
        resolver refuses `--no-sdk-evidence` for evidence that carries an
        explicit cross-repository subject (`subject_knowledge_mismatch`: the
        absent snapshot is not the declared snapshot), so the event for an
        expired, missing or unusable nightly bundle is never built. The
        absence must still reach the event."""
        listing = copy.deepcopy(LISTING)
        for item in listing["artifacts"]:
            item["expired"] = True
        job = _Job(tmp_path, [_acquired_bundle(next(iter(SUBJECTS)))])
        job.routes[OWN_LISTING] = listing

        job.run(until="Build feedback event")

        (built,) = job.invocations("build-feedback-event")
        assert built[built.index("--no-sdk-evidence") + 1] == "artifact_expired"
        (event,) = (job.root / "feedback-events").glob("event_*.json")
        assert (
            "no SDK evidence: artifact_expired"
            in json.loads(event.read_text())["limitations"]
        )

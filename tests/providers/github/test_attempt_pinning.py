"""RES-SUBJECT-ATTEMPT (D-B): acquisition pins one run attempt.

At `77552d38` the run document's `run_attempt` was ignored, and jobs were listed
with `filter=latest`. So a run re-run between the failure and its acquisition
yielded the new attempt's jobs and logs under the old run id, and no identity
recorded which attempt they came from.

The fake transport serves exactly the documents GitHub serves:

* the run (`/actions/runs/{id}`, reported as of its latest attempt);
* an attempt (`/actions/runs/{id}/attempts/{n}`);
* an attempt's jobs (`/actions/runs/{id}/attempts/{n}/jobs`);
* the legacy `filter=latest` listing.

The attempt-scoped jobs endpoint and the `run_attempt` field were confirmed
over REST on Core run 47301120016:
`GET …/runs/47301120016/attempts/1/jobs` returned six jobs, each with
`run_attempt: 1`.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from l9_debt_resolver.acquisition.errors import RemoteResponseError
from l9_debt_resolver.acquisition.service import FailedLogAcquisitionService
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.providers.github.parser import parse_failed_jobs, parse_run
from l9_debt_resolver.providers.github.provider import GitHubActionsProvider
from l9_debt_resolver.providers.github.transport import HTTPResponse

REPOSITORY = "Quantum-L9/example"
RUN = "100"
BASE = f"/repos/Quantum-L9/example/actions/runs/{RUN}"
HEAD_1 = "1" * 40
HEAD_2 = "2" * 40


def _run(attempt: int, head: str) -> dict[str, Any]:
    return {
        "id": int(RUN),
        "status": "completed",
        "conclusion": "failure",
        "head_sha": head,
        "event": "push",
        "workflow_id": 10,
        "path": ".github/workflows/nightly-sink.yml",
        "repository": {"full_name": REPOSITORY},
        "run_attempt": attempt,
        "created_at": "2026-12-04T08:50:57Z",
        "updated_at": "2026-12-04T09:02:27Z",
    }


def _jobs(attempt: int, *ids: int) -> dict[str, Any]:
    return {
        "total_count": len(ids),
        "jobs": [
            {
                "id": job_id,
                "run_id": int(RUN),
                "run_attempt": attempt,
                "name": f"job-{job_id}",
                "status": "completed",
                "conclusion": "failure",
                "steps": [{"number": 1, "name": "pytest", "conclusion": "failure"}],
                "labels": ["ubuntu-latest"],
            }
            for job_id in ids
        ],
    }


class RoutedTransport:
    """GitHub as of attempt 2 existing: attempt 1 is the one that failed first."""

    def __init__(self, routes: dict[str, dict[str, Any]]) -> None:
        self.routes = routes
        self.json_calls: list[str] = []
        self.bytes_calls: list[str] = []

    async def get_json(self, path: str) -> tuple[dict[str, Any], HTTPResponse]:
        self.json_calls.append(path)
        key = path.split("?")[0] + ("?all" if "filter=all" in path else "")
        assert "filter=latest" not in path, "filter=latest is never requested"
        if key not in self.routes:
            raise AssertionError(f"unexpected request {path}")
        return self.routes[key], HTTPResponse(status=200, headers={}, body=b"{}")

    async def get_bytes(
        self, path: str, *, accept: str = "application/vnd.github+json"
    ) -> HTTPResponse:
        del accept
        self.bytes_calls.append(path)
        # Auditor fixture fix (#92): a GitHub terminal marker, so the fake log is
        # assessed complete and acquisition projects evidence bundles.
        body = (
            f"job log for {path}\nAssertionError\n"
            "##[error]Process completed with exit code 1.\n"
        ).encode()
        return HTTPResponse(
            status=200,
            headers={"content-length": str(len(body))},
            body=body,
        )


def _two_attempts() -> RoutedTransport:
    return RoutedTransport(
        {
            BASE: _run(2, HEAD_2),
            f"{BASE}/attempts/1": _run(1, HEAD_1),
            f"{BASE}/attempts/2": _run(2, HEAD_2),
            f"{BASE}/attempts/1/jobs": _jobs(1, 11, 12),
            f"{BASE}/attempts/2/jobs": _jobs(2, 21),
            f"{BASE}/jobs?all": {
                "jobs": _jobs(1, 11, 12)["jobs"] + _jobs(2, 21)["jobs"]
            },
            # RES-RECEIPT-CLASSIFY: an attempt with one failed job is asked for
            # Core's Analyze receipt. This run uploaded none.
            f"{BASE}/artifacts": {"artifacts": []},
        }
    )


def _service(transport: RoutedTransport) -> FailedLogAcquisitionService:
    provider = GitHubActionsProvider(token="token")
    provider._transport = transport  # type: ignore[assignment]
    return FailedLogAcquisitionService(provider, clock=lambda: "2026-12-08T00:00:00Z")


class TestRequestedAttempt:
    @pytest.mark.asyncio
    async def test_attempt_one_gets_attempt_one_jobs_and_logs_only(self) -> None:
        transport = _two_attempts()
        outcome = await _service(transport).acquire_with_bundles(
            repository=REPOSITORY, run_id=RUN, run_attempt=1
        )

        assert sorted(item.job_id for item in outcome.report.evidence) == [
            "11",
            "12",
        ]
        assert sorted(transport.bytes_calls) == [
            "/repos/Quantum-L9/example/actions/jobs/11/logs",
            "/repos/Quantum-L9/example/actions/jobs/12/logs",
        ]
        assert f"{BASE}/attempts/2/jobs" not in [
            call.split("?")[0] for call in transport.json_calls
        ]
        assert not any("filter=latest" in call for call in transport.json_calls)
        # The recorded attempt is 1, and the revision is attempt 1's head.
        for item in outcome.report.evidence:
            assert item.artifact_provenance["run_attempt"] == 1
        for bundle in outcome.projection.bundles:
            assert bundle["revision"] == HEAD_1
            assert bundle["evidence"]["artifact_provenance"]["run_attempt"] == 1

    @pytest.mark.asyncio
    async def test_the_execution_identity_is_bound_explicitly(self) -> None:
        """FW-D7: repository, run, attempt, job, workflow path and revision."""
        outcome = await _service(_two_attempts()).acquire_with_bundles(
            repository=REPOSITORY, run_id=RUN, run_attempt=1
        )
        for bundle in outcome.projection.bundles:
            execution = bundle["evidence"]["artifact_provenance"]["execution"]
            assert {key: execution[key] for key in execution if key != "sources"} == {
                "repository": REPOSITORY,
                "run_id": RUN,
                "run_attempt": 1,
                "job_id": bundle["evidence"]["job_id"],
                "workflow_path": ".github/workflows/nightly-sink.yml",
                "workflow_revision": HEAD_1,
            }
            assert set(execution["sources"]) == set(execution) - {"sources"}
            # The bundle keeps the execution identity as its own.
            assert (bundle["repository"], bundle["revision"]) == (REPOSITORY, HEAD_1)

    @pytest.mark.asyncio
    async def test_a_run_document_for_another_repository_is_refused(self) -> None:
        transport = _two_attempts()
        transport.routes[BASE] = {
            **_run(2, HEAD_2),
            "repository": {"full_name": "Quantum-L9/other"},
        }
        with pytest.raises(RemoteResponseError, match="another repository"):
            await _service(transport).acquire(repository=REPOSITORY, run_id=RUN)

    @pytest.mark.asyncio
    async def test_the_recorded_attempt_survives_the_published_schemas(self) -> None:
        outcome = await _service(_two_attempts()).acquire_with_bundles(
            repository=REPOSITORY, run_id=RUN, run_attempt=1
        )
        SchemaValidator(schema_root() / "acquisition-report.schema.json").validate(
            outcome.report.as_dict()
        )
        validator = SchemaValidator(schema_root() / "evidence-bundle.schema.json")
        for bundle in outcome.projection.bundles:
            validator.validate(bundle)

    @pytest.mark.asyncio
    async def test_attempts_get_distinct_evidence_identities(self) -> None:
        first = await _service(_two_attempts()).acquire(
            repository=REPOSITORY, run_id=RUN, run_attempt=1
        )
        second = await _service(_two_attempts()).acquire(
            repository=REPOSITORY, run_id=RUN, run_attempt=2
        )
        assert first.acquisition_id != second.acquisition_id
        assert {item.evidence_id for item in first.evidence}.isdisjoint(
            item.evidence_id for item in second.evidence
        )

    @pytest.mark.asyncio
    async def test_an_attempt_that_does_not_exist_is_refused(self) -> None:
        with pytest.raises(RemoteResponseError, match="attempt 3 does not exist"):
            await _service(_two_attempts()).acquire(
                repository=REPOSITORY, run_id=RUN, run_attempt=3
            )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("attempt", [0, -1])
    async def test_a_non_positive_attempt_is_refused(self, attempt: int) -> None:
        with pytest.raises(ValueError, match="run_attempt must be positive"):
            await _service(_two_attempts()).acquire(
                repository=REPOSITORY, run_id=RUN, run_attempt=attempt
            )


class TestDerivedAttempt:
    @pytest.mark.asyncio
    async def test_without_a_request_the_run_reported_attempt_is_pinned(
        self,
    ) -> None:
        transport = _two_attempts()
        outcome = await _service(transport).acquire_with_bundles(
            repository=REPOSITORY, run_id=RUN
        )
        assert [item.job_id for item in outcome.report.evidence] == ["21"]
        assert outcome.report.evidence[0].artifact_provenance["run_attempt"] == 2
        # Pinned through the attempt-scoped listing, not `filter=latest`.
        assert f"{BASE}/attempts/2/jobs" in [
            call.split("?")[0] for call in transport.json_calls
        ]
        assert not any("filter=latest" in call for call in transport.json_calls)

    @pytest.mark.asyncio
    async def test_a_run_reporting_no_attempt_is_refused(self) -> None:
        run = _run(1, HEAD_1)
        del run["run_attempt"]
        transport = RoutedTransport({BASE: run})
        with pytest.raises(RemoteResponseError, match="could not be determined"):
            await _service(transport).acquire(repository=REPOSITORY, run_id=RUN)


class TestForeignAttempts:
    @pytest.mark.asyncio
    async def test_a_job_of_another_attempt_on_the_listing_is_refused(
        self,
    ) -> None:
        transport = _two_attempts()
        transport.routes[f"{BASE}/attempts/1/jobs"] = _jobs(2, 21)
        with pytest.raises(RemoteResponseError, match="job of attempt 2"):
            await _service(transport).acquire(
                repository=REPOSITORY, run_id=RUN, run_attempt=1
            )

    @pytest.mark.asyncio
    async def test_an_attempt_document_for_another_attempt_is_refused(
        self,
    ) -> None:
        transport = _two_attempts()
        transport.routes[f"{BASE}/attempts/1"] = _run(2, HEAD_2)
        with pytest.raises(RemoteResponseError, match="returned attempt 2"):
            await _service(transport).acquire(
                repository=REPOSITORY, run_id=RUN, run_attempt=1
            )

    @pytest.mark.asyncio
    async def test_an_unpinned_listing_spanning_attempts_is_refused(self) -> None:
        """No `filter=latest`: without an attempt nothing picks one."""
        provider = GitHubActionsProvider(token="token")
        provider._transport = _two_attempts()  # type: ignore[assignment]
        with pytest.raises(RemoteResponseError, match="an attempt must be requested"):
            await provider.retrieve_failed_jobs(repository=REPOSITORY, run_id=RUN)

    def test_a_successful_job_of_another_attempt_is_refused_too(self) -> None:
        document = _jobs(1, 11)
        document["jobs"].append({**_jobs(2, 21)["jobs"][0], "conclusion": "success"})
        with pytest.raises(RemoteResponseError):
            parse_failed_jobs(document, run_id=RUN, run_attempt=1)


class TestParser:
    def test_run_attempt_is_read(self) -> None:
        assert parse_run(_run(3, HEAD_1), repository=REPOSITORY).run_attempt == 3

    @pytest.mark.parametrize("value", [0, -2, "1", True, 1.5])
    def test_a_malformed_run_attempt_is_refused(self, value: object) -> None:
        with pytest.raises(RemoteResponseError):
            parse_run({**_run(1, HEAD_1), "run_attempt": value}, repository=REPOSITORY)

    def test_jobs_carry_their_attempt(self) -> None:
        (job,) = parse_failed_jobs(_jobs(2, 21), run_id=RUN, run_attempt=2)
        assert job.run_attempt == 2
        # `l9.failed-job/v1` is closed; the attempt is not added to it.
        assert "run_attempt" not in job.as_dict()


# --- Auditor findings (independent audit of PR #92 at df8fc49d, FW-D7) -------
# Criteria: the CTO-relayed binding clarification (operator decision FW-D7,
# 2026-12-08T14:34Z): run_attempt is pinned and `filter=latest` is not used;
# execution provenance (repository, run id, run_attempt, job id, workflow path
# and revision) is bound explicitly and is never replaced by the subject.


class TestAuditFWD7Execution:
    @pytest.mark.asyncio
    async def test_audit_provider_never_lists_jobs_with_filter_latest(self) -> None:
        transport = _two_attempts()
        provider = GitHubActionsProvider(token="token")
        provider._transport = transport  # type: ignore[assignment]
        try:
            await provider.retrieve_failed_jobs(repository=REPOSITORY, run_id=RUN)
        except (RemoteResponseError, ValueError, TypeError):
            pass  # refusing an unpinned listing is an acceptable outcome
        assert not any("filter=latest" in call for call in transport.json_calls)

    @pytest.mark.asyncio
    async def test_audit_evidence_binds_execution_workflow_path_and_revision(
        self,
    ) -> None:
        workflow_path = ".github/workflows/nightly-sink.yml"
        transport = _two_attempts()
        for key in (BASE, f"{BASE}/attempts/1"):
            transport.routes[key] = {**transport.routes[key], "path": workflow_path}
        outcome = await _service(transport).acquire_with_bundles(
            repository=REPOSITORY, run_id=RUN, run_attempt=1
        )
        assert outcome.report.evidence
        for item in outcome.report.evidence:
            evidence = json.dumps(item.as_dict(), sort_keys=True)
            assert workflow_path in evidence, "workflow path is not bound"
            assert HEAD_1 in evidence, "execution revision is not bound in evidence"

    @pytest.mark.asyncio
    async def test_audit_attempt_one_bundles_exist_and_bind_attempt_one_head(
        self,
    ) -> None:
        # The lane's A3 test and schema test loop over `projection.bundles`;
        # with this transport that tuple is empty, so their revision and
        # schema assertions never execute. A3 needs projected evidence.
        outcome = await _service(_two_attempts()).acquire_with_bundles(
            repository=REPOSITORY, run_id=RUN, run_attempt=1
        )
        assert len(outcome.projection.bundles) == 2, outcome.projection.limitations
        for bundle in outcome.projection.bundles:
            assert bundle["revision"] == HEAD_1
            assert bundle["evidence"]["artifact_provenance"]["run_attempt"] == 1

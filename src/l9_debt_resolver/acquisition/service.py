from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)

from .core_receipt import PROVENANCE_KEY, reduce_core_receipt
from .errors import AcquisitionError, RemoteResponseError
from .evidence_bundle import BundleProjection, project_bundles
from .models import (
    AcquiredLog,
    AcquisitionReport,
    FailedJob,
    FailedRun,
)
from .subject import ExecutionIdentity


@dataclass(frozen=True)
class AcquisitionOutcome:
    """The report, plus the classification input projected from the same fetch.

    `AcquisitionReport` is the published artifact and deliberately carries no
    log body. `correlate-classify` needs one, and the body exists only during
    acquisition -- so the bundles are returned alongside the report rather than
    re-fetched later or bolted onto a contract that forbids extra fields.
    """

    report: AcquisitionReport
    projection: BundleProjection


def utc_now() -> str:
    return (
        datetime.now(UTC)
        .isoformat()
        .replace(
            "+00:00",
            "Z",
        )
    )


class AcquisitionProvider(Protocol):
    async def identify_failed_run(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int | None = None,
    ) -> FailedRun:
        """Retrieve provider run metadata, as of `run_attempt` when given."""

    async def retrieve_failed_jobs(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int | None = None,
    ) -> tuple[FailedJob, ...]:
        """Retrieve all failed jobs of `run_attempt`."""

    async def retrieve_failed_log(
        self,
        *,
        repository: str,
        run_id: str,
        job: FailedJob,
    ) -> AcquiredLog:
        """Retrieve and sanitize one failed job log."""


class FailedLogAcquisitionService:
    def __init__(
        self,
        provider: AcquisitionProvider,
        *,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        self._provider = provider
        self._clock = clock

    async def acquire(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int | None = None,
    ) -> AcquisitionReport:
        """The published acquisition report.

        Kept as the default entry point so every existing caller is unaffected;
        callers that need classification input use `acquire_with_bundles`.
        """
        outcome = await self.acquire_with_bundles(
            repository=repository,
            run_id=run_id,
            run_attempt=run_attempt,
        )
        return outcome.report

    async def acquire_with_bundles(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int | None = None,
    ) -> AcquisitionOutcome:
        """Acquire one attempt of a failed run.

        The attempt is pinned before any job is read: the requested one, or
        else the attempt the run document reports. Every job, log and bundle
        then comes from that attempt, so a re-run that starts during
        acquisition cannot swap its jobs in. A run whose attempt cannot be
        determined is refused rather than read as "whatever is latest".
        """
        started_at = self._clock()
        run = await self._provider.identify_failed_run(
            repository=repository,
            run_id=run_id,
            run_attempt=run_attempt,
        )
        attempt = run_attempt if run_attempt is not None else run.run_attempt
        if attempt is None:
            raise RemoteResponseError(
                "the run's attempt could not be determined; acquisition is "
                "pinned to one attempt and will not read the latest by default"
            )
        if run.run_attempt is not None and run.run_attempt != attempt:
            raise RemoteResponseError(
                f"run metadata describes attempt {run.run_attempt}, not the "
                f"requested attempt {attempt}"
            )
        jobs = await self._provider.retrieve_failed_jobs(
            repository=repository,
            run_id=run_id,
            run_attempt=attempt,
        )
        foreign = sorted(
            {
                job.run_attempt
                for job in jobs
                if job.run_attempt is not None and job.run_attempt != attempt
            }
        )
        if foreign:
            raise RemoteResponseError(
                f"jobs of attempt(s) {foreign} were returned for attempt {attempt}"
            )
        jobs = tuple(
            job if job.run_attempt == attempt else replace(job, run_attempt=attempt)
            for job in jobs
        )
        if not jobs:
            terminal_state = (
                "clean" if run.conclusion == "success" else "insufficient_log_evidence"
            )
            completed_at = self._clock()
            return AcquisitionOutcome(
                report=AcquisitionReport(
                    acquisition_id=namespaced_identity(
                        "acquisition_",
                        {
                            "repository": repository,
                            "run_id": run_id,
                            "run_attempt": attempt,
                            "started_at": started_at,
                        },
                    ),
                    provider=run.provider,
                    repository=repository,
                    run_id=run_id,
                    run_status=run.status,
                    run_conclusion=run.conclusion,
                    run_event=run.event,
                    failed_job_count=0,
                    evidence=(),
                    total_raw_bytes=0,
                    terminal_state=terminal_state,
                    started_at=started_at,
                    completed_at=completed_at,
                    limitations=(
                        ()
                        if terminal_state == "clean"
                        else ("failed run contained no retrievable failed jobs",)
                    ),
                ),
                # A clean run has nothing to classify, and a run with no
                # retrievable jobs has nothing to classify it from. Neither is
                # an error here; both are an empty projection.
                projection=project_bundles(
                    repository=repository,
                    revision=run.head_sha,
                    pairs=(),
                ),
            )
        # The job is retained beside its log. `l9.evidence-bundle/v1` requires
        # the `failed_job` object, and pairing is only knowable at the point of
        # the fetch -- evidence is sorted below, so a positional join afterwards
        # would silently mismatch jobs to logs.
        pairs: list[tuple[FailedJob, AcquiredLog]] = []
        for job in jobs:
            pairs.append(
                (
                    job,
                    await self._provider.retrieve_failed_log(
                        repository=repository,
                        run_id=run_id,
                        job=job,
                    ),
                )
            )
        # The execution provenance is bound explicitly on every evidence item,
        # beside (never in place of) any subject the log declares.
        pairs = [
            (job, _with_execution(acquired, run=run, job=job, attempt=attempt))
            for job, acquired in pairs
        ]
        core_receipt = await self._core_receipt_facts(
            repository=repository,
            run_id=run_id,
            attempt=attempt,
            failed_job_count=len(jobs),
        )
        if core_receipt is not None:
            pairs = [
                (job, _with_core_receipt(acquired, core_receipt))
                for job, acquired in pairs
            ]
        acquired: list[AcquiredLog] = [item for _, item in pairs]
        evidence = tuple(
            sorted(
                (item.evidence for item in acquired),
                key=lambda item: (
                    item.run_id,
                    item.job_id,
                    item.evidence_id,
                ),
            )
        )
        complete_count = sum(item.log_completeness == "complete" for item in evidence)
        all_complete = complete_count == len(jobs)
        limitations = sorted(
            {limitation for item in evidence for limitation in item.limitations}
        )
        if not all_complete:
            limitations.append("one or more failed jobs lack complete logs")
        completed_at = self._clock()
        projection = project_bundles(
            repository=repository,
            revision=run.head_sha,
            pairs=tuple(pairs),
        )
        return AcquisitionOutcome(
            report=AcquisitionReport(
                acquisition_id=namespaced_identity(
                    "acquisition_",
                    {
                        "repository": repository,
                        "run_id": run_id,
                        "run_attempt": attempt,
                        "evidence_ids": [item.evidence_id for item in evidence],
                    },
                ),
                provider=run.provider,
                repository=repository,
                run_id=run_id,
                run_status=run.status,
                run_conclusion=run.conclusion,
                run_event=run.event,
                failed_job_count=len(jobs),
                evidence=evidence,
                total_raw_bytes=sum(
                    item.provenance.raw_byte_count for item in acquired
                ),
                terminal_state=(
                    "evidence_ready" if all_complete else "insufficient_log_evidence"
                ),
                started_at=started_at,
                completed_at=completed_at,
                limitations=tuple(sorted(set(limitations))),
            ),
            projection=projection,
        )

    async def _core_receipt_facts(
        self,
        *,
        repository: str,
        run_id: str,
        attempt: int,
        failed_job_count: int,
    ) -> dict[str, Any] | None:
        """Core's Analyze receipt for the one failed job, reduced, or `None`.

        The receipt names its run and attempt but no REST job id, so it can be
        bound to a failed job only when the binding is forced: the attempt has
        exactly one failed job, exactly one receipt that is valid for this
        repository, run and attempt, and that receipt records its own job as
        failed. Anything else binds nothing and acquisition is unchanged
        (RES-RECEIPT-CLASSIFY). A provider that offers no receipts is the same.
        """
        if failed_job_count != 1:
            return None
        retrieve = getattr(self._provider, "retrieve_core_receipts", None)
        if retrieve is None:
            return None
        try:
            receipts = await retrieve(
                repository=repository,
                run_id=run_id,
                run_attempt=attempt,
            )
        except AcquisitionError:
            return None
        reduced = [
            facts
            for facts in (
                reduce_core_receipt(
                    receipt,
                    repository=repository,
                    run_id=run_id,
                    run_attempt=attempt,
                )
                for receipt in receipts
            )
            if facts is not None
        ]
        if len(receipts) != 1 or len(reduced) != 1:
            return None
        facts = reduced[0]
        return facts if facts["job_status"] == "failure" else None


def _with_core_receipt(
    acquired: AcquiredLog,
    facts: dict[str, Any],
) -> AcquiredLog:
    provenance = {
        **acquired.evidence.artifact_provenance,
        PROVENANCE_KEY: facts,
    }
    return replace(
        acquired,
        evidence=replace(acquired.evidence, artifact_provenance=provenance),
    )


def _with_execution(
    acquired: AcquiredLog,
    *,
    run: FailedRun,
    job: FailedJob,
    attempt: int,
) -> AcquiredLog:
    execution = ExecutionIdentity(
        repository=run.repository,
        run_id=run.run_id,
        run_attempt=attempt,
        job_id=job.job_id,
        workflow_path=run.workflow_path,
        workflow_revision=run.head_sha,
    )
    provenance = {
        **acquired.evidence.artifact_provenance,
        "execution": execution.as_dict(),
    }
    return replace(
        acquired,
        evidence=replace(acquired.evidence, artifact_provenance=provenance),
    )

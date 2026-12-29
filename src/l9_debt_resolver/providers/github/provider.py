from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from l9_debt_resolver.acquisition.completeness import (
    assess_log_completeness,
)
from l9_debt_resolver.acquisition.config import (
    AcquisitionConfig,
)
from l9_debt_resolver.acquisition.core_receipt import (
    CoreReceipt,
    artifact_prefix,
    receipt_from_archive,
)
from l9_debt_resolver.acquisition.errors import (
    AcquisitionError,
    JobLimitError,
    PaginationLimitError,
    RemoteResponseError,
)
from l9_debt_resolver.acquisition.models import (
    AcquiredLog,
    FailedJob,
    FailedRun,
    LogProvenance,
)
from l9_debt_resolver.acquisition.redaction import (
    LogRedactor,
)
from l9_debt_resolver.acquisition.subject import (
    SubjectBindingError,
    SubjectDeclaration,
    declared_subject,
)
from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)
from l9_debt_resolver.contracts.models import CIRunEvidence

from .parser import parse_failed_jobs, parse_run, parse_run_attempt
from .transport import GitHubTransport


def utc_now() -> str:
    return (
        datetime.now(UTC)
        .isoformat()
        .replace(
            "+00:00",
            "Z",
        )
    )


class GitHubActionsProvider:
    def __init__(
        self,
        *,
        token: str,
        config: AcquisitionConfig | None = None,
        repository_root: str | None = None,
        base_url: str = "https://api.github.com",
    ) -> None:
        self._config = config or AcquisitionConfig()
        self._transport = GitHubTransport(
            token=token,
            config=self._config,
            base_url=base_url,
        )
        self._redactor = LogRedactor(repository_root)

    @classmethod
    def from_environment(
        cls,
        *,
        config: AcquisitionConfig | None = None,
        repository_root: str | None = None,
        base_url: str = "https://api.github.com",
    ) -> GitHubActionsProvider:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        return cls(
            token=token,
            config=config,
            repository_root=repository_root,
            base_url=base_url,
        )

    async def identify_failed_run(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int | None = None,
    ) -> FailedRun:
        """The run, described as of `run_attempt` when one is requested.

        Without `run_attempt` this is the run document, which GitHub reports as
        of its latest attempt (its `run_attempt` field says which). With one,
        an earlier attempt is read from the attempt endpoint, because a re-run
        can carry another head commit, status and conclusion. An attempt that
        does not exist yet is refused, never replaced by the latest one.
        """
        owner, name = _repository_parts(repository)
        base = f"/repos/{quote(owner)}/{quote(name)}/actions/runs/{quote(run_id)}"
        document, _ = await self._transport.get_json(base)
        run = parse_run(
            document,
            repository=repository,
        )
        if run_attempt is None:
            return run
        _require_attempt(run_attempt)
        latest = run.run_attempt
        if latest is not None and run_attempt > latest:
            raise RemoteResponseError(
                f"run attempt {run_attempt} does not exist; the latest is {latest}"
            )
        if latest == run_attempt:
            return run
        attempt_document, _ = await self._transport.get_json(
            f"{base}/attempts/{run_attempt}"
        )
        attempt = parse_run(
            attempt_document,
            repository=repository,
        )
        if attempt.run_id != run.run_id or attempt.run_attempt != run_attempt:
            raise RemoteResponseError(
                f"GitHub returned attempt {attempt.run_attempt} of run "
                f"{attempt.run_id} for attempt {run_attempt} of run {run.run_id}"
            )
        return attempt

    async def retrieve_failed_jobs(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int | None = None,
    ) -> tuple[FailedJob, ...]:
        """Failed jobs of one attempt.

        With `run_attempt` the attempt-scoped listing is used
        (`/actions/runs/{run_id}/attempts/{n}/jobs`), so a later re-run cannot
        replace the requested attempt's jobs. Without it every attempt's jobs
        are listed (`filter=all`), never `filter=latest`, and a run whose jobs
        span more than one attempt is refused: nothing here may pick an
        attempt. `FailedLogAcquisitionService` always passes an attempt.
        """
        owner, name = _repository_parts(repository)
        if run_attempt is not None:
            _require_attempt(run_attempt)
            listing = (
                f"/repos/{quote(owner)}/{quote(name)}"
                f"/actions/runs/{quote(run_id)}/attempts/{run_attempt}/jobs?"
            )
        else:
            listing = (
                f"/repos/{quote(owner)}/{quote(name)}"
                f"/actions/runs/{quote(run_id)}/jobs?filter=all&"
            )
        jobs: list[FailedJob] = []
        seen_attempts: set[int] = set()
        for page in range(
            1,
            self._config.limits.maximum_pages + 1,
        ):
            document, _ = await self._transport.get_json(
                f"{listing}per_page={self._config.limits.page_size}&page={page}"
            )
            page_jobs = parse_failed_jobs(
                document,
                run_id=run_id,
                run_attempt=run_attempt,
            )
            jobs.extend(page_jobs)
            if len(jobs) > self._config.limits.maximum_jobs_per_run:
                raise JobLimitError("run exceeded the configured job limit")
            raw_jobs = document.get("jobs")
            if not isinstance(raw_jobs, list):
                raise RemoteResponseError("GitHub jobs page is invalid")
            seen_attempts.update(
                attempt
                for item in raw_jobs
                if isinstance(item, dict)
                and (attempt := parse_run_attempt(item.get("run_attempt"))) is not None
            )
            if len(raw_jobs) < self._config.limits.page_size:
                break
        else:
            raise PaginationLimitError(
                "GitHub jobs pagination exceeded the configured page limit"
            )
        if run_attempt is None and len(seen_attempts) > 1:
            raise RemoteResponseError(
                f"run {run_id} has jobs of attempts {sorted(seen_attempts)}; "
                "an attempt must be requested"
            )
        unique = {job.job_id: job for job in jobs}
        return tuple(
            sorted(
                unique.values(),
                key=lambda job: (
                    job.name,
                    job.job_id,
                ),
            )
        )

    async def retrieve_core_receipts(
        self,
        *,
        repository: str,
        run_id: str,
        run_attempt: int,
    ) -> tuple[CoreReceipt, ...]:
        """The Core Analyze receipts this run attempt uploaded, unread.

        Core's required check uploads one artifact per job and attempt, named
        `l9-core-analyze-receipt-<run_id>-<run_attempt>-<matrix_id>`
        (l9-ci-core `org-ci.yml`). A run of any other workflow has none.

        The receipt is supporting evidence, never a precondition: a listing
        that fails yields nothing, an artifact that has expired, cannot be
        downloaded or holds no receipt is left out, and acquisition goes on as
        before. When the attempt uploaded several, only those that name the job
        that wrote them are returned: nothing binds the others to a job.
        """
        owner, name = _repository_parts(repository)
        _require_attempt(run_attempt)
        prefix = artifact_prefix(run_id=run_id, run_attempt=run_attempt)
        base = f"/repos/{quote(owner)}/{quote(name)}/actions"
        matching: list[dict[str, Any]] = []
        try:
            for page in range(1, self._config.limits.maximum_pages + 1):
                document, _ = await self._transport.get_json(
                    f"{base}/runs/{quote(run_id)}/artifacts"
                    f"?per_page={self._config.limits.page_size}&page={page}"
                )
                listed = document.get("artifacts")
                if not isinstance(listed, list):
                    return ()
                matching.extend(
                    item
                    for item in listed
                    if isinstance(item, dict)
                    and isinstance(item.get("name"), str)
                    and item["name"].startswith(prefix)
                )
                if len(listed) < self._config.limits.page_size:
                    break
            else:
                return ()
        except AcquisitionError:
            return ()
        if len(matching) > _MAXIMUM_RECEIPT_ARTIFACTS:
            return ()
        receipts: list[CoreReceipt] = []
        for artifact in matching:
            receipt = await self._core_receipt(base, artifact)
            if receipt is not None and (len(matching) == 1 or receipt.job is not None):
                receipts.append(receipt)
        return tuple(receipts)

    async def _core_receipt(
        self, base: str, artifact: dict[str, Any]
    ) -> CoreReceipt | None:
        artifact_id = artifact.get("id")
        size = artifact.get("size_in_bytes")
        if (
            artifact.get("expired") is True
            or isinstance(artifact_id, bool)
            or not isinstance(artifact_id, int)
            or (isinstance(size, int) and size > _MAXIMUM_RECEIPT_ARTIFACT_BYTES)
        ):
            return None
        try:
            response = await self._transport.get_bytes(
                f"{base}/artifacts/{artifact_id}/zip",
                accept="application/vnd.github+json",
            )
        except AcquisitionError:
            return None
        if len(response.body) > _MAXIMUM_RECEIPT_ARTIFACT_BYTES:
            return None
        return receipt_from_archive(response.body)

    async def retrieve_failed_log(
        self,
        *,
        repository: str,
        run_id: str,
        job: FailedJob,
    ) -> AcquiredLog:
        owner, name = _repository_parts(repository)
        response = await self._transport.get_bytes(
            f"/repos/{quote(owner)}/{quote(name)}"
            f"/actions/jobs/{quote(job.job_id)}/logs",
            accept="application/vnd.github+json",
        )
        raw = response.body
        limit = self._config.limits.maximum_log_bytes_per_job
        exceeded_limit = len(raw) > limit
        if exceeded_limit:
            raw = raw[:limit]
        content_length = _content_length(response.headers.get("content-length"))
        assessment = assess_log_completeness(
            raw=raw,
            content_length=content_length,
            exceeded_limit=exceeded_limit,
            download_complete=True,
        )
        decoded = raw.decode(
            "utf-8",
            errors="replace",
        )
        redaction = self._redactor.redact(decoded)
        redacted_bytes = redaction.text.encode("utf-8")
        raw_sha256 = hashlib.sha256(raw).hexdigest()
        redacted_sha256 = hashlib.sha256(redacted_bytes).hexdigest()
        retrieved_at = utc_now()
        retrieval_material: dict[str, Any] = {
            "provider": "github_actions",
            "repository": repository,
            "run_id": run_id,
            "job_id": job.job_id,
            "raw_sha256": raw_sha256,
            "retrieved_at": retrieved_at,
        }
        # The attempt joins the identities only when it is known, so evidence
        # acquired without one keeps the identity it always had.
        if job.run_attempt is not None:
            retrieval_material["run_attempt"] = job.run_attempt
        retrieval_id = namespaced_identity(
            "retrieval_",
            retrieval_material,
        )
        limitations = tuple(
            sorted(
                {
                    *assessment.limitations,
                    *(
                        ("log redaction classes: " + ",".join(redaction.classes),)
                        if redaction.classes
                        else ()
                    ),
                }
            )
        )
        provenance = LogProvenance(
            provider="github_actions",
            api_version=self._config.api_version,
            repository=repository,
            run_id=run_id,
            job_id=job.job_id,
            retrieval_id=retrieval_id,
            retrieved_at=retrieved_at,
            etag=response.headers.get("etag"),
            content_length=content_length,
            content_type=response.headers.get("content-type"),
            raw_sha256=raw_sha256,
            redacted_sha256=redacted_sha256,
            raw_byte_count=len(raw),
            redacted_byte_count=len(redacted_bytes),
            completeness=assessment.state,
            limitations=limitations,
        )
        failed_command = job.failed_steps[0].name if job.failed_steps else None
        evidence_material: dict[str, Any] = {
            "provider": "github_actions",
            "run_id": run_id,
            "job_id": job.job_id,
            "raw_sha256": raw_sha256,
            "completeness": assessment.state,
        }
        artifact_provenance: dict[str, Any] = {
            "source": ("github_actions_job_log"),
            "retrieval_id": retrieval_id,
            "retrieved_at": retrieved_at,
        }
        if job.run_attempt is not None:
            evidence_material["run_attempt"] = job.run_attempt
            artifact_provenance["run_attempt"] = job.run_attempt
        subject, subject_limitation = _declared_subject(redaction.text)
        if subject is not None:
            artifact_provenance["subject"] = subject.as_dict()
        if subject_limitation is not None:
            limitations = tuple(sorted({*limitations, subject_limitation}))
        evidence = CIRunEvidence(
            evidence_id=namespaced_identity(
                "evidence_",
                evidence_material,
            ),
            provider="github_actions",
            run_id=run_id,
            job_id=job.job_id,
            job_name=job.name,
            failed_command=failed_command,
            conclusion=_normalize_conclusion(job.conclusion),
            log_sha256=raw_sha256,
            log_size_bytes=len(raw),
            log_completeness=assessment.state,
            authority_class="RUNTIME_LOG",
            artifact_provenance=artifact_provenance,
            observed_at=retrieved_at,
            limitations=limitations,
        )
        return AcquiredLog(
            evidence=evidence,
            provenance=provenance,
            redacted_text=redaction.text,
        )


#: The receipt artifact also carries the phase reports (pytest sessions, the
#: expected-test set). Anything far larger is not downloaded.
_MAXIMUM_RECEIPT_ARTIFACT_BYTES = 64 * 1024 * 1024
#: One receipt per job of the attempt. Core's nightly, its widest run, wrote 27
#: (run 52499109446, 2.3 MB together); a run with far more is not read.
_MAXIMUM_RECEIPT_ARTIFACTS = 100


def _require_attempt(run_attempt: int) -> None:
    if isinstance(run_attempt, bool) or not isinstance(run_attempt, int):
        raise ValueError("run_attempt must be an integer")
    if run_attempt < 1:
        raise ValueError("run_attempt must be positive")


def _declared_subject(
    redacted_log: str,
) -> tuple[SubjectDeclaration | None, str | None]:
    """The analysed subject the log declares, for the evidence provenance.

    Ambiguity is recorded, not raised: acquisition reports what the log holds,
    and correlation refuses an ambiguous subject when it is asked to bind one.
    """
    try:
        return declared_subject(redacted_log), None
    except SubjectBindingError as error:
        return None, f"analysed subject not recorded: {error.reason}"


def _repository_parts(
    repository: str,
) -> tuple[str, str]:
    parts = repository.split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError("repository must use owner/name format")
    return parts[0], parts[1]


def _content_length(
    value: str | None,
) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _normalize_conclusion(
    value: str,
) -> str:
    allowed = {
        "failure",
        "cancelled",
        "timed_out",
        "action_required",
    }
    return value if value in allowed else "unknown"

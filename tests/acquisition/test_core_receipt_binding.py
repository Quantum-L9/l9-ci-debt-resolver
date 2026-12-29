"""Acquisition binds Core's Analyze receipt to the one failed job, or to nothing.

RES-RECEIPT-CLASSIFY. The receipt names its repository, run and attempt but no
REST job id, so it is bound only when exactly one job failed and exactly one
valid receipt of that run and attempt records its own job as failed.
"""

from __future__ import annotations

import dataclasses
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.acquisition.core_receipt import (
    PROVENANCE_KEY,
    RECEIPT_MEMBER,
    artifact_prefix,
    receipt_from_archive,
    reduce_core_receipt,
)
from l9_debt_resolver.acquisition.errors import AuthorizationError
from l9_debt_resolver.acquisition.models import FailedJob
from l9_debt_resolver.acquisition.service import (
    AcquisitionOutcome,
    FailedLogAcquisitionService,
)
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.providers.github.provider import GitHubActionsProvider
from l9_debt_resolver.providers.github.transport import HTTPResponse
from tests.acquisition.test_service import Provider
from tests.providers.github.test_attempt_pinning import (
    BASE,
    HEAD_1,
    REPOSITORY,
    _jobs,
    _run,
)

SYNTHETIC = (
    Path(__file__).resolve().parents[1] / "fixtures" / "core_analyze_receipt_synthetic"
)
RUN_ID = "7001"


def _receipt(name: str) -> bytes:
    return (SYNTHETIC / f"{name}.json").read_bytes()


class ReceiptProvider(Provider):
    def __init__(
        self,
        receipts: tuple[bytes, ...] = (),
        *,
        jobs: int = 1,
        error: Exception | None = None,
    ) -> None:
        super().__init__("complete")
        self.receipts = receipts
        self.jobs = jobs
        self.error = error
        self.asked: list[tuple[str, str, int]] = []

    async def retrieve_failed_jobs(
        self, *, repository: str, run_id: str, run_attempt: int | None = None
    ) -> tuple[FailedJob, ...]:
        (job,) = await super().retrieve_failed_jobs(
            repository=repository, run_id=run_id, run_attempt=run_attempt
        )
        return tuple(
            dataclasses.replace(job, job_id=str(200 + index))
            for index in range(self.jobs)
        )

    async def retrieve_core_receipts(
        self, *, repository: str, run_id: str, run_attempt: int
    ) -> tuple[bytes, ...]:
        self.asked.append((repository, run_id, run_attempt))
        if self.error is not None:
            raise self.error
        return self.receipts


async def _acquire(provider: Provider) -> AcquisitionOutcome:
    service = FailedLogAcquisitionService(
        provider, clock=lambda: "2026-12-29T00:00:00Z"
    )
    return await service.acquire_with_bundles(
        repository="Quantum-L9/example", run_id=RUN_ID
    )


def _dump(outcome: AcquisitionOutcome) -> str:
    return json.dumps(
        [outcome.report.as_dict(), list(outcome.projection.bundles)], sort_keys=True
    )


@pytest.mark.asyncio
async def test_one_failed_job_and_one_failed_receipt_are_bound() -> None:
    provider = ReceiptProvider((_receipt("test-phase-failed"),))
    outcome = await _acquire(provider)
    assert provider.asked == [("Quantum-L9/example", RUN_ID, 1)]
    (bundle,) = outcome.projection.bundles
    facts = bundle["evidence"]["artifact_provenance"][PROVENANCE_KEY]
    assert facts == reduce_core_receipt(
        _receipt("test-phase-failed"),
        repository="Quantum-L9/example",
        run_id=RUN_ID,
        run_attempt=1,
    )
    # The contracts are unchanged: the block sits in an open object.
    SchemaValidator(schema_root() / "evidence-bundle.schema.json").validate(bundle)
    SchemaValidator(schema_root() / "acquisition-report.schema.json").validate(
        outcome.report.as_dict()
    )
    assert outcome.report.evidence[0].artifact_provenance[PROVENANCE_KEY] == facts


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider",
    [
        ReceiptProvider(()),
        ReceiptProvider((_receipt("wrong-run"),)),
        ReceiptProvider((_receipt("malformed"),)),
        ReceiptProvider((b"not json",)),
        ReceiptProvider((_receipt("job-succeeded"),)),
        ReceiptProvider(
            (_receipt("test-phase-failed"), _receipt("check-phase-failed"))
        ),
        ReceiptProvider((_receipt("test-phase-failed"), _receipt("wrong-run"))),
        ReceiptProvider((_receipt("test-phase-failed"),), jobs=2),
        ReceiptProvider(error=AuthorizationError("denied")),
    ],
    ids=[
        "no receipt",
        "wrong run",
        "malformed",
        "not json",
        "the receipt's job succeeded",
        "two receipts",
        "a second, foreign receipt",
        "two failed jobs",
        "the lookup failed",
    ],
)
async def test_anything_else_binds_nothing_and_changes_nothing(
    provider: ReceiptProvider,
) -> None:
    """Byte for byte what a provider that offers no receipts acquires."""
    plain = Provider("complete")
    if provider.jobs != 1:
        plain = ReceiptProvider(jobs=provider.jobs)
        plain.retrieve_core_receipts = None  # type: ignore[assignment,method-assign]
    assert _dump(await _acquire(provider)) == _dump(await _acquire(plain))


@pytest.mark.asyncio
async def test_two_failed_jobs_are_never_asked_about() -> None:
    provider = ReceiptProvider((_receipt("test-phase-failed"),), jobs=2)
    await _acquire(provider)
    assert provider.asked == []


# --- the GitHub provider ----------------------------------------------------


def _archive(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, body in members.items():
            bundle.writestr(name, body)
    return buffer.getvalue()


class ArtifactTransport:
    def __init__(
        self,
        artifacts: list[dict[str, Any]],
        archives: dict[int, bytes],
        *,
        listing_error: Exception | None = None,
    ) -> None:
        self.artifacts = artifacts
        self.archives = archives
        self.listing_error = listing_error
        self.downloads: list[str] = []

    async def get_json(self, path: str) -> tuple[dict[str, Any], HTTPResponse]:
        key = path.split("?")[0]
        empty = HTTPResponse(status=200, headers={}, body=b"{}")
        if key == f"{BASE}/artifacts":
            if self.listing_error is not None:
                raise self.listing_error
            return {"artifacts": self.artifacts}, empty
        routes = {
            BASE: _run(1, HEAD_1),
            f"{BASE}/attempts/1": _run(1, HEAD_1),
            f"{BASE}/attempts/1/jobs": _jobs(1, 11),
        }
        return routes[key], empty

    async def get_bytes(
        self, path: str, *, accept: str = "application/vnd.github+json"
    ) -> HTTPResponse:
        del accept
        if "/artifacts/" in path:
            self.downloads.append(path)
            artifact_id = int(path.split("/artifacts/")[1].split("/")[0])
            body = self.archives[artifact_id]
            return HTTPResponse(status=200, headers={}, body=body)
        body = (
            b"job log\nAssertionError\n##[error]Process completed with exit code 1.\n"
        )
        return HTTPResponse(
            status=200, headers={"content-length": str(len(body))}, body=body
        )


def _provider(transport: ArtifactTransport) -> GitHubActionsProvider:
    provider = GitHubActionsProvider(token="token")
    provider._transport = transport  # type: ignore[assignment]
    return provider


def _github_receipt() -> bytes:
    """The synthetic receipt, as this fake run (repository, run 100) would write it."""
    document = json.loads(_receipt("test-phase-failed"))
    document.update(repository=REPOSITORY, run_id=100)
    return json.dumps(document).encode()


NAME = artifact_prefix(run_id="100", run_attempt=1) + "org-semgrep"


async def _receipts(transport: ArtifactTransport) -> tuple[bytes, ...]:
    return await _provider(transport).retrieve_core_receipts(
        repository=REPOSITORY, run_id="100", run_attempt=1
    )


@pytest.mark.asyncio
async def test_the_provider_downloads_the_one_receipt_of_the_attempt() -> None:
    receipt = _github_receipt()
    transport = ArtifactTransport(
        [
            {"id": 5, "name": "l9-semgrep-pr-semgrep-100-1", "expired": False},
            {"id": 6, "name": NAME.replace("-100-1-", "-100-2-"), "expired": False},
            {"id": 7, "name": NAME, "expired": False, "size_in_bytes": 900},
        ],
        {7: _archive({RECEIPT_MEMBER: receipt, "phases.json": b"[]"})},
    )
    assert await _receipts(transport) == (receipt,)
    assert transport.downloads == ["/repos/Quantum-L9/example/actions/artifacts/7/zip"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transport",
    [
        ArtifactTransport([], {}),
        ArtifactTransport([{"id": 7, "name": NAME, "expired": True}], {}),
        ArtifactTransport(
            [{"id": 7, "name": NAME}, {"id": 8, "name": NAME + "-b"}], {}
        ),
        ArtifactTransport([{"id": 7, "name": NAME}], {7: b"not a zip"}),
        ArtifactTransport(
            [{"id": 7, "name": NAME}], {7: _archive({"other.json": b"{}"})}
        ),
        ArtifactTransport([{"id": 7, "name": NAME, "size_in_bytes": 10**12}], {}),
        ArtifactTransport([], {}, listing_error=AuthorizationError("denied")),
    ],
    ids=[
        "none listed",
        "expired",
        "two receipts",
        "not an archive",
        "no receipt member",
        "too large",
        "listing denied",
    ],
)
async def test_the_provider_returns_nothing_it_cannot_read(
    transport: ArtifactTransport,
) -> None:
    assert await _receipts(transport) == ()


@pytest.mark.asyncio
async def test_end_to_end_the_bundle_carries_the_reduced_receipt() -> None:
    receipt = _github_receipt()
    transport = ArtifactTransport(
        [{"id": 7, "name": NAME, "expired": False}],
        {7: _archive({RECEIPT_MEMBER: receipt})},
    )
    service = FailedLogAcquisitionService(
        _provider(transport), clock=lambda: "2026-12-29T00:00:00Z"
    )
    outcome = await service.acquire_with_bundles(
        repository=REPOSITORY, run_id="100", run_attempt=1
    )
    (bundle,) = outcome.projection.bundles
    facts = bundle["evidence"]["artifact_provenance"][PROVENANCE_KEY]
    assert facts["failure_kind"] == "command"
    assert [(p["phase"], p["status"]) for p in facts["phases"]][-1] == ("test", "fail")


def test_a_nested_member_is_found_and_a_duplicate_is_refused() -> None:
    assert receipt_from_archive(_archive({f"out/{RECEIPT_MEMBER}": b"{}"})) == b"{}"
    assert (
        receipt_from_archive(
            _archive({RECEIPT_MEMBER: b"{}", f"copy/{RECEIPT_MEMBER}": b"{}"})
        )
        is None
    )

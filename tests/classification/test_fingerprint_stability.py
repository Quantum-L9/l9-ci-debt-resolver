"""ADR-RESOLVER-019 needs a fingerprint that survives a rerun.

A job log carries timestamps and an SDK finding id is bound to its snapshot,
so a fingerprint built from either is unique per run: two observations of one
failure never compared equal, `repeated_failure` could never be reached, and
every downstream recurrence count stayed at one.
"""

from __future__ import annotations

import dataclasses
import hashlib

import pytest

from l9_debt_resolver.classification.engine import (
    FAILURE_FINGERPRINT_VERSION,
    RootCauseClassifier,
)
from l9_debt_resolver.contracts.canonical import namespaced_identity
from l9_debt_resolver.correlation.models import (
    EvidenceBundle,
    RepositoryCorrelation,
)
from l9_debt_resolver.sdk.models import SDKFindingReference
from tests.classification.test_engine import correlation
from tests.correlation.test_service import bundle


def _rerun_of(value: EvidenceBundle, *, attempt: int) -> EvidenceBundle:
    """The same failure observed again: only run-bound fields differ."""
    raw = f"2026-07-18T00:0{attempt}:00Z log".encode()
    evidence = dataclasses.replace(
        value.evidence,
        evidence_id="evidence_" + str(attempt) * 64,
        run_id=f"10{attempt}",
        job_id=f"20{attempt}",
        log_sha256=hashlib.sha256(raw).hexdigest(),
        log_size_bytes=len(raw),
        observed_at=f"2026-07-18T00:0{attempt}:00Z",
    )
    return dataclasses.replace(value, evidence=evidence)


def _with_finding(
    value: RepositoryCorrelation,
    *,
    snapshot: str,
    rule_id: str = "L9-PYTHON-BROAD-EXCEPT",
) -> RepositoryCorrelation:
    finding = SDKFindingReference(
        # The SDK derives a finding id from the snapshot id.
        finding_id="fn_semgrep_" + hashlib.sha256(snapshot.encode()).hexdigest(),
        rule_id=rule_id,
        severity="error",
        entity_ids=(),
        evidence_ids=(),
        metadata={},
    )
    return dataclasses.replace(
        value,
        repository_snapshot_id=snapshot,
        correlated_findings=(finding,),
    )


async def _fingerprint(
    value: EvidenceBundle,
    correlated: RepositoryCorrelation,
) -> str:
    trace = await RootCauseClassifier().classify(
        bundle=value,
        correlation=correlated,
    )
    return trace.failure_fingerprint


@pytest.mark.asyncio
async def test_a_rerun_of_one_failure_keeps_its_fingerprint() -> None:
    first = _rerun_of(bundle(), attempt=1)
    second = _rerun_of(bundle(), attempt=2)
    assert first.evidence.log_sha256 != second.evidence.log_sha256

    assert await _fingerprint(first, correlation()) == await _fingerprint(
        second, correlation()
    )


@pytest.mark.asyncio
async def test_a_new_snapshot_of_one_failure_keeps_its_fingerprint() -> None:
    before = _with_finding(correlation(), snapshot="snapshot-1")
    after = _with_finding(correlation(), snapshot="snapshot-2")
    assert (
        before.correlated_findings[0].finding_id
        != after.correlated_findings[0].finding_id
    )

    classifier = RootCauseClassifier()
    first = await classifier.classify(bundle=bundle(), correlation=before)
    second = await classifier.classify(bundle=bundle(), correlation=after)

    assert first.failure_fingerprint == second.failure_fingerprint
    # The classification still names the snapshot it was made against.
    assert first.classification_id != second.classification_id


@pytest.mark.asyncio
async def test_a_different_rule_is_a_different_failure() -> None:
    one = _with_finding(correlation(), snapshot="snapshot-1")
    other = _with_finding(
        correlation(),
        snapshot="snapshot-1",
        rule_id="L9-PYTHON-MUTABLE-DEFAULT",
    )

    assert await _fingerprint(bundle(), one) != await _fingerprint(bundle(), other)


@pytest.mark.asyncio
async def test_a_different_command_is_a_different_failure() -> None:
    value = bundle()
    other = dataclasses.replace(
        value,
        evidence=dataclasses.replace(value.evidence, failed_command="ruff check ."),
    )

    assert await _fingerprint(value, correlation()) != await _fingerprint(
        other, correlation()
    )


@pytest.mark.asyncio
async def test_a_version_1_fingerprint_never_equals_a_version_2_one() -> None:
    value = bundle()
    legacy = namespaced_identity(
        "failure_",
        {
            "category": "test_failure",
            "failed_command": value.evidence.failed_command,
            "log_hash": value.evidence.log_sha256,
            "entity_ids": [],
            "contract_ids": [],
            "finding_ids": [],
        },
    )

    assert FAILURE_FINGERPRINT_VERSION == 2
    assert await _fingerprint(value, correlation()) != legacy

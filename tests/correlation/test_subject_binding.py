"""RES-SUBJECT-ATTEMPT (D-A): correlation binds SDK knowledge to the scanned subject.

The witness is real. Core's "Nightly findings sink" run 47301120016, job
144932703045, attempt 1, ran in `Quantum-L9/l9-ci-core` at `e59d14cb` and
scanned `Quantum-L9/Cognitive.Engine.Graphs` at `7e7911e7`. The fixtures are
that run's own evidence:

* `fixtures/core-nightly-ceg-job.log` is the redacted job log, as acquisition
  produced it, reduced to its SDK-invocation lines, the workflow script lines
  that mention `--repository`, and its two closing error lines. The lines are
  otherwise unmodified.
* `fixtures/core-nightly-ceg-finding-bundle.json` is the run's
  `l9.finding-bundle/v1` (artifact 15824114727), trimmed to its first finding
  and the evidence and classification that finding references, with `summary`
  recounted. It validates against l9-ci-sdk
  `l9_ci/schemas/v1/finding-bundle.schema.json` at
  `7de738e9d33193f2ca72bbd6f8de4d1b92f5011c`.

At `77552d38` correlation opened the knowledge at the host commit and the real
pair raised `SnapshotMismatchError`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.acquisition.models import FailedJob, FailedStep
from l9_debt_resolver.acquisition.subject import (
    EXECUTION_SOURCES,
    SUBJECT_AMBIGUOUS,
    SUBJECT_EVIDENCE_MISSING,
    SUBJECT_KNOWLEDGE_MISMATCH,
    SUBJECT_PROVENANCE_CONFLICT,
    SubjectBindingError,
    correlation_target,
    declared_subject,
    declared_subjects,
)
from l9_debt_resolver.contracts.models import CIRunEvidence
from l9_debt_resolver.correlation.models import EvidenceBundle
from l9_debt_resolver.correlation.service import RepositoryCorrelationService
from l9_debt_resolver.sdk.document_adapter import DocumentSDKKnowledgeProvider
from l9_debt_resolver.sdk.errors import SnapshotMismatchError
from l9_debt_resolver.sdk.finding_bundle_adapter import (
    FindingBundleKnowledgeAdapter,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
JOB_LOG = (FIXTURES / "core-nightly-ceg-job.log").read_text(encoding="utf-8")
FINDING_BUNDLE = FIXTURES / "core-nightly-ceg-finding-bundle.json"

HOST = "Quantum-L9/l9-ci-core"
HOST_SHA = "e59d14cb153bb84a08267ff907baf1a95772092d"
SUBJECT = "Quantum-L9/Cognitive.Engine.Graphs"
SUBJECT_SHA = "7e7911e76e139d6c35d4d5e15c6190502327a753"
RUN_ID = "47301120016"
JOB_ID = "144932703045"


def _provenance(log: str = JOB_LOG) -> dict[str, Any]:
    """The provenance acquisition writes: execution identity plus explicit subject."""
    subject = declared_subject(log)
    assert subject is not None
    return {
        "source": "github_actions_job_log",
        "retrieval_id": "retrieval_" + "b" * 64,
        "retrieved_at": "2026-12-08T14:04:00Z",
        "run_attempt": 1,
        "execution": {
            "repository": HOST,
            "run_id": RUN_ID,
            "run_attempt": 1,
            "job_id": JOB_ID,
            "workflow_path": ".github/workflows/nightly-sink.yml",
            "workflow_revision": HOST_SHA,
            "sources": dict(EXECUTION_SOURCES),
        },
        "subject": subject.as_dict(),
    }


def _bundle(log: str, provenance: dict[str, Any] | None = None) -> EvidenceBundle:
    evidence = CIRunEvidence(
        evidence_id="evidence_" + "9" * 64,
        provider="github_actions",
        run_id=RUN_ID,
        job_id=JOB_ID,
        job_name="Nightly Quantum-L9/Cognitive.Engine.Graphs",
        failed_command="Update the nightly findings issue and apply the ratchet",
        conclusion="failure",
        log_sha256=hashlib.sha256(log.encode("utf-8")).hexdigest(),
        log_size_bytes=len(log.encode("utf-8")),
        log_completeness="complete",
        authority_class="RUNTIME_LOG",
        artifact_provenance=provenance
        or {
            "source": "github_actions_job_log",
            "retrieval_id": "retrieval_" + "b" * 64,
            "retrieved_at": "2026-12-08T14:04:00Z",
        },
        observed_at="2026-12-08T14:04:00Z",
        limitations=(),
    )
    job = FailedJob(
        provider="github_actions",
        run_id=RUN_ID,
        job_id=JOB_ID,
        name="Nightly Quantum-L9/Cognitive.Engine.Graphs",
        status="completed",
        conclusion="failure",
        started_at=None,
        completed_at=None,
        runner_name=None,
        labels=(),
        failed_steps=(
            FailedStep(
                number=53,
                name="Update the nightly findings issue and apply the ratchet",
                conclusion="failure",
            ),
        ),
    )
    return EvidenceBundle(
        repository=HOST,
        revision=HOST_SHA,
        evidence=evidence,
        redacted_log=log,
        failed_job=job,
    )


def _knowledge(repository: str = SUBJECT) -> DocumentSDKKnowledgeProvider:
    document = FindingBundleKnowledgeAdapter().build_from_path(
        FINDING_BUNDLE, repository=repository
    )
    return DocumentSDKKnowledgeProvider(document)


def _correlate(bundle: EvidenceBundle, knowledge: DocumentSDKKnowledgeProvider) -> Any:
    return asyncio.run(RepositoryCorrelationService(knowledge).correlate(bundle))


def _log_without_declaration() -> str:
    return "\n".join(
        line for line in JOB_LOG.splitlines() if "--repository " not in line
    )


class TestRealRunShape:
    def test_the_fixture_declares_exactly_the_scanned_subject(self) -> None:
        (subject,) = declared_subjects(JOB_LOG)
        assert (subject.repository, subject.revision) == (SUBJECT, SUBJECT_SHA)
        assert subject.snapshot_id == SUBJECT_SHA

    def test_the_finding_bundle_snapshot_is_the_subject(self) -> None:
        # SDK fields, l9-ci-sdk@7de738e9: snapshot.revision, snapshot.snapshot_id.
        bundle = json.loads(FINDING_BUNDLE.read_text(encoding="utf-8"))
        assert bundle["schema"] == "l9.finding-bundle/v1"
        assert bundle["snapshot"]["revision"] == SUBJECT_SHA
        assert bundle["snapshot"]["snapshot_id"] == SUBJECT_SHA

    def test_a_central_run_correlates_with_the_bundle_it_produced(self) -> None:
        """Known-bad at 77552d38 (SnapshotMismatchError); known-good after."""
        bundle = _bundle(JOB_LOG, _provenance())
        correlation = _correlate(bundle, _knowledge())
        # The execution identity is kept, not replaced by the subject.
        assert (bundle.repository, bundle.revision) == (HOST, HOST_SHA)

        assert correlation.repository_snapshot_id == SUBJECT_SHA
        bindings = [
            item
            for item in correlation.limitations
            if item.startswith("sdk evidence bound to the scanned subject")
        ]
        assert len(bindings) == 1
        # Identifiers travel as hashes, never raw.
        for raw in (HOST, HOST_SHA, SUBJECT, SUBJECT_SHA):
            assert raw not in bindings[0]
        assert hashlib.sha256(SUBJECT_SHA.encode()).hexdigest() in bindings[0]
        assert hashlib.sha256(HOST_SHA.encode()).hexdigest() in bindings[0]

    def test_the_host_commit_is_never_what_the_knowledge_is_opened_at(self) -> None:
        target = correlation_target(
            host_repository=HOST,
            host_revision=HOST_SHA,
            redacted_log=JOB_LOG,
            recorded_subject=_provenance()["subject"],
        )
        assert (target.repository, target.revision) == (SUBJECT, SUBJECT_SHA)
        assert (target.host_repository, target.host_revision) == (HOST, HOST_SHA)


class TestRefusals:
    def test_no_subject_evidence_is_refused_with_a_named_reason(self) -> None:
        """Host differs from the knowledge and the log declares nothing."""
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(_log_without_declaration()), _knowledge())
        assert raised.value.reason == SUBJECT_EVIDENCE_MISSING
        # Still a snapshot mismatch for every caller that refuses one.
        assert isinstance(raised.value, SnapshotMismatchError)

    def test_a_log_declaration_without_the_explicit_binding_is_refused(
        self,
    ) -> None:
        """FW-D7: host may differ from subject only through an explicit binding.

        The log declares CEG, but the evidence carries no recorded subject (as
        evidence acquired before this change does). Correlation does not infer
        one: the knowledge is refused, and the host commit is never bound.
        """
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(JOB_LOG), _knowledge())
        assert raised.value.reason == SUBJECT_EVIDENCE_MISSING

    def test_a_snapshot_subject_mismatch_still_raises_snapshot_mismatch(
        self,
    ) -> None:
        # Not weakened: every subject refusal is a SnapshotMismatchError.
        log = JOB_LOG.replace(SUBJECT_SHA, "f" * 40)
        with pytest.raises(SnapshotMismatchError):
            _correlate(_bundle(log, _provenance(log)), _knowledge())

    def test_without_evidence_the_target_stays_the_host(self) -> None:
        target = correlation_target(
            host_repository=HOST,
            host_revision=HOST_SHA,
            redacted_log=_log_without_declaration(),
        )
        assert target.subject is None
        assert target.limitation() is None

    def test_a_caller_named_repository_alone_cannot_bind(self) -> None:
        # The knowledge's repository comes from `build-sdk-knowledge
        # --repository`. Naming the subject there, without the log declaring
        # it, is the caller flag alone and is refused.
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(_log_without_declaration()), _knowledge(SUBJECT))
        assert raised.value.reason == SUBJECT_EVIDENCE_MISSING

    def test_knowledge_for_another_repository_than_declared_is_refused(
        self,
    ) -> None:
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(
                _bundle(JOB_LOG, _provenance()), _knowledge("Quantum-L9/another")
            )
        assert raised.value.reason == SUBJECT_KNOWLEDGE_MISMATCH

    def test_knowledge_at_another_revision_than_declared_is_refused(self) -> None:
        log = JOB_LOG.replace(SUBJECT_SHA, "f" * 40)
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(log, _provenance(log)), _knowledge())
        assert raised.value.reason == SUBJECT_KNOWLEDGE_MISMATCH

    def test_a_declared_snapshot_other_than_the_knowledge_is_refused(self) -> None:
        log = JOB_LOG.replace(
            f"--snapshot-id {SUBJECT_SHA}", "--snapshot-id snapshot_other"
        )
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(log, _provenance(log)), _knowledge())
        assert raised.value.reason == SUBJECT_KNOWLEDGE_MISMATCH

    def test_two_declared_subjects_are_ambiguous(self) -> None:
        second = (
            "2026-12-04T08:51:53.0000000Z Executing SDK command: [REDACTED:UNIX_PATH] "
            "semgrep run --repository Quantum-L9/another --revision " + "c" * 40
        )
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(JOB_LOG + second + "\n", _provenance()), _knowledge())
        assert raised.value.reason == SUBJECT_AMBIGUOUS

    def test_provenance_disagreeing_with_the_log_is_refused(self) -> None:
        provenance = _provenance()
        provenance["subject"] = {
            **provenance["subject"],
            "repository": "Quantum-L9/another",
        }
        with pytest.raises(SubjectBindingError) as raised:
            _correlate(_bundle(JOB_LOG, provenance), _knowledge())
        assert raised.value.reason == SUBJECT_PROVENANCE_CONFLICT


class TestDeclarationParsing:
    def test_workflow_script_mentions_are_not_declarations(self) -> None:
        log = '\x1b[36;1m  --repository "${REPOSITORY}" --revision "${REVISION}" \\\n'
        assert declared_subjects(log) == ()

    def test_an_invocation_without_a_full_revision_is_not_a_declaration(
        self,
    ) -> None:
        log = "Executing SDK command: x semgrep run --repository A/b --revision abc\n"
        assert declared_subjects(log) == ()

    def test_a_declaration_in_the_host_repository_keeps_the_host_binding(
        self,
    ) -> None:
        # A same-repository analysis (for example at a pull-request merge
        # commit) is bound by the merge-commit rule, not here.
        log = (
            "Executing SDK command: x semgrep run --repository "
            f"{HOST} --revision {'d' * 40}\n"
        )
        target = correlation_target(
            host_repository=HOST, host_revision=HOST_SHA, redacted_log=log
        )
        assert (target.repository, target.revision) == (HOST, HOST_SHA)
        assert target.subject is None


# --- Auditor findings (independent audit of PR #92 at df8fc49d, FW-D7) -------
# Criteria: the CTO-relayed binding clarification (operator decision FW-D7,
# 2026-12-08T14:34Z). Producer-owned structured evidence -- Core #449's Analyze
# receipt `l9.core-analyze-receipt` (l9-ci-core 2ec62578,
# `.l9/core-analyze-receipt.schema.json`) -- is used before log scraping, and
# the lane spec names each field's source. The spec also dispositions (a) the
# missing central-nightly feedback trigger, (b) nightly artifact discovery and
# (c) the PR-only SDK lookup, as fixes or as owner-named findings.

AUDIT_SPEC = (
    Path(__file__).resolve().parents[2] / "docs" / "specs" / "RES-SUBJECT-ATTEMPT.md"
)


def _audit_spec_paragraphs() -> list[str]:
    text = AUDIT_SPEC.read_text(encoding="utf-8")
    return [block for block in text.split("\n\n") if block.strip()]


def test_audit_spec_sources_execution_and_subject_from_the_core_analyze_receipt() -> (
    None
):
    text = AUDIT_SPEC.read_text(encoding="utf-8")
    assert "l9.core-analyze-receipt" in text
    # Core's receipt field names (schema v3 at l9-ci-core 2ec62578).
    for field in ("tested_revision", "workflow_path", "run_attempt", "repository"):
        assert f"`{field}`" in text, f"spec does not name the source of {field}"


@pytest.mark.parametrize(
    ("item", "keywords"),
    [
        ("(a) central-nightly feedback trigger", ("nightly", "trigger")),
        ("(b) nightly artifact discovery", ("nightly", "artifact", "discover")),
        ("(c) PR-only SDK lookup", ("pr-only", "lookup")),
    ],
)
def test_audit_spec_dispositions_each_known_gap(
    item: str, keywords: tuple[str, ...]
) -> None:
    matches = [
        block
        for block in _audit_spec_paragraphs()
        if all(word in block.lower() for word in keywords)
    ]
    assert matches, f"spec does not disposition {item}"
    disposition = re.compile(r"(?i)\bowner\s*:|\bfixed\b|\blane\b")
    assert any(disposition.search(block) for block in matches), (
        f"{item} is mentioned without a fix, a named owner or an owning lane"
    )

"""RES-ABSENT-SUBJECT (amendment A1 of RES-REF-ADVANCE).

An explicit absence of SDK evidence must stay reportable for evidence that
carries an explicit cross-repository subject.

At `e6956bfc` correlation applied the declared snapshot-id check to
`AbsentSDKKnowledge`, whose snapshot id is `snapshot_absent_…`, and raised
`subject_knowledge_mismatch`. `build-feedback-event --no-sdk-evidence <reason>`
therefore failed for every central nightly job whose bundle could not be
located. With no SDK knowledge there is nothing to mismatch.

Supplied knowledge is unchanged (FW-D7): it must still equal the evaluated
subject, and a mismatch still raises `SnapshotMismatchError`.

The witness is real: Core run 47301120016, job 144932703045, host
l9-ci-core `e59d14cb`, subject Cognitive.Engine.Graphs `7e7911e7`. The log and
bundle fixtures are the ones `test_subject_binding.py` documents.
"""

from __future__ import annotations

import asyncio
import functools
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.acquisition.subject import SubjectBindingError
from l9_debt_resolver.cli import AbsentSDKKnowledge
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.correlation.service import RepositoryCorrelationService
from l9_debt_resolver.feedback.builder import build_feedback_event
from l9_debt_resolver.feedback.emission import FeedbackEmissionPolicy
from l9_debt_resolver.feedback.identity import repository_pseudonym
from l9_debt_resolver.sdk.errors import SnapshotMismatchError

from .test_subject_binding import (
    HOST,
    HOST_SHA,
    JOB_LOG,
    SUBJECT,
    SUBJECT_SHA,
    _bundle,
    _correlate,
    _knowledge,
    _log_without_declaration,
    _provenance,
)


def _absent(bundle: Any, reason: str = "artifact_expired") -> Any:
    service = RepositoryCorrelationService(AbsentSDKKnowledge(reason))
    return asyncio.run(service.correlate(bundle))


class TestAbsenceWithExplicitSubject:
    def test_the_absence_is_correlated_without_a_mismatch(self) -> None:
        """Known-bad at e6956bfc: `subject_knowledge_mismatch`; known-good after."""
        correlation = _absent(_bundle(JOB_LOG, _provenance()))

        assert "no SDK evidence: artifact_expired" in correlation.limitations
        assert correlation.repository_snapshot_id.startswith("snapshot_absent_")
        # Nothing was bound, so no binding is claimed.
        assert not any(
            item.startswith("sdk evidence bound to the scanned subject")
            for item in correlation.limitations
        )

    def _event(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
        evidence = _bundle(JOB_LOG, _provenance())
        document = {
            "schema_version": "l9.evidence-bundle/v1",
            "repository": evidence.repository,
            "revision": evidence.revision,
            "evidence": evidence.evidence.as_dict(),
            "redacted_log": evidence.redacted_log,
            "failed_job": evidence.failed_job.as_dict(),
        }
        SchemaValidator(schema_root() / "evidence-bundle.schema.json").validate(
            document
        )
        bundle_path = tmp_path / "evidence.json"
        bundle_path.write_text(json.dumps(document), encoding="utf-8")
        output = tmp_path / "event.json"
        monkeypatch.setenv("L9_FEEDBACK_PSEUDONYM_KEY", "k" * 32)
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "l9-debt-resolver",
                "build-feedback-event",
                "--evidence-bundle",
                str(bundle_path),
                "--no-sdk-evidence",
                "artifact_expired",
                "--repository",
                HOST,
                "--run-id",
                "47301120016",
                "--output",
                str(output),
            ],
        )

        assert cli.main() == 0
        event: dict[str, Any] = json.loads(output.read_text(encoding="utf-8"))
        return event

    def test_build_feedback_event_publishes_the_absence(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        event = self._event(monkeypatch, tmp_path)
        assert "no SDK evidence: artifact_expired" in event["limitations"]
        # The execution identity stays the Core run's: one attempt, and the
        # event is keyed to the host repository passed as --repository.
        assert event["failure"]["attempt_number"] == 1

    def test_the_event_names_the_scanned_repository_apart_from_the_run(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A real central run: Core's job, another repository's findings."""
        key = ("k" * 32).encode()
        host = repository_pseudonym(repository=HOST, pseudonym_key=key)
        before = self._event(monkeypatch, tmp_path)
        assert "subject_pseudonym" not in before, "off until the consumer reads it"
        monkeypatch.setattr(
            cli,
            "build_feedback_event",
            functools.partial(
                build_feedback_event,
                emission_policy=FeedbackEmissionPolicy(subject_pseudonym=True),
            ),
        )
        event = self._event(monkeypatch, tmp_path)
        assert event["repository_pseudonym"] == host
        assert event["subject_pseudonym"] == repository_pseudonym(
            repository=SUBJECT, pseudonym_key=key
        )
        assert event["event_id"] == before["event_id"]


class TestSuppliedKnowledgeUnchanged:
    def test_knowledge_matching_the_subject_is_bound(self) -> None:
        correlation = _correlate(_bundle(JOB_LOG, _provenance()), _knowledge())
        assert correlation.repository_snapshot_id == SUBJECT_SHA

    def test_knowledge_mismatching_the_subject_still_raises(self) -> None:
        # Knowledge for the host, where the evidence's subject is CEG.
        with pytest.raises(SnapshotMismatchError) as raised:
            _correlate(_bundle(JOB_LOG, _provenance()), _knowledge(HOST))
        assert isinstance(raised.value, SubjectBindingError)

    def test_a_declared_snapshot_other_than_the_knowledge_still_raises(self) -> None:
        log = JOB_LOG.replace(
            f"--snapshot-id {SUBJECT_SHA}", "--snapshot-id snapshot_other"
        )
        with pytest.raises(SnapshotMismatchError):
            _correlate(_bundle(log, _provenance(log)), _knowledge())


class TestSameRepositoryAbsenceUnchanged:
    def test_an_absence_without_a_subject_is_unchanged(self) -> None:
        correlation = _absent(_bundle(_log_without_declaration()), "no_analysis_run")
        assert "no SDK evidence: no_analysis_run" in correlation.limitations
        assert correlation.repository_snapshot_id.startswith("snapshot_absent_")

    def test_the_absence_is_opened_at_the_host_when_no_subject_is_bound(
        self,
    ) -> None:
        seen: dict[str, str] = {}

        class Recording(AbsentSDKKnowledge):
            async def open_repository_snapshot(
                self, *, repository: str, revision: str
            ) -> Any:
                seen.update(repository=repository, revision=revision)
                return await super().open_repository_snapshot(
                    repository=repository, revision=revision
                )

        service = RepositoryCorrelationService(Recording("no_analysis_run"))
        asyncio.run(service.correlate(_bundle(_log_without_declaration())))
        assert seen == {"repository": HOST, "revision": HOST_SHA}

    def test_the_absence_with_a_subject_is_opened_at_that_subject(self) -> None:
        seen: dict[str, str] = {}

        class Recording(AbsentSDKKnowledge):
            async def open_repository_snapshot(
                self, *, repository: str, revision: str
            ) -> Any:
                seen.update(repository=repository, revision=revision)
                return await super().open_repository_snapshot(
                    repository=repository, revision=revision
                )

        service = RepositoryCorrelationService(Recording("artifact_expired"))
        asyncio.run(service.correlate(_bundle(JOB_LOG, _provenance())))
        assert seen == {"repository": SUBJECT, "revision": SUBJECT_SHA}


# --- Auditor findings (independent audit of PR #96 at b125c34c, FW-D7) -------
# Criterion (CTO relay, FW-D7 binding): supplied knowledge must still equal the
# evaluated subject; nothing about SnapshotMismatchError is weakened, and only
# the absence path changes. `_is_declared_absence` recognises an absence by two
# string marks, a `snapshot_absent_` snapshot-id prefix and a `no SDK evidence:`
# limitation. A supplied knowledge document carries both fields from its
# producer (the SDK bundle's `snapshot.snapshot_id` and `limitations`), so a
# supplied document bearing those marks skips the declared snapshot-id check.
# At e6956bfc it raises; the absence must be recognised by what supplied it
# (`AbsentSDKKnowledge`), not by strings a document can carry.


def test_audit_supplied_knowledge_with_absence_marks_still_raises() -> None:
    from l9_debt_resolver.sdk.document_adapter import DocumentSDKKnowledgeProvider
    from l9_debt_resolver.sdk.finding_bundle_adapter import (
        FindingBundleKnowledgeAdapter,
    )

    from .test_subject_binding import FINDING_BUNDLE

    document = FindingBundleKnowledgeAdapter().build_from_path(
        FINDING_BUNDLE, repository=SUBJECT
    )
    document = json.loads(json.dumps(document))
    document["snapshot"]["snapshot_id"] = "snapshot_absent_" + "0" * 64
    document["snapshot"]["limitations"] = [
        *document["snapshot"].get("limitations", []),
        "no SDK evidence: artifact_expired",
    ]
    knowledge = DocumentSDKKnowledgeProvider(document)
    with pytest.raises(SnapshotMismatchError):
        _correlate(_bundle(JOB_LOG, _provenance()), knowledge)

"""RES-SUBJECT-ATTEMPT (D-A): knowledge about another repository is refused by name.

The document adapter is the last line: it is asked to open its knowledge at
the repository and commit that correlation chose. A request for another
repository means the failed run declared no subject in the repository the
knowledge describes, so the knowledge is refused with
`subject_evidence_missing`. It is never bound to the requested host. A
same-repository revision mismatch stays the plain `SnapshotMismatchError` it
always was.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from l9_debt_resolver.acquisition.subject import (
    SUBJECT_EVIDENCE_MISSING,
    SubjectBindingError,
)
from l9_debt_resolver.sdk.document_adapter import DocumentSDKKnowledgeProvider
from l9_debt_resolver.sdk.errors import SnapshotMismatchError

SUBJECT = "Quantum-L9/Cognitive.Engine.Graphs"
SUBJECT_SHA = "7e7911e76e139d6c35d4d5e15c6190502327a753"


def _document() -> dict[str, Any]:
    return {
        "schema_version": "l9.sdk-knowledge-document/v1",
        "repository": SUBJECT,
        "revision": SUBJECT_SHA,
        "snapshot": {
            "snapshot_id": SUBJECT_SHA,
            "repository": SUBJECT,
            "revision": SUBJECT_SHA,
        },
        "entities": [],
        "tests": [],
        "contracts": [],
        "findings": [],
    }


def _open(repository: str, revision: str) -> Any:
    provider = DocumentSDKKnowledgeProvider(_document())
    return asyncio.run(
        provider.open_repository_snapshot(repository=repository, revision=revision)
    )


def test_another_repository_is_refused_with_a_named_reason() -> None:
    with pytest.raises(SubjectBindingError) as raised:
        _open("Quantum-L9/l9-ci-core", "e59d14cb153bb84a08267ff907baf1a95772092d")
    assert raised.value.reason == SUBJECT_EVIDENCE_MISSING
    assert isinstance(raised.value, SnapshotMismatchError)


def test_a_same_repository_revision_mismatch_is_unchanged() -> None:
    with pytest.raises(SnapshotMismatchError) as raised:
        _open(SUBJECT, "f" * 40)
    assert not isinstance(raised.value, SubjectBindingError)
    assert str(raised.value) == "SDK snapshot does not match repository revision"


def test_the_described_subject_opens() -> None:
    assert _open(SUBJECT, SUBJECT_SHA).snapshot_id == SUBJECT_SHA

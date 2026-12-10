"""`build-feedback-event` binds merge-commit knowledge to a head, or names absence.

A pull_request L9 Analysis run analyses the merge of the head into the base, so
its finding bundle names the merge commit while the failed run's evidence names
the head. Without a binding `DocumentSDKKnowledgeProvider` refuses the pair
(`SnapshotMismatchError`) -- which is right for any other mismatch, and stays so.
`--sdk-knowledge-for-head` accepts the pair only when the commit document shows
a merge commit with the head among its parents. `--no-sdk-evidence` replaces a
hand-written empty knowledge document with a named absence.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.feedback.emission import (
    DEFAULT_EMISSION_POLICY,
    FeedbackEmissionPolicy,
    gated_absence_reasons,
)
from l9_debt_resolver.feedback.errors import FeedbackEmissionError
from l9_debt_resolver.sdk.errors import SDKContractError, SnapshotMismatchError
from tests.feedback.test_feedback_workflow_bundles import (
    ASSERTION_LOG,
    HEAD_SHA,
    REPOSITORY,
    RUN_ID,
    _bundle,
    _validate,
)

MERGE = "325237cfc457bce334ab59ffd6b3e0983565b47a"
BASE = "b" * 40


def _knowledge(revision: str) -> dict[str, Any]:
    return {
        "schema_version": "l9.sdk-knowledge-document/v1",
        "repository": REPOSITORY,
        "revision": revision,
        "snapshot": {
            "snapshot_id": revision,
            "repository": REPOSITORY,
            "revision": revision,
        },
        "entities": [],
        "tests": [],
        "contracts": [],
        "findings": [],
    }


def _write(path: Path, value: Any) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _build(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *arguments: str
) -> dict[str, Any]:
    evidence = _write(
        tmp_path / "evidence.json", _bundle(log=ASSERTION_LOG, job_id="1")
    )
    output = tmp_path / "event.json"
    monkeypatch.setenv("L9_FEEDBACK_PSEUDONYM_KEY", "k" * 32)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "l9-debt-resolver",
            "build-feedback-event",
            "--evidence-bundle",
            str(evidence),
            "--repository",
            REPOSITORY,
            "--run-id",
            RUN_ID,
            "--output",
            str(output),
            *arguments,
        ],
    )
    assert cli.main() == 0
    event: dict[str, Any] = json.loads(output.read_text(encoding="utf-8"))
    _validate(event)
    return event


def _bound(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    commit: dict[str, Any],
    knowledge_revision: str = MERGE,
) -> dict[str, Any]:
    knowledge = _write(tmp_path / "knowledge.json", _knowledge(knowledge_revision))
    document = _write(tmp_path / "commit.json", commit)
    return _build(
        monkeypatch,
        tmp_path,
        "--SDK-knowledge",
        str(knowledge),
        "--sdk-knowledge-for-head",
        HEAD_SHA,
        "--sdk-knowledge-commit",
        str(document),
    )


def _commit(sha: str, *parents: str) -> dict[str, Any]:
    return {"sha": sha, "parents": [{"sha": parent} for parent in parents]}


def test_merge_commit_knowledge_without_a_binding_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The known-bad: the real pull_request pair, as acquisition and
    # build-sdk-knowledge produce it, cannot be correlated at all.
    knowledge = _write(tmp_path / "knowledge.json", _knowledge(MERGE))
    with pytest.raises(SnapshotMismatchError):
        _build(monkeypatch, tmp_path, "--SDK-knowledge", str(knowledge))


def test_a_merge_commit_of_the_head_is_bound_and_recorded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    event = _bound(monkeypatch, tmp_path, _commit(MERGE, BASE, HEAD_SHA))

    bindings = [
        item
        for item in event["limitations"]
        if item.startswith("sdk evidence bound via PR merge commit")
    ]
    assert len(bindings) == 1
    # Commits travel as hashes, like every other identifier in the event.
    assert MERGE not in bindings[0]
    assert HEAD_SHA not in bindings[0]


@pytest.mark.parametrize(
    "commit",
    [
        _commit(MERGE, BASE, "c" * 40),  # the head is not a parent
        _commit(MERGE, HEAD_SHA),  # not a merge commit
        _commit(MERGE),  # no parents
    ],
)
def test_any_other_relation_stays_a_snapshot_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, commit: dict[str, Any]
) -> None:
    with pytest.raises(SnapshotMismatchError):
        _bound(monkeypatch, tmp_path, commit)


def test_a_commit_document_for_another_revision_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The commit proves a merge of the head, but the knowledge was analysed at
    # a different commit: the knowledge's own revision check refuses it.
    with pytest.raises(SnapshotMismatchError):
        _bound(
            monkeypatch,
            tmp_path,
            _commit("d" * 40, BASE, HEAD_SHA),
            knowledge_revision=MERGE,
        )


def test_a_commit_document_without_a_sha_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(SDKContractError):
        _bound(monkeypatch, tmp_path, {"parents": [{"sha": BASE}, {"sha": HEAD_SHA}]})


def test_a_binding_without_its_commit_document_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    knowledge = _write(tmp_path / "knowledge.json", _knowledge(MERGE))
    with pytest.raises(SystemExit, match="needs --sdk-knowledge-commit"):
        _build(
            monkeypatch,
            tmp_path,
            "--SDK-knowledge",
            str(knowledge),
            "--sdk-knowledge-for-head",
            HEAD_SHA,
        )


def test_no_sdk_evidence_names_the_absence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    event = _build(monkeypatch, tmp_path, "--no-sdk-evidence", "artifact_expired")

    assert "no SDK evidence: artifact_expired" in event["limitations"]
    assert event["correlation"]["finding_ids"] == []
    assert event["correlation"]["entity_count"] == 0


@pytest.mark.parametrize(
    "arguments",
    [
        ("--no-sdk-evidence", "because"),  # outside the closed reason set
        ("--no-sdk-evidence", "artifact_expired", "--SDK-knowledge", "k.json"),
        (),  # neither knowledge nor a named absence
    ],
)
def test_the_knowledge_source_is_exactly_one_known_option(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    with pytest.raises(SystemExit):
        _build(monkeypatch, tmp_path, *arguments)


def test_every_absence_reason_builds_a_valid_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # RES-SUBJECT-UNBOUND (FW-D8): a reason the default emission policy gates
    # is refused by name instead of built. The gated set is read from the
    # policy, so a future reason is built here unless the policy gates it.
    gated = gated_absence_reasons(DEFAULT_EMISSION_POLICY)
    assert gated == {"subject_unbound"}
    assert gated <= set(cli.NO_SDK_EVIDENCE_REASONS)
    for reason in cli.NO_SDK_EVIDENCE_REASONS:
        if reason in gated:
            continue
        event = _build(monkeypatch, tmp_path, "--no-sdk-evidence", reason)
        assert f"no SDK evidence: {reason}" in event["limitations"]
    for reason in sorted(gated):
        with pytest.raises(
            FeedbackEmissionError, match=f"{reason} absence reason emission is disabled"
        ):
            _build(monkeypatch, tmp_path, "--no-sdk-evidence", reason)
    assert (
        gated_absence_reasons(
            FeedbackEmissionPolicy(subject_unbound_absence_reason=True)
        )
        == frozenset()
    )


def test_an_unknown_reason_is_refused_by_the_provider() -> None:
    with pytest.raises(SDKContractError):
        cli.AbsentSDKKnowledge("because")

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from l9_debt_resolver.remediation.errors import (
    PatchPreconditionError,
)
from l9_debt_resolver.remediation.models import (
    RemediationPlan,
    ReplaceTextOperation,
)
from l9_debt_resolver.remediation.policy import (
    RemediationBounds,
)
from l9_debt_resolver.remediation.transaction import (
    WorkspaceTransaction,
)


def plan(
    *,
    before: str,
    replacement: str,
) -> RemediationPlan:
    operation = ReplaceTextOperation(
        operation_id="operation_" + "a" * 64,
        path="src/app.py",
        expected_file_sha256=hashlib.sha256(before.encode("utf-8")).hexdigest(),
        expected_text="old",
        replacement_text=replacement,
        replacement_sha256=hashlib.sha256(replacement.encode("utf-8")).hexdigest(),
        evidence_ids=("evidence_" + "b" * 64,),
        justification="bounded change",
    )
    return RemediationPlan(
        plan_id="remediation_plan_" + "c" * 64,
        classification_id=("classification_" + "d" * 64),
        failure_fingerprint=("failure_" + "e" * 64),
        repository_snapshot_id="snapshot-1",
        repository_revision="f" * 40,
        remediation_class="bounded_source",
        evidence_ids=("evidence_" + "b" * 64,),
        justification="bounded change",
        operations=(operation,),
        expected_changed_paths=("src/app.py",),
        expected_package_boundaries=(),
        expected_contract_ids=(),
        expected_dependency_edges=(),
        validation_plan_id="validation-plan-1",
        approval=None,
    )


def test_transaction_applies_and_rolls_back(
    tmp_path: Path,
) -> None:
    target = tmp_path / "src/app.py"
    target.parent.mkdir()
    before = "value = 'old'\n"
    target.write_text(before, encoding="utf-8")
    transaction = WorkspaceTransaction(
        workspace_root=tmp_path,
        bounds=RemediationBounds(),
    )
    transaction.apply(
        plan(
            before=before,
            replacement="new",
        )
    )
    assert "new" in target.read_text(encoding="utf-8")
    transaction.rollback()
    assert target.read_text(encoding="utf-8") == before


def test_hash_mismatch_rejects_patch(
    tmp_path: Path,
) -> None:
    target = tmp_path / "src/app.py"
    target.parent.mkdir()
    target.write_text(
        "value = 'different'\n",
        encoding="utf-8",
    )
    transaction = WorkspaceTransaction(
        workspace_root=tmp_path,
        bounds=RemediationBounds(),
    )
    with pytest.raises(PatchPreconditionError):
        transaction.apply(
            plan(
                before="value = 'old'\n",
                replacement="new",
            )
        )


def test_failed_rollback_keeps_the_original_and_its_cause(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # D1 (CICV-B2): a restore failure used to be collected and then dropped,
    # and the originals were cleared, so the file's pre-patch bytes were lost
    # and a second rollback could not restore them.
    from l9_debt_resolver.remediation import transaction as module
    from l9_debt_resolver.remediation.errors import TransactionError

    target = tmp_path / "src/app.py"
    target.parent.mkdir()
    before = "value = 'old'\n"
    target.write_text(before, encoding="utf-8")
    workspace = WorkspaceTransaction(
        workspace_root=tmp_path,
        bounds=RemediationBounds(),
    )
    workspace.apply(plan(before=before, replacement="new"))

    real_write = module._atomic_write

    def failing_write(path: Path, content: bytes) -> None:
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(module, "_atomic_write", failing_write)
    with pytest.raises(TransactionError, match=r"src/app\.py") as raised:
        workspace.rollback()
    cause = raised.value.__cause__
    assert isinstance(cause, ExceptionGroup)
    assert [type(error) for error in cause.exceptions] == [PermissionError]
    assert any("restoring" in note for note in cause.exceptions[0].__notes__)
    assert "new" in target.read_text(encoding="utf-8")  # still patched

    # The original survived the failed attempt, so a retry restores it.
    monkeypatch.setattr(module, "_atomic_write", real_write)
    workspace.rollback()
    assert target.read_text(encoding="utf-8") == before

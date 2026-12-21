"""Direct tests of the repeated-edit guard (`l9_debt_resolver.retry_guard`).

The guard is exercised three ways: `claim` itself, the local call site
(`WorkspaceTransaction.apply`), and the remote call site
(`AttemptLedger.next_attempt`). Every assertion records what the code does
today, including the one case it does not catch: an edit that differs only in
whitespace is a different claim.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from l9_debt_resolver.remediation.errors import PatchPreconditionError
from l9_debt_resolver.remediation.models import RemediationPlan, ReplaceTextOperation
from l9_debt_resolver.remediation.policy import RemediationBounds
from l9_debt_resolver.remediation.transaction import WorkspaceTransaction
from l9_debt_resolver.remote.errors import AttemptLimitReachedError
from l9_debt_resolver.remote.ledger import AttemptLedger
from l9_debt_resolver.retry_guard import claim, digest, state_root

SCOPE = "quantum-l9/example"
EDIT: list[object] = [["src/app.py", "a" * 64, "b" * 64]]

# A fresh interpreter with no state shared with this one but the directory.
CLAIM_PROGRAM = """
import json, pathlib, sys, time
from l9_debt_resolver.retry_guard import claim
directory, scope, edits, gate = sys.argv[1:5]
while gate and not pathlib.Path(gate).exists():
    time.sleep(0.001)
print(json.dumps(claim(pathlib.Path(directory), scope, json.loads(edits))))
"""


def _claim_in_fresh_process(
    directory: Path, scope: str, edits: list[object]
) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [
            sys.executable,
            "-c",
            CLAIM_PROGRAM,
            str(directory),
            scope,
            json.dumps(edits),
            "",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )


def _result(process: subprocess.Popen[str]) -> bool:
    out, _ = process.communicate(timeout=60)
    assert process.returncode == 0
    value = json.loads(out)
    assert isinstance(value, bool)
    return value


# --- restart -----------------------------------------------------------------


def test_a_claim_is_still_refused_by_a_fresh_process(tmp_path: Path) -> None:
    assert claim(tmp_path, SCOPE, EDIT) is True
    assert _result(_claim_in_fresh_process(tmp_path, SCOPE, EDIT)) is False


def test_a_claim_made_by_another_process_is_refused_here(tmp_path: Path) -> None:
    assert _result(_claim_in_fresh_process(tmp_path, SCOPE, EDIT)) is True
    assert claim(tmp_path, SCOPE, EDIT) is False
    # The claim is one empty file named by the identity, private to the owner.
    (entry,) = tmp_path.iterdir()
    assert entry.read_bytes() == b""
    assert entry.stat().st_mode & 0o777 == 0o600


def test_a_remote_claim_survives_a_new_ledger_instance(tmp_path: Path) -> None:
    path = tmp_path / "state" / "attempts.json"
    first = AttemptLedger(path=path, maximum_attempts=5)
    assert first.next_attempt("failure-1", repository="Org/Repo", edits=EDIT) == 1
    restarted = AttemptLedger(path=path, maximum_attempts=5)
    with pytest.raises(AttemptLimitReachedError, match="repeated_remote_remediation"):
        # A different fingerprint and a differently cased repository name do
        # not make the same edit new.
        restarted.next_attempt("failure-2", repository="org/repo", edits=EDIT)
    # The refused reservation consumed no attempt.
    assert restarted.count("failure-2") == 0
    assert restarted.next_attempt("failure-2", repository="org/repo", edits=[1]) == 1


# --- concurrent claim --------------------------------------------------------


def test_racing_threads_produce_exactly_one_winner(tmp_path: Path) -> None:
    contenders = 32
    barrier = threading.Barrier(contenders)
    results: list[bool] = []
    lock = threading.Lock()

    def contend() -> None:
        barrier.wait()
        won = claim(tmp_path, SCOPE, EDIT)
        with lock:
            results.append(won)

    threads = [threading.Thread(target=contend) for _ in range(contenders)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == contenders
    assert results.count(True) == 1


def test_racing_processes_produce_exactly_one_winner(tmp_path: Path) -> None:
    directory = tmp_path / "claims"
    gate = tmp_path / "go"
    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                CLAIM_PROGRAM,
                str(directory),
                SCOPE,
                json.dumps(EDIT),
                str(gate),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(6)
    ]
    gate.touch()
    assert [_result(process) for process in processes].count(True) == 1


# --- which edits are the same claim ------------------------------------------


def test_edit_order_and_duplicates_do_not_make_a_new_claim(tmp_path: Path) -> None:
    first: object = ["a.py", "1" * 64, "2" * 64]
    second: object = ["b.py", "3" * 64, "4" * 64]
    assert claim(tmp_path, SCOPE, [first, second]) is True
    assert claim(tmp_path, SCOPE, [second, first]) is False
    assert claim(tmp_path, SCOPE, [second, first, first]) is False
    # A tuple and a list of the same values are one identity.
    assert claim(tmp_path, SCOPE, [tuple(second), tuple(first)]) is False  # type: ignore[arg-type]
    # A subset is a different edit.
    assert claim(tmp_path, SCOPE, [first]) is True


def test_an_empty_edit_list_is_not_an_identity(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="empty repair identity"):
        claim(tmp_path, SCOPE, [])


def test_a_legitimately_different_edit_is_accepted(tmp_path: Path) -> None:
    assert claim(tmp_path, SCOPE, EDIT) is True
    assert claim(tmp_path, SCOPE, [["src/app.py", "a" * 64, "c" * 64]]) is True
    assert claim(tmp_path, SCOPE, [["src/other.py", "a" * 64, "b" * 64]]) is True


def test_scopes_and_state_directories_are_independent(tmp_path: Path) -> None:
    assert claim(tmp_path / "one", "org/a", EDIT) is True
    assert claim(tmp_path / "one", "org/b", EDIT) is True
    assert claim(tmp_path / "two", "org/a", EDIT) is True
    assert claim(tmp_path / "one", "org/a", EDIT) is False
    # `claim` compares scopes exactly; the call sites casefold before calling.
    assert claim(tmp_path / "one", "Org/A", EDIT) is True


def test_the_identity_is_the_documented_digest(tmp_path: Path) -> None:
    assert claim(tmp_path, SCOPE, EDIT) is True
    expected = digest(["edit-v1", SCOPE, sorted({digest(edit) for edit in EDIT})])
    assert [entry.name for entry in tmp_path.iterdir()] == [expected]


# --- state root --------------------------------------------------------------


def test_state_must_be_absolute_and_outside_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("L9_REPAIR_STATE_DIR", "relative/state")
    with pytest.raises(ValueError, match="outside the worktree"):
        state_root(workspace)
    monkeypatch.setenv("L9_REPAIR_STATE_DIR", str(workspace / ".state"))
    with pytest.raises(ValueError, match="outside the worktree"):
        state_root(workspace)
    monkeypatch.setenv("L9_REPAIR_STATE_DIR", str(tmp_path / "state"))
    assert state_root(workspace) == tmp_path / "state"


# --- the local call site: WorkspaceTransaction -------------------------------

BEFORE = "import os\n\nvalue = 'old'\n\nprint(value)\n"


def _plan(*, before: str, replacement: str, suffix: str = "a") -> RemediationPlan:
    operation = ReplaceTextOperation(
        operation_id="operation_" + suffix * 64,
        path="src/app.py",
        expected_file_sha256=hashlib.sha256(before.encode("utf-8")).hexdigest(),
        expected_text="value = 'old'\n",
        replacement_text=replacement,
        replacement_sha256=hashlib.sha256(replacement.encode("utf-8")).hexdigest(),
        evidence_ids=("evidence_" + "b" * 64,),
        justification="bounded change",
    )
    return RemediationPlan(
        plan_id="remediation_plan_" + suffix * 64,
        classification_id="classification_" + "d" * 64,
        failure_fingerprint="failure_" + "e" * 64,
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


def _workspace(root: Path, content: str = BEFORE) -> Path:
    target = root / "src" / "app.py"
    target.parent.mkdir(parents=True)
    target.write_text(content, encoding="utf-8")
    return target


def _apply_then_roll_back(root: Path, plan: RemediationPlan) -> None:
    transaction = WorkspaceTransaction(workspace_root=root, bounds=RemediationBounds())
    transaction.apply(plan)
    transaction.rollback()


def test_a_rolled_back_edit_cannot_be_applied_again(tmp_path: Path) -> None:
    target = _workspace(tmp_path)
    plan = _plan(before=BEFORE, replacement="value = 'new'\n")
    _apply_then_roll_back(tmp_path, plan)
    assert target.read_text(encoding="utf-8") == BEFORE
    # A new transaction object stands in for a restarted resolver.
    with pytest.raises(PatchPreconditionError, match="repeated_or_empty_remediation"):
        _apply_then_roll_back(tmp_path, plan)
    assert target.read_text(encoding="utf-8") == BEFORE


def test_new_identities_and_unrelated_content_do_not_make_the_edit_new(
    tmp_path: Path,
) -> None:
    target = _workspace(tmp_path)
    _apply_then_roll_back(tmp_path, _plan(before=BEFORE, replacement="value = 'new'\n"))
    # Same hunk, but the file changed elsewhere and every identifier is new.
    churned = "import os\nimport sys\n\nvalue = 'old'\n\nprint(value, sys.argv)\n"
    target.write_text(churned, encoding="utf-8")
    renamed = _plan(before=churned, replacement="value = 'new'\n", suffix="9")
    with pytest.raises(PatchPreconditionError, match="repeated_or_empty_remediation"):
        _apply_then_roll_back(tmp_path, renamed)
    assert target.read_text(encoding="utf-8") == churned


def test_a_no_op_edit_is_refused(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with pytest.raises(PatchPreconditionError, match="repeated_or_empty_remediation"):
        _apply_then_roll_back(
            tmp_path, _plan(before=BEFORE, replacement="value = 'old'\n")
        )


@pytest.mark.parametrize(
    "cosmetic",
    [
        "value = 'new'  \n",  # trailing whitespace
        "value  =  'new'\n",  # inner spacing
        "value = 'new'\r\n",  # line ending
        "value = 'new'\n\n",  # extra blank line
    ],
)
def test_observed_limitation_a_cosmetic_variant_is_a_different_claim(
    tmp_path: Path, cosmetic: str
) -> None:
    """Whitespace is not normalised: the hunk is hashed byte for byte.

    This pins current behaviour. A proposer that re-emits a refused edit with
    different whitespace gets a fresh claim; what bounds it is the attempt
    limit, not this guard.
    """
    target = _workspace(tmp_path)
    _apply_then_roll_back(tmp_path, _plan(before=BEFORE, replacement="value = 'new'\n"))
    transaction = WorkspaceTransaction(
        workspace_root=tmp_path, bounds=RemediationBounds()
    )
    transaction.apply(_plan(before=BEFORE, replacement=cosmetic))
    assert cosmetic.encode("utf-8") in target.read_bytes()


def test_a_legitimately_different_edit_is_applied(tmp_path: Path) -> None:
    target = _workspace(tmp_path)
    _apply_then_roll_back(tmp_path, _plan(before=BEFORE, replacement="value = 'new'\n"))
    transaction = WorkspaceTransaction(
        workspace_root=tmp_path, bounds=RemediationBounds()
    )
    transaction.apply(_plan(before=BEFORE, replacement="value = 'other'\n"))
    assert "value = 'other'\n" in target.read_text(encoding="utf-8")


def test_separate_workspaces_are_independent_by_default(tmp_path: Path) -> None:
    plan = _plan(before=BEFORE, replacement="value = 'new'\n")
    for name in ("one", "two"):
        _workspace(tmp_path / name)
        _apply_then_roll_back(tmp_path / name, plan)
    with pytest.raises(PatchPreconditionError, match="repeated_or_empty_remediation"):
        _apply_then_roll_back(tmp_path / "one", plan)


def test_a_named_repository_is_one_scope_across_workspaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _plan(before=BEFORE, replacement="value = 'new'\n")
    _workspace(tmp_path / "one")
    _workspace(tmp_path / "two")
    monkeypatch.setenv("L9_RESOLVER_REPOSITORY", "Org/Repo")
    _apply_then_roll_back(tmp_path / "one", plan)
    # Two checkouts of one repository share its claims, whatever the casing.
    monkeypatch.setenv("L9_RESOLVER_REPOSITORY", "org/repo")
    with pytest.raises(PatchPreconditionError, match="repeated_or_empty_remediation"):
        _apply_then_roll_back(tmp_path / "two", plan)
    # Another repository is another scope.
    monkeypatch.setenv("L9_RESOLVER_REPOSITORY", "org/other")
    _apply_then_roll_back(tmp_path / "two", replace(plan))

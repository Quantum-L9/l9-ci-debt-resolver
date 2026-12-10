"""RES-VALIDATE witnesses: independent, fail-before/pass-after validation.

Every case runs ``RemediationService`` against a small fixture repository on
disk with the offline JSON gateway, so the commands, the patch and the graph
are real. Known-bad cases must be rejected and leave the tree untouched; the
known-good case must pass with a result identity an independent reader can
re-derive from the transcript alone.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.classification.models import (
    ClassificationSignal,
    ClassificationTrace,
)
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.remediation.errors import ValidationFailedError
from l9_debt_resolver.remediation.models import (
    RemediationPlan,
    ReplaceTextOperation,
)
from l9_debt_resolver.runtime.remediation_service import RemediationService
from l9_debt_resolver.validation.graph import (
    file_import_edges,
    module_name,
)
from l9_debt_resolver.validation.json_gateway import (
    NON_AUTHORITATIVE_LIMITATION,
    JSONSDKValidationGateway,
)
from l9_debt_resolver.validation.models import (
    ValidationStepResult,
    ValidationTranscript,
)
from l9_debt_resolver.validation.service import (
    CONTRACT_DELTA_UNOBSERVED,
    SDK_RESULT_UNAVAILABLE,
    ValidationBaseline,
    ValidationService,
    derive_resolver_validation_receipt_id,
)

CLASSIFICATION_ID = "classification_" + "a" * 64
PLAN_ID = "remediation_plan_" + "1" * 64
SNAPSHOT = "snapshot-1"
TARGET = "src/calc/ops.py"
BROKEN = "def add(a, b):\n    return a - b\n"
FIXED_BODY = "    return a + b\n"
# The original failure: the repository's own test of ``add``.
REPRO = [
    "python3",
    "-c",
    "import sys; sys.path.insert(0, 'src'); "
    + "from calc.ops import add; raise SystemExit(0 if add(2, 3) == 5 else 1)",
]
ALWAYS_PASSES = ["python3", "-c", "raise SystemExit(0)"]


def _trace() -> ClassificationTrace:
    return ClassificationTrace(
        classification_id=CLASSIFICATION_ID,
        failure_fingerprint="failure_" + "b" * 64,
        category="test_failure",
        confidence=0.95,
        evidence_ids=("evidence_" + "c" * 64,),
        matched_signals=(
            ClassificationSignal(
                signal="1 failed",
                category="test_failure",
                weight=0.95,
                source="failed_log",
            ),
        ),
        failed_command="pytest",
        repository_snapshot_id=SNAPSHOT,
        affected_entities=(),
        related_tests=(),
        applicable_contracts=(),
        correlated_finding_ids=(),
        remediation_eligibility="automatic",
        limitations=(),
    )


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "src/calc").mkdir(parents=True)
    (root / "src/calc/__init__.py").write_text("", encoding="utf-8")
    (root / TARGET).write_text(BROKEN, encoding="utf-8")
    return root


def _plan(
    *,
    replacement: str = FIXED_BODY,
    expected_edges: tuple[str, ...] = (),
    expected_boundaries: tuple[str, ...] = (),
    expected_contracts: tuple[str, ...] = (),
) -> RemediationPlan:
    operation = ReplaceTextOperation(
        operation_id="operation_" + "f" * 64,
        path=TARGET,
        expected_file_sha256=hashlib.sha256(BROKEN.encode("utf-8")).hexdigest(),
        expected_text="    return a - b\n",
        replacement_text=replacement,
        replacement_sha256=hashlib.sha256(replacement.encode("utf-8")).hexdigest(),
        evidence_ids=("evidence_" + "c" * 64,),
        justification="add subtracts instead of adding",
    )
    return RemediationPlan(
        plan_id=PLAN_ID,
        classification_id=CLASSIFICATION_ID,
        failure_fingerprint="failure_" + "b" * 64,
        repository_snapshot_id=SNAPSHOT,
        repository_revision="2" * 40,
        remediation_class="bounded_source",
        evidence_ids=("evidence_" + "c" * 64,),
        justification="add subtracts instead of adding",
        operations=(operation,),
        expected_changed_paths=(TARGET,),
        expected_package_boundaries=expected_boundaries,
        expected_contract_ids=expected_contracts,
        expected_dependency_edges=expected_edges,
        validation_plan_id="validation-plan-1",
        approval=None,
    )


def _document(
    *,
    original_failure: list[str] | None = None,
    supplied_result_id: str | None = None,
    full_gate_required: bool = False,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema_version": "l9.sdk-validation-document/v1",
        "validation_plan": {
            "validation_plan_id": "validation-plan-1",
            "repository_snapshot_id": SNAPSHOT,
            "classification_id": CLASSIFICATION_ID,
            "remediation_plan_id": PLAN_ID,
            "full_gate_required": full_gate_required,
            "limitations": [],
            "steps": [
                {
                    "step_id": "original",
                    "kind": "original_failure",
                    "command": original_failure or REPRO,
                },
                {"step_id": "test", "kind": "targeted_test", "command": REPRO},
                {
                    "step_id": "contract",
                    "kind": "affected_contract",
                    "command": ALWAYS_PASSES,
                },
                {"step_id": "graph", "kind": "graph_delta", "command": None},
            ],
        },
    }
    if supplied_result_id is not None:
        document["validation_result_id"] = supplied_result_id
    return document


def _gateway(tmp_path: Path, document: dict[str, Any]) -> JSONSDKValidationGateway:
    path = tmp_path / "sdk-validation.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return JSONSDKValidationGateway(document_path=path)


async def _transcript(
    root: Path,
    gateway: JSONSDKValidationGateway,
    plan: RemediationPlan,
) -> ValidationTranscript:
    """Drive the service directly to read the transcript of a rejection."""
    from l9_debt_resolver.remediation.policy import RemediationBounds
    from l9_debt_resolver.remediation.transaction import WorkspaceTransaction

    service = ValidationService(gateway)
    workspace = str(root.resolve())
    baseline: ValidationBaseline = await service.observe_baseline(
        workspace_root=workspace,
        classification_trace=_trace(),
        remediation_plan=plan,
    )
    transaction = WorkspaceTransaction(workspace_root=root, bounds=RemediationBounds())
    applied = transaction.apply(plan)
    try:
        return await service.validate(
            workspace_root=workspace,
            baseline=baseline,
            remediation_plan=plan,
            transaction=applied,
        )
    finally:
        transaction.rollback()


async def _rejected(
    tmp_path: Path, document: dict[str, Any], plan: RemediationPlan
) -> None:
    root = _repo(tmp_path)
    with pytest.raises(ValidationFailedError):
        await RemediationService(
            validation_gateway=_gateway(tmp_path, document)
        ).execute(
            workspace_root=root,
            classification_trace=_trace(),
            remediation_plan=plan,
        )
    assert (root / TARGET).read_text(encoding="utf-8") == BROKEN


# --- known-good --------------------------------------------------------------


@pytest.mark.asyncio
async def test_real_bounded_repair_passes_with_rederivable_receipt(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    result = await RemediationService(
        validation_gateway=_gateway(tmp_path, _document())
    ).execute(
        workspace_root=root,
        classification_trace=_trace(),
        remediation_plan=_plan(),
    )
    assert result.status == "validated"
    assert (root / TARGET).read_text(encoding="utf-8").endswith(FIXED_BODY)
    transcript = result.validation_transcript
    steps = transcript["steps"]
    # Fail before, pass after: the same command, observed twice.
    pre = steps[0]
    post = next(step for step in steps if step["step_id"] == "original")
    assert pre["step_id"] == "original:pre_patch"
    assert pre["result"] == "failed" and pre["exit_code"] == 1
    assert post["result"] == "passed" and post["exit_code"] == 0
    assert pre["command_sha256"] == post["command_sha256"]
    # validation_result_id is SDK-owned: Resolver never mints it, and with no
    # SDK-issued result it is reported unavailable.
    assert transcript["validation_result_id"] is None
    # The independent verification is exposed under its own, Resolver-owned
    # name, re-derivable from the transcript document.
    record = result.as_dict()
    assert record["resolver_validation_receipt_id"] == (
        derive_resolver_validation_receipt_id(
            validation_plan_id=transcript["validation_plan_id"],
            steps=steps,
            graph_delta=transcript["graph_delta"],
        )
    )
    assert record["resolver_validation_receipt_id"].startswith(
        "resolver_validation_receipt_"
    )
    assert "validation_result_id" not in record
    assert SDK_RESULT_UNAVAILABLE in transcript["limitations"]
    assert transcript["graph_delta"]["changed_dependency_edges"] == []
    assert NON_AUTHORITATIVE_LIMITATION in transcript["limitations"]
    SchemaValidator(schema_root() / "validation-transcript.schema.json").validate(
        transcript
    )


@pytest.mark.asyncio
async def test_declared_import_is_an_observed_edge(tmp_path: Path) -> None:
    replacement = "    import math\n    return int(math.fsum((a, b)))\n"
    root = _repo(tmp_path)
    result = await RemediationService(
        validation_gateway=_gateway(tmp_path, _document())
    ).execute(
        workspace_root=root,
        classification_trace=_trace(),
        remediation_plan=_plan(
            replacement=replacement,
            expected_edges=("+calc.ops->math",),
            expected_boundaries=("math",),
        ),
    )
    delta = result.validation_transcript["graph_delta"]
    assert delta["changed_dependency_edges"] == ["+calc.ops->math"]
    assert delta["changed_package_boundaries"] == ["math"]


@pytest.mark.asyncio
async def test_stale_bytecode_from_pre_patch_run_cannot_mask_the_repair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The pre-patch run writes bytecode of the broken module. The repair keeps
    # the file size; restoring the original mtime makes the cache look valid
    # to Python, exactly as a same-second patch does in CI.
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    from l9_debt_resolver.remediation.policy import RemediationBounds
    from l9_debt_resolver.remediation.transaction import WorkspaceTransaction

    root = _repo(tmp_path)
    plan = _plan()
    service = ValidationService(_gateway(tmp_path, _document()))
    workspace = str(root.resolve())
    baseline = await service.observe_baseline(
        workspace_root=workspace,
        classification_trace=_trace(),
        remediation_plan=plan,
    )
    assert list((root / "src/calc/__pycache__").glob("ops.*.pyc"))
    target = root / TARGET
    before_stat = target.stat()
    transaction = WorkspaceTransaction(workspace_root=root, bounds=RemediationBounds())
    applied = transaction.apply(plan)
    assert target.stat().st_size == before_stat.st_size
    os.utime(target, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
    transcript = await service.validate(
        workspace_root=workspace,
        baseline=baseline,
        remediation_plan=plan,
        transaction=applied,
    )
    assert transcript.result == "passed", transcript.limitations


@pytest.mark.asyncio
async def test_receipt_is_resolver_owned_and_rederivable(tmp_path: Path) -> None:
    transcript = await _transcript(
        _repo(tmp_path), _gateway(tmp_path, _document()), _plan()
    )
    assert transcript.result == "passed"
    assert transcript.validation_result_id is None
    document = transcript.as_dict()
    # Re-derived from the schema-bound transcript document alone, by someone
    # who never saw the service.
    assert transcript.resolver_validation_receipt_id == (
        derive_resolver_validation_receipt_id(
            validation_plan_id=document["validation_plan_id"],
            steps=document["steps"],
            graph_delta=document["graph_delta"],
        )
    )
    assert transcript.resolver_validation_receipt_id is not None
    assert transcript.resolver_validation_receipt_id.startswith(
        "resolver_validation_receipt_"
    )
    assert "resolver_validation_receipt_id" not in document


# --- known-bad ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_asserted_result_id_from_non_sdk_source_fails(tmp_path: Path) -> None:
    await _rejected(
        tmp_path, _document(supplied_result_id="validation-result-1"), _plan()
    )
    root = tmp_path / "again"
    root.mkdir()
    transcript = await _transcript(
        _repo(root),
        _gateway(root, _document(supplied_result_id="validation-result-1")),
        _plan(),
    )
    assert transcript.result == "failed"
    assert transcript.validation_result_id is None
    assert transcript.resolver_validation_receipt_id is None


@pytest.mark.asyncio
async def test_failure_that_does_not_reproduce_before_patch_fails(
    tmp_path: Path,
) -> None:
    await _rejected(tmp_path, _document(original_failure=ALWAYS_PASSES), _plan())


@pytest.mark.asyncio
async def test_copied_expected_deltas_fail(tmp_path: Path) -> None:
    # The plan claims an edge and a boundary the patch never produces. A
    # delta copied from the plan would agree with it; an observed one does not.
    await _rejected(
        tmp_path,
        _document(),
        _plan(
            expected_edges=("+calc.ops->calc.helpers",),
            expected_boundaries=("json",),
        ),
    )


@pytest.mark.asyncio
async def test_unexpected_import_fails(tmp_path: Path) -> None:
    replacement = "    import os\n    return a + b\n"
    root = _repo(tmp_path)
    transcript = await _transcript(
        root, _gateway(tmp_path, _document()), _plan(replacement=replacement)
    )
    assert transcript.result == "failed"
    assert transcript.graph_delta.changed_dependency_edges == ("+calc.ops->os",)
    assert "observed dependency-edge delta differs from the plan" in (
        transcript.limitations
    )
    graph_step = next(s for s in transcript.steps if s.kind == "graph_delta")
    assert graph_step.result == "failed"
    await _rejected(tmp_path / "x", _document(), _plan(replacement=replacement))


@pytest.mark.asyncio
async def test_repair_that_does_not_fix_fails_after_patch(tmp_path: Path) -> None:
    await _rejected(tmp_path, _document(), _plan(replacement="    return a * b\n"))


@pytest.mark.asyncio
async def test_expected_contract_ids_fail_closed(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    transcript = await _transcript(
        root,
        _gateway(tmp_path, _document()),
        _plan(expected_contracts=("contract-1",)),
    )
    assert transcript.result == "unavailable"
    assert transcript.validation_result_id is None
    assert transcript.graph_delta.changed_contract_ids == ()
    assert CONTRACT_DELTA_UNOBSERVED in transcript.limitations


@pytest.mark.asyncio
async def test_missing_full_gate_step_fails(tmp_path: Path) -> None:
    await _rejected(tmp_path, _document(full_gate_required=True), _plan())


@pytest.mark.asyncio
async def test_document_cannot_pass_graph_step(tmp_path: Path) -> None:
    gateway = _gateway(tmp_path, _document())
    plan = await gateway.create_validation_plan(
        repository_snapshot_id=SNAPSHOT,
        classification_trace=_trace(),
        remediation_plan=_plan(),
    )
    graph_step = next(step for step in plan.steps if step.kind == "graph_delta")
    with pytest.raises(ValueError):
        await gateway.execute_validation_step(
            workspace_root=str(tmp_path), step=graph_step
        )


@pytest.mark.asyncio
async def test_unexpected_sibling_submodule_import_fails(tmp_path: Path) -> None:
    # ``from . import x`` where ``calc`` is already imported: the new edge is
    # to the submodule, not to the package.
    root = _repo(tmp_path)
    (root / "src/calc/safe.py").write_text("", encoding="utf-8")
    (root / "src/calc/unexpected.py").write_text("", encoding="utf-8")
    broken = "from . import safe\n" + BROKEN
    (root / TARGET).write_text(broken, encoding="utf-8")
    replacement = "    from . import unexpected\n    return a + b\n"
    base = _plan(replacement=replacement)
    operation = replace(
        base.operations[0],
        expected_file_sha256=hashlib.sha256(broken.encode("utf-8")).hexdigest(),
    )
    plan = replace(base, operations=(operation,))
    transcript = await _transcript(root, _gateway(tmp_path, _document()), plan)
    assert transcript.result == "failed"
    assert transcript.graph_delta.changed_dependency_edges == (
        "+calc.ops->calc.unexpected",
    )


# --- graph analysis ------------------------------------------------------------


def test_module_names_follow_src_layout() -> None:
    assert module_name("src/calc/ops.py") == "calc.ops"
    assert module_name("src/calc/__init__.py") == "calc"
    assert module_name("tools/x.py") == "tools.x"
    assert module_name("README.md") is None


def test_relative_imports_resolve_against_the_package() -> None:
    edges = file_import_edges(
        "src/calc/ops.py",
        "from . import util\nfrom .helpers import h\nimport json as j\n",
    )
    assert edges == frozenset(
        {("calc.ops", "calc"), ("calc.ops", "calc.helpers"), ("calc.ops", "json")}
    )
    package_edges = file_import_edges("src/calc/__init__.py", "from .ops import add\n")
    assert package_edges == frozenset({("calc", "calc.ops")})


def test_step_result_type_is_unchanged() -> None:
    # The transcript schema is fixed (additionalProperties: false); the
    # pre-patch observation is carried as an ordinary step.
    assert set(
        ValidationStepResult(
            step_id="s",
            kind="original_failure",
            command_sha256=None,
            exit_code=1,
            duration_bucket="lt_1s",
            stdout_sha256=None,
            stderr_sha256=None,
            result="failed",
        ).as_dict()
    ) == {
        "step_id",
        "kind",
        "command_sha256",
        "exit_code",
        "duration_bucket",
        "stdout_sha256",
        "stderr_sha256",
        "result",
    }

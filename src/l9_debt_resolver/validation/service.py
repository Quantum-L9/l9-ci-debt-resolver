"""Independent, non-self-confirming repair validation.

The gateway supplies a plan and executes its command steps. Everything that
decides the outcome is observed here:

* every ``original_failure`` step runs before the patch and must fail, then
  runs after the patch and must pass (fail-before/pass-after);
* the graph delta is read from the tree before and after the patch
  (``validation.graph``) and compared with the plan's expectations, never
  copied from them;
* a Resolver-owned ``resolver_validation_receipt_id`` is minted from the
  observed step digests and graph delta, so anyone holding the transcript can
  re-derive it.

``validation_result_id`` stays SDK-owned (ADR-RESOLVER-002): Resolver never
mints it. No SDK-issued result exists on this path, so it is ``None`` and the
transcript says the SDK result is unavailable (route SDK-EVAL-API). A result
identity asserted by a non-SDK source, such as the offline JSON document,
fails validation.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from l9_debt_resolver.classification.models import (
    ClassificationTrace,
)
from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)
from l9_debt_resolver.remediation.models import (
    RemediationPlan,
    TransactionResult,
)

from .graph import (
    GraphAnalysisError,
    ImportGraph,
    dependency_edge_delta,
    observe_import_graph,
    package_boundary_delta,
)
from .models import (
    GraphDelta,
    SDKValidationPlan,
    ValidationStep,
    ValidationStepResult,
    ValidationTranscript,
)
from .protocol import SDKValidationGateway

PRE_PATCH_SUFFIX = ":pre_patch"
CONTRACT_DELTA_UNOBSERVED = (
    "contract-id delta not observed: Resolver has no contract-id analyzer "
    "(route SDK-EVAL-API); a plan expecting contract ids cannot pass"
)


@dataclass(frozen=True)
class ValidationBaseline:
    """What was observed in the workspace before the patch was applied."""

    plan: SDKValidationPlan
    pre_patch_steps: tuple[ValidationStepResult, ...]
    before_graph: ImportGraph | None
    limitations: tuple[str, ...]


SDK_RESULT_UNAVAILABLE = (
    "SDK validation result unavailable: validation_result_id is SDK-owned "
    "and no SDK-issued result exists (route SDK-EVAL-API); this transcript "
    "carries a Resolver-owned verification receipt only"
)


def derive_resolver_validation_receipt_id(
    *,
    validation_plan_id: str,
    steps: list[dict[str, Any]],
    graph_delta: dict[str, Any],
) -> str:
    """Mint the Resolver-owned verification receipt from observed material.

    The inputs are exactly the ``validation_plan_id``, ``steps`` and
    ``graph_delta`` of a transcript's ``as_dict()``, so an independent reader
    re-derives the receipt from the transcript alone. It is never an SDK
    validation result identity.
    """
    return namespaced_identity(
        "resolver_validation_receipt_",
        {
            "validation_plan_id": validation_plan_id,
            "steps": steps,
            "graph_delta": graph_delta,
        },
    )


def _plan_paths(remediation_plan: RemediationPlan) -> tuple[str, ...]:
    return tuple(
        sorted(
            {operation.path for operation in remediation_plan.operations}
            | set(remediation_plan.expected_changed_paths)
        )
    )


def _reproduced(result: ValidationStepResult) -> bool:
    # A timeout has no exit code: that is not an observed failure.
    return result.exit_code is not None and result.exit_code != 0


class ValidationService:
    def __init__(
        self,
        gateway: SDKValidationGateway,
    ) -> None:
        self._gateway = gateway

    async def observe_baseline(
        self,
        *,
        workspace_root: str,
        classification_trace: ClassificationTrace,
        remediation_plan: RemediationPlan,
    ) -> ValidationBaseline:
        """Run before the patch: reproduce the failure and read the graph."""
        sdk_plan = await self._gateway.create_validation_plan(
            repository_snapshot_id=(remediation_plan.repository_snapshot_id),
            classification_trace=classification_trace,
            remediation_plan=remediation_plan,
        )
        pre_patch: list[ValidationStepResult] = []
        for step in sdk_plan.steps:
            if step.kind != "original_failure":
                continue
            observed = await self._gateway.execute_validation_step(
                workspace_root=workspace_root,
                step=step,
            )
            pre_patch.append(replace(observed, step_id=step.step_id + PRE_PATCH_SUFFIX))
        limitations: list[str] = []
        before_graph: ImportGraph | None
        try:
            before_graph = observe_import_graph(
                Path(workspace_root), _plan_paths(remediation_plan)
            )
        except GraphAnalysisError as error:
            before_graph = None
            limitations.append(f"graph before patch not observed: {error}")
        return ValidationBaseline(
            plan=sdk_plan,
            pre_patch_steps=tuple(pre_patch),
            before_graph=before_graph,
            limitations=tuple(limitations),
        )

    async def validate(
        self,
        *,
        workspace_root: str,
        baseline: ValidationBaseline,
        remediation_plan: RemediationPlan,
        transaction: TransactionResult,
    ) -> ValidationTranscript:
        """Run after the patch and judge the outcome from observations."""
        sdk_plan = baseline.plan
        limitations: set[str] = {*sdk_plan.limitations, *baseline.limitations}
        failures: list[str] = []
        incomplete: list[str] = []
        unavailable: list[str] = []

        if sdk_plan.supplied_result_id is not None:
            failures.append(
                "validation source asserted a result identity; "
                "validation_result_id is SDK-owned and a non-SDK source "
                "cannot issue one"
            )
        if not baseline.pre_patch_steps:
            failures.append("validation plan has no original_failure step")
        if sdk_plan.full_gate_required and not any(
            step.kind == "full_gate" for step in sdk_plan.steps
        ):
            failures.append(
                "validation plan requires a full gate but has no full_gate step"
            )
        for pre in baseline.pre_patch_steps:
            if pre.result == "incomplete":
                incomplete.append(f"original failure {pre.step_id} has no command")
            elif not _reproduced(pre):
                failures.append(
                    f"original failure did not reproduce before the patch: "
                    f"{pre.step_id}"
                )

        graph_delta, graph_problems = _observe_graph_delta(
            workspace_root=workspace_root,
            baseline=baseline,
            remediation_plan=remediation_plan,
            transaction=transaction,
        )
        if remediation_plan.expected_contract_ids:
            # Fail closed: an expectation Resolver cannot observe is unknown,
            # not satisfied.
            unavailable.append(CONTRACT_DELTA_UNOBSERVED)

        # The pre-patch run may have cached bytecode of the unpatched modules.
        # A repair that keeps a file's size within the same mtime second
        # leaves that cache valid by Python's own check, so the post-patch run
        # would execute the old code. Drop the cache of every changed module.
        _invalidate_bytecode(Path(workspace_root), transaction.changed_paths)
        post_patch: list[ValidationStepResult] = []
        if not failures and not incomplete and not unavailable:
            for step in sdk_plan.steps:
                if step.kind == "graph_delta":
                    step_result = _graph_step_result(step, graph_problems)
                else:
                    step_result = await self._gateway.execute_validation_step(
                        workspace_root=workspace_root,
                        step=step,
                    )
                post_patch.append(step_result)
                if step_result.result == "incomplete":
                    incomplete.append(f"step {step.step_id} has no command")
                    break
                if step_result.result != "passed":
                    failures.append(f"step {step.step_id} did not pass after the patch")
                    break
        failures.extend(graph_problems)

        if failures:
            result = "failed"
        elif unavailable:
            result = "unavailable"
        elif incomplete:
            result = "incomplete"
        else:
            result = "passed"
        limitations.update(failures)
        limitations.update(unavailable)
        limitations.update(incomplete)

        steps = (*baseline.pre_patch_steps, *post_patch)
        step_dicts = [step.as_dict() for step in steps]
        # SDK-owned; no SDK-issued result exists on this path.
        validation_result_id: str | None = None
        limitations.add(SDK_RESULT_UNAVAILABLE)
        receipt_id = (
            derive_resolver_validation_receipt_id(
                validation_plan_id=sdk_plan.validation_plan_id,
                steps=step_dicts,
                graph_delta=graph_delta.as_dict(),
            )
            if result == "passed"
            else None
        )
        transcript_material = {
            "validation_plan_id": sdk_plan.validation_plan_id,
            "validation_result_id": validation_result_id,
            "steps": step_dicts,
            "graph_delta": graph_delta.as_dict(),
            "result": result,
        }
        return ValidationTranscript(
            transcript_id=namespaced_identity(
                "validation_transcript_",
                transcript_material,
            ),
            validation_plan_id=sdk_plan.validation_plan_id,
            validation_result_id=validation_result_id,
            resolver_validation_receipt_id=receipt_id,
            steps=steps,
            graph_delta=graph_delta,
            result=result,
            limitations=tuple(sorted(limitations)),
        )


def _observe_graph_delta(
    *,
    workspace_root: str,
    baseline: ValidationBaseline,
    remediation_plan: RemediationPlan,
    transaction: TransactionResult,
) -> tuple[GraphDelta, list[str]]:
    problems: list[str] = []
    changed_paths = tuple(sorted(transaction.changed_paths))
    unexpected = tuple(
        sorted(set(changed_paths) - set(remediation_plan.expected_changed_paths))
    )
    if unexpected:
        problems.append("graph delta contains unexpected changed paths")
    edges: tuple[str, ...] = ()
    boundaries: tuple[str, ...] = ()
    before_graph = baseline.before_graph
    after_graph: ImportGraph | None = None
    if before_graph is None:
        problems.append("graph delta unknown: tree before patch not observed")
    else:
        try:
            after_graph = observe_import_graph(
                Path(workspace_root),
                before_graph.paths + changed_paths,
            )
        except GraphAnalysisError as error:
            problems.append(f"graph after patch not observed: {error}")
    if before_graph is not None and after_graph is not None:
        edges = dependency_edge_delta(before_graph, after_graph)
        boundaries = package_boundary_delta(before_graph, after_graph)
        if set(edges) != set(remediation_plan.expected_dependency_edges):
            problems.append("observed dependency-edge delta differs from the plan")
        if set(boundaries) != set(remediation_plan.expected_package_boundaries):
            problems.append("observed package-boundary delta differs from the plan")
    return (
        GraphDelta(
            before_snapshot_id=remediation_plan.repository_snapshot_id,
            after_worktree_digest=transaction.worktree_digest,
            changed_paths=changed_paths,
            changed_package_boundaries=boundaries,
            changed_contract_ids=(),
            changed_dependency_edges=edges,
            unexpected_changed_paths=unexpected,
        ),
        problems,
    )


def _invalidate_bytecode(root: Path, changed_paths: tuple[str, ...]) -> None:
    """Remove cached bytecode of changed Python modules under ``root``."""
    resolved_root = root.resolve()
    for path in changed_paths:
        source = (resolved_root / path).resolve()
        if source.suffix != ".py":
            continue
        try:
            source.relative_to(resolved_root)
        except ValueError:
            continue
        cache = source.parent / "__pycache__"
        if not cache.is_dir():
            continue
        for compiled in cache.glob(f"{source.stem}.*.pyc"):
            compiled.unlink(missing_ok=True)


def _graph_step_result(
    step: ValidationStep, graph_problems: list[str]
) -> ValidationStepResult:
    return ValidationStepResult(
        step_id=step.step_id,
        kind=step.kind,
        command_sha256=None,
        exit_code=None,
        duration_bucket="unknown",
        stdout_sha256=None,
        stderr_sha256=None,
        result="failed" if graph_problems else "passed",
    )

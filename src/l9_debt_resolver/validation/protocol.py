from __future__ import annotations

from typing import Protocol

from l9_debt_resolver.classification.models import (
    ClassificationTrace,
)
from l9_debt_resolver.remediation.models import (
    RemediationPlan,
)

from .models import (
    SDKValidationPlan,
    ValidationStepResult,
)


class SDKValidationGateway(Protocol):
    """Source of the validation plan and executor of its command steps.

    The gateway does not judge the outcome. Resolver's ``ValidationService``
    runs the original failure before and after the patch, observes the graph
    delta from the tree and mints the result identity from what it observed,
    so a gateway cannot confirm its own plan.
    """

    async def create_validation_plan(
        self,
        *,
        repository_snapshot_id: str,
        classification_trace: ClassificationTrace,
        remediation_plan: RemediationPlan,
    ) -> SDKValidationPlan:
        """Create an SDK-owned validation plan."""

    async def execute_validation_step(
        self,
        *,
        workspace_root: str,
        step: object,
    ) -> ValidationStepResult:
        """Execute one SDK-authorized command step."""

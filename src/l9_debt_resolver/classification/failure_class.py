"""Map resolver classification categories into the constellation failure vocabulary.

l9-observability-core owns ``FailureClass`` (its ADR-0001). This module declares the
resolver's total, single-valued mapping from the ``l9.ci-failure-classification/v1``
``category`` enum into it, as an ``l9.observability.failure-class-mapping.v1``
document. A declaration only: the resolver's own ``category`` stays authoritative for
every resolver artifact, and nothing here classifies, routes or decides.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

FAILURE_CLASS_MAPPING_SCHEMA = "l9.observability.failure-class-mapping.v1"
SOURCE_TAXONOMY = "l9.ci-failure-classification.category"

CATEGORY_FAILURE_CLASS_MAPPING: Mapping[str, tuple[str, str]] = {
    "configuration": (
        "validation",
        "the repository or CI configuration was rejected",
    ),
    "dependency": ("dependency", "a dependency could not be resolved or installed"),
    "compilation": ("validation", "the subject source did not compile"),
    "test_failure": ("validation", "a test of the subject failed"),
    "lint_failure": ("validation", "a lint check of the subject failed"),
    "type_failure": ("validation", "a type check of the subject failed"),
    "generated_file_drift": (
        "data",
        "a generated artifact disagrees with its source",
    ),
    "security_failure": ("policy", "a security policy check failed"),
    "infrastructure": (
        "resource",
        "the runner or platform failed, not the subject",
    ),
    "code_scanning_ratchet": (
        "policy",
        "a code-scanning ratchet refused new alerts",
    ),
    "unsupported": ("unknown", "the resolver could not classify the failure"),
}


def failure_class_mapping_declaration() -> dict[str, Any]:
    """Return the resolver's l9.observability.failure-class-mapping.v1 declaration."""
    return {
        "schema": FAILURE_CLASS_MAPPING_SCHEMA,
        "producer": "Quantum-L9/l9-ci-debt-resolver",
        "source_taxonomy": SOURCE_TAXONOMY,
        "mappings": [
            {
                "source_value": category,
                "failure_class": target,
                "rationale": rationale,
            }
            for category, (target, rationale) in sorted(
                CATEGORY_FAILURE_CLASS_MAPPING.items()
            )
        ],
    }

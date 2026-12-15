"""Failure-owner attribution from authoritative producer records."""

from .core_receipt import (
    CORE_REPOSITORY,
    CORE_TOOL_DEFECT,
    OwnerAttribution,
    attribute_core_receipt,
)

__all__ = [
    "CORE_REPOSITORY",
    "CORE_TOOL_DEFECT",
    "OwnerAttribution",
    "attribute_core_receipt",
]

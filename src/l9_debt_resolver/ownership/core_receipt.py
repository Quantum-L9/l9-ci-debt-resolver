"""Attribute a Core tool defect from Core's own Analyze receipt.

Adapter: reads one ``l9.core-analyze-receipt/v4`` (Quantum-L9/l9-ci-core
``docs/analyze-receipt.md``; Core owns the contract, this module only reads the
fields it needs and never extends it).

Rule ``core_receipt_authoritative_omission``: when Core's scope tool
*authoritatively* selected a scoped test set and Core's own runner then failed
to collect at least one selected test (completeness ``omitted``, omission gate
``fails``), the failure is a Core tool defect owned by ``Quantum-L9/l9-ci-core``
at the receipt's ``core_sha``. Under an authoritative selection the selected
set is Core's decision, so a selected test Core did not collect is Core's
selection and collection disagreeing with each other (CI-CONVERGENCE W1:
Cursor-Governance run 49619495557, fixed by l9-ci-core #621).

The owner revision comes only from the receipt's ``core_sha``. Nothing is
inferred from a job log, a workflow pin or a run's ``head_sha``. Any other
receipt (unscoped, non-authoritative, empty selection, complete collection,
or an omission gate that did not fail) is not attributed: the adapter returns
``None`` and the failure keeps whatever owner the rest of the pipeline gives
it. A receipt that is not v4, or lacks a field the rule reads, raises
``ValueError`` (fail closed).

This record does not classify the failure. Root-cause classification still
needs current SDK knowledge for the subject revision (ADR-RESOLVER-009,
ADR-RESOLVER-011) and is not performed here.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from l9_debt_resolver.contracts.canonical import namespaced_identity

RECEIPT_SCHEMA = "l9.core-analyze-receipt/v4"
CORE_REPOSITORY = "Quantum-L9/l9-ci-core"
CORE_TOOL_DEFECT = "core_tool_defect"
RULE = "core_receipt_authoritative_omission"
MAX_MISSING_SAMPLE = 50

#: Stated on every attribution: what the receipt cannot show.
AMBIGUITY_LIMITATION = (
    "the receipt records that selected tests were not collected but not why; "
    "a consumer-side import or collection error in a selected test file would "
    "present the same receipt facts"
)

_SHA = re.compile(r"^[0-9a-f]{40}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class OwnerAttribution:
    attribution_id: str
    owner_repository: str
    owner_revision: str
    subject_repository: str
    subject_revision: str
    receipt_sha256: str
    run_id: str
    run_attempt: int
    missing_count: int
    missing_sample: tuple[str, ...]
    limitations: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "l9.owner-attribution/v1",
            "attribution_id": self.attribution_id,
            "rule": RULE,
            "category": CORE_TOOL_DEFECT,
            "owner": {
                "repository": self.owner_repository,
                "revision": self.owner_revision,
            },
            "subject": {
                "repository": self.subject_repository,
                "revision": self.subject_revision,
            },
            "source": {
                "schema": RECEIPT_SCHEMA,
                "sha256": self.receipt_sha256,
                "run_id": self.run_id,
                "run_attempt": self.run_attempt,
            },
            "missing_count": self.missing_count,
            "missing_sample": list(self.missing_sample),
            "limitations": list(self.limitations),
        }


def attribute_core_receipt(receipt_bytes: bytes) -> OwnerAttribution | None:
    """Return the Core-owner attribution the receipt supports, or ``None``."""
    receipt = json.loads(receipt_bytes)
    if not isinstance(receipt, Mapping):
        raise ValueError("Core Analyze receipt must be a JSON object")
    if receipt.get("schema") != RECEIPT_SCHEMA:
        raise ValueError(
            f"unsupported receipt schema {receipt.get('schema')!r}; "
            f"this adapter reads {RECEIPT_SCHEMA} only"
        )
    suite = _mapping(receipt, "selected_suite")
    completeness = _mapping(receipt, "completeness")
    verdict = _mapping(receipt, "verdict")

    if not (
        suite.get("selection") == "authoritative"
        and suite.get("action") == "scoped"
        and completeness.get("status") == "omitted"
        and completeness.get("complete") is False
        and verdict.get("omission_gate") == "fails"
    ):
        return None
    missing = completeness.get("missing")
    if not isinstance(missing, int) or isinstance(missing, bool) or missing < 1:
        return None

    core_sha = _sha(receipt, "core_sha")
    tested = _sha(receipt, "tested_revision")
    repository = receipt.get("repository")
    if not isinstance(repository, str) or not _REPOSITORY.fullmatch(repository):
        raise ValueError("receipt repository must be OWNER/NAME")
    run_id = receipt.get("run_id")
    attempt = receipt.get("run_attempt")
    if not isinstance(run_id, int) or isinstance(run_id, bool) or run_id < 1:
        raise ValueError("receipt run_id must be a positive integer")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("receipt run_attempt must be a positive integer")
    sample_value = completeness.get("missing_sample") or []
    if not isinstance(sample_value, list) or not all(
        isinstance(item, str) and item for item in sample_value
    ):
        raise ValueError("receipt completeness.missing_sample must be strings")
    sample = tuple(sample_value[:MAX_MISSING_SAMPLE])

    receipt_sha256 = hashlib.sha256(receipt_bytes).hexdigest()
    identity = {
        "rule": RULE,
        "owner": [CORE_REPOSITORY, core_sha],
        "subject": [repository, tested],
        "receipt_sha256": receipt_sha256,
    }
    return OwnerAttribution(
        attribution_id=namespaced_identity("attribution_", identity),
        owner_repository=CORE_REPOSITORY,
        owner_revision=core_sha,
        subject_repository=repository,
        subject_revision=tested,
        receipt_sha256=receipt_sha256,
        run_id=str(run_id),
        run_attempt=attempt,
        missing_count=missing,
        missing_sample=sample,
        limitations=(AMBIGUITY_LIMITATION,),
    )


def _mapping(receipt: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = receipt.get(key)
    if not isinstance(value, Mapping):
        raise ValueError(f"receipt {key} must be an object")
    return value


def _sha(receipt: Mapping[str, Any], key: str) -> str:
    value = receipt.get(key)
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError(f"receipt {key} must be a 40-character lowercase SHA")
    return value

"""Core-owner attribution from Core's Analyze receipt (CI-CONVERGENCE CI-B05).

The fixtures are genuine receipts, byte-identical to their Actions artifacts
(``tests/fixtures/core_analyze_receipt/PROVENANCE.json``). Negative cases built
by mutating a genuine receipt in memory are labeled "derived".
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.contracts.schema import SchemaValidator
from l9_debt_resolver.ownership import (
    CORE_REPOSITORY,
    CORE_TOOL_DEFECT,
    attribute_core_receipt,
)
from l9_debt_resolver.ownership.core_receipt import AMBIGUITY_LIMITATION

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "core_analyze_receipt"
SCHEMA = ROOT / "schemas" / "resolver" / "owner-attribution.schema.json"
OMITTED = FIXTURES / "omitted.cursor-governance-49619495557-1.json"
UNSCOPED = FIXTURES / "unscoped.cursor-governance-49634596707-1.json"
EMPTY = FIXTURES / "empty.cursor-governance-49626344945-1.json"
MISSING_TEST = (
    "environment/program-execution/peer_execution/autonomy/tests/"
    "test_cli.py::CliTests::test_init_and_plan"
)


def _load(path: Path) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(path.read_bytes())
    return value


def _derived(receipt: dict[str, Any]) -> bytes:
    return json.dumps(receipt).encode("utf-8")


def test_fixtures_are_the_recorded_genuine_bytes() -> None:
    provenance = json.loads((FIXTURES / "PROVENANCE.json").read_text("utf-8"))
    assert len(provenance["fixtures"]) == 3
    for item in provenance["fixtures"]:
        data = (FIXTURES / item["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item["sha256"]
        receipt = json.loads(data)
        assert receipt["run_id"] == item["run_id"]
        assert receipt["core_sha"] == item["core_sha"]
        assert receipt["tested_revision"] == item["tested_revision"]


def test_the_w1_red_receipt_is_attributed_to_core_at_its_core_sha() -> None:
    raw = OMITTED.read_bytes()
    attribution = attribute_core_receipt(raw)
    assert attribution is not None
    document = attribution.as_dict()
    SchemaValidator(SCHEMA).validate(document)
    assert document["category"] == CORE_TOOL_DEFECT
    assert document["rule"] == "core_receipt_authoritative_omission"
    assert document["owner"] == {
        "repository": CORE_REPOSITORY,
        "revision": "26eefb366afb5391f254a967f65c99c68ade215f",
    }
    # The subject is the revision Core tested (the merge commit), not the
    # run's head_sha (8ac05793) that the log-based acquisition binds.
    assert document["subject"] == {
        "repository": "Quantum-L9/Cursor-Governance",
        "revision": "36bce1ab200442ce9302a196e6e05eed3bf94a61",
    }
    assert document["source"] == {
        "schema": "l9.core-analyze-receipt/v4",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "run_id": "49619495557",
        "run_attempt": 1,
    }
    assert document["missing_count"] == 1
    assert document["missing_sample"] == [MISSING_TEST]
    assert document["limitations"] == [AMBIGUITY_LIMITATION]


def test_attribution_is_deterministic() -> None:
    raw = OMITTED.read_bytes()
    first = attribute_core_receipt(raw)
    second = attribute_core_receipt(raw)
    assert first is not None and second is not None
    assert first.as_dict() == second.as_dict()
    assert first.attribution_id.startswith("attribution_")


def test_an_unscoped_incomplete_receipt_is_not_attributed_to_core() -> None:
    # Genuine: a full, unscoped run whose collection is incomplete.
    receipt = _load(UNSCOPED)
    assert receipt["selected_suite"]["action"] == "full"
    assert receipt["completeness"]["complete"] is False
    assert attribute_core_receipt(UNSCOPED.read_bytes()) is None


def test_an_authoritative_empty_selection_is_not_attributed_to_core() -> None:
    # Genuine: Core #588's pass with nothing run.
    assert attribute_core_receipt(EMPTY.read_bytes()) is None


def test_a_non_authoritative_omission_is_not_attributed_to_core() -> None:
    # Derived from OMITTED: the same omission without an authoritative selection.
    receipt = _load(OMITTED)
    receipt["selected_suite"]["selection"] = None
    assert attribute_core_receipt(_derived(receipt)) is None


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("selected_suite", "action"), "full"),
        (("completeness", "status"), "complete_scoped"),
        (("completeness", "complete"), True),
        (("completeness", "missing"), 0),
        (("verdict", "omission_gate"), None),
        (("verdict", "omission_gate"), "passes"),
    ],
    ids=[
        "unscoped-action",
        "collection-complete",
        "complete-flag",
        "nothing-missing",
        "no-omission-gate",
        "omission-gate-passed",
    ],
)
def test_any_other_fact_disagreeing_is_not_attributed(
    path: tuple[str, str], value: object
) -> None:
    # Derived from OMITTED: one rule fact changed at a time.
    receipt = _load(OMITTED)
    receipt[path[0]][path[1]] = value
    assert attribute_core_receipt(_derived(receipt)) is None


def test_the_owner_revision_comes_only_from_core_sha() -> None:
    # Derived from OMITTED: no core_sha means no owner, never a guess from the
    # workflow pin or the job log.
    receipt = _load(OMITTED)
    receipt["core_sha"] = None
    with pytest.raises(ValueError, match="core_sha"):
        attribute_core_receipt(_derived(receipt))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(schema="l9.core-analyze-receipt/v3"),
        lambda r: r.pop("selected_suite"),
        lambda r: r.update(tested_revision="not-a-sha"),
        lambda r: r.update(repository="no-owner"),
        lambda r: r.update(run_attempt=0),
    ],
    ids=["schema", "no-selected-suite", "bad-revision", "bad-repository", "attempt-0"],
)
def test_a_malformed_receipt_fails_closed(mutate: Any) -> None:
    receipt = _load(OMITTED)
    mutate(receipt)
    with pytest.raises(ValueError):
        attribute_core_receipt(_derived(receipt))

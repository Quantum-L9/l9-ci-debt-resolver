"""Classification categories map totally into l9-observability-core's FailureClass.

The declaration is validated against the owner's schemas, copied byte-identically into
``tests/fixtures/observability`` and pinned by SHA-256 in PROVENANCE.json. Coverage is
proven against the resolver's own published ``category`` enum.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from l9_debt_resolver.classification.failure_class import (
    CATEGORY_FAILURE_CLASS_MAPPING,
    failure_class_mapping_declaration,
)

ROOT = Path(__file__).resolve().parents[2]
OBSERVABILITY = ROOT / "tests" / "fixtures" / "observability"
CLASSIFICATION = ROOT / "schemas" / "resolver" / "ci-failure-classification.schema.json"


def _load(path: Path) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return value


def test_owner_schemas_are_the_recorded_bytes() -> None:
    provenance = _load(OBSERVABILITY / "PROVENANCE.json")
    for item in provenance["schemas"]:
        data = (OBSERVABILITY / item["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item["sha256"]


def test_declaration_validates_against_the_owner_schema() -> None:
    definitions = _load(OBSERVABILITY / "definitions.schema.json")
    registry = Registry().with_resource(
        definitions["$id"], Resource.from_contents(definitions)
    )
    validator = Draft202012Validator(
        _load(OBSERVABILITY / "failure-class-mapping.schema.json"), registry=registry
    )
    validator.validate(failure_class_mapping_declaration())


def test_every_published_category_is_mapped_exactly_once() -> None:
    published = _load(CLASSIFICATION)["properties"]["category"]["enum"]
    declared = [
        entry["source_value"]
        for entry in failure_class_mapping_declaration()["mappings"]
    ]
    assert sorted(declared) == sorted(published)
    assert len(declared) == len(set(declared))


def test_targets_are_owner_failure_classes() -> None:
    owner = set(
        _load(OBSERVABILITY / "definitions.schema.json")["$defs"]["FailureClass"][
            "enum"
        ]
    )
    assert {target for target, _ in CATEGORY_FAILURE_CLASS_MAPPING.values()} <= owner


def test_shared_strings_keep_their_meaning() -> None:
    assert CATEGORY_FAILURE_CLASS_MAPPING["dependency"][0] == "dependency"
    assert CATEGORY_FAILURE_CLASS_MAPPING["unsupported"][0] == "unknown"

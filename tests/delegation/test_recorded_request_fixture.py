"""The recorded pr-repair request a delegate witness consumes (ADR-RESOLVER-030)."""

from __future__ import annotations

import json
from pathlib import Path

from l9_debt_resolver.contracts.schema import SchemaValidator
from l9_debt_resolver.delegation.privacy import validate_request

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "delegation" / "pr-repair-request.recorded.json"
SCHEMA = ROOT / "schemas" / "resolver" / "pr-repair-request.schema.json"


def test_recorded_request_is_schema_and_privacy_valid() -> None:
    document = json.loads(FIXTURE.read_text("utf-8"))
    SchemaValidator(SCHEMA).validate(document)
    validate_request(document)


def test_recorded_request_grants_no_remote_authority() -> None:
    constraints = json.loads(FIXTURE.read_text("utf-8"))["constraints"]
    assert constraints["remote_authority_granted"] is False
    assert constraints["protected_paths_enforced"] is True
    assert constraints["validation_required"] is True

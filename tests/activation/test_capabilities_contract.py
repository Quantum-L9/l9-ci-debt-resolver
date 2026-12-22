"""The capability document conforms to its own contract (REPAIR-LOOP finding F-3)."""

from __future__ import annotations

import pytest

from l9_debt_resolver.contracts.errors import SchemaValidationError
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.runtime.capabilities import resolver_capabilities

SCHEMA = schema_root() / "resolver-capabilities-v2.schema.json"


def test_emitted_document_conforms_to_v2() -> None:
    SchemaValidator(SCHEMA).validate(resolver_capabilities())


def test_supported_status_needs_the_grant() -> None:
    document = resolver_capabilities()
    document["delegation_status"]["status"] = "supported"
    with pytest.raises(SchemaValidationError):
        SchemaValidator(SCHEMA).validate(document)
    document["capabilities"]["PR_Repair_delegation"] = True
    SchemaValidator(SCHEMA).validate(document)


def test_the_grant_needs_supported_status() -> None:
    document = resolver_capabilities()
    document["capabilities"]["PR_Repair_delegation"] = True
    with pytest.raises(SchemaValidationError):
        SchemaValidator(SCHEMA).validate(document)


def test_a_missing_delegation_status_is_refused() -> None:
    document = resolver_capabilities()
    del document["delegation_status"]
    with pytest.raises(SchemaValidationError):
        SchemaValidator(SCHEMA).validate(document)

"""ADR-RESOLVER-031: the incident observation contract and its identity scheme.

Built from real resolver components (correlation runtime, document SDK
provider, PR Repair request builder) over synthetic local evidence. No
network, no keys outside this file.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

import pytest

from l9_debt_resolver.acquisition.models import FailedJob
from l9_debt_resolver.contracts.errors import SchemaValidationError
from l9_debt_resolver.contracts.models import CIRunEvidence
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.correlation.errors import IncompleteEvidenceError
from l9_debt_resolver.correlation.models import EvidenceBundle
from l9_debt_resolver.delegation.builder import build_pr_repair_request
from l9_debt_resolver.delegation.incident import (
    OBSERVATION_CONTRACT,
    OBSERVATION_SCHEMA,
    observe,
)
from l9_debt_resolver.runtime.correlation_service import ResolverCorrelationRuntime
from l9_debt_resolver.sdk.document_adapter import DocumentSDKKnowledgeProvider

OBSERVATION_KEY = b"x" * 32
REPOSITORY_KEY = b"y" * 32
SIGNATURE = "AssertionError: legacy default rejected"


def _case(
    letter: str = "a",
) -> tuple[EvidenceBundle, DocumentSDKKnowledgeProvider, dict[str, Any]]:
    repository = "org/" + letter
    log = f'File "src/mod.py", line 3\n{SIGNATURE}\n1 failed\n{letter}'
    evidence = CIRunEvidence(
        "e-" + letter,
        "github",
        "12",
        "34",
        "unit",
        "make verify",
        "failure",
        sha256(log.encode()).hexdigest(),
        len(log),
        "complete",
        "RUNTIME_LOG",
        {},
        datetime.now(UTC).isoformat(),
        (),
    )
    job = FailedJob(
        "github", "12", "34", "unit", "completed", "failure", None, None, None, (), ()
    )
    local = EvidenceBundle(repository, letter * 40, evidence, log, job)
    sdk = DocumentSDKKnowledgeProvider(
        {
            "schema_version": "l9.sdk-knowledge-document/v1",
            "snapshot": {
                "snapshot_id": "snap-" + letter,
                "repository": repository,
                "revision": local.revision,
                "capability_profile": ["python"],
            },
            "entities": [
                {
                    "entity_id": "x",
                    "kind": "function",
                    "path": "src/mod.py",
                    "start_line": 1,
                    "end_line": 20,
                }
            ],
            "tests": [],
            "contracts": [
                {"contract_id": "shared-v2", "kind": "api", "subject_entity_ids": ["x"]}
            ],
            "findings": [],
        }
    )
    result = asyncio.run(ResolverCorrelationRuntime(SDK=sdk).execute(local))
    request, _ = build_pr_repair_request(
        repository=repository,
        repository_pseudonym_key=REPOSITORY_KEY,
        path_token_key=b"z" * 32,
        allowed_paths=("src/mod.py",),
        classification_trace=result.classification,
        correlation=result.correlation,
        normalized_error_signatures=(SIGNATURE,),
    )
    return local, sdk, request.as_dict()


def _observe(
    local: EvidenceBundle,
    sdk: DocumentSDKKnowledgeProvider,
    request: dict[str, Any],
    *,
    observation_key: bytes = OBSERVATION_KEY,
    repository_key: bytes = REPOSITORY_KEY,
) -> dict[str, str]:
    return asyncio.run(
        observe(
            local,
            sdk,
            request,
            repository_key=repository_key,
            observation_key=observation_key,
        )
    )


def test_an_observation_satisfies_the_owned_contract() -> None:
    row = _observe(*_case())
    SchemaValidator(schema_root() / OBSERVATION_SCHEMA).validate(row)
    assert row["schema_version"] == OBSERVATION_CONTRACT
    assert set(row) == {
        "schema_version",
        "repo",
        "expires",
        "snapshot",
        "request",
        "evidence",
        "symptom",
        "mac",
    }


def test_the_mac_is_the_documented_identity_scheme() -> None:
    row = _observe(*_case())
    body = {key: value for key, value in row.items() if key != "mac"}
    data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    expected = hmac.new(
        OBSERVATION_KEY, b"observation-v1\0" + data, hashlib.sha256
    ).hexdigest()
    assert row["mac"] == expected


def test_no_raw_evidence_leaves_the_resolver() -> None:
    local, sdk, request = _case()
    text = json.dumps(_observe(local, sdk, request))
    for raw in (
        SIGNATURE,
        local.repository,
        "src/mod.py",
        "make verify",
        local.redacted_log,
    ):
        assert raw not in text


def test_distinct_repositories_share_a_symptom_but_not_an_identity() -> None:
    first, second = _observe(*_case("a")), _observe(*_case("b"))
    assert first["symptom"] == second["symptom"]
    assert first["repo"] != second["repo"]
    assert first["request"] != second["request"]


@pytest.mark.parametrize(
    ("observation_key", "repository_key"),
    [(b"short", REPOSITORY_KEY), (REPOSITORY_KEY, REPOSITORY_KEY)],
)
def test_the_observation_key_must_be_long_and_separate(
    observation_key: bytes, repository_key: bytes
) -> None:
    with pytest.raises(ValueError, match="separate observation key"):
        _observe(
            *_case(), observation_key=observation_key, repository_key=repository_key
        )


def test_an_expired_request_is_refused() -> None:
    local, sdk, request = _case()
    request = {**request, "expires_at": request["created_at"]}
    with pytest.raises(ValueError):
        _observe(local, sdk, request)


def test_a_truncated_log_is_refused() -> None:
    local, sdk, request = _case()
    truncated = replace(
        local, evidence=replace(local.evidence, log_completeness="truncated")
    )
    # The local replay refuses incomplete evidence before any observation forms.
    with pytest.raises(IncompleteEvidenceError):
        _observe(truncated, sdk, request)


def test_another_repositorys_request_is_refused() -> None:
    local, sdk, _ = _case("a")
    with pytest.raises(ValueError):
        _observe(local, sdk, _case("b")[2])


def test_the_pre_contract_format_fails_the_schema() -> None:
    row = dict(_observe(*_case()))
    del row["schema_version"]
    row["version"] = "observation-v1"
    with pytest.raises(SchemaValidationError):
        SchemaValidator(schema_root() / OBSERVATION_SCHEMA).validate(row)

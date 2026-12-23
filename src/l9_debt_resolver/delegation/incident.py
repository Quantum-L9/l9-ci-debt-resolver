"""Opt-in, pseudonymous observations from already classified failed jobs.

Emits ``l9.incident-observation/v1``
(schemas/resolver/incident-observation.schema.json), owned by this repository
together with its HMAC identity scheme (ADR-RESOLVER-031).
"""

import hashlib
import hmac
import json
import re
from datetime import UTC, datetime
from typing import Any

from l9_debt_resolver.acquisition.evidence_bundle import build_evidence_bundle
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.correlation.models import EvidenceBundle
from l9_debt_resolver.feedback.identity import repository_pseudonym
from l9_debt_resolver.runtime.correlation_service import ResolverCorrelationRuntime
from l9_debt_resolver.sdk.protocol import SDKKnowledgeProvider

from .identity import (
    evidence_id_hashes,
    request_id,
    request_identity_material,
    stable_hash,
)
from .models import REQUEST_CONTRACT
from .privacy import validate_request

OBSERVATION_CONTRACT = "l9.incident-observation/v1"
OBSERVATION_SCHEMA = "incident-observation.schema.json"


async def observe(
    local: EvidenceBundle,
    knowledge: SDKKnowledgeProvider,
    request: dict[str, Any],
    *,
    repository_key: bytes,
    observation_key: bytes,
) -> dict[str, str]:
    """Only call with trusted acquisition output and the corresponding local request."""
    validate_request(request)
    if len(observation_key) < 32 or observation_key == repository_key:
        raise ValueError("use a separate observation key")
    now = datetime.now(UTC)
    if (
        not datetime.fromisoformat(request["created_at"])
        <= now
        < datetime.fromisoformat(request["expires_at"])
    ):
        raise ValueError("inactive request")
    replay = await ResolverCorrelationRuntime(SDK=knowledge).execute(local)
    result: dict[str, Any] = dict(replay.as_dict())
    bundle = build_evidence_bundle(
        repository=local.repository,
        revision=local.revision,
        evidence=local.evidence,
        redacted_log=local.redacted_log,
        failed_job=local.failed_job,
    )
    e, job = bundle["evidence"], bundle["failed_job"]
    c, link = result["classification"], result["correlation"]
    ctx, info = request["repository_context"], request["classification"]
    repo = repository_pseudonym(
        repository=bundle["repository"], pseudonym_key=repository_key
    )
    snapshot = stable_hash(c["repository_snapshot_id"])
    command = e["failed_command"]
    if not (
        bundle["schema_version"] == "l9.evidence-bundle/v1"
        and result["schema_version"] == "l9.correlation-classification-result/v1"
        and request["schema_version"] == REQUEST_CONTRACT
        and e["authority_class"] == "RUNTIME_LOG"
        and e["log_completeness"] == "complete"
        and e["log_size_bytes"] > 0
        and re.fullmatch("[a-f0-9]{64}", e["log_sha256"])
        and e["conclusion"] == job["conclusion"] == "failure"
        and job["status"] == "completed"
        and all(e[k] and e[k] == job[k] for k in ("provider", "run_id", "job_id"))
        and e["evidence_id"]
        and link["evidence_id"] == e["evidence_id"]
        and c["evidence_ids"] == [e["evidence_id"]]
        and info["evidence_id_hashes"] == evidence_id_hashes(c["evidence_ids"])
        and c["repository_snapshot_id"]
        and link["repository_snapshot_id"] == c["repository_snapshot_id"]
        and snapshot == ctx["snapshot_id_hash"]
        and repo == request["repository_pseudonym"]
        and c["failure_fingerprint"] == request["failure_fingerprint"]
        and c["category"] == info["category"]
        and c["category"] not in ("", "unsupported", "unknown")
        and c["remediation_eligibility"]
        == info["remediation_eligibility"]
        == "approval_required"
        and command
        and command == c["failed_command"]
        and stable_hash(command) == info["failed_command_hash"]
        and 0.7 <= c["confidence"] <= 1
        and not any(x["limitations"] for x in (request, c, link, e))
        and ctx["capability_profile"]
        and ctx["contract_ids"]
        and sorted(ctx["contract_ids"]) == sorted(c["applicable_contracts"])
        and bundle["revision"]
        and bundle["repository"]
    ):
        raise ValueError("incomplete or mismatched local evidence")
    expected = request_id(
        request_identity_material(
            repository_pseudonym=repo,
            failure_fingerprint=c["failure_fingerprint"],
            snapshot_id_hash=snapshot,
            classification_id=c["classification_id"],
            evidence_hashes=info["evidence_id_hashes"],
            allowed_path_tokens=ctx["allowed_path_tokens"],
        )
    )
    signals = sorted(
        {
            x["signal"]
            for x in c["matched_signals"]
            if x["source"] == "failed_log" and x["category"] == c["category"]
        }
    )
    signatures = sorted(set(info["normalized_error_signatures"]))
    if (
        expected != request["request_id"]
        or not signals
        or not signatures
        or any(
            len(s.strip()) < 12 or s not in bundle["redacted_log"] for s in signatures
        )
    ):
        raise ValueError("request or local symptom unverified")

    def tag(domain: str, value: object) -> str:
        data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(
            observation_key, domain.encode() + b"\0" + data, hashlib.sha256
        ).hexdigest()

    row = {
        "schema_version": OBSERVATION_CONTRACT,
        "repo": repo,
        "expires": request["expires_at"],
        "snapshot": ctx["snapshot_id_hash"],
        "request": hashlib.sha256(
            json.dumps(
                request, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
        ).hexdigest(),
        "evidence": tag("evidence-v1", [bundle, result]),
        "symptom": tag(
            "symptom-v1",
            [
                e["provider"],
                command,
                c["category"],
                signals,
                signatures,
                sorted(ctx["contract_ids"]),
                sorted(ctx["capability_profile"]),
                sorted(ctx["language_families"]),
            ],
        ),
    }
    observation = {**row, "mac": tag("observation-v1", row)}
    SchemaValidator(schema_root() / OBSERVATION_SCHEMA).validate(observation)
    return observation

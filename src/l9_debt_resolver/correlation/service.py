from __future__ import annotations

from l9_debt_resolver.acquisition.subject import (
    SUBJECT_KNOWLEDGE_MISMATCH,
    SubjectBindingError,
    correlation_target,
)
from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)
from l9_debt_resolver.sdk.errors import SnapshotMismatchError
from l9_debt_resolver.sdk.protocol import (
    SDKKnowledgeProvider,
)

from .errors import IncompleteEvidenceError
from .models import (
    EvidenceBundle,
    RepositoryCorrelation,
)
from .stack_frames import extract_stack_frames


class RepositoryCorrelationService:
    def __init__(
        self,
        SDK: SDKKnowledgeProvider,
    ) -> None:
        self._SDK = SDK

    async def correlate(
        self,
        bundle: EvidenceBundle,
    ) -> RepositoryCorrelation:
        if bundle.evidence.log_completeness != "complete":
            raise IncompleteEvidenceError(
                "repository correlation requires a complete failed runtime log"
            )
        # The knowledge must describe what the failed job analysed. That is the
        # host (the bundle's repository and revision) unless the job's own log
        # declares a subject in another repository -- a central run scanning a
        # consumer. A knowledge document for another repository without that
        # declaration is refused by the provider, never bound to the host.
        provenance = getattr(bundle.evidence, "artifact_provenance", None)
        target = correlation_target(
            host_repository=bundle.repository,
            host_revision=bundle.revision,
            redacted_log=bundle.redacted_log,
            recorded_subject=(
                provenance.get("subject") if isinstance(provenance, dict) else None
            ),
        )
        try:
            snapshot = await self._SDK.open_repository_snapshot(
                repository=target.repository,
                revision=target.revision,
            )
        except SnapshotMismatchError as error:
            # A declared subject turns any mismatch into "the knowledge is not
            # that subject"; without one the provider's own reason stands.
            if target.subject is None:
                raise
            raise SubjectBindingError(
                SUBJECT_KNOWLEDGE_MISMATCH,
                "the SDK knowledge does not describe the subject the failed log "
                f"declares ({error})",
            ) from error
        absent = _is_declared_absence(snapshot)
        declared_snapshot = target.subject.snapshot_id if target.subject else None
        # An explicit absence of SDK evidence (`--no-sdk-evidence`) supplies
        # no knowledge, so there is no snapshot to hold to the declared one.
        # Supplied knowledge is held to it unchanged (FW-D7).
        if (
            not absent
            and declared_snapshot is not None
            and snapshot.snapshot_id != declared_snapshot
        ):
            raise SubjectBindingError(
                SUBJECT_KNOWLEDGE_MISMATCH,
                "the SDK knowledge snapshot is not the snapshot the failed log "
                "declares",
            )
        frames = extract_stack_frames(bundle.redacted_log)
        entities = await self._SDK.resolve_repository_entities(
            snapshot_id=snapshot.snapshot_id,
            locations=frames,
        )
        entity_ids = tuple(sorted({entity.entity_id for entity in entities}))
        related_tests = await self._SDK.find_related_tests(
            snapshot_id=snapshot.snapshot_id,
            entity_ids=entity_ids,
        )
        contracts = await self._SDK.find_applicable_contracts(
            snapshot_id=snapshot.snapshot_id,
            entity_ids=entity_ids,
        )
        findings = await self._SDK.correlate_findings(
            snapshot_id=snapshot.snapshot_id,
            entity_ids=entity_ids,
            evidence_ids=(bundle.evidence.evidence_id,),
        )
        resolved_paths = {entity.path for entity in entities if entity.path is not None}
        unresolved = tuple(
            frame for frame in frames if frame.path not in resolved_paths
        )
        limitations = set(snapshot.limitations)
        # Nothing is bound when the evidence is absent, so no binding is claimed.
        binding = None if absent else target.limitation()
        if binding is not None:
            limitations.add(binding)
        if not frames:
            limitations.add(
                "no repository source locations were extracted from the failed log"
            )
        if frames and not entities:
            limitations.add(
                "SDK resolved no repository entities for extracted source locations"
            )
        if unresolved:
            limitations.add("one or more log locations were unresolved")
        correlation_material = {
            "evidence_id": bundle.evidence.evidence_id,
            "snapshot_id": snapshot.snapshot_id,
            "frame_ids": [frame.frame_id for frame in frames],
            "entity_ids": list(entity_ids),
            "test_ids": [test.entity_id for test in related_tests],
            "contract_ids": [contract.contract_id for contract in contracts],
            "finding_ids": [finding.finding_id for finding in findings],
        }
        return RepositoryCorrelation(
            correlation_id=namespaced_identity(
                "correlation_",
                correlation_material,
            ),
            evidence_id=bundle.evidence.evidence_id,
            repository_snapshot_id=snapshot.snapshot_id,
            capability_profile=tuple(sorted(snapshot.capability_profile)),
            stack_frames=frames,
            repository_entities=tuple(
                sorted(
                    entities,
                    key=lambda entity: entity.entity_id,
                )
            ),
            related_tests=tuple(
                sorted(
                    related_tests,
                    key=lambda entity: entity.entity_id,
                )
            ),
            applicable_contracts=tuple(
                sorted(
                    contracts,
                    key=lambda contract: contract.contract_id,
                )
            ),
            correlated_findings=tuple(
                sorted(
                    findings,
                    key=lambda finding: finding.finding_id,
                )
            ),
            unresolved_locations=tuple(
                sorted(
                    unresolved,
                    key=lambda frame: frame.frame_id,
                )
            ),
            limitations=tuple(sorted(limitations)),
        )


#: The marks of `cli.AbsentSDKKnowledge`, the explicit absence of SDK evidence
#: that `build-feedback-event --no-sdk-evidence <reason>` supplies. Both are set
#: only there (`cli.py` `AbsentSDKKnowledge.open_repository_snapshot`): the
#: snapshot id namespace and the absence limitation the event inherits.
_ABSENT_SNAPSHOT_PREFIX = "snapshot_absent_"
_ABSENT_LIMITATION_PREFIX = "no SDK evidence: "


def _is_declared_absence(snapshot: object) -> bool:
    snapshot_id = getattr(snapshot, "snapshot_id", "")
    limitations = getattr(snapshot, "limitations", ())
    return (
        isinstance(snapshot_id, str)
        and snapshot_id.startswith(_ABSENT_SNAPSHOT_PREFIX)
        and any(
            isinstance(item, str) and item.startswith(_ABSENT_LIMITATION_PREFIX)
            for item in limitations
        )
    )

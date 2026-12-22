from __future__ import annotations

from typing import Any


def resolver_capabilities() -> dict[str, Any]:
    return {
        "schema_version": "l9.resolver-capabilities/v2",
        "phase": "RESOLVER-P6",
        "capabilities": {
            "contract_validation": True,
            "typed_CI_evidence": True,
            "failed_log_acquisition": True,
            "SDK_repository_snapshots": True,
            "root_cause_classification": True,
            "bounded_remediation": True,
            "SDK_validation_execution": True,
            "repair_branch_policy": True,
            "CI_rerun_observation": True,
            "terminal_state_emission": True,
            "privacy_safe_feedback_events": True,
            # The delegation protocol is built, typed, and tested on this side,
            # and l9-pr-repair implements the proposer side (ADR-002 stage 1).
            # ADR-RESOLVER-030 keeps the grant false until stage 3 as amended
            # (Amendment 1, 2026-12-22): a signed round trip witnessed on the
            # deployed path, with PR_Repair's own loop shown inert on it and
            # the request contract sufficient. See `delegation_status` below
            # and `docs/repair-authority-v0.1.md`.
            "PR_Repair_delegation": False,
            "typed_delegation_requests": True,
            "bounded_delegation_context": True,
            "repository_pseudonymization": True,
            "path_tokenization": True,
            "signed_proposal_callbacks": True,
            "callback_replay_protection": True,
            "proposal_identity_binding": True,
            "proposal_privacy_validation": True,
            "proposal_scope_validation": True,
            "proposal_to_remediation_conversion": True,
            "durable_delegation_ledger": True,
            "bounded_delegation_retries": True,
            "json_file_PR_Repair_transport": True,
            "https_PR_Repair_transport": True,
            "PR_Repair_repository_mutation": False,
            "PR_Repair_validation_authority": False,
            "PR_Repair_push_authority": False,
            "PR_Repair_merge_authority": False,
            "PR_Repair_terminal_state_authority": False,
            "automatic_merge": False,
        },
        "delegation_status": {
            "status": "unsupported",
            "reason": (
                "Staged activation under ADR-RESOLVER-030 is incomplete. "
                "l9-pr-repair answers l9.pr-repair-request/v1 with a signed "
                "l9.pr-repair-proposal/v1 (stage 1), and an isolated round "
                "trip is witnessed by scripts/witness/delegation_round_trip.sh "
                "(stage 2). The amended stage 3 (2026-12-22) is not met: no "
                "signed round trip on the deployed path is witnessed, the "
                "request contract does not carry the evidence identity the "
                "converter requires, and no deployed caller connects the two, "
                "so delegation is not available. PR_Repair keeps its own "
                "executor, verification and push path by owner decision; they "
                "must be shown inert on the delegated path."
            ),
            "request_contract": "l9.pr-repair-request/v1",
            "proposal_contract": "l9.pr-repair-proposal/v1",
            "repair_authority": "l9-ci-debt-resolver",
            # The transports below are implemented and tested. They are inert:
            # no deployed PR_Repair endpoint or caller sits on the far end, so
            # they carry nothing. They are listed so the capability document
            # is not read as "the resolver can reach PR_Repair over HTTPS
            # today".
            "inert_transports": [
                "json_file_PR_Repair_transport",
                "https_PR_Repair_transport",
            ],
        },
        "limitations": [
            (
                "PR_Repair delegation is unsupported until ADR-RESOLVER-030 "
                "stage 3 as amended: a signed round trip witnessed on the "
                "deployed path with PR_Repair's own loop shown inert."
            ),
            (
                "The resolver is the only debt-pipeline repair planner and "
                "applier in v0.1."
            ),
            "PR_Repair may generate proposals only.",
            "Resolver retains all mutation and validation authority.",
            "Resolver retains branch, push, rerun, attempt, and "
            "terminal-state authority.",
            "Raw logs, source content, paths, patches, credentials, and "
            "identity are excluded from delegation.",
            "Automatic merge remains prohibited.",
        ],
    }

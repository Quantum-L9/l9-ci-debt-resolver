"""The opt-in CLI callers of the delegation modules.

`observe-incident` (ADR-RESOLVER-031) and `accept-proposal` (ADR-RESOLVER-028,
ADR-RESOLVER-030 stage 2), driven through `cli.main` against the fixture in
`tests/fixtures/incident/`. The proposal is signed here with the resolver's own
signing function; nothing from PR Repair is imported.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.delegation.identity import proposal_signature, stable_hash
from l9_debt_resolver.delegation.incident import OBSERVATION_SCHEMA
from l9_debt_resolver.remediation.loader import load_remediation_plan

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "incident"
EVIDENCE = FIXTURES / "evidence-bundle.json"
KNOWLEDGE = FIXTURES / "sdk-knowledge.json"
SIGNATURE = "AssertionError: legacy default rejected"
ALLOWED_PATH = "src/mod.py"

PSEUDONYM_KEY = "p" * 32
OBSERVATION_KEY = "o" * 32
PATH_TOKEN_KEY = "t" * 32
CALLBACK_KEY = "c" * 32
KEYS = {
    "L9_FEEDBACK_PSEUDONYM_KEY": PSEUDONYM_KEY,
    "L9_INCIDENT_OBSERVATION_KEY": OBSERVATION_KEY,
    "L9_PR_REPAIR_PATH_TOKEN_KEY": PATH_TOKEN_KEY,
    "L9_PR_REPAIR_CALLBACK_KEY": CALLBACK_KEY,
}

FILE_TEXT = "def compute():\n    return 1\n\n\ndef helper():\n    return 2\n"
FRAGMENT = "    return 1\n"
REPLACEMENT = "    return 42\n"


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cli.INCIDENT_OBSERVATION_OPT_IN, "1")
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)


def _run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    monkeypatch.setattr(sys, "argv", ["l9-debt-resolver", *argv])
    return cli.main()


def _refused(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> str:
    """The CLI's contract error: SystemExit carrying a one-line message."""
    with pytest.raises(SystemExit) as raised:
        _run(monkeypatch, argv)
    assert isinstance(raised.value.code, str)
    return raised.value.code


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _observe_argv(tmp_path: Path, **overrides: str) -> list[str]:
    values = {
        "--evidence-bundle": str(EVIDENCE),
        "--SDK-knowledge": str(KNOWLEDGE),
        "--allowed-path": ALLOWED_PATH,
        "--error-signature": SIGNATURE,
        "--request-output": str(tmp_path / "request.json"),
        "--output": str(tmp_path / "observation.json"),
        **overrides,
    }
    return ["observe-incident", *(item for pair in values.items() for item in pair)]


# --- observe-incident --------------------------------------------------------


def test_observe_incident_writes_the_request_and_its_observation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(monkeypatch, _observe_argv(tmp_path)) == 0
    request = _read(tmp_path / "request.json")
    observation = _read(tmp_path / "observation.json")
    SchemaValidator(schema_root() / "pr-repair-request.schema.json").validate(request)
    SchemaValidator(schema_root() / OBSERVATION_SCHEMA).validate(observation)
    # The observation is the one for exactly the request that was written.
    canonical = json.dumps(
        request, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert observation["request"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert observation["repo"] == request["repository_pseudonym"]
    assert observation["expires"] == request["expires_at"]
    assert request["classification"]["remediation_eligibility"] == "approval_required"
    assert request["constraints"]["remote_authority_granted"] is False


def _off_argv(tmp_path: Path, **overrides: str) -> list[str]:
    argv = _observe_argv(tmp_path, **overrides)
    del argv[argv.index("--output") : argv.index("--output") + 2]
    return argv


@pytest.mark.parametrize("value", [None, "0", "true"])
def test_observations_are_off_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    value: str | None,
) -> None:
    """FO-21: only the request is written, and no observation key is needed."""
    if value is None:
        monkeypatch.delenv(cli.INCIDENT_OBSERVATION_OPT_IN)
    else:
        monkeypatch.setenv(cli.INCIDENT_OBSERVATION_OPT_IN, value)
    monkeypatch.delenv("L9_INCIDENT_OBSERVATION_KEY")
    message = _refused(monkeypatch, _observe_argv(tmp_path))
    assert cli.INCIDENT_OBSERVATION_OPT_IN in message
    assert list(tmp_path.iterdir()) == []

    assert _run(monkeypatch, _off_argv(tmp_path)) == 0
    assert capsys.readouterr().out == ""
    assert [path.name for path in tmp_path.iterdir()] == ["request.json"]
    SchemaValidator(schema_root() / "pr-repair-request.schema.json").validate(
        _read(tmp_path / "request.json")
    )


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        (
            {"--error-signature": "TypeError: something that never happened"},
            "request or local symptom unverified",
        ),
        ({"--expires-in-seconds": "0"}, "inactive request"),
    ],
)
def test_turning_observations_off_keeps_every_evidence_refusal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    override: dict[str, str],
    expected: str,
) -> None:
    monkeypatch.delenv(cli.INCIDENT_OBSERVATION_OPT_IN)
    monkeypatch.delenv("L9_INCIDENT_OBSERVATION_KEY")
    message = _refused(monkeypatch, _off_argv(tmp_path, **override))
    assert message == f"observe-incident: {expected}"
    assert list(tmp_path.iterdir()) == []


def test_observe_incident_emits_no_raw_evidence_and_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(monkeypatch, _observe_argv(tmp_path)) == 0
    observation = (tmp_path / "observation.json").read_text(encoding="utf-8")
    request = (tmp_path / "request.json").read_text(encoding="utf-8")
    for raw in (SIGNATURE, "Quantum-L9/example", ALLOWED_PATH, "make verify"):
        assert raw not in observation
    for raw in ("Quantum-L9/example", ALLOWED_PATH, "make verify", *KEYS.values()):
        assert raw not in request
        assert raw not in observation


def test_observe_incident_prints_the_observation_without_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = _observe_argv(tmp_path)
    del argv[argv.index("--output") : argv.index("--output") + 2]
    assert _run(monkeypatch, argv) == 0
    observation = json.loads(capsys.readouterr().out)
    SchemaValidator(schema_root() / OBSERVATION_SCHEMA).validate(observation)
    assert (tmp_path / "request.json").is_file()
    assert not (tmp_path / "observation.json").exists()


@pytest.mark.parametrize(
    "variable",
    [
        "L9_FEEDBACK_PSEUDONYM_KEY",
        "L9_INCIDENT_OBSERVATION_KEY",
        "L9_PR_REPAIR_PATH_TOKEN_KEY",
    ],
)
@pytest.mark.parametrize("value", [None, "too-short"])
def test_observe_incident_fails_closed_without_a_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str | None,
) -> None:
    if value is None:
        monkeypatch.delenv(variable)
    else:
        monkeypatch.setenv(variable, value)
    message = _refused(monkeypatch, _observe_argv(tmp_path))
    assert variable in message
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "flag", ["--observation-key", "--pseudonym-key", "--path-token-key"]
)
def test_observe_incident_takes_no_key_on_the_command_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    flag: str,
) -> None:
    # Not even as a prefix of the flag that names the environment variable.
    command, *rest = _observe_argv(tmp_path)
    with pytest.raises(SystemExit) as raised:
        _run(monkeypatch, [command, flag, "k" * 32, *rest])
    assert raised.value.code == 2
    assert list(tmp_path.iterdir()) == []


def test_observe_incident_refuses_a_shared_observation_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("L9_INCIDENT_OBSERVATION_KEY", PSEUDONYM_KEY)
    message = _refused(monkeypatch, _observe_argv(tmp_path))
    assert message == "observe-incident: use a separate observation key"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        # The error text is not in the redacted log.
        (
            {"--error-signature": "TypeError: something that never happened"},
            "request or local symptom unverified",
        ),
        ({"--error-signature": "too short"}, "request or local symptom unverified"),
        ({"--expires-in-seconds": "0"}, "inactive request"),
    ],
)
def test_observe_incident_refusals_leave_no_partial_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    override: dict[str, str],
    expected: str,
) -> None:
    message = _refused(monkeypatch, _observe_argv(tmp_path, **override))
    assert message == f"observe-incident: {expected}"
    # Neither the observation nor the request it would have described.
    assert list(tmp_path.iterdir()) == []


def test_observe_incident_refuses_incomplete_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _read(EVIDENCE)
    bundle["evidence"]["log_completeness"] = "truncated"
    truncated = tmp_path / "inputs" / "bundle.json"
    truncated.parent.mkdir()
    truncated.write_text(json.dumps(bundle), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    message = _refused(
        monkeypatch, _observe_argv(out, **{"--evidence-bundle": str(truncated)})
    )
    assert message.startswith("observe-incident: ")
    assert list(out.iterdir()) == []


# --- accept-proposal ---------------------------------------------------------


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    target = workspace / ALLOWED_PATH
    target.parent.mkdir(parents=True)
    target.write_text(FILE_TEXT, encoding="utf-8")
    return workspace


def _request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    assert _run(monkeypatch, _observe_argv(tmp_path)) == 0
    request: dict[str, Any] = _read(tmp_path / "request.json")
    return request


def _proposal(
    request: dict[str, Any],
    *,
    status: str = "proposed",
    key: str = CALLBACK_KEY,
    issued_at: datetime | None = None,
    **changes: Any,
) -> dict[str, Any]:
    """What a delegate would return, signed with the shared callback key."""
    operation = {
        "operation_id": "pr_operation_" + "9" * 64,
        "path_token": request["repository_context"]["allowed_path_tokens"][0],
        "expected_file_sha256": hashlib.sha256(FILE_TEXT.encode()).hexdigest(),
        "expected_text_sha256": hashlib.sha256(FRAGMENT.encode()).hexdigest(),
        "replacement_text": REPLACEMENT,
        "replacement_sha256": hashlib.sha256(REPLACEMENT.encode()).hexdigest(),
        "evidence_id_hashes": [stable_hash("evidence_" + "a" * 64)],
        "justification": "tighten the bounded fragment",
    }
    proposed = status == "proposed"
    document: dict[str, Any] = {
        "schema_version": "l9.pr-repair-proposal/v1",
        "proposal_id": "pr_repair_proposal_" + "a" * 64,
        "request_id": request["request_id"],
        "failure_fingerprint": request["failure_fingerprint"],
        "snapshot_id_hash": request["repository_context"]["snapshot_id_hash"],
        "status": status,
        "remediation_class": "bounded_source" if proposed else None,
        "operations": [operation] if proposed else [],
        "requested_validation_classes": (
            ["affected_contract", "graph_delta", "original_failure", "targeted_test"]
            if proposed
            else []
        ),
        "rationale": "bounded remediation proposal",
        "limitations": [],
        "issued_at": (issued_at or datetime.now(UTC))
        .isoformat()
        .replace("+00:00", "Z"),
        "callback_nonce": request["callback"]["nonce"],
        **changes,
    }
    document["signature"] = proposal_signature(
        unsigned_document=document, callback_key=key.encode()
    )
    return document


def _accept_argv(
    tmp_path: Path, proposal: dict[str, Any], **overrides: str
) -> list[str]:
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(proposal), encoding="utf-8")
    values = {
        "--request": str(tmp_path / "request.json"),
        "--proposal": str(path),
        "--evidence-bundle": str(EVIDENCE),
        "--SDK-knowledge": str(KNOWLEDGE),
        "--allowed-path": ALLOWED_PATH,
        "--workspace": str(tmp_path / "workspace"),
        "--validation-plan-id": "validation-plan-1",
        "--ledger": str(tmp_path / "ledger"),
        "--nonce-ledger": str(tmp_path / "nonces.json"),
        "--output": str(tmp_path / "plan.json"),
        **overrides,
    }
    return ["accept-proposal", *(item for pair in values.items() for item in pair)]


def test_accept_proposal_writes_the_accepted_plan_and_applies_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace = _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    capsys.readouterr()
    assert _run(monkeypatch, _accept_argv(tmp_path, _proposal(request))) == 0

    record = json.loads(capsys.readouterr().out)
    SchemaValidator(schema_root() / "delegation-record.schema.json").validate(record)
    assert record["state"] == record["terminal_state"] == "proposal_accepted"
    assert record["proposal_id"] == "pr_repair_proposal_" + "a" * 64
    assert record["request"] == request
    # The ledger holds the same record, and the nonce is spent.
    (stored,) = (tmp_path / "ledger").glob("*.json")
    assert _read(stored) == record
    nonce = f"{request['request_id']}:{request['callback']['nonce']}"
    assert nonce in _read(tmp_path / "nonces.json")["consumed"]

    document = _read(tmp_path / "plan.json")
    SchemaValidator(schema_root() / "remediation-plan.schema.json").validate(document)
    plan = load_remediation_plan(tmp_path / "plan.json")
    assert plan.expected_changed_paths == (ALLOWED_PATH,)
    assert plan.operations[0].expected_text == FRAGMENT
    assert plan.operations[0].replacement_text == REPLACEMENT
    assert plan.validation_plan_id == "validation-plan-1"
    # An approval-required diagnosis: the plan is unapproved, so
    # `remediate-offline` would refuse it until an approval is attached.
    assert plan.approval is None
    # Acceptance is not application.
    assert (workspace / ALLOWED_PATH).read_text(encoding="utf-8") == FILE_TEXT


@pytest.mark.parametrize(
    "variable", ["L9_PR_REPAIR_CALLBACK_KEY", "L9_PR_REPAIR_PATH_TOKEN_KEY"]
)
def test_accept_proposal_fails_closed_without_a_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    monkeypatch.delenv(variable)
    message = _refused(monkeypatch, _accept_argv(tmp_path, _proposal(request)))
    assert variable in message
    _assert_nothing_accepted(tmp_path)


def _assert_nothing_accepted(tmp_path: Path) -> None:
    assert not (tmp_path / "plan.json").exists()
    assert not (tmp_path / "nonces.json").exists()
    for stored in (tmp_path / "ledger").glob("*.json"):
        assert _read(stored)["terminal_state"] is None


def test_accept_proposal_refuses_a_foreign_signature_and_spends_no_nonce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    forged = _proposal(request, key="x" * 32)
    message = _refused(monkeypatch, _accept_argv(tmp_path, forged))
    assert message == "accept-proposal: proposal callback signature is invalid"
    _assert_nothing_accepted(tmp_path)
    # The refusal consumed nothing: the genuine proposal is still acceptable.
    assert _run(monkeypatch, _accept_argv(tmp_path, _proposal(request))) == 0


def test_accept_proposal_refuses_an_edited_proposal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    edited = _proposal(request)
    edited["rationale"] = "edited after signing"
    message = _refused(monkeypatch, _accept_argv(tmp_path, edited))
    assert message == "accept-proposal: proposal callback signature is invalid"
    _assert_nothing_accepted(tmp_path)


def test_accept_proposal_refuses_a_replayed_nonce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    assert _run(monkeypatch, _accept_argv(tmp_path, _proposal(request))) == 0
    accepted = (tmp_path / "plan.json").read_bytes()

    # Same ledger: the record is terminal.
    replay = _proposal(request, proposal_id="pr_repair_proposal_" + "b" * 64)
    again = tmp_path / "again.json"
    message = _refused(
        monkeypatch, _accept_argv(tmp_path, replay, **{"--output": str(again)})
    )
    assert message == (
        "accept-proposal: delegation record is already terminal: proposal_accepted"
    )
    # A fresh ledger does not launder it: the nonce ledger is what remembers.
    message = _refused(
        monkeypatch,
        _accept_argv(
            tmp_path,
            replay,
            **{"--output": str(again), "--ledger": str(tmp_path / "ledger-2")},
        ),
    )
    assert message == "accept-proposal: callback nonce has already been consumed"
    assert not again.exists()
    assert (tmp_path / "plan.json").read_bytes() == accepted


def test_accept_proposal_refuses_an_expired_proposal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    stale = _proposal(request, issued_at=datetime.now(UTC) - timedelta(seconds=301))
    message = _refused(monkeypatch, _accept_argv(tmp_path, stale))
    assert message == (
        "accept-proposal: proposal callback timestamp is outside the "
        "permitted tolerance"
    )
    _assert_nothing_accepted(tmp_path)


def test_accept_proposal_refuses_an_expired_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    request["expires_at"] = request["created_at"]
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    message = _refused(monkeypatch, _accept_argv(tmp_path, _proposal(request)))
    assert message == "accept-proposal: the stored request has expired"
    assert not (tmp_path / "ledger").exists()
    _assert_nothing_accepted(tmp_path)


def test_accept_proposal_refuses_a_request_for_other_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    message = _refused(
        monkeypatch,
        _accept_argv(tmp_path, _proposal(request), **{"--allowed-path": "src/x.py"}),
    )
    assert message == (
        "accept-proposal: the stored request does not match the local evidence"
    )
    assert not (tmp_path / "ledger").exists()
    _assert_nothing_accepted(tmp_path)


def test_accept_proposal_refuses_a_workspace_that_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    (workspace / ALLOWED_PATH).write_text("def compute():\n    return 7\n")
    message = _refused(monkeypatch, _accept_argv(tmp_path, _proposal(request)))
    assert message == f"accept-proposal: proposal file hash mismatch: {ALLOWED_PATH}"
    assert not (tmp_path / "plan.json").exists()
    # Current behaviour of `accept_proposal`, pinned: the nonce is consumed
    # before conversion, so a proposal refused at conversion cannot be retried.
    assert _read(tmp_path / "nonces.json")["consumed"]


def test_accept_proposal_refuses_a_malformed_proposal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    malformed = _proposal(request)
    del malformed["callback_nonce"]
    message = _refused(monkeypatch, _accept_argv(tmp_path, malformed))
    assert message.startswith("accept-proposal: ")
    assert "callback_nonce" in message
    _assert_nothing_accepted(tmp_path)


def test_an_unsupported_answer_is_consumed_and_yields_no_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    capsys.readouterr()
    unsupported = _proposal(request, status="unsupported")
    assert _run(monkeypatch, _accept_argv(tmp_path, unsupported)) == 2
    record = json.loads(capsys.readouterr().out)
    assert record["state"] == "unsupported"
    assert record["terminal_state"] == "delegation_unsupported"
    assert not (tmp_path / "plan.json").exists()
    assert _read(tmp_path / "nonces.json")["consumed"]


def test_accept_proposal_takes_no_key_on_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    request = _request(tmp_path, monkeypatch)
    command, *rest = _accept_argv(tmp_path, _proposal(request))
    with pytest.raises(SystemExit) as raised:
        _run(monkeypatch, [command, "--callback-key", CALLBACK_KEY, *rest])
    assert raised.value.code == 2
    _assert_nothing_accepted(tmp_path)

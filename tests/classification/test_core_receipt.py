"""Receipt-based classification (RES-RECEIPT-CLASSIFY, ADR-RESOLVER-032).

The receipts under `tests/fixtures/core_analyze_receipt_synthetic` are
synthetic and in the producer's v4 shape (see its PROVENANCE.json). The
"before" of every case is the same bundle without the receipt block.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.acquisition.core_receipt import (
    FAILURE_KINDS,
    JOB_STATUSES,
    OMISSION_GATES,
    OTHER_PHASE,
    PHASE_STATUSES,
    PHASES,
    PROVENANCE_KEY,
    RECEIPT_SCHEMA,
    UNKNOWN,
    VERIFICATION_STATUSES,
    parse_core_receipt_facts,
    reduce_core_receipt,
)
from l9_debt_resolver.classification import core_receipt as receipt_module
from l9_debt_resolver.classification.core_receipt import (
    LIMITATION_CEILING,
    LIMITATION_CHECK_AMBIGUOUS,
    LIMITATION_DEFERRED,
    LIMITATION_OMISSION,
    LIMITATION_VERIFICATION_PASSED,
    RECEIPT_SOURCE,
    receipt_signals,
)
from l9_debt_resolver.classification.engine import (
    _ALLOWED_CATEGORIES,
    ELIGIBILITY_NOT_RAISED,
    RootCauseClassifier,
)
from l9_debt_resolver.classification.models import ClassificationTrace
from l9_debt_resolver.correlation.models import EvidenceBundle
from l9_debt_resolver.feedback.builder import _confidence_bucket
from l9_debt_resolver.feedback.privacy import validate_feedback_event
from tests.classification.test_engine import correlation
from tests.correlation.test_service import bundle

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SYNTHETIC = FIXTURES / "core_analyze_receipt_synthetic"
GENUINE = FIXTURES / "core_analyze_receipt"
REPOSITORY = "Quantum-L9/example"
RUN_ID = "7001"
EXIT = "##[error]Process completed with exit code 1.\n"
STEP = "Enforce repository verification"

PYTEST_LOG = (
    "FAILED tests/test_a.py::test_b - AssertionError\n1 failed, 3 passed\n" + EXIT
)
RUFF_LOG = "src/a.py:8:19: F401 [*] `os` imported but unused\nFound 1 error.\n" + EXIT
MYPY_LOG = (
    "src/a.py:8: error: Incompatible return value type  [return-value]\n"
    "Found 1 error in 1 file (checked 3 source files)\n" + EXIT
)
INSTALL_LOG = "ModuleNotFoundError: No module named 'example'\n" + EXIT
SILENT_LOG = "make: *** [Makefile:12: check] Error 1\n" + EXIT


def _facts(name: str) -> dict[str, Any] | None:
    return reduce_core_receipt(
        (SYNTHETIC / f"{name}.json").read_bytes(),
        repository=REPOSITORY,
        run_id=RUN_ID,
        run_attempt=1,
    )


def _bundle(log: str, facts: dict[str, Any] | None) -> EvidenceBundle:
    value = bundle()
    provenance = dict(value.evidence.artifact_provenance)
    if facts is not None:
        provenance[PROVENANCE_KEY] = facts
    return dataclasses.replace(
        value,
        evidence=dataclasses.replace(
            value.evidence, failed_command=STEP, artifact_provenance=provenance
        ),
        redacted_log=log,
    )


async def _classify(log: str, facts: dict[str, Any] | None) -> ClassificationTrace:
    return await RootCauseClassifier().classify(
        bundle=_bundle(log, facts), correlation=correlation()
    )


def _verdict(trace: ClassificationTrace) -> tuple[str, str]:
    return trace.category, _confidence_bucket(trace.confidence)


# --- reduction --------------------------------------------------------------


def test_the_fixtures_match_their_provenance() -> None:
    provenance = json.loads((SYNTHETIC / "PROVENANCE.json").read_text("utf-8"))
    listed = {item["file"]: item["sha256"] for item in provenance["fixtures"]}
    on_disk = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in SYNTHETIC.glob("*.json")
        if path.name != "PROVENANCE.json"
    }
    assert listed == on_disk


def test_a_receipt_reduces_to_closed_vocabulary_only() -> None:
    """No free text of the receipt (reasons, test ids, revisions) is kept."""
    vocabulary = (
        PHASES
        | {OTHER_PHASE, UNKNOWN, RECEIPT_SCHEMA}
        | PHASE_STATUSES
        | JOB_STATUSES
        | FAILURE_KINDS
        | VERIFICATION_STATUSES
        | OMISSION_GATES
    )
    for path in [*SYNTHETIC.glob("*-*.json"), *GENUINE.glob("*.cursor-*.json")]:
        receipt = json.loads(path.read_text("utf-8"))
        facts = reduce_core_receipt(
            path.read_bytes(),
            repository=receipt["repository"],
            run_id=str(receipt["run_id"]),
            run_attempt=receipt["run_attempt"],
        )
        assert facts is not None, path.name
        assert parse_core_receipt_facts(facts) == facts
        strings = [
            value
            for holder in (facts, *facts["phases"])
            for key, value in holder.items()
            if isinstance(value, str) and key != "sha256"
        ]
        assert set(strings) <= vocabulary, path.name
        assert len(facts["sha256"]) == 64


def test_the_ceiling_sentence_is_reduced_to_a_flag() -> None:
    facts = _facts("ceiling-stop-job-failed")
    assert facts is not None
    assert [phase["stopped_at_ceiling"] for phase in facts["phases"]] == [
        False,
        True,
        False,
        True,
    ]
    assert facts["test_phase_deferred"] is True
    assert "ceiling" not in json.dumps(facts).replace("stopped_at_ceiling", "")


@pytest.mark.parametrize(
    ("repository", "run_id", "run_attempt"),
    [
        ("Quantum-L9/other", RUN_ID, 1),
        (REPOSITORY, "7002", 1),
        (REPOSITORY, RUN_ID, 2),
    ],
    ids=["wrong repository", "wrong run", "wrong attempt"],
)
def test_a_receipt_of_another_identity_is_refused(
    repository: str, run_id: str, run_attempt: int
) -> None:
    body = (SYNTHETIC / "test-phase-failed.json").read_bytes()
    assert (
        reduce_core_receipt(
            body, repository=repository, run_id=run_id, run_attempt=run_attempt
        )
        is None
    )


def test_the_wrong_run_fixture_is_refused() -> None:
    assert _facts("wrong-run") is None


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        (SYNTHETIC / "malformed.json").read_bytes(),
        (SYNTHETIC / "test-phase-failed.json")
        .read_bytes()
        .replace(b"receipt/v4", b"receipt/v3"),
        (SYNTHETIC / "test-phase-failed.json")
        .read_bytes()
        .replace(b'"status": "fail"', b'"status": "broken"'),
    ],
    ids=["empty", "not json", "not an object", "malformed", "v3", "bad status"],
)
def test_an_unreadable_receipt_is_refused(body: bytes) -> None:
    assert (
        reduce_core_receipt(body, repository=REPOSITORY, run_id=RUN_ID, run_attempt=1)
        is None
    )


@pytest.mark.parametrize(
    "edit",
    [
        lambda facts: facts.update(extra="x"),
        lambda facts: facts.update(failure_kind="tests are flaky in src/secret.py"),
        lambda facts: facts["phases"][0].update(phase="deploy-prod"),
        lambda facts: facts["phases"][0].update(reason="free text"),
        lambda facts: facts.update(sha256="x"),
        lambda facts: facts.pop("omission_gate"),
    ],
)
def test_a_recorded_block_outside_the_reduced_shape_is_ignored(edit: Any) -> None:
    facts = _facts("test-phase-failed")
    assert facts is not None
    edit(facts)
    assert parse_core_receipt_facts(facts) is None
    assert receipt_signals({PROVENANCE_KEY: facts}) == ((), ())


# --- the mapping ------------------------------------------------------------

CASES = [
    # fixture, log, category/bucket before, category/bucket after
    (
        "test-phase-failed",
        PYTEST_LOG,
        ("test_failure", "medium"),
        ("test_failure", "very_high"),
    ),
    (
        "test-phase-failed",
        SILENT_LOG,
        ("unsupported", "low"),
        ("test_failure", "medium"),
    ),
    (
        "check-phase-failed",
        RUFF_LOG,
        ("lint_failure", "low"),
        ("lint_failure", "medium"),
    ),
    (
        "check-phase-failed",
        MYPY_LOG,
        ("type_failure", "low"),
        ("type_failure", "medium"),
    ),
    ("check-phase-failed", SILENT_LOG, ("unsupported", "low"), ("unsupported", "low")),
    (
        "setup-phase-failed",
        INSTALL_LOG,
        ("dependency", "low"),
        ("dependency", "very_high"),
    ),
    (
        "setup-phase-failed",
        SILENT_LOG,
        ("unsupported", "low"),
        ("dependency", "medium"),
    ),
    (
        "validate-phase-failed",
        SILENT_LOG,
        ("unsupported", "low"),
        ("configuration", "medium"),
    ),
    (
        "validate-phase-tests-failed",
        SILENT_LOG,
        ("unsupported", "low"),
        ("test_failure", "medium"),
    ),
    (
        "failure-kind-infrastructure",
        SILENT_LOG,
        ("unsupported", "low"),
        ("infrastructure", "medium"),
    ),
    (
        "failure-kind-contract",
        SILENT_LOG,
        ("unsupported", "low"),
        ("configuration", "medium"),
    ),
    (
        "all-phases-passed-job-failed",
        SILENT_LOG,
        ("unsupported", "low"),
        ("unsupported", "low"),
    ),
    (
        "ceiling-stop-job-failed",
        SILENT_LOG,
        ("unsupported", "low"),
        ("unsupported", "low"),
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "log", "before", "after"), CASES)
async def test_the_receipt_classifies(
    name: str, log: str, before: tuple[str, str], after: tuple[str, str]
) -> None:
    assert _verdict(await _classify(log, None)) == before
    trace = await _classify(log, _facts(name))
    assert _verdict(trace) == after
    for limitation in trace.limitations:
        validate_feedback_event({"limitations": [limitation]})


@pytest.mark.asyncio
async def test_a_receipt_alone_classifies_but_authorizes_no_remediation() -> None:
    trace = await _classify(SILENT_LOG, _facts("test-phase-failed"))
    assert trace.category == "test_failure"
    assert trace.confidence == 0.70
    assert trace.remediation_eligibility == "unsupported"
    assert ELIGIBILITY_NOT_RAISED in trace.limitations
    assert {signal.source for signal in trace.matched_signals} == {RECEIPT_SOURCE}


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "log", "before", "after"), CASES)
async def test_the_receipt_never_changes_eligibility(
    name: str, log: str, before: tuple[str, str], after: tuple[str, str]
) -> None:
    """Eligibility with the receipt is eligibility without it, in every case."""
    del before, after
    without = await _classify(log, None)
    with_receipt = await _classify(log, _facts(name))
    assert with_receipt.remediation_eligibility == without.remediation_eligibility


@pytest.mark.asyncio
async def test_a_receipt_with_a_log_signature_does_not_become_automatic() -> None:
    """0.45 + 0.30 from the log is `approval_required`; 0.99 with the receipt
    would be `automatic`. It stays where the log alone put it."""
    without = await _classify(PYTEST_LOG, None)
    assert without.remediation_eligibility == "approval_required"
    trace = await _classify(PYTEST_LOG, _facts("test-phase-failed"))
    assert _confidence_bucket(trace.confidence) == "very_high"
    assert trace.remediation_eligibility == "approval_required"
    assert ELIGIBILITY_NOT_RAISED in trace.limitations


@pytest.mark.asyncio
async def test_what_was_automatic_without_the_receipt_stays_automatic() -> None:
    value = _bundle(PYTEST_LOG, _facts("test-phase-failed"))
    value = dataclasses.replace(
        value, evidence=dataclasses.replace(value.evidence, failed_command="pytest")
    )
    plain = dataclasses.replace(
        value,
        evidence=dataclasses.replace(
            value.evidence, artifact_provenance=bundle().evidence.artifact_provenance
        ),
    )
    classifier = RootCauseClassifier()
    without = await classifier.classify(bundle=plain, correlation=correlation())
    assert without.remediation_eligibility == "automatic"
    trace = await classifier.classify(bundle=value, correlation=correlation())
    assert trace.remediation_eligibility == "automatic"
    assert ELIGIBILITY_NOT_RAISED not in trace.limitations


@pytest.mark.asyncio
async def test_a_disagreeing_receipt_can_only_lower_eligibility() -> None:
    order = ["unsupported", "approval_required", "automatic"]
    without = await _classify(PYTEST_LOG + RUFF_LOG, None)
    trace = await _classify(PYTEST_LOG + RUFF_LOG, _facts("check-phase-failed"))
    assert order.index(trace.remediation_eligibility) <= order.index(
        without.remediation_eligibility
    )


LOGS = [PYTEST_LOG, RUFF_LOG, MYPY_LOG, INSTALL_LOG, SILENT_LOG, PYTEST_LOG + RUFF_LOG]


@pytest.mark.asyncio
async def test_every_new_limitation_is_a_fixed_closed_string() -> None:
    """Nothing of the run is interpolated: no step name, path, command or log
    text. The one variable part is a list of category names."""
    fixed = {
        value
        for name, value in vars(receipt_module).items()
        if name.startswith("LIMITATION_")
    } | {ELIGIBILITY_NOT_RAISED}
    prefix, suffix = (
        "failed-log signals disagree with the Core receipt: ",
        "; the receipt decides",
    )
    seen: set[str] = set()
    for path in sorted(SYNTHETIC.glob("*-*.json")):
        facts = _facts(path.stem)
        for log in LOGS:
            with_receipt = await _classify(log, facts)
            without = await _classify(log, None)
            seen |= set(with_receipt.limitations) - set(without.limitations)
    for limitation in seen:
        if limitation.startswith("ambiguous root-cause signals: "):
            continue  # the tie rule of before: category names and a score
        if limitation.startswith(prefix):
            assert limitation.endswith(suffix)
            names = limitation[len(prefix) : -len(suffix)].split(", ")
            assert set(names) <= _ALLOWED_CATEGORIES
            continue
        assert limitation in fixed, limitation
    assert ELIGIBILITY_NOT_RAISED in seen


@pytest.mark.asyncio
async def test_a_failed_check_phase_without_a_tool_signature_is_a_tie() -> None:
    trace = await _classify(SILENT_LOG, _facts("check-phase-failed"))
    assert trace.category == "unsupported"
    assert LIMITATION_CHECK_AMBIGUOUS in trace.limitations
    assert any(
        item.startswith("ambiguous root-cause signals: lint_failure, type_failure")
        for item in trace.limitations
    )
    assert {signal.category for signal in trace.matched_signals} == {
        "lint_failure",
        "type_failure",
    }


@pytest.mark.asyncio
async def test_the_receipt_wins_a_disagreement_and_records_it() -> None:
    """The log shows pytest output, but Core records the check phase as failed."""
    before = await _classify(PYTEST_LOG + RUFF_LOG, None)
    assert before.category == "test_failure"
    trace = await _classify(PYTEST_LOG + RUFF_LOG, _facts("check-phase-failed"))
    assert trace.category == "lint_failure"
    assert (
        "failed-log signals disagree with the Core receipt: test_failure; "
        "the receipt decides" in trace.limitations
    )
    assert "pytest_failure" in {signal.signal for signal in trace.matched_signals}


@pytest.mark.asyncio
async def test_a_stronger_log_stack_cannot_outvote_the_receipt() -> None:
    log = (
        "ModuleNotFoundError: x\nResolutionImpossible\nversion solving failed\n" + EXIT
    )
    trace = await _classify(log, _facts("test-phase-failed"))
    assert trace.category == "test_failure"
    assert any("dependency" in item for item in trace.limitations)


@pytest.mark.asyncio
async def test_a_stop_or_a_passed_verification_is_not_called_a_defect() -> None:
    passed = await _classify(PYTEST_LOG, _facts("all-phases-passed-job-failed"))
    assert LIMITATION_VERIFICATION_PASSED in passed.limitations
    assert RECEIPT_SOURCE not in {signal.source for signal in passed.matched_signals}
    # The log rules still answer, exactly as without the receipt.
    assert _verdict(passed) == _verdict(await _classify(PYTEST_LOG, None))
    stopped = await _classify(SILENT_LOG, _facts("ceiling-stop-job-failed"))
    assert {LIMITATION_CEILING, LIMITATION_DEFERRED} <= set(stopped.limitations)
    assert stopped.category == "unsupported"


def test_an_omission_gate_failure_is_left_to_owner_attribution() -> None:
    path = GENUINE / "omitted.cursor-governance-49619495557-1.json"
    facts = reduce_core_receipt(
        path.read_bytes(),
        repository="Quantum-L9/Cursor-Governance",
        run_id="49619495557",
        run_attempt=1,
    )
    assert facts is not None and facts["omission_gate"] == "fails"
    assert receipt_signals({PROVENANCE_KEY: facts}) == ((), (LIMITATION_OMISSION,))


def test_a_receipt_of_a_job_that_did_not_fail_says_nothing() -> None:
    facts = _facts("job-succeeded")
    assert facts is not None and facts["job_status"] == "success"
    assert receipt_signals({PROVENANCE_KEY: facts}) == ((), ())


@pytest.mark.asyncio
async def test_without_a_receipt_the_trace_is_the_one_of_before() -> None:
    """No block, an unreadable block and a succeeded job's block change nothing."""
    plain = await _classify(PYTEST_LOG, None)
    broken = dict(_facts("test-phase-failed") or {})
    broken["failure_kind"] = "free text"
    for facts in (broken, _facts("job-succeeded")):
        assert await _classify(PYTEST_LOG, facts) == plain


@pytest.mark.asyncio
async def test_the_receipt_is_no_part_of_the_failure_fingerprint() -> None:
    """One failure seen with a receipt (pull request) and without (nightly)."""
    with_receipt = await _classify(PYTEST_LOG, _facts("test-phase-failed"))
    without = await _classify(PYTEST_LOG, None)
    assert with_receipt.category == without.category
    assert with_receipt.failure_fingerprint == without.failure_fingerprint
    assert with_receipt.classification_id != without.classification_id

"""Gates and services that end a job in words of their own (ADR-RESOLVER-033).

Every line is synthetic: the form is what the gate prints, the values are made up.
"""

from __future__ import annotations

import dataclasses

import pytest

from l9_debt_resolver.acquisition.core_receipt import PROVENANCE_KEY
from l9_debt_resolver.classification.engine import (
    ELIGIBILITY_NOT_RAISED,
    TIME_LIMIT_REACHED,
    RootCauseClassifier,
)
from l9_debt_resolver.classification.models import ClassificationTrace
from l9_debt_resolver.classification.rules import GATE_RULES, RULES
from tests.classification.test_core_receipt import _facts
from tests.classification.test_engine import correlation
from tests.classification.test_noise import _bundle, _classify, _signals

T = "2026-12-30T10:00:00.0000000Z "
EXIT = f"{T}##[error]Process completed with exit code 1.\n"
ECHO = f"{T}\x1b[36;1m"
RECORD = (
    f"{T}UNKNOWN_SCRIPT\n{T}heavy=false\n{T}suite_pass=false\n"
    f"{T}selected_suite=none\n{T}receipt=static\n"
)

RECOGNISED = [
    (
        "code_scanning_gate",
        "security_failure",
        "##[error]2 result(s) at error / high or above on the changed lines; each is "
        "annotated at its file and line",
    ),
    (
        "secret_scan_gate",
        "security_failure",
        "##[error]1 secret(s) in abc1234..def5678; each is annotated at its file and "
        "line",
    ),
    (
        "dependency_audit_gate",
        "security_failure",
        "##[error]3 known vulnerability(ies) in the locked dependencies; each is "
        "annotated",
    ),
    (
        "action_pin_gate",
        "configuration",
        "##[error]floating ref 'v9' on 'example/action'; pin it by full 40-character "
        "commit SHA",
    ),
    (
        "git_access_refused",
        "infrastructure",
        "##[error]fatal: could not read Username for 'https://github.com': terminal "
        "prompts disabled",
    ),
    (
        "git_access_refused",
        "infrastructure",
        "some-tool: error: git ls-remote --tags origin failed (128): fatal: could not "
        "read Username for 'https://github.com': terminal prompts disabled",
    ),
    (
        "git_access_refused",
        "infrastructure",
        "remote: Write access to repository not granted.\n"
        f"{T}fatal: unable to access 'https://github.com/example/example/': The "
        "requested URL returned error: 403",
    ),
    (
        "service_rate_limit",
        "infrastructure",
        "gh: You have exceeded a secondary rate limit. Please wait a few minutes",
    ),
    (
        "service_rate_limit",
        "infrastructure",
        "You have exceeded a secondary rate limit. Please wait a few minutes",
    ),
    (
        "service_rate_limit",
        "infrastructure",
        '{"message":"API rate limit already exceeded for user ID 1."}',
    ),
    (
        "service_rate_limit",
        "infrastructure",
        "##[error]GraphQL: API rate limit already exceeded for user ID 1.",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("stamp", [T, ""])
@pytest.mark.parametrize(("rule", "category", "line"), RECOGNISED)
async def test_a_gate_s_own_words_are_recognised(
    rule: str, category: str, line: str, stamp: str
) -> None:
    trace = await _classify(f"{stamp}{line}\n{EXIT}", "Run the gate")
    assert trace.category == category
    assert trace.confidence == 0.7
    assert _signals(trace) == {rule}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "log",
    [
        RECORD + EXIT,
        # stderr lands between the record's lines, or after them.
        RECORD.replace(
            f"{T}receipt", f"{T}FULL_PYTEST pytest with no paths\n{T}receipt"
        )
        + EXIT,
        RECORD + f"{T}FULL_PYTEST pytest with no paths\n" * 5 + EXIT,
        (RECORD + EXIT).replace("\n", "\r\n"),
    ],
)
async def test_a_refused_test_command_is_configuration(log: str) -> None:
    trace = await _classify(log, "Judge pull-request test expense")
    assert trace.category == "configuration"
    assert _signals(trace) == {"test_expense_judge"}


NOT_RECOGNISED = [
    # The judge accepted the repository and a later step failed.
    RECORD + f"{T}##[group]Run make check\n{T}##[endgroup]\n" + EXIT,
    # A script that the runner echoes before it runs.
    f'{ECHO}echo "::error::$n secret(s) in $range; each is annotated"\n' + EXIT,
    f"{ECHO}# Content creation is rate limited.\n" + EXIT,
    # A test id or a passing line that quotes the words.
    f"{T}tests/test_a.py::test_waits[secondary rate limit] \n" + EXIT,
    f"{T}[gw0] PASSED tests/test_a.py::test_waits[API rate limit hit (HTTP 403)]\n"
    + EXIT,
    f"{T}note: requests are rate limited to ten a minute\n" + EXIT,
    # An error annotation with the loose words, and no more of the message.
    f"{T}##[error]This route handler performs a database access, but is not "
    "rate-limited.\n" + EXIT,
    f"{T}##[error]the registry rate limited this request\n" + EXIT,
    f"{T}##[error]no secondary rate limit is configured\n" + EXIT,
    f"{T}##[error]the API rate limit test did not finish\n" + EXIT,
    f"{T}##[error]2 secret(s) in environment example have expired\n" + EXIT,
    f"{T}##[error]2 secret(s) in environment example have expired; renew them\n" + EXIT,
    # An ordinary refusal or an empty answer is not one of these.
    f"{T}##[error]HTTP 404: Not Found\n" + EXIT,
    f"{T}fatal: repository 'https://github.com/example/example/' not found\n" + EXIT,
    f"{T}The requested URL returned error: 403\n" + EXIT,
    # No finding count, so nothing was found.
    f"{T}##[error]no result(s) at error / high or above on the changed lines\n" + EXIT,
    f"{T}- CodeQL: findings: 0 result(s) at error / high or above\n" + EXIT,
    EXIT,
]


@pytest.mark.asyncio
@pytest.mark.parametrize("log", NOT_RECOGNISED)
async def test_near_misses_stay_unsupported(log: str) -> None:
    trace = await _classify(log, "Run the gate")
    assert trace.category == "unsupported"
    assert "no supported root-cause signal was detected" in trace.limitations


TOOL_LOGS = [
    ("1 failed, 3 passed in 0.10s", "test_failure"),
    ("ModuleNotFoundError: No module named 'example'", "dependency"),
    ("src/a.py:1:1: F401 unused import", "lint_failure"),
    ("API rate limit exceeded for user ID 1", "infrastructure"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("rule", "_category", "line"), RECOGNISED)
@pytest.mark.parametrize(("tool", "category"), TOOL_LOGS)
async def test_what_a_tool_signature_recognises_is_unchanged(
    tool: str, category: str, rule: str, _category: str, line: str
) -> None:
    """The gate rules are read only where nothing else matched: same category, signals,
    confidence, eligibility and fingerprint as before them."""
    log = f"{T}{tool}\n{T}{line}\n{EXIT}"
    trace = await _classify(log, "Run tests")
    before = await RootCauseClassifier()._classify(
        bundle=_bundle(log, "Run tests"), correlation=correlation(), structured=False
    )
    assert trace.category == category
    assert trace.failure_fingerprint == before.failure_fingerprint
    assert trace.matched_signals == before.matched_signals
    assert (trace.confidence, trace.remediation_eligibility) == (
        before.confidence,
        before.remediation_eligibility,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("rule", "category", "line"), RECOGNISED)
async def test_a_gate_rule_never_raises_eligibility(
    rule: str, category: str, line: str
) -> None:
    trace = await _classify(f"{T}{line}\n{EXIT}", "Run the gate")
    assert trace.remediation_eligibility == "unsupported"
    assert (ELIGIBILITY_NOT_RAISED in trace.limitations) is (
        category != "infrastructure"
    )


@pytest.mark.asyncio
async def test_a_credential_gate_is_still_read_first() -> None:
    line = RECOGNISED[4][2]
    trace = await _classify(f"{T}{line}\n{EXIT}", "Require the read credential")
    assert trace.category == "infrastructure"
    assert _signals(trace) == {"credential_precondition"}


@pytest.mark.asyncio
async def test_two_gates_of_different_kinds_choose_none() -> None:
    log = "".join(f"{T}{RECOGNISED[index][2]}\n" for index in (0, 3)) + EXIT
    trace = await _classify(log, "Run the gate")
    assert trace.category == "unsupported"
    assert any(
        "configuration, security_failure tie" in item for item in trace.limitations
    )


STOP = (
    f"{T}##[error]phase test-fast: `make test-fast` exceeded "
    "pr_test_budget_seconds=120 (measured 121.0 s); the last lines follow\n"
)


@pytest.mark.asyncio
async def test_the_causes_that_were_not_chosen_are_named() -> None:
    missing = f"{T}E   ModuleNotFoundError: No module named 'example'\n"
    trace = await _classify(missing + STOP + EXIT, "Enforce")
    assert trace.category == "dependency"
    assert trace.limitations == (TIME_LIMIT_REACHED,)
    both = f"{T}FAILED tests/test_a.py::test_b\n{T}AssertionError: x\n"
    trace = await _classify(missing + both + EXIT, "Enforce")
    assert trace.category == "test_failure"
    assert trace.limitations == (
        "the failed log also carries signals for: dependency; one category is chosen "
        "per event",
    )


@pytest.mark.asyncio
async def test_a_time_limit_alone_names_no_category() -> None:
    trace = await _classify(STOP + EXIT, "Enforce")
    assert trace.category == "unsupported"
    assert TIME_LIMIT_REACHED in trace.limitations
    echoed = await _classify(
        f"{ECHO}phase x: y exceeded pr_test_budget_seconds=1\n", "E"
    )
    assert TIME_LIMIT_REACHED not in echoed.limitations


def test_the_rules_stay_in_the_existing_categories() -> None:
    known = {rule.category for rule in RULES}
    assert {rule.category for rule in GATE_RULES} <= known
    names = [rule.name for rule in (*RULES, *GATE_RULES)]
    assert len(names) == len(set(names))


async def _with_receipt(log: str, receipt: str) -> ClassificationTrace:
    value = _bundle(log, "Run the gate")
    facts = _facts(receipt)
    assert facts is not None
    provenance = {**value.evidence.artifact_provenance, PROVENANCE_KEY: facts}
    evidence = dataclasses.replace(value.evidence, artifact_provenance=provenance)
    return await RootCauseClassifier().classify(
        bundle=dataclasses.replace(value, evidence=evidence), correlation=correlation()
    )


#: Each receipt gives a category, or two that tie.
CLASSIFYING = [
    "validate-phase-failed",
    "validate-phase-tests-failed",
    "setup-phase-failed",
    "check-phase-failed",
    "test-phase-failed",
    "failure-kind-contract",
    "failure-kind-infrastructure",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("receipt", CLASSIFYING)
@pytest.mark.parametrize(("rule", "_category", "line"), RECOGNISED)
async def test_a_job_its_receipt_classifies_is_unchanged(
    rule: str, _category: str, line: str, receipt: str
) -> None:
    """The fingerprint is made of the signals, so not one may be added."""
    trace = await _with_receipt(f"{T}{line}\n{EXIT}", receipt)
    before = await _with_receipt(f"{T}nothing known\n{EXIT}", receipt)
    assert rule not in _signals(trace)
    assert trace == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "receipt", ["all-phases-passed-job-failed", "ceiling-stop-job-failed"]
)
async def test_a_receipt_without_a_category_leaves_the_gate_to_decide(
    receipt: str,
) -> None:
    rule, category, line = RECOGNISED[0]
    trace = await _with_receipt(f"{T}{line}\n{EXIT}", receipt)
    assert trace.category == category
    assert _signals(trace) == {rule}


@pytest.mark.asyncio
async def test_a_finding_about_a_missing_rate_limit_is_a_security_failure() -> None:
    finding = (
        f"{T}##[error]This route handler performs a database access, but is not "
        "rate-limited.\n"
    )
    trace = await _classify(f"{finding}{T}{RECOGNISED[0][2]}\n{EXIT}", "Run the gate")
    assert trace.category == "security_failure"
    assert _signals(trace) == {"code_scanning_gate"}


SURVIVABLE = [item for item in RECOGNISED if item[1] == "infrastructure"]
NEXT = f"{T}##[group]Run make report\n{T}##[endgroup]\n"


@pytest.mark.asyncio
@pytest.mark.parametrize(("rule", "_category", "line"), SURVIVABLE)
async def test_a_refusal_the_job_survived_is_not_its_cause(
    rule: str, _category: str, line: str
) -> None:
    trace = await _classify(f"{T}{line}\n{NEXT}{EXIT}", "Run the report")
    assert trace.category == "unsupported"
    assert not _signals(trace)
    passed = EXIT.replace("code 1", "code 0")
    assert not _signals(await _classify(f"{T}{line}\n{passed}", "Run the report"))


@pytest.mark.asyncio
async def test_a_refused_checkout_fails_its_step_after_its_own_clean_up() -> None:
    line = RECOGNISED[4][2]
    clean_up = f"{T}##[group]Removing auth\n" + f"{T}[command]git config\n" * 40
    log = (
        f"{T}{line}\n{clean_up}{T}##[endgroup]\n"
        f"{T}##[error]The process '/usr/bin/git' failed with exit code 128\n{NEXT}"
    )
    assert _signals(await _classify(log, "Checkout")) == {"git_access_refused"}

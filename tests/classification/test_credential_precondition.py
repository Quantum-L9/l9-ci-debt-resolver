"""The one precondition rule: a required credential was absent (RES-RECEIPT-CLASSIFY).

The two positive step names are the failed steps of the first record-only
harvest of pull-request failures (2026-12-29). The log lines are synthetic.
"""

from __future__ import annotations

import pytest

from l9_debt_resolver.classification.engine import RootCauseClassifier
from l9_debt_resolver.classification.rules import CREDENTIAL_PRECONDITION
from l9_debt_resolver.feedback.builder import _confidence_bucket
from tests.classification.test_engine import correlation
from tests.classification.test_noise import _bundle, _classify

EXIT = "##[error]Process completed with exit code 1.\n"
PLAIN = "Run python scripts/proof.py\n" + EXIT
HARVEST_STEPS = [
    "Require the private-read credential",
    "Decide whether the proof can run (GH_TOKEN present, else fail)",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("step", HARVEST_STEPS)
async def test_a_failed_credential_gate_step_is_infrastructure(step: str) -> None:
    before = await _classify(PLAIN, "Run the proof")
    assert (before.category, _confidence_bucket(before.confidence)) == (
        "unsupported",
        "low",
    )
    trace = await _classify(PLAIN, step)
    assert (trace.category, _confidence_bucket(trace.confidence)) == (
        "infrastructure",
        "medium",
    )
    assert trace.remediation_eligibility == "unsupported"
    assert [
        (signal.signal, signal.source)
        for signal in trace.matched_signals
        if signal.category == "infrastructure"
    ] == [("credential_precondition", "failed_step")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "line",
    [
        "##[error]The private-read credential is not set.",
        "2026-12-29T10:00:00.0000000Z ##[error]GH_TOKEN is not present; cannot run",
        "##[error]L9_PRIVATE_READ_TOKEN is empty",
        "::error::secret READ_PAT is not available to Dependabot",
        "::error title=precondition::missing private-read credential",
        "##[error]no token for the cross-repository read",
    ],
)
async def test_an_error_annotation_naming_an_absent_credential_is_infrastructure(
    line: str,
) -> None:
    trace = await _classify(line + "\n" + EXIT, "Run the proof")
    assert trace.category == "infrastructure"
    assert ("credential_precondition", "failed_log") in {
        (signal.signal, signal.source) for signal in trace.matched_signals
    }


NEAR_MISSES = [
    # A failing unit test whose assertion text mentions a missing token.
    (
        "Run tests",
        "FAILED tests/test_auth.py::test_refresh - AssertionError: token missing\n"
        "1 failed, 12 passed\n" + EXIT,
        "test_failure",
    ),
    # The same text raised as an error annotation by a pytest plugin.
    (
        "Run tests",
        "##[error]tests/test_auth.py::test_refresh AssertionError: token missing\n"
        "FAILED tests/test_auth.py::test_refresh - AssertionError: token missing\n"
        + EXIT,
        "test_failure",
    ),
    # A step named like a gate, but the job ran its tests and they failed.
    (
        "Require the private-read credential",
        "E   AssertionError: expected the secret to be present\n1 failed\n" + EXIT,
        "test_failure",
    ),
    # Ordinary output about tokens, outside any error annotation.
    (
        "Run the proof",
        "warning: token missing, continuing unauthenticated\n" + EXIT,
        "unsupported",
    ),
    ("Run the proof", "the credential is not set in this fork\n" + EXIT, "unsupported"),
    # An error annotation that names no absence.
    (
        "Run the proof",
        "##[error]token refresh returned HTTP 500\n" + EXIT,
        "unsupported",
    ),
    # Step names that mention a credential but are no gate, or a gate but no credential.
    ("Test token refresh", PLAIN, "unsupported"),
    ("Rotate the deploy secret", PLAIN, "unsupported"),
    ("Require a clean worktree", PLAIN, "unsupported"),
    ("Tokenize the corpus (required)", PLAIN, "unsupported"),
    # A lint failure whose message mentions a missing secret.
    (
        "Lint",
        "src/a.py:8:19: S105 Possible hardcoded secret missing a noqa\nFound 1 error.\n"
        + EXIT,
        "lint_failure",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("step", "log", "category"), NEAR_MISSES)
async def test_near_misses_are_not_a_credential_precondition(
    step: str, log: str, category: str
) -> None:
    trace = await _classify(log, step)
    assert trace.category == category
    assert "credential_precondition" not in {
        signal.signal for signal in trace.matched_signals
    }


def test_it_is_one_rule() -> None:
    assert CREDENTIAL_PRECONDITION.name == "credential_precondition"
    assert CREDENTIAL_PRECONDITION.category == "infrastructure"


@pytest.mark.asyncio
@pytest.mark.parametrize("step", HARVEST_STEPS)
async def test_the_credential_rule_never_changes_eligibility(step: str) -> None:
    """Without the rule the same bundle is `unsupported`; so it stays."""
    classifier = RootCauseClassifier()
    value = _bundle(PLAIN, step)
    with_rule = await classifier.classify(bundle=value, correlation=correlation())
    without = await classifier._classify(
        bundle=value, correlation=correlation(), structured=False
    )
    assert "credential_precondition" not in {
        signal.signal for signal in without.matched_signals
    }
    assert with_rule.remediation_eligibility == without.remediation_eligibility
    assert with_rule.remediation_eligibility == "unsupported"

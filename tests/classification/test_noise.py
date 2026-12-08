"""RES-CLASSIFY-NOISE: classification is not driven by log noise.

The fixture is an excerpt of a real failed job log (Quantum-L9/l9-ci-core run
47301120016, job 144932703045), redacted with the resolver's own
``LogRedactor``. Its provenance file records the source log sha256 and the
excerpted line ranges. The real failure is a code-scanning ratchet, which no
rule recognises, so the correct outcome is ``unsupported``, not the
``compilation`` label that ``if-no-files-found: error`` plus a timestamp and
``sha256`` hash tokens used to produce.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest

from l9_debt_resolver.classification.engine import RootCauseClassifier
from l9_debt_resolver.classification.models import ClassificationTrace
from l9_debt_resolver.classification.rules import RULES, ClassificationRule
from l9_debt_resolver.correlation.models import EvidenceBundle
from tests.classification.test_engine import correlation
from tests.correlation.test_service import bundle

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "classification"
RATCHET_LOG = FIXTURES / "run-47301120016-job-144932703045.log"
RATCHET_PROVENANCE = FIXTURES / "run-47301120016-job-144932703045.provenance.json"
RATCHET_STEP = "Update the nightly findings issue and apply the ratchet"


def _rule(name: str) -> ClassificationRule:
    return next(rule for rule in RULES if rule.name == name)


def _bundle(log: str, failed_command: str | None) -> EvidenceBundle:
    value = bundle()
    return dataclasses.replace(
        value,
        evidence=dataclasses.replace(value.evidence, failed_command=failed_command),
        redacted_log=log,
    )


async def _classify(log: str, failed_command: str | None = None) -> ClassificationTrace:
    return await RootCauseClassifier().classify(
        bundle=_bundle(log, failed_command),
        correlation=correlation(),
    )


def _signals(trace: ClassificationTrace) -> set[str]:
    return {signal.signal for signal in trace.matched_signals}


def test_ratchet_fixture_matches_its_provenance() -> None:
    provenance = json.loads(RATCHET_PROVENANCE.read_text(encoding="utf-8"))
    body = RATCHET_LOG.read_bytes()
    assert hashlib.sha256(body).hexdigest() == provenance["fixture_sha256"]
    assert provenance["source"]["run_id"] == "47301120016"
    assert provenance["source"]["job_id"] == "144932703045"
    assert provenance["source"]["failed_step"] == RATCHET_STEP


@pytest.mark.asyncio
async def test_real_ratchet_failure_is_not_classified_as_compilation() -> None:
    log = RATCHET_LOG.read_text(encoding="utf-8")
    trace = await _classify(log, failed_command=RATCHET_STEP)
    assert trace.category == "unsupported"
    assert trace.category != "compilation"
    assert trace.remediation_eligibility == "unsupported"
    assert trace.confidence == 0.0
    assert "compiler_error" not in _signals(trace)
    assert "ruff_failure" not in _signals(trace)
    assert "no supported root-cause signal was detected" in trace.limitations


def test_compiler_error_does_not_cross_a_line_boundary() -> None:
    pattern = _rule("compiler_error").pattern
    log = (
        "2026-12-04T08:51:58.5900911Z   if-no-files-found: error\n"
        "2026-12-04T08:51:58.5901089Z   retention-days: 14\n"
    )
    assert pattern.search(log) is None
    assert pattern.search("error\n2026") is None
    assert pattern.search("error\r\n12345") is None


def test_compiler_error_ignores_actions_input_echo() -> None:
    pattern = _rule("compiler_error").pattern
    echo = (
        "2026-12-04T08:53:41.2572163Z ##[group]Run actions/upload-artifact@v4\n"
        "2026-12-04T08:53:41.2572602Z with:\n"
        "2026-12-04T08:53:41.2572805Z   name: bandit\n"
        "2026-12-04T08:53:41.2573263Z   if-no-files-found: error\n"
        "2026-12-04T08:53:41.2573450Z   retention-days: 30\n"
        "2026-12-04T08:53:41.2573802Z   overwrite: false\n"
        "2026-12-04T08:53:41.2573900Z ##[endgroup]\n"
    )
    assert pattern.search(echo) is None
    assert pattern.search("if-no-files-found: error 2026-12-04T08:51:58Z") is None


@pytest.mark.parametrize(
    "line",
    [
        "src/main.cpp(10): error C2065: 'x': undeclared identifier",
        "Program.cs(3,1): error CS0103: The name 'y' does not exist",
        "main.c:1:10: fatal error: missing.h: No such file or directory",
        'error: could not compile `crate` (bin "crate") due to 1 previous error',
        "2026-12-04T08:51:58.5900911Z compilation failed",
    ],
)
def test_compiler_error_still_matches_real_compiler_output(line: str) -> None:
    assert _rule("compiler_error").pattern.search(line) is not None


@pytest.mark.parametrize(
    "line",
    [
        (
            "install-semgrep: semgrep 1.186.0 installed "
            "(sha256:9859707cb487949d594086ff37fa9e60a5c3c9cd7dc31cf57a9de1f11a357f8f)"
        ),
        (
            "SHA256 digest of uploaded artifact zip is "
            "049a4f2b297c9932ca779b75be9ca18c32d67ff2394515f8449496ea92435267"
        ),
        (
            "image@sha256:"
            "17abac7ef72e7a1aaccd89892f7e2e62c9919d27473defe772be04ad78400ac2 pinned"
        ),
        "Downloading cffi-2.1.1-cp312-cp312-manylinux2014_x86_64.whl (221 kB)",
        "(node:2475) [DEP0040] DeprecationWarning: The `punycode` module",
        (
            "commit e59d14cb153bb84a08267ff907baf1a95772092d "
            "md5 d41d8cd98f00b204e9800998ecf8427e"
        ),
    ],
)
def test_ruff_does_not_match_hash_or_hex_tokens(line: str) -> None:
    assert _rule("ruff_failure").pattern.search(line) is None


@pytest.mark.asyncio
async def test_sha256_log_without_ruff_output_is_not_lint() -> None:
    log = (
        "2026-12-04T08:51:36.7678804Z install-biome: installed from locks/biome.json "
        "(sha256:17abac7ef72e7a1aaccd89892f7e2e62c9919d27473defe772be04ad78400ac2)\n"
        "2026-12-04T08:54:57.1373537Z ##[error]Process completed with exit code 1.\n"
    )
    trace = await _classify(log)
    assert trace.category == "unsupported"
    assert "ruff_failure" not in _signals(trace)


@pytest.mark.parametrize(
    "log",
    [
        # Concise format (ruff tutorial): path:line:col: CODE message.
        "src/numbers/calculate.py:5:80: E501 Line too long (90 > 79)\nFound 1 error.\n",
        # Full format before ruff 0.12, with the fixable marker.
        "src/numbers/calculate.py:1:1: UP035 [*] Import from `collections.abc`\n",
        # Full format since ruff 0.12: location moved to a `-->` line.
        "F401 [*] `pathlib` imported but unused\n  --> unused.py:8:19\n",
        # Same, as GitHub Actions prints it with a timestamp on each line.
        (
            "2026-12-04T08:51:58.1Z F401 [*] `os` imported but unused\n"
            "2026-12-04T08:51:58.2Z  --> src/app.py:1:8\n"
        ),
        # Summary only, after --fix.
        "2026-12-04T08:51:58.3Z Found 3 errors (3 fixed, 0 remaining).\n",
    ],
)
def test_ruff_still_matches_documented_output(log: str) -> None:
    assert _rule("ruff_failure").pattern.search(log) is not None


@pytest.mark.asyncio
async def test_real_ruff_failure_classifies_as_lint() -> None:
    log = (
        "2026-12-04T08:51:58.1Z src/app.py:1:8: F401 [*] `os` imported but unused\n"
        "2026-12-04T08:51:58.2Z Found 1 error.\n"
        "2026-12-04T08:51:58.3Z ##[error]Process completed with exit code 1.\n"
    )
    trace = await _classify(log, failed_command="ruff check .")
    assert trace.category == "lint_failure"
    assert "ruff_failure" in _signals(trace)


@pytest.mark.asyncio
async def test_real_compiler_error_classifies_as_compilation() -> None:
    log = (
        "src/main.cpp(10): error C2065: 'x': undeclared identifier\n"
        "##[error]Process completed with exit code 1.\n"
    )
    trace = await _classify(log, failed_command="cmake --build build")
    assert trace.category == "compilation"
    assert "compiler_error" in _signals(trace)


@pytest.mark.asyncio
async def test_equal_score_tie_is_ambiguous_not_alphabetical() -> None:
    log = (
        "src/main.cpp(10): error C2065: 'x': undeclared identifier\n"
        "src/app.py:1:8: F401 [*] `os` imported but unused\n"
    )
    trace = await _classify(log)
    assert trace.category == "unsupported"
    assert trace.remediation_eligibility == "unsupported"
    categories = {signal.category for signal in trace.matched_signals}
    assert {"compilation", "lint_failure"} <= categories
    assert {"compiler_error", "ruff_failure"} <= _signals(trace)
    assert trace.confidence < 0.45
    ambiguity = [item for item in trace.limitations if item.startswith("ambiguous")]
    assert len(ambiguity) == 1
    assert "compilation" in ambiguity[0]
    assert "lint_failure" in ambiguity[0]


@pytest.mark.asyncio
async def test_unequal_scores_still_pick_the_stronger_category() -> None:
    log = (
        "src/main.cpp(10): error C2065: 'x': undeclared identifier\n"
        "src/app.py:1:8: F401 [*] `os` imported but unused\n"
    )
    trace = await _classify(log, failed_command="ruff check .")
    assert trace.category == "lint_failure"
    assert not any(item.startswith("ambiguous") for item in trace.limitations)


@pytest.mark.asyncio
async def test_generic_exit_code_alone_is_unsupported() -> None:
    log = (
        "2026-12-04T08:54:57.1215990Z ##[error]step failed\n"
        "2026-12-04T08:54:57.1373537Z ##[error]Process completed with exit code 1.\n"
    )
    trace = await _classify(log, failed_command=RATCHET_STEP)
    assert trace.category == "unsupported"
    assert trace.matched_signals == ()
    assert trace.confidence == 0.0


# --- Auditor findings (independent audit of PR #91 at 73d458ed) -------------
# The established `typescript_compile` rule (category `type_failure`) owns the
# TypeScript compiler diagnostic `error TS<nnnn>:`. A lone, real `tsc` error is
# a type-check positive and must classify `type_failure`. At base 77552d38 it
# was `lint_failure` (the old ruff pattern read `TS2304` as a rule code: D-C
# noise). At this head the widened `compiler_error` prefix `[A-Z]{1,3}` matches
# `TS2304`, so the line ties compilation/type_failure and classifies
# `unsupported`: the real positive still does not classify.

AUDIT_TSC_ERROR = "src/app.ts(3,7): error TS2304: Cannot find name 'foo'.\n"


def test_audit_compiler_error_does_not_claim_a_typescript_diagnostic() -> None:
    assert _rule("compiler_error").pattern.search(AUDIT_TSC_ERROR) is None


@pytest.mark.asyncio
async def test_audit_real_tsc_error_classifies_as_type_failure() -> None:
    trace = await _classify(
        AUDIT_TSC_ERROR + "##[error]Process completed with exit code 2.\n"
    )
    assert "typescript_compile" in _signals(trace)
    assert trace.category == "type_failure"
    assert not any(item.startswith("ambiguous") for item in trace.limitations)

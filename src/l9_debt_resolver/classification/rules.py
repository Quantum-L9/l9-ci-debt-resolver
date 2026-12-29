from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ClassificationRule:
    name: str
    category: str
    weight: float
    pattern: re.Pattern[str]


RULES = (
    ClassificationRule(
        "pytest_failure",
        "test_failure",
        0.45,
        re.compile(
            r"(?im)(?:=+\s+FAILURES\s+=+|"
            r"\bFAILED\s+.+::.+|"
            r"\b\d+\s+failed(?:,\s+\d+\s+passed)?)"
        ),
    ),
    ClassificationRule(
        "jest_failure",
        "test_failure",
        0.45,
        re.compile(
            r"(?im)(?:Test Suites:\s+\d+\s+failed|"
            r"Tests:\s+\d+\s+failed)"
        ),
    ),
    ClassificationRule(
        "generic_assertion_failure",
        "test_failure",
        0.30,
        re.compile(
            r"(?im)(?:AssertionError|assertion failed|"
            r"expected .+ (?:to equal|but was))"
        ),
    ),
    ClassificationRule(
        "python_syntax_error",
        "compilation",
        0.45,
        re.compile(
            r"(?im)(?:SyntaxError:|IndentationError:|"
            r"TabError:)"
        ),
    ),
    ClassificationRule(
        "compiler_error",
        "compilation",
        0.45,
        # A compiler diagnostic code is a letter prefix plus digits on the
        # same line as `error` (MSVC `error C2065`, C# `error CS0103`).
        # `[ \t]` and the case-sensitive prefix keep a GitHub Actions input
        # echo (`if-no-files-found: error`) from reaching the next line's
        # timestamp year (`2026-12-04T...`). `TS<nnnn>` is excluded: the
        # TypeScript compiler diagnostic belongs to `typescript_compile`.
        re.compile(
            r"(?im)(?:\berror[ \t]+(?-i:(?!TS\d)[A-Z]{1,3}\d{3,5})\b|"
            r"\bfatal error:|"
            r"\bcompilation failed\b|"
            r"\bcould not compile\b)"
        ),
    ),
    ClassificationRule(
        "typescript_compile", "type_failure", 0.45, re.compile(r"(?im)\berror TS\d{4}:")
    ),
    ClassificationRule(
        "mypy_failure",
        "type_failure",
        0.45,
        re.compile(
            r"(?im)(?:\berror:\s+.+\s+\[[a-z0-9-]+\]|"
            r"Found \d+ errors? in \d+ files?)"
        ),
    ),
    ClassificationRule(
        "pyright_failure",
        "type_failure",
        0.45,
        re.compile(r"(?im)\b\d+\s+errors?,\s+\d+\s+warnings?"),
    ),
    ClassificationRule(
        "ruff_failure",
        "lint_failure",
        0.45,
        # Ruff's documented output shapes only, case-sensitive so a hash
        # token such as `sha256` is never read as a rule code:
        #   concise, and full before 0.12: `path.py:8:19: F401 [*] message`
        #   full since 0.12:               `F401 [*] message`
        #                                  `  --> path.py:8:19`
        #   summary:                       `Found 3 errors.`
        #                                  `Found 3 errors (3 fixed, 0 remaining).`
        # A GitHub Actions timestamp may prefix each line.
        re.compile(
            r"(?m)(?:"
            r"[^\s:]+\.(?:py|pyi|ipynb):\d+:\d+:[ \t]+[A-Z]{1,4}\d{1,4}\b"
            r"|"
            r"(?:^|[ \t])[A-Z]{1,4}\d{1,4}(?:[ \t]\[\*\])?[ \t]+\S[^\n]*\n"
            r"(?:\S+Z)?[ \t]*-->[ \t]+[^\s:]+\.(?:py|pyi|ipynb):\d+:\d+"
            r"|"
            r"(?:^|[ \t])Found \d+ errors?"
            r"(?: \(\d+ fixed, \d+ remaining\))?\.[ \t]*$"
            r")"
        ),
    ),
    ClassificationRule(
        "eslint_failure",
        "lint_failure",
        0.45,
        re.compile(
            r"(?im)(?:\b\d+\s+problems?\s+"
            r"\(\d+\s+errors?|"
            r"\beslint\b.+\berror\b)"
        ),
    ),
    ClassificationRule(
        "dependency_not_found",
        "dependency",
        0.45,
        re.compile(
            r"(?im)(?:ModuleNotFoundError:|"
            r"Cannot find module|"
            r"package .+ is not in GOROOT|"
            r"could not find .+ in registry|"
            r"failed to resolve dependency)"
        ),
    ),
    ClassificationRule(
        "dependency_version_conflict",
        "dependency",
        0.45,
        re.compile(
            r"(?im)(?:ResolutionImpossible|"
            r"version solving failed|"
            r"dependency conflict|"
            r"conflicting dependencies)"
        ),
    ),
    ClassificationRule(
        "configuration_parse",
        "configuration",
        0.45,
        re.compile(
            r"(?im)(?:invalid configuration|"
            r"configuration error|"
            r"failed to parse .+\.(?:ya?ml|toml|json)|"
            r"unknown configuration key)"
        ),
    ),
    ClassificationRule(
        "generated_drift",
        "generated_file_drift",
        0.45,
        re.compile(
            r"(?im)(?:generated files? (?:are )?out of date|"
            r"run .+generate|"
            r"code generation produced changes|"
            r"generated output differs)"
        ),
    ),
    ClassificationRule(
        "security_scanner",
        "security_failure",
        0.45,
        re.compile(
            r"(?im)(?:critical vulnerability|"
            r"high severity vulnerability|"
            r"security scan failed|"
            r"secret detected|"
            r"policy violation)"
        ),
    ),
    ClassificationRule(
        "runner_infrastructure",
        "infrastructure",
        0.45,
        re.compile(
            r"(?im)(?:The hosted runner lost communication|"
            r"No space left on device|"
            r"runner was terminated|"
            r"service unavailable|"
            r"connection reset by peer|"
            r"network is unreachable|"
            r"rate limit exceeded)"
        ),
    ),
)


@dataclass(frozen=True)
class PreconditionRule:
    """A job that stopped at a gate before doing its work (RES-RECEIPT-CLASSIFY).

    One rule, not a phrase list. It fires only when the failed log carries no
    tool signature at all (no rule of `RULES` matches: the job ran nothing that
    could fail on the change) and one of two anchors names the gate:

    * `step`: the failed step GitHub reports is itself named as a credential
      gate (a credential noun and a gate word);
    * `annotation`: a GitHub Actions error annotation line (`##[error]` or
      `::error`) says a credential is absent.

    Ordinary output cannot match: text outside an error annotation is never
    read, and a log in which any tool reported a failure is excluded whole.
    """

    name: str
    category: str
    weight: float
    step: re.Pattern[str]
    annotation: re.Pattern[str]


_CREDENTIAL_NOUN = (
    r"(?:\b(?:credentials?|tokens?|secrets?)\b"
    r"|\b[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*_(?:TOKEN|SECRET|KEY|PAT)\b)"
)
_ABSENT = (
    r"(?:\b(?:is|are|was|were)?[ \t]*not[ \t]+"
    r"(?:set|present|available|configured|provided|defined)\b"
    r"|\b(?:absent|missing|unset|empty|unavailable)\b)"
)

#: A required credential or token was absent before the job did its work. It
#: says nothing about the change, so it is `infrastructure`.
CREDENTIAL_PRECONDITION = PreconditionRule(
    name="credential_precondition",
    category="infrastructure",
    weight=0.70,
    step=re.compile(
        rf"(?i)^(?=.*{_CREDENTIAL_NOUN})"
        r"(?=.*\b(?:requires?|required|present|absent|missing|available|"
        r"unavailable)\b)"
    ),
    annotation=re.compile(
        r"(?im)^(?:\S+Z[ \t]+)?(?:##\[error\]|::error(?:[ \t][^\n:]*)?::)"
        rf"(?:[^\n]*?{_CREDENTIAL_NOUN}[^\n]*?{_ABSENT}"
        r"|[^\n]*?\b(?:missing|absent|no|without)[ \t]+(?:[\w-]+[ \t]+){0,3}"
        rf"{_CREDENTIAL_NOUN})"
    ),
)

COMMAND_RULES = (
    (
        re.compile(r"(?i)\bpytest\b"),
        "test_failure",
    ),
    (
        re.compile(r"(?i)\b(?:jest|vitest|mocha)\b"),
        "test_failure",
    ),
    (
        re.compile(r"(?i)\b(?:ruff|flake8|pylint|eslint)\b"),
        "lint_failure",
    ),
    (
        re.compile(r"(?i)\b(?:mypy|pyright|tsc)\b"),
        "type_failure",
    ),
    (
        re.compile(r"(?i)\b(?:cargo build|go build|javac|gradle compile)\b"),
        "compilation",
    ),
    (
        re.compile(
            r"(?i)\b(?:pip install|npm install|npm ci|"
            r"pnpm install|yarn install|cargo fetch)\b"
        ),
        "dependency",
    ),
)

"""RES-MYPY-PIN: the blocking mypy gate runs the Core-lock version, with witnesses.

`Repo.mk:32` runs `mypy src --show-error-codes --pretty --install-types
--non-interactive` as a blocking check. These tests hold three things in place:

* every declaration of mypy pins the Core toolchain lock value, and `uv.lock` agrees;
* the mypy that is installed is that version (the gated version is the measured one);
* the gate command fails on a deliberate type error (known-bad) and passes on `src`
  (known-good).

`CORE_LOCK_MYPY` is a constant, never fetched at test time. Its source is
`Quantum-L9/l9-ci-core` `.github/actions/install-consumer-ci/toolchain-lock.json:3`
(`"mypy": "2.3.0"`) at l9-ci-core `39b03bac9ef68d618989fc142424f0d860e30d38`; see
docs/specs/RES-MYPY-PIN.md.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

CORE_LOCK_MYPY = "2.3.0"
CORE_LOCK_SOURCE = (
    "Quantum-L9/l9-ci-core@39b03bac9ef68d618989fc142424f0d860e30d38:"
    ".github/actions/install-consumer-ci/toolchain-lock.json:3"
)

ROOT = Path(__file__).resolve().parents[2]
KNOWN_BAD = ROOT / "tests" / "fixtures" / "mypy_witness" / "known_bad.py"
# Repo.mk:32 without its `@` prefix; the target is the only argument that varies.
GATE_FLAGS = ("--show-error-codes", "--pretty", "--install-types", "--non-interactive")


def _gate(target: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mypy", target, *GATE_FLAGS],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def _pinned(requirement: str) -> str | None:
    match = re.fullmatch(r"\s*mypy\s*==\s*([0-9][0-9A-Za-z.]*)\s*", requirement)
    return match.group(1) if match else None


def _requirement_lines(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            lines.append(line)
    return lines


def test_requirements_ci_pins_the_core_lock() -> None:
    mypy_lines = [
        line
        for line in _requirement_lines(ROOT / "requirements-ci.txt")
        if re.match(r"mypy\b", line)
    ]
    assert [_pinned(line) for line in mypy_lines] == [CORE_LOCK_MYPY], (
        f"requirements-ci.txt must pin mypy=={CORE_LOCK_MYPY} ({CORE_LOCK_SOURCE}): "
        f"{mypy_lines}"
    )


def test_every_pyproject_declaration_pins_the_core_lock() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    declared = [
        requirement
        for group in (
            project.get("dependencies", []),
            *project.get("optional-dependencies", {}).values(),
        )
        for requirement in group
        if re.match(r"\s*mypy\b", requirement)
    ]
    assert declared, "pyproject.toml must declare mypy for the dev install"
    assert all(_pinned(requirement) == CORE_LOCK_MYPY for requirement in declared), (
        f"pyproject.toml mypy declarations must pin =={CORE_LOCK_MYPY}: {declared}"
    )


def test_uv_lock_resolves_the_core_lock() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    versions = [
        package["version"]
        for package in lock.get("package", [])
        if package.get("name") == "mypy"
    ]
    assert versions == [CORE_LOCK_MYPY], f"uv.lock mypy versions: {versions}"


def test_the_installed_mypy_is_the_core_lock_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = metadata.version("mypy")
    with capsys.disabled():
        print(f"\n[RES-MYPY-PIN] mypy {installed} (Core lock {CORE_LOCK_MYPY})")
    assert installed == CORE_LOCK_MYPY, (
        f"the blocking gate would run mypy {installed}, not the Core lock "
        f"{CORE_LOCK_MYPY} ({CORE_LOCK_SOURCE})"
    )


def test_known_bad_witness_the_gate_fails_on_a_type_error() -> None:
    result = _gate(str(KNOWN_BAD.relative_to(ROOT)))
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "[return-value]" in output, output
    assert "Found 1 error in 1 file" in output, output


def test_known_good_witness_the_gate_passes_on_src() -> None:
    result = _gate("src")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Success: no issues found" in output, output

"""RES-CI-EFFICIENCY: the seven RESOLVER-P0..P6 phase workflows.

Each phase workflow installs its toolchain in one pip resolution and supersedes
stale pull-request validations, while every main push keeps its own run. Neither
change may cost a gate: the triggers, the validation steps, the coverage floor and
the job identity are held here so an efficiency edit cannot quietly weaken them.

Amended (RES-CI-DEDUP, accepted by the repository owner 2026-12-19; see
docs/specs/RES-CI-DEDUP.md): every main push ran the identical full suite, with
the identical install and coverage floor, in all seven workflows. It now runs
once, in RESOLVER-P0 Foundation, the full-suite owner. Every other gate stays in
every workflow, and the owner keeps its condition and its 85% floor.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"

PHASE_WORKFLOWS = (
    "phase-0-foundation.yml",
    "phase-1-log-acquisition.yml",
    "phase-2-repository-correlation.yml",
    "phase-3-bounded-remediation.yml",
    "phase-4-remote-resolution.yml",
    "phase-5-intelligence-feedback.yml",
    "phase-6-pr-repair-delegation.yml",
)

CONCURRENCY_GROUP = (
    "${{ github.workflow }}-${{ github.event_name }}-"
    "${{ github.event.pull_request.number || github.run_id }}"
)
CANCEL_IN_PROGRESS = "${{ github.event_name == 'pull_request' }}"
INSTALL = "python -m pip install -e '.[dev]' -r requirements-ci.txt"
FULL_SUITE_OWNER = "phase-0-foundation.yml"
FULL_SUITE = (
    "pytest --cov=l9_debt_resolver --cov-report=term-missing --cov-fail-under=85"
)
GATE_STEPS = (
    "Checkout",
    "Set up Python",
    "Install",
    "Validate schemas",
    "Phase tests",
    "Ruff",
    "Mypy",
    "Capabilities",
)
OWNER_GATE_STEPS = (*GATE_STEPS[:5], "Full suite", *GATE_STEPS[5:])


def _workflow(name: str) -> dict[Any, Any]:
    value: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / name).read_text(encoding="utf-8")
    )
    return value


def _steps(name: str) -> dict[str, dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow(name)["jobs"]["validate"]["steps"]
    return {str(step["name"]): step for step in steps}


def test_the_seven_phase_workflows_exist() -> None:
    present = {path.name for path in WORKFLOWS.glob("phase-*.yml")}
    assert set(PHASE_WORKFLOWS) <= present


@pytest.mark.parametrize("name", PHASE_WORKFLOWS)
def test_concurrency_supersedes_only_stale_pull_request_runs(name: str) -> None:
    concurrency = _workflow(name)["concurrency"]
    assert concurrency == {
        "group": CONCURRENCY_GROUP,
        "cancel-in-progress": CANCEL_IN_PROGRESS,
    }


@pytest.mark.parametrize("name", PHASE_WORKFLOWS)
def test_install_is_one_resolution_of_both_pin_sources(name: str) -> None:
    lines = [
        line.strip()
        for line in str(_steps(name)["Install"]["run"]).splitlines()
        if line.strip()
    ]
    assert lines == ["python -m pip install --upgrade pip", INSTALL]


@pytest.mark.parametrize("name", PHASE_WORKFLOWS)
def test_every_gate_and_trigger_is_retained(name: str) -> None:
    workflow = _workflow(name)
    # `on` parses as True under YAML 1.1.
    assert workflow[True] == {"pull_request": None, "push": {"branches": ["main"]}}
    assert list(workflow["jobs"]) == ["validate"]
    steps = _steps(name)
    if name == FULL_SUITE_OWNER:
        assert tuple(steps) == OWNER_GATE_STEPS
        full = steps["Full suite"]
        assert full["if"] == "github.event_name != 'pull_request'"
        assert str(full["run"]) == FULL_SUITE
    else:
        assert tuple(steps) == GATE_STEPS
    assert str(steps["Ruff"]["run"]) == "ruff check ."
    assert str(steps["Mypy"]["run"]) == "mypy src"
    assert str(steps["Capabilities"]["run"]) == "l9-debt-resolver capabilities"
    assert "continue-on-error" not in str(workflow)


def test_concurrency_groups_are_unique_per_workflow_and_change() -> None:
    """Render the group as GitHub would, for distinct workflows and events."""
    names = {_workflow(name)["name"] for name in PHASE_WORKFLOWS}
    assert len(names) == len(PHASE_WORKFLOWS), "workflow names key the group"

    def render(workflow: str, event: str, pr: int | None, run_id: int) -> str:
        return f"{workflow}-{event}-{pr if pr is not None else run_id}"

    a, b = sorted(names)[:2]
    same_pr = {render(a, "pull_request", 7, 1), render(a, "pull_request", 7, 2)}
    assert len(same_pr) == 1, "a new commit on one PR supersedes the older run"
    assert render(a, "pull_request", 7, 1) != render(a, "pull_request", 8, 1)
    assert render(a, "pull_request", 7, 1) != render(b, "pull_request", 7, 1)
    pushes = {render(a, "push", None, 101), render(a, "push", None, 102)}
    assert len(pushes) == 2, "every main push keeps its own run"


def test_every_main_push_runs_the_full_suite_exactly_once() -> None:
    """One owner runs the full suite; no other phase repeats or drops it."""
    runners = [
        name
        for name in PHASE_WORKFLOWS
        if any("--cov=" in str(step.get("run", "")) for step in _steps(name).values())
    ]
    assert runners == [FULL_SUITE_OWNER]
    owner = _workflow(FULL_SUITE_OWNER)
    assert owner[True] == {"pull_request": None, "push": {"branches": ["main"]}}
    assert "paths" not in str(owner[True])

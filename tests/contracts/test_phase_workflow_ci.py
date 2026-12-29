"""RES-CI-EFFICIENCY: the seven RESOLVER-P0..P6 phase workflows.

Amended (L6 / TEST-NIGHTLY, l9-ci-core CI-SELECTIVE-REUSE-01, founder decisions
2026-12-21; docs/specs/RES-CI-DEDUP.md amendment): each obligation has one
owner. Schemas, capabilities, ruff and mypy are the contract's (Repo.mk
repo-validate / repo-check), run by Core's required check on a pull request into
main and by L9 Lint and Test elsewhere; the 85% floor is repo-test's, run by
Core's nightly full suite. A phase workflow keeps its phase tests, nightly and
on a pull request into another base.

Each phase workflow installs its toolchain in one pip resolution and supersedes
stale pull-request validations, while every main push keeps its own run. Neither
change may cost a gate: the triggers, the validation steps, the coverage floor and
the job identity are held here so an efficiency edit cannot quietly weaken them.

Amended (RES-CI-DEDUP, accepted by the repository owner 2026-12-19; see
docs/specs/RES-CI-DEDUP.md): every main push ran the identical full suite, with
the identical install and coverage floor, in all seven workflows. It now runs
once, in RESOLVER-P0 Foundation, the full-suite owner. Every other gate stays in
every workflow, and the owner keeps its condition and its 85% floor.

Amended (RES-WITNESS-CHECKOUT, 2026-12-23): no phase workflow chooses what it
checks out at run time. RESOLVER-P6 took an l9-pr-repair ref as a dispatch input
and ran that checkout's code in the default branch's cache scope.
"""

from __future__ import annotations

import re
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
# L6 / TEST-NIGHTLY (2026-12-21): a phase workflow runs its phase tests nightly
# and on a pull request into another base; Core's required check owns every
# pull request into main.
TEST_EVENTS = (
    "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch' || "
    "(github.event_name == 'pull_request' && github.base_ref != "
    "github.event.repository.default_branch)"
)
LOCAL_TESTS = (
    "github.event_name == 'workflow_dispatch' || (github.event_name == 'pull_request' "
    "&& github.base_ref != github.event.repository.default_branch)"
)
GATE_STEPS = ("Checkout", "Set up Python", "Install", "Phase tests")
# RESOLVER-P6 also carries the stage-2 delegation round-trip witness
# (ADR-RESOLVER-030, #120): one extra job that runs on a manual dispatch only,
# against the l9-pr-repair commit the workflow names. It is not a gate and can
# never run on a pull request, a push or the nightly, so it costs none.
DISPATCH_ONLY_JOBS = {"phase-6-pr-repair-delegation.yml": ("round-trip-witness",)}
DISPATCH_ONLY = "github.event_name == 'workflow_dispatch'"
# TEST_EVENTS never holds on a pull request into main, so no phase workflow
# starts there: before, each one started only to skip its job.
STACKED_PULL_REQUEST = {"branches-ignore": ["main"]}
REPO_MK = ROOT / "Repo.mk"
LINT_TEST = WORKFLOWS / "l9-lint-test.yml"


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
def test_a_phase_workflow_keeps_only_its_phase_tests(name: str) -> None:
    workflow = _workflow(name)
    # `on` parses as True under YAML 1.1.
    triggers = workflow[True]
    assert set(triggers) == {"pull_request", "workflow_dispatch"}
    assert triggers["pull_request"] == STACKED_PULL_REQUEST
    assert triggers["workflow_dispatch"] is None, "a dispatch takes no input"
    extra = DISPATCH_ONLY_JOBS.get(name, ())
    assert tuple(workflow["jobs"]) == ("validate", *extra)
    for job in extra:
        assert workflow["jobs"][job]["if"] == DISPATCH_ONLY
    assert workflow["jobs"]["validate"]["if"] == TEST_EVENTS
    assert tuple(_steps(name)) == GATE_STEPS
    assert str(_steps(name)["Phase tests"]["run"]).startswith("pytest tests/")
    assert "continue-on-error" not in str(workflow)


FULL_SHA = re.compile(r"[0-9a-f]{40}")
# The commands and addresses a run step would use to bring another revision into
# the job: `git` for anything but `rev-parse` (so `pip install git+...` too),
# `gh`, `curl`, `wget`, and any literal URL. No phase workflow needs one, so none
# is allowed. It reads the text of the step, not what the step runs: a script the
# step calls, or a program that opens its own connection, is left to review.
FETCHES_A_REVISION = re.compile(
    r"\bgit\b(?!(\s+-C\s+(\"[^\"\n]*\"|'[^'\n]*'|[^\s\"']+))?\s+rev-parse\b)"
    r"|\b(gh|curl|wget)\b"
    r"|://"
)


def _unreviewed_checkouts(workflow: dict[Any, Any]) -> list[str]:
    """Steps whose checked-out repository or revision is not fixed in the file.

    Any expression is refused, not only `inputs.*` and `github.event.*`: a value
    passed on through `env`, a step output or a job output is the same choice.
    A called workflow and a local action are refused outright: their steps are in
    another file, which this check does not read.
    """
    found: list[str] = []
    for job_name, job in workflow["jobs"].items():
        if "uses" in job:
            found.append(f"{job_name}: calls the workflow {job['uses']}")
        for index, step in enumerate(job.get("steps", [])):
            where = f"{job_name}[{index}]"
            if str(step.get("uses", "")).startswith("./"):
                found.append(f"{where}: runs the local action {step['uses']}")
            options = step.get("with") or {}
            for key in ("ref", "repository"):
                if "${{" in str(options.get(key, "")):
                    found.append(f"{where}: {key} is {options[key]}")
            if "repository" in options and not FULL_SHA.fullmatch(
                str(options.get("ref", ""))
            ):
                found.append(f"{where}: another repository without a full commit")
            # The shell removes a backslash-newline before it reads the command.
            if FETCHES_A_REVISION.search(str(step.get("run", "")).replace("\\\n", "")):
                found.append(f"{where}: run step fetches a revision")
    return found


@pytest.mark.parametrize(
    "name", sorted(path.name for path in WORKFLOWS.glob("phase-*.yml"))
)
def test_no_phase_workflow_checks_out_a_revision_chosen_at_run_time(name: str) -> None:
    assert _unreviewed_checkouts(_workflow(name)) == []


@pytest.mark.parametrize(
    "step",
    [
        # RESOLVER-P6 as it was at 3c80143b.
        {
            "uses": "actions/checkout@v4",
            "with": {
                "repository": "Quantum-L9/l9-pr-repair",
                "ref": "${{ inputs.pr_repair_ref }}",
            },
        },
        {
            "uses": "actions/checkout@v4",
            "with": {"ref": "${{ github.event.pull_request.head.sha }}"},
        },
        {"uses": "actions/checkout@v4", "with": {"ref": "${{ env.TARGET }}"}},
        {
            "uses": "actions/checkout@v4",
            "with": {"repository": "Quantum-L9/l9-pr-repair", "ref": "main"},
        },
        {
            "uses": "actions/checkout@v4",
            "with": {"repository": "Quantum-L9/l9-pr-repair"},
        },
        {"run": 'git -C .witness/l9-pr-repair checkout "$TARGET"'},
        {"run": 'git clone --branch "$TARGET" https://example.invalid/repo'},
        {"run": 'gh pr checkout "$NUMBER"'},
        # The forms issue #129 lists: each one passed the check added in #128. None
        # holds a literal URL, so the rule for its own command has to refuse it.
        {"run": 'git \\\n  clone --branch "$TARGET" "$REPOSITORY_URL"'},
        {"run": 'gh api "repos/o/r/tarball/$REF" > source.tar.gz'},
        {"run": 'pip install "git+$REPOSITORY_URL@$REF"'},
        {"run": 'curl -L "$ARCHIVE_URL" | tar xz'},
        {"uses": "./.github/actions/witness", "with": {"revision": "${{ inputs.r }}"}},
        # Close relatives of those forms.
        {"run": 'git remote update && git archive "$REF" | tar x'},
        {"run": 'pip install "https://example.invalid/archive/$REF.zip"'},
        {"run": 'wget -q "$ARCHIVE_URL"'},
        {"uses": "./.github/actions/witness", "env": {"REVISION": "${{ inputs.r }}"}},
    ],
)
def test_the_checkout_rule_refuses_known_bad_steps(step: dict[str, Any]) -> None:
    assert _unreviewed_checkouts({"jobs": {"job": {"steps": [step]}}})


@pytest.mark.parametrize(
    "uses",
    [
        # Issue #129: a called workflow is a job, not a step.
        "Quantum-L9/l9-ci-core/.github/workflows/witness.yml@main",
        "./.github/workflows/witness.yml",
    ],
)
def test_the_checkout_rule_refuses_a_called_workflow(uses: str) -> None:
    assert _unreviewed_checkouts({"jobs": {"job": {"uses": uses}}})


@pytest.mark.parametrize(
    "run",
    [
        "pytest tests/contracts tests/runtime",
        "python -m pip install -e '.[dev]' -r requirements-ci.txt",
        'REVISION=$(git -C "$PR_REPAIR" rev-parse HEAD)',
        "git \\\n  rev-parse HEAD",
        "uv sync --locked",
    ],
)
def test_the_checkout_rule_accepts_steps_that_fetch_no_revision(run: str) -> None:
    assert _unreviewed_checkouts({"jobs": {"job": {"steps": [{"run": run}]}}}) == []


def _recipe(target: str) -> list[str]:
    lines = REPO_MK.read_text(encoding="utf-8").splitlines()
    head = next(i for i, line in enumerate(lines) if line.startswith(f"{target}:"))
    body: list[str] = []
    for line in lines[head + 1 :]:
        if not line.startswith("\t"):
            break
        body.append(line.strip().lstrip("@"))
    return body


def test_every_retired_phase_gate_has_one_owner_in_the_contract() -> None:
    """L6: schemas, capabilities, ruff and mypy left the seven workflows only
    because the contract runs them, once, in Core's required check."""
    assert "python scripts/validate_resolver_schemas.py" in _recipe("repo-validate")
    assert "l9-debt-resolver capabilities" in _recipe("repo-validate")
    check = _recipe("repo-check")
    assert "ruff check ." in check
    assert "ruff format --check ." in check
    assert any(line.startswith("mypy src") for line in check)


def test_the_coverage_floor_has_one_owner() -> None:
    """The 85% floor moved from RESOLVER-P0's push run to repo-test, which
    Core's nightly full suite runs; no phase workflow repeats it."""
    assert _recipe("repo-test") == [
        "pytest -q --cov=l9_debt_resolver --cov-report=term-missing --cov-fail-under=85"
    ]
    for name in PHASE_WORKFLOWS:
        assert "--cov" not in (WORKFLOWS / name).read_text(encoding="utf-8"), name


def test_lint_runs_the_contract_on_every_pull_request() -> None:
    """Core's check is not required here, so no event may skip lint and types.

    Organization ruleset 21895545 has required no workflow since 2026-12-21. A
    condition that skips this job on a pull request into main leaves that pull
    request with no lint or type check at all.
    """
    workflow: dict[Any, Any] = yaml.safe_load(LINT_TEST.read_text(encoding="utf-8"))
    lint = workflow["jobs"]["lint"]
    assert "if" not in lint
    assert "pull_request" in workflow[True]
    runs = [str(step.get("run", "")).strip() for step in lint["steps"]]
    assert runs[-3:] == ["make setup", "make validate", "make check"]
    assert workflow["jobs"]["test"]["if"] == LOCAL_TESTS
    assert "continue-on-error" not in str(lint)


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

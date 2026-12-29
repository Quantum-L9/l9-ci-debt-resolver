"""The feedback workflow must publish one event per evidence bundle.

`acquire-github-run --emit-bundles` writes one `l9.evidence-bundle/v1` per
complete failed job, but `resolver-feedback.yml` handed only `bundles[0]` to
`build-feedback-event`. A run with two failed jobs therefore reached
Intelligence as one event and the second failure was silently dropped.

These tests execute the workflow's own `run:` scripts, read from the YAML, in a
scratch directory. Only the steps that would leave the machine are stubbed:
`acquire-github-run` (GitHub API), `curl` (GitHub API, served from
`_Job.routes`) and `publish-feedback`
(the Intelligence ingress). `build-feedback-event` is the real CLI, so every
event checked here is the event the workflow would publish.

`event_id` derives from the failure fingerprint, not the bundle
(`feedback/builder.py`), so two bundles with one fingerprint yield two event
files with one `event_id`; the ingress collapses them. That is intended.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "resolver-feedback.yml"
REPOSITORY = "Quantum-L9/example"
RUN_ID = "46599440005"
# The calling run, where build-only keeps its record.
HOST_RUN_ID = "51600000000"
HEAD_SHA = "5ea41a6b" + "0" * 32
USABLE_IF = "steps.acquire.outputs.usable == 'true'"
# The publish step also needs `publish`, which is true unless the caller says
# otherwise (build-only, docs/specs/RES-BUILD-ONLY.md).
PUBLISH_IF = "inputs.publish && " + USABLE_IF
# The build-feedback-event flags of the resolver at the workflow's floor
# (RESOLVER_FLOOR; the set was captured at 0e392ae, the merge of #86). The
# workflow installs the caller's resolver_revision, which descends from the
# floor, not this checkout, so a flag outside this set fails at argument
# parsing on a real run. Advance it together with RESOLVER_FLOOR.
PINNED_BUILD_FLAGS = {
    "--evidence-bundle",
    "--SDK-knowledge",
    "--repository",
    "--run-id",
    "--branch",
    "--provider",
    "--attempt-number",
    "--pseudonym-key-environment",
    "--output",
    "--no-sdk-evidence",
    "--sdk-knowledge-for-head",
    "--sdk-knowledge-commit",
}
# Passed only when the caller sets `include-observed-stage`, and only to a
# resolver whose `--help` names it (docs/specs/RES-OBSERVED-STAGE.md).
OBSERVED_STAGE_BUILD_FLAG = "--observed-stage-from-acquisition"
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")

# Runs the real CLI for every command except the two that touch the network.
SHIM = """\
import json, os, shutil, sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["SHIM_CALLS"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
command = args[0]
if "--help" in args and os.environ.get("SHIM_OLD_RESOLVER"):
    # A resolver revision that predates every option the workflow probes for.
    print("usage: l9-debt-resolver " + command)
    sys.exit(0)
if command == "acquire-github-run":
    target = Path(args[args.index("--emit-bundles") + 1])
    target.mkdir(parents=True, exist_ok=True)
    for source in sorted(Path(os.environ["SHIM_FIXTURES"]).glob("*.json")):
        shutil.copy(source, target / source.name)
    report = {"terminal_state": os.environ["SHIM_TERMINAL_STATE"]}
    if "SHIM_RUN_EVENT" in os.environ:
        # What acquisition records of the run it read (RES-OBSERVED-STAGE).
        report.update(
            schema_version="l9.acquisition-report/v1",
            repository=args[args.index("--repository") + 1],
            run_id=args[args.index("--run-id") + 1],
            run_event=os.environ["SHIM_RUN_EVENT"],
        )
    print(json.dumps(report))
    sys.exit(0)
if command == "publish-feedback" and "--help" not in args:
    event = Path(args[args.index("--event") + 1])
    json.loads(event.read_text(encoding="utf-8"))
    # publish-feedback exits 2 when the ingress does not accept the event.
    sys.exit(2 if event.name == os.environ.get("SHIM_REFUSE_EVENT") else 0)
from l9_debt_resolver.cli import main

sys.argv = ["l9-debt-resolver", *args]
sys.exit(main())
"""


# Answers `curl -fsSL ... https://api.github.com/repos/<repo>/<route>` from the
# routes file. A JSON value is printed; {"file": path} streams bytes; an unknown
# route exits 22, which is what `curl -f` does on an HTTP error.
CURL = """\
import json, os, sys

url = sys.argv[-1]
with open(os.environ["SHIM_CURL_CALLS"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(url) + "\\n")
prefix = "https://api.github.com/repos/" + os.environ["REPOSITORY"] + "/"
routes = json.load(open(os.environ["SHIM_ROUTES"], encoding="utf-8"))
if not url.startswith(prefix) or url[len(prefix):] not in routes:
    sys.stderr.write("curl: (22) The requested URL returned error: 404\\n")
    sys.exit(22)
value = routes[url[len(prefix):]]
if isinstance(value, dict) and set(value) == {"file"}:
    sys.stdout.buffer.write(open(value["file"], "rb").read())
else:
    sys.stdout.write(json.dumps(value))
"""


def _bundle(*, log: str, job_id: str) -> dict[str, Any]:
    log_hash = hashlib.sha256(log.encode("utf-8")).hexdigest()
    return {
        "schema_version": "l9.evidence-bundle/v1",
        "repository": REPOSITORY,
        "revision": HEAD_SHA,
        "redacted_log": log,
        "evidence": {
            "evidence_id": "evidence_" + hashlib.sha256(job_id.encode()).hexdigest(),
            "provider": "github_actions",
            "run_id": RUN_ID,
            "job_id": job_id,
            "job_name": "tests",
            "failed_command": "pytest",
            "conclusion": "failure",
            "log_sha256": log_hash,
            "log_size_bytes": len(log.encode("utf-8")),
            "log_completeness": "complete",
            "authority_class": "RUNTIME_LOG",
            "artifact_provenance": {
                "source": "github_actions_job_log",
                "retrieval_id": "retrieval_" + "b" * 64,
                "retrieved_at": "2026-12-04T00:00:00Z",
            },
            "observed_at": "2026-12-04T00:00:00Z",
            "limitations": [],
        },
        "failed_job": {
            "provider": "github_actions",
            "run_id": RUN_ID,
            "job_id": job_id,
            "name": "tests",
            "status": "completed",
            "conclusion": "failure",
            "started_at": None,
            "completed_at": None,
            "runner_name": None,
            "labels": [],
            "failed_steps": [
                {"number": 1, "name": "pytest", "conclusion": "failure"},
            ],
        },
    }


ASSERTION_LOG = (
    'File "/home/runner/work/repo/repo/src/app.py", line 42, in execute\n'
    "AssertionError\n"
    "Error: Process completed with exit code 1.\n"
)
IMPORT_LOG = (
    'File "/home/runner/work/repo/repo/src/cli.py", line 7, in <module>\n'
    "ModuleNotFoundError: No module named 'missing'\n"
    "Error: Process completed with exit code 1.\n"
)


def _steps() -> dict[str, dict[str, Any]]:
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = document["jobs"]["feedback"]["steps"]
    return {step["name"]: step for step in steps}


class _Job:
    """The feedback job's script steps, run in order against a scratch tree."""

    def __init__(self, tmp_path: Path, bundles: list[dict[str, Any]]) -> None:
        self.root = tmp_path / "work"
        self.root.mkdir()
        fixtures = tmp_path / "fixtures"
        fixtures.mkdir()
        for index, bundle in enumerate(bundles, start=1):
            path = fixtures / f"evidence_{index:03d}.json"
            path.write_text(json.dumps(bundle), encoding="utf-8")
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "l9-debt-resolver"
        shim.write_text(f"#!{sys.executable}\n{SHIM}", encoding="utf-8")
        shim.chmod(0o755)
        curl = bin_dir / "curl"
        curl.write_text(f"#!{sys.executable}\n{CURL}", encoding="utf-8")
        curl.chmod(0o755)
        self.routes_file = tmp_path / "routes.json"
        self.routes: dict[str, Any] = {
            f"actions/runs/{RUN_ID}": {
                "id": int(RUN_ID),
                "head_sha": HEAD_SHA,
                "head_branch": "main",
                "event": "pull_request",
            },
            f"actions/runs?head_sha={HEAD_SHA}&per_page=100": {"workflow_runs": []},
        }
        (bin_dir / "python").symlink_to(sys.executable)
        self.calls = tmp_path / "calls.jsonl"
        self.calls.touch()
        self.output = tmp_path / "github_output"
        self.output.touch()
        self.secrets = {
            "L9_FEEDBACK_PSEUDONYM_KEY": "k" * 32,
            "L9_FEEDBACK_TOKEN": "token-not-used",
        }
        # The `publish` input; False is build-only.
        self.publish = True
        # The `include-observed-stage` input; False is every caller of today.
        self.include_observed_stage = False
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
            "GITHUB_OUTPUT": str(self.output),
            "SHIM_CALLS": str(self.calls),
            "SHIM_FIXTURES": str(fixtures),
            "SHIM_TERMINAL_STATE": "evidence_ready",
            "SHIM_ROUTES": str(self.routes_file),
            "SHIM_CURL_CALLS": str(tmp_path / "curl.jsonl"),
        }

    def outputs(self) -> dict[str, str]:
        pairs = (
            line.split("=", 1)
            for line in self.output.read_text(encoding="utf-8").splitlines()
            if "=" in line
        )
        return dict(pairs)

    def run(self, *, until: str = "Publish feedback") -> dict[str, str]:
        self.routes_file.write_text(json.dumps(self.routes), encoding="utf-8")
        steps = _steps()
        self._step(steps["Acquire failed run"])
        for name in (
            "Locate SDK finding bundle",
            "Build feedback event",
            "Publish feedback",
        ):
            step = steps[name]
            sends = name == "Publish feedback"
            assert step.get("if") == (PUBLISH_IF if sends else USABLE_IF), name
            if self.outputs().get("usable") == "true" and (self.publish or not sends):
                self._step(step)
            if name == until:
                break
        allowed = PINNED_BUILD_FLAGS | (
            {OBSERVED_STAGE_BUILD_FLAG} if self.include_observed_stage else set()
        )
        for args in self.invocations("build-feedback-event"):
            flags = {arg for arg in args[1:] if arg.startswith("--")}
            assert flags <= allowed, flags - allowed
        return self.outputs()

    def _step(self, step: dict[str, Any]) -> None:
        script = step["run"]
        # Every value reaches the script through `env:`; an inline expression
        # would be untested here and a script-injection risk on the runner.
        assert "${{" not in script, step["name"]
        env = dict(self.env)
        for name, value in (step.get("env") or {}).items():
            env[name] = EXPRESSION.sub(self._expression, str(value))
        # The shell GitHub uses for `run:` on ubuntu runners.
        subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
            cwd=self.root,
            env=env,
            check=True,
        )

    def _expression(self, match: re.Match[str]) -> str:
        """Evaluate the few expressions the job's `env:` blocks use."""
        expression = match.group(1)
        publish = "true" if self.publish else "false"
        known = {
            "github.token": "token-not-used",
            # An optional secret the caller did not pass is the empty string.
            "secrets.L9_ACQUIRE_TOKEN || github.token": (
                self.secrets.get("L9_ACQUIRE_TOKEN") or "token-not-used"
            ),
            "inputs.publish": publish,
            "inputs.include-observed-stage": (
                "true" if self.include_observed_stage else "false"
            ),
            "inputs.publish && steps.sdk.outputs.head-branch || 'unknown'": (
                (self.outputs().get("head-branch") or "unknown")
                if self.publish
                else "unknown"
            ),
            "github.run_id": HOST_RUN_ID,
            "github.run_attempt": "1",
            "inputs.repository || github.repository": REPOSITORY,
            "inputs.run-id": RUN_ID,
            "inputs.attempt-number": "1",
        }
        if expression in known:
            return known[expression]
        if expression.startswith("secrets."):
            return self.secrets[expression.removeprefix("secrets.")]
        step_output = re.fullmatch(
            r"steps\.(acquire|sdk)\.outputs\.([\w-]+)", expression
        )
        if step_output:
            # Every step appends to the one GITHUB_OUTPUT file here, and the
            # step outputs have distinct names, so one map serves both ids. A
            # skipped step's output is the empty string, as on GitHub.
            return self.outputs().get(step_output.group(2), "")
        raise AssertionError(f"unmodelled workflow expression: {expression}")

    def calls_made(self) -> list[list[str]]:
        """Every resolver command line the steps ran, `--help` probes included."""
        lines = self.calls.read_text(encoding="utf-8").splitlines()
        return [list(args) for args in map(json.loads, lines)]

    def invocations(self, command: str) -> list[list[str]]:
        # A `--help` probe asks what the installed resolver supports; it is
        # not an invocation of the command.
        return [
            args
            for args in self.calls_made()
            if args[0] == command and "--help" not in args
        ]

    def flag(self, args: list[str], name: str) -> str:
        return args[args.index(name) + 1]

    def published_events(self) -> list[dict[str, Any]]:
        return [
            json.loads((self.root / self.flag(args, "--event")).read_text("utf-8"))
            for args in self.invocations("publish-feedback")
        ]


def _validate(event: dict[str, Any]) -> None:
    schema = schema_root() / "intelligence-feedback-event.schema.json"
    SchemaValidator(schema).validate(event)


def test_every_bundle_becomes_its_own_published_event(tmp_path: Path) -> None:
    job = _Job(
        tmp_path,
        [
            _bundle(log=ASSERTION_LOG, job_id="200"),
            _bundle(log=IMPORT_LOG, job_id="201"),
        ],
    )
    outputs = job.run()

    assert outputs["usable"] == "true"
    built = job.invocations("build-feedback-event")
    assert [Path(job.flag(args, "--evidence-bundle")).name for args in built] == [
        "evidence_001.json",
        "evidence_002.json",
    ]
    events = job.published_events()
    assert len(events) == 2
    for event in events:
        _validate(event)
    assert len({event["event_id"] for event in events}) == 2
    assert len({event["failure"]["fingerprint"] for event in events}) == 2


@pytest.mark.parametrize("count", [1, 3])
def test_n_bundles_yield_n_events_and_n_publish_calls(
    tmp_path: Path, count: int
) -> None:
    bundles = [
        _bundle(log=f"{ASSERTION_LOG}job {index}\n", job_id=str(300 + index))
        for index in range(count)
    ]
    job = _Job(tmp_path, bundles)
    job.run()

    assert len(job.invocations("build-feedback-event")) == count
    events = job.published_events()
    assert len(events) == count
    assert len({event["event_id"] for event in events}) == count


def test_one_bundle_is_built_exactly_as_before(tmp_path: Path) -> None:
    job = _Job(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])
    job.run()

    (built,) = job.invocations("build-feedback-event")
    assert Path(job.flag(built, "--evidence-bundle")).name == "evidence_001.json"
    # No L9 Analysis run is served here, so the absence is named, never a
    # hand-written empty knowledge document.
    assert job.flag(built, "--no-sdk-evidence") == "no_analysis_run"
    assert "--SDK-knowledge" not in built
    assert job.flag(built, "--repository") == REPOSITORY
    assert job.flag(built, "--run-id") == RUN_ID
    assert job.flag(built, "--branch") == "main"
    assert job.flag(built, "--attempt-number") == "1"
    (published,) = job.invocations("publish-feedback")
    assert job.flag(published, "--transport") == "https"
    assert job.flag(published, "--destination") == (
        "https://feedback.quantumaipartners.com/api/v1/events"
    )
    (event,) = job.published_events()
    _validate(event)


def test_same_fingerprint_bundles_are_two_events_with_one_fingerprint(
    tmp_path: Path,
) -> None:
    # Same log and command, different job: one failure fingerprint, and one
    # event per observed job (ADR-RESOLVER-024, amended 2026-12-22). The shared
    # fingerprint is what relates them; the event id names the occurrence, so
    # the same failure on a later run is not dropped as a duplicate delivery.
    job = _Job(
        tmp_path,
        [
            _bundle(log=ASSERTION_LOG, job_id="200"),
            _bundle(log=ASSERTION_LOG, job_id="201"),
        ],
    )
    job.run()

    events = job.published_events()
    assert len(events) == 2
    assert len({event["failure"]["fingerprint"] for event in events}) == 1
    assert len({event["event_id"] for event in events}) == 2


def test_zero_bundles_publish_nothing_and_report_unusable(tmp_path: Path) -> None:
    job = _Job(tmp_path, [])
    outputs = job.run()

    assert outputs["usable"] == "false"
    assert job.invocations("build-feedback-event") == []
    assert job.invocations("publish-feedback") == []


def test_a_run_that_is_not_evidence_ready_publishes_nothing(tmp_path: Path) -> None:
    job = _Job(tmp_path, [_bundle(log=ASSERTION_LOG, job_id="200")])
    job.env["SHIM_TERMINAL_STATE"] = "logs_unavailable"
    outputs = job.run()

    assert outputs["usable"] == "false"
    assert job.invocations("build-feedback-event") == []
    assert job.invocations("publish-feedback") == []


def test_a_refused_event_does_not_stop_the_others(tmp_path: Path) -> None:
    job = _Job(
        tmp_path,
        [
            _bundle(log=ASSERTION_LOG, job_id="200"),
            _bundle(log=IMPORT_LOG, job_id="201"),
        ],
    )
    job.env["SHIM_REFUSE_EVENT"] = "event_001.json"

    with pytest.raises(subprocess.CalledProcessError):
        job.run()

    published = [
        Path(job.flag(args, "--event")).name
        for args in job.invocations("publish-feedback")
    ]
    assert published == ["event_001.json", "event_002.json"]
